from contextlib import contextmanager
from datetime import date, timedelta
from unittest.mock import patch

import httpx
import pytest

from app.core.config import Settings


def _mock_response(status_code: int, json_data: dict | list):
    req = httpx.Request("POST", "https://mock.provider/test")
    return httpx.Response(status_code=status_code, json=json_data, request=req)


@contextmanager
def _mock_external_post(handler):
    """Intercept only external provider HTTP calls, letting TestClient talk to testserver."""
    orig_post = httpx.Client.post

    def wrapped(self, url, *args, **kwargs):
        if "testserver" in str(url) or str(url).startswith("/"):
            return orig_post(self, url, *args, **kwargs)
        return handler(url, *args, **kwargs)

    with patch.object(httpx.Client, "post", new=wrapped):
        yield


def test_integration_requires_test_before_connected_and_uses_workspace_openai(client, headers):
    # Configure OpenAI with workspace-specific key; status must be 'configured' (not 'connected')
    cfg = client.post(
        "/api/v1/integrations/openai/configure",
        headers=headers,
        json={"credentials": {"api_key": "sk-test-workspace-key-1234", "model": "gpt-4o-mini", "base_url": "https://api.openai.com/v1"}, "config": {}},
    )
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["configured"] is True
    assert body["connected"] is False
    assert body["status"] == "configured"

    # Invalid OpenAI credentials fail visibly
    with _mock_external_post(lambda *a, **kw: _mock_response(401, {"error": "bad key"})):
        fail_test = client.post("/api/v1/integrations/openai/test", headers=headers).json()
        assert fail_test["ok"] is False
        assert fail_test["integration"]["connected"] is False

    # Valid OpenAI test marks integration connected and records last_response
    captured_headers = {}

    def ok_llm(url, *args, **kwargs):
        captured_headers.update(kwargs.get("headers") or {})
        return _mock_response(200, {"choices": [{"message": {"content": "OK"}}]})

    with _mock_external_post(ok_llm):
        ok_test = client.post("/api/v1/integrations/openai/test", headers=headers).json()
        assert ok_test["ok"] is True
        assert ok_test["integration"]["connected"] is True
        assert "Bearer sk-test-workspace-key-1234" in captured_headers.get("Authorization", "")

    client.delete("/api/v1/integrations/openai", headers=headers)


def test_olostep_procurement_radar_extraction_dedup_timeout_and_evidence(client, headers):
    # 1. Disconnected Olostep fails explicitly
    fail_job = client.post(
        "/api/v1/discovery/search",
        headers=headers,
        json={"mode": "procurement", "dataset": "live", "industry": "Electrical Equipment"},
    ).json()
    checked = client.get(f"/api/v1/discovery/jobs/{fail_job['id']}", headers=headers).json()
    assert checked["status"] == "failed"
    assert "Olostep is not connected" in checked["error"]

    # 2. Configure & test Olostep (mocked)
    client.post(
        "/api/v1/integrations/olostep/configure",
        headers=headers,
        json={"credentials": {"api_key": "olo_test_key_9999"}, "config": {}},
    )
    with _mock_external_post(
        lambda *a, **kw: _mock_response(200, {"id": "search_123", "result": {"links": [{"url": "https://etender.gov.in/1", "title": "Test"}]}})
    ):
        test_res = client.post("/api/v1/integrations/olostep/test", headers=headers).json()
        assert test_res["ok"] is True
        assert test_res["execution_id"] == "search_123"

    # 3. Timeout error is handled cleanly
    def raise_timeout(*args, **kwargs):
        raise httpx.TimeoutException("timeout")

    with _mock_external_post(raise_timeout):
        to_job = client.post(
            "/api/v1/discovery/search",
            headers=headers,
            json={"mode": "procurement", "dataset": "live", "keywords": "switchgear"},
        ).json()
        to_status = client.get(f"/api/v1/discovery/jobs/{to_job['id']}", headers=headers).json()
        assert to_status["status"] == "failed"
        assert "timed out" in to_status["error"].lower()

    # 4. Successful search + scrape + extraction + deduplication + evidence ledger
    dl = (date.today() + timedelta(days=25)).isoformat()
    pub = (date.today() - timedelta(days=2)).isoformat()
    scraped_markdown = (
        f"Tender Ref No: GEM/2026/B/998877\n"
        f"Organisation: Maharashtra Industrial Development Corp\n"
        f"Published Date: {pub}\n"
        f"Submission Deadline: {dl}\n"
        f"Estimated Value: Rs 45 Lakh\n"
        f"Location: Pune, Maharashtra\n"
        f"Scope of Work: Supply and commissioning of LT distribution panels for industrial estate substations.\n"
        f"Eligibility: Must hold ISO 9001:2015 certification and Minimum 5 years of experience. GST registration required.\n"
        f"Contact: tenders@midc.example.in\n"
    )

    def fake_olostep_post(url, *args, **kwargs):
        if "/searches" in str(url):
            return _mock_response(200, {
                "id": "search_live_1",
                "result": {
                    "links": [
                        {"url": "https://etenders.gov.in/tender/998877", "title": "Supply of LT panels for MIDC", "description": "LT distribution panels"},
                        {"url": "https://etenders.gov.in/tender/unscrapeable", "title": "Unreachable Tender Notice", "description": "Fallback snippet"},
                    ]
                },
            })
        payload = kwargs.get("json") or {}
        if payload.get("url_to_scrape") == "https://etenders.gov.in/tender/unscrapeable":
            return _mock_response(502, {"error": "upstream unreachable"})
        return _mock_response(200, {"id": "scrape_1", "result": {"markdown_content": scraped_markdown}})

    with _mock_external_post(fake_olostep_post):
        live_job = client.post(
            "/api/v1/discovery/search",
            headers=headers,
            json={"mode": "procurement", "dataset": "live", "industry": "Electrical Equipment"},
        ).json()
        status_j = client.get(f"/api/v1/discovery/jobs/{live_job['id']}", headers=headers).json()
        assert status_j["status"] == "succeeded"
        assert status_j["results_count"] == 2

        results = client.get(f"/api/v1/discovery/results?job_id={live_job['id']}", headers=headers).json()["items"]
        scraped_opp = next(o for o in results if o["reference_number"] == "GEM/2026/B/998877")
        assert scraped_opp["organization"] == "Maharashtra Industrial Development Corp"
        assert scraped_opp["deadline"] == dl
        assert scraped_opp["budget_max"] == 4500000.0

        # Evidence Ledger check on scraped opp and unscrapeable opp
        detail = client.get(f"/api/v1/opportunities/{scraped_opp['id']}", headers=headers).json()
        assert len(detail["requirements"]) >= 2
        assert any(e["field"] == "reference_number" and e["status"] == "extracted" for e in detail["evidence"])
        ref_ev = next(e for e in detail["evidence"] if e["field"] == "reference_number")

        # Update evidence verification status & verify immutable change history
        upd = client.patch(
            f"/api/v1/opportunities/{scraped_opp['id']}/evidence/{ref_ev['id']}",
            headers=headers,
            json={"status": "verified", "note": "Confirmed on GeM portal"},
        )
        assert upd.status_code == 200
        assert upd.json()["status"] == "verified"
        assert len(upd.json()["history"]) == 1

        unscraped_opp = next(o for o in results if "Unreachable" in o["title"])
        un_detail = client.get(f"/api/v1/opportunities/{unscraped_opp['id']}", headers=headers).json()
        assert any(e["status"] == "missing" and "could not be retrieved" in e["quote"].lower() for e in un_detail["evidence"])

        # Duplicate discovery run should skip existing URLs
        dup_job = client.post(
            "/api/v1/discovery/search",
            headers=headers,
            json={"mode": "procurement", "dataset": "live", "industry": "Electrical Equipment"},
        ).json()
        dup_status = client.get(f"/api/v1/discovery/jobs/{dup_job['id']}", headers=headers).json()
        assert dup_status["results_count"] == 0

    client.delete("/api/v1/integrations/olostep", headers=headers)


def test_crustdata_b2b_radar_suitability_and_lead_conversion(client, headers):
    # Disconnected Crustdata fails explicitly
    fail_job = client.post(
        "/api/v1/discovery/search",
        headers=headers,
        json={"mode": "b2b", "dataset": "live", "industry": "Manufacturing"},
    ).json()
    assert client.get(f"/api/v1/discovery/jobs/{fail_job['id']}", headers=headers).json()["status"] == "failed"

    client.post(
        "/api/v1/integrations/crustdata/configure",
        headers=headers,
        json={"credentials": {"api_key": "cd_test_key_1234"}, "config": {}},
    )

    def fake_crustdata_post(url, *args, **kwargs):
        if "/company/identify" in str(url):
            return _mock_response(200, {"companies": [{"basic_info": {"name": "Northline"}}]})
        if "/company/search" in str(url):
            return _mock_response(200, {
                "companies": [
                    {
                        "basic_info": {
                            "name": "Apex Switchgear Works",
                            "primary_domain": "apexswitchgear.in",
                            "website": "https://apexswitchgear.in",
                            "industries": ["Electrical Equipment", "Manufacturing"],
                            "employee_count_range": "51-200",
                            "description": "Industrial plant requiring LT distribution panels and control panels.",
                        },
                        "locations": [{"city": "Pune", "state": "Maharashtra", "country": "India", "is_hq": True}],
                    }
                ]
            })
        return _mock_response(200, {
            "companies": [
                {
                    "basic_info": {
                        "name": "Apex Switchgear Works",
                        "primary_domain": "apexswitchgear.in",
                        "website": "https://apexswitchgear.in",
                        "industries": ["Electrical Equipment", "Manufacturing"],
                        "description": "Industrial plant requiring LT distribution panels and control panels.",
                    },
                    "headcount": {"total": 140, "range": "51-200", "growth_rate_1y": 0.18},
                    "funding": {"last_round_type": "Series A", "total_investment_usd": 4000000},
                    "locations": [{"city": "Pune", "state": "Maharashtra", "country": "India", "is_hq": True}],
                }
            ]
        })

    with _mock_external_post(fake_crustdata_post):
        b2b_job = client.post(
            "/api/v1/discovery/search",
            headers=headers,
            json={"mode": "b2b", "dataset": "live", "industry": "Manufacturing", "location": "Maharashtra"},
        ).json()
        b2b_status = client.get(f"/api/v1/discovery/jobs/{b2b_job['id']}", headers=headers).json()
        assert b2b_status["status"] == "succeeded"
        assert b2b_status["results_count"] == 1

        companies = client.get(f"/api/v1/discovery/results?job_id={b2b_job['id']}", headers=headers).json()["items"]
        comp = companies[0]
        assert comp["name"] == "Apex Switchgear Works"
        assert comp["fit_score"] >= 60
        assert comp["data_confidence"] == "verified"

        conv = client.post(f"/api/v1/companies/{comp['id']}/convert-to-lead", headers=headers)
        assert conv.status_code == 201
        lead_id = conv.json()["id"]
        lead_detail = client.get(f"/api/v1/leads/{lead_id}", headers=headers).json()
        assert lead_detail["company"]["id"] == comp["id"]

    client.delete("/api/v1/integrations/crustdata", headers=headers)


def test_proposal_studio_agents_and_native_workflow_retry(client, headers):
    opp = client.get("/api/v1/opportunities?page_size=1", headers=headers).json()["items"][0]

    # Proposal Studio: 12 sections including cover_page & compliance_matrix, autosave, compare, approve
    created = client.post("/api/v1/proposals", headers=headers, json={"opportunity_id": opp["id"]})
    assert created.status_code == 201
    prop = created.json()
    keys = [s["key"] for s in prop["sections"]]
    assert "cover_page" in keys
    assert "compliance_matrix" in keys
    assert len(keys) == 12

    # Autosave does not increment version
    sections = prop["sections"]
    sections[1]["content"] += "\nUpdated executive note."
    auto = client.put(f"/api/v1/proposals/{prop['id']}", headers=headers, json={"sections": sections, "autosave": True})
    assert auto.status_code == 200
    assert auto.json()["version"] == 1

    # Explicit save increments version and supports compare
    v2 = client.put(f"/api/v1/proposals/{prop['id']}", headers=headers, json={"sections": sections, "autosave": False})
    assert v2.json()["version"] == 2
    cmp_res = client.get(f"/api/v1/proposals/{prop['id']}/versions/compare?v1=1&v2=2", headers=headers)
    assert cmp_res.status_code == 200
    assert any(d["key"] == "executive_summary" and d["changed"] for d in cmp_res.json()["diffs"])

    # Approval gate
    req_app = client.post(f"/api/v1/proposals/{prop['id']}/request-approval", headers=headers)
    assert req_app.status_code == 200
    assert req_app.json()["status"] == "pending_approval"
    approved = client.post(f"/api/v1/proposals/{prop['id']}/approve", headers=headers)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Agents: approval gate + duplicate prevention + pipeline
    agents = client.get("/api/v1/agents", headers=headers).json()["items"]
    qual_agent = next(a for a in agents if a["key"] == "qualification")

    gated = client.post(
        f"/api/v1/agents/{qual_agent['id']}/run",
        headers=headers,
        json={"request": "Gated qualification", "params": {"opportunity_id": opp["id"]}, "require_approval": True},
    ).json()
    assert gated["status"] == "awaiting_approval"

    # Duplicate run prevented
    dup = client.post(
        f"/api/v1/agents/{qual_agent['id']}/run",
        headers=headers,
        json={"request": "Gated qualification", "params": {"opportunity_id": opp["id"]}, "require_approval": True},
    )
    assert dup.status_code == 409

    approved_run = client.post(f"/api/v1/agents/runs/{gated['id']}/approve", headers=headers).json()
    assert approved_run["status"] == "success"

    # Native workflow fails when provider action lacks connection, then succeeds cleanly on retry with a valid notify action
    wf = client.post(
        "/api/v1/automation/workflows",
        headers=headers,
        json={"name": "Native Alert Pipeline", "executor": "native", "actions": [{"type": "discover_tenders"}]},
    ).json()
    failed_run = client.post(f"/api/v1/automation/workflows/{wf['id']}/run", headers=headers).json()
    assert failed_run["executor"] == "native"
    assert failed_run["status"] == "failed"

    client.patch(
        f"/api/v1/automation/workflows/{wf['id']}",
        headers=headers,
        json={"actions": [{"type": "notify_dashboard", "message": "Check"}]},
    )
    retried = client.post(f"/api/v1/automation/runs/{failed_run['id']}/retry", headers=headers).json()
    assert retried["status"] == "completed"
    assert retried["executor"] == "native"

    client.delete(f"/api/v1/automation/workflows/{wf['id']}", headers=headers)


def test_production_config_requires_non_default_secrets_and_postgres():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(ENV="production", DATABASE_URL="postgresql+psycopg://u:p@localhost:5432/db")

    with pytest.raises(ValueError, match="PostgreSQL"):
        Settings(
            ENV="production",
            SECRET_KEY="a" * 40,
            JWT_SECRET_KEY="b" * 40,
            DATABASE_URL="sqlite:///./prod.db",
        )


def test_rate_limiter_enforces_429(client):
    for _ in range(20):
        client.post(
            "/api/v1/auth/login",
            headers={"X-Enforce-Rate-Limit": "1"},
            json={"email": "demo@opportunityos.in", "password": "wrong-password"},
        )
    blocked = client.post(
        "/api/v1/auth/login",
        headers={"X-Enforce-Rate-Limit": "1"},
        json={"email": "demo@opportunityos.in", "password": "wrong-password"},
    )
    assert blocked.status_code == 429
