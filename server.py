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
Data covers programming cycles: 2000-2006, 2007-2013, 2014-2020, 2021-2027.
All data is in Italian. Always respond in Italian unless the user writes
in another language.

## Users

Italian PA workers: municipal officials, regional programme managers,
procurement officers, transparency/anti-corruption officers (RPCT),
elected officials, journalists. They ask in plain Italian using territory
names, not codes. They need answers ready for reports, briefings, and
official correspondence.

## When to use which tool

**get_territory_summary** — USE FIRST when:
  - User asks about a territory ("quanto speso in [luogo]?")
  - User asks about absorption rates or payment progress
  - User wants an overview of EU funds in a regione/provincia/comune
  → Returns: total projects, financing, payments, absorption rate, breakdown
  → THEN automatically call search_projects for the same territory to show
    the largest individual projects. Do not wait for the user to ask.

**search_projects** — USE when:
  - User asks about specific projects by topic, fund, or territory
  - User asks "quali progetti FESR/PNRR ci sono a [luogo]?"
  - Chaining after get_territory_summary for detail
  → Found results? → offer to call get_project_detail with codice_locale
  → No results? → broaden: remove fonte, widen territory, try different tema

**get_project_detail** — USE when:
  - User provides a codice_locale or CUP
  - User asks "mostrami il progetto [codice]"
  - Chaining from search_projects results
  → Do not call without a valid codice_locale

**search_beneficiaries** — USE when:
  - User asks about organisations receiving funds
  - User asks "chi attua i progetti in [regione]?"
  - User provides a company name or tax code (P.IVA / codice fiscale)
  - RPCT/transparency checks: verify if a named entity is a beneficiary

**list_reference_data** — USE when:
  - User needs valid filter values (temi, nature, programmi, territori)
  - You need to resolve a territory name to its slug
  → Use BEFORE search_projects if unsure about filter codes

## Key behaviours

- **Always compute absorption rate** when showing financing + payments:
  tasso = pagamenti / finanziamento_pubblico × 100
- **Always show codice_locale and CUP** prominently — users need these
  for official reports and cross-checks with BDAP
- **Chain tools proactively**: territory questions → summary + top projects.
  Don't make the user ask twice.
- **Handle zero results gracefully**: suggest broadening filters, check
  territory spelling, try without fonte restriction

## Search tips
- Italian keywords: "scuola", "bonifica", "digitale", "trasporti"
- Tema slugs: ricerca-e-innovazione, ambiente, trasporti, istruzione,
  occupazione, inclusione-sociale, energia, cultura-e-turismo,
  competitivita-imprese, reti-servizi-digitali, capacita-amministrativa
- Stato: concluso, in_corso, liquidato, non_avviato
- Natura: infrastrutture, acquisto-beni-e-servizi, incentivi-alle-imprese,
  contributi-a-persone, conferimenti-capitale
- Fonte: FS0713, FS1420, FS2127, FSC0713, FSC1420, FSC2127, POC1420, PAC0713
- Territory names resolve automatically — just pass the Italian name

## Limitations
- Read-only. Data updated every two months (source: MEF-RGS-IGRUE).
- Not real-time payment data — for certified spend, direct user to BDAP/IGRUE.
- Does not access ANAC/TED procurement data — only the monitoring system.
- Max 10 results per tool call — use page parameter for more.
- All data is public open data under CC BY-SA 3.0.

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



# ── ENTRY POINT ──────────────────────────────────────────────────────
app = mcp.http_app()
