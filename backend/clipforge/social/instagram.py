"""Instagram Reels publishing via the Instagram Graph API (resumable upload).

The user pastes their Instagram professional account's user id and a
long-lived access token from their own Meta developer app.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx

from clipforge.social.youtube import SocialError, _check

API_VERSION = "v21.0"
HOSTS = {"facebook": "graph.facebook.com", "instagram": "graph.instagram.com"}


def _base(host_kind: str) -> str:
    return f"https://{HOSTS.get(host_kind, HOSTS['facebook'])}/{API_VERSION}"


def verify_account(
    ig_user_id: str, token: str, host_kind: str = "facebook", client: httpx.Client | None = None
) -> str:
    """Return the account's @username (proves the id+token work)."""
    c = client or httpx.Client(timeout=30)
    data = _check(
        c.get(
            f"{_base(host_kind)}/{ig_user_id}",
            params={"fields": "username", "access_token": token},
        ),
        "Checking Instagram account",
    )
    return data.get("username") or ig_user_id


def publish_reel(
    ig_user_id: str,
    token: str,
    path: Path,
    caption: str,
    host_kind: str = "facebook",
    client: httpx.Client | None = None,
    poll_seconds: float = 5.0,
    max_wait: float = 600.0,
) -> str:
    if not path.is_file():
        raise SocialError("The exported video file is missing")
    c = client or httpx.Client(timeout=httpx.Timeout(60, read=600, write=600))
    base = _base(host_kind)
    size = path.stat().st_size

    created = _check(
        c.post(
            f"{base}/{ig_user_id}/media",
            data={
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption[:2200],
                "access_token": token,
            },
        ),
        "Creating Instagram media",
    )
    container_id = created.get("id")
    upload_uri = created.get("uri")
    if not container_id or not upload_uri:
        raise SocialError("Instagram did not return an upload address")

    up = c.post(
        upload_uri,
        content=path.read_bytes() if size < 64 * 1024 * 1024 else _stream(path),
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(size),
        },
    )
    _check(up, "Uploading to Instagram")

    waited = 0.0
    while True:
        st: dict[str, Any] = _check(
            c.get(
                f"{base}/{container_id}",
                params={"fields": "status_code,status", "access_token": token},
            ),
            "Checking Instagram processing",
        )
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise SocialError(f"Instagram could not process the video: {st.get('status')}")
        if waited >= max_wait:
            raise SocialError("Instagram took too long to process the video")
        time.sleep(poll_seconds)
        waited += poll_seconds

    pub = _check(
        c.post(
            f"{base}/{ig_user_id}/media_publish",
            data={"creation_id": container_id, "access_token": token},
        ),
        "Publishing to Instagram",
    )
    media_id = pub.get("id")
    if not media_id:
        raise SocialError("Instagram returned no media id")
    try:
        info = _check(
            c.get(f"{base}/{media_id}", params={"fields": "permalink", "access_token": token}),
            "Reading Instagram link",
        )
        return info.get("permalink") or f"https://www.instagram.com/"
    except SocialError:
        return "https://www.instagram.com/"


def _stream(path: Path, size: int = 1024 * 1024):
    with path.open("rb") as f:
        while chunk := f.read(size):
            yield chunk
