"""Build a verified DevOps catalogue locally, or publish against the current S3 object."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile

from publish_curriculum_s3 import DEFAULT_BUCKET, DEFAULT_KEY, DEFAULT_REGION, build_archive, read_archive_documents


SOURCE = Path(__file__).resolve().parents[1] / "curriculum" / "devops_intermediate_10.json"
TARGET = "datasets_compact/devops_30.json"


def revised_archive(original):
    documents = read_archive_documents(original)
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        members = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        if (len(set(members)) != len(members) or set(members) != set(documents) | {"manifest.json"}
                or set(documents) != set(manifest["files"])):
            raise ValueError("Unexpected catalogue contents. Cannot update only the DevOps path.")
    course = json.loads(documents[TARGET])
    path = json.loads(SOURCE.read_text(encoding="utf-8"))
    if len(path) != 10 or any(day["day"] != i or len(day["subtopics"]) != 3 or not day["lab_task"]
                              for i, day in enumerate(path, 1)):
        raise ValueError("The DevOps trainer path must supply ten ordered days with three points and a lab")
    paths = course.setdefault("learning_paths", {})
    if paths.get("intermediate_10") == path:
        return original
    paths["intermediate_10"] = path
    documents[TARGET] = json.dumps(course, ensure_ascii=False, indent=2).encode("utf-8")
    updated, _ = build_archive(documents)
    if read_archive_documents(updated) != documents:
        raise ValueError("Curriculum archive verification failed")
    return updated


def publish(s3, bucket, key):
    current = s3.get_object(Bucket=bucket, Key=key)
    original = current["Body"].read()
    updated = revised_archive(original)
    if updated == original:
        print("The current catalogue already contains this DevOps path.")
        return
    digest = hashlib.sha256(original).hexdigest()
    backup = f"{key.rsplit('/', 1)[0]}/snapshots/before-devops-{digest}.zip"
    s3.put_object(Bucket=bucket, Key=backup, Body=original, ContentType="application/zip")
    if s3.get_object(Bucket=bucket, Key=backup)["Body"].read() != original:
        raise ValueError("Could not verify the previous catalogue backup")
    s3.put_object(Bucket=bucket, Key=key, Body=updated, IfMatch=current["ETag"],
                  Metadata={"archive-sha256": hashlib.sha256(updated).hexdigest()}, ContentType="application/zip")
    if s3.get_object(Bucket=bucket, Key=key)["Body"].read() != updated:
        raise ValueError("Published catalogue differs from the verified local revision")
    print(f"Published {key}. Previous catalogue saved to {backup}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--archive", type=Path)
    group.add_argument("--apply", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bucket", default=DEFAULT_BUCKET)
    parser.add_argument("--key", default=DEFAULT_KEY)
    parser.add_argument("--region", default=DEFAULT_REGION)
    args = parser.parse_args()
    if args.apply:
        import boto3
        publish(boto3.client("s3", region_name=args.region), args.bucket, args.key)
    elif args.output and args.output.resolve() != args.archive.resolve():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(revised_archive(args.archive.read_bytes()))
    else:
        parser.error("--archive requires a separate --output file")
