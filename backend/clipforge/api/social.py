"""Social accounts (YouTube, Instagram) and scheduled posts."""

from __future__ import annotations

import html
import json
import secrets
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.social import instagram, youtube
from clipforge.social.scheduler import Scheduler, get_setting, new_id, now_iso, set_setting
from clipforge.social.youtube import SocialError

PRIVACY = ("public", "unlisted", "private")


class YoutubeConfig(BaseModel):
    client_id: str = Field(min_length=5, max_length=300)
    client_secret: str = Field(min_length=5, max_length=300)


class InstagramConnect(BaseModel):
    ig_user_id: str = Field(min_length=3, max_length=40)
    access_token: str = Field(min_length=10, max_length=1000)
    host: str = "facebook"  # "facebook" or "instagram" token type


class PostCreate(BaseModel):
    export_id: str
    account_id: str
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)
    privacy: str = "public"
    scheduled_at: str  # ISO 8601 with timezone
    native_schedule: bool = False  # YouTube only: upload now, YouTube publishes later


def _parse_when(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, "Invalid date/time") from exc
    if dt.tzinfo is None:
        raise HTTPException(400, "Date/time must include a timezone")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _page(msg: str, ok: bool) -> HTMLResponse:
    color = "#1a7f37" if ok else "#c0392b"
    body = (
        f"<html><body style='font-family:sans-serif;background:#111;color:#eee;"
        f"text-align:center;padding-top:20vh'><h2 style='color:{color}'>"
        f"{html.escape(msg)}</h2><p>You can close this tab and return to CLIPFORGE.</p></body></html>"
    )
    return HTMLResponse(body, status_code=200 if ok else 400)


def create_social_router(db_path: Path, port: int, scheduler: Scheduler, auth_dep) -> APIRouter:
    router = APIRouter(tags=["social"])
    secured = APIRouter(dependencies=[Depends(auth_dep)])
    pending_oauth: dict[str, str] = {}  # state -> pkce verifier
    redirect_uri = f"http://127.0.0.1:{port}/oauth/youtube/callback"

    def _conn():
        return connect(db_path)

    # ---- YouTube setup -------------------------------------------------

    @secured.get("/social/youtube/config")
    def youtube_config():
        conn = _conn()
        try:
            cfg = get_setting(conn, "social.youtube")
        finally:
            conn.close()
        return {
            "configured": bool(cfg.get("client_id") and cfg.get("client_secret")),
            "client_id": cfg.get("client_id"),
            "redirect_uri": redirect_uri,
        }

    @secured.put("/social/youtube/config")
    def set_youtube_config(body: YoutubeConfig):
        conn = _conn()
        try:
            set_setting(conn, "social.youtube", body.model_dump())
        finally:
            conn.close()
        return {"configured": True}

    @secured.post("/social/youtube/connect")
    def youtube_connect():
        conn = _conn()
        try:
            cfg = get_setting(conn, "social.youtube")
        finally:
            conn.close()
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            raise HTTPException(400, "Save your YouTube client ID and secret first")
        state = secrets.token_urlsafe(24)
        verifier, challenge = youtube.new_pkce()
        pending_oauth[state] = verifier
        url = youtube.build_auth_url(cfg["client_id"], redirect_uri, state, challenge)
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        return {"auth_url": url}

    @router.get("/oauth/youtube/callback")
    def youtube_callback(
        code: str | None = None, state: str | None = None, error: str | None = None
    ):
        if error:
            return _page(f"Google said: {error}", False)
        verifier = pending_oauth.pop(state or "", None)
        if not code or verifier is None:
            return _page("Sign-in expired or invalid. Start again from CLIPFORGE.", False)
        conn = _conn()
        try:
            cfg = get_setting(conn, "social.youtube")
            tokens = youtube.exchange_code(
                cfg["client_id"], cfg["client_secret"], code, redirect_uri, verifier
            )
            refresh = tokens.get("refresh_token")
            if not refresh:
                return _page("Google did not return a refresh token. Try connecting again.", False)
            channel_id, title = youtube.channel_info(tokens["access_token"])
            now = now_iso()
            existing = conn.execute(
                "SELECT id FROM social_accounts WHERE platform='youtube' AND external_id=?",
                (channel_id,),
            ).fetchone()
            tok = json.dumps({"refresh_token": refresh})
            if existing:
                conn.execute(
                    "UPDATE social_accounts SET display_name=?, token_json=?, updated_at=? WHERE id=?",
                    (title, tok, now, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO social_accounts (id,platform,display_name,external_id,token_json,created_at,updated_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (new_id(), "youtube", title, channel_id, tok, now, now),
                )
            conn.commit()
        except SocialError as exc:
            return _page(str(exc), False)
        finally:
            conn.close()
        return _page(f"Connected YouTube channel: {title}", True)

    # ---- Instagram -----------------------------------------------------

    @secured.post("/social/instagram/connect", status_code=status.HTTP_201_CREATED)
    def instagram_connect(body: InstagramConnect):
        host = body.host if body.host in instagram.HOSTS else "facebook"
        try:
            username = instagram.verify_account(body.ig_user_id.strip(), body.access_token.strip(), host)
        except SocialError as exc:
            raise HTTPException(400, str(exc)) from exc
        now = now_iso()
        tok = json.dumps({"access_token": body.access_token.strip(), "host": host})
        conn = _conn()
        try:
            existing = conn.execute(
                "SELECT id FROM social_accounts WHERE platform='instagram' AND external_id=?",
                (body.ig_user_id.strip(),),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE social_accounts SET display_name=?, token_json=?, updated_at=? WHERE id=?",
                    (username, tok, now, existing["id"]),
                )
                acct_id = existing["id"]
            else:
                acct_id = new_id()
                conn.execute(
                    "INSERT INTO social_accounts (id,platform,display_name,external_id,token_json,created_at,updated_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (acct_id, "instagram", username, body.ig_user_id.strip(), tok, now, now),
                )
            conn.commit()
        finally:
            conn.close()
        return {"id": acct_id, "display_name": username}

    # ---- Accounts ------------------------------------------------------

    @secured.get("/social/accounts")
    def list_accounts():
        conn = _conn()
        try:
            rows = conn.execute(
                "SELECT id, platform, display_name, external_id, created_at FROM social_accounts "
                "ORDER BY created_at"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @secured.delete("/social/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_account(account_id: str):
        conn = _conn()
        try:
            conn.execute("DELETE FROM social_accounts WHERE id=?", (account_id,))
            conn.commit()
        finally:
            conn.close()

    # ---- Exports available to post ------------------------------------

    @secured.get("/social/exports")
    def ready_exports():
        conn = _conn()
        try:
            rows = conn.execute(
                "SELECT e.id, e.project_id, p.title AS project_title, e.aspect_ratio, "
                "e.start_ms, e.end_ms, e.output_path, e.created_at "
                "FROM exports e JOIN projects p ON p.id = e.project_id "
                "WHERE e.status='done' AND e.output_path IS NOT NULL ORDER BY e.created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ---- Posts ---------------------------------------------------------

    @secured.post("/posts", status_code=status.HTTP_201_CREATED)
    def create_post(body: PostCreate):
        if body.privacy not in PRIVACY:
            raise HTTPException(400, "Invalid privacy")
        when = _parse_when(body.scheduled_at)
        if body.native_schedule:
            soon = (datetime.now(timezone.utc) + timedelta(minutes=6)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if when < soon:
                raise HTTPException(400, "For YouTube scheduling pick a time at least 10 minutes ahead")
        conn = _conn()
        try:
            acct = conn.execute("SELECT * FROM social_accounts WHERE id=?", (body.account_id,)).fetchone()
            if not acct:
                raise HTTPException(404, "Account not found")
            if body.native_schedule and acct["platform"] != "youtube":
                raise HTTPException(400, "Only YouTube can publish by itself later")
            exp = conn.execute("SELECT status FROM exports WHERE id=?", (body.export_id,)).fetchone()
            if not exp:
                raise HTTPException(404, "Export not found")
            if exp["status"] != "done":
                raise HTTPException(400, "That clip has not finished exporting")
            post_id = new_id()
            now = now_iso()
            conn.execute(
                "INSERT INTO scheduled_posts (id,export_id,account_id,platform,title,description,privacy,"
                "scheduled_at,status,native_schedule,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,'pending',?,?,?)",
                (post_id, body.export_id, body.account_id, acct["platform"], body.title.strip(),
                 body.description, body.privacy, when, 1 if body.native_schedule else 0, now, now),
            )
            conn.commit()
        finally:
            conn.close()
        return {"id": post_id, "scheduled_at": when}

    @secured.get("/posts")
    def list_posts(status_filter: str | None = Query(default=None)):
        conn = _conn()
        try:
            sql = (
                "SELECT s.*, a.display_name AS account_name FROM scheduled_posts s "
                "LEFT JOIN social_accounts a ON a.id = s.account_id"
            )
            args: tuple = ()
            if status_filter:
                sql += " WHERE s.status = ?"
                args = (status_filter,)
            sql += " ORDER BY s.scheduled_at DESC"
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()

    def _set_status(post_id: str, new: str, allowed_from: tuple[str, ...], clear_error: bool = False):
        conn = _conn()
        try:
            marks = ",".join("?" * len(allowed_from))
            cur = conn.execute(
                f"UPDATE scheduled_posts SET status=?, updated_at=?"
                f"{', last_error=NULL' if clear_error else ''} "
                f"WHERE id=? AND status IN ({marks})",
                (new, now_iso(), post_id, *allowed_from),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise HTTPException(409, "Post is not in a state that allows this")
        finally:
            conn.close()

    @secured.post("/posts/{post_id}/cancel")
    def cancel_post(post_id: str):
        _set_status(post_id, "cancelled", ("pending", "failed"))
        return {"status": "cancelled"}

    @secured.post("/posts/{post_id}/publish-now")
    def publish_now(post_id: str):
        conn = _conn()
        try:
            row = conn.execute("SELECT status FROM scheduled_posts WHERE id=?", (post_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            raise HTTPException(404, "Post not found")
        if row["status"] not in ("pending", "failed"):
            raise HTTPException(409, "Post is not in a state that allows this")
        threading.Thread(target=scheduler.publish, args=(post_id,), daemon=True).start()
        return {"status": "publishing"}

    router.include_router(secured)
    return router
