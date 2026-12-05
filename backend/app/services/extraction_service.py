"""Structured tender extraction from retrieved source pages.

Extracts only facts grounded in retrieved text. Missing fields are explicitly
recorded as missing/unavailable rather than fabricated.
"""
import json
import re
from datetime import datetime

from app.integrations.llm.service import generate_text

ALLOWED_REQ_KINDS = {
    "certification",
    "license",
    "registration",
    "experience",
    "location",
    "document",
    "financial",
    "capability",
}

EXTRACTION_FIELDS = [
    "title",
    "organization",
    "reference_number",
    "published_at",
    "deadline",
    "estimated_value",
    "location",
    "industry",
    "scope_of_work",
    "contact_details",
    "submission_details",
]

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _normalize_date(raw: str) -> str:
    if not raw:
        return ""
    s = raw.strip()
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", s)
    if m:
        d, mon_s, y = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        mo = _MONTHS.get(mon_s)
        if mo and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""


def _snippet_around(text: str, start: int, end: int, radius: int = 120) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[lo:hi]).strip()


def _parse_inr_amount(text: str) -> tuple[float | None, str]:
    pattern = re.compile(
        r"(?:₹|INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crore|cr|lakh|lakhs|lac|lacs)?",
        re.IGNORECASE,
    )
    m = pattern.search(text)
    if not m:
        return None, ""
    num_str = m.group(1).replace(",", "")
    try:
        val = float(num_str)
    except ValueError:
        return None, ""
    unit = (m.group(2) or "").lower()
    if unit in ("crore", "cr"):
        val *= 10_000_000
    elif unit in ("lakh", "lakhs", "lac", "lacs"):
        val *= 100_000
    return val, _snippet_around(text, m.start(), m.end())


def _deterministic_extract(text: str, fallback_title: str = "", default_industry: str = "", default_location: str = "") -> tuple[dict, list[dict], dict[str, dict]]:
    """Extract grounded fields, requirements and field-level quotes using deterministic patterns."""
    fields: dict = {
        "title": fallback_title.strip(),
        "organization": "",
        "reference_number": "",
        "published_at": "",
        "deadline": "",
        "budget_min": None,
        "budget_max": None,
        "currency": "INR",
        "location": "",
        "industry": default_industry,
        "scope_of_work": "",
        "contact_details": "",
        "submission_details": "",
    }
    quotes: dict[str, dict] = {}

    if not text:
        return fields, [], quotes

    lines = [line.strip() for line in text.splitlines() if line.strip()]

    # Reference number
    ref_match = re.search(
        r"(?:Tender\s*(?:Ref(?:erence)?|ID|No\.?)|NIT\s*No\.?|Bid\s*(?:No\.?|Number)|Ref(?:erence)?\s*No\.?)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]{4,40})",
        text,
        re.IGNORECASE,
    )
    if ref_match:
        fields["reference_number"] = ref_match.group(1).strip()
        quotes["reference_number"] = {"quote": _snippet_around(text, ref_match.start(), ref_match.end()), "confidence": 0.88}

    # Organisation / Buyer
    org_match = re.search(
        r"(?:Organisation|Organization|Department|Buyer|Issuing\s+Authority|Procuring\s+Entity|Ministry)\s*[:\-]\s*([^\n|]{3,140})",
        text,
        re.IGNORECASE,
    )
    if org_match:
        fields["organization"] = org_match.group(1).strip(" .;-")
        quotes["organization"] = {"quote": _snippet_around(text, org_match.start(), org_match.end()), "confidence": 0.85}

    # Dates: publication date and deadline
    date_token = r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
    pub_match = re.search(
        rf"(?:Published\s*(?:Date|On)?|Publish\s*Date|NIT\s*Date|Issue\s*Date)\s*[:\-]?\s*{date_token}",
        text,
        re.IGNORECASE,
    )
    if pub_match:
        norm = _normalize_date(pub_match.group(1))
        if norm:
            fields["published_at"] = norm
            quotes["published_at"] = {"quote": _snippet_around(text, pub_match.start(), pub_match.end()), "confidence": 0.88}

    dl_match = re.search(
        rf"(?:Submission\s*Deadline|Bid\s*(?:End|Submission|Closing)\s*Date|Last\s*Date(?:\s*of\s*Submission)?|Closing\s*Date|Due\s*Date)\s*[:\-]?\s*{date_token}",
        text,
        re.IGNORECASE,
    )
    if dl_match:
        norm = _normalize_date(dl_match.group(1))
        if norm:
            fields["deadline"] = norm
            quotes["deadline"] = {"quote": _snippet_around(text, dl_match.start(), dl_match.end()), "confidence": 0.88}

    # Estimated value
    val_section = re.search(
        r"(?:Estimated\s*(?:Value|Cost)|Tender\s*Value|Contract\s*Value|Approx\.?\s*Value)[^\n]{0,80}",
        text,
        re.IGNORECASE,
    )
    if val_section:
        amount, amt_quote = _parse_inr_amount(val_section.group(0))
        if amount:
            fields["budget_max"] = amount
            quotes["estimated_value"] = {"quote": amt_quote, "confidence": 0.82}
    else:
        amount, amt_quote = _parse_inr_amount(text[:3000])
        if amount:
            fields["budget_max"] = amount
            quotes["estimated_value"] = {"quote": amt_quote, "confidence": 0.65}

    # Location
    loc_match = re.search(
        r"(?:Location|Place\s+of\s+Delivery|Work\s+Location|City|State)\s*[:\-]\s*([^\n|]{3,100})",
        text,
        re.IGNORECASE,
    )
    if loc_match:
        fields["location"] = loc_match.group(1).strip(" .;-")
        quotes["location"] = {"quote": _snippet_around(text, loc_match.start(), loc_match.end()), "confidence": 0.82}
    elif default_location:
        fields["location"] = default_location

    # Scope of work
    scope_match = re.search(
        r"(?:Scope\s+of\s+Work|Brief\s+Description|Work\s+Description)\s*[:\-]?\s*([^\n]{20,600}(?:\n[^\n]{10,400}){0,3})",
        text,
        re.IGNORECASE,
    )
    if scope_match:
        scope_val = re.sub(r"\s+", " ", scope_match.group(1)).strip()
        fields["scope_of_work"] = scope_val[:1200]
        quotes["scope_of_work"] = {"quote": scope_val[:400], "confidence": 0.8}
    elif lines:
        # Take longest meaningful paragraph if no explicit header
        paras = [line for line in lines if len(line) > 60 and not line.startswith("#")][:3]
        if paras:
            fields["scope_of_work"] = " ".join(paras)[:900]
            quotes["scope_of_work"] = {"quote": paras[0][:350], "confidence": 0.6}

    # Contact & submission details
    emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phones = re.findall(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", text)
    contact_parts = []
    if emails:
        contact_parts.append(f"Email: {', '.join(dict.fromkeys(emails[:2]))}")
    if phones:
        contact_parts.append(f"Phone: {', '.join(dict.fromkeys(phones[:2]))}")
    if contact_parts:
        fields["contact_details"] = "; ".join(contact_parts)
        quotes["contact_details"] = {"quote": fields["contact_details"], "confidence": 0.85}

    sub_match = re.search(
        r"(?:Submission\s*(?:Mode|Portal|Instructions)|How\s+to\s+Apply|e-Procurement\s+Portal)\s*[:\-]\s*([^\n]{10,240})",
        text,
        re.IGNORECASE,
    )
    if sub_match:
        fields["submission_details"] = sub_match.group(1).strip()
        quotes["submission_details"] = {"quote": _snippet_around(text, sub_match.start(), sub_match.end()), "confidence": 0.8}

    # Requirements extraction
    requirements: list[dict] = []
    seen_labels: set[str] = set()

    def add_req(label: str, value: str, kind: str, mandatory: bool, quote: str):
        clean_label = label.strip()[:220]
        key = clean_label.lower()
        if not clean_label or key in seen_labels:
            return
        seen_labels.add(key)
        requirements.append({
            "label": clean_label,
            "value": value.strip()[:300],
            "kind": kind if kind in ALLOWED_REQ_KINDS else "capability",
            "mandatory": mandatory,
            "quote": quote[:400],
        })

    # Certifications
    for cert_pattern, cert_label in [
        (r"\bISO\s*9001(?::\d{4})?\b", "ISO 9001 quality management certification"),
        (r"\bISO\s*27001(?::\d{4})?\b", "ISO 27001 information security certification"),
        (r"\bISO\s*14001(?::\d{4})?\b", "ISO 14001 environmental certification"),
        (r"\bBIS\s*(?:certification|licence|license|mark)?\b", "BIS certification"),
        (r"\bCERT-In\b", "CERT-In empanelment"),
        (r"\bMeitY\b", "MeitY empanelment"),
        (r"\bMNRE\b", "MNRE empanelment"),
        (r"\bUdyam\b|\bMSME\s*Registration\b", "Udyam / MSME registration"),
    ]:
        cm = re.search(cert_pattern, text, re.IGNORECASE)
        if cm:
            snippet = _snippet_around(text, cm.start(), cm.end())
            mandatory = bool(re.search(r"mandatory|must|required|compulsory|essential", snippet, re.IGNORECASE))
            add_req(cert_label, cm.group(0), "certification", mandatory, snippet)

    # Experience
    exp_match = re.search(r"(?:minimum|at\s+least)?\s*(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?(?:relevant\s+)?experience", text, re.IGNORECASE)
    if exp_match:
        snippet = _snippet_around(text, exp_match.start(), exp_match.end())
        add_req(f"Minimum {exp_match.group(1)} years of experience", f"{exp_match.group(1)} years", "experience", True, snippet)

    # Financial / Turnover / EMD
    turn_match = re.search(r"(?:annual\s+turnover|average\s+turnover|minimum\s+turnover)[^\n.]{0,100}", text, re.IGNORECASE)
    if turn_match:
        snippet = _snippet_around(text, turn_match.start(), turn_match.end())
        add_req("Annual turnover requirement", turn_match.group(0).strip(), "financial", True, snippet)

    # Documents
    for doc_pat, doc_label in [
        (r"\bGST\s*(?:registration|certificate)?\b", "GST registration certificate"),
        (r"\bPAN\s*(?:card)?\b", "PAN card"),
        (r"\bITR\b|\bIncome\s+Tax\s+Return\b", "Income Tax Returns (ITR)"),
        (r"\bAudited\s+(?:balance\s+sheet|financial\s+statements?)\b", "Audited financial statements"),
    ]:
        dm = re.search(doc_pat, text, re.IGNORECASE)
        if dm:
            snippet = _snippet_around(text, dm.start(), dm.end())
            add_req(doc_label, dm.group(0), "document", True, snippet)

    return fields, requirements, quotes


def _llm_extract(text: str, db=None, business_id: str = "") -> dict | None:
    if not text or len(text.strip()) < 80:
        return None
    prompt = (
        "Extract structured procurement opportunity details ONLY from the source text below.\n"
        "Rules:\n"
        "- Never invent, guess, or extrapolate any missing value.\n"
        "- Use null for any field not explicitly stated in the text.\n"
        "- Dates must be YYYY-MM-DD or null.\n"
        "- Return valid JSON only with keys: title, organization, reference_number, published_at, "
        "deadline, budget_min, budget_max, currency, location, industry, scope_of_work, "
        "contact_details, submission_details, requirements (list of {label, value, kind, mandatory, quote}), "
        "quotes (dict mapping field name to verbatim supporting snippet from the text).\n\n"
        f"Source text:\n{text[:7000]}"
    )
    raw = generate_text(
        "You are a strict information extraction engine. Output JSON only. Never fabricate facts.",
        prompt,
        max_tokens=900,
        db=db,
        business_id=business_id,
    )
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def extract_opportunity_from_source(
    *,
    raw_text: str,
    source_url: str,
    fallback_title: str = "",
    fallback_description: str = "",
    default_industry: str = "",
    default_location: str = "",
    provider: str = "olostep",
    scrape_error: str = "",
    db=None,
    business_id: str = "",
) -> dict:
    """Return structured opportunity data, requirements, and field-level evidence records."""
    now = datetime.utcnow().isoformat()
    combined_text = (raw_text or "").strip() or (fallback_description or "").strip()

    fields, requirements, quotes = _deterministic_extract(
        combined_text,
        fallback_title=fallback_title,
        default_industry=default_industry,
        default_location=default_location,
    )

    llm_data = _llm_extract(combined_text, db=db, business_id=business_id) if raw_text else None
    llm_quotes = (llm_data or {}).get("quotes") if isinstance((llm_data or {}).get("quotes"), dict) else {}

    evidence_entries: list[dict] = []

    def record_evidence(
        field: str,
        value: str,
        quote: str,
        status: str,
        confidence: float | None,
        is_ai: bool,
    ):
        evidence_entries.append({
            "field": field,
            "value": value,
            "source_url": source_url,
            "quote": quote[:600],
            "retrieved_at": now,
            "last_checked_at": now,
            "status": status,
            "provider": provider,
            "confidence": confidence,
            "is_ai_interpreted": is_ai,
        })

    # Merge LLM fields cautiously without overriding deterministic matches unless empty,
    # and mark conflicts explicitly.
    for key in (
        "title",
        "organization",
        "reference_number",
        "published_at",
        "deadline",
        "location",
        "industry",
        "scope_of_work",
        "contact_details",
        "submission_details",
    ):
        det_val = (fields.get(key) or "").strip()
        llm_val = ((llm_data or {}).get(key) or "")
        if isinstance(llm_val, str):
            llm_val = llm_val.strip()
        else:
            llm_val = ""
        if key in ("published_at", "deadline") and llm_val:
            llm_val = _normalize_date(llm_val)

        if det_val and llm_val and det_val.lower() != llm_val.lower() and key in ("organization", "reference_number", "deadline", "published_at"):
            record_evidence(
                key,
                det_val,
                f"Deterministic: {det_val} | LLM: {llm_val} | Source: {quotes.get(key, {}).get('quote', '')}",
                "conflicting",
                0.5,
                True,
            )
            continue

        if det_val:
            q = quotes.get(key, {}).get("quote") or det_val
            conf = quotes.get(key, {}).get("confidence", 0.85)
            status = "extracted"
            if key == "title" and raw_text:
                status = "verified" if fallback_title and fallback_title.lower() in raw_text.lower() else "extracted"
            record_evidence(key, det_val, q, status, conf, False)
        elif llm_val:
            # Verify LLM snippet actually appears or flag as needs_review
            fields[key] = llm_val
            llm_q = str(llm_quotes.get(key) or "")
            grounded = bool(llm_q and llm_q[:40].lower() in combined_text.lower())
            record_evidence(
                key,
                llm_val,
                llm_q or f"AI-extracted from retrieved page ({key}).",
                "extracted" if grounded else "needs_review",
                0.72 if grounded else 0.5,
                True,
            )
        else:
            reason = f"Unavailable — source page could not be retrieved ({scrape_error})." if scrape_error else "Missing — not stated in retrieved source."
            record_evidence(key, "", reason, "missing", None, False)

    # Estimated value evidence
    if fields.get("budget_max") is not None or fields.get("budget_min") is not None:
        val_str = f"{fields.get('currency', 'INR')} {fields.get('budget_max') or fields.get('budget_min'):,.0f}"
        record_evidence(
            "estimated_value",
            val_str,
            quotes.get("estimated_value", {}).get("quote", val_str),
            "extracted",
            quotes.get("estimated_value", {}).get("confidence", 0.75),
            False,
        )
    elif llm_data and isinstance(llm_data.get("budget_max"), (int, float)):
        fields["budget_max"] = float(llm_data["budget_max"])
        if isinstance(llm_data.get("budget_min"), (int, float)):
            fields["budget_min"] = float(llm_data["budget_min"])
        val_str = f"{fields.get('currency', 'INR')} {fields['budget_max']:,.0f}"
        record_evidence("estimated_value", val_str, str(llm_quotes.get("estimated_value") or "AI-extracted value"), "needs_review", 0.6, True)
    else:
        reason = f"Unavailable — source page could not be retrieved ({scrape_error})." if scrape_error else "Missing — not stated in retrieved source."
        record_evidence("estimated_value", "", reason, "missing", None, False)

    # Merge LLM-extracted requirements that weren't captured deterministically
    existing_labels = {r["label"].lower() for r in requirements}
    if llm_data and isinstance(llm_data.get("requirements"), list):
        for req in llm_data["requirements"][:12]:
            if not isinstance(req, dict):
                continue
            label = str(req.get("label") or "").strip()
            if not label or label.lower() in existing_labels:
                continue
            existing_labels.add(label.lower())
            kind = str(req.get("kind") or "capability").lower()
            requirements.append({
                "label": label[:220],
                "value": str(req.get("value") or "")[:300],
                "kind": kind if kind in ALLOWED_REQ_KINDS else "capability",
                "mandatory": bool(req.get("mandatory", False)),
                "quote": str(req.get("quote") or label)[:400],
            })

    for req in requirements:
        record_evidence(
            f"requirement:{req['label'][:80]}",
            req["value"] or ("Mandatory" if req["mandatory"] else "Preferred"),
            req.get("quote") or req["label"],
            "extracted",
            0.8,
            False,
        )

    if not fields["title"]:
        fields["title"] = fallback_title or source_url

    return {
        "fields": fields,
        "requirements": requirements,
        "evidence": evidence_entries,
        "scraped": bool(raw_text),
        "scrape_error": scrape_error,
        "retrieved_at": now,
    }
