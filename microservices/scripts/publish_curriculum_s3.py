"""Reconcile local TOC files with the trainer S3 catalog.

Run from the repository root with the trainer service's AWS credentials:
    python microservices/scripts/publish_curriculum_s3.py

Existing S3 files are never overwritten with different content. Missing names
are added to the active archive, and the exact local source set is saved as a
separate S3 snapshot before local cleanup.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import zipfile


REPO_ROOT = Path(__file__).resolve().parents[2]
CURRICULUM_ROOT = REPO_ROOT / "microservices" / "services" / "trainer-service" / "app"
DEFAULT_BUCKET = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
DEFAULT_KEY = "toc-datasets/current.zip"
DEFAULT_REGION = "ap-southeast-2"
DEVOPS_DATASET_KEY = "datasets_compact/devops_30.json"
DEVOPS_PATH_KEY = "intermediate_10"
DEVOPS_TOPIC_BANK_KEY = "datasets_compact/devops_topic_bank.json"


def local_documents() -> dict[str, bytes]:
    """Return source JSON as archive path -> file bytes."""
    groups = ("datasets_compact", "datasets_levels", "reference_curricula")
    documents: dict[str, bytes] = {}

    for group in groups:
        files = sorted((CURRICULUM_ROOT / group).glob("*.json"))
        if not files:
            raise RuntimeError(f"No curriculum JSON files found in {group}")
        for path in files:
            archive_path = f"{group}/{path.name}"
            content = path.read_bytes()
            payload = json.loads(content.decode("utf-8-sig"))
            if not isinstance(payload, dict):
                raise ValueError(f"Curriculum must be a JSON object: {path}")
            documents[archive_path] = content
    return documents


def read_archive_documents(archive_bytes: bytes) -> dict[str, bytes]:
    """Read and checksum curriculum documents from a published ZIP archive."""
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        expected_hashes = manifest.get("files", {})
        documents = {}
        for name in sorted(archive.namelist()):
            if not name.endswith(".json") or not name.startswith(("datasets_compact/", "datasets_levels/", "reference_curricula/")):
                continue
            content = archive.read(name)
            expected = expected_hashes.get(name)
            if not expected or hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"Existing S3 curriculum checksum mismatch for {name}")
            payload = json.loads(content.decode("utf-8-sig"))
            if isinstance(payload, dict):
                documents[name] = content
    return documents


def download_s3_file(uri: str, destination: Path, region: str) -> None:
    subprocess.run(
        ["aws", "s3", "cp", uri, str(destination), "--region", region],
        check=True,
        capture_output=True,
        text=True,
    )


def upload_s3_file(source: Path, uri: str, region: str, sha256: str) -> None:
    subprocess.run(
        [
            "aws", "s3", "cp", str(source), uri,
            "--region", region,
            "--content-type", "application/zip",
            "--sse", "AES256",
            "--metadata", f"archive-sha256={sha256}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def build_archive(documents: dict[str, bytes]) -> tuple[bytes, dict]:
    """Build a checksummed ZIP from the merged compact and reference curricula."""
    manifest: dict = {"groups": {}, "files": {}}
    archive_buffer = io.BytesIO()

    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for group in ("datasets_compact", "datasets_levels", "reference_curricula"):
            names = sorted(name for name in documents if name.startswith(f"{group}/"))
            manifest["groups"][group] = len(names)
            for relative_name in names:
                content = documents[relative_name]
                # Fixed timestamps make identical source files produce identical ZIPs.
                entry = zipfile.ZipInfo(relative_name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
                manifest["files"][relative_name] = hashlib.sha256(content).hexdigest()

        manifest["total_files"] = len(manifest["files"])
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
        entry = zipfile.ZipInfo("manifest.json", date_time=(1980, 1, 1, 0, 0, 0))
        entry.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(entry, manifest_bytes, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

    archive_bytes = archive_buffer.getvalue()
    manifest["archive_sha256"] = hashlib.sha256(archive_bytes).hexdigest()
    return archive_bytes, manifest


def merge_confirmed_devops_path(documents: dict[str, bytes], local: dict[str, bytes]) -> bool:
    """Update only the confirmed 10-day intermediate path in the active DevOps file."""
    if DEVOPS_DATASET_KEY not in documents:
        raise RuntimeError(f"Required DevOps curriculum is missing: {DEVOPS_DATASET_KEY}")
    source_bytes = local.get(DEVOPS_DATASET_KEY)
    if source_bytes is None:
        raise RuntimeError(f"Local DevOps curriculum is missing: {DEVOPS_DATASET_KEY}")
    source_course = json.loads(source_bytes.decode("utf-8-sig"))
    path = source_course.get("learning_paths", {}).get(DEVOPS_PATH_KEY)
    if not isinstance(path, list) or len(path) != 10 or [day.get("day") for day in path] != list(range(1, 11)):
        raise ValueError("The confirmed intermediate DevOps path must contain ten ordered days")
    course = json.loads(documents[DEVOPS_DATASET_KEY].decode("utf-8-sig"))
    paths = course.setdefault("learning_paths", {})
    if paths.get(DEVOPS_PATH_KEY) == path:
        return False
    paths[DEVOPS_PATH_KEY] = path
    documents[DEVOPS_DATASET_KEY] = json.dumps(course, ensure_ascii=False, indent=2).encode("utf-8")
    return True


def update_generated_devops_topic_bank(documents: dict[str, bytes], local: dict[str, bytes]) -> bool:
    """Replace the deterministic generated DevOps bank; archive backup happens before upload."""
    if DEVOPS_TOPIC_BANK_KEY not in local:
        raise RuntimeError(f"Generated DevOps topic bank is missing: {DEVOPS_TOPIC_BANK_KEY}")
    content = local[DEVOPS_TOPIC_BANK_KEY]
    payload = json.loads(content.decode("utf-8-sig"))
    if payload.get("content_kind") != "modular_topic_bank" or payload.get("review_status") != "auto_qa_only":
        raise ValueError("Refusing to publish a DevOps topic bank without the expected machine-generated contract")
    changed = documents.get(DEVOPS_TOPIC_BANK_KEY) != content
    documents[DEVOPS_TOPIC_BANK_KEY] = content
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", default=os.getenv("CURRICULUM_S3_BUCKET", DEFAULT_BUCKET))
    parser.add_argument("--key", default=os.getenv("CURRICULUM_S3_KEY", DEFAULT_KEY))
    parser.add_argument("--region", default=os.getenv("S3_REGION", os.getenv("AWS_REGION", DEFAULT_REGION)))
    parser.add_argument("--dry-run", action="store_true", help="Build and report the archive without uploading it")
    parser.add_argument(
        "--delete-local-after-upload",
        action="store_true",
        help="Remove local source folders only after the exact local snapshot and merged archive verify in S3",
    )
    parser.add_argument(
        "--snapshot-key",
        default="",
        help="S3 key for the exact local snapshot (defaults to a content-addressed key under toc-datasets/snapshots/)",
    )
    args = parser.parse_args()

    local = local_documents()
    local_archive_bytes, local_manifest = build_archive(local)
    local_archive_sha256 = hashlib.sha256(local_archive_bytes).hexdigest()
    snapshot_key = args.snapshot_key.strip() or f"toc-datasets/snapshots/local-{local_archive_sha256}.zip"
    active_uri = f"s3://{args.bucket}/{args.key}"
    snapshot_uri = f"s3://{args.bucket}/{snapshot_key}"

    with tempfile.TemporaryDirectory(prefix="curriculum-s3-reconcile-") as temp_dir:
        temp_root = Path(temp_dir)
        current_path = temp_root / "current.zip"
        download_s3_file(active_uri, current_path, args.region)
        current_archive_bytes = current_path.read_bytes()
        current = read_archive_documents(current_archive_bytes)
    conflicts = sorted(name for name, content in local.items()
                       if name in current and current[name] != content and name != DEVOPS_TOPIC_BANK_KEY)
    additions = {name: content for name, content in local.items() if name not in current}
    missing_files = sorted(additions)

    merged = dict(current)
    merged.update(additions)
    devops_path_updated = merge_confirmed_devops_path(merged, local)
    devops_topic_bank_updated = update_generated_devops_topic_bank(merged, local)

    archive_bytes, manifest = build_archive(merged)
    result = {
        "bucket": args.bucket,
        "key": args.key,
        "groups": manifest["groups"],
        "total_files": manifest["total_files"],
        "archive_bytes": len(archive_bytes),
        "archive_sha256": manifest["archive_sha256"],
        "local_snapshot_key": snapshot_key,
        "local_snapshot_sha256": local_archive_sha256,
        "uploaded": False,
    }

    result["local_file_count"] = len(local)
    result["s3_file_count_before"] = len(current)
    result["missing_files"] = missing_files
    result["different_content_preserved_in_active_s3"] = conflicts
    result["confirmed_devops_intermediate_10_updated"] = devops_path_updated
    result["generated_devops_topic_bank_updated"] = devops_topic_bank_updated

    if args.dry_run:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    with tempfile.TemporaryDirectory(prefix="curriculum-s3-reconcile-") as temp_dir:
        temp_root = Path(temp_dir)
        current_path = temp_root / "current.zip"
        snapshot_path = temp_root / "local-snapshot.zip"
        backup_path = temp_root / "current-before-sync.zip"
        current_path.write_bytes(archive_bytes)
        snapshot_path.write_bytes(local_archive_bytes)
        backup_path.write_bytes(current_archive_bytes)

        if current_archive_bytes != archive_bytes:
            backup_sha256 = hashlib.sha256(current_archive_bytes).hexdigest()
            backup_key = f"toc-datasets/backups/current-{backup_sha256}.zip"
            backup_uri = f"s3://{args.bucket}/{backup_key}"
            upload_s3_file(backup_path, backup_uri, args.region, backup_sha256)
            check_backup = temp_root / "verified-backup.zip"
            download_s3_file(backup_uri, check_backup, args.region)
            if hashlib.sha256(check_backup.read_bytes()).hexdigest() != backup_sha256:
                raise RuntimeError(f"S3 backup verification failed for {backup_uri}")
            result["backup_key"] = backup_key

        upload_s3_file(snapshot_path, snapshot_uri, args.region, local_archive_sha256)
        verified_snapshot_path = temp_root / "verified-local-snapshot.zip"
        download_s3_file(snapshot_uri, verified_snapshot_path, args.region)
        verified_snapshot_bytes = verified_snapshot_path.read_bytes()
        if hashlib.sha256(verified_snapshot_bytes).hexdigest() != local_archive_sha256:
            raise RuntimeError(f"Local snapshot verification failed for {snapshot_uri}")
        snapshot_documents = read_archive_documents(verified_snapshot_bytes)
        if snapshot_documents != local:
            raise RuntimeError("S3 local snapshot documents do not match local source files")

        if current_archive_bytes != archive_bytes:
            upload_s3_file(current_path, active_uri, args.region, manifest["archive_sha256"])
        verified_current_path = temp_root / "verified-current.zip"
        download_s3_file(active_uri, verified_current_path, args.region)
        verified_current_bytes = verified_current_path.read_bytes()
        verified_current = read_archive_documents(verified_current_bytes)
        missing_after_upload = sorted(set(local) - set(verified_current))
        unverified_additions = [name for name, content in additions.items() if verified_current.get(name) != content]
        if missing_after_upload or unverified_additions:
            raise RuntimeError(
                "Active S3 archive verification failed; missing local names: "
                + ", ".join(missing_after_upload + unverified_additions)
            )
        result["uploaded"] = True
        result["local_snapshot_verified"] = True
        result["active_archive_verified"] = True

        if args.delete_local_after_upload:
            for group in ("datasets_compact", "reference_curricula"):
                target = (CURRICULUM_ROOT / group).resolve()
                if REPO_ROOT.resolve() not in target.parents:
                    raise RuntimeError(f"Refusing to remove path outside the repository: {target}")
                if target.exists():
                    shutil.rmtree(target)
            result["local_directories_removed"] = ["datasets_compact", "reference_curricula"]

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
