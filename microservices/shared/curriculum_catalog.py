"""Load the published curriculum archive from S3 for backend services."""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import logging
import threading
import zipfile

try:  # Keep local tests and non-S3 tools importable without the AWS extra.
    import boto3
except ModuleNotFoundError:  # Runtime S3 access still requires boto3 from service requirements.
    boto3 = None

logger = logging.getLogger(__name__)
_CATALOGS: dict[tuple[str, str, str, bool, bool], list[tuple[str, dict]]] = {}
_CATALOG_LOCK = threading.Lock()


def load_curriculum_documents(
    bucket: str,
    key: str,
    region: str,
    *,
    include_reference_curricula: bool = True,
    include_level_curricula: bool = False,
) -> list[tuple[str, dict]]:
    """Return validated curriculum JSON documents from the configured S3 archive."""
    bucket, key, region = bucket.strip(), key.strip(), region.strip() or "ap-southeast-2"
    if not bucket or not key:
        raise RuntimeError("CURRICULUM_S3_BUCKET and CURRICULUM_S3_KEY must identify the S3 curriculum archive")
    cache_key = (bucket, key, region, include_reference_curricula, include_level_curricula)
    if cache_key in _CATALOGS:
        return _CATALOGS[cache_key]

    with _CATALOG_LOCK:
        if cache_key in _CATALOGS:
            return _CATALOGS[cache_key]
        try:
            aws_sdk = boto3 or importlib.import_module("boto3")
            response = aws_sdk.client("s3", region_name=region).get_object(Bucket=bucket, Key=key)
            archive_bytes = response["Body"].read()
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                expected_hashes = manifest.get("files", {})
                documents = []
                for name in sorted(archive.namelist()):
                    allowed_prefixes = ("datasets_compact/",)
                    if include_level_curricula:
                        allowed_prefixes += ("datasets_levels/",)
                    if include_reference_curricula:
                        allowed_prefixes += ("reference_curricula/",)
                    if not name.endswith(".json") or not name.startswith(allowed_prefixes):
                        continue
                    raw = archive.read(name)
                    expected = expected_hashes.get(name)
                    if not expected or hashlib.sha256(raw).hexdigest() != expected:
                        raise ValueError(f"S3 curriculum checksum mismatch for {name}")
                    payload = json.loads(raw.decode("utf-8-sig"))
                    if isinstance(payload, dict):
                        # Level curricula need their group path to distinguish them
                        # from compact documents with the same basename.
                        document_name = name if name.startswith("datasets_levels/") else name.rsplit("/", 1)[-1]
                        documents.append((document_name, payload))
        except Exception as exc:
            logger.exception("Could not load curriculum archive s3://%s/%s", bucket, key)
            raise RuntimeError(f"Could not load curriculum archive from s3://{bucket}/{key}") from exc
        if not documents:
            raise RuntimeError(f"Curriculum archive s3://{bucket}/{key} contains no curriculum JSON files")
        _CATALOGS[cache_key] = documents
        logger.info("Loaded %d curriculum JSON files from s3://%s/%s", len(documents), bucket, key)
        return documents
