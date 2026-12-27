"""Copy LMS-owned Mongo collections into the learning-service database.

Dry-run is the default. Run with --apply only during a planned LMS write
pause; the script copies/upserts documents and never deletes source data.
"""
import argparse
import os
import sys

from pymongo import MongoClient, ReplaceOne
from migrate_domain_database import id_fingerprint


COLLECTIONS = (
    "learning_courses",
    "learning_learners",
    "learning_assessments",
    "learning_submissions",
    "learning_assessment_status",
    "learning_attempt_counters",
    "learning_assessment_jobs",
    "learning_documents",
    "learning_assessment_files.files",
    "learning_assessment_files.chunks",
    "learning_course_documents.files",
    "learning_course_documents.chunks",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="copy data; default only reports source and target counts")
    parser.add_argument(
        "--source-write-paused",
        action="store_true",
        help="confirm LMS writes are paused for a consistent copy",
    )
    args = parser.parse_args()

    mongo_url = os.getenv("MONGODB_ATLAS_URL") or os.getenv("MONGODB_URL")
    source_name = os.getenv("LEARNING_SOURCE_DB", "trainersync")
    target_name = os.getenv("LEARNING_SERVICE_MONGODB_DB_NAME", "learning_service")
    if not mongo_url:
        print("Set MONGODB_ATLAS_URL (or MONGODB_URL) in the environment.", file=sys.stderr)
        return 2
    if source_name == target_name:
        print("Source and target database names must differ.", file=sys.stderr)
        return 2
    if args.apply and not args.source_write_paused:
        print("Refusing an online copy; rerun with --source-write-paused after pausing LMS writes.", file=sys.stderr)
        return 2

    client = MongoClient(mongo_url, serverSelectionTimeoutMS=15000)
    try:
        client.admin.command("ping")
        source, target = client[source_name], client[target_name]
        totals = {"source": 0, "copied": 0}
        for name in COLLECTIONS:
            source_count = source[name].count_documents({})
            target_count = target[name].count_documents({})
            totals["source"] += source_count
            print(f"{name}: source={source_count}, target_before={target_count}")
            if not args.apply or source_count == 0:
                continue
            operations = []
            for document in source[name].find({}).batch_size(1000):
                operations.append(ReplaceOne({"_id": document["_id"]}, document, upsert=True))
                if len(operations) >= 1000:
                    target[name].bulk_write(operations, ordered=False)
                    totals["copied"] += len(operations)
                    operations.clear()
            if operations:
                target[name].bulk_write(operations, ordered=False)
                totals["copied"] += len(operations)
            for index in source[name].list_indexes():
                if index.get("name") == "_id_":
                    continue
                options = {
                    key: value
                    for key, value in index.items()
                    if key not in {"key", "name", "ns", "v"}
                }
                target[name].create_index(index["key"], name=index["name"], **options)

        if args.apply:
            mismatches = []
            for name in COLLECTIONS:
                source_count = source[name].count_documents({})
                target_count = target[name].count_documents({})
                ids_match = id_fingerprint(source[name]) == id_fingerprint(target[name])
                print(
                    f"{name}: source_after={source_count}, target_after={target_count}, ids_match={ids_match}"
                )
                if not ids_match:
                    mismatches.append(name)
            if mismatches:
                print("ID verification failed for: " + ", ".join(mismatches), file=sys.stderr)
                return 1
            print(f"Copied/upserted {totals['copied']} documents. Source data was retained.")
        else:
            print(f"Dry-run only: {totals['source']} source documents; no data changed. Pass --apply during a write pause to copy.")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
