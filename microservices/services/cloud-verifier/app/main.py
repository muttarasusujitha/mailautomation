"""Read-only AWS and Azure checks scoped to one learner's sandbox."""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import time
from datetime import date, timedelta
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="TrainerSync cloud verifier", docs_url=None, redoc_url=None)
AWS_CHECKS = {"aws_ec2_instance_state", "aws_eks_cluster_state", "aws_rds_instance_state", "aws_cost_by_tags"}
AZURE_CHECKS = {"azure_resource_provisioned", "azure_vm_power_state", "azure_cost_by_resource_group"}
AZURE_API_VERSIONS = {
    "microsoft.compute/virtualmachines": "2024-07-01",
    "microsoft.network/networkinterfaces": "2024-05-01",
    "microsoft.network/networksecuritygroups": "2024-05-01",
    "microsoft.storage/storageaccounts": "2023-05-01",
    "microsoft.containerservice/managedclusters": "2024-05-01",
}


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    title: str = Field(min_length=1, max_length=120)
    provider: Literal["aws", "azure"]
    check_type: str
    resource_id: str = Field(min_length=3, max_length=500)
    expected_state: str = Field(default="", max_length=80)
    budget_limit: float | None = Field(default=None, strict=True, gt=0, le=1000000000)
    budget_currency: str = Field(default="", pattern=r"^[A-Z]{3}$")
    period_start: date | None = None
    period_end: date | None = None


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str = Field(min_length=1, max_length=120)
    learner_id: str = Field(min_length=1, max_length=120)
    namespace: str = Field(pattern=r"^tscap-[a-f0-9]{20}$")
    # These bindings are loaded from the LMS-owned learner record by the
    # authenticated trainer service. They are never accepted from an upload.
    aws_access: dict | None = None
    azure_access: dict | None = None
    checks: list[Check] = Field(min_length=1, max_length=20)


class AwsAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_arn: str = Field(pattern=r"^arn:aws:iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,500}$")
    account_id: str = Field(pattern=r"^\d{12}$")
    region: str = Field(pattern=r"^[a-z]{2}(?:-gov)?-[a-z]+-\d$", max_length=30)
    external_id: str = Field(min_length=2, max_length=1224)


class AzureAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(pattern=r"^[A-Fa-f0-9-]{36}$")
    subscription_id: str = Field(pattern=r"^[A-Fa-f0-9-]{36}$")
    resource_group: str = Field(pattern=r"^tscap-[a-f0-9]{20}$", max_length=80)


def learner_namespace(course_id: str, learner_id: str) -> str:
    digest = hashlib.sha256(f"{course_id}:{learner_id}".encode("utf-8")).hexdigest()[:20]
    return "tscap-" + digest


@app.get("/health")
def health():
    token_ready = len(os.getenv("CLOUD_VERIFIER_TOKEN", "")) >= 32
    service_principal_ready = all(os.getenv(key, "").strip() for key in
        ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"))
    managed_identity_ready = bool(os.getenv("IDENTITY_ENDPOINT") or os.getenv("MSI_ENDPOINT"))
    azure_identity_ready = service_principal_ready or managed_identity_ready
    return {"status": "ready" if token_ready else "blocked", "read_only": True,
        "aws_scope_mode": "per_learner_assume_role; source identity checked at AssumeRole time",
        "azure_identity_configured": azure_identity_ready, "azure_scope_mode": "per_learner_subscription"}


@app.post("/internal/v1/check")
def check_cloud(payload: CheckRequest, authorization: str = Header(default="")):
    token = os.getenv("CLOUD_VERIFIER_TOKEN", "")
    if len(token) < 32 or not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(401, "Cloud verifier authorization failed")
    if payload.namespace != learner_namespace(payload.course_id, payload.learner_id):
        raise HTTPException(403, "Sandbox namespace does not belong to this learner and course")
    if len({row.id for row in payload.checks}) != len(payload.checks):
        raise HTTPException(400, "Cloud check IDs must be unique")
    try:
        aws_access = AwsAccess.model_validate(payload.aws_access) if payload.aws_access else None
        azure_access = AzureAccess.model_validate(payload.azure_access) if payload.azure_access else None
    except Exception as exc:
        raise HTTPException(400, "Invalid learner cloud access profile") from exc
    if azure_access and azure_access.resource_group != payload.namespace:
        raise HTTPException(403, "Azure resource group must be the learner's deterministic sandbox")
    allowed_aws_accounts = {value.strip() for value in os.getenv("AWS_VERIFIER_ALLOWED_ACCOUNT_IDS", "").split(",") if value.strip()}
    allowed_azure_subscriptions = {value.strip().lower() for value in os.getenv("AZURE_VERIFIER_ALLOWED_SUBSCRIPTION_IDS", "").split(",") if value.strip()}
    allowed_azure_tenants = {value.strip().lower() for value in os.getenv("AZURE_VERIFIER_ALLOWED_TENANT_IDS", "").split(",") if value.strip()}
    aws_requested = any(row.provider == "aws" for row in payload.checks)
    azure_requested = any(row.provider == "azure" for row in payload.checks)
    if aws_requested and aws_access and aws_access.account_id not in allowed_aws_accounts:
        raise HTTPException(403, "AWS account is not on the cloud verifier allowlist")
    if azure_requested and azure_access and (azure_access.subscription_id.lower() not in allowed_azure_subscriptions or
            azure_access.tenant_id.lower() not in allowed_azure_tenants):
        raise HTTPException(403, "Azure tenant or subscription is not on the cloud verifier allowlist")
    for row in payload.checks:
        allowed = AWS_CHECKS if row.provider == "aws" else AZURE_CHECKS
        if row.check_type not in allowed:
            raise HTTPException(400, "Unsupported read-only cloud check")
        is_cost = row.check_type in {"aws_cost_by_tags", "azure_cost_by_resource_group"}
        if is_cost:
            if (row.budget_limit is None or not math.isfinite(row.budget_limit) or
                    not row.budget_currency or not row.period_start or not row.period_end or
                    row.period_end <= row.period_start or
                    row.period_start < date.today() - timedelta(days=730) or
                    row.period_end >= date.today() or row.expected_state):
                raise HTTPException(400, "Cost checks need a positive budget, currency, past date range up to two years, and no expected_state")
            if row.provider == "aws" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", row.resource_id):
                raise HTTPException(400, "AWS cost checks need a safe TrainerSyncResourceName tag value")
            if row.provider == "azure" and row.resource_id != "learner_resource_group":
                raise HTTPException(400, "Azure cost checks are scoped to the learner resource group")
        elif row.budget_limit is not None or row.budget_currency or row.period_start or row.period_end or not row.expected_state:
            raise HTTPException(400, "State checks need expected_state and cannot include budget fields")
    results = []
    aws_session = None
    for row in payload.checks:
        started = time.monotonic()
        try:
            if row.provider == "aws" and aws_access is None:
                raise RuntimeError("This learner has no approved AWS read-only role mapping")
            if row.provider == "azure" and azure_access is None:
                raise RuntimeError("This learner has no approved Azure subscription mapping")
            if row.check_type == "aws_cost_by_tags":
                if aws_session is None:
                    aws_session = _aws_session(aws_access)
                amount, currency, evidence = _check_aws_cost(row, payload.course_id, payload.learner_id, aws_session)
                observed = f"{amount:.4f} {currency}"
                currency_matches = currency == row.budget_currency
                passed = currency_matches and amount <= row.budget_limit
            elif row.check_type == "azure_cost_by_resource_group":
                amount, currency, evidence = _check_azure_cost(row, azure_access)
                observed = f"{amount:.4f} {currency}"
                currency_matches = currency == row.budget_currency
                passed = currency_matches and amount <= row.budget_limit
            elif row.provider == "aws":
                if aws_session is None:
                    aws_session = _aws_session(aws_access)
                observed, evidence = _check_aws(row, payload.course_id, payload.learner_id, aws_session)
                passed = observed.casefold() == row.expected_state.casefold()
            else:
                observed, evidence = _check_azure(row, azure_access)
                passed = observed.casefold() == row.expected_state.casefold()
            results.append({"id": row.id, "title": row.title, "provider": row.provider,
                "status": "passed" if passed else "failed", "observed": observed,
                "evidence": evidence, "budget_limit": row.budget_limit, "budget_currency": row.budget_currency,
                "duration_ms": min(int((time.monotonic() - started) * 1000), 30000),
                "finding": None if passed else {"code": ("CLOUD_COST_CURRENCY_MISMATCH" if row.budget_limit is not None and not currency_matches else "CLOUD_COST_BUDGET_EXCEEDED") if row.budget_limit is not None else f"{row.provider.upper()}_STATE_MISMATCH", "severity": "high",
                    "summary": (f"Observed billing currency {currency!r} does not match approved currency {row.budget_currency!r}." if row.budget_limit is not None and not currency_matches else f"Observed spend {observed}; approved maximum is {row.budget_limit} {row.budget_currency}." if row.budget_limit is not None else f"Observed state {observed!r}; expected {row.expected_state!r}."),
                    "next_step": ("Review the learner-scoped billing report, date window and approved budget." if row.budget_limit is not None else "Inspect the named resource in the learner sandbox and compare its live configuration with the assessment requirement.")}})
        except Exception as exc:
            results.append({"id": row.id, "title": row.title, "provider": row.provider, "status": "error",
                "observed": None, "evidence": f"Live provider check unavailable: {type(exc).__name__}",
                "duration_ms": min(int((time.monotonic() - started) * 1000), 30000),
                "finding": {"code": f"{row.provider.upper()}_VERIFIER_ERROR", "severity": "error",
                    "summary": "The provider did not return a reliable live result; this is not a pass.",
                    "next_step": "Check verifier identity, read-only permissions, resource scope, and provider API availability; then rerun."}})
    return {"status": "completed", "namespace": payload.namespace, "results": results}


def _aws_session(access: AwsAccess):
    role_arn = access.role_arn.strip()
    account_id = access.account_id.strip()
    region = access.region.strip()
    role_match = re.fullmatch(r"arn:aws:iam::(\d{12}):role/([A-Za-z0-9+=,.@_/-]{1,500})", role_arn)
    if not re.fullmatch(r"\d{12}", account_id) or not role_match or role_match.group(1) != account_id:
        raise RuntimeError("AWS read-only role or expected account is not configured")
    if account_id not in {value.strip() for value in os.getenv("AWS_VERIFIER_ALLOWED_ACCOUNT_IDS", "").split(",") if value.strip()}:
        raise PermissionError("AWS account is not on the cloud verifier allowlist")
    import boto3
    from botocore.config import Config
    client_config = Config(connect_timeout=5, read_timeout=12, retries={"max_attempts": 2, "mode": "standard"})
    sts = boto3.client("sts", region_name=region, config=client_config)
    response = sts.assume_role(RoleArn=role_arn, RoleSessionName="TrainerSyncAssessmentReadOnly",
        DurationSeconds=900, ExternalId=access.external_id)
    credentials = response["Credentials"]
    assumed = boto3.Session(aws_access_key_id=credentials["AccessKeyId"],
        aws_secret_access_key=credentials["SecretAccessKey"], aws_session_token=credentials["SessionToken"], region_name=region)
    identity = assumed.client("sts", config=client_config).get_caller_identity()
    role_name = role_match.group(2).rsplit("/", 1)[-1]
    assumed_arn_prefix = f"arn:aws:sts::{account_id}:assumed-role/{role_name}/"
    if identity.get("Account") != account_id or not identity.get("Arn", "").startswith(assumed_arn_prefix):
        raise PermissionError("Assumed AWS role identity did not match the configured account and role")
    return assumed, client_config


def _check_aws_cost(check: Check, course_id: str, learner_id: str, aws_session):
    """Read actual cost filtered to this learner's active allocation tags."""
    if os.getenv("AWS_COST_ALLOCATION_TAGS_ACTIVE", "").strip().casefold() != "true":
        raise RuntimeError("AWS cost allocation tags have not been confirmed active")
    from botocore.config import Config
    session, _ = aws_session
    client = session.client("ce", region_name="us-east-1", config=Config(
        connect_timeout=5, read_timeout=20, retries={"max_attempts": 2, "mode": "standard"}))
    response = client.get_cost_and_usage(
        TimePeriod={"Start": check.period_start.isoformat(), "End": check.period_end.isoformat()},
        Granularity="DAILY", Metrics=["UnblendedCost"],
        Filter={"And": [
            {"Tags": {"Key": "TrainerSyncCourseId", "Values": [course_id]}},
            {"Tags": {"Key": "TrainerSyncLearnerId", "Values": [learner_id]}},
            {"Tags": {"Key": "TrainerSyncResourceName", "Values": [check.resource_id]}},
        ]},
    )
    periods = response.get("ResultsByTime") or []
    if not periods:
        raise RuntimeError("AWS Cost Explorer returned no cost periods; billing evidence is unavailable")
    totals = [period.get("Total", {}).get("UnblendedCost", {}) for period in periods]
    currencies = {str(total.get("Unit") or "").upper() for total in totals if total}
    if len(currencies) != 1 or "" in currencies:
        raise RuntimeError("AWS Cost Explorer did not return one consistent billing currency")
    amounts = [float(total.get("Amount")) for total in totals]
    if not all(math.isfinite(amount) and amount >= 0 for amount in amounts):
        raise RuntimeError("AWS Cost Explorer returned an invalid amount")
    currency = currencies.pop()
    amount = sum(amounts)
    evidence = (f"AWS Cost Explorer UnblendedCost for learner-tagged resources "
        f"{check.period_start} to {check.period_end} (end date exclusive): {amount:.4f} {currency}; "
        f"budget {check.budget_limit:.4f} {check.budget_currency}.")
    return amount, currency, evidence


def _azure_credential(tenant_id: str):
    tenant_id = tenant_id.strip().lower()
    client_id = os.getenv("AZURE_CLIENT_ID", "").strip()
    client_secret = os.getenv("AZURE_CLIENT_SECRET", "").strip()
    if client_id and client_secret:
        from azure.identity import ClientSecretCredential
        return ClientSecretCredential(tenant_id=tenant_id, client_id=client_id, client_secret=client_secret)
    platform_tenant = os.getenv("AZURE_TENANT_ID", "").strip().lower()
    if platform_tenant and platform_tenant != tenant_id:
        raise RuntimeError("Cross-tenant Azure verification requires the approved multi-tenant service principal")
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential(exclude_interactive_browser_credential=True,
        exclude_shared_token_cache_credential=True, exclude_visual_studio_code_credential=True,
        exclude_azure_cli_credential=True, exclude_azure_powershell_credential=True,
        exclude_developer_cli_credential=True)


def _check_azure_cost(check: Check, access: AzureAccess):
    """Read actual cost at this learner's dedicated Azure resource-group scope."""
    subscription = access.subscription_id.strip()
    namespace = access.resource_group
    credential = _azure_credential(access.tenant_id)
    token = credential.get_token("https://management.azure.com/.default").token
    scope = f"/subscriptions/{subscription}/resourceGroups/{namespace}"
    endpoint = ("https://management.azure.com" + scope +
        "/providers/Microsoft.CostManagement/query?api-version=2026-06-01")
    body = {
        "type": "ActualCost", "timeframe": "Custom",
        "timePeriod": {"from": check.period_start.isoformat(), "to": check.period_end.isoformat()},
        "dataset": {"granularity": "None", "aggregation": {
            "totalCost": {"name": "PreTaxCost", "function": "Sum"}}},
    }
    import json
    import urllib.error
    import urllib.request
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Azure Cost Management could not return scoped billing data") from exc
    properties = result.get("properties") or {}
    columns = [str(item.get("name") or "") for item in properties.get("columns", [])]
    rows = properties.get("rows") or []
    if not rows or "PreTaxCost" not in columns or "Currency" not in columns:
        raise RuntimeError("Azure Cost Management returned no usable scoped billing data")
    amount_index, currency_index = columns.index("PreTaxCost"), columns.index("Currency")
    if any(len(row) <= max(amount_index, currency_index) for row in rows):
        raise RuntimeError("Azure Cost Management returned a malformed billing row")
    currencies = {str(row[currency_index] or "").upper() for row in rows}
    amounts = [float(row[amount_index]) for row in rows]
    if len(currencies) != 1 or "" in currencies or not all(math.isfinite(value) and value >= 0 for value in amounts):
        raise RuntimeError("Azure Cost Management returned invalid amounts or mixed currencies")
    currency = currencies.pop()
    amount = sum(amounts)
    evidence = (f"Azure Cost Management ActualCost for learner resource group {namespace} "
        f"{check.period_start} to {check.period_end}: {amount:.4f} {currency}; "
        f"budget {check.budget_limit:.4f} {check.budget_currency}.")
    return amount, currency, evidence


def _owned(tags, course_id: str, learner_id: str):
    values = {item.get("Key"): item.get("Value") for item in (tags or []) if isinstance(item, dict)}
    return values.get("TrainerSyncCourseId") == course_id and values.get("TrainerSyncLearnerId") == learner_id


def _resource_owned(tags, course_id: str, learner_id: str, logical_name: str):
    values = {item.get("Key"): item.get("Value") for item in (tags or []) if isinstance(item, dict)}
    return (_owned(tags, course_id, learner_id) and
        values.get("TrainerSyncResourceName") == logical_name)


def _check_aws(check: Check, course_id: str, learner_id: str, aws_session):
    session, client_config = aws_session
    resource_id = check.resource_id
    if check.check_type == "aws_ec2_instance_state":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", resource_id):
            raise ValueError("Expected a safe TrainerSyncResourceName tag")
        items = session.client("ec2", config=client_config).describe_instances(Filters=[
            {"Name": "tag:TrainerSyncCourseId", "Values": [course_id]},
            {"Name": "tag:TrainerSyncLearnerId", "Values": [learner_id]},
            {"Name": "tag:TrainerSyncResourceName", "Values": [resource_id]},
        ]).get("Reservations", [])
        instances = [item for reservation in items for item in reservation.get("Instances", [])]
        if len(instances) != 1 or not _resource_owned(instances[0].get("Tags"), course_id, learner_id, resource_id):
            raise PermissionError("EC2 logical resource is missing or not uniquely tagged for this learner sandbox")
        instance = instances[0]
        state = str(instance.get("State", {}).get("Name", "unknown"))
        return state, f"EC2 {instance.get('InstanceId')}: live state={state}"
    if check.check_type == "aws_eks_cluster_state":
        eks = session.client("eks", config=client_config)
        matches = []
        paginator = eks.get_paginator("list_clusters")
        for page in paginator.paginate():
            for name in page.get("clusters", []):
                cluster = eks.describe_cluster(name=name).get("cluster", {})
                tags = [{"Key": key, "Value": value} for key, value in (cluster.get("tags") or {}).items()]
                if _resource_owned(tags, course_id, learner_id, resource_id):
                    matches.append(cluster)
        if len(matches) != 1:
            raise PermissionError("EKS logical resource is missing or not uniquely tagged for this learner sandbox")
        state = str(matches[0].get("status", "unknown"))
        return state, f"EKS cluster {matches[0].get('name')}: live state={state}"
    if check.check_type == "aws_rds_instance_state":
        rds = session.client("rds", config=client_config)
        matches = []
        paginator = rds.get_paginator("describe_db_instances")
        for page in paginator.paginate():
            for instance in page.get("DBInstances", []):
                tags = rds.list_tags_for_resource(ResourceName=instance["DBInstanceArn"]).get("TagList", [])
                if _resource_owned(tags, course_id, learner_id, resource_id):
                    matches.append(instance)
        if len(matches) != 1:
            raise PermissionError("RDS logical resource is missing or not uniquely tagged for this learner sandbox")
        state = str(matches[0].get("DBInstanceStatus", "unknown"))
        return state, f"RDS instance {matches[0].get('DBInstanceIdentifier')}: live state={state}"
    raise ValueError("Unsupported AWS check")


def _check_azure(check: Check, access: AzureAccess):
    subscription = access.subscription_id.strip().lower()
    namespace = access.resource_group
    relative_id = check.resource_id.strip()
    if not relative_id.startswith("/providers/"):
        raise ValueError("Azure check must use a resource path relative to the learner resource group")
    resource_id = f"/subscriptions/{subscription}/resourceGroups/{namespace}{relative_id}"
    if "?" in resource_id or "#" in resource_id or "\\" in resource_id or any(part in {".", ".."} for part in resource_id.split("/")):
        raise ValueError("Azure resource ID is malformed")
    parts = resource_id.strip("/").split("/")
    if (not subscription or len(parts) < 8 or parts[0].casefold() != "subscriptions" or
            parts[1].lower() != subscription or parts[2].casefold() != "resourcegroups" or
            parts[3].casefold() != namespace or parts[4].casefold() != "providers"):
        raise PermissionError("Azure resource ID is outside the configured learner resource group")
    resource_type = "/".join(parts[5:7]).casefold()
    api_version = AZURE_API_VERSIONS.get(resource_type)
    if not api_version:
        raise ValueError("Azure resource type is not on the read-only allowlist")
    # A configured multi-tenant service principal can request a token in each
    # approved learner tenant; managed identity is limited to its own tenant.
    credential = _azure_credential(access.tenant_id)
    token = credential.get_token("https://management.azure.com/.default").token
    import urllib.error
    import urllib.parse
    import urllib.request
    query = "?api-version=" + urllib.parse.quote(api_version)
    if check.check_type == "azure_vm_power_state":
        if resource_type != "microsoft.compute/virtualmachines":
            raise ValueError("VM power-state checks require a VirtualMachines resource")
        query += "&$expand=instanceView"
    encoded_resource_id = urllib.parse.quote(resource_id.strip("/"), safe="/")
    request = urllib.request.Request("https://management.azure.com/" + encoded_resource_id + query,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            import json
            resource = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Azure Resource Manager returned an error") from exc
    if check.check_type == "azure_resource_provisioned":
        observed = str((resource.get("properties") or {}).get("provisioningState", "unknown"))
    else:
        statuses = ((resource.get("properties") or {}).get("instanceView") or {}).get("statuses") or []
        observed = next((str(item.get("code")) for item in statuses if str(item.get("code", "")).startswith("PowerState/")), "unknown")
    return observed, f"Azure resource {parts[-1]}: live state={observed}"
