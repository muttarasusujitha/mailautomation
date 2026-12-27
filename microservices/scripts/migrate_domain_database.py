"""Dry-run or copy one domain's Mongo collections into its service database.

The command is deliberately non-destructive: it upserts documents by ``_id``,
never deletes source data, and verifies counts after an apply. It does not change
application configuration or cut over traffic; callers must be moved to owner
APIs and a write pause must be planned separately.
"""
import argparse
import hashlib
import os
import sys

from bson import BSON
from pymongo import MongoClient, ReplaceOne


DOMAIN_COLLECTIONS = {
    "auth": ("admin_settings",),
    "client-requirements": ("requirements", "customers", "deleted_requirements", "automation_settings"),
    "automation": ("automations",),
    "journey": ("journeys",),
    "trainer": (
        "trainers", "trainer_profiles", "trainer_memberships", "partner_opportunities", "trainer_opportunity_interests",
        "shortlists", "trainer_date_reservations", "trainer_slots", "profile_enhancements",
        "finance_approvals", "trainer_logistics_queries",
    ),
    "resume-evidence": ("resume_uploads",),
    "email": (
        "email_logs", "client_emails", "email_send_locks", "gmail_oauth_states", "gmail_sync_runs",
        "gmail_watch", "mail_send_cooldowns", "business_excel_sync",
        "trainer_question_queries",
    ),
    "linkedin": ("client_leads", "trainer_profile_leads", "lead_bots", "lead_search_retries", "lead_search_runs", "outreach_profiles"),
    "intelligence": ("ai_usage_logs", "email_analysis"),
    "notification": (
        "whatsapp_logs",
        "teams_logs",
        "offline_coordination_tasks",
        "trainer_whatsapp_groups",
    ),
    "curriculum": ("toc_generations", "toc_knowledge"),
    "lab-cost": ("lab_cost_requests", "lab_cost_quotes", "lab_pricing_catalogs", "ai_pricing_evidence"),
    "purchase-order": ("purchase_orders",),
    "invoice": ("invoices",),
    "learning": (
        "learning_courses", "learning_learners", "learning_assessments", "learning_submissions",
        "learning_assessment_status", "learning_attempt_counters", "learning_assessment_jobs",
        "learning_documents", "learning_assessment_files.files", "learning_assessment_files.chunks",
        "learning_course_documents.files", "learning_course_documents.chunks",
    ),
    "interview": (
        "interview_reminders", "interview_meeting_notes", "trainer_slot_responses", "slots",
    ),
    "travel": ("travel_booking_tasks",),
    "voice-assistant": ("voice_ai_notes", "voice_ai_tasks"),
    "human-review": ("human_review_queue",),
    "client-billing": ("client_subscriptions", "client_portal_webhook_events"),
    "cost-ledger": ("expense_logs",),
    "agent-control": ("agent_decisions",),
    "scheduler": ("scheduler_state", "requirement_archives", "email_markdown_archives"),
    "workflow-orchestrator": ("workflow_runs",),
}


def id_fingerprint(collection):
    """Return a bounded-memory fingerprint of a collection's document IDs."""
    xor_value = 0
    sum_value = 0
    count = 0
    for row in collection.find({}, {"_id": 1}).batch_size(1000):
        digest = hashlib.blake2b(BSON.encode({"_id": row["_id"]}), digest_size=16).digest()
        value = int.from_bytes(digest, "big")
        xor_value ^= value
        sum_value = (sum_value + value) % (1 << 128)
        count += 1
    return count, xor_value, sum_value


def audit_collection_owners(source_names):
    """Report unmapped or multiply mapped collections without reading documents."""
    owners = {}
    for service, collections in DOMAIN_COLLECTIONS.items():
        for name in collections:
            owners.setdefault(name, []).append(service)

    problems = False
    for name in sorted(source_names):
        if name.startswith("system."):
            continue
        assigned = owners.get(name, [])
        if len(assigned) != 1:
            label = "UNMAPPED" if not assigned else "MULTIPLE OWNERS: " + ", ".join(assigned)
            print(f"{name}: {label}")
            problems = True
        else:
            print(f"{name}: {assigned[0]}")
    if problems:
        print("Collection ownership audit failed; resolve every unmapped or multi-owner collection before copying.", file=sys.stderr)
        return 1
    print("Collection ownership audit passed. This checks names only, not runtime access paths or cutover readiness.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", nargs="?", choices=sorted(DOMAIN_COLLECTIONS))
    parser.add_argument(
        "--audit-source", action="store_true",
        help="read source collection names and verify each has exactly one migration owner",
    )
    parser.add_argument("--apply", action="store_true", help="copy/upsert data; default only reports counts")
    parser.add_argument(
        "--source-write-paused",
        action="store_true",
        help="confirm writes to the source domain are paused for a consistent copy",
    )
    args = parser.parse_args()
    if args.audit_source and args.apply:
        parser.error("--audit-source is read-only and cannot be combined with --apply")

    mongo_url = os.getenv("MONGODB_ATLAS_URL") or os.getenv("MONGODB_URL")
    source_name = os.getenv("DOMAIN_SOURCE_DB", "trainersync")
    target_name = os.getenv("DOMAIN_TARGET_DB", "")
    if not mongo_url:
        print("Set MONGODB_ATLAS_URL (or MONGODB_URL) in the environment.", file=sys.stderr)
        return 2
    if not args.audit_source and not args.service:
        parser.error("provide a service name or --audit-source")
    if not args.audit_source and not target_name:
        print("Set DOMAIN_TARGET_DB to the isolated service database name.", file=sys.stderr)
        return 2
    if not args.audit_source and source_name == target_name:
        print("Source and target database names must differ.", file=sys.stderr)
        return 2
    if args.apply and not args.source_write_paused:
        print(
            "Refusing an online copy: pause writes to this domain, then rerun with --source-write-paused.",
            file=sys.stderr,
        )
        return 2

    client = MongoClient(mongo_url, serverSelectionTimeoutMS=15000)
    try:
        client.admin.command("ping")
        source = client[source_name]
        if args.audit_source:
            return audit_collection_owners(source.list_collection_names())
        target = client[target_name]
        collections = DOMAIN_COLLECTIONS[args.service]
        source_names = set(source.list_collection_names())
        copied = 0
        mismatches = []
        for name in collections:
            source_collection = source[name]
            target_collection = target[name]
            before = source_collection.count_documents({})
            target_before = target_collection.count_documents({})
            print(f"{name}: source={before}, target_before={target_before}")
            if args.apply and before:
                operations = []
                for document in source_collection.find({}).batch_size(500):
                    operations.append(ReplaceOne({"_id": document["_id"]}, document, upsert=True))
                    if len(operations) >= 500:
                        target_collection.bulk_write(operations, ordered=False)
                        copied += len(operations)
                        operations.clear()
                if operations:
                    target_collection.bulk_write(operations, ordered=False)
                    copied += len(operations)
            if args.apply:
                # Preserve source indexes after data is copied. The destination
                # remains untouched beyond upserts and index creation.
                if name in source_names:
                    index_models = []
                    for index in source_collection.list_indexes():
                        if index.get("name") == "_id_":
                            continue
                        options = {
                            key: value
                            for key, value in index.items()
                            if key not in {"key", "name", "ns", "v"}
                        }
                        index_models.append((index["key"], index["name"], options))
                    for keys, index_name, options in index_models:
                        target_collection.create_index(keys, name=index_name, **options)

                source_fingerprint = id_fingerprint(source_collection)
                target_fingerprint = id_fingerprint(target_collection)
                source_after = source_collection.count_documents({})
                after = target_collection.count_documents({})
                print(
                    f"{name}: source_after={source_after}, target_after={after}, "
                    f"ids_match={source_fingerprint == target_fingerprint}"
                )
                if source_fingerprint != target_fingerprint:
                    mismatches.append(name)
        if not args.apply:
            print("Dry-run only. No data changed; coordinate ownership migration and write pause before --apply.")
            return 0
        if mismatches:
            print("ID verification failed for: " + ", ".join(mismatches), file=sys.stderr)
            return 1
        print(f"Copied/upserted {copied} documents. Source data was retained; application settings were not changed.")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
