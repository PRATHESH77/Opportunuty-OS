from datetime import date, timedelta


def test_every_opportunity_filter_and_validation(client, headers):
    # 1. Invalid ranges return 422
    r = client.get("/api/v1/opportunities?budget_min=5000000&budget_max=1000000", headers=headers)
    assert r.status_code == 422
    r = client.get("/api/v1/opportunities?deadline_from=2026-12-31&deadline_to=2026-01-01", headers=headers)
    assert r.status_code == 422
    r = client.get("/api/v1/opportunities?published_from=2026-12-31&published_to=2026-01-01", headers=headers)
    assert r.status_code == 422
    r = client.get("/api/v1/opportunities?budget_min=-100", headers=headers)
    assert r.status_code == 422

    # 2. Create an opportunity with missing budget & missing deadline to test missing-value exclusion
    missing_opp = client.post(
        "/api/v1/opportunities",
        headers=headers,
        json={
            "title": "Unbudgeted cabling inquiry",
            "organization": "NoBudget Corp",
            "category": "rfq",
            "industry": "Electrical Equipment",
            "location": "Nagpur, Maharashtra",
            "description": "Supply of industrial cables",
            "source_name": "Direct portal",
        },
    )
    assert missing_opp.status_code == 201
    missing_id = missing_opp.json()["id"]

    # Budget filter must exclude records with missing budget
    budget_res = client.get("/api/v1/opportunities?budget_min=1000000", headers=headers).json()
    assert all(item["id"] != missing_id for item in budget_res["items"])
    assert all((item["budget_max"] or item["budget_min"] or 0) >= 1000000 for item in budget_res["items"])

    # Deadline filter must exclude records with missing deadline
    d_from = (date.today() + timedelta(days=1)).isoformat()
    d_to = (date.today() + timedelta(days=30)).isoformat()
    dl_res = client.get(f"/api/v1/opportunities?deadline_from={d_from}&deadline_to={d_to}", headers=headers).json()
    assert all(item["id"] != missing_id for item in dl_res["items"])
    for item in dl_res["items"]:
        assert d_from <= item["deadline"][:10] <= d_to

    # 3. Industry, product_service, location, opportunity_type, keywords, eligibility, min_score, source, published_from
    assert client.get("/api/v1/opportunities?industry=Electrical%20Equipment", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?product_service=distribution%20panels", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?location=Pune", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?opportunity_type=tender", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?keywords=substation", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?eligibility=matched", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?min_score=50", headers=headers).json()["total"] >= 1
    assert client.get("/api/v1/opportunities?source=Sample", headers=headers).json()["total"] >= 1
    pub_from = (date.today() - timedelta(days=30)).isoformat()
    assert client.get(f"/api/v1/opportunities?published_from={pub_from}", headers=headers).json()["total"] >= 1

    # 4. Sorting & pagination
    p1 = client.get("/api/v1/opportunities?sort=budget&page=1&page_size=2", headers=headers).json()
    assert len(p1["items"]) == 2
    assert p1["page"] == 1


def test_discovery_sample_filters_and_saved_searches(client, headers):
    # Invalid discovery range rejected
    bad = client.post(
        "/api/v1/discovery/search",
        headers=headers,
        json={"mode": "procurement", "dataset": "sample", "budget_min": 500, "budget_max": 100},
    )
    assert bad.status_code == 422

    # Sample discovery search applies filters and returns job-scoped results
    res = client.post(
        "/api/v1/discovery/search",
        headers=headers,
        json={"mode": "procurement", "dataset": "sample", "location": "Pune", "budget_min": 4000000},
    )
    assert res.status_code == 202
    job_id = res.json()["id"]
    job = client.get(f"/api/v1/discovery/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "succeeded"
    assert job["source_mode"] == "sample"
    assert job["results_count"] >= 1

    job_results = client.get(f"/api/v1/discovery/results?job_id={job_id}", headers=headers).json()
    assert len(job_results["items"]) == job["results_count"]
    for item in job_results["items"]:
        assert "pune" in item["location"].lower()

    # Saved searches belong to workspace
    saved = client.post(
        "/api/v1/discovery/saved-searches",
        headers=headers,
        json={"name": "Pune Panels", "mode": "procurement", "dataset": "sample", "params": {"location": "Pune"}},
    )
    assert saved.status_code == 201
    sid = saved.json()["id"]
    listed = client.get("/api/v1/discovery/saved-searches", headers=headers).json()["items"]
    assert any(s["id"] == sid for s in listed)

    # Second workspace cannot see or delete first workspace's saved search
    workspaces = client.get("/api/v1/auth/workspaces").json()["items"]
    other_ws = workspaces[1]["business"]["id"]
    other_listed = client.get("/api/v1/discovery/saved-searches", headers={"X-Workspace-Id": other_ws}).json()["items"]
    assert all(s["id"] != sid for s in other_listed)

    deleted = client.delete(f"/api/v1/discovery/saved-searches/{sid}", headers=headers)
    assert deleted.status_code == 200
