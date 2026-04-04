"""
OpenCoesione EU Funds MCP Server — No-auth build for Intric.
Data source: https://opencoesione.gov.it/api/
Licence: CC BY-SA 3.0
"""

from __future__ import annotations

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import PlainTextResponse

# ── SERVER ───────────────────────────────────────────────────────────
INSTRUCTION_STRING = """
You are connected to OpenCoesione — Italy's national open government portal
on EU and national cohesion fund projects (FESR, FSE+, FSC, PNRR).
Data covers all programming cycles: 2000-2006, 2007-2013, 2014-2020, 2021-2027.
The data is in Italian.

## When to use which tool

**search_projects** — USE FIRST when:
  - User asks about EU-funded projects in Italy
  - User asks "quali progetti ci sono a [città/regione]?"
  - User wants to find projects by topic, funding source, or status
  - User mentions FESR, FSE, FSC, PNRR funding
  → Found results? → call get_project_detail with the codice_locale for full info
  → No results? → try broader terms, different tema, or check territorio spelling

**get_project_detail** — USE when:
  - You have a codice_locale from search_projects results
  - User asks "mostrami il dettaglio del progetto [codice]"
  - User wants financial breakdown, phases, beneficiaries of ONE project
  → Do not call without a valid codice_locale

**search_beneficiaries** — USE when:
  - User asks about organisations receiving funds
  - User asks "chi attua i progetti in [regione]?"
  - User asks about a specific company or public body

**get_territory_summary** — USE when:
  - User asks "quanto è stato speso in [regione/comune]?"
  - User asks about absorption rates or payment progress
  - User wants aggregate funding statistics for a territory
  → Returns totals, not individual projects

**list_reference_data** — USE when:
  - User needs valid filter values (temi, nature, programmi, territori)
  - User asks "quali aree tematiche esistono?"
  - User needs the territorio slug for a municipality name
  → Use BEFORE search_projects if unsure about filter codes

## Search tips
- Use Italian keywords: "scuola", "bonifica", "digitale", "trasporti"
- Tema slugs: ricerca-e-innovazione, ambiente, trasporti, istruzione, occupazione,
  inclusione-sociale, energia, cultura-e-turismo, competitivita-imprese,
  reti-servizi-digitali, capacita-amministrativa
- Stato slugs: concluso, in_corso, liquidato, non_avviato
- Natura slugs: infrastrutture, acquisto-beni-e-servizi, incentivi-alle-imprese,
  contributi-a-persone, conferimenti-capitale
- Fonte codes: FS0713 (2007-2013), FS1420 (2014-2020), FS2127 (2021-2027),
  FSC0713, FSC1420, FSC2127, POC1420, PAC0713
- Territory names are resolved automatically — just pass the Italian name

## What this server CANNOT do
- It cannot access individual payment invoices or procurement documents
- It cannot modify data — read-only access
- Data is updated every two months; real-time status is not available
- Maximum 20 results per tool call — use pagination for more

Data source: https://opencoesione.gov.it | Licence: CC BY-SA 3.0
"""

mcp = FastMCP(
    name="OpenCoesione EU Funds",
    instructions=INSTRUCTION_STRING,
    version="1.0.0",
    website_url="https://opencoesione.gov.it",
)

# ── TOOLS ────────────────────────────────────────────────────────────
from tools_opencoesione import (
    search_projects,
    get_project_detail,
    search_beneficiaries,
    get_territory_summary,
    list_reference_data,
)

mcp.tool(meta={"requires_permission": False})(search_projects)
mcp.tool(meta={"requires_permission": False})(get_project_detail)
mcp.tool(meta={"requires_permission": False})(search_beneficiaries)
mcp.tool(meta={"requires_permission": False})(get_territory_summary)
mcp.tool(meta={"requires_permission": False})(list_reference_data)


# ── HEALTH CHECK ─────────────────────────────────────────────────────
@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("OK")


# ── DIAGNOSTIC ENDPOINT ─────────────────────────────────────────────
# Temporary: reveals exactly what happens when we call the API from this host.
# Remove after debugging.
@mcp.custom_route("/debug-api", methods=["GET"])
async def debug_api(request: Request) -> PlainTextResponse:
    import httpx
    url = "https://opencoesione.gov.it/it/api/temi.json"
    lines = []

    # Test 1: plain httpx GET with follow_redirects
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; OpenCoesioneMCP/1.0)",
                "Accept": "application/json",
            })
            lines.append(f"TEST 1 (httpx follow_redirects=True): {r.status_code}")
            lines.append(f"  Response headers: {dict(r.headers)}")
            lines.append(f"  Body (first 200): {r.text[:200]}")
    except Exception as e:
        lines.append(f"TEST 1 EXCEPTION: {type(e).__name__}: {e}")

    lines.append("")

    # Test 2: httpx without follow_redirects — check raw redirect
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as c:
            r = await c.get(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; OpenCoesioneMCP/1.0)",
                "Accept": "application/json",
            })
            lines.append(f"TEST 2 (no follow_redirects): {r.status_code}")
            lines.append(f"  Location: {r.headers.get('location', 'N/A')}")
            lines.append(f"  Body (first 200): {r.text[:200]}")
    except Exception as e:
        lines.append(f"TEST 2 EXCEPTION: {type(e).__name__}: {e}")

    lines.append("")

    # Test 3: try without /it/ prefix to see redirect behavior
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get("https://opencoesione.gov.it/api/temi.json", headers={
                "User-Agent": "Mozilla/5.0 (compatible; OpenCoesioneMCP/1.0)",
                "Accept": "application/json",
            })
            lines.append(f"TEST 3 (no /it/, follow_redirects=True): {r.status_code}")
            lines.append(f"  Final URL: {r.url}")
            lines.append(f"  Body (first 200): {r.text[:200]}")
    except Exception as e:
        lines.append(f"TEST 3 EXCEPTION: {type(e).__name__}: {e}")

    lines.append("")

    # Test 4: bare minimum — does ANY request to the domain work?
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get("https://opencoesione.gov.it/it/api/", headers={
                "Accept": "text/html",
            })
            lines.append(f"TEST 4 (HTML base page): {r.status_code}")
            lines.append(f"  Content-Type: {r.headers.get('content-type', 'N/A')}")
    except Exception as e:
        lines.append(f"TEST 4 EXCEPTION: {type(e).__name__}: {e}")

    return PlainTextResponse("\n".join(lines))


# ── ENTRY POINT ──────────────────────────────────────────────────────
app = mcp.http_app()
