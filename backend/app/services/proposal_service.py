"""Proposal drafting.

Template sections are built only from recorded business data and published
opportunity requirements. Anything missing becomes an explicit placeholder
instead of invented content.
"""
from datetime import date

from sqlalchemy import select

from app.integrations.llm.service import generate_text
from app.models import OpportunityRequirement
from app.services.matching_service import _check_requirement

SECTION_TEMPLATE = [
    ("cover_page", "Cover Page"),
    ("executive_summary", "Executive Summary"),
    ("company_profile", "Company Profile"),
    ("requirements_understanding", "Understanding of Requirements"),
    ("proposed_solution", "Proposed Solution"),
    ("technical_approach", "Technical Approach"),
    ("scope_of_work", "Scope of Work"),
    ("deliverables", "Deliverables"),
    ("timeline", "Implementation Timeline"),
    ("compliance_matrix", "Compliance Matrix"),
    ("commercial", "Commercial Information"),
    ("supporting_documents", "Supporting Documents"),
]


def _placeholder(text: str) -> str:
    return f"[Requires input: {text}]"


def _compliance_matrix_text(business, requirements, db=None) -> tuple[str, list[str]]:
    certs = ", ".join(business.certifications or [])
    licenses = ", ".join(business.licenses or [])
    lines = []
    gaps = []
    if requirements:
        from app.models import BusinessProduct, BusinessService

        products = (
            db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
            if db is not None
            else []
        )
        services = (
            db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
            if db is not None
            else []
        )
        lines.append("Requirement | Mandatory | Profile Status | Evidence / Gap")
        lines.append("--- | --- | --- | ---")
        for req in requirements:
            state, evidence, missing_info = _check_requirement(business, products, services, req)
            status_label = {
                "matched": "Complied",
                "not_matched": "Gap (Not matched)",
                "needs_verification": "Needs verification",
            }.get(state, "Unknown")
            note = evidence
            if missing_info:
                gaps.append(missing_info)
                note = f"{evidence} {_placeholder(missing_info)}"
            lines.append(f"{req.label} | {'Yes' if req.mandatory else 'No'} | {status_label} | {note}")
    else:
        lines.append(f"Certifications on record: {certs or _placeholder('certifications relevant to this tender')}.")
        lines.append(f"Licences on record: {licenses or _placeholder('applicable licences')}.")
    lines.append("\nNote: Every compliance claim is restricted to verified records in your business profile.")
    return "\n".join(lines), gaps


def build_sections(business, opportunity, lead=None, requirements=None, db=None):
    placeholders = []
    certs = ", ".join(business.certifications or [])
    location = ", ".join([p for p in [business.city, business.state, business.country] if p]) or "[location]"
    scope = (getattr(opportunity, "scope_of_work", "") or getattr(opportunity, "description", "") or "").strip()
    ref_no = getattr(opportunity, "reference_number", "") or ""
    offer = f"{business.name} provides {business.category or business.industry or 'its core offering'} solutions"

    if requirements is None and db is not None and getattr(opportunity, "id", None):
        requirements = db.execute(
            select(OpportunityRequirement).where(OpportunityRequirement.opportunity_id == opportunity.id)
        ).scalars().all()

    content = {}
    content["cover_page"] = (
        f"PROPOSAL SUBMISSION\n"
        f"Opportunity: {opportunity.title}\n"
        f"Reference Number: {ref_no or _placeholder('tender / RFP reference number')}\n"
        f"Prepared For: {opportunity.organization or _placeholder('buyer organisation name')}\n"
        f"Submitted By: {business.name}\n"
        f"Location: {location}\n"
        f"GSTIN: {business.gstin or _placeholder('GSTIN')} | Reg. No.: {business.registration_number or _placeholder('registration number')}\n"
        f"Contact: {business.email or _placeholder('business email')} | {business.phone or _placeholder('business phone')}\n"
        f"Date: {date.today().isoformat()}"
    )

    content["executive_summary"] = (
        f"{business.name} is pleased to submit this proposal for \"{opportunity.title}\""
        f"{', issued by ' + opportunity.organization if opportunity.organization else ''}. "
        "This response outlines how our team will deliver the published requirement within the stated timeline."
    )
    if not business.description:
        placeholders.append("A short company introduction paragraph for the executive summary")
        content["executive_summary"] += " " + _placeholder("company introduction paragraph")

    experience = (
        f"{business.years_experience} years"
        if business.years_experience is not None
        else _placeholder("years of experience")
    )
    content["company_profile"] = (
        f"{business.name} is based in {location}. "
        f"{business.description or _placeholder('business description')} "
        f"The organisation was established in {business.year_established or _placeholder('year established')} "
        f"and has {experience} of operating experience with a {business.company_size or _placeholder('company size')} team."
    )

    content["requirements_understanding"] = (
        f"The published requirement covers: {scope or _placeholder('scope extracted from the tender document')}. "
        f"The buyer expects compliance with the stated eligibility criteria and delivery at "
        f"{opportunity.location or '[location]'}."
    )

    content["proposed_solution"] = (
        f"{offer}. For this engagement we propose a phased delivery that maps directly to the published scope, "
        "with a named delivery lead and weekly progress reporting."
    )

    content["technical_approach"] = (
        "Our technical approach follows a discovery, design, delivery and hand-over sequence. "
        f"Standards applied: {certs or _placeholder('technical standards you comply with')}."
    )

    content["scope_of_work"] = scope or _placeholder("scope of work with inclusions and exclusions")

    content["deliverables"] = (
        "1. Requirement confirmation document.\n"
        "2. Delivery plan with milestones.\n"
        "3. Completed deliverables against the approved scope.\n"
        "4. Hand-over documentation and support plan."
    )

    content["timeline"] = (
        f"Proposed start: {_placeholder('start date')}. The schedule follows the buyer timeline of "
        f"{opportunity.deadline or '[deadline]'}; milestone dates are confirmed after the kick-off meeting."
    )

    matrix_text, matrix_gaps = _compliance_matrix_text(business, requirements or [], db=db)
    content["compliance_matrix"] = matrix_text
    placeholders.extend(matrix_gaps)

    content["commercial"] = (
        _placeholder("commercial quote, taxes, payment milestones and validity")
        + f"\nAll figures must be reviewed by an authorised signatory at {business.name} before submission."
    )

    content["supporting_documents"] = (
        ", ".join(business.available_documents or [])
        or _placeholder("attach registration, tax and technical documents")
    )

    sections = []
    for key, title in SECTION_TEMPLATE:
        body = content[key]
        if "[Requires input:" in body:
            placeholders.append(f"{title}: contains unresolved placeholder")
        sections.append({
            "key": key,
            "title": title,
            "content": body,
            "placeholder": "[Requires input:" in body,
        })
    return sections, list(dict.fromkeys(placeholders))


def generate_sections(business, opportunity, lead=None, db=None):
    sections, placeholders = build_sections(business, opportunity, lead, db=db)
    draft = generate_text(
        "You are a proposal writer for an Indian MSME. Rewrite the executive summary in a professional tone. "
        "Never invent certifications, turnover, past contracts or pricing.",
        f"Business: {business.name}\nIndustry: {business.industry}\nOpportunity: {opportunity.title}\n"
        f"Existing draft: {sections[1]['content']}\nUse only the facts provided.",
        max_tokens=350,
        db=db,
        business_id=getattr(business, "id", ""),
    )
    if draft:
        sections[1]["content"] = draft
        sections[1]["placeholder"] = "[Requires input:" in draft
        return sections, placeholders, "llm"
    return sections, placeholders, "template"


def regenerate_section(business, opportunity, section_key, instructions="", db=None):
    sections, _ = build_sections(business, opportunity, db=db)
    target = next((s for s in sections if s["key"] == section_key), None)
    if not target:
        return None
    draft = generate_text(
        "Rewrite one proposal section for an Indian MSME. Use only the supplied facts and insert "
        "[Requires input: ...] where a fact is missing. Never invent credentials or pricing.",
        f"Section: {target['title']}\nCurrent content: {target['content']}\nExtra instructions: {instructions}",
        max_tokens=500,
        db=db,
        business_id=getattr(business, "id", ""),
    )
    return draft or target["content"]
