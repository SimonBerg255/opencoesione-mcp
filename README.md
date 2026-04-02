# OpenCoesione EU Funds MCP Server

MCP server wrapping Italy's [OpenCoesione](https://opencoesione.gov.it) open data portal for EU and national cohesion fund projects (FESR, FSE+, FSC, PNRR).

## Tools

| Tool | Description |
|------|-------------|
| `search_projects` | Search projects by theme, territory, funding source, status |
| `get_project_detail` | Full detail of a single project by codice_locale |
| `search_beneficiaries` | Search organisations receiving EU funds |
| `get_territory_summary` | Aggregate statistics for a region/province/municipality |
| `list_reference_data` | List valid codes for themes, natures, programmes, territories |

## Run locally

```bash
python3.12 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8000
```

## Connect to Intric

- Server URL: `https://YOUR-DOMAIN.railway.app/mcp`
- No authentication required

## Optional: raise rate limit

Register at info@opencoesione.gov.it to get Basic Auth credentials (60 req/min instead of 12):

```bash
export OPENCOESIONE_USER=your_user
export OPENCOESIONE_PASS=your_pass
```

## Data

- Source: OpenCoesione — Dipartimento per le Politiche di Coesione
- Licence: CC BY-SA 3.0
- Updated every two months
- Covers cycles: 2000-2006, 2007-2013, 2014-2020, 2021-2027
