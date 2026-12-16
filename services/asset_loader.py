from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import boto3


@dataclass(frozen=True)
class ResolvedAsset:
    source: str
    stream: str | BytesIO


def _is_s3_uri(source: str) -> bool:
    return source.startswith("s3://")


def _parse_s3_uri(source: str) -> tuple[str, str]:
    parsed = urlparse(source)
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")
    if not bucket or not key:
        raise ValueError(f"Invalid S3 URI: {source}")
    return bucket, key


def resolve_asset(source: str, base_dir: str | Path | None = None) -> ResolvedAsset:
    if _is_s3_uri(source):
        bucket, key = _parse_s3_uri(source)
        obj = boto3.client("s3").get_object(Bucket=bucket, Key=key)
        return ResolvedAsset(source=source, stream=BytesIO(obj["Body"].read()))

    path = Path(source)
    if not path.is_absolute() and base_dir is not None:
        path = Path(base_dir) / path
    if not path.exists():
        raise FileNotFoundError(f"Asset not found: {path}")
    return ResolvedAsset(source=source, stream=str(path))
