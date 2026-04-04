"""
HTTP client for the OpenCoesione REST API.

Base URL: https://opencoesione.gov.it/it/api/
All resource paths must end with .json to get JSON responses.
Rate limit: 12 req/min (anonymous), 60 req/min (authenticated).
Optional HTTP Basic Auth via OPENCOESIONE_USER / OPENCOESIONE_PASS env vars.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import httpx

BASE_URL = "https://opencoesione.gov.it/it/api"

# ── Async-safe rate limiter ──────────────────────────────────────────
# OpenCoesione enforces 12 req/min for anonymous access.
# We use an asyncio.Lock + sliding window to stay safely under the cap.
# Conservative limit of 8 req/min leaves headroom for retries.

_rate_lock = asyncio.Lock()
_request_times: list[float] = []
RATE_LIMIT = 8  # conservative: well under 12/min anonymous cap
RATE_WINDOW = 60  # seconds


def _get_auth() -> httpx.BasicAuth | None:
    user = os.getenv("OPENCOESIONE_USER")
    pwd = os.getenv("OPENCOESIONE_PASS")
    if user and pwd:
        return httpx.BasicAuth(user, pwd)
    return None


async def _rate_wait() -> None:
    """Enforce sliding window rate limit with proper async locking."""
    async with _rate_lock:
        now = time.monotonic()
        _request_times[:] = [t for t in _request_times if now - t < RATE_WINDOW]
        if len(_request_times) >= RATE_LIMIT:
            oldest = _request_times[0]
            sleep_time = RATE_WINDOW - (now - oldest) + 1.0
            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
        _request_times.append(time.monotonic())


_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OpenCoesioneMCP/1.0; +https://opencoesione.gov.it)",
    "Accept": "application/json",
}


async def api_get(path: str, params: dict | None = None, timeout: float = 60.0) -> dict:
    """
    GET a JSON resource from the OpenCoesione API.
    Retries up to 3 times on 429/403 with exponential backoff.
    """
    url = f"{BASE_URL}{path}"
    auth = _get_auth()

    max_retries = 3
    for attempt in range(max_retries + 1):
        await _rate_wait()
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            auth=auth,
        ) as client:
            r = await client.get(url, params=params, headers=_HEADERS)

        if r.status_code in (429, 403) and attempt < max_retries:
            # Parse retry-after from 429 body if available
            wait = 10 * (attempt + 1)  # 10s, 20s, 30s
            try:
                body = r.json()
                detail = body.get("detail", "")
                # "Expected available in 25 seconds."
                import re as _re
                m = _re.search(r"(\d+)\s+second", detail)
                if m:
                    wait = int(m.group(1)) + 2
            except Exception:
                pass
            await asyncio.sleep(wait)
            continue

        r.raise_for_status()
        return r.json()

    # Should not reach here, but just in case
    r.raise_for_status()
    return r.json()


# ── Territory slug resolution ────────────────────────────────────────
# The /territori.json endpoint does NOT support text search.
# We construct the slug directly from the name and known type.
# For regions and provinces we skip the API verification to save rate limit.

_REGIONS = {
    "abruzzo", "basilicata", "calabria", "campania", "emilia-romagna",
    "friuli-venezia-giulia", "lazio", "liguria", "lombardia", "marche",
    "molise", "piemonte", "puglia", "sardegna", "sicilia", "toscana",
    "trentino-alto-adige", "umbria", "valle-d-aosta", "veneto",
}

_PROVINCES = {
    "agrigento", "alessandria", "ancona", "arezzo", "ascoli-piceno",
    "asti", "avellino", "bari", "barletta-andria-trani", "belluno",
    "benevento", "bergamo", "biella", "bologna", "bolzano", "brescia",
    "brindisi", "cagliari", "caltanissetta", "campobasso", "caserta",
    "catania", "catanzaro", "chieti", "como", "cosenza", "cremona",
    "crotone", "cuneo", "enna", "fermo", "ferrara", "firenze", "foggia",
    "forli-cesena", "frosinone", "genova", "gorizia", "grosseto",
    "imperia", "isernia", "l-aquila", "la-spezia", "latina", "lecce",
    "lecco", "livorno", "lodi", "lucca", "macerata", "mantova",
    "massa-carrara", "matera", "messina", "milano", "modena",
    "monza-e-della-brianza", "napoli", "novara", "nuoro", "oristano",
    "padova", "palermo", "parma", "pavia", "perugia", "pesaro-e-urbino",
    "pescara", "piacenza", "pisa", "pistoia", "pordenone", "potenza",
    "prato", "ragusa", "ravenna", "reggio-di-calabria", "reggio-nell-emilia",
    "rieti", "rimini", "roma", "rovigo", "salerno", "sassari", "savona",
    "siena", "siracusa", "sondrio", "sud-sardegna", "taranto", "teramo",
    "terni", "torino", "trapani", "trento", "treviso", "trieste", "udine",
    "varese", "venezia", "verbano-cusio-ossola", "vercelli", "verona",
    "vibo-valentia", "vicenza", "viterbo",
}

# Major Italian cities that are also province capitals — return as comune
# to avoid ambiguity (most users asking about "Napoli" mean the city)
_MAJOR_CITIES = {
    "roma", "milano", "napoli", "torino", "palermo", "genova", "bologna",
    "firenze", "bari", "catania", "venezia", "verona", "messina", "padova",
    "trieste", "brescia", "parma", "taranto", "prato", "modena", "reggio-di-calabria",
    "reggio-nell-emilia", "perugia", "livorno", "ravenna", "cagliari",
    "foggia", "rimini", "salerno", "ferrara", "sassari", "latina", "monza",
    "siracusa", "pescara", "bergamo", "trento", "vicenza", "terni",
    "bolzano", "novara", "piacenza", "ancona", "andria", "arezzo",
    "udine", "cesena", "lecce", "crotone", "cosenza", "catanzaro",
    "potenza", "matera", "campobasso", "isernia", "avellino", "benevento",
    "caserta", "agrigento", "caltanissetta", "enna", "ragusa", "trapani",
    "vibo-valentia", "l-aquila", "chieti", "teramo",
}


# Common name → canonical slug aliases for names that don't slugify correctly
_SLUG_ALIASES = {
    "reggio-calabria": "reggio-di-calabria",
    "reggio-emilia": "reggio-nell-emilia",
    "l-aquila": "l-aquila",
    "forli-cesena": "forli-cesena",
}


def _name_to_slug(name: str) -> str:
    """Convert a territory name to slug base (without type suffix)."""
    raw = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")
    return _SLUG_ALIASES.get(raw, raw)


async def find_territory_slug(name: str) -> str | None:
    """
    Resolve an Italian territory name to its OpenCoesione slug.
    Uses known lookups to avoid API calls when possible.
    Only hits the API for unknown municipality names.
    """
    slug_base = _name_to_slug(name)

    # Known regions — no API call needed
    if slug_base in _REGIONS:
        return f"{slug_base}-regione"

    # Known provinces — no API call needed
    if slug_base in _PROVINCES and slug_base not in _MAJOR_CITIES:
        return f"{slug_base}-provincia"

    # Major cities — try as comune first (1 API call max)
    # For everything else, try comune then provincia (2 API calls max)
    if slug_base in _MAJOR_CITIES:
        candidates = [f"{slug_base}-comune"]
    elif slug_base in _PROVINCES:
        # It's both a province and likely a city — try comune first
        candidates = [f"{slug_base}-comune", f"{slug_base}-provincia"]
    else:
        candidates = [f"{slug_base}-comune", f"{slug_base}-provincia"]

    for slug in candidates:
        try:
            data = await api_get(f"/aggregati/territori/{slug}.json")
            if data.get("contesto") or data.get("aggregati"):
                return slug
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                continue
            raise

    return None


# ── Reference data — static embeds + API fallback ────────────────────
# Temi and nature change very rarely (order of years). Embedded to avoid
# 403 blocks from cloud provider IPs that OpenCoesione's WAF rejects.

_TEMI_STATIC = [
    {"slug": "ricerca-e-innovazione", "codice": "01", "descrizione_breve": "Ricerca e innovazione"},
    {"slug": "reti-servizi-digitali", "codice": "02", "descrizione_breve": "Reti e servizi digitali"},
    {"slug": "competitivita-imprese", "codice": "03", "descrizione_breve": "Competitività delle imprese"},
    {"slug": "energia", "codice": "04", "descrizione_breve": "Energia"},
    {"slug": "ambiente", "codice": "05", "descrizione_breve": "Ambiente"},
    {"slug": "cultura-e-turismo", "codice": "06", "descrizione_breve": "Cultura e turismo"},
    {"slug": "trasporti", "codice": "07", "descrizione_breve": "Trasporti e mobilità"},
    {"slug": "occupazione", "codice": "08", "descrizione_breve": "Occupazione e lavoro"},
    {"slug": "inclusione-sociale", "codice": "09", "descrizione_breve": "Inclusione sociale e salute"},
    {"slug": "istruzione", "codice": "11", "descrizione_breve": "Istruzione e formazione"},
    {"slug": "capacita-amministrativa", "codice": "13", "descrizione_breve": "Capacità amministrativa"},
]

_NATURE_STATIC = [
    {"slug": "acquisto-beni-e-servizi", "codice": "01", "descrizione_breve": "Acquisto beni e servizi"},
    {"slug": "infrastrutture", "codice": "03", "descrizione_breve": "Infrastrutture"},
    {"slug": "incentivi-alle-imprese", "codice": "07", "descrizione_breve": "Incentivi alle imprese"},
    {"slug": "contributi-a-persone", "codice": "06", "descrizione_breve": "Contributi a persone"},
    {"slug": "conferimenti-capitale", "codice": "08", "descrizione_breve": "Conferimenti capitale"},
    {"slug": "non-disponibile", "codice": "ND", "descrizione_breve": "Non disponibile"},
]

_temi_cache: list[dict] | None = None
_nature_cache: list[dict] | None = None
_programmi_cache: list[dict] | None = None


async def get_temi() -> list[dict]:
    global _temi_cache
    if _temi_cache is None:
        try:
            data = await api_get("/temi.json")
            _temi_cache = data.get("results", [])
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException):
            _temi_cache = _TEMI_STATIC
    return _temi_cache


async def get_nature() -> list[dict]:
    global _nature_cache
    if _nature_cache is None:
        try:
            data = await api_get("/nature.json")
            _nature_cache = data.get("results", [])
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException):
            _nature_cache = _NATURE_STATIC
    return _nature_cache


async def get_programmi() -> list[dict]:
    global _programmi_cache
    if _programmi_cache is None:
        try:
            all_prog = []
            page = 1
            while True:
                data = await api_get("/programmi.json", params={"page": str(page)})
                results = data.get("results", [])
                if not results:
                    break
                all_prog.extend(results)
                if not data.get("next"):
                    break
                page += 1
                if page > 30:
                    break
            _programmi_cache = all_prog
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException):
            _programmi_cache = []
    return _programmi_cache


async def search_territories(query: str, max_results: int = 20) -> list[dict]:
    """
    Search territories by name. Tries API first, falls back to slug construction.
    """
    q_lower = query.lower().strip()
    matches = []

    # Try API — may be blocked from cloud IPs
    for page in range(1, 4):
        try:
            data = await api_get("/territori.json", params={"page": str(page)})
            for t in data.get("results", []):
                if q_lower in t.get("denominazione", "").lower():
                    matches.append(t)
                    if len(matches) >= max_results:
                        return matches
            if not data.get("next"):
                break
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException):
            break

    # Fallback: construct slug candidates from name
    if not matches:
        slug_base = _name_to_slug(query)
        for suffix in ["comune", "provincia", "regione"]:
            slug = f"{slug_base}-{suffix}"
            tipo_map = {"comune": "C", "provincia": "P", "regione": "R"}
            matches.append({
                "slug": slug,
                "denominazione": query.title(),
                "tipo": tipo_map[suffix],
                "cod_reg": 0, "cod_prov": 0, "cod_com": 0,
            })

    return matches[:max_results]
