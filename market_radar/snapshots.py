"""Immutable source snapshot storage adapters.

Production deployments must inject a durable object-store writer. Local filesystem
storage is intentionally restricted to development/test and uses content-addressed,
create-once files.
"""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable, Protocol
import os


@dataclass(frozen=True)
class SnapshotReceipt:
    snapshot_uri: str
    content_hash: str
    size_bytes: int


class SnapshotStore(Protocol):
    def put(self, content: bytes, *, content_type: str = "application/octet-stream") -> SnapshotReceipt: ...


class LocalSnapshotStore:
    def __init__(self, root: str | Path, *, environment: str | None = None):
        env = (environment or os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "development").lower()
        if env in {"production", "prod"}:
            raise RuntimeError("LocalSnapshotStore is forbidden in production; configure durable object storage")
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, content: bytes, *, content_type: str = "application/octet-stream") -> SnapshotReceipt:
        if not isinstance(content, bytes):
            raise TypeError("snapshot content must be bytes")
        digest = sha256(content).hexdigest()
        relative = Path(digest[:2]) / f"{digest}.snapshot"
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as handle:
                handle.write(content)
        except FileExistsError:
            if target.read_bytes() != content:
                raise RuntimeError("content-address collision or corrupted snapshot")
        return SnapshotReceipt(f"file://{target.resolve()}", f"sha256:{digest}", len(content))


class ObjectSnapshotStore:
    """Adapter contract for S3/R2/GCS-style stores without a provider dependency.

    The injected uploader must create an immutable/versioned object and return its
    canonical URI. Configure bucket retention/object-lock policy at the provider.
    """
    def __init__(self, uploader: Callable[[str, bytes, str], str], *, prefix: str = "raw_snapshots"):
        self.uploader = uploader
        self.prefix = prefix.strip("/")

    def put(self, content: bytes, *, content_type: str = "application/octet-stream") -> SnapshotReceipt:
        if not isinstance(content, bytes):
            raise TypeError("snapshot content must be bytes")
        digest = sha256(content).hexdigest()
        key = f"{self.prefix}/{digest[:2]}/{digest}.snapshot"
        uri = self.uploader(key, content, content_type)
        if not isinstance(uri, str) or not uri.startswith(("s3://", "r2://", "gs://", "https://")):
            raise ValueError("object uploader must return a durable object URI")
        return SnapshotReceipt(uri, f"sha256:{digest}", len(content))
