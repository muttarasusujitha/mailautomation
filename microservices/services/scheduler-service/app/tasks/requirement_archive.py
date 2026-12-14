"""Mirror saved client briefs into S3, including briefs created before this task existed."""
import hashlib
import logging
from urllib.parse import quote

from bson import json_util
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from app.celery_app import celery_app
from app.config import get_settings
from shared.markdown_archive import markdown_revision
from shared.database.connection import _require_atlas_uri

logger = logging.getLogger(__name__)

# Archive the source and client-facing scope. Operational records are managed separately.
BRIEF_FIELDS = (
    "requirement_id", "title", "description", "subject", "source_email_id",
    "client_requirement_text", "requirement_source_text", "client_request", "original_body",
    "domain", "technology_needed", "required_skills", "preferred_skills", "required_certifications",
    "topics", "custom_topics", "scope_text", "scope_of_work", "requested_deliverables",
    "requested_details", "toc_requested", "training_approach", "client_company", "client_name",
    "client_email", "client_business_context", "client_goals", "business_challenges",
    "duration_days", "duration_hours", "duration_text", "training_dates", "timeline_start",
    "timeline_end", "timing", "delivery_mode", "mode", "preferred_location", "audience_level",
    "participant_count", "lab_hours_per_day", "min_experience_years",
    "budget_total", "budget_per_day", "budget_currency", "training_commercial_amount",
)
CHECKPOINT = "client_requirement_s3_scan"


def archive_requirement(record_id, db, s3, bucket, prefix):
    index = db.requirement_archives
    previous = index.find_one({"_id": record_id})
    projection = dict.fromkeys((*BRIEF_FIELDS, "metadata.original_body"), 1)
    doc = db.requirements.find_one({"_id": record_id}, projection)
    if doc is None:
        return False
    brief = {name: doc[name] for name in BRIEF_FIELDS if name in doc}
    metadata = doc.get("metadata") or {}
    if not (brief.get("client_requirement_text") or brief.get("original_body")) and isinstance(metadata, dict):
        if metadata.get("original_body"):
            brief["original_body"] = metadata["original_body"]
    body = json_util.dumps(brief, sort_keys=True, ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    identity = quote(str(doc.get("requirement_id") or doc["_id"]), safe="")
    if identity in {".", ".."}:
        identity = identity.replace(".", "%2E")
    key = f"{prefix}/{identity}/{digest}.json"
    pointer = {"bucket": bucket, "key": key, "sha256": digest}
    if previous and all(previous.get(k) == v for k, v in pointer.items()):
        return False
    s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json", ServerSideEncryption="AES256")
    if previous:
        index.update_one({"_id": doc["_id"], "key": previous["key"], "bucket": previous["bucket"]},
                         {"$set": pointer})
    else:
        try:
            index.insert_one({"_id": doc["_id"], **pointer})
        except DuplicateKeyError:
            pass  # A concurrent scan indexed its copy. The next sweep reconciles the current brief.
    return True


def archive_email_markdown(record_id, db, s3, bucket, prefix):
    doc = db.client_emails.find_one({"_id": record_id}, {
        "generated_reply.markdown": 1, "generated_reply.context_markdown": 1, "markdown_outbox": 1,
    }) or {}
    pending = doc.get("markdown_outbox") or {}
    revisions = dict(pending)
    current = {k: v for k, v in (doc.get("generated_reply") or {}).items()
               if k in {"markdown", "context_markdown"} and isinstance(v, str) and v}
    if current:
        revisions[markdown_revision(current)] = current
    uploaded = 0
    current_pointer = None
    for revision, pair in revisions.items():
        if markdown_revision(pair) != revision:
            raise ValueError("Queued Markdown checksum mismatch")
        directory = f"{prefix}/emails/{quote(str(record_id), safe='')}/{revision}"
        files = {k: f"{directory}/{name}.md" for k, name in
                 (("markdown", "reply"), ("context_markdown", "context")) if k in pair}
        identity = {"record": record_id, "revision": revision}
        pointer = {"bucket": bucket, "files": files}
        if not db.email_markdown_archives.find_one({"_id": identity, **pointer}, {"_id": 1}):
            for field, key in files.items():
                s3.put_object(Bucket=bucket, Key=key, Body=pair[field].encode("utf-8"),
                              ContentType="text/markdown; charset=utf-8", ServerSideEncryption="AES256")
            db.email_markdown_archives.update_one({"_id": identity}, {"$set": pointer}, upsert=True)
            uploaded += 1
        if revision == markdown_revision(current):
            current_pointer = {**pointer, "revision": revision}

    # Remove the historical inline Markdown only after every revision for this
    # record has an S3 object and archive index.
    unset = {f"markdown_outbox.{revision}": "" for revision in pending}
    if current:
        unset.update({"generated_reply.markdown": "", "generated_reply.context_markdown": ""})
    update = {"$unset": unset} if unset else {}
    if current_pointer:
        update["$set"] = {"generated_reply.markdown_s3": current_pointer}
    if update:
        db.client_emails.update_one({"_id": record_id}, update)
    return uploaded


def archive_batch(db, s3, bucket, prefix, limit=100, *, markdown=False):
    checkpoint = "client_email_markdown_scan" if markdown else CHECKPOINT
    state = db.scheduler_state.find_one({"_id": checkpoint}) or {}
    after = state.get("after")
    query = {"_id": {"$gt": after}} if after is not None else {}
    collection = db.client_emails if markdown else db.requirements
    archive = archive_email_markdown if markdown else archive_requirement
    if markdown:
        query["$or"] = [{"generated_reply.markdown": {"$exists": True}},
                        {"generated_reply.context_markdown": {"$exists": True}},
                        {"markdown_outbox": {"$exists": True, "$ne": {}}}]
    batch = list(collection.find(query, {"_id": 1}).sort("_id", 1).limit(limit))
    uploaded = failed = 0
    for doc in batch:
        try:
            uploaded += archive(doc["_id"], db, s3, bucket, prefix)
        except Exception:
            failed += 1
            logger.exception("Unable to archive %s record %s", checkpoint, doc["_id"])
    # Even a permanently failing item must not block other clients' briefs.
    following = batch[-1]["_id"] if len(batch) == limit else None
    db.scheduler_state.update_one({"_id": checkpoint}, {"$set": {"after": following}}, upsert=True)
    if failed:
        kind = "Markdown" if markdown else "requirement"
        raise RuntimeError(f"{failed} {kind} archive writes failed and will be revisited on the next sweep")
    return {"scanned": len(batch), "uploaded": uploaded}


@celery_app.task(name="app.tasks.requirement_archive.sync_requirements")
def sync_requirements():
    import boto3

    settings = get_settings()
    bucket = settings.REQUIREMENT_S3_BUCKET.strip()
    prefix = settings.REQUIREMENT_S3_PREFIX.strip("/")
    if not bucket or not prefix:
        raise ValueError("Configure REQUIREMENT_S3_BUCKET and REQUIREMENT_S3_PREFIX")
    s3 = boto3.client("s3", region_name=settings.S3_REGION)
    _require_atlas_uri(settings.MONGODB_URL)
    with MongoClient(settings.MONGODB_URL) as client:
        return archive_batch(client[settings.MONGODB_DB_NAME], s3, bucket, prefix)


@celery_app.task(name="app.tasks.requirement_archive.sync_markdown")
def sync_markdown():
    import boto3

    settings = get_settings()
    prefix = settings.MARKDOWN_S3_PREFIX.strip("/")
    if not prefix or not settings.MARKDOWN_S3_BUCKET.strip():
        raise ValueError("Configure MARKDOWN_S3_BUCKET and MARKDOWN_S3_PREFIX")
    _require_atlas_uri(settings.MONGODB_URL)
    with MongoClient(settings.MONGODB_URL) as client:
        return archive_batch(client[settings.MONGODB_DB_NAME], boto3.client("s3", region_name=settings.S3_REGION),
                             settings.MARKDOWN_S3_BUCKET, prefix, markdown=True)
