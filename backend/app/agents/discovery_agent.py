"""Discovery agent: real Olostep search + source scraping + structured extraction."""
from app.agents.base import AgentContext, IntegrationNotConfigured
from app.integrations.olostep.client import OlostepClient, OlostepError
from app.services.discovery_service import _ingest_procurement_links, _search_query
from app.services.integration_service import get_credentials, is_configured


def run(ctx: AgentContext):
    db, business = ctx.db, ctx.business
    if not is_configured(db, business.id, "olostep"):
        raise IntegrationNotConfigured(
            "Olostep is not connected. Add an API key under Integrations to run a live discovery."
        )
    query = ctx.params.get("query") or _search_query(
        business, ctx.params, products=ctx.products, services=ctx.services
    )
    ctx.log.add("Build search query", detail=query[:160])
    creds = get_credentials(db, business.id, "olostep")
    client = OlostepClient(creds["api_key"])
    try:
        links = client.search(query, limit=6)
    except OlostepError as exc:
        raise IntegrationNotConfigured(str(exc)) from exc
    ctx.log.add("Olostep search", detail=f"{len(links)} candidate source(s) returned")
    ctx.check_cancelled()

    created, scraped_count, dedup_skipped = _ingest_procurement_links(db, business, client, links, ctx.params)
    ctx.log.add("Scrape & extract", detail=f"Scraped {scraped_count} source page(s); skipped {dedup_skipped} duplicate(s)")
    ctx.log.add("Persist opportunities & evidence", detail=f"{len(created)} new record(s) saved with deterministic qualification")
    return {
        "summary": f"Discovered {len(created)} new opportunity record(s) from Olostep ({scraped_count} scraped).",
        "opportunity_ids": [o.id for o in created],
        "scraped_count": scraped_count,
        "deduplicated": dedup_skipped,
        "query": query,
    }, [{"type": "web", "url": o.source_url, "title": o.title} for o in created]
