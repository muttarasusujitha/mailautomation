"""Mirror saved client briefs into S3, including briefs created before this task existed."""
import hashlib
import logging
from urllib.parse import quote

import httpx
from bson import ObjectId, json_util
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


def _archive_record_id(record_id):
    try:
        return ObjectId(str(record_id))
    except Exception:
        return record_id


def archive_requirement_document(doc, db, s3, bucket, prefix):
    index = db.requirement_archives
    record_id = _archive_record_id(doc.get("_id"))
    previous = index.find_one({"_id": record_id})
    brief = {name: doc[name] for name in BRIEF_FIELDS if name in doc}
    metadata = doc.get("metadata") or {}
    if not (brief.get("client_requirement_text") or brief.get("original_body")) and isinstance(metadata, dict):
        if metadata.get("original_body"):
            brief["original_body"] = metadata["original_body"]
    body = json_util.dumps(brief, sort_keys=True, ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    identity = quote(str(doc.get("requirement_id") or record_id), safe="")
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


def archive_requirement(record_id, db, s3, bucket, prefix):
    """Compatibility helper for local callers; scheduled scans use the owner API."""
    projection = dict.fromkeys((*BRIEF_FIELDS, "metadata.original_body"), 1)
    doc = db.requirements.find_one({"_id": record_id}, projection)
    if doc is None:
        return False
    doc["_id"] = record_id
    return archive_requirement_document(doc, db, s3, bucket, prefix)


def _requirement_archive_batch(after_id, limit):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise ValueError("INTERNAL_SERVICE_TOKEN is required for requirement archive reads")
    url = f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/archive-candidates"
    try:
        with httpx.Client(timeout=30) as client:
            response = client.get(
                url,
                params={"after_id": str(after_id or ""), "limit": limit},
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError("Client requirements service returned an invalid archive batch")
        return items
    except httpx.HTTPError as exc:
        raise RuntimeError("Client requirements service archive API is unavailable") from exc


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


def _email_markdown_archive_batch(after_id, limit):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise ValueError("INTERNAL_SERVICE_TOKEN is required for Markdown archive reads")
    url = f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/markdown-archive/candidates"
    try:
        with httpx.Client(timeout=30) as client:
            response = client.get(
                url,
                params={"after_id": str(after_id or ""), "limit": limit},
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError("Email service returned an invalid Markdown archive batch")
        return items
    except httpx.HTTPError as exc:
        raise RuntimeError("Email service Markdown archive API is unavailable") from exc


def archive_email_markdown_document(record_id, doc, db, s3, bucket, prefix):
    pending = doc.get("markdown_outbox") or {}
    current = {key: value for key, value in (doc.get("generated_reply") or {}).items()
               if key in {"markdown", "context_markdown"} and isinstance(value, str) and value}
    revisions = dict(pending)
    if current:
        revisions[markdown_revision(current)] = current
    uploaded = 0
    archived_revisions = []
    current_pointer = None
    for revision, pair in revisions.items():
        if not isinstance(pair, dict) or markdown_revision(pair) != revision:
            raise ValueError("Queued Markdown checksum mismatch")
        directory = f"{prefix}/emails/{quote(str(record_id), safe='')}/{revision}"
        files = {key: f"{directory}/{name}.md" for key, name in
                 (("markdown", "reply"), ("context_markdown", "context")) if key in pair}
        identity = {"record": str(record_id), "revision": revision}
        pointer = {"bucket": bucket, "files": files}
        if not db.email_markdown_archives.find_one({"_id": identity, **pointer}, {"_id": 1}):
            for field, key in files.items():
                s3.put_object(Bucket=bucket, Key=key, Body=pair[field].encode("utf-8"),
                              ContentType="text/markdown; charset=utf-8", ServerSideEncryption="AES256")
            db.email_markdown_archives.update_one({"_id": identity}, {"$set": pointer}, upsert=True)
            uploaded += 1
        archived_revisions.append(revision)
        if current and revision == markdown_revision(current):
            current_pointer = {**pointer, "revision": revision}

    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise ValueError("INTERNAL_SERVICE_TOKEN is required to finalize Markdown archives")
    url = f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/markdown-archive/complete"
    try:
        with httpx.Client(timeout=30) as client:
            response = client.post(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={
                    "record_id": str(record_id),
                    "archived_revisions": archived_revisions,
                    "current_pointer": current_pointer,
                },
            )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError("Email service rejected Markdown archive completion") from exc
    return uploaded


def archive_batch(db, s3, bucket, prefix, limit=100, *, markdown=False):
    checkpoint = "client_email_markdown_scan" if markdown else CHECKPOINT
    state = db.scheduler_state.find_one({"_id": checkpoint}) or {}
    after = state.get("after")
    if markdown:
        batch = _email_markdown_archive_batch(after, limit)
    else:
        batch = _requirement_archive_batch(after, limit)
    uploaded = failed = 0
    for item in batch:
        try:
            if markdown:
                document = item.get("document") if isinstance(item, dict) else None
                record_id = item.get("record_id") if isinstance(item, dict) else ""
                if not isinstance(document, dict) or not record_id:
                    raise ValueError("Email service returned an invalid Markdown archive record")
                uploaded += archive_email_markdown_document(record_id, document, db, s3, bucket, prefix)
            else:
                document = item.get("document") if isinstance(item, dict) else None
                if not isinstance(document, dict) or not item.get("record_id"):
                    raise ValueError("Client requirements service returned an invalid archive record")
                uploaded += archive_requirement_document(document, db, s3, bucket, prefix)
        except Exception:
            failed += 1
            record_id = item.get("record_id") if isinstance(item, dict) else item.get("_id")
            logger.exception("Unable to archive %s record %s", checkpoint, record_id)
    # Even a permanently failing item must not block other clients' briefs.
    if len(batch) == limit:
        following = batch[-1].get("record_id") if markdown else batch[-1].get("record_id")
    else:
        following = None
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
