"""YouTube: OAuth (desktop loopback + PKCE) and resumable video upload."""

from __future__ import annotations

import base64
import hashlib
import secrets
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


class SocialError(Exception):
    """A publish/connect failure with a message safe to show the user."""


def new_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


def build_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    return AUTH_URL + "?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )


def _check(resp: httpx.Response, what: str) -> dict[str, Any]:
    if resp.status_code >= 400:
        try:
            err = resp.json().get("error_description") or resp.json().get("error")
            if isinstance(err, dict):
                err = err.get("message")
        except Exception:  # noqa: BLE001
            err = None
        raise SocialError(f"{what} failed ({resp.status_code}): {err or resp.text[:200]}")
    return resp.json() if resp.content else {}


def exchange_code(
    client_id: str, client_secret: str, code: str, redirect_uri: str, verifier: str,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    c = client or httpx.Client(timeout=30)
    return _check(
        c.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        ),
        "Google sign-in",
    )


def refresh_access_token(
    client_id: str, client_secret: str, refresh_token: str, client: httpx.Client | None = None
) -> str:
    c = client or httpx.Client(timeout=30)
    data = _check(
        c.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        ),
        "Refreshing YouTube login",
    )
    return data["access_token"]


def channel_info(access_token: str, client: httpx.Client | None = None) -> tuple[str, str]:
    """Return (channel_id, channel_title)."""
    c = client or httpx.Client(timeout=30)
    data = _check(
        c.get(
            CHANNELS_URL,
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {access_token}"},
        ),
        "Reading YouTube channel",
    )
    items = data.get("items") or []
    if not items:
        raise SocialError("This Google account has no YouTube channel")
    return items[0]["id"], items[0]["snippet"]["title"]


def _file_chunks(path: Path, size: int = 1024 * 1024) -> Iterator[bytes]:
    with path.open("rb") as f:
        while chunk := f.read(size):
            yield chunk


def upload_video(
    access_token: str,
    path: Path,
    title: str,
    description: str,
    privacy: str = "public",
    client: httpx.Client | None = None,
    publish_at: str | None = None,
) -> str:
    """Upload a video; return its watch URL.

    With publish_at (ISO 8601, UTC) the video is uploaded private and YouTube
    makes it public at that time, even if this PC is off.
    """
    if privacy not in ("public", "unlisted", "private"):
        raise SocialError("Invalid privacy setting")
    if not path.is_file():
        raise SocialError("The exported video file is missing")
    c = client or httpx.Client(timeout=httpx.Timeout(60, read=600, write=600))
    size = path.stat().st_size
    meta = {
        "snippet": {"title": title[:100], "description": description[:5000], "categoryId": "22"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    if publish_at:
        meta["status"]["privacyStatus"] = "private"
        meta["status"]["publishAt"] = publish_at
    init = c.post(
        UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/mp4",
        },
        json=meta,
    )
    _check(init, "Starting YouTube upload")
    location = init.headers.get("Location")
    if not location:
        raise SocialError("YouTube did not return an upload address")
    up = c.put(
        location,
        content=_file_chunks(path),
        headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
    )
    data = _check(up, "Uploading to YouTube")
    vid = data.get("id")
    if not vid:
        raise SocialError("YouTube accepted the upload but returned no video id")
    return f"https://www.youtube.com/watch?v={vid}"
