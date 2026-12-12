"""Background scheduler: publishes due posts while the app is open."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from clipforge.db.connection import connect
from clipforge.social import instagram, youtube
from clipforge.social.youtube import SocialError

logger = logging.getLogger(__name__)

Publisher = Callable[[dict, dict, Path], str]  # (account_row, post_row, video_path) -> url


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def get_setting(conn, key: str) -> dict:
    row = conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row["value_json"]) if row else {}


def set_setting(conn, key: str, value: dict) -> None:
    conn.execute(
        "INSERT INTO settings (key, value_json) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
        (key, json.dumps(value)),
    )
    conn.commit()


def default_publishers(db_path: Path) -> dict[str, Publisher]:
    def yt(account: dict, post: dict, video: Path) -> str:
        conn = connect(db_path)
        try:
            cfg = get_setting(conn, "social.youtube")
        finally:
            conn.close()
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            raise SocialError("YouTube keys are not set. Open Accounts and add them.")
        tok = json.loads(account["token_json"])
        access = youtube.refresh_access_token(
            cfg["client_id"], cfg["client_secret"], tok["refresh_token"]
        )
        publish_at = None
        if post.get("native_schedule"):
            dt = datetime.fromisoformat(post["scheduled_at"].replace("Z", "+00:00"))
            if dt > datetime.now(timezone.utc):
                publish_at = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return youtube.upload_video(
            access, video, post["title"], post["description"], post["privacy"],
            publish_at=publish_at,
        )

    def ig(account: dict, post: dict, video: Path) -> str:
        tok = json.loads(account["token_json"])
        caption = post["title"] + ("\n\n" + post["description"] if post["description"] else "")
        return instagram.publish_reel(
            account["external_id"], tok["access_token"], video, caption, tok.get("host", "facebook")
        )

    return {"youtube": yt, "instagram": ig}


class Scheduler:
    def __init__(self, db_path: Path, publishers: dict[str, Publisher] | None = None,
                 interval: float = 20.0) -> None:
        self.db_path = db_path
        self.publishers = publishers or default_publishers(db_path)
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        conn = connect(self.db_path)
        try:
            # A post left 'publishing' by a crash may or may not have gone out.
            conn.execute(
                "UPDATE scheduled_posts SET status='failed', updated_at=?, "
                "last_error='Interrupted while publishing. Check the platform before retrying.' "
                "WHERE status='publishing'",
                (now_iso(),),
            )
            conn.commit()
        finally:
            conn.close()
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                logger.exception("Scheduler tick failed")

    def tick(self) -> int:
        """Publish every due post. Returns how many were attempted."""
        conn = connect(self.db_path)
        try:
            due = conn.execute(
                "SELECT id FROM scheduled_posts WHERE status='pending' "
                "AND (scheduled_at <= ? OR native_schedule = 1) ORDER BY scheduled_at",
                (now_iso(),),
            ).fetchall()
        finally:
            conn.close()
        for row in due:
            self.publish(row["id"])
        return len(due)

    def publish(self, post_id: str) -> None:
        conn = connect(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE scheduled_posts SET status='publishing', updated_at=? "
                "WHERE id=? AND status IN ('pending','failed')",
                (now_iso(), post_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return
            post = dict(conn.execute("SELECT * FROM scheduled_posts WHERE id=?", (post_id,)).fetchone())
            acct = conn.execute("SELECT * FROM social_accounts WHERE id=?", (post["account_id"],)).fetchone()
            exp = conn.execute("SELECT * FROM exports WHERE id=?", (post["export_id"],)).fetchone()
        finally:
            conn.close()

        url, error = None, None
        try:
            if acct is None:
                raise SocialError("The connected account was removed")
            if exp is None or exp["status"] != "done" or not exp["output_path"]:
                raise SocialError("The exported clip is not ready")
            fn = self.publishers.get(post["platform"])
            if fn is None:
                raise SocialError(f"Unsupported platform: {post['platform']}")
            url = fn(dict(acct), post, Path(exp["output_path"]))
        except SocialError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Publish failed")
            error = f"Unexpected error: {exc}"[:500]

        conn = connect(self.db_path)
        try:
            if error:
                conn.execute(
                    "UPDATE scheduled_posts SET status='failed', last_error=?, updated_at=? WHERE id=?",
                    (error, now_iso(), post_id),
                )
            else:
                conn.execute(
                    "UPDATE scheduled_posts SET status='published', result_url=?, last_error=NULL, "
                    "updated_at=? WHERE id=?",
                    (url, now_iso(), post_id),
                )
            conn.commit()
        finally:
            conn.close()


def new_id() -> str:
    return str(uuid.uuid4())
