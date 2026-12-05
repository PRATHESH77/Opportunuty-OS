from datetime import date
from pydantic import BaseModel, model_validator


def _valid_iso_date(value: str, field_name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid YYYY-MM-DD date.") from exc


class OpportunityCreateIn(BaseModel):
    title: str
    organization: str = ""
    reference_number: str = ""
    category: str = "tender"
    industry: str = ""
    location: str = ""
    description: str = ""
    scope_of_work: str = ""
    contact_details: str = ""
    submission_details: str = ""
    deadline: str = ""
    published_at: str = ""
    budget_min: float | None = None
    budget_max: float | None = None
    currency: str = "INR"
    source_name: str = "manual"
    source_url: str = ""


class StatusIn(BaseModel):
    status: str


class DiscoverySearchIn(BaseModel):
    mode: str = "procurement"
    industry: str = ""
    product_service: str = ""
    location: str = ""
    opportunity_type: str = ""
    keywords: str = ""
    budget_min: float | None = None
    budget_max: float | None = None
    deadline_from: str = ""
    deadline_to: str = ""
    min_score: int = 0
    eligibility: str = ""
    source: str = ""
    published_from: str = ""
    published_to: str = ""
    dataset: str = "live"

    @model_validator(mode="after")
    def validate_ranges(self):
        if self.mode not in ("procurement", "b2b"):
            raise ValueError("mode must be 'procurement' or 'b2b'.")
        if self.dataset not in ("live", "sample"):
            raise ValueError("dataset must be 'live' or 'sample'.")
        if self.budget_min is not None and self.budget_min < 0:
            raise ValueError("budget_min cannot be negative.")
        if self.budget_max is not None and self.budget_max < 0:
            raise ValueError("budget_max cannot be negative.")
        if self.budget_min is not None and self.budget_max is not None and self.budget_min > self.budget_max:
            raise ValueError("budget_min cannot exceed budget_max.")
        d_from = _valid_iso_date(self.deadline_from, "deadline_from")
        d_to = _valid_iso_date(self.deadline_to, "deadline_to")
        if d_from and d_to and d_from > d_to:
            raise ValueError("deadline_from cannot be after deadline_to.")
        p_from = _valid_iso_date(self.published_from, "published_from")
        p_to = _valid_iso_date(self.published_to, "published_to")
        if p_from and p_to and p_from > p_to:
            raise ValueError("published_from cannot be after published_to.")
        if self.min_score < 0 or self.min_score > 100:
            raise ValueError("min_score must be between 0 and 100.")
        return self


class SavedSearchIn(BaseModel):
    name: str
    mode: str = "procurement"
    dataset: str = "sample"
    params: dict = {}
