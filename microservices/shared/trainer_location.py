"""Conservative location normalization for trainer profile matching."""
import re
from typing import Set


LOCATION_ALIASES = {
    "Bengaluru": ("bengaluru", "bangalore"),
    "Hyderabad": ("hyderabad",),
    "Chennai": ("chennai",),
    "Pune": ("pune", "poona"),
    "Mumbai": ("mumbai", "bombay"),
    "Delhi": ("delhi", "new delhi"),
    "Gurugram": ("gurugram", "gurgaon"),
    "Noida": ("noida",),
    "Kolkata": ("kolkata", "calcutta"),
    "Ahmedabad": ("ahmedabad",),
    "Jaipur": ("jaipur",),
    "Coimbatore": ("coimbatore",),
    "Kochi": ("kochi", "cochin"),
    "Thiruvananthapuram": ("thiruvananthapuram", "trivandrum"),
    "Indore": ("indore",),
    "Nagpur": ("nagpur",),
    "Chandigarh": ("chandigarh",),
    "Mysuru": ("mysuru", "mysore"),
    "Visakhapatnam": ("visakhapatnam", "vizag"),
    "Vijayawada": ("vijayawada",),
    "India": ("india",),
    "Remote": ("remote",),
}

_ALIASES = sorted(
    ((alias, canonical) for canonical, aliases in LOCATION_ALIASES.items() for alias in aliases),
    key=lambda item: len(item[0]),
    reverse=True,
)


def location_candidates(value: object) -> Set[str]:
    """Find known city/country names in a location field, canonicalized."""
    text = str(value or "").lower()
    matches: Set[str] = set()
    for alias, canonical in _ALIASES:
        if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", text):
            matches.add(canonical)
    return matches


def canonical_location(value: object) -> str:
    """Return a canonical known location when present; otherwise blank."""
    matches = location_candidates(value)
    if len(matches) > 1:
        matches.discard("India")
    return next(iter(matches)) if len(matches) == 1 else ""


def locations_match(requested: object, candidate: object) -> bool:
    """Require the requested location to be supported by candidate data."""
    requested_text = re.sub(r"[^a-z0-9]+", " ", str(requested or "").lower()).strip()
    candidate_text = re.sub(r"[^a-z0-9]+", " ", str(candidate or "").lower()).strip()
    if not requested_text or not candidate_text:
        return False
    requested_known = location_candidates(requested_text)
    candidate_known = location_candidates(candidate_text)
    if requested_known:
        requested_cities = requested_known - {"India"}
        candidate_cities = candidate_known - {"India"}
        if requested_cities:
            return bool(requested_cities & candidate_cities)
        return "India" in candidate_known
    if candidate_known:
        return False
    return requested_text == candidate_text
