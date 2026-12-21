"""Create learner namespaces and minimal verifier RoleBindings from a CSV roster.

Usage: python provision_namespaces.py learners.csv --context <explicit-kubectl-context>
The script never deletes resources and requires an explicit cluster context.
"""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

SERVICE_ACCOUNT_NAMESPACE = "trainersync-system"
SERVICE_ACCOUNT_NAME = "trainersync-kubernetes-verifier"
SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")


def namespace_for(course_id: str, learner_id: str) -> str:
    digest = hashlib.sha256(f"{course_id}:{learner_id}".encode("utf-8")).hexdigest()[:20]
    return "tscap-" + digest


def resource_document(namespace: str) -> dict:
    return {"apiVersion": "v1", "kind": "List", "items": [
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role",
         "metadata": {"name": "trainersync-capstone-readonly", "namespace": namespace},
         "rules": [
             {"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get"]},
             {"apiGroups": [""], "resources": ["services", "endpoints"], "verbs": ["get"]},
             {"apiGroups": ["batch"], "resources": ["jobs"], "verbs": ["get"]},
             {"apiGroups": ["networking.k8s.io"], "resources": ["ingresses"], "verbs": ["get"]},
         ]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
         "metadata": {"name": "trainersync-capstone-readonly", "namespace": namespace},
         "subjects": [{"kind": "ServiceAccount", "name": SERVICE_ACCOUNT_NAME,
                       "namespace": SERVICE_ACCOUNT_NAMESPACE}],
         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                     "name": "trainersync-capstone-readonly"}},
    ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roster", type=Path, help="CSV with course_id and learner_id columns")
    parser.add_argument("--context", required=True, help="Explicit kubectl context to target")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.:/@-]{1,200}", args.context):
        parser.error("context contains unsupported characters")
    if not args.roster.is_file():
        parser.error("roster CSV does not exist")

    with args.roster.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not {"course_id", "learner_id"}.issubset(reader.fieldnames or []):
            parser.error("CSV must have course_id and learner_id columns")
        rows = list(reader)
    if not 1 <= len(rows) <= 500:
        parser.error("CSV must contain 1 to 500 learners")

    work = []
    seen = set()
    for row in rows:
        course_id = (row.get("course_id") or "").strip()
        learner_id = (row.get("learner_id") or "").strip()
        if not SAFE_ID.fullmatch(course_id) or not SAFE_ID.fullmatch(learner_id):
            parser.error("CSV contains an empty or invalid course_id/learner_id")
        namespace = namespace_for(course_id, learner_id)
        if namespace in seen:
            parser.error("CSV contains a duplicate course/learner pair")
        seen.add(namespace)
        work.append(namespace)

    print(f"Target context: {args.context}")
    print(f"Will create or update read-only access for {len(work)} learner namespaces.")
    if input("Type APPLY to continue: ").strip() != "APPLY":
        print("No changes made.")
        return 1

    for namespace in work:
        context = ["--context", args.context]
        created = subprocess.run(["kubectl", *context, "create", "namespace", namespace,
            "--dry-run=client", "-o", "json"], check=True, capture_output=True, text=True)
        subprocess.run(["kubectl", *context, "apply", "-f", "-"], input=created.stdout,
            check=True, text=True)
        for resource in resource_document(namespace)["items"]:
            subprocess.run(["kubectl", *context, "apply", "-f", "-"],
                input=json.dumps(resource), check=True, text=True)
        print(f"Prepared {namespace}")
    print("Namespace setup complete. No learner workloads were deployed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
