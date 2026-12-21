"""Preview or publish the active application's Markdown under markdown/project/."""
import argparse
import hashlib
import os
from pathlib import Path

import boto3
from botocore.exceptions import ClientError


ROOT = Path(__file__).resolve().parents[2]
PROJECT_DIRS = (".github", "docs", "frontend", "microservices", "tools", "artifacts", "output", "outputs")
IGNORE_DIRS = {"node_modules", "dist", "build", "coverage", "site-packages", "__pycache__", "vendor"}


def project_documents(root):
    files = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".md"]
    for name in PROJECT_DIRS:
        for directory, children, names in os.walk(root / name):
            parent = Path(directory)
            if (parent / ".git").exists():
                children.clear()
                continue
            children[:] = [n for n in children if not n.startswith(".") and n not in IGNORE_DIRS
                           and not (parent / n).is_symlink()]
            files.extend(parent / n for n in names if Path(n).suffix.lower() == ".md")
    return sorted(p for p in files if not p.is_symlink() and p.resolve().is_relative_to(root))


def publish(root, bucket, prefix, s3=None, *, delete_local=False):
    files = project_documents(root)
    uploaded = 0
    expected_hashes = {}
    for path in files:
        key = f"{prefix}/project/{path.relative_to(root).as_posix()}"
        if s3 is None:
            print(key)
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        expected_hashes[path] = (key, digest)
        try:
            previous = s3.head_object(Bucket=bucket, Key=key)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            previous = None
        if previous and previous.get("Metadata", {}).get("sha256") == digest:
            continue
        condition = {"IfMatch": previous["ETag"]} if previous else {"IfNoneMatch": "*"}
        s3.put_object(Bucket=bucket, Key=key, Body=data, Metadata={"sha256": digest},
                      ContentType="text/markdown; charset=utf-8", **condition)
        uploaded += 1
    deleted = 0
    if delete_local:
        if s3 is None:
            raise ValueError("Local Markdown can only be removed after an S3 upload.")
        for path, (key, digest) in expected_hashes.items():
            stored = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
            if hashlib.sha256(stored).hexdigest() != digest:
                raise RuntimeError(f"S3 verification failed for {key}; local Markdown was kept.")
        for path, (_, digest) in expected_hashes.items():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                print(f"Changed since upload, kept locally: {path.relative_to(root).as_posix()}")
                continue
            path.unlink()
            deleted += 1
    print(f"{len(files)} project documents. {uploaded} uploaded. {deleted} local files deleted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--delete-local", action="store_true",
                        help="After uploading and verifying every Markdown file, delete unchanged local copies")
    parser.add_argument("--bucket", default=os.getenv("MARKDOWN_S3_BUCKET") or "trainersync-prod-storage-356794254063-ap-southeast-2-an")
    parser.add_argument("--prefix", default=os.getenv("MARKDOWN_S3_PREFIX") or "markdown")
    parser.add_argument("--region", default=os.getenv("S3_REGION") or "ap-southeast-2")
    args = parser.parse_args()
    if not args.prefix.strip("/") or not args.bucket.strip():
        parser.error("Provide a nonempty bucket and prefix.")
    if args.delete_local and not args.apply:
        parser.error("--delete-local requires --apply")
    publish(ROOT, args.bucket, args.prefix.strip("/"), boto3.client("s3", region_name=args.region) if args.apply else None,
            delete_local=args.delete_local)
