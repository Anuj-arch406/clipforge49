"""Quick file fingerprint: size + hash of first/last 1 MB."""

from __future__ import annotations

import hashlib
from pathlib import Path


def fingerprint_file(path: Path, *, chunk: int = 1_048_576) -> str:
    path = Path(path)
    size = path.stat().st_size
    h = hashlib.sha256()
    h.update(f"{size}:".encode())
    with path.open("rb") as f:
        head = f.read(chunk)
        h.update(head)
        if size > chunk:
            f.seek(max(0, size - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:32]
