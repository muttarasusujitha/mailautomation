"""Move legacy resume binaries from MongoDB to S3 after byte-for-byte verification.

Run from the repository root. Dry-run is the default; pass --apply to upload,
verify, then remove each embedded MongoDB binary. MongoDB retains resume
metadata and the S3 object key.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path
import subprocess
import tempfile

from motor.motor_asyncio import AsyncIOMotorClient

SERVICE_ROOT = Path(__file__).resolve().parents[1] / "services" / "document-service"
sys.path.insert(0, str(SERVICE_ROOT))

from app.config import get_settings  # noqa: E402


async def migrate(apply_changes: bool) -> None:
    settings = get_settings()
    client = AsyncIOMotorClient(settings.MONGODB_URL)
    collection = client[settings.MONGODB_DB_NAME]["resume_uploads"]
    query = {"original_file": {"$exists": True}}
    count = await collection.count_documents(query)
    print(f"Legacy resume files found: {count}")
    if not apply_changes:
        print("Dry run only. Re-run with --apply to migrate after reviewing AWS and MongoDB access.")
        client.close()
        return

    migrated = 0
    skipped = 0
    with tempfile.TemporaryDirectory(prefix="resume-s3-migration-") as temp_dir:
        temp_root = Path(temp_dir)
        async for document in collection.find(query):
            upload_id = document.get("upload_id")
            raw = document.get("original_file")
            if not upload_id or not raw:
                skipped += 1
                continue
            content = bytes(raw)
            filename = Path(document.get("filename") or "resume").name.replace("\\", "_").replace("/", "_")
            key = f"{settings.RESUME_S3_PREFIX.strip('/')}/{upload_id}/{filename}"
            source_path = temp_root / f"{upload_id}.upload"
            verified_path = temp_root / f"{upload_id}.verified"
            source_path.write_bytes(content)
            uri = f"s3://{settings.RESUME_S3_BUCKET}/{key}"
            subprocess.run(
                ["aws", "s3", "cp", str(source_path), uri, "--region", settings.S3_REGION,
                 "--content-type", document.get("content_type") or "application/octet-stream",
                 "--sse", "AES256"],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["aws", "s3", "cp", uri, str(verified_path), "--region", settings.S3_REGION],
                check=True,
                capture_output=True,
                text=True,
            )
            stored = verified_path.read_bytes()
            if hashlib.sha256(stored).digest() != hashlib.sha256(content).digest():
                raise RuntimeError(f"S3 byte verification failed for upload {upload_id}; MongoDB copy retained")
            result = await collection.update_one(
                {"_id": document["_id"], "original_file": raw},
                {
                    "$set": {"original_file_s3_bucket": settings.RESUME_S3_BUCKET, "original_file_s3_key": key},
                    "$unset": {"original_file": ""},
                },
            )
            if result.modified_count != 1:
                raise RuntimeError(f"MongoDB changed while migrating upload {upload_id}; source copy retained")
            migrated += 1
    client.close()
    print(f"Migrated and verified: {migrated}; skipped: {skipped}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Upload, verify, and remove MongoDB file binaries")
    args = parser.parse_args()
    asyncio.run(migrate(args.apply))


if __name__ == "__main__":
    main()
