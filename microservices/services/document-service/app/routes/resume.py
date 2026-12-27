"""Resume upload, parsing, and storage."""
import asyncio
import io
import json
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from shared.object_storage import delete_object, upload_bytes
from shared.trainer_experience import extract_domain_experience, extract_experience_years
from app.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

COMMON_SKILLS = [
    "Python", "Java", "JavaScript", "TypeScript", "React", "Angular", "Node.js",
    "Express.js", "MERN Stack", "Django", "Flask", "FastAPI", "Spring Boot",
    "HTML", "CSS", "Redux", "Next.js", "AWS", "Azure", "GCP",
    "Docker", "Kubernetes", "Terraform", "Jenkins", "DevOps", "Machine Learning",
    "Deep Learning", "Generative AI", "LangChain", "LLM", "OpenAI",
    "Data Engineering", "Spark", "Databricks", "Kafka", "Airflow",
    "SQL", "MongoDB", "PostgreSQL", "Cybersecurity", "SRE",
]
SKILL_PATTERNS = [
    ("Python", ["python", "python trainer"]),
    ("Java", ["java", "java trainer"]),
    ("JavaScript", ["javascript", "js"]),
    ("TypeScript", ["typescript", "ts"]),
    ("React", ["react", "react.js", "reactjs", "react trainer"]),
    ("Angular", ["angular"]),
    ("Vue.js", ["vue", "vue.js"]),
    ("Node.js", ["node", "node.js", "nodejs"]),
    ("Express.js", ["express", "express.js"]),
    ("MERN Stack", ["mern", "mern stack"]),
    ("MongoDB", ["mongodb", "mongo db"]),
    ("Django", ["django"]),
    ("Flask", ["flask"]),
    ("FastAPI", ["fastapi", "fast api"]),
    ("Spring Boot", ["spring boot"]),
    ("HTML", ["html"]),
    ("CSS", ["css"]),
    ("Redux", ["redux"]),
    ("Next.js", ["next.js", "nextjs"]),
    ("AWS", ["aws", "amazon web services"]),
    ("Azure", ["azure"]),
    ("GCP", ["gcp", "google cloud"]),
    ("Docker", ["docker"]),
    ("Kubernetes", ["kubernetes", "k8s"]),
    ("Jenkins", ["jenkins"]),
    ("Terraform", ["terraform"]),
    ("SQL", ["sql"]),
    ("PostgreSQL", ["postgresql", "postgres"]),
]

CATEGORY_RULES = [
    ("DevOps", ["devops", "docker", "kubernetes", "jenkins", "terraform", "ansible", "ci/cd", "prometheus", "grafana", "helm"]),
    ("Cloud", ["aws", "azure", "gcp", "cloud", "ec2", "s3", "lambda"]),
    ("Data Science", ["data science", "machine learning", "deep learning", "pandas", "numpy", "statistics", "tensorflow", "pytorch"]),
    ("Data Engineering", ["data engineering", "spark", "databricks", "kafka", "airflow", "etl", "bigquery"]),
    ("Cybersecurity", ["cybersecurity", "security", "soc", "siem", "ethical hacking", "vapt"]),
    ("Database", ["sql", "postgresql", "mysql", "mongodb", "oracle", "database"]),
    ("Frontend Development", ["react", "angular", "vue", "html", "css", "redux", "frontend"]),
    ("Backend Development", ["node.js", "node", "express", "django", "flask", "fastapi", "spring boot", "backend", "api"]),
    ("Programming Languages", ["python", "java", "javascript", "typescript", "c++", "c#", "go", "rust"]),
]

EMPTY_CATEGORIES = {"", "-", "unknown", "uncategorised", "uncategorized", "general", "multi-skillset", "not available"}
COMMON_LOCATION_NAMES = [
    "Bengaluru", "Bangalore", "Hyderabad", "Chennai", "Pune", "Mumbai", "Delhi",
    "New Delhi", "Gurugram", "Gurgaon", "Noida", "Kolkata", "Ahmedabad", "Jaipur",
    "Coimbatore", "Kochi", "Trivandrum", "Thiruvananthapuram", "Indore", "Nagpur",
    "Chandigarh", "Mysuru", "Mysore", "Visakhapatnam", "Vijayawada", "India",
]


def _extract_pdf_text(file_bytes: bytes) -> str:
    try:
        import fitz  # PyMuPDF
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            if doc.needs_pass:
                raise HTTPException(400, "PDF is password-protected. Remove the password and re-upload.")
            if len(doc) > 50:
                raise HTTPException(400, "Resume PDF exceeds the 50-page processing limit.")
            page_text = []
            ocr_unavailable = False
            for page in doc:
                text = page.get_text("text").strip()
                # Scanned resumes have no embedded text. OCR only those pages
                # to keep ordinary PDFs quick and avoid duplicating extracted text.
                if len(text) < 50 and page.get_images(full=True):
                    try:
                        ocr_page = page.get_textpage_ocr(language="eng", dpi=180, full=True)
                        text = page.get_text("text", textpage=ocr_page).strip() or text
                    except Exception as exc:
                        logger.warning("Resume PDF OCR unavailable: %s", exc)
                        ocr_unavailable = True
                page_text.append(text)
            extracted = "\n".join(page_text).strip()
            if len(extracted) < 50 and ocr_unavailable:
                raise HTTPException(422, "This appears to be a scanned PDF, but OCR could not read it. Upload a searchable PDF or DOCX.")
            return extracted
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Could not read PDF: {exc}") from exc


def _extract_docx_text(file_bytes: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(file_bytes))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(c.text for c in row.cells if c.text.strip())
    return "\n".join(parts).strip()


def extract_text(file_bytes: bytes, filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        text = _extract_pdf_text(file_bytes)
    elif lower.endswith(".docx"):
        text = _extract_docx_text(file_bytes)
    else:
        raise HTTPException(400, "Only PDF and DOCX resumes are supported.")
    if len(text.strip()) < 50:
        raise HTTPException(400, "Could not extract enough text from this file.")
    return text


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"", "-", "--", "unknown", "n/a", "na", "none", "null", "not available"}:
        return ""
    return text


def _clean_list(value: Any) -> List[str]:
    if isinstance(value, list):
        raw_items = value
    elif value:
        raw_items = re.split(r"[,;\n]", str(value))
    else:
        raw_items = []
    seen = set()
    items = []
    for item in raw_items:
        text = _clean_text(item)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            items.append(text)
    return items


def _unique_list(values: List[str]) -> List[str]:
    seen = set()
    items = []
    for value in values:
        text = _clean_text(value)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            items.append(text)
    return items


def _has_skill_alias(text: str, alias: str) -> bool:
    pattern = rf"(^|[^a-z0-9+#.]){re.escape(alias)}($|[^a-z0-9+#.])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _has_keyword(text: str, keyword: str) -> bool:
    """Match category keywords as words so terms like `go` don't match `Google`."""
    pattern = rf"(?<![a-z0-9]){re.escape(keyword.lower())}(?![a-z0-9])"
    return re.search(pattern, text.lower()) is not None


def _detected_skills_from_text(text: str) -> List[str]:
    lower = text.lower()
    matches = [
        skill
        for skill, aliases in SKILL_PATTERNS
        if any(_has_skill_alias(lower, alias) for alias in aliases)
    ]
    matches.extend(skill for skill in COMMON_SKILLS if _has_skill_alias(lower, skill.lower()))
    if "MERN Stack" in matches:
        matches.extend(["MongoDB", "Express.js", "React", "Node.js", "JavaScript"])
    return _unique_list(matches)


def _split_name_title(value: Any) -> tuple[str, str]:
    text = _clean_text(value)
    if not text:
        return "", ""
    parts = re.split(r"\s+-\s+", text, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return text, ""


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        match = re.search(r"(\d+(?:\.\d+)?)", str(value or ""))
        return float(match.group(1)) if match else 0.0


def _extract_location(text: str, email: str = "", phone: str = "") -> str:
    head = "\n".join(str(text or "").splitlines()[:30])
    if not head:
        return ""

    labelled = re.search(
        r"\b(?:current\s+)?(?:location|city|based\s+in)\b\s*[:\-]\s*([A-Za-z][A-Za-z .,-]{1,80})",
        head,
        flags=re.IGNORECASE,
    )
    if labelled:
        value = re.split(r"\s{2,}|\||•|·|;", labelled.group(1).strip())[0].strip(" ,-")
        if value:
            city = value.split(",", 1)[0].strip()
            return "Bengaluru" if city.lower() == "bangalore" else city

    email_pattern = re.escape(email) if email else r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    phone_pattern = re.escape(phone) if phone else r"\+?\d[\d ().-]{8,20}\d"
    contact_line = re.search(
        rf"{email_pattern}[\s|•·,;-]+{phone_pattern}[\s|•·,;-]+([A-Za-z][A-Za-z .,-]{{1,80}})",
        head,
        flags=re.IGNORECASE,
    )
    if not contact_line:
        contact_line = re.search(
            rf"{phone_pattern}[\s|•·,;-]+{email_pattern}[\s|•·,;-]+([A-Za-z][A-Za-z .,-]{{1,80}})",
            head,
            flags=re.IGNORECASE,
        )
    if contact_line:
        value = re.split(r"\s{2,}|\||•|·|;", contact_line.group(1).strip())[0].strip(" ,-")
        value = re.sub(
            r"\b(?:linkedin|github|portfolio|platform engineer|developer|trainer)\b.*$",
            "",
            value,
            flags=re.IGNORECASE,
        ).strip(" ,-")
        if value:
            return "Bengaluru" if value.lower() == "bangalore" else value

    return ""


def _infer_category(skills: List[str], text: str, current: Any = "") -> str:
    current_text = _clean_text(current)
    if current_text and current_text.lower() not in EMPTY_CATEGORIES:
        return current_text

    haystack = f"{' '.join(skills)} {text}".lower()
    has_frontend = any(_has_keyword(haystack, keyword) for keyword in ["react", "angular", "vue", "javascript", "typescript", "html", "css"])
    has_backend = any(_has_keyword(haystack, keyword) for keyword in ["python", "java", "node", "django", "flask", "fastapi", "spring boot", "api"])
    if has_frontend and has_backend:
        return "Full Stack"

    matches = []
    for category, keywords in CATEGORY_RULES:
        count = sum(1 for keyword in keywords if _has_keyword(haystack, keyword))
        if count:
            matches.append((count, category))
    if matches:
        matches.sort(reverse=True)
        return matches[0][1]
    return "Software Development" if skills else ""


def _profile_breakdown(profile: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
    skills = _clean_list(profile.get("skills"))
    certs = _clean_list(profile.get("certifications"))
    years = _safe_float(profile.get("experience_years"))
    return {
        "technology": {"score": 35 if _clean_text(profile.get("technology_category")) else 0, "max": 35},
        "skills": {"score": min(25, len(skills) * 4 + (1 if _clean_text(profile.get("technologies")) else 0)), "max": 25},
        "experience": {"score": min(15, round(years * 2.5)), "max": 15},
        "certifications": {"score": min(10, len(certs) * 5), "max": 10},
        "location": {"score": 10 if _clean_text(profile.get("location")) else 0, "max": 10},
    }


def _profile_score(profile: Dict[str, Any]) -> int:
    skills = _clean_list(profile.get("skills"))
    certs = _clean_list(profile.get("certifications"))
    clients = _clean_list(profile.get("past_clients"))
    years = _safe_float(profile.get("experience_years"))
    score = 30 if skills else 0
    score += min(25, len(skills) * 4)
    score += 12 if _clean_text(profile.get("technology_category")) else 0
    score += 6 if _clean_text(profile.get("name")) else 0
    score += min(12, sum(1 for key in ["email", "phone", "linkedin"] if _clean_text(profile.get(key))) * 4)
    score += min(15, round(years * 2.5))
    score += 4 if _clean_text(profile.get("location")) else 0
    score += 7 if _clean_text(profile.get("summary")) else 0
    score += min(7, len(certs) * 3)
    score += min(4, len(clients) * 2)
    score += 3 if _safe_float(profile.get("training_count")) else 0
    return max(0, min(100, round(score)))


def _normalise_profile(profile: Dict[str, Any], raw_text: str) -> Dict[str, Any]:
    result = dict(profile or {})
    from shared.trainer_identity import linkedin_profile_url
    # Identity URLs are extracted from source evidence, never accepted from AI.
    source_text = re.sub(r"(?<![\w/.-])((?:www\.)?linkedin\.com/(?:in|pub)/)", r"https://\1", raw_text, flags=re.I)
    result["linkedin"] = linkedin_profile_url(source_text)
    for key in ("linkedin_url", "linkedin_profile"):
        if key in result:
            result[key] = result["linkedin"]
    name, title = _split_name_title(result.get("name"))
    if name:
        result["name"] = name
    if title and not _clean_text(result.get("role_designation")):
        result["role_designation"] = title

    # Keep model-suggested skills only when the resume itself contains them.
    source_skills = [
        skill for skill in _clean_list(result.get("skills"))
        if _has_skill_alias(raw_text[:50000], skill)
    ]
    skills = _unique_list(
        source_skills
        + _detected_skills_from_text(" ".join([
            raw_text[:50000],
            _clean_text(result.get("name")),
            _clean_text(result.get("role_designation")),
            _clean_text(result.get("summary")),
            _clean_text(result.get("technologies")),
        ]))
    )
    result["skills"] = skills

    source_text = " ".join([
        raw_text[:50000],
        _clean_text(result.get("summary")),
        _clean_text(result.get("technologies")),
    ])
    domain_experience = extract_domain_experience(source_text)
    result["domain_experience"] = domain_experience
    result["experience_by_domain"] = domain_experience

    category = _infer_category(
        skills,
        " ".join([
            raw_text[:20000],
            _clean_text(result.get("role_designation")),
            _clean_text(result.get("summary")),
            _clean_text(result.get("technologies")),
        ]),
        result.get("technology_category") or result.get("primary_category") or result.get("category") or result.get("domain"),
    )
    if category:
        result["technology_category"] = category
        result["primary_category"] = category
        result["domain"] = category

    # Resume text is the source of truth for a trainer's current location.
    # Model guesses and cities mentioned only as employer offices are not evidence.
    result["location"] = _extract_location(raw_text, result.get("email") or "", result.get("phone") or "")

    if not _clean_text(result.get("technologies")) and skills:
        result["technologies"] = ", ".join(skills)

    years = _safe_float(result.get("experience_years"))
    experience_evidence = extract_experience_years(raw_text)
    if experience_evidence is not None:
        years = experience_evidence
    result["experience_years"] = years
    if not _clean_text(result.get("experience_raw")):
        if experience_evidence is not None:
            result["experience_raw"] = f"{experience_evidence:g} years (resume text)"
        elif years > 0:
            result["experience_raw"] = f"{years:g} years"

    if _clean_text(result.get("summary")).lower() == _clean_text(result.get("name")).lower():
        result["summary"] = ""

    if not _clean_text(result.get("summary")):
        lines = [_clean_text(line) for line in raw_text.splitlines()]
        summary = " ".join(line for line in lines if line and line.lower() != _clean_text(result.get("name")).lower())[:500]
        if summary:
            result["summary"] = summary

    # Ranking is computed locally; a provider cannot promote its own output.
    score = max(0, min(100, _profile_score(result)))
    result["score_breakdown"] = _profile_breakdown(result)
    result["profile_score"] = score
    result["resume_rank_score"] = score
    result["trainer_rating"] = round(score / 20, 1)
    return result


def _regex_profile(text: str, filename: str) -> Dict[str, Any]:
    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text[:12000])
    phone_m = re.search(r"\+?\d[\d ().-]{8,20}\d", text[:12000])
    li_m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[^\s,;)>]{1,120}", text[:12000], re.IGNORECASE)
    parsed_experience = extract_experience_years(text)
    skills = _detected_skills_from_text(text)

    # Derive name: first non-empty line that looks like a name
    name = ""
    title = ""
    for line in text.splitlines()[:12]:
        clean = re.sub(r"[^A-Za-z .'-]", " ", line).strip()
        clean = re.sub(r"\s+", " ", clean)
        raw_line = _clean_text(line)
        words = clean.split()
        if "@" in raw_line or re.search(r"\+?\d[\d ().-]{8,20}\d", raw_line):
            continue
        if re.search(r"\b\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\b", raw_line, flags=re.IGNORECASE):
            continue
        if len(_detected_skills_from_text(raw_line)) >= 2:
            continue
        lower_clean = clean.lower()
        if any(title_word in lower_clean for title_word in ["engineer", "developer", "architect", "consultant", "trainer", "manager", "specialist"]):
            if not title and 1 <= len(words) <= 6:
                title = clean.title()
            continue
        if 2 <= len(words) <= 5 and not any(w.lower() in {"resume", "cv", "email", "phone"} for w in words):
            name = clean.title()
            break
    if not name:
        stem = re.sub(r"[_\-]+", " ", filename.rsplit(".", 1)[0]).strip().title()
        name = re.sub(r"\b(Resume|Cv|Profile|Trainer)\b", "", stem, flags=re.IGNORECASE).strip()
    name, split_title = _split_name_title(name)
    title = split_title or title

    return {
        "name": name,
        "email": email_m.group(0) if email_m else "",
        "phone": phone_m.group(0).strip() if phone_m else "",
        "location": _extract_location(
            text,
            email_m.group(0) if email_m else "",
            phone_m.group(0).strip() if phone_m else "",
        ),
        "linkedin": li_m.group(0) if li_m else "",
        "experience_years": parsed_experience or 0,
        "experience_raw": f"{parsed_experience:g} years (resume text)" if parsed_experience is not None else "",
        "role_designation": title,
        "skills": skills,
        "extraction_method": "regex_fallback",
        "needs_review": True,
    }


def _profile_prompt(text: str) -> str:
    return (
        "Extract from this resume. Return ONLY valid JSON with keys: "
        "name, email, phone, location, experience_years (number), domain_experience (object mapping each domain to explicit years), role_designation, linkedin, "
        "education, skills (list), certifications (list), past_clients (list), "
        "training_count (int or null), day_rate (number or null), "
        "technology_category, secondary_categories (list), summary. "
        "Extract only facts explicitly present in the resume. For domain_experience, report years only when the text explicitly connects a duration to that domain (for example, '5 years AWS experience'); never infer domain years from merely listing a skill or tool. Leave missing fields empty; "
        "never invent identity links, clients, qualifications or experience.\n\n"
        f"Resume:\n{text[:50000]}"
    )


async def _openai_profile(text: str) -> Dict[str, Any]:
    key = settings.OPENAI_API_KEY.strip()
    if not key:
        return {}
    try:
        from openai import AsyncOpenAI
        response = await AsyncOpenAI(api_key=key).responses.create(
            model=settings.OPENAI_MODEL or "gpt-5.5",
            input=_profile_prompt(text),
            text={"format": {"type": "json_object"}},
        )
        return json.loads((response.output_text or "").strip())
    except Exception as exc:
        logger.warning("OpenAI resume extraction failed: %s", exc)
        return {}


async def _gemini_profile(text: str) -> Dict[str, Any]:
    try:
        import google.generativeai as genai
        key = settings.GEMINI_API_KEY.strip()
        if not key:
            return {}
        genai.configure(api_key=key)
        model = genai.GenerativeModel(
            settings.GEMINI_MODEL,
            generation_config={"temperature": 0, "max_output_tokens": 1600, "response_mime_type": "application/json"},
        )
        prompt = _profile_prompt(text)
        loop = asyncio.get_event_loop()
        resp = await loop.run_in_executor(None, model.generate_content, prompt)
        raw = getattr(resp, "text", "") or ""
        raw = re.sub(r"^```(?:json)?", "", raw.strip(), flags=re.IGNORECASE).strip().rstrip("`")
        return json.loads(raw)
    except Exception as exc:
        logger.warning("Gemini extraction failed: %s", exc)
        return {}


@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(...),
):
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Resume evidence service access is not configured")
    if file.size and file.size > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")

    file_bytes = await file.read()
    if len(file_bytes) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")

    raw_text = extract_text(file_bytes, file.filename or "resume")
    profile = await _openai_profile(raw_text)
    extraction_method = "openai" if profile.get("name") else ""
    if not profile.get("name"):
        profile = await _gemini_profile(raw_text)
        extraction_method = "gemini" if profile.get("name") else ""
    if not profile.get("name"):
        profile = _regex_profile(raw_text, file.filename or "resume")
    else:
        # AI providers sometimes return a partial JSON profile. Backfill missing
        # basic fields with deterministic source extraction rather than leaving
        # them blank just because a name was present.
        fallback = _regex_profile(raw_text, file.filename or "resume")
        for key in ("email", "phone", "location", "experience_years", "experience_raw", "role_designation"):
            if not _clean_text(profile.get(key)) and _clean_text(fallback.get(key)):
                profile[key] = fallback[key]
        # Contact details are identity data: keep them only when the source text
        # contains a matching email address or phone number.
        profile["email"] = fallback.get("email", "")
        profile["phone"] = fallback.get("phone", "")
        profile["skills"] = _clean_list(profile.get("skills")) + _clean_list(fallback.get("skills"))
        profile["extraction_method"] = extraction_method
        profile["needs_review"] = True
    profile = _normalise_profile(profile, raw_text)

    upload_id = f"RES-{uuid.uuid4().hex[:12].upper()}"
    safe_filename = re.sub(r"[^A-Za-z0-9._-]+", "_", (file.filename or "resume"))[:180]
    object_key = f"{settings.RESUME_S3_PREFIX.strip('/')}/{upload_id}/{safe_filename}"
    try:
        await asyncio.to_thread(
            upload_bytes,
            settings.RESUME_S3_BUCKET,
            object_key,
            file_bytes,
            file.content_type or "application/octet-stream",
            settings.S3_REGION,
        )
    except Exception as exc:
        logger.exception("Could not store resume upload %s in S3", upload_id)
        raise HTTPException(503, "Resume storage is unavailable. Please retry the upload.") from exc

    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(
                f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}/api/v1/resume-uploads/internal/uploads",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={
                    "upload_id": upload_id,
                    "filename": file.filename or "resume",
                    "content_type": file.content_type or "application/octet-stream",
                    "s3_bucket": settings.RESUME_S3_BUCKET,
                    "s3_key": object_key,
                    "file_size": len(file_bytes),
                    "profile": profile,
                    "extracted_text": raw_text[:50000],
                },
            )
            response.raise_for_status()
            registered = response.json()
    except Exception as exc:
        logger.exception("Could not persist metadata for resume upload %s", upload_id)
        try:
            await asyncio.to_thread(delete_object, settings.RESUME_S3_BUCKET, object_key, settings.S3_REGION)
        except Exception:
            logger.exception("Could not remove orphaned resume object %s", object_key)
        raise HTTPException(503, "Resume evidence service could not save the upload. Please retry.") from exc

    return {
        **registered,
        "upload_id": upload_id,
    }


@router.get("/uploads")
async def list_uploads(
    limit: int = Query(50, ge=1, le=100),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Resume evidence service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}/api/v1/resume-uploads/internal/uploads",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params={"page": 1, "page_size": limit, "exclude_trainer_registration": False},
            )
        response.raise_for_status()
        items = response.json().get("uploads") or []
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Resume evidence service is unavailable") from exc
    return {"items": items, "count": len(items)}


@router.get("/uploads/{upload_id}")
async def get_upload(upload_id: str):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Resume evidence service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}/api/v1/resume-uploads/internal/uploads/{upload_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        if response.status_code == 404:
            raise HTTPException(404, "Upload not found")
        response.raise_for_status()
        return response.json().get("upload") or {}
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Resume evidence service is unavailable") from exc
