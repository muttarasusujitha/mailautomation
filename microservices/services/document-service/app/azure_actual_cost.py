"""Read actual Azure charges from Cost Management, using a read-only identity."""
import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.config import get_settings


class AzureCostError(RuntimeError):
    """A safe error returned when Azure cannot provide actual cost data."""


def _json_request(url: str, payload: dict, headers: Optional[dict] = None, *, form: bool = False) -> dict:
    content_type = "application/x-www-form-urlencoded" if form else "application/json"
    body = urlencode(payload).encode("utf-8") if form else json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={"Content-Type": content_type, **(headers or {})},
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:1000]
        raise AzureCostError(f"Azure Cost Management returned HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise AzureCostError("Azure Cost Management could not be reached") from exc


def _access_token() -> str:
    settings = get_settings()
    required = {
        "AZURE_TENANT_ID": settings.AZURE_TENANT_ID,
        "AZURE_CLIENT_ID": settings.AZURE_CLIENT_ID,
        "AZURE_CLIENT_SECRET": settings.AZURE_CLIENT_SECRET,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise AzureCostError("Azure actual-cost access is not configured: " + ", ".join(missing))
    response = _json_request(
        f"https://login.microsoftonline.com/{settings.AZURE_TENANT_ID}/oauth2/v2.0/token",
        {
            "client_id": settings.AZURE_CLIENT_ID,
            "client_secret": settings.AZURE_CLIENT_SECRET,
            "scope": "https://management.azure.com/.default",
            "grant_type": "client_credentials",
        },
        form=True,
    )
    token = response.get("access_token")
    if not token:
        raise AzureCostError("Azure identity did not return an access token")
    return str(token)


def _iso_utc(value: date, *, end: bool = False) -> str:
    parsed = datetime.combine(value, time.max if end else time.min).replace(tzinfo=timezone.utc)
    return parsed.isoformat().replace("+00:00", "Z")


def actual_cost(
    start_date: date,
    end_date: date,
    resource_group: str = "",
) -> dict[str, Any]:
    """Return Azure-reported ActualCost rows for one configured subscription.

    Results are grouped by resource, service, and day. They represent charges
    Azure has recorded so far; Cost Management can take up to 24 hours to show
    newly incurred usage.
    """
    if end_date < start_date:
        raise AzureCostError("end_date must be on or after start_date")
    settings = get_settings()
    subscription_id = settings.AZURE_SUBSCRIPTION_ID.strip()
    if not subscription_id:
        raise AzureCostError("Azure actual-cost access is not configured: AZURE_SUBSCRIPTION_ID")
    scope = f"/subscriptions/{subscription_id}"
    resource_group = resource_group.strip()
    if resource_group:
        scope += f"/resourceGroups/{resource_group}"

    query = {
        "type": "ActualCost",
        "timeframe": "Custom",
        "timePeriod": {"from": _iso_utc(start_date), "to": _iso_utc(end_date, end=True)},
        "dataset": {
            "granularity": "Daily",
            "aggregation": {"cost": {"name": "PreTaxCost", "function": "Sum"}},
            "grouping": [
                {"type": "Dimension", "name": "ResourceId"},
                {"type": "Dimension", "name": "ServiceName"},
                {"type": "Dimension", "name": "ResourceGroup"},
                {"type": "Dimension", "name": "Currency"},
            ],
        },
    }
    response = _json_request(
        "https://management.azure.com"
        f"{scope}/providers/Microsoft.CostManagement/query?{urlencode({'api-version': '2025-03-01'})}",
        query,
        {"Authorization": f"Bearer {_access_token()}"},
    )
    properties = response.get("properties") or {}
    columns = [str(item.get("name")) for item in properties.get("columns") or []]
    rows = [dict(zip(columns, row)) for row in properties.get("rows") or []]
    totals: dict[str, Decimal] = {}
    for row in rows:
        currency = str(row.get("Currency") or "unknown")
        cost = row.get("PreTaxCost", row.get("Cost", 0))
        totals[currency] = totals.get(currency, Decimal("0")) + Decimal(str(cost or 0))
    return {
        "source": "azure_cost_management_actual_cost",
        "subscription_id": subscription_id,
        "resource_group": resource_group or None,
        "from": start_date.isoformat(),
        "to": end_date.isoformat(),
        "currency_totals": {currency: float(value) for currency, value in totals.items()},
        "rows": rows,
        "next_link": properties.get("nextLink"),
    }
