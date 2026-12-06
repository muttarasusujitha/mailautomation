"""Evidence-based certification extraction and matching for trainer profiles."""
import re
from typing import Any, Dict, List

_CERTIFICATION_HEADINGS = re.compile(
    r"^\s*(?:professional\s+)?(?:certifications?|licenses?|credentials?)\s*(?:&|and)?\s*(?:licenses?|certifications?)?\s*:?\s*(.*)$",
    re.I,
)
_NEXT_SECTION = re.compile(
    r"^\s*(?:education|academic|technical\s+skills|skills|work\s+experience|professional\s+experience|"
    r"employment|projects|summary|profile|references|publications|training)\b\s*:?",
    re.I,
)
_IN_PROGRESS = re.compile(
    r"\b(?:pursuing|in progress|in-progress|candidate|studying|preparing for|expired|lapsed|planned)\b",
    re.I,
)
_CERTIFICATION_CATALOG = {
    "AWS Certified Solutions Architect": ("aws certified solutions architect", "aws solutions architect associate", "aws solutions architect professional", "saa-c03", "saa-c02"),
    "AWS Certified Developer": ("aws certified developer", "aws developer associate", "dva-c02"),
    "AWS Certified DevOps Engineer": ("aws certified devops engineer", "aws devops engineer professional", "dop-c02"),
    "Microsoft Azure Administrator": ("azure administrator associate", "microsoft certified azure administrator", "az-104"),
    "Microsoft Azure Solutions Architect": ("azure solutions architect expert", "microsoft certified azure solutions architect", "az-305"),
    "Google Cloud Professional Cloud Architect": ("google cloud professional cloud architect", "gcp professional cloud architect"),
    "Certified Kubernetes Administrator": ("certified kubernetes administrator", "cka"),
    "Certified Kubernetes Application Developer": ("certified kubernetes application developer", "ckad"),
    "Project Management Professional": ("project management professional", "pmp"),
    "CISSP": ("cissp", "certified information systems security professional"),
    "CompTIA Security+": ("comptia security+", "security+"),
    "CCNA": ("ccna", "cisco certified network associate"),
    "CCNP": ("ccnp", "cisco certified network professional"),
    "RHCE": ("rhce", "red hat certified engineer"),
    "ITIL": ("itil", "itil foundation"),
}


def _as_values(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value:
        return [part.strip() for part in re.split(r"[,;\n|]", str(value)) if part.strip()]
    return []


def _clean_credential(value: str) -> str:
    value = value.strip().lstrip("\u2022\u25aa*\u2013\u2014-").strip()
    value = re.sub(r"\s*\([^)]*\)\s*$", "", value)
    return value.strip(" ,.;:")


def _canonical_credential(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9+#]+", " ", value.lower()).strip()
    for canonical, aliases in _CERTIFICATION_CATALOG.items():
        if any(
            normalized == re.sub(r"[^a-z0-9+#]+", " ", option.lower()).strip()
            for option in (canonical, *aliases)
        ):
            return canonical
    return value.strip()


def extract_resume_certifications(text: object) -> List[str]:
    """Extract awarded credentials from a resume certification/license section."""
    lines = str(text or "").splitlines()
    in_section = False
    entries: List[str] = []
    for line in lines:
        heading = _CERTIFICATION_HEADINGS.match(line)
        if heading:
            in_section = True
            content = heading.group(1).strip()
            if content:
                entries.extend(re.split(r"\s*[;|,]\s*|\s*[\u2022\u25aa]\s*", content))
            continue
        if in_section and _NEXT_SECTION.match(line):
            in_section = False
            continue
        if in_section and line.strip():
            entries.extend(re.split(r"\s*[;|,]\s*|\s*[\u2022\u25aa]\s*", line))

    verified: List[str] = []
    seen = set()
    for item in entries:
        credential = _clean_credential(item)
        if not credential or _IN_PROGRESS.search(credential):
            continue
        key = re.sub(r"[^a-z0-9+#]+", " ", credential.lower()).strip()
        if key and key not in seen:
            seen.add(key)
            verified.append(credential)
    source = str(text or "")
    lower = source.lower()
    for canonical, aliases in _CERTIFICATION_CATALOG.items():
        for alias in aliases:
            match = re.search(rf"(?<![a-z0-9+#]){re.escape(alias)}(?![a-z0-9+#])", lower)
            if not match:
                continue
            context = lower[max(0, match.start() - 80):min(len(lower), match.end() + 80)]
            if _IN_PROGRESS.search(context) or not re.search(r"\b(?:certified|certification|certificate|credential|license|licence)\b", context):
                continue
            if canonical.lower() not in {item.lower() for item in verified}:
                verified.append(canonical)
            break
    return verified


def trainer_certification_evidence(trainer: Dict[str, Any]) -> List[str]:
    """Combine structured credentials with credentials parsed from resume sections."""
    values = []
    for key in ("certifications", "certification", "certificates", "licenses", "credentials"):
        values.extend(_as_values(trainer.get(key)))
    for key in ("resume", "combined_text", "extracted_text"):
        values.extend(extract_resume_certifications(trainer.get(key)))
    unique: List[str] = []
    seen = set()
    for value in values:
        if _IN_PROGRESS.search(value):
            continue
        value = _canonical_credential(value)
        key = re.sub(r"[^a-z0-9+#]+", " ", value.lower()).strip()
        if key and key not in seen:
            seen.add(key)
            unique.append(value)
    return unique


def certification_matches(required: object, evidence: object) -> bool:
    """Match a credential phrase on token boundaries; never match on a substring."""
    wanted_value = _canonical_credential(str(required or ""))
    wanted = re.sub(r"[^a-z0-9+#]+", " ", wanted_value.lower()).strip()
    available = " ".join(
        re.sub(r"[^a-z0-9+#]+", " ", _canonical_credential(item).lower()).strip()
        for item in _as_values(evidence)
    )
    return bool(wanted and re.search(rf"(?<![a-z0-9+#]){re.escape(wanted)}(?![a-z0-9+#])", available))


def extract_certification_requirements(text: object) -> Dict[str, Any]:
    """Separate named mandatory credentials from named preferences in client wording."""
    source = str(text or "")
    lower = source.lower()
    required: List[str] = []
    preferred: List[str] = []

    def add(target: List[str], value: str) -> None:
        clean = re.sub(r"\b(?:certifications?|certificates?|credentials?)\b", "", value, flags=re.I)
        clean = re.sub(r"\b(?:required|required\s+for|mandatory|preferred|preferable|preferred\s+qualification)\b", "", clean, flags=re.I)
        for item in re.split(r"\s*(?:,|;|/|\band\b|\bor\b)\s*", clean):
            item = item.strip(" .:-\u2013\u2014")
            normalized_item = re.sub(r"[^a-z0-9+#]+", " ", item.lower()).strip()
            canonical = next(
                (
                    name for name, aliases in _CERTIFICATION_CATALOG.items()
                    if normalized_item == re.sub(r"[^a-z0-9+#]+", " ", name.lower()).strip()
                    or any(normalized_item == re.sub(r"[^a-z0-9+#]+", " ", alias.lower()).strip() for alias in aliases)
                ),
                item,
            )
            if len(canonical) > 1 and canonical.lower() not in {x.lower() for x in target}:
                target.append(canonical)

    for line in source.splitlines():
        required_label = re.match(
            r"^\s*(?:mandatory|required|must[- ]have)\s+certifications?\s*:\s*(.+)$|"
            r"^\s*certifications?\s*\(\s*(?:mandatory|required)\s*\)\s*:\s*(.+)$",
            line,
            re.I,
        )
        preferred_label = re.match(
            r"^\s*(?:preferred|nice[- ]to[- ]have|desirable)\s+certifications?\s*:\s*(.+)$",
            line,
            re.I,
        )
        if required_label:
            add(required, next(value for value in required_label.groups() if value))
        if preferred_label:
            add(preferred, preferred_label.group(1))

    for canonical, aliases in _CERTIFICATION_CATALOG.items():
        for alias in aliases:
            for match in re.finditer(rf"(?<![a-z0-9+#]){re.escape(alias)}(?![a-z0-9+#])", lower):
                context = lower[max(0, match.start() - 100):min(len(lower), match.end() + 100)]
                if re.search(r"\b(?:preferred|preferable|nice to have|desirable|bonus|advantage)\b", context):
                    target = preferred
                elif re.search(r"\b(?:must have|must hold|must possess|required|mandatory|need(?:s|ed)? to have|should hold|should have)\b", context):
                    target = required
                else:
                    continue
                if canonical.lower() not in {value.lower() for value in target}:
                    target.append(canonical)
                break

    hard_generic = bool(re.search(
        r"\b(?:must have|must hold|must possess|must be certified|required|mandatory|need(?:s|ed)? to have|should hold|should have)\b"
        r".{0,70}\b(?:certification|certificate|certified|credential)\b|"
        r"\b(?:certification|certificate|credential)\b.{0,50}\b(?:is )?(?:required|mandatory)\b",
        lower,
    ))
    return {
        "required_certifications": required,
        "preferred_certifications": preferred,
        "certification_required": hard_generic and not required,
    }
