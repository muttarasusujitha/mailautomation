"""Resume upload, parsing, and storage."""
import asyncio
import io
import json
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from motor.motor_asyncio import AsyncIOMotorDatabase

from shared.database.service import get_db
from shared.object_storage import delete_object, upload_bytes
from shared.trainer_experience import extract_domain_experience, extract_experience_years
from shared.trainer_location import canonical_location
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
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not lines:
        return ""

    # Trust explicit current-location fields, not employer/client cities in history.
    for line in lines[:12]:
        if re.search(r"\b(client|project|work|office|employer)\s+location\b", line, re.I):
            continue
        labelled = re.search(
            r"\b(?:current(?:ly)?\s+location|location|city|currently\s+based\s+in|based\s+in|residing\s+in|address)\b"
            r"\s*(?::|\-|is)?\s*([A-Za-z][A-Za-z .,-]{1,80})",
            line,
            flags=re.IGNORECASE,
        )
        if labelled:
            value = re.split(r"\s{2,}|\||;", labelled.group(1).strip())[0].strip(" ,-")
            location = canonical_location(value)
            if location:
                return location

    email_pattern = re.escape(email) if email else r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    phone_pattern = re.escape(phone) if phone else r"\+?\d[\d ().-]{8,20}\d"
    for line in lines[:8]:
        if not (re.search(email_pattern, line, re.I) or re.search(phone_pattern, line)):
            continue
        location = canonical_location(line)
        if location:
            return location

    # Unlabelled cities are accepted only in a short header without work-history cues.
    for line in lines[:6]:
        if re.search(r"\b(worked|working|project|client|employer|employment|experience|office|based at)\b", line, re.I):
            continue
        location = canonical_location(line)
        if location and location != "India":
            return location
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
    # Credential fields produced by the model are claims, not evidence. Keep
    # only credentials that can be found in the source resume itself.
    from shared.trainer_certifications import extract_resume_certifications
    result["certifications"] = extract_resume_certifications(raw_text)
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
    from shared.trainer_certifications import extract_resume_certifications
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
        "certifications": extract_resume_certifications(text),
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
    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    if provider == "bedrock":
        try:
            from shared.bedrock_client import async_llm_client
            async with async_llm_client(settings) as client:
                response = await client.responses.create(
                    model=settings.BEDROCK_MODEL_ID,
                    input=_profile_prompt(text),
                    text={"format": {"type": "json_object"}},
                    max_output_tokens=1600,
                    temperature=0,
                )
            return json.loads((response.output_text or "").strip())
        except Exception as exc:
            logger.warning("Bedrock resume extraction failed: %s", exc)
            return {}

    key = settings.XAI_API_KEY.strip() if provider == "xai" else settings.OPENAI_API_KEY.strip()
    if not key:
        return {}
    try:
        from shared.bedrock_client import async_llm_client, llm_model
        response = await async_llm_client(settings).responses.create(
            model=llm_model(settings),
            input=_profile_prompt(text),
            text={"format": {"type": "json_object"}},
        )
        return json.loads((response.output_text or "").strip())
    except Exception as exc:
        logger.warning("%s resume extraction failed: %s", provider, exc)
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
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if file.size and file.size > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")

    file_bytes = await file.read()
    if len(file_bytes) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")

    raw_text = extract_text(file_bytes, file.filename or "resume")
    profile = await _openai_profile(raw_text)
    provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    extraction_method = provider if profile.get("name") else ""
    if not profile.get("name"):
        profile = await _gemini_profile(raw_text)
        extraction_method = "gemini" if profile.get("name") else ""
    if not profile.get("name"):
        profile = _regex_profile(raw_text, file.filename or "resume")
    else:
        # AI providers sometimes return partial profiles. Backfill missing
        # basic fields from deterministic extraction when the source supports it.
        fallback = _regex_profile(raw_text, file.filename or "resume")
        for key in ("location", "experience_years", "experience_raw", "role_designation"):
            if not _clean_text(profile.get(key)) and _clean_text(fallback.get(key)):
                profile[key] = fallback[key]
        # Keep identity contact data only when it appears in the resume text.
        profile["email"] = fallback.get("email", "")
        profile["phone"] = fallback.get("phone", "")
        profile["skills"] = _clean_list(profile.get("skills")) + _clean_list(fallback.get("skills"))
        profile["extraction_method"] = extraction_method
        profile["needs_review"] = True
    profile = _normalise_profile(profile, raw_text)

    trainer_id = f"TR-{uuid.uuid4().hex[:8].upper()}"
    upload_id = f"RES-{uuid.uuid4().hex[:12].upper()}"
    now = datetime.utcnow()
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

    # Check duplicate by email
    existing = None
    if profile.get("email"):
        existing = await db.trainers.find_one(
            {"email": {"$regex": f"^{re.escape(profile['email'])}$", "$options": "i"}},
            {"_id": 0, "trainer_id": 1},
        )

    if existing:
        trainer_id = existing["trainer_id"]
        action = "updated"
    else:
        action = "inserted"

    upload_record = {
        "upload_id": upload_id,
        "trainer_id": trainer_id,
        "filename": file.filename,
        "content_type": file.content_type or "application/octet-stream",
        "original_file_s3_bucket": settings.RESUME_S3_BUCKET,
        "original_file_s3_key": object_key,
        "original_file_size": len(file_bytes),
        "original_file_preserved": True,
        "processing_status": "extracted",
        "needs_review": True,
        "matched_existing_trainer": existing is not None,
        "extracted_data": profile,
        "extracted_text": raw_text[:50000],
        "created_at": now,
    }
    try:
        await db.resume_uploads.insert_one(upload_record)
    except Exception as exc:
        logger.exception("Could not persist metadata for resume upload %s", upload_id)
        try:
            await asyncio.to_thread(delete_object, settings.RESUME_S3_BUCKET, object_key, settings.S3_REGION)
        except Exception:
            logger.exception("Could not remove orphaned resume object %s", object_key)
        raise HTTPException(503, "Resume upload could not be saved. Please retry.") from exc

    return {
        "success": True,
        "action": action,
        "trainer_id": trainer_id,
        "upload_id": upload_id,
        "duplicate": existing is not None,
        "processing_status": "extracted",
        "profile": {k: v for k, v in profile.items() if k not in {"resume", "combined_text"}},
    }


@router.get("/uploads")
async def list_uploads(
    limit: int = 50,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    cursor = db.resume_uploads.find(
        {}, {"_id": 0, "extracted_text": 0, "original_file": 0,
             "original_file_s3_bucket": 0, "original_file_s3_key": 0},
    ).limit(limit).sort("created_at", -1)
    items = [d async for d in cursor]
    return {"items": items, "count": len(items)}


@router.get("/uploads/{upload_id}")
async def get_upload(upload_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db.resume_uploads.find_one(
        {"upload_id": upload_id}, {"_id": 0, "extracted_text": 0, "original_file": 0,
                                   "original_file_s3_bucket": 0, "original_file_s3_key": 0},
    )
    if not doc:
        raise HTTPException(404, "Upload not found")
    return doc
