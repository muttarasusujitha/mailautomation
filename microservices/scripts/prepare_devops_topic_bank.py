"""Build and check a modular DevOps topic bank from the level curriculum.

The source remains organized for course authors by level. This generated view
removes fixed day numbers so curriculum planning can combine modules into the
client's requested number of training days.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "services" / "trainer-service" / "app" / "datasets_levels" / "devops.json"
TARGET = ROOT / "services" / "trainer-service" / "app" / "datasets_compact" / "devops_topic_bank.json"
LEVELS = ("beginner", "intermediate", "advanced")


def build_bank(course: dict) -> dict:
    topics = []
    for level in LEVELS:
        track = (course.get("levels") or {}).get(level) or {}
        days = track.get("days") or []
        if len(days) != 20:
            raise ValueError(f"{level} track must provide 20 source topics; found {len(days)}")
        if not track.get("prerequisites") or not track.get("outcomes"):
            raise ValueError(f"{level} track needs prerequisites and measurable outcomes")
        for day_number, day in enumerate(days, 1):
            modules = day.get("modules") or []
            if not 3 <= len(modules) <= 4:
                raise ValueError(f"{level} day {day_number} must have 3 or 4 teachable modules")
            if sum(int(module.get("minutes") or 0) for module in modules) != 420:
                raise ValueError(f"{level} day {day_number} modules must total 420 minutes")
            for module_number, module in enumerate(modules, 1):
                scenarios = module.get("scenarios") or []
                if (not module.get("title") or not module.get("lab") or not module.get("deliverable")
                        or not module.get("objective") or not module.get("success_measure")
                        or not module.get("minutes") or int(module["minutes"]) < 30
                        or not (day.get("tools") or course.get("tools"))
                        or not 3 <= len(module.get("subtopics") or []) <= 5 or len(scenarios) < 3
                        or any(not isinstance(scenario, list) or len(scenario) != 4
                               or any(not str(value).strip() for value in scenario) for scenario in scenarios)):
                    raise ValueError(f"{level} day {day_number} module {module_number} is incomplete or too broad")
                source_locator = f"datasets_levels/devops.json#levels.{level}.days.{day_number}.modules.{module_number}"
                minutes = int(module["minutes"])
                explanation_minutes = max(5, round(minutes * 0.25 / 5) * 5)
                review_minutes = max(5, round(minutes * 0.15 / 5) * 5)
                lab_minutes = minutes - explanation_minutes - review_minutes
                if lab_minutes < 10:
                    raise ValueError(f"{level} day {day_number} module {module_number} leaves no useful lab time")
                record = {
                    "id": hashlib.sha256(source_locator.encode("utf-8")).hexdigest()[:24],
                    "topic": module["title"],
                    "level": level,
                    "source_day": day_number,
                    "subtopics": list(module["subtopics"]),
                    "tools": list(day.get("tools") or course.get("tools") or []),
                    "lab": module["lab"],
                    "deliverable": module["deliverable"],
                    "assessment": module["success_measure"],
                    "learning_objectives": [module["objective"]],
                    "minutes": minutes,
                    "delivery_steps": [
                        {"method": "Concept explanation and demonstration", "minutes": explanation_minutes,
                         "activity": "Explain and demonstrate " + ", ".join(module["subtopics"][:2]),
                         "evidence": "Working example and participant notes"},
                        {"method": "Hands-on lab", "minutes": lab_minutes,
                         "activity": module["lab"], "evidence": module["deliverable"]},
                        {"method": "Scenario review", "minutes": review_minutes,
                         "activity": "Check a failure or edge case from the module scenarios",
                         "evidence": module["success_measure"]},
                    ],
                    "prerequisites": list(day.get("prerequisites") or track.get("prerequisites") or []),
                    "preparation_requirements": list(day.get("preparation") or []),
                    "acceptance_checks": [
                        {"input_or_condition": case[0], "expected_result": case[2], "evidence": case[3]}
                        for case in scenarios
                    ],
                    "source_locator": source_locator,
                    "source_verification": "Automated structure and consistency checks only",
                    "review_status": "auto_qa_only",
                }
                topics.append(record)

    ids = [topic["id"] for topic in topics]
    titles = [topic["topic"].strip().casefold() for topic in topics]
    if len(ids) != len(set(ids)):
        raise ValueError("Generated topic IDs are not unique")
    if len(titles) != len(set(titles)):
        raise ValueError("Generated module titles are not unique")
    return {
        "domain": "DevOps",
        "name": "DevOps modular topic bank",
        "version": 1,
        "content_kind": "modular_topic_bank",
        "generation_policy": "Planner selects and sequences modules for requested level, technologies, outcomes, and duration.",
        "source_file": "datasets_levels/devops.json",
        "source_verification": "Automated structure and consistency checks only; no subject-matter review is claimed.",
        "review_status": "auto_qa_only",
        "topic_bank": topics,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write the generated topic bank for S3 publication")
    parser.add_argument("--check", action="store_true", help="Compare an existing generated file with its source")
    args = parser.parse_args()
    source = json.loads(SOURCE.read_text(encoding="utf-8-sig"))
    bank = build_bank(source)
    encoded = (json.dumps(bank, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    counts = {level: sum(topic["level"] == level for topic in bank["topic_bank"]) for level in LEVELS}
    if args.check:
        if not TARGET.exists() or TARGET.read_bytes().replace(b"\r\n", b"\n") != encoded:
            raise SystemExit("DevOps topic bank is missing or stale; run with --write")
    elif args.write:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_bytes(encoded)
    else:
        parser.error("choose --write or --check")
    print(json.dumps({"status": "auto_qa_passed", "topic_count": len(bank["topic_bank"]),
                      "topics_by_level": counts, "source": str(SOURCE),
                      "generated_file": str(TARGET) if args.write else None}, indent=2))


if __name__ == "__main__":
    main()
