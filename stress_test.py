"""
Stress test — pushes every tool to its limits with complex real-world queries.
Tests all PA use cases, edge cases, and data integrity.
Run: python3 stress_test.py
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

CONTEXT_SAFE_LIMIT = 8000
results = []


def test(name: str, coro, *args, **kwargs):
    print(f"\n{'=' * 60}")
    print(f"STRESS: {name}")
    print(f"{'=' * 60}")
    try:
        result = asyncio.run(coro(*args, **kwargs))
        size = len(result)
        print(f"Output: {size} chars")
        print(result[:600])
        if size < 10:
            raise ValueError(f"Response too short: '{result}'")
        if size > CONTEXT_SAFE_LIMIT:
            raise ValueError(f"CONTEXT OVERFLOW: {size} chars > {CONTEXT_SAFE_LIMIT} limit")
        # Check for common error patterns
        if "Traceback" in result or "Error" in result:
            print(f"⚠️  WARNING: Response contains error text")
        results.append((name, True, None, size))
        print("✅ PASS")
    except Exception as e:
        traceback.print_exc()
        results.append((name, False, str(e), 0))
        print(f"❌ FAIL: {e}")
    time.sleep(8)  # respect rate limit


# ═══════════════════════════════════════════════════════════════
# USE CASE 1: Municipal Official — Territory Spending Check
# "Dammi un quadro dei fondi europei nel comune di Crotone"
# ═══════════════════════════════════════════════════════════════

test(
    "UC1: Territory summary — Crotone (comune)",
    get_territory_summary,
    territorio="Crotone",
)

test(
    "UC1: Active projects in Crotone",
    search_projects,
    territorio="Crotone",
    stato="in_corso",
)

# ═══════════════════════════════════════════════════════════════
# USE CASE 2: Regional Programme Manager — FESR absorption
# "FESR 2014-2020 in Calabria, ordinati per pagamenti"
# ═══════════════════════════════════════════════════════════════

test(
    "UC2: FESR projects in Calabria",
    search_projects,
    fonte="FS1420",
    territorio="Calabria",
    tema="trasporti",
)

# ═══════════════════════════════════════════════════════════════
# USE CASE 3: Procurement Officer — Payment Verification
# "Cerca il progetto con codice locale e dimmi impegni/pagamenti"
# ═══════════════════════════════════════════════════════════════

test(
    "UC3: Project detail — real codice",
    get_project_detail,
    codice_locale="1MATTMDGSTA_23_0048",
)

# ═══════════════════════════════════════════════════════════════
# USE CASE 4: RPCT — Beneficiary verification by tax code
# "Cerca il soggetto con P.IVA tra i beneficiari"
# ═══════════════════════════════════════════════════════════════

test(
    "UC4: Beneficiary search by name",
    search_beneficiaries,
    query="Costruzioni",
    territorio="Puglia",
)

test(
    "UC4: Beneficiary direct CF lookup — INPS",
    search_beneficiaries,
    codice_fiscale="80078750587",
)

test(
    "UC4: Beneficiary with invalid CF",
    search_beneficiaries,
    codice_fiscale="00000000000",
)

# ═══════════════════════════════════════════════════════════════
# USE CASE 5: Elected Official — Top infrastructure projects
# "I 5 più grandi progetti infrastrutture a Reggio Calabria"
# ═══════════════════════════════════════════════════════════════

test(
    "UC5: Infrastructure projects in Reggio Calabria",
    search_projects,
    tema="trasporti",
    territorio="Reggio Calabria",
    natura="infrastrutture",
)

# ═══════════════════════════════════════════════════════════════
# USE CASE 6: Journalist — PNRR school projects in Foggia
# "Progetti PNRR scuola nella provincia di Foggia"
# ═══════════════════════════════════════════════════════════════

test(
    "UC6: PNRR education projects in Foggia",
    search_projects,
    tema="istruzione",
    territorio="Foggia",
)

# ═══════════════════════════════════════════════════════════════
# EDGE CASES — break things
# ═══════════════════════════════════════════════════════════════

test(
    "EDGE: Territory summary ��� tiny comune (Accettura)",
    get_territory_summary,
    territorio="Accettura",
)

test(
    "EDGE: Territory summary — big region (Lombardia)",
    get_territory_summary,
    territorio="Lombardia",
)

test(
    "EDGE: search_projects — no filters at all (huge result set)",
    search_projects,
)

test(
    "EDGE: search_projects — nonexistent territorio",
    search_projects,
    territorio="Atlantide",
)

test(
    "EDGE: search_projects — very specific multi-filter",
    search_projects,
    tema="ambiente",
    natura="infrastrutture",
    stato="concluso",
    territorio="Sicilia",
)

test(
    "EDGE: get_project_detail — invalid codice (should handle gracefully)",
    get_project_detail,
    codice_locale="THIS_DOES_NOT_EXIST_12345",
)

test(
    "EDGE: search_beneficiaries — attuatore role filter",
    search_beneficiaries,
    ruolo="attuatore",
    territorio="Campania",
)

test(
    "EDGE: list_reference_data — programmi no filter (large list)",
    list_reference_data,
    type="programmi",
)

test(
    "EDGE: list_reference_data — programmi search FESR",
    list_reference_data,
    type="programmi",
    query="FESR",
)

test(
    "EDGE: list_reference_data — territori search 'san'",
    list_reference_data,
    type="territori",
    query="san",
)

# ═══════════════════════════════════════════════════════════════
# CHAINED USE CASE — Full workflow
# Territory overview → top projects → detail of biggest
# ═══════════════════════════════════════════════════════════════

print(f"\n{'=' * 60}")
print("CHAIN TEST: Campania workflow")
print(f"{'=' * 60}")

try:
    # Step 1: Territory summary
    summary = asyncio.run(get_territory_summary(territorio="Campania"))
    print(f"Step 1 (territory): {len(summary)} chars ✅")
    time.sleep(8)

    # Step 2: Top projects
    projects = asyncio.run(search_projects(territorio="Campania", tema="istruzione"))
    print(f"Step 2 (projects): {len(projects)} chars ✅")

    # Extract first codice_locale from results (stop before " |" to avoid CUP)
    import re
    codes = re.findall(r"Codice: (\S+?) \|", projects)
    time.sleep(8)

    if codes:
        # Step 3: Detail of first project
        detail = asyncio.run(get_project_detail(codice_locale=codes[0]))
        print(f"Step 3 (detail of {codes[0]}): {len(detail)} chars ✅")

        # Verify all three are within limits
        for name, data in [("summary", summary), ("projects", projects), ("detail", detail)]:
            if len(data) > CONTEXT_SAFE_LIMIT:
                raise ValueError(f"Chain {name}: {len(data)} chars > limit")

        results.append(("CHAIN: Campania workflow", True, None, len(summary) + len(projects) + len(detail)))
        print("✅ CHAIN PASS — all 3 steps within limits")
    else:
        results.append(("CHAIN: Campania workflow", False, "No codice_locale found in results", 0))
        print("❌ CHAIN FAIL — couldn't extract codice_locale")
except Exception as e:
    traceback.print_exc()
    results.append(("CHAIN: Campania workflow", False, str(e), 0))
    print(f"❌ CHAIN FAIL: {e}")


# ═══════════════════════════════════════════════════════════════
# SUMMARY
# ═══════════════════════════════════════════════════════════════

print(f"\n{'=' * 60}")
print("STRESS TEST SUMMARY")
print(f"{'=' * 60}")

passed = 0
failed = 0
for name, ok, err, size in results:
    mark = "✅" if ok else "❌"
    size_str = f" ({size} chars)" if size else ""
    err_str = f" — {err}" if err else ""
    print(f"  {mark} {name}{size_str}{err_str}")
    if ok:
        passed += 1
    else:
        failed += 1

print(f"\n{passed}/{passed + failed} passed, {failed} failed")

if failed > 0:
    print("\n❌ ISSUES FOUND — review failures above")
    sys.exit(1)
else:
    print("\n🎉 ALL STRESS TESTS PASSED")
    sys.exit(0)
