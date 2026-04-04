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
import threading
import httpx

BASE_URL = "https://opencoesione.gov.it/it/api"

# Rate limiter: sliding window, 10 req/min to stay under the 12/min limit
_request_times: list[float] = []
_rate_lock = threading.Lock()
RATE_LIMIT = 10  # stay under 12/min anonymous cap
RATE_WINDOW = 60  # seconds
MIN_DELAY = 0.5  # minimum delay between requests


def _get_auth() -> httpx.BasicAuth | None:
    user = os.getenv("OPENCOESIONE_USER")
    pwd = os.getenv("OPENCOESIONE_PASS")
    if user and pwd:
        return httpx.BasicAuth(user, pwd)
    return None


async def _rate_wait() -> None:
    """Enforce sliding window rate limit."""
    with _rate_lock:
        now = time.monotonic()
        _request_times[:] = [t for t in _request_times if now - t < RATE_WINDOW]
        if len(_request_times) >= RATE_LIMIT:
            sleep_time = RATE_WINDOW - (now - _request_times[0]) + 0.5
            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
        _request_times.append(time.monotonic())
    await asyncio.sleep(MIN_DELAY)


async def api_get(path: str, params: dict | None = None, timeout: float = 60.0) -> dict:
    """
    GET a JSON resource from the OpenCoesione API.

    Args:
        path: Resource path WITHOUT base URL, e.g. "/progetti.json"
              Must end with .json
        params: Optional query parameters
        timeout: Request timeout in seconds (default 60s for large responses)
    Returns:
        Parsed JSON as dict
    """
    await _rate_wait()
    url = f"{BASE_URL}{path}"
    auth = _get_auth()

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; OpenCoesioneMCP/1.0; +https://opencoesione.gov.it)",
        "Accept": "application/json",
    }
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        auth=auth,
    ) as client:
        r = await client.get(url, params=params, headers=headers)
        # Handle rate limiting with retry
        if r.status_code == 429:
            await asyncio.sleep(8)
            await _rate_wait()
            r = await client.get(url, params=params, headers=headers)
        # Handle 403 with retry — some WAFs block on first request from new IPs
        if r.status_code == 403:
            await asyncio.sleep(3)
            r = await client.get(url, params=params, headers=headers)
        r.raise_for_status()
        return r.json()


# ── Territory slug resolution ────────────────────────────────────────
# Slug pattern: lowercase(name).replace(non-alnum, "-") + "-" + tipo_suffix
# The /territori.json endpoint does NOT support text search.
# Instead we construct the slug directly and verify via a HEAD-like request
# to the aggregati endpoint. This avoids fetching 322 pages of territory data.

# Well-known Italian regions for fast lookup
_REGIONS = {
    "abruzzo", "basilicata", "calabria", "campania", "emilia-romagna",
    "friuli-venezia-giulia", "lazio", "liguria", "lombardia", "marche",
    "molise", "piemonte", "puglia", "sardegna", "sicilia", "toscana",
    "trentino-alto-adige", "umbria", "valle-d-aosta", "veneto",
}

# Well-known province names (capitals / major cities that are also provinces)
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


def _name_to_slug(name: str) -> str:
    """Convert a territory name to slug base (without type suffix)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")


async def find_territory_slug(name: str) -> str | None:
    """
    Resolve an Italian territory name to its OpenCoesione slug.
    Tries to construct the slug directly (comune → regione → provincia)
    and verifies it exists via the aggregati endpoint.
    Returns the slug string or None.
    """
    slug_base = _name_to_slug(name)

    # Check if it's a known region
    if slug_base in _REGIONS:
        return f"{slug_base}-regione"

    # Try in order: comune first (most common use case), then provincia, then regione
    candidates = [
        f"{slug_base}-comune",
        f"{slug_base}-provincia",
        f"{slug_base}-regione",
    ]

    # If it's a known province, try provincia first
    if slug_base in _PROVINCES:
        candidates = [
            f"{slug_base}-provincia",
            f"{slug_base}-comune",
            f"{slug_base}-regione",
        ]

    for slug in candidates:
        try:
            data = await api_get(f"/aggregati/territori/{slug}.json")
            # If we get data back with a contesto, it's valid
            if data.get("contesto") or data.get("aggregati"):
                return slug
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                continue
            raise

    return None


# ── Reference data caches ───────────────────────────────────────────

_temi_cache: list[dict] | None = None
_nature_cache: list[dict] | None = None
_programmi_cache: list[dict] | None = None


async def get_temi() -> list[dict]:
    global _temi_cache
    if _temi_cache is None:
        data = await api_get("/temi.json")
        _temi_cache = data.get("results", [])
    return _temi_cache


async def get_nature() -> list[dict]:
    global _nature_cache
    if _nature_cache is None:
        data = await api_get("/nature.json")
        _nature_cache = data.get("results", [])
    return _nature_cache


async def get_programmi() -> list[dict]:
    global _programmi_cache
    if _programmi_cache is None:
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
    return _programmi_cache


async def search_territories(query: str, max_results: int = 20) -> list[dict]:
    """
    Search territories by name. Fetches first few pages and filters client-side.
    Used only by list_reference_data — other tools use find_territory_slug.
    """
    q_lower = query.lower().strip()
    matches = []

    # Fetch a few pages and filter — don't try to cache all 322 pages
    for page in range(1, 6):  # 5 pages = 125 territories
        try:
            data = await api_get("/territori.json", params={"page": str(page)})
            for t in data.get("results", []):
                if q_lower in t.get("denominazione", "").lower():
                    matches.append(t)
                    if len(matches) >= max_results:
                        return matches
            if not data.get("next"):
                break
        except httpx.HTTPStatusError:
            break

    # If not enough matches found in first pages, try constructing slugs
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
