"""Deterministic Training TOC Agent.

The app controls curriculum structure here. Gemini may polish text later, but
it should not decide topic order, day count, labs, or capstone placement.
"""

from copy import deepcopy
from datetime import datetime, timedelta
import re

from app.toc_domain_dataset import get_domain


GROUP_RULES = [
    (5, {"foundation": 2, "core": 2, "advanced": 0, "observability": 0, "security": 0, "projects": 0, "revision": 0, "capstone": 1}),
    (10, {"foundation": 2, "core": 4, "advanced": 3, "observability": 0, "security": 0, "projects": 0, "revision": 0, "capstone": 1}),
    (20, {"foundation": 3, "core": 6, "advanced": 6, "observability": 1, "security": 1, "projects": 1, "revision": 0, "capstone": 2}),
    (30, {"foundation": 4, "core": 8, "advanced": 9, "observability": 2, "security": 1, "projects": 3, "revision": 1, "capstone": 2}),
    (50, {"foundation": 6, "core": 12, "advanced": 15, "observability": 4, "security": 2, "projects": 6, "revision": 1, "capstone": 4}),
    (100, {"foundation": 10, "core": 20, "advanced": 30, "observability": 8, "security": 4, "projects": 18, "revision": 5, "capstone": 5}),
]


CONTENT_LEVELS = {"beginner", "intermediate", "advanced", "mixed"}
_STARTING_FROM_ZERO = re.compile(
    r"\b(?:zero|0)[\s-]+to[\s-]+hero\b|\b(?:learners?|beginners?) starting from scratch\b|"
    r"\b(?:no|zero|without) (?:prior |previous )?(?:(?:devops|technical|programming) )?(?:experience|knowledge)\b",
    re.I,
)


def _normalize_level(level: str) -> str:
    value = str(level or "").strip().lower()
    if _STARTING_FROM_ZERO.fullmatch(value):
        return "beginner"
    aliases = {
        "basic": "beginner",
        "foundation": "beginner",
        "foundational": "beginner",
        "intermidate": "intermediate",
        "advance": "advanced",
        "expert": "advanced",
        "mix": "mixed",
        "mixed": "mixed",
        "basic + intermediate + advanced": "mixed",
        "basic + intermediate + advanced mix": "mixed",
    }
    return aliases.get(value, value or "intermediate")


# Level words inside a longer audience description, such as "Advanced developers"
# or "college students, beginner level". Audience words alone (college, employees)
# never set a level; only a named level does.
_LEVEL_WORDS = {
    "beginner": r"\b(beginners?|beginning|basics?|foundation(?:al)?|novices?|entry[- ]level)\b",
    "intermediate": r"\b(intermediate|intermidate|mid[- ]level)\b",
    # "advance" is a common spelling of the level ("Advance Java"), but not as a verb
    # ("to advance their skills") or in "in advance".
    "advanced": r"\b(advanced|experts?)\b|(?<!to )(?<!in )\badvance\b(?!\s+(?:their|his|her|your|our|my|the|of|notice|payment|booking|planning|copy)\b)",
}


def _content_band(value: str) -> str:
    """Return a curriculum band only when the text names one."""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    normalized = _normalize_level(text)
    if normalized in CONTENT_LEVELS:
        return normalized
    # "with basic Kubernetes knowledge" states a prerequisite, not the group's level.
    text = re.sub(r"\b(?:with|having|has|have|needs?|requires?)\s+(?:a\s+|some\s+)?(?:basic|basics|foundational)\s+"
                  r"(?:[\w/+.#-]+\s+){0,3}?(?:knowledge|understanding|skills?|exposure|familiarity|experience|concepts)\b",
                  " ", text)
    if re.search(r"\bmix(ed)?\b", text):
        return "mixed"
    if _STARTING_FROM_ZERO.search(text):
        return "beginner"
    named = [band for band, pattern in _LEVEL_WORDS.items() if re.search(pattern, text)]
    if "beginner" in named and len(named) > 1 and not re.search(r"\b(beginners?|novices?|entry[- ]level|freshers?)\b", text):
        # "Mid-level engineers with basic Python": "basic" describes a skill, not the group.
        named.remove("beginner")
    if len(named) == 3 or set(named) == {"beginner", "advanced"}:
        # "Beginner to advanced": a mixed cohort.
        return "mixed"
    if len(named) == 2:
        # Two neighbouring levels ("intermediate to advanced"): start at the lower one;
        # longer programmes continue into the next level.
        return min(named, key=["beginner", "intermediate", "advanced"].index)
    return named[0] if named else ""


# College and fresher batches start at beginner unless the request names a level.
_COLLEGE_AUDIENCE = re.compile(
    r"\b(colleges?|students?|campus|freshers?|graduates?|undergraduates?|universit(?:y|ies)|"
    r"b\.?\s?tech|m\.?\s?tech|mca|bca|b\.?\s?sc|final[- ]year|interns?|internships?)\b"
    # The B.E. degree only with its dots, so the word "be" does not match.
    r"|\bb\.\s?e\.")


def resolve_content_level(level: str, audience_level: str = "") -> str:
    """Let a named audience band replace a level that was left at the default."""
    chosen = _normalize_level(level) if str(level or "").strip() else ""
    audience_band = _content_band(audience_level)
    if not audience_band and _COLLEGE_AUDIENCE.search(str(audience_level or "").lower()):
        audience_band = "beginner"
    if audience_band and (not chosen or chosen == "intermediate"):
        return audience_band
    if chosen in CONTENT_LEVELS:
        return chosen
    return audience_band or "intermediate"


# Introductory day titles. "Fundamentals" and "Foundations" count only next to the
# course's own name ("Kotlin Fundamentals"), not for a subject inside an advanced
# course ("Graph Fundamentals").
_FOUNDATION_TITLE = re.compile(
    r"\b(introduction|intro|basics|getting started|environment setup|course setup|orientation)\b")
_FOUNDATION_WORDS = re.compile(r"\b(fundamentals|foundations?)\b")


def _flag_for_review(toc: dict, warning: str) -> None:
    quality = toc.setdefault("quality", {})
    if quality.get("status") != "requires_regeneration":
        quality["status"] = "requires_review"
    warnings = quality.setdefault("review_warnings", [])
    if warning not in warnings:
        warnings.append(warning)


def _check_level_depth(toc: dict, level: str) -> None:
    """Flag an advanced TOC whose days are mostly introductory topics."""
    if level != "advanced":
        return
    days = [day for day in toc.get("days") or [] if "capstone" not in str(day.get("focus_area") or "").lower()]
    own_words = set(re.findall(r"[a-z0-9]+", str(toc.get("domain") or "").lower())) - {
        "and", "the", "of", "for", "to", "mastery", "programming", "development", "comprehensive", "curriculum", "advanced"}

    def introductory(title):
        title = str(title or "").lower()
        if _FOUNDATION_TITLE.search(title):
            return True
        return bool(_FOUNDATION_WORDS.search(title)) and bool(own_words & set(re.findall(r"[a-z0-9]+", title)))

    basic = [day for day in days if introductory(day.get("focus_area"))]
    if days and len(basic) * 3 > len(days):
        _flag_for_review(toc, f"Advanced level, but {len(basic)} of {len(days)} teaching days are introductory topics; "
                              "the source course has no advanced track for this technology. Review the day plan.")


def _generic_domain(name: str) -> dict:
    technology = str(name or "Training").strip() or "Training"
    entry = {
        "name": technology,
        "icon": "book",
        "level_map": {
            "foundation": [
                {"topic": f"{technology} Foundations", "subtopics": ["Terminology", "Architecture", "Setup", "Basic workflows"], "tools": [technology], "lab": f"Set up {technology} environment"},
                {"topic": f"{technology} Core Concepts", "subtopics": ["Key components", "Common use cases", "Basic configuration", "Troubleshooting"], "tools": [technology], "lab": "Guided configuration exercise"},
            ],
            "core": [
                {"topic": f"{technology} Implementation", "subtopics": ["Project structure", "Integration points", "Configuration", "Validation"], "tools": [technology], "lab": "Build a practical workflow"},
                {"topic": f"{technology} Real-Time Use Cases", "subtopics": ["Business scenario", "Design", "Implementation", "Review"], "tools": [technology], "lab": "Implement a client-style use case"},
            ],
            "advanced": [
                {"topic": f"Advanced {technology}", "subtopics": ["Optimization", "Security", "Scaling", "Best practices"], "tools": [technology], "lab": "Advanced troubleshooting and optimization"},
            ],
            "capstone": [
                {"topic": f"{technology} Capstone Project", "subtopics": ["Requirements", "Design", "Implementation", "Testing", "Demo"], "tools": [technology], "lab": "End-to-end capstone project"},
            ],
        },
        "jira_practice": {"daily": ["Update sprint board", "Log time", "Move cards"], "weekly": ["Sprint review", "Retrospective"]},
        "certifications": [f"Relevant {technology} certification roadmap"],
    }
    return entry


def _duration_rules(duration: int) -> dict:
    duration = max(1, min(int(duration or 1), 100))
    for max_days, rules in GROUP_RULES:
        if duration <= max_days:
            scaled = {key: round(value * duration / max_days) for key, value in rules.items()}
            break
    else:
        scaled = deepcopy(GROUP_RULES[-1][1])
    if duration >= 5:
        scaled["capstone"] = max(1, scaled.get("capstone", 0))
    total = sum(scaled.values())
    priority = ["core", "advanced", "foundation", "projects", "observability", "security", "revision", "capstone"]
    while total < duration:
        for key in priority:
            if total >= duration:
                break
            scaled[key] = scaled.get(key, 0) + 1
            total += 1
    while total > duration:
        for key in priority:
            if total <= duration:
                break
            if key == "capstone" and duration >= 5 and scaled.get(key, 0) <= 1:
                continue
            if scaled.get(key, 0) > 0:
                scaled[key] -= 1
                total -= 1
    return scaled


def _cycle(items: list, count: int) -> list:
    if count <= 0:
        return []
    if not items:
        return []
    return [deepcopy(items[index % len(items)]) for index in range(count)]


def _ordered_unique_topics(domain: dict, level: str = "") -> list:
    level_map = domain.get("level_map") or {}
    selected = []
    seen = set()
    normalized_level = _normalize_level(level)
    if normalized_level == "beginner":
        groups = ("foundation",)
    elif normalized_level == "mixed":
        groups = ("foundation", "core", "advanced")
    elif normalized_level == "advanced":
        groups = ("foundation", "core", "advanced", "observability", "security", "projects")
    else:
        groups = ("foundation", "core", "advanced", "observability")
    for group in groups:
        for item in level_map.get(group) or []:
            name = str(item.get("topic") or "").strip().lower()
            if name and name not in seen:
                selected.append(deepcopy(item))
                seen.add(name)
    if normalized_level == "beginner" and not selected:
        for item in level_map.get("core") or []:
            name = str(item.get("topic") or "").strip().lower()
            if name and name not in seen:
                selected.append(deepcopy(item))
                seen.add(name)
    return selected


def _sample_progressive(items: list, count: int) -> list:
    if count <= 0 or not items:
        return []
    if count >= len(items):
        return deepcopy(items)
    if count >= max(1, int(len(items) * 0.75)):
        return deepcopy(items[:count])
    if count == 1:
        return [deepcopy(items[0])]
    indexes = []
    for i in range(count):
        idx = round(i * (len(items) - 1) / (count - 1))
        if idx not in indexes:
            indexes.append(idx)
    cursor = 0
    while len(indexes) < count and cursor < len(items):
        if cursor not in indexes:
            indexes.append(cursor)
        cursor += 1
    indexes.sort()
    return [deepcopy(items[index]) for index in indexes[:count]]


def _sample_across_bands(items: list, count: int) -> list:
    """Keep topics from the early, middle, and late parts of an ordered curriculum."""
    if count <= 0 or not items:
        return []
    if count >= len(items):
        return deepcopy(items)
    size = len(items)
    bounds = [0, size // 3, (2 * size) // 3, size]
    thirds = [items[start:end] for start, end in zip(bounds, bounds[1:]) if items[start:end]]
    if not thirds:
        return deepcopy(items[:count])
    base, extra = divmod(count, len(thirds))
    selected = []
    seen = set()
    for index, chunk in enumerate(thirds):
        take = base + (1 if index < extra else 0)
        for item in _sample_progressive(chunk, min(take, len(chunk))):
            name = str(item.get("topic") or "").strip().lower()
            if name and name not in seen:
                selected.append(item)
                seen.add(name)
    if len(selected) < count:
        for item in items:
            name = str(item.get("topic") or "").strip().lower()
            if name and name not in seen:
                selected.append(deepcopy(item))
                seen.add(name)
            if len(selected) >= count:
                break
    return selected[:count]


def _sample_cumulative(items: list, count: int, foundation_anchors: int = 2) -> list:
    """Keep essential early prerequisites, then sample the remaining roadmap."""
    if count <= 0 or not items:
        return []
    if count >= len(items):
        return deepcopy(items)
    anchor_count = min(max(foundation_anchors, count // 3), count, len(items))
    selected = deepcopy(items[:anchor_count])
    remaining = count - anchor_count
    if remaining:
        tail = items[anchor_count:]
        selected.extend(_sample_progressive(tail, remaining))
    return selected[:count]


def _project_day(index: int, domain_name: str, recent_topics=()) -> dict:
    recent = [str(topic) for topic in recent_topics if str(topic or "").strip()][-2:]
    if recent:
        # A practice day that builds on what was just taught, not a generic sprint.
        focus = " and ".join(recent)
        return {
            "topic": f"Project Sprint {index}: Applying {recent[-1]}",
            "subtopics": [f"Apply {topic} to the programme project" for topic in recent] + [
                "Integrate the new work with earlier sprints",
                "Troubleshoot failures and record fixes",
                "Sprint review and demonstration",
            ],
            "tools": ["Jira", "Git", domain_name],
            "lab": f"Extend the programme project with {focus}: implement one working increment, test it and demonstrate it",
            "content_origin": "generated_project_day",
        }
    return {
        "topic": f"Real-Time Project Sprint {index}",
        "subtopics": [
            "Requirement analysis and architecture planning",
            "Implementation sprint with selected tools",
            "Integration, troubleshooting, and review",
            "Demo preparation and documentation",
        ],
        "tools": ["Jira", "Git", domain_name],
        "lab": f"Build project sprint {index} deliverable and present progress",
    }


def _plan_long_programme(items: list, extra_pool: list, duration: int, domain_name: str) -> list:
    """Fill a programme longer than its course: other datasets for the same
    technology first, then practice days spread through the programme.

    ``items`` is the ordered course selection, ending with its capstone when it
    has one. ``extra_pool`` holds ``(position, day, course)`` entries, where
    position is the day's place in its own course (0 = first day, 1 = last).
    The selected course stays one progression. Borrowed courses go in as ordered
    blocks (prerequisites before the days that need them) just before the last
    third of the selection, so the advanced end and the capstone stay last.
    Opening days (the first third of a course) and introductory days ("Basics",
    "Fundamentals") are skipped because the selection already teaches the
    foundations, and days already taught (same or similar title, a title
    contained in a taught title, or most of their multi-word subtopics) are skipped. Only when no authored content is
    left are practice days added, spread through the programme. The capstone
    stays last.
    """
    from app.level_curriculum import _similar_topics
    from shared.toc_quality import normalize_topic
    items = [deepcopy(item) for item in items]
    capstone = items.pop() if items and "capstone" in str(items[-1].get("topic") or "").lower() else None
    slots = duration - (1 if capstone else 0)
    teaching = items[:slots]
    placed = [(index / max(1, len(teaching)), 0, item) for index, item in enumerate(teaching)]
    taught_text = " " + " ".join(normalize_topic(" ".join([str(day.get("topic") or ""), *map(str, day.get("subtopics") or [])]))
                                 for day in teaching) + " "

    def words(value):
        return set(re.findall(r"[a-z0-9]+", str(value or "").lower())) - {"and", "the", "of", "with", "for", "to", "in", "a"}

    def taught(candidate):
        topic = candidate.get("topic")
        name = str(topic or "").strip().lower()
        mine = words(topic) - {"part", "1", "2", "3", "essentials", "basics", "fundamentals"}
        for _, _, day in placed:
            other = words(day.get("topic"))
            # "Spring Security" is already taught by "Spring Security Essentials".
            if name == str(day.get("topic") or "").strip().lower() or _similar_topics(topic, day.get("topic")) \
                    or (len(mine) >= 2 and mine <= other):
                return True
        # One-word subtopics ("models", "views") appear in many courses and prove nothing.
        subtopics = [value for value in (normalize_topic(v) for v in candidate.get("subtopics") or []) if len(value.split()) >= 2]
        if len(subtopics) >= 3:
            known = sum(f" {value} " in taught_text for value in subtopics)
            return known * 5 >= len(subtopics) * 3
        return False

    courses = {}
    for entry in extra_pool:
        position, candidate = entry[0], entry[1]
        course = entry[2] if len(entry) > 2 else "pool"
        courses.setdefault(course, []).append((position, candidate))
    added = 0
    for block_number, days in enumerate(courses.values(), 1):
        block = []
        for position, candidate in days:
            if len(teaching) + added + len(block) >= slots:
                break
            topic = candidate.get("topic")
            if (not topic or "capstone" in str(topic).lower() or position < 1 / 3
                    or _BORROWED_INTRO.search(str(topic)) or taught(candidate)):
                continue
            block.append((position, _standardize_compact_day_item(candidate, domain_name)))
            taught_text += " " + normalize_topic(" ".join([str(topic), *map(str, candidate.get("subtopics") or [])])) + " "
        if block:
            # Before the last third of the selection; each block keeps its own order.
            placed.extend((2 / 3, block_number * 1000 + order, day) for order, (_, day) in enumerate(block, 1))
            added += len(block)
        if len(teaching) + added >= slots:
            break
    teaching = [day for _, _, day in sorted(placed, key=lambda entry: (entry[0], entry[1]))]

    missing = slots - len(teaching)
    if missing <= 0:
        return teaching[:slots] + ([capstone] if capstone else [])
    taught_topics = [day.get("topic") for day in teaching]
    planned, sprint = [], 1
    for index, day in enumerate(teaching, 1):
        planned.append(day)
        # Spread the practice days evenly after the teaching days.
        due = round(index * missing / len(teaching)) - (sprint - 1) if teaching else 0
        for _ in range(max(0, due)):
            recent = [item.get("topic") for item in planned if item.get("content_origin") != "generated_project_day"]
            planned.append(_project_day(sprint, domain_name, recent))
            sprint += 1
    while len(planned) < slots:
        # Rotate through the taught topics so each extra practice day applies a different one.
        topic = taught_topics[-(sprint % len(taught_topics)) - 1] if taught_topics else None
        planned.append(_project_day(sprint, domain_name, [topic] if topic else []))
        sprint += 1
    return planned[:slots] + ([capstone] if capstone else [])


_BORROWED_INTRO = re.compile(r"\b(basics|fundamentals|foundations?|introduction|intro|getting started|overview|orientation)\b", re.I)


def _same_technology_pool(*names) -> list:
    """(position, day, course) for authored days in every compact dataset of the same technology."""
    from app.toc_domain_dataset import same_technology_datasets
    pool, seen = [], set()
    for name in names:
        for data in same_technology_datasets(name):
            if id(data) in seen:
                continue
            seen.add(id(data))
            days = data.get("days") or []
            pool.extend((index / max(1, len(days)), day, id(data)) for index, day in enumerate(days))
    return pool


def _revision_day(index: int) -> dict:
    return {
        "topic": f"Revision, Assessment & Mock Interview {index}",
        "subtopics": ["Concept revision", "Hands-on assessment", "Interview questions", "Feedback and improvement plan"],
        "tools": ["Jira", "Collaboration Tools"],
        "lab": "Mock interview and practical assessment",
    }


def _standardize_compact_day_item(day_item: dict, domain_name: str) -> dict:
    item = {k: v for k, v in day_item.items() if k != "day"}
    if "lab_task" in item and "lab" not in item:
        item["lab"] = item.pop("lab_task")
    if "tools" not in item or not item.get("tools"):
        item["tools"] = [domain_name]
    return item


def _apply_confirmed_learning_path(domain: dict, days: list, duration: int, level: str) -> list:
    """Overlay a confirmed trainer agenda onto its matching, deeper authored course days.

    Confirmed paths control the requested order, outcomes and seven-hour agenda.
    The level curriculum remains the source for detailed technical subtopics,
    labs, acceptance evidence and module designs.
    """
    path_key = f"{_normalize_level(level)}_{int(duration or 0)}"
    confirmed = (domain.get("learning_paths") or {}).get(path_key)
    if not isinstance(confirmed, list) or len(confirmed) != len(days) or not confirmed:
        return days

    from shared.toc_quality import normalize_topic

    merged_days = []
    for authored, agenda in zip(days, confirmed):
        if not isinstance(agenda, dict) or normalize_topic(authored.get("topic")) != normalize_topic(agenda.get("topic")):
            # Never attach a confirmed agenda to a different module or order.
            return days
        merged = deepcopy(authored)
        for key in ("learning_objectives", "delivery_steps", "minutes", "assessment", "date", "weekday"):
            if agenda.get(key) not in (None, "", []):
                merged[key] = deepcopy(agenda[key])
        if agenda.get("content_quality_stage"):
            merged["content_quality_stage"] = agenda["content_quality_stage"]
        if agenda.get("content_enrichment_version"):
            merged["content_enrichment_version"] = agenda["content_enrichment_version"]
        # The detailed authored day keeps its subtopics, lab, deliverable,
        # acceptance checks, scenarios and module designs. Keep review status
        # explicit even when the agenda itself has been confirmed.
        merged_days.append(merged)
    return merged_days


def _is_foundation_topic(item: dict) -> bool:
    text = " ".join([
        str(item.get("topic") or ""),
        " ".join(str(value) for value in item.get("subtopics") or []),
    ]).lower()
    markers = (" basics", "basic ", "fundamentals", "foundation", "orientation", "introduction", "getting started")
    return any(marker in f" {text}" for marker in markers)


def _select_topics(domain: dict, duration: int, level: str = "", client_knowledge: bool = False) -> list:
    duration = max(1, min(int(duration or 1), 100))
    compact_days = list(domain.get("days") or [])
    if compact_days:
        normalized_level = _normalize_level(level)
        # A short intermediate DevOps programme must be a deliberate learning
        # path, not an evenly sampled fragment of the 30-day curriculum.
        # In particular, a 10-day client programme needs Docker before
        # Kubernetes, and must not add Azure when the baseline is AWS-focused.
        if (
            str(domain.get("name") or "").strip().lower() == "devops"
            and duration == 10
            and normalized_level == "intermediate"
        ):
            required_topics = (
                "DevOps Orientation, SDLC and Agile Delivery",
                "Linux Fundamentals for DevOps",
                "Git and GitHub Collaboration",
                "Jenkins Fundamentals",
                "Docker Fundamentals",
                "Kubernetes Architecture",
                "AWS DevOps Foundations",
                "Terraform Infrastructure as Code",
                "DevSecOps and Quality Gates",
                "Capstone Demo and Certification Roadmap",
            )
            by_topic = {str(day.get("topic") or ""): day for day in compact_days}
            selected = [
                _standardize_compact_day_item(by_topic[topic], domain.get("name", "Training"))
                for topic in required_topics
                if topic in by_topic
            ]
            if len(selected) == 10:
                return selected
        capstones = [day for day in compact_days if "capstone" in str(day.get("topic") or "").lower()]
        curriculum = [day for day in compact_days if day not in capstones]
        slots = duration - 1 if capstones and duration >= 5 else duration
        total = len(curriculum)

        # The source curriculum is already ordered from foundation to production
        # practice. Select a depth band, preserving that order, instead of inventing
        # level-specific titles or filling gaps with synthetic project days.
        if normalized_level == "intermediate":
            start, end = 0, max(int(total * 0.80), slots)
        elif normalized_level in {"advanced", "mixed"}:
            start, end = 0, total
        else:
            start, end = 0, max(int(total * 0.45), slots)
        level_band = curriculum[start:end]
        if normalized_level == "beginner":
            compact_source = deepcopy(level_band[:min(slots, len(level_band))])
        elif normalized_level == "mixed":
            compact_source = _sample_across_bands(level_band, min(slots, len(level_band)))
        elif slots <= 5 and normalized_level in {"intermediate", "advanced"} and not client_knowledge:
            # A short programme cannot afford to re-teach the opening days to
            # experienced participants. Intermediate keeps the orientation day
            # and samples the middle of the course; advanced starts from the
            # second half and assumes the basics are prerequisites.
            count = min(slots, len(level_band))
            if normalized_level == "intermediate":
                anchors = deepcopy(level_band[:1]) if count > 1 else []
                tail = level_band[max(1, total // 4):]
            else:
                anchors = []
                tail = level_band[total // 2:]
            if len(tail) < count - len(anchors):
                tail = level_band[len(anchors):]
            compact_source = anchors + _sample_progressive(tail, count - len(anchors))
        else:
            compact_source = _sample_cumulative(level_band, min(slots, len(level_band)))
        if capstones and duration >= 5:
            compact_source.append(capstones[-1])
        selected = [_standardize_compact_day_item(day, domain.get("name", "Training")) for day in compact_source[:duration]]
        if len(selected) >= duration:
            return selected[:duration]
        # Longer than this course: continue with the rest of this course and the
        # technology's other datasets before adding practice days.
        # Saved client knowledge is never padded with catalog days; only its own days and practice days.
        pool = [] if client_knowledge else [(index / max(1, len(curriculum)), day, "this course") for index, day in enumerate(curriculum)
                                            if day not in compact_source] + _same_technology_pool(domain.get("name"))
        return _plan_long_programme(selected, pool, duration, domain.get("name", "Training"))

    level_map = domain.get("level_map") or {}
    capstone_source = level_map.get("capstone") or []
    capstone = deepcopy(capstone_source[0]) if capstone_source else {
        "topic": f"{domain.get('name', 'Training')} Capstone Project",
        "subtopics": ["Requirements", "Design", "Implementation", "Testing", "Demo"],
        "tools": [domain.get("name", "Training")],
        "lab": "End-to-end capstone project",
    }
    if duration == 1:
        return [capstone]

    slots_before_capstone = duration - 1
    ordered = _ordered_unique_topics(domain, level)
    if _normalize_level(level) == "mixed":
        selected = _sample_across_bands(ordered, min(slots_before_capstone, len(ordered)))
    else:
        selected = _sample_progressive(ordered, min(slots_before_capstone, len(ordered)))

    project_index = 1
    revision_index = 1
    while len(selected) < slots_before_capstone:
        remaining = slots_before_capstone - len(selected)
        if remaining <= 2:
            selected.append(_revision_day(revision_index))
            revision_index += 1
        else:
            selected.append(_project_day(project_index, domain.get("name", "Training")))
            project_index += 1

    selected.append(capstone)
    return selected[:duration]


def _jira_activity(domain: dict, day_number: int, topic_name: str, notes: str = "") -> str:
    jira = domain.get("jira_practice") or {}
    daily = jira.get("daily") or ["Update sprint board", "Log time", "Move cards"]
    weekly = jira.get("weekly") or ["Sprint review", "Retrospective"]
    if day_number % 5 == 0:
        return f"{weekly[(day_number // 5 - 1) % len(weekly)]}; review progress for {topic_name}"
    if "jira" in str(notes or "").lower():
        return f"{daily[(day_number - 1) % len(daily)]}; create stories/subtasks for {topic_name}"
    return daily[(day_number - 1) % len(daily)]


PYTHON_SUBTOPIC_DETAILS = {
    "setup": ["Variables and assignment", "Naming conventions", "Built-in data types", "Indentation and code blocks", "Simple debugging"],
    "basics": ["Comments and docstrings", "Keywords and identifiers", "Naming conventions", "Indentation and code blocks", "Type conversion and simple debugging"],
    "control flow": ["Boolean expressions", "Nested conditions", "range() and iteration", "break, continue and pass", "Function arguments and return values"],
    "data structures": ["Indexing and slicing", "Mutability and copying", "Nested collections", "Iteration patterns", "Choosing the right collection"],
    "object-oriented": ["Constructors and instance state", "Class and static methods", "Composition versus inheritance", "Abstract classes", "Dataclasses and object representation"],
    "file handling": ["Text versus binary files", "Paths and directories", "Encoding considerations", "Logging failures", "Resource cleanup and validation"],
    "modules": ["Import resolution", "Project package structure", "Dependency pinning", "Virtual-environment workflow", "Publishing and reuse conventions"],
    "numpy": ["Array creation and dtypes", "Shape and reshape", "Vectorization", "Aggregation functions", "Handling missing and invalid values"],
    "pandas": ["Series operations", "Index management", "Missing-value treatment", "Aggregation and pivoting", "Data export and validation"],
    "api": ["Request and response models", "Status codes", "Input validation", "Authentication basics", "Error handling and API testing"],
    "fastapi": ["Dependency injection", "Pydantic validation", "Async endpoints", "Middleware", "OpenAPI testing"],
    "django": ["URL routing", "Model relationships", "Forms and validation", "Authentication and permissions", "Testing and deployment structure"],
    "testing": ["Test organization", "Fixtures and parametrization", "Mocking dependencies", "Coverage analysis", "Failure diagnosis"],
    "database": ["Connections and transactions", "Parameterized queries", "Schema mapping", "Indexes and query performance", "Error handling and migrations"],
    "async": ["Coroutines and tasks", "Event-loop behavior", "Concurrency limits", "Timeouts and cancellation", "Async error handling"],
    "capstone": ["Requirement decomposition", "Architecture design", "Incremental implementation", "Automated testing", "Documentation, demonstration and review"],
}


def _subtopic_target(topic_name: str) -> int:
    topic = str(topic_name or "").lower()
    very_large_markers = ("capstone", "project", "end-to-end")
    large_markers = ("architecture", "integration", "deployment", "security", "troubleshooting", "advanced")
    small_markers = ("basic", "fundamental", "foundation", "introduction", "orientation", "setup", "syntax", "variable", "overview")
    if any(marker in topic for marker in very_large_markers):
        return 4
    if any(marker in topic for marker in large_markers):
        return 5
    if any(marker in topic for marker in small_markers):
        return 4
    return 4


def _python_subtopics(topic_name: str, source_subtopics: list, target: int) -> list:
    values = [str(value).strip() for value in source_subtopics if str(value).strip()]
    topic_key = str(topic_name or "").lower()
    additions = next((items for marker, items in PYTHON_SUBTOPIC_DETAILS.items() if marker in topic_key), [
        "Implementation workflow", "Input and output validation", "Common errors and edge cases",
        "Debugging techniques", "Testing and maintainability practices",
    ])
    seen = {value.lower() for value in values}
    for addition in additions:
        if addition.lower() not in seen:
            values.append(addition)
            seen.add(addition.lower())
        if len(values) >= target:
            break
    for addition in ("Worked example", "Guided coding practice", "Review questions"):
        if len(values) >= target:
            break
        if addition.lower() not in seen:
            values.append(addition)
            seen.add(addition.lower())
    return values


def _enrich_daily_subtopics(domain_name: str, topic_name: str, source_subtopics: list) -> list:
    target = _subtopic_target(topic_name)
    if "python" in str(domain_name or "").lower():
        return _python_subtopics(topic_name, source_subtopics, target)
    values = [str(value).strip() for value in source_subtopics if str(value).strip()]
    additions = [
        "Terminology and scope",
        "Key components and responsibilities",
        "Configuration or workflow steps",
        "Implementation approach",
        "Integration considerations",
        "Hands-on use case",
        "Validation and testing",
        "Common mistakes and edge cases",
        "Troubleshooting approach",
        "Industry best practices",
        "Review questions and applied assessment",
    ]
    seen = {value.lower() for value in values}
    for addition in additions:
        if addition.lower() not in seen:
            values.append(addition)
            seen.add(addition.lower())
        if len(values) >= target:
            break
    return values


_GENERIC_LAB_ACTIVITIES = {
    "",
    "guided hands-on exercise",
    "guided hands-on exercise and evidence review",
    "guided lab",
    "guided configuration exercise",
    "practical exercise",
    "build a practical workflow",
    "implement a client-style use case",
    "extended lab",
}


def _is_generic_lab_activity(value: str) -> bool:
    normalized = " ".join(str(value or "").strip().lower().split())
    return normalized in _GENERIC_LAB_ACTIVITIES


def _specific_lab_activity(topic_name: str, tools) -> str:
    if isinstance(tools, (list, tuple, set)):
        tool_text = ", ".join(str(tool).strip() for tool in tools if str(tool).strip())
    else:
        tool_text = str(tools or "the listed tools").strip()
    tool_text = tool_text or "the listed tools"
    return (
        f"Configure, implement, validate, and troubleshoot {topic_name} using {tool_text}; "
        "submit working output, validation evidence, and one resolved failure scenario"
    )


def _day_learning_objectives(topic_name: str, tools) -> list:
    tool_text = ", ".join(tools) if isinstance(tools, list) else str(tools or "the listed tools")
    return [
        f"Explain the design choices and operational purpose of {topic_name}",
        f"Implement {topic_name} using {tool_text}",
        f"Validate the implementation, diagnose a realistic failure, and document the resolution",
        "Relate the deliverable to acceptance criteria, evidence, and Agile/Jira tracking",
    ]


STANDARD_STEP_BASIS = "Proposed seven-hour day; the trainer confirms timings during review"
# Minutes for the four delivery steps of a 7-hour day: 90 concepts + 60 demonstrations, the
# 150-minute main lab, 60 minutes of independent troubleshooting, 60 minutes of check and recap.
_STEP_SPLIT = {"explain": 150, "guided": 150, "independent": 60, "assessment": 60}
_CAPSTONE_STEP_SPLIT = {"explain": 30, "guided": 240, "independent": 60, "assessment": 90}


def _step_kind(method: str) -> str:
    text = str(method or "").lower()
    if "assess" in text:
        return "assessment"
    if "independent" in text:
        return "independent"
    if "guided" in text:
        return "guided"
    return "explain" if "explan" in text or "demonstrat" in text else ""


def _standard_step_minutes(steps, topic: str):
    """The course file's four delivery steps with the standard minutes, when they have none.

    Course files carry specific step activities and evidence but often no minutes. Only steps
    with no minutes at all, in the usual four kinds, are filled; anything else returns None.
    """
    steps = [step for step in steps or [] if isinstance(step, dict)]
    if len(steps) != 4 or any(step.get("minutes") not in (None, "", 0) for step in steps):
        return None
    if not all(str(step.get("activity") or "").strip() and str(step.get("evidence") or "").strip() for step in steps):
        return None
    kinds = [_step_kind(step.get("method")) for step in steps]
    if sorted(kinds) != sorted(_STEP_SPLIT):
        return None
    split = _CAPSTONE_STEP_SPLIT if "capstone" in str(topic or "").lower() else _STEP_SPLIT
    return [{**step, "minutes": split[kind]} for step, kind in zip(steps, kinds)]


def _day_entry(domain: dict, item: dict, day_number: int, total_days: int, notes: str) -> dict:
    topic_name = item.get("topic") or f"Day {day_number} Topic"
    preserve_content = bool(item.get("content_quality_stage"))
    source_subtopics = list(deepcopy(item.get("subtopics") or [])) if preserve_content else _enrich_daily_subtopics(
        str(domain.get("name") or "Training"), topic_name, list(item.get("subtopics") or [])
    )
    subtopics = list(source_subtopics)
    trainer_facing_subtopics = subtopics[:5] if "devops" in str(domain.get("name") or "").lower() else None
    if trainer_facing_subtopics and item.get("course_level") == "beginner":
        trainer_facing_subtopics = trainer_facing_subtopics[:3]
    fallback_topics = [
        f"{topic_name} hands-on implementation",
        f"{topic_name} troubleshooting scenarios",
        f"{topic_name} best practices and review",
        f"{topic_name} trainer Q&A and knowledge check",
    ]
    fallback_index = 0
    while not preserve_content and len(subtopics) < 8:
        subtopics.append(fallback_topics[fallback_index % len(fallback_topics)])
        fallback_index += 1
    tools = item.get("tools") or [domain.get("name", "Training")]
    candidate_lab = item.get("lab") or item.get("lab_task") or ""
    lab = candidate_lab if preserve_content or not _is_generic_lab_activity(candidate_lab) else _specific_lab_activity(topic_name, tools)
    jira_focus = item.get("jira_focus") or _jira_activity(domain, day_number, topic_name, notes)
    title = f"Day {day_number}: {topic_name}"
    if not preserve_content and day_number == total_days and total_days >= 5 and "capstone" not in topic_name.lower():
        title = f"Day {day_number}: Capstone Project + Certification Roadmap"
        topic_name = "Capstone Project + Certification Roadmap"
        lab = "Final project implementation, demo, retrospective, and certification roadmap review"
        jira_focus = "Final sprint review, retrospective, release notes, and stakeholder demo"
    agenda_topics = trainer_facing_subtopics or subtopics

    def covered(*indexes: int) -> str:
        selected = [agenda_topics[index] for index in indexes if index < len(agenda_topics)]
        return ", ".join(selected) if selected else f"{topic_name} guided practice"

    morning_1 = covered(0, 1, 2)
    morning_2 = covered(3, 4)
    afternoon_1 = covered(5, 6, 7)

    entry = {
        "day": day_number,
        # Preserve an approved schedule held in a compact dataset.  A supplied
        # training_dates value may still replace this later in
        # _enrich_programme_pack, but generating a TOC without that argument
        # must not silently discard the saved schedule.
        "date": str(item.get("date") or ""),
        "weekday": str(item.get("weekday") or ""),
        "title": title,
        "focus_area": topic_name,
        "subtopics": subtopics,
        **({"trainer_facing_subtopics": trainer_facing_subtopics} if trainer_facing_subtopics is not None else {}),
        "tools": " + ".join(tools),
        "lab": lab,
        "jira_focus": jira_focus,
        "morning_session": {
            "time": "9:00 AM - 1:00 PM",
            "title": f"{topic_name} - Concepts",
            "topics": [
                {"time": "9:00 - 10:30", "topic": morning_1, "type": "lecture"},
                {"time": "10:30 - 10:45", "topic": "Break", "type": "break"},
                {"time": "10:45 - 12:15", "topic": morning_2, "type": "demo"},
                {"time": "12:15 - 1:00", "topic": f"Knowledge check, use cases, and Q&A for {topic_name}", "type": "qa"},
            ],
        },
        "afternoon_session": {
            "time": "1:00 PM - 5:00 PM",
            "title": f"{topic_name} - Hands-on",
            "topics": [
                {"time": "1:00 - 2:30", "topic": afternoon_1, "type": "lecture"},
                {"time": "2:30 - 2:45", "topic": "Break", "type": "break"},
                {"time": "2:45 - 4:00", "topic": f"Lab: {lab}", "type": "lab"},
                {"time": "4:00 - 5:00", "topic": f"Jira: {jira_focus}", "type": "jira"},
            ],
        },
        **({key: deepcopy(item[key]) for key in (
            "deliverable", "assessment", "scenario", "scenarios", "modules", "roadmap", "delivery_steps", "delivery_basis",
            "proposed_fields", "preparation_requirements", "acceptance_checks", "prerequisites",
            "source_urls", "review_status", "content_quality_stage", "content_enrichment_version",
            "source_verification",
            "minutes", "duration_basis", "unresolved_questions", "outline", "design", "design_ref") if key in item}
           if topic_name == item.get("topic") else {}),
        "learning_objectives": (deepcopy(item.get("learning_objectives"))
            if topic_name == item.get("topic") and item.get("learning_objectives")
            else _day_learning_objectives(topic_name, tools)),
        "jira_practice": [
            jira_focus,
            "Create/update Epics, Stories, Tasks, Subtasks, acceptance criteria, and story points",
            "Move tasks across the sprint board and review progress with comments/time logs",
        ],
    }


    entry.setdefault("deliverable", f"{topic_name} implementation, validation results, and troubleshooting notes")
    entry.setdefault("acceptance_checks", [
        {"input_or_condition": f"Complete the primary {topic_name} workflow", "expected_result": "The workflow completes successfully", "evidence": "Submitted output and execution log"},
        {"input_or_condition": f"Apply an invalid or boundary case to {topic_name}", "expected_result": "The case is rejected or handled according to the stated rule", "evidence": "Captured result and explanation"},
        {"input_or_condition": f"Review the {topic_name} implementation for operational readiness", "expected_result": "Known risks and a corrective action are documented", "evidence": "Checklist and trainer review notes"},
    ])
    entry.setdefault("prerequisites", [f"Basic concepts and tool access for {topic_name}"])
    entry.setdefault("preparation_requirements", [f"Prepare a starter workspace, expected result, and one exception case for {topic_name}"])
    entry.setdefault("minutes", 420)
    entry.setdefault("duration_basis", "Proposed seven-hour module budget within the daily training schedule")
    entry.setdefault("proposed_fields", [])
    entry.setdefault("delivery_steps", [
        {"activity": f"Explain and demonstrate the core {topic_name} workflow", "evidence": "Participant notes and demonstrated starting state", "minutes": 120},
        {"activity": f"Guide participants through the {topic_name} hands-on implementation", "evidence": "Working implementation and command or action log", "minutes": 150},
        {"activity": f"Run validation, exception handling, and review for {topic_name}", "evidence": "Acceptance results, failure explanation, and submitted deliverable", "minutes": 150},
    ])
    if preserve_content:
        for key in (
            "lab", "lab_task", "deliverable", "assessment", "scenario", "scenarios", "modules", "outline", "design", "design_ref",
            "learning_objectives", "acceptance_checks", "prerequisites",
            "preparation_requirements", "delivery_steps", "minutes",
            "duration_basis", "delivery_basis", "source_urls", "review_status",
            "content_quality_stage", "content_enrichment_version",
            "content_before_manual_rewrite", "proposed_fields", "source_verification",
        ):
            if key in item:
                entry[key] = deepcopy(item[key])
    timed_steps = None if preserve_content else _standard_step_minutes(entry["delivery_steps"], topic_name)
    if timed_steps:
        # Keep the course file's own activities and evidence; only the missing minutes are filled.
        entry["delivery_steps"] = timed_steps
        entry["minutes"] = 420
        entry["duration_basis"] = entry.get("duration_basis") or STANDARD_STEP_BASIS
    elif not preserve_content and not (len(entry["delivery_steps"]) >= 3 and all(isinstance(step, dict) and isinstance(step.get("minutes"), (int, float)) and step.get("minutes", 0) > 0 for step in entry["delivery_steps"])):
        entry["delivery_steps"] = [
            {"activity": f"Explain and demonstrate the core {topic_name} workflow", "evidence": "Participant notes and demonstrated starting state", "minutes": 120},
            {"activity": f"Guide participants through the {topic_name} hands-on implementation", "evidence": "Working implementation and command or action log", "minutes": 150},
            {"activity": f"Run validation, exception handling, and review for {topic_name}", "evidence": "Acceptance results, failure explanation, and submitted deliverable", "minutes": 150},
        ]
        entry["minutes"] = 420
    # The detailed module design is stored apart from the course file; read it only for this
    # day, and only while the day still teaches the module it was designed for.
    if not isinstance(entry.get("design"), dict) and isinstance(item.get("design_ref"), dict) \
            and topic_name == item.get("topic"):
        from app.module_design_store import design_for
        design = design_for(item["design_ref"])
        if design:
            entry["design"] = design
    return entry


def _complete_generated_day_subtopics(day: dict, domain_name: str) -> None:
    """Add supporting detail to generated curricula while retaining authored topics."""
    topics = _as_list(day.get("subtopics"))
    target = _subtopic_target(str(day.get("focus_area") or day.get("title") or ""))
    if len(topics) < target:
        day["subtopics"] = _enrich_daily_subtopics(
            domain_name, str(day.get("focus_area") or day.get("title") or "Training"), topics)


def _clean_session_topics(session: dict, fallback_focus: str) -> dict:
    session = dict(session or {})
    raw_topics = list(session.get("topics") or [])
    agenda_items = []
    for item in raw_topics:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        topic_type = str(item.get("type") or "").strip().lower()
        if not topic:
            continue
        if topic_type == "break" or topic.lower() in {"break", "lunch", "tea break"}:
            continue
        agenda_items.append({"time": item.get("time") or "", "topic": topic, "type": topic_type or "lecture"})

    agenda_cursor = 0
    break_count = 0

    def is_expected_pause(topic: str, slot: str, topic_type: str) -> bool:
        nonlocal break_count
        clean_topic = topic.lower()
        clean_slot = str(slot or "").lower()
        if topic_type != "break" or clean_topic not in {"break", "lunch", "tea break"}:
            return False
        if clean_topic == "lunch":
            allowed = clean_slot.strip().startswith(("12:", "1:")) and break_count < 2
        else:
            allowed = clean_slot.strip().startswith(("10:30", "10:45", "2:15", "2:30", "3:00", "3:15")) and break_count < 1
        if allowed:
            break_count += 1
        return allowed

    def next_agenda(slot: str, topic_type: str) -> dict:
        nonlocal agenda_cursor
        if agenda_cursor < len(agenda_items):
            agenda = agenda_items[agenda_cursor]
            agenda_cursor += 1
            return {**agenda, "time": slot or agenda.get("time") or ""}
        fallback_type = topic_type if topic_type and topic_type != "break" else "lecture"
        return {
            "time": slot or "",
            "topic": f"{fallback_focus} topic discussion, demo, and guided practice",
            "type": fallback_type,
        }

    repaired = []
    for item in raw_topics:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        topic_type = str(item.get("type") or "").strip().lower()
        slot = item.get("time") or ""
        if is_expected_pause(topic, slot, topic_type):
            repaired.append({"time": item.get("time") or "", "topic": topic.title(), "type": "break"})
            continue
        repaired.append(next_agenda(slot, topic_type))

    session["topics"] = repaired or [
        {"time": "", "topic": f"{fallback_focus} concepts and agenda walkthrough", "type": "lecture"},
        {"time": "", "topic": f"{fallback_focus} guided demo", "type": "demo"},
        {"time": "", "topic": f"Lab: Apply {fallback_focus} in a practical exercise", "type": "lab"},
    ]
    return session


def _programme_phase(week_number: int, total_weeks: int) -> str:
    if week_number == total_weeks:
        return "Capstone, readiness assessment, and presentation"
    if week_number == 1:
        return "Orientation, foundations, and professional delivery practices"
    if week_number == 2:
        return "Core concepts, tools, and guided troubleshooting"
    if week_number < total_weeks - 1:
        return "Applied implementation, scenarios, and operational practice"
    return "Consolidation, simulation, and capstone preparation"


def _training_start_date(value: str) -> datetime | None:
    raw = str(value or "")
    # Client emails commonly write ranges as “21 September to 25 September
    # 2026”, “21-25 September 2026” or “September 21-25, 2026”; use the first
    # day and the shared trailing year. Ranges are matched before single
    # dates so the end date is never taken as Day 1.
    separator = r"\s*(?:[-\u2013\u2014]|to|till|until|through)\s*"
    range_patterns = (
        (rf"\b(\d{{1,2}})\s+([A-Za-z]{{3,9}}){separator}\d{{1,2}}\s+[A-Za-z]{{3,9}},?\s+(\d{{4}})\b", (1, 2, 3)),
        (rf"\b(\d{{1,2}}){separator}\d{{1,2}}\s+([A-Za-z]{{3,9}}),?\s+(\d{{4}})\b", (1, 2, 3)),
        (rf"\b([A-Za-z]{{3,9}})\s+(\d{{1,2}}){separator}(?:[A-Za-z]{{3,9}}\s+)?\d{{1,2}},?\s+(\d{{4}})\b", (2, 1, 3)),
    )
    for pattern, (day_group, month_group, year_group) in range_patterns:
        for match in re.finditer(pattern, raw, re.IGNORECASE):
            text = f"{match.group(day_group)} {match.group(month_group)} {match.group(year_group)}"
            for fmt in ("%d %B %Y", "%d %b %Y"):
                try:
                    return datetime.strptime(text, fmt)
                except ValueError:
                    continue
    match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", raw)
    if match:
        return datetime.strptime(match.group(0), "%Y-%m-%d")
    match = re.search(r"\b[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4}\b", raw)
    if match:
        for fmt in ("%B %d, %Y", "%b %d, %Y"):
            try:
                return datetime.strptime(match.group(0), fmt)
            except ValueError:
                continue
    match = re.search(r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b", raw)
    if match:
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(match.group(0), fmt)
            except ValueError:
                continue
    for fmt in ("%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y"):
        match = re.search(r"\b\d{1,2}[-/]?(?:[A-Za-z]{3}|\d{1,2})[-/]?\d{4}\b", raw)
        if match:
            try:
                return datetime.strptime(match.group(0), fmt)
            except ValueError:
                continue
    return None


def _business_dates(start: datetime | None, count: int) -> list[str]:
    if not start:
        return ["" for _ in range(count)]
    dates = []
    current = start
    while len(dates) < count:
        # Training runs Monday through Saturday. Sunday is intentionally
        # skipped when allocating the day-wise client schedule.
        if current.weekday() < 6:
            dates.append(current.strftime("%d-%b-%Y"))
        current += timedelta(days=1)
    return dates


def _meaningful_category(day: dict, is_final_day: bool = False) -> str:
    """Derive a client-facing module name instead of the generic Core Learning label."""
    topic = str(day.get("focus_area") or day.get("title") or day.get("topic") or "Training Module")
    tools = str(day.get("tools") or "")
    text = f"{topic} {tools}".lower()
    if is_final_day or "capstone" in text or "final project" in text:
        return "Final Capstone Project"
    category_rules = (
        (("devsecops", "sonarqube", "trivy", "snyk", "security gate"), "DevSecOps and Quality Gates"),
        (("release", "blue-green", "blue green", "canary"), "Release Management and Deployment Strategies"),
        (("agile", "sdlc", "devops orientation", "devops concept"), "DevOps Concepts and Agile Delivery"),
        (("aws", "ec2", "s3", "iam"), "AWS Cloud and DevOps (hands-on)"),
        (("azure", "acr"), "Azure Cloud and DevOps (hands-on)"),
        (("gcp", "google cloud"), "GCP Cloud and DevOps (hands-on)"),
        (("kubernetes", "kubectl", "helm", "aks", "eks", "gke"), "Kubernetes and Container Orchestration (hands-on)"),
        (("docker", "container"), "Containerization Technologies (hands-on)"),
        (("jenkins", "ci/cd", "ci-cd", "pipeline"), "CI/CD Pipeline (hands-on)"),
        (("sre", "observability", "monitoring", "logging", "datadog"), "SRE and Observability"),
        (("linux", "shell", "network", "ssh", "web basics"), "Linux and Infrastructure Foundations (hands-on)"),
        (("git", "source code", "version control"), "Source Code Management"),
        (("ai", "llm", "agent", "langchain", "langgraph"), "AI and DevOps Automation"),
        (("python", "scripting", "automation"), "Programming and Automation Foundations"),
        (("database", "sql"), "Database Technologies (hands-on)"),
        (("frontend", "react", "angular", "javascript"), "Frontend Development (hands-on)"),
        (("backend", "spring", "django", "fastapi", "api"), "Backend Development (hands-on)"),
        (("testing", "selenium", "quality assurance"), "Testing and Quality Assurance (hands-on)"),
    )
    for keywords, category in category_rules:
        if any(keyword in text for keyword in keywords):
            return category
    return topic


def _enrich_programme_pack(toc: dict, audience_level: str = "", training_dates: str = "") -> dict:
    """Add the programme and assessment reasoning used by delivery-ready TOCs."""
    days = toc.get("days") or []
    duration = len(days)
    total_weeks = max(1, (duration + 4) // 5)
    dates = _business_dates(_training_start_date(training_dates), duration)
    audience = audience_level or f"{toc.get('level', 'Intermediate').title()} learners"
    weekly_plan = []
    assessments = []
    for week_index in range(total_weeks):
        start = week_index * 5
        week_days = days[start:start + 5]
        topics = [str(day.get("focus_area") or "Training") for day in week_days]
        week_number = week_index + 1
        outcome = (
            "Demonstrate job readiness through an end-to-end simulation and presentation."
            if week_number == total_weeks
            else f"Apply {toc.get('domain')} concepts in guided scenarios and document outcomes clearly."
        )
        weekly_plan.append({
            "week": week_number,
            "theme": _programme_phase(week_number, total_weeks),
            "key_topics": topics,
            "days": len(week_days),
            "assessment_activity": "Final capstone simulation and readiness assessment" if week_number == total_weeks else "Scenario role-play, weekly knowledge check, and facilitator feedback",
            "outcome": outcome,
        })
        assessments.append({
            "week": f"Week {week_number}",
            "assessment_type": "Capstone Simulation + Final Assessment" if week_number == total_weeks else "Weekly Knowledge Check + Scenario Role-Play",
            "topics_covered": ", ".join(topics),
            "format": "Observed scenario, short knowledge check, and practical evidence" if week_number == total_weeks else "20-question knowledge check plus scenario-based team exercise",
            "pass_threshold": "75% and facilitator rubric satisfactory" if week_number == total_weeks else "70% and facilitator rubric satisfactory",
            "action_if_not_passed": "Individual coaching plan and reassessment" if week_number == total_weeks else "Trainer coaching, targeted practice, and one reassessment",
        })
    for index, day in enumerate(days):
        day["week"] = index // 5 + 1
        # A compact course dataset may already carry an approved client
        # schedule.  Do not erase it merely because a generation request did
        # not repeat ``training_dates``.  An explicit request date still wins.
        if dates[index]:
            day["date"] = dates[index]
        else:
            day["date"] = str(day.get("date") or "")
        day["category"] = _meaningful_category(day, index == duration - 1)
        if day.get("assessment"):
            # Authored and catalog days carry a day-specific assessment; do not
            # replace it with the generic weekly wording.
            continue
        if (index + 1) % 5 == 0 and index + 1 < duration:
            day["assessment"] = "Weekly knowledge check and scenario role-play"
        elif index == duration - 1:
            day["assessment"] = "Final capstone simulation, presentation, and readiness assessment"
        else:
            day["assessment"] = "Daily knowledge check and lab evidence"
    toc["programme_philosophy"] = {
        "target_audience": audience,
        "programme_goal": f"Build practical {toc.get('domain')} capability through progressive concepts, guided practice, scenarios, and a final capstone.",
        "design_approach": "Each day pairs foundation concepts with applied work. Weekly scenario practice and evidence-based assessments confirm readiness before progressing.",
        "assessment_strategy": "Daily checks, weekly role-plays, milestone feedback, and a final capstone simulation measure applied competence rather than memorisation.",
    }
    toc["weekly_programme"] = weekly_plan
    toc["assessment_framework"] = assessments
    toc["capstone_plan"] = {
        "approach": "Incremental capstone: learners add one deliverable each week and receive facilitator feedback before the final demonstration.",
        "checkpoints": [f"Week {week['week']}: capstone checkpoint and feedback" for week in weekly_plan[:-1:2]],
        "finale": "Final week: end-to-end scenario, documented deliverable, demonstration, and retrospective.",
    }
    toc["reasoning"] = {
        "curriculum_sequence": "Foundation before implementation; implementation before scenario simulation; simulation before capstone.",
        "assessment_rule": "Every five delivery days end with evidence-based assessment and feedback.",
        "day_design_rule": "Every day contains concept learning, guided demonstration, practical activity, and a measurable outcome.",
    }
    _check_level_depth(toc, _normalize_level(toc.get("level")))
    return toc


# Explicit intermediate modules for combined corporate programmes.  Compact
# datasets are deliberately progressive from beginner setup, which is useful
# for foundation batches but wrong when a client asks for intermediate level.
INTERMEDIATE_COMBINED_TRACKS = {
    "devops": [
        ("Source, Build and Artifact Strategy", ["trunk-based vs GitFlow", "semantic versioning", "build lifecycle", "artifact repositories", "branch protection"], ["Git", "GitHub", "Maven", "Nexus"], "Implement a protected pull-request workflow and publish a versioned artifact"),
        ("CI/CD Pipeline Engineering", ["Jenkinsfile design", "pipeline libraries", "test and quality gates", "artifact promotion", "credentials management"], ["Jenkins", "GitHub Actions", "SonarQube"], "Build a tested multi-stage pipeline with gated artifact promotion"),
        ("Container Engineering and Supply Chain", ["multi-stage Dockerfiles", "layer optimization", "registries", "SBOM", "image signing and scanning"], ["Docker", "Trivy", "Syft", "Cosign"], "Build, scan, sign and publish a production container image"),
        ("Kubernetes Application Delivery", ["Deployments and Services", "Ingress", "ConfigMaps and Secrets", "probes", "resource requests and limits"], ["Kubernetes", "kubectl"], "Deploy and troubleshoot a resilient multi-service application"),
        ("Helm, GitOps and Release Strategies", ["Helm templating", "environment values", "Argo CD reconciliation", "blue-green and canary", "rollback"], ["Helm", "Argo CD", "Argo Rollouts"], "Package an application and execute a controlled GitOps release and rollback"),
        ("Infrastructure as Code at Scale", ["Terraform modules", "remote state and locking", "workspace strategy", "policy checks", "plan review"], ["Terraform", "S3", "OPA"], "Provision a reusable environment from reviewed Terraform modules"),
        ("Configuration and Secrets Automation", ["Ansible roles", "idempotency", "inventories", "Vault integration", "configuration drift"], ["Ansible", "HashiCorp Vault"], "Automate secure server configuration and validate idempotency"),
        ("DevSecOps and Policy Gates", ["SAST and SCA", "container scanning", "secret detection", "policy as code", "remediation workflow"], ["SonarQube", "Trivy", "Snyk", "OPA"], "Enforce security gates and remediate a deliberately vulnerable build"),
        ("Observability, SRE and Incident Response", ["SLI and SLO design", "PromQL", "logs and traces", "alert routing", "error budgets and runbooks"], ["Prometheus", "Grafana", "ELK", "OpenTelemetry"], "Diagnose a production incident using metrics, logs and traces"),
        ("Integrated Production Delivery Capstone", ["architecture and backlog", "IaC provisioning", "secure CI/CD", "Kubernetes GitOps release", "observability and rollback drill"], ["GitHub", "Jenkins", "Terraform", "Kubernetes", "Argo CD", "Grafana"], "Deliver, observe and recover an end-to-end application platform"),
    ],
    "aws": [
        ("AWS IAM and Network Design", ["least privilege", "IAM roles", "VPC", "subnets", "security groups"], ["AWS IAM", "VPC"], "Design a secure application network and role model"),
        ("AWS Container Delivery", ["ECR", "ECS/EKS", "ALB", "autoscaling"], ["ECR", "ECS", "EKS"], "Deploy a container service with load balancing"),
        ("AWS CI/CD and IaC", ["CodePipeline", "CodeBuild", "Terraform", "parameter management"], ["AWS CodePipeline", "Terraform"], "Automate an AWS application deployment"),
        ("AWS Monitoring and Cost Control", ["CloudWatch", "logs", "alarms", "tagging", "budgets"], ["CloudWatch", "AWS Budgets"], "Create operational alarms and cost controls"),
    ],
    "azure": [
        ("Azure Identity and Landing Zone", ["Entra ID", "managed identities", "VNets", "NSGs", "Key Vault"], ["Azure Entra ID", "Azure Key Vault"], "Configure secure service identity and secret access"),
        ("Azure DevOps CI/CD", ["YAML pipelines", "service connections", "variable groups", "approvals"], ["Azure DevOps"], "Build a gated multi-stage release pipeline"),
        ("AKS Application Delivery", ["AKS", "ACR", "ingress", "workload identity"], ["AKS", "ACR"], "Deploy and expose a containerized application on AKS"),
        ("Azure Observability", ["Azure Monitor", "Log Analytics", "Application Insights", "alerts"], ["Azure Monitor"], "Instrument an application and create actionable alerts"),
    ],
    "kubernetes": [
        ("Kubernetes Workloads and Networking", ["Deployments", "Services", "Ingress", "ConfigMaps", "Secrets"], ["kubectl", "Kind"], "Deploy a multi-service application with ingress"),
        ("Kubernetes Security and Storage", ["RBAC", "service accounts", "network policies", "PV/PVC"], ["Kubernetes", "OPA"], "Apply least privilege and persistent storage"),
        ("Helm and Production Operations", ["Helm charts", "values", "upgrades", "rollback", "resource limits"], ["Helm", "k9s"], "Package, deploy, and roll back an application"),
    ],
    "python": [
        ("Python API and Data Integration", ["REST clients", "Pydantic models", "JSON validation", "database access"], ["Python", "httpx", "Pydantic"], "Build a typed API integration service"),
        ("Python Automation and Reliability", ["asyncio", "logging", "retries", "pytest", "configuration"], ["Python", "pytest"], "Create a tested automation tool with retry and observability"),
    ],
    "agentic ai": [
        ("Agent Workflows with Tools", ["tool schemas", "structured outputs", "ReAct", "state management"], ["Python", "LangChain", "LangGraph"], "Build a tool-using agent with validated actions"),
        ("Production Agentic RAG", ["retrieval", "evaluation", "guardrails", "tracing", "human approval"], ["LangGraph", "Vector DB", "OpenTelemetry"], "Build and evaluate a grounded enterprise RAG agent"),
    ],
}


# Expert modules for a combined corporate programme.  This is intentionally a
# different path from intermediate: learners design and operate governed,
# resilient platforms rather than repeat implementation-level configuration.
ADVANCED_COMBINED_TRACKS = {
    "devops": [
        ("Platform Engineering and Golden Paths", ["platform product model", "developer experience metrics", "self-service templates", "backstage catalog", "guardrails", "service ownership"], ["Backstage", "GitHub", "Terraform", "Kubernetes"], "Design a self-service golden path that creates a governed service repository, infrastructure baseline and delivery workflow"),
        ("Enterprise CI/CD Architecture", ["pipeline topology", "build isolation", "ephemeral environments", "approval policy", "artifact promotion", "cross-region release"], ["GitHub Actions", "Jenkins", "Argo CD", "Nexus"], "Implement a policy-controlled multi-environment release architecture with traceable promotion and rollback"),
        ("Software Supply Chain Security", ["SLSA levels", "SBOM lifecycle", "provenance", "image signing", "dependency risk", "admission controls"], ["Syft", "Cosign", "Trivy", "Kyverno"], "Create and enforce signed-build provenance, SBOM scanning and Kubernetes admission controls for a release"),
        ("Progressive Delivery and Reliability Engineering", ["error budgets", "canary analysis", "feature flags", "automated rollback", "capacity signals", "release risk"], ["Argo Rollouts", "Prometheus", "Grafana", "Flagger"], "Run a metrics-driven canary deployment that automatically rolls back after an SLO breach"),
        ("Infrastructure Governance and Policy as Code", ["module contract design", "state isolation", "policy testing", "drift detection", "compliance evidence", "change governance"], ["Terraform", "OPA", "Sentinel", "Atlantis"], "Build a governed infrastructure change workflow with policy tests, plan review and drift remediation"),
        ("SRE Incident Command and Chaos Engineering", ["incident command", "runbooks", "game days", "fault injection", "postmortems", "reliability backlog"], ["Chaos Mesh", "PagerDuty", "Grafana", "OpenTelemetry"], "Conduct a controlled failure exercise, coordinate incident response and produce an evidence-based corrective-action backlog"),
        ("DevSecOps Operating Model and Executive Metrics", ["DORA metrics", "risk exceptions", "control ownership", "audit trails", "FinOps signals", "platform roadmap"], ["Jira", "Grafana", "OpenTelemetry", "Cloud Cost Tools"], "Create an executive-ready platform scorecard linking delivery speed, reliability, security controls and cost trends"),
    ],
    "aws": [
        ("AWS Multi-Account Landing Zone Governance", ["AWS Organizations", "SCPs", "Control Tower", "identity federation", "network segmentation", "audit account"], ["AWS Control Tower", "AWS Organizations", "IAM Identity Center", "CloudTrail"], "Design and validate a multi-account landing zone with preventive controls, delegated administration and centralized audit evidence"),
        ("Resilient EKS and Regional Architecture", ["multi-AZ design", "EKS control plane", "node strategies", "private endpoints", "cross-region recovery", "traffic management"], ["Amazon EKS", "Route 53", "AWS Global Accelerator", "AWS Backup"], "Architect and test a failure-tolerant EKS workload with regional recovery, traffic failover and recovery objectives"),
        ("AWS FinOps, Observability and Compliance Automation", ["allocation tags", "cost anomaly detection", "CloudWatch insights", "Config rules", "Security Hub", "evidence automation"], ["AWS Cost Explorer", "AWS Config", "Security Hub", "CloudWatch"], "Implement cost guardrails, compliance alerts and an operational dashboard for a production workload"),
    ],
    "azure": [
        ("Azure Enterprise Landing Zone and Identity Governance", ["management groups", "Azure Policy", "Entra ID", "PIM", "hub-spoke networking", "private endpoints"], ["Azure Landing Zones", "Microsoft Entra ID", "Azure Policy", "Defender for Cloud"], "Design an enterprise landing zone with least-privilege access, policy enforcement and private service connectivity"),
        ("AKS Fleet, GitOps and Workload Identity", ["AKS fleet", "workload identity", "Azure CNI", "private cluster", "GitOps", "upgrade orchestration"], ["AKS", "Azure Arc", "Flux", "Azure Container Registry"], "Operate a governed AKS fleet using GitOps, workload identity, controlled upgrades and image-policy enforcement"),
        ("Azure Reliability, Security and Cost Optimisation", ["Azure Monitor", "Application Insights", "Defender alerts", "Azure Advisor", "budgets", "chaos testing"], ["Azure Monitor", "Application Insights", "Azure Chaos Studio", "Azure Cost Management"], "Build an Azure reliability dashboard and execute a resilience drill with security and cost remediation actions"),
    ],
    "kubernetes": [
        ("Kubernetes Fleet Architecture and Multi-Tenancy", ["cluster tenancy", "namespaces", "resource quotas", "network isolation", "fleet management", "upgrade strategy"], ["Kubernetes", "Cluster API", "Cilium", "Kyverno"], "Design a multi-tenant cluster platform with isolation, fleet lifecycle controls and tenant onboarding standards"),
        ("Kubernetes Security, Service Mesh and Zero Trust", ["Pod Security Standards", "mTLS", "network policies", "external secrets", "OPA policies", "runtime security"], ["Istio", "Cilium", "Kyverno", "Falco"], "Enforce zero-trust service communication, workload policy and runtime detection for a microservices application"),
        ("Kubernetes SRE and Capacity Engineering", ["autoscaling", "HPA/VPA", "KEDA", "SLOs", "distributed tracing", "disaster recovery"], ["KEDA", "Prometheus", "Grafana", "Velero"], "Tune workload scaling from demand signals and validate recovery of a failed namespace using backups and observability evidence"),
    ],
    "python": [
        ("Python Automation Platform Design", ["package architecture", "plugin model", "typed contracts", "async orchestration", "idempotency", "secure configuration"], ["Python", "Pydantic", "httpx", "asyncio"], "Build a reusable asynchronous automation service with typed boundaries, idempotent actions and secure configuration handling"),
        ("Python Reliability, Testing and Performance Engineering", ["contract testing", "property testing", "load profiling", "structured logging", "OpenTelemetry", "failure injection"], ["pytest", "Hypothesis", "Locust", "OpenTelemetry"], "Create a reliability test suite, profile a bottleneck and instrument an automation workflow for production diagnostics"),
    ],
    "agentic ai": [
        ("Production Agent Architecture and Evaluation", ["agent state machines", "tool contracts", "model routing", "offline evaluation", "trace analysis", "human escalation"], ["LangGraph", "OpenAI API", "LangSmith", "OpenTelemetry"], "Build and evaluate a stateful tool-using agent with deterministic tool contracts, trace capture and human escalation"),
        ("LLMOps, Agent Governance and Safe Deployment", ["prompt versioning", "RAG quality", "red teaming", "guardrails", "PII controls", "cost and latency budgets"], ["LangGraph", "OpenTelemetry", "Vector DB", "Policy Engine"], "Deploy a governed agent workflow with evaluation gates, audit evidence, PII protection and production cost/latency controls"),
    ],
}


def _combined_track_key(technology: str) -> str:
    key = str(technology or "").strip().lower()
    aliases = {"agentic_ai": "agentic ai", "agentic": "agentic ai", "ai agents": "agentic ai", "k8s": "kubernetes"}
    return aliases.get(key, key)


def _intermediate_track_items(technology: str, days: int) -> list:
    items = INTERMEDIATE_COMBINED_TRACKS.get(_combined_track_key(technology)) or []
    return [
        {"topic": title, "subtopics": subtopics, "tools": tools, "lab": lab}
        for title, subtopics, tools, lab in items[:max(0, int(days or 0))]
    ]


def _advanced_track_items(technology: str, days: int) -> list:
    items = ADVANCED_COMBINED_TRACKS.get(_combined_track_key(technology)) or []
    return [
        {"topic": title, "subtopics": subtopics, "tools": tools, "lab": lab}
        for title, subtopics, tools, lab in items[:max(0, int(days or 0))]
    ]


# Topic titles that only belong in a beginner track.
_BEGINNER_TOPIC = re.compile(
    r"\b(?:setup|set up|syntax|basics?|fundamentals?|foundations?|introduction|intro|orientation|getting started|overview|first steps)\b",
    re.IGNORECASE,
)


def _combined_track_items(technology: str, days: int, level: str, domain_override: dict = None,
                          course: dict = None, used_shared: set = None, taught_topics: set = None) -> list:
    """Return the delivery-ready track for a technology in a combined programme.

    The compact domain datasets are useful for a single-domain course, but a
    combined programme needs a level-specific integrated path. This prevents
    short allocations from restarting at orientation while omitting advanced
    platform, governance, security and operational work.

    When the technology has a level course, days come from the requested level
    first, followed by the hand-written integrated modules.
    """
    requested_days = max(1, int(days or 1))
    normalized_level = _normalize_level(level)
    if domain_override:
        return _select_topics(deepcopy(domain_override), requested_days, normalized_level, client_knowledge=True)
    if normalized_level == "advanced":
        explicit = _advanced_track_items(technology, requested_days)
    elif normalized_level == "intermediate":
        explicit = _intermediate_track_items(technology, requested_days)
    else:
        explicit = []
    if len(explicit) >= requested_days:
        return explicit[:requested_days]
    taught = {_base_topic(topic) for topic in (taught_topics or ())}
    if course:
        from app.level_curriculum import combined_track
        level_days = combined_track(course, normalized_level, requested_days - len(explicit), used_shared,
                                    exclude_topics=[item.get("topic") for item in explicit], taught_topics=taught)
        if level_days is not None:
            return [_standardize_compact_day_item(day, course["domain"]) for day in level_days] + explicit

    domain = deepcopy(domain_override) if domain_override else (get_domain(technology, requested_days) or _generic_domain(technology))
    fallback = _select_topics(domain, requested_days, normalized_level)
    if domain.get("days"):
        pool = [_standardize_compact_day_item(day, domain.get("name", technology)) for day in domain["days"]
                if "capstone" not in str(day.get("topic") or "").lower()]
        if normalized_level in {"intermediate", "advanced"}:
            # Fill an intermediate or advanced allocation with later topics, not the course's opening days.
            later = [item for item in pool if not _BEGINNER_TOPIC.search(str(item.get("topic") or ""))]
            fallback = later + [item for item in fallback if _BEGINNER_TOPIC.search(str(item.get("topic") or ""))]
        else:
            # When the first days were already taught by another technology, continue with the next ones.
            fallback = fallback + pool
    selected = list(explicit)
    known_topics = {str(item.get("topic") or "").strip().lower() for item in selected} | taught
    for item in fallback:
        name = str(item.get("topic") or "").strip().lower()
        if name and name not in known_topics:
            selected.append(item)
            known_topics.add(name)
        if len(selected) >= requested_days:
            break
    # Continue after the highest sprint number already used, and apply a different
    # taught topic each time (never an earlier practice day).
    numbers = [int(match.group(1)) for item in selected
               for match in [re.search(r"Project Sprint (\d+)", str(item.get("topic") or ""))] if match]
    sprint = max(numbers, default=0) + 1
    taught_so_far = [item.get("topic") for item in selected if item.get("content_origin") != "generated_project_day"
                     and not re.search(r"Project Sprint \d+", str(item.get("topic") or ""))]
    turn = 0
    while len(selected) < requested_days:
        topic = taught_so_far[-(turn % len(taught_so_far)) - 1] if taught_so_far else None
        selected.append(_project_day(sprint, technology, [topic] if topic else []))
        sprint += 1
        turn += 1
    # Number the practice days 1, 2, 3 ... in the order they are taught.
    count = 0
    for item in selected:
        if item.get("content_origin") == "generated_project_day" and re.search(r"Project Sprint \d+", str(item.get("topic") or "")):
            count += 1
            item["topic"] = re.sub(r"Project Sprint \d+", f"Project Sprint {count}", item["topic"], count=1)
    return selected[:requested_days]


def generate_toc_from_dataset(domain_name: str, duration_days: int, level: str = "intermediate", mode: str = "Online", notes: str = "", domain_override: dict = None, audience_level: str = "", training_dates: str = "", requested_topics: str = "") -> dict:
    duration = max(1, min(int(duration_days or 1), 100))
    level = _normalize_level(level)
    # Saved client knowledge wins. Then topics the client named, designed from
    # every dataset for the technology. Otherwise the authored Beginner/
    # Intermediate/Advanced course, instead of cutting one mixed course.
    level_plan = topic_plan = None
    named_topics, covered_by_plan = [], False
    if not domain_override:
        from app.level_curriculum import level_programme
        level_plan = level_programme(domain_name, duration, level)
    if not domain_override and str(requested_topics or "").strip():
        from app.topic_planner import plan_requested_topics, requested_topic_list, uncovered_topics
        named_topics = requested_topic_list(requested_topics, domain_name)
        if named_topics:
            # Keep the normal plan (the level course, or a curated plan such as the
            # 10-day DevOps order) when it already teaches every named topic.
            if level_plan:
                normal_days = level_plan["days"]
            else:
                normal_source = get_domain(domain_name, duration)
                normal_days = _select_topics(normal_source, duration, level) if normal_source else []
            covered_by_plan = bool(normal_days) and not uncovered_topics(named_topics, normal_days)
            if not covered_by_plan:
                topic_plan = plan_requested_topics(domain_name, requested_topics, duration, level)
                if topic_plan and not topic_plan["days"]:
                    topic_plan = None
                if topic_plan:
                    level_plan = None
    if topic_plan:
        matched_domain = {"name": topic_plan["name"], "icon": "book", "days": topic_plan["days"],
                          "jira_practice": {}, "certifications": topic_plan["certifications"]}
        domain = matched_domain
        topics = [_standardize_compact_day_item(day, domain["name"]) for day in topic_plan["days"]]
        if len(topics) < duration:
            topics = _plan_long_programme(topics, _same_technology_pool(domain["name"], domain_name), duration, domain["name"])
    elif level_plan:
        matched_domain = level_plan["domain"]
        domain = matched_domain
        topics = [_standardize_compact_day_item(day, domain["name"]) for day in level_plan["days"]]
        if not domain_override:
            compact_domain = get_domain(domain_name, duration)
            if compact_domain:
                topics = _apply_confirmed_learning_path(compact_domain, topics, duration, level)
        if len(topics) < duration:
            topics = _plan_long_programme(topics, _same_technology_pool(domain["name"], domain_name), duration, domain["name"])
    else:
        matched_domain = deepcopy(domain_override) if domain_override else get_domain(domain_name, duration)
        domain = matched_domain or _generic_domain(domain_name)
        topics = _select_topics(domain, duration, level, client_knowledge=bool(domain_override))
    days = [_day_entry(domain, item, index + 1, duration, notes) for index, item in enumerate(topics)]
    for day in days:
        _complete_generated_day_subtopics(day, str(domain.get("name") or domain_name))
    tools = []
    for item in topics:
        for tool in item.get("tools") or []:
            if tool not in tools:
                tools.append(tool)
    certs = domain.get("certifications") or [f"Relevant {domain.get('name')} certification roadmap"]
    overview_table = [
        {"day": day["day"], "focus_area": day["focus_area"], "primary_tools": day["tools"], "jira_focus": day["jira_focus"]}
        for day in days
    ]
    tools_reference = [
        {"category": "Primary Tools", "items": [f"{tool} - used in hands-on labs and project delivery" for tool in tools[:12]]},
        {"category": "Project Management", "items": ["Jira - epics, stories, tasks, sprint board, reports", "Agile ceremonies - planning, review, retrospective"]},
    ]
    normalized_level = str(level or "").strip().lower()
    if normalized_level == "intermediate":
        prerequisites = [
            f"Working knowledge of the core concepts and standard workflows used in {domain.get('name')}",
            f"Prior hands-on exposure to {domain.get('name')} or equivalent project experience",
            "Laptop with administrator access and the required lab software/accounts",
        ]
        learning_outcomes = [
            f"Design and implement production-oriented {domain.get('name')} workflows",
            "Apply reusable patterns, integrations, validation, and quality controls",
            "Troubleshoot realistic implementation and integration failures",
            "Evaluate implementation choices using maintainability, security, and performance criteria",
            "Deliver and defend an end-to-end capstone using measurable evidence",
        ]
    elif normalized_level == "advanced":
        prerequisites = [
            f"Strong production experience with {domain.get('name')} and its core toolchain",
            "Experience designing, troubleshooting, and operating distributed systems",
            "Laptop with administrator access and the required lab software/accounts",
        ]
        learning_outcomes = [
            f"Architect secure, scalable, and resilient {domain.get('name')} solutions",
            "Evaluate design trade-offs using reliability, security, performance, and cost evidence",
            "Diagnose complex failures and design automation and governance controls",
            "Lead architecture reviews and scenario-based technical evaluations",
            "Deliver and defend an enterprise-grade capstone architecture",
        ]
    elif normalized_level == "mixed":
        prerequisites = [
            "The cohort includes basic, intermediate, and advanced participants",
            "Foundations are taught before later practice so no single experience level is assumed",
            "Laptop with administrator access and the required lab software/accounts",
        ]
        learning_outcomes = [
            f"Explain the foundations of {domain.get('name')} and complete the guided setup labs",
            f"Implement intermediate {domain.get('name')} workflows with validation",
            f"Apply advanced {domain.get('name')} practice for scale, security, and troubleshooting",
            "Compare basic, intermediate, and advanced approaches for the same client scenario",
            "Complete a capstone that uses foundation, implementation, and advanced topics",
        ]
    else:
        prerequisites = [
            "Laptop with required software access",
            "Basic computer and internet usage",
            f"Interest in learning {domain.get('name')} through practical labs",
        ]
        learning_outcomes = [
            f"Understand {domain.get('name')} concepts from foundation to implementation",
            "Complete daily hands-on labs and milestone assignments",
            "Use industry tools in realistic project workflows",
            "Track delivery using Agile/Jira practices",
            "Complete final capstone and certification roadmap review",
        ]
    if level_plan:
        # The authored level course states what learners need and achieve at this level.
        prerequisites = list(level_plan["prerequisites"]) or prerequisites
        learning_outcomes = list(level_plan["outcomes"]) or learning_outcomes
    course_name = str(domain.get("name") or "Training").strip() or "Training"
    # Dataset names such as "Python Mastery" already include the suffix.
    course_title = course_name if re.search(r"\bmastery$", course_name, re.IGNORECASE) else f"{course_name} Mastery"
    toc = {
        "title": course_title,
        "subtitle": f"{duration}-Day Intensive Training Program",
        "domain": domain.get("name"),
        "duration_days": duration,
        "level": level,
        "mode": mode,
        "overview": (
            f"This {duration}-day {domain.get('name')} program is generated by the Training TOC Agent using a structured domain curriculum. "
            f"It combines concepts, daily labs, Agile/Jira practice, milestone reviews, and a final capstone for {level} learners in {mode} mode."
        ),
        "overview_table": overview_table,
        "prerequisites": prerequisites,
        "learning_outcomes": learning_outcomes,
        "days": days,
        "tools_software": tools,
        "tools_reference": tools_reference,
        "hiring_preparation": [
            f"Screening Test: 30-45 minute MCQ/practical test covering core {domain.get('name')} concepts and tools",
            "Practical Assignment: hands-on task aligned with the client training requirement",
            "Mock Interview: trainer explains concepts, tools, troubleshooting approach, and delivery examples",
            "Trainer Demo: 15-20 minute sample teaching session with Q&A",
            "Evaluation Checklist: communication, technical depth, lab readiness, real-time examples, and client fit",
        ],
        "assessment_plan": [
            "Daily knowledge check or lab review",
            "Weekly practical assignment for programs longer than 5 days",
            "Mid-program project review for 20+ day programs",
            "Final capstone demo and viva-style technical discussion",
        ],
        "certification_roadmap": certs,
        "certification_guidance": f"Recommended certification path: {', '.join(certs)}.",
        "trainer_notes": "Generated by the Training TOC Agent from the curriculum knowledge base. Gemini may be used only for optional wording polish.",
        "agent": {
            "source": ("admin_knowledge_base" if domain_override else "requested_topics" if topic_plan
                       else "level_dataset" if level_plan else "domain_dataset"),
            "domain_found": bool(domain_override or topic_plan or level_plan or get_domain(domain_name, duration)),
            "requested_days": duration,
            "mode": mode,
            "level": level,
            **({"levels_used": level_plan["levels_used"], "category": level_plan["category"]} if level_plan else {}),
        },
    }
    if level_plan:
        toc["category"] = level_plan["category"]
    drafted = [day["focus_area"] for item, day in zip(topics, days)
               if any(isinstance(module, dict) and module.get("content_origin") == "model_draft_pending_technical_review"
                      for module in item.get("modules") or [])]
    if drafted:
        _flag_for_review(toc, f"Modules on {len(drafted)} day(s) are model drafts pending technical review: "
                              + "; ".join(drafted[:5]) + ("; ..." if len(drafted) > 5 else ""))
    if covered_by_plan:
        toc["topic_plan"] = {"requested": named_topics, "covered": {topic: [] for topic in named_topics},
                             "missing": [], "not_scheduled": [], "level_notes": [],
                             "basis": "The standard plan for this level already teaches every requested topic"}
    if topic_plan:
        toc["agent"]["levels_used"] = topic_plan["levels_used"]
        toc["topic_plan"] = {key: topic_plan[key] for key in ("requested", "covered", "missing", "not_scheduled", "level_notes")}
        for note in topic_plan["level_notes"]:
            toc.setdefault("review_warnings", []).append(note)
        if topic_plan["missing"]:
            _flag_for_review(toc, "No dataset teaches these requested topics; add content or confirm with the client: "
                                  + ", ".join(topic_plan["missing"]))
        if topic_plan["not_scheduled"]:
            _flag_for_review(toc, f"These requested topics did not fit in {duration} days; add days or drop other topics: "
                                  + ", ".join(topic_plan["not_scheduled"]))
    toc['unsupported_curriculum'] = not bool(matched_domain)
    # A practice day that landed on the final day becomes the capstone, so count the days as built.
    practice_days = sum(item.get("content_origin") == "generated_project_day" and day["focus_area"] == item.get("topic")
                        for item, day in zip(topics, days))
    toc["practice_days"] = practice_days
    if matched_domain and practice_days * 5 > duration:
        # Shown on the TOC and in the export; it does not change the approval status.
        note = (f"The datasets hold {duration - practice_days} days of distinct {domain.get('name')} content; "
                f"{practice_days} of {duration} days are project practice days built on the topics taught. "
                "Confirm the plan or add course content for this length.")
        toc.setdefault("review_warnings", []).append(note)
        toc.setdefault("quality", {}).setdefault("review_warnings", []).append(note)
        if duration > 30 and practice_days * 2 > duration:
            # A long programme that is mostly practice days is not a designed course.
            _flag_for_review(toc, f"More than half of this {duration}-day programme is practice days; "
                                  "review the plan with the trainer before delivery.")
    toc = _enrich_programme_pack(toc, audience_level, training_dates)
    result = validate_toc(toc, duration)
    return result


# Categories whose capstone is a deployed system to operate (deploy, observe, roll back).
_OPERATIONAL_CATEGORIES = {
    "Cloud", "DevOps and CI/CD", "Observability and SRE", "Networking", "Cybersecurity and Identity",
    "Backend, APIs and Web Servers", "Generative AI and Agents",
}
# One concrete capstone task per category, used when no authored capstone covers the request.
_CAPSTONE_WORK = {
    "Programming Languages": "Implement and unit-test the code that ties the solution together",
    "Web and Full Stack Development": "Build the user interface and its API end to end",
    "Backend, APIs and Web Servers": "Expose and secure the solution's APIs",
    "Mobile Development": "Build and test the mobile client against the solution's API",
    "Databases": "Design the data model, key queries and backup approach",
    "Data Engineering and Analytics": "Build the pipeline from source data to report with data-quality checks",
    "Data Science and Machine Learning": "Train, evaluate and compare models with documented metrics",
    "Generative AI and Agents": "Ground, evaluate and guard the AI workflow",
    "Cloud": "Deploy the solution on the requested cloud services",
    "DevOps and CI/CD": "Automate build, test and deployment with a pipeline",
    "Observability and SRE": "Instrument the solution and define alerts and service level objectives",
    "Networking": "Design and verify the network path, DNS and access rules",
    "Cybersecurity and Identity": "Threat-model the solution and verify its security controls",
    "Testing and QA": "Run the automated functional, API and performance test suites and report results",
    "Enterprise Platforms (ERP, CRM, ITSM)": "Configure one end-to-end business process across the platforms",
    "Project Management": "Plan and track the capstone with a sprint board and status report",
}


def _base_topic(name) -> str:
    """A day title without its "Technology: " prefix, for comparing topics across technologies."""
    return re.sub(r"^[^:]{1,40}:\s*", "", str(name or "")).strip().lower()


def _combined_sequence_warnings(days: list, day_levels: list) -> list:
    """Problems a per-day check misses: the same topic under two technologies, and
    beginner topics placed inside an intermediate or advanced track."""
    warnings, seen = [], {}
    for day in days:
        base = _base_topic(day.get("focus_area"))
        if base in seen:
            warnings.append(f"Day {day.get('day')} repeats the topic of Day {seen[base]}: {day.get('focus_area')}")
        else:
            seen[base] = day.get("day")
    for day, day_level in zip(days, day_levels):
        if day_level in {"intermediate", "advanced"} and _BEGINNER_TOPIC.search(str(day.get("focus_area") or "")):
            warnings.append(f"Day {day.get('day')} is a beginner topic inside an {day_level} track: {day.get('focus_area')}")
    return warnings


def generate_combined_toc_from_datasets(allocations: list[dict], level: str = "intermediate", mode: str = "Online", notes: str = "", audience_level: str = "", training_dates: str = "", domain_overrides: dict = None) -> dict:
    """Create one delivery-ready TOC from explicit per-technology day allocations.

    Each allocation may set its own ``level`` (for example Python intermediate with
    AWS beginner). Technologies with a level course use it; shared topics are taught
    once; integration days are added when both technologies of a pair are requested.
    """
    from app.level_curriculum import canonical_name, combined_capstone, get_level_course, integration_days
    level = _normalize_level(level)
    normalized = []
    for allocation in allocations or []:
        name = str(allocation.get("technology") or allocation.get("domain") or "").strip()
        days = int(allocation.get("days") or 0)
        if name and days > 0:
            entry = {"technology": name, "days": days}
            if allocation.get("level"):
                entry["level"] = _normalize_level(allocation["level"])
            normalized.append(entry)
    if not normalized:
        raise ValueError("At least one technology allocation is required")

    duration = sum(item["days"] for item in normalized)
    names = [item["technology"] for item in normalized]
    combined_name = " + ".join(names)
    domains = []
    combined_days = []
    day_levels = []
    allocation_reasoning = []
    combined_tools = []
    day_number = 1
    domain_overrides = domain_overrides or {}
    with_capstone = duration >= 5

    # Integration days go at the end of the later technology's block, keeping at
    # least two of that technology's own days and the final capstone slot.
    canonical = [canonical_name(name).lower() for name in names]
    hosted = [[] for _ in normalized]
    for pair, integration_day in integration_days(canonical):
        host = max(canonical.index(name.lower()) for name in pair)
        reserve = 1 if with_capstone and host == len(normalized) - 1 else 0
        if normalized[host]["days"] - reserve - (len(hosted[host]) + 1) >= 2:
            hosted[host].append(_standardize_compact_day_item(integration_day, " + ".join(pair)))

    used_shared = set()
    for index, allocation in enumerate(normalized):
        technology = allocation["technology"]
        track_level = allocation.get("level") or level
        override = domain_overrides.get(technology.strip().lower())
        course = None if override else get_level_course(technology)
        if override:
            domain = deepcopy(override)
        elif course:
            domain = {"name": course["domain"], "icon": course.get("icon") or "book", "days": [],
                      "certifications": list(course.get("certifications") or []),
                      "tools": list(course.get("tools") or [])}
        else:
            domain = get_domain(technology, allocation["days"]) or _generic_domain(technology)
        domains.append(domain)
        integrations = hosted[index]
        selected_items = _combined_track_items(technology, allocation["days"] - len(integrations), track_level,
                                               override, course=course, used_shared=used_shared,
                                               taught_topics={_base_topic(day.get("focus_area")) for day in combined_days})
        if technology.lower() != str(domain.get("name") or "").lower():
            for item in selected_items:
                item["topic"] = f"{technology}: {item.get('topic') or 'Core Concepts'}"
        elif course:
            for item in selected_items:
                if technology.lower() not in str(item.get("topic") or "").lower():
                    item["topic"] = f"{technology}: {item.get('topic')}"
        else:
            # Practice days of two catalog technologies can apply topics with the same
            # name; a short technology label keeps every day title unique.
            label = re.split(r"\s+(?:–|â€“|-)\s+", technology)[0].strip() or technology
            for item in selected_items:
                if item.get("content_origin") == "generated_project_day" and not str(item.get("topic") or "").startswith(label):
                    item["topic"] = f"{label}: {item.get('topic')}"
        if with_capstone and index == len(normalized) - 1 and selected_items:
            # The last day is replaced by the programme capstone, so integration days go before it.
            block = selected_items[:-1] + integrations + selected_items[-1:]
        else:
            block = selected_items + integrations
        allocation_reasoning.append({
            "technology": technology,
            "allocated_days": allocation["days"],
            "level": track_level,
            "source": "admin_knowledge_base" if override else "level_dataset" if course else "domain_dataset",
            "selection_rule": (f"Selected from the {track_level} level course, continuing into the next level only when more days are needed."
                               if course else f"Selected from the {track_level} depth band while preserving curriculum prerequisite order."),
            "selected_topics": [str(item.get("topic") or "Training topic") for item in block],
            "integration_days": [str(item.get("topic")) for item in integrations],
            "day_range": f"Day {day_number}-Day {day_number + allocation['days'] - 1}",
        })
        for item in block:
            day_entry = _day_entry(domain, item, day_number, duration, notes)
            _complete_generated_day_subtopics(day_entry, technology)
            combined_days.append(day_entry)
            day_levels.append(None if any(item is extra for extra in integrations) else track_level)
            for tool in item.get("tools") or []:
                if tool not in combined_tools:
                    combined_tools.append(tool)
            day_number += 1

    authored_capstone = None
    if with_capstone and combined_days and len(normalized) >= 2 and not domain_overrides.get(names[-1].strip().lower()):
        authored_capstone = combined_capstone(canonical)
    if authored_capstone:
        combined_days[-1] = _day_entry(domains[-1], _standardize_compact_day_item(authored_capstone, combined_name),
                                       duration, duration, notes)
        day_levels[-1] = None
    elif with_capstone and combined_days:
        final_version = str(combined_days[-1].get("content_enrichment_version") or "")
        # Only a manually authored final module (or saved client knowledge) keeps its
        # content. Catalog days carry an enrichment version too, but they are regular
        # modules, so the programme still ends with an integrated capstone.
        final_source = (domain_overrides.get(names[-1].strip().lower())
                        or (combined_days[-1].get("content_quality_stage") and not final_version.startswith("level-curriculum")))
        if not final_source:
            # Rebuild a clean final day so the capstone does not keep the replaced
            # module's deliverable, checks and delivery steps.
            combined_days[-1] = _day_entry(domains[-1], {"topic": f"Integrated {combined_name} Capstone",
                                                         "subtopics": [], "tools": names, "lab": "Integrated capstone"},
                                           duration, duration, notes)
            # Authored final-day modules retain their source topic and content.
            # Generated tracks receive a synthesized integrated capstone.
            includes_agentic_ai = any(
                re.search(r"\b(?:agentic\s*ai|llmops|ai\s+agents?)\b", name, re.I)
                for name in names
            )
            from app.level_curriculum import category_for
            categories = list(dict.fromkeys(filter(None, (category_for(name) for name in names))))
            operational = not categories or any(category in _OPERATIONAL_CATEGORIES for category in categories)
            final_day = combined_days[-1]
            final_day["title"] = f"Day {duration}: Integrated Capstone - {combined_name}"
            final_day["focus_area"] = f"Integrated {combined_name} Capstone"
            category_work = [_CAPSTONE_WORK[category] for category in categories if category in _CAPSTONE_WORK][:3]
            if operational:
                final_day["subtopics"] = [
                    "Integrate the requested technologies into one delivery workflow",
                    *category_work,
                    "Validate logs, deployment status, alerts and remediation recommendations",
                    "Apply secure identity, secrets handling, policy checks and approval gates",
                    ("Apply LLMOps evaluation gates, agent guardrails, human escalation and audit evidence"
                     if includes_agentic_ai else "Verify acceptance criteria, automated checks and delivery evidence"),
                    "Demonstrate rollback, incident triage and recovery decisions",
                    "Present the solution architecture, evidence and operational trade-offs",
                ]
                final_day["lab"] = f"Build, deploy, observe, troubleshoot and demonstrate an integrated {combined_name} delivery solution"
            else:
                # Data, ML, testing, enterprise-platform or language programmes are not
                # deployments to operate; their capstone is an integrated build and review.
                final_day["subtopics"] = [
                    f"Integrate {combined_name} into one end-to-end solution",
                    *category_work,
                    "Verify acceptance criteria, automated checks and delivery evidence",
                    "Present the solution design, evidence and trade-offs",
                ]
                final_day["lab"] = f"Build, test and demonstrate one integrated {combined_name} solution against a written client scenario"
            final_day["tools"] = " + ".join(combined_tools or names)
            final_day["learning_objectives"] = [
                "Integrate the requested technologies into one production-oriented delivery workflow",
                ("Validate deployment, observability, security controls, LLMOps evaluation gates and AI-agent guardrails using evidence"
                 if includes_agentic_ai else "Validate deployment, observability and security controls using test evidence"),
                "Explain design, rollback and incident-response decisions to stakeholders",
            ] if operational else [
                f"Combine {combined_name} skills in one end-to-end solution",
                "Verify the solution against written acceptance criteria",
                "Explain design decisions and trade-offs to stakeholders",
            ]
            final_day["morning_session"]["title"] = "Integrated Capstone - Design and Demonstration"
            final_day["afternoon_session"]["title"] = "Integrated Capstone - Hands-on"
            final_day["afternoon_session"]["topics"][2]["topic"] = f"Lab: {final_day['lab']}"
            # Session detail must agree with the replaced day-level capstone.
            for key, topics in (("morning_session", final_day["subtopics"][:3]),
                                ("afternoon_session", final_day["subtopics"][3:])):
                final_day[key]["topics"] = [{"topic": topic} for topic in topics]
            final_day["afternoon_session"]["topics"].append({"topic": f"Lab: {final_day['lab']}"})

    tools = list(combined_tools)
    certs = []
    for domain in domains:
        for tool in domain.get("tools") or []:
            if tool not in tools:
                tools.append(tool)
        for certification in domain.get("certifications") or []:
            if certification not in certs:
                certs.append(certification)

    toc = generate_toc_from_dataset(combined_name, duration, level, mode, notes, audience_level=audience_level, training_dates=training_dates)
    toc.update({
        "title": f"{combined_name} Combined Training Programme",
        "subtitle": f"{duration}-Day Integrated Training Program",
        "domain": combined_name,
        "duration_days": duration,
        "days": combined_days,
        "tools_software": tools,
        "certification_roadmap": certs or toc.get("certification_roadmap", []),
        "overview": f"A {duration}-day integrated programme with explicit allocations: " + ", ".join(f"{item['technology']} ({item['days']} days)" for item in normalized) + ". Each day combines explained concepts, guided demonstration, practical lab work, and a knowledge check.",
        "technology_allocations": normalized,
        "curriculum_decision_layer": {
            "allocation_rule": "Use the exact day allocation provided for each requested technology; never borrow days from another technology.",
            "sequence_rule": "Teach prerequisites and foundations before configuration, implementation, troubleshooting, and integrated practice.",
            "day_design_rule": "Each day includes explanation, demonstration, guided hands-on work, lab evidence, and a knowledge check.",
            "integration_rule": "Keep technology modules distinct, add integration days when both technologies of a pair are requested, and finish with one capstone that uses every technology.",
            "shared_topic_rule": "A topic shared by several technologies, such as cloud computing concepts, is taught once by the first technology that covers it.",
            "technology_reasoning": allocation_reasoning,
        },
    })
    if domain_overrides:
        toc.setdefault("agent", {})["source"] = "admin_knowledge_base"
    toc['unsupported_curriculum'] = any(
        not domain_overrides.get(item['technology'].strip().lower())
        and not get_level_course(item['technology'])
        and not get_domain(item['technology'], item['days'])
        for item in normalized
    )
    sequence_warnings = _combined_sequence_warnings(combined_days, day_levels)
    toc["quality"] = {
        "status": "requires_review" if sequence_warnings else "approved",
        "checks": ["Explicit technology allocations", "Level-specific modules", "Integrated capstone",
                   "No topic repeated across technologies", "No beginner topics inside intermediate or advanced tracks"],
        **({"review_warnings": sequence_warnings} if sequence_warnings else {}),
    }
    # The throwaway single-name TOC above has its own practice-day count and note; replace them
    # with the combined programme's own.
    toc.pop("topic_plan", None)
    toc["review_warnings"] = [w for w in toc.get("review_warnings") or [] if "project practice days" not in w]
    practice = sum(bool(re.search(r"\bProject Sprint \d+:", str(day.get("focus_area") or ""))) for day in combined_days)
    toc["practice_days"] = practice
    if practice * 5 > duration:
        toc["review_warnings"].append(f"{practice} of {duration} days are project practice days because the datasets "
                                      "for these technologies hold less distinct content than the allocation.")
    drafted = [day.get("focus_area") for day in combined_days
               if any(isinstance(module, dict) and module.get("content_origin") == "model_draft_pending_technical_review"
                      for module in day.get("modules") or [])]
    if drafted:
        _flag_for_review(toc, f"Modules on {len(drafted)} day(s) are model drafts pending technical review: "
                              + "; ".join(map(str, drafted[:5])) + ("; ..." if len(drafted) > 5 else ""))
    if not toc["review_warnings"]:
        toc.pop("review_warnings")
    toc = _enrich_programme_pack(toc, audience_level, training_dates)
    toc = validate_toc(toc, duration)
    return toc


def _as_list(value) -> list:
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()] if str(value or "").strip() else []


def validate_toc(toc_data: dict, duration_days: int) -> dict:
    toc = deepcopy(toc_data or {})
    previous_quality = deepcopy(toc.get("quality") or {})
    expected = max(1, min(int(duration_days or 1), 100))
    days = list(toc.get("days") or [])
    if len(days) > expected:
        days = days[:expected]
    while len(days) < expected:
        day_number = len(days) + 1
        days.append(_day_entry(_generic_domain("Training"), {"topic": "Extended Practice", "subtopics": ["Review", "Implementation", "Lab", "Assessment"], "tools": ["Training"], "lab": "Extended lab"}, day_number, expected, ""))
    for day in days:
        preserve_content = bool(day.get("content_quality_stage"))
        focus = day.get("focus_area") or day.get("title") or "Training"
        lab = str(day.get("lab") or day.get("lab_task") or "").strip()
        raw_tools = day.get("tools") or [toc.get("domain") or "Training"]
        if not lab or _is_generic_lab_activity(lab):
            day["lab"] = _specific_lab_activity(focus, raw_tools)
        subtopics = _as_list(day.get("subtopics"))
        target = _subtopic_target(str(focus))
        if not preserve_content and len(subtopics) < target:
            day["subtopics"] = _enrich_daily_subtopics(
                str(toc.get("domain") or "Training"), str(focus), subtopics)
        if not _as_list(day.get("learning_objectives")):
            day["learning_objectives"] = _day_learning_objectives(str(focus), raw_tools)
        for session_key in ("morning_session", "afternoon_session"):
            day[session_key] = _clean_session_topics(day.get(session_key) or {}, focus)
    toc["days"] = days
    toc["overview_table"] = [
        {"day": day.get("day"), "focus_area": day.get("focus_area"), "primary_tools": day.get("tools"), "jira_focus": day.get("jira_focus")}
        for day in days
    ]
    if not toc.get("hiring_preparation"):
        title = str(toc.get("title") or "Training").replace(" Mastery", "")
        toc["hiring_preparation"] = [
            f"Screening Test: 30-45 minute MCQ/practical test covering core {title} concepts and tools",
            "Practical Assignment: hands-on task aligned with the client training requirement",
            "Mock Interview: trainer explains concepts, tools, troubleshooting approach, and delivery examples",
            "Trainer Demo: 15-20 minute sample teaching session with Q&A",
            "Evaluation Checklist: communication, technical depth, lab readiness, real-time examples, and client fit",
        ]
    if not toc.get("assessment_plan"):
        toc["assessment_plan"] = [
            "Daily knowledge check or lab review",
            "Weekly practical assignment for programs longer than 5 days",
            "Mid-program project review for 20+ day programs",
            "Final capstone demo and viva-style technical discussion",
        ]
    toc["validation"] = {
        "requested_days": expected,
        "generated_days": len(days),
        "valid": len(days) == expected,
        "rules": [
            "Total days exactly match requested duration",
            "Every day has topics, tools, lab, and Jira practice",
            "Final day is reserved for capstone/certification when duration is 5+ days",
        ],
    }
    focus_names = [str(day.get("focus_area") or day.get("title") or "").strip().lower() for day in days]
    quality_passed = (
        not toc.get('unsupported_curriculum')
        and len(days) == expected
        and len(focus_names) == len(set(focus_names))
        and all(not _is_generic_lab_activity(day.get("lab")) for day in days)
        and all(len(_as_list(day.get("subtopics"))) >= _subtopic_target(day.get("focus_area") or day.get("title")) for day in days)
        and all(_as_list(day.get("learning_objectives")) for day in days)
    )
    toc["quality"] = {
        **previous_quality,
        "status": "approved" if quality_passed else "requires_regeneration",
        "checks": [
            "Exact requested day count",
            "Unique day-level modules",
            "Detailed subtopics for every day",
            "Specific practical lab for every day",
            "Measurable learning objectives for every day",
        ],
    }
    if previous_quality.get("status") in {"requires_review", "requires_regeneration"}:
        if toc["quality"]["status"] != "requires_regeneration":
            toc["quality"]["status"] = previous_quality["status"]
    # A complete-looking spreadsheet is not evidence of a deliverable training
    # programme. Evaluate participant activity, acceptance evidence, readiness
    # and timing before allowing a manual TOC to be treated as client-ready.
    from app.toc_evaluation import evaluate_toc
    evidence = evaluate_toc(toc, requested_days=expected)
    toc["quality"]["content_evaluation"] = evidence
    toc["quality"]["content_score"] = evidence["score"]
    if evidence["status"] == "fail" and evidence.get("blocking_issues"):
        toc["quality"]["status"] = "requires_regeneration"
        toc["quality"].setdefault("review_warnings", []).append(
            "Content evidence is incomplete; regenerate from reviewed modules before client delivery")
    elif (evidence["status"] == "review" and evidence.get("score", 0) < 85
          and toc["quality"]["status"] == "approved"
          and previous_quality.get("status") != "approved"):
        toc["quality"]["status"] = "requires_review"
        toc["quality"].setdefault("review_warnings", []).append(
            "Content evidence needs trainer review before client delivery")
    elif evidence["status"] == "review":
        toc["quality"].setdefault("review_warnings", []).append(
            "Some content evidence needs trainer review before client delivery")
    return toc
