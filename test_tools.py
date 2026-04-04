"""
Live verification — calls real OpenCoesione API. Must exit 0 before server is done.
Run: python3 test_tools.py

NOTE: The API rate-limits at 12 req/min. The client has built-in rate limiting,
      but this test may take 2-3 minutes to complete due to deliberate pacing.
"""

import asyncio
import sys
import traceback
import time

from tools_opencoesione import (
    search_projects,
    get_project_detail,
    search_beneficiaries,
    get_territory_summary,
    list_reference_data,
)

CONTEXT_SAFE_LIMIT = 8000  # max chars a tool should return

results = []


def test(name: str, coro, *args, **kwargs):
    print(f"\n{'=' * 55}")
    print(f"TEST: {name}")
    print(f"{'=' * 55}")
    try:
        result = asyncio.run(coro(*args, **kwargs))
        print(f"Output ({len(result)} chars):")
        print(result[:500])
        if len(result) < 20:
            raise ValueError(f"Response too short: '{result}'")
        if len(result) > CONTEXT_SAFE_LIMIT:
            raise ValueError(
                f"Response too large: {len(result)} chars exceeds "
                f"context-safe limit of {CONTEXT_SAFE_LIMIT}. "
                f"Add truncation or reduce output."
            )
        results.append((name, True, None))
        print("✅ PASS")
    except Exception as e:
        traceback.print_exc()
        results.append((name, False, str(e)))
        print(f"❌ FAIL: {e}")
    # Pause between tests to respect rate limit
    time.sleep(6)


# ── Test 1: search_projects with keyword ─────────────────────────
test(
    "search_projects — keyword 'scuola'",
    search_projects,
    query="scuola",
)

# ── Test 2: search_projects with tema + territorio ────────────────
test(
    "search_projects — tema=ambiente, territorio=Napoli",
    search_projects,
    tema="ambiente",
    territorio="Napoli",
)

# ── Test 3: get_project_detail ────────────────────────────────────
test(
    "get_project_detail — codice 1misereacteu_notax",
    get_project_detail,
    codice_locale="1misereacteu_notax",
)

# ── Test 4: search_beneficiaries ──────────────────────────────────
test(
    "search_beneficiaries — basic list",
    search_beneficiaries,
)

# ── Test 5: get_territory_summary — Sicilia ───────────────────────
test(
    "get_territory_summary — Sicilia",
    get_territory_summary,
    territorio="Sicilia",
)

# ── Test 6: list_reference_data — temi ────────────────────────────
test(
    "list_reference_data — temi",
    list_reference_data,
    type="temi",
)

# ── Test 7: list_reference_data — territori query ─────────────────
test(
    "list_reference_data — territori query='roma'",
    list_reference_data,
    type="territori",
    query="roma",
)

# ── Test 8: list_reference_data — nature ──────────────────────────
test(
    "list_reference_data — nature",
    list_reference_data,
    type="nature",
)


# ── Summary ───────────────────────────────────────────────────────
print(f"\n{'=' * 55}")
print("VERIFICATION SUMMARY")
print(f"{'=' * 55}")
for name, ok, err in results:
    mark = "✅" if ok else "❌"
    print(f"  {mark} {name}" + (f" — {err}" if err else ""))

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n{passed}/{len(results)} passed")

if passed < len(results):
    print("\n❌ NOT DONE — fix failing tools and re-run")
    sys.exit(1)
else:
    print("\n🎉 ALL PASSED — server ready for Intric")
    sys.exit(0)
