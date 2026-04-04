"""
Tool implementations for the OpenCoesione MCP server.
All tools return formatted text strings — never raw JSON.
Hard cap: 10 results per tool call. 6000 char output limit.
"""

from __future__ import annotations

from opencoesione_client import (
    api_get,
    find_territory_slug,
    get_temi,
    get_nature,
    get_programmi,
    search_territories,
)

MAX_RESULTS = 10
SAFE_OUTPUT_CAP = 6000


def _safe_return(data: str, label: str = "result") -> str:
    """Hard cap on output to protect LLM context window."""
    if len(data) <= SAFE_OUTPUT_CAP:
        return data
    truncated = data[:SAFE_OUTPUT_CAP]
    return (
        truncated
        + f"\n\n[TRONCATO — {label} supera {SAFE_OUTPUT_CAP} caratteri. "
        + "Usa filtri più specifici (tema, territorio, stato) o richiedi una sezione specifica.]"
    )


def _fmt_money(val: str | None) -> str:
    """Format Italian-style money string (comma decimal) to readable form."""
    if not val:
        return "N/D"
    try:
        cleaned = val.replace(".", "").replace(",", ".")
        amount = float(cleaned)
        if amount >= 1_000_000_000:
            return f"€{amount / 1_000_000_000:.2f} mld"
        if amount >= 1_000_000:
            return f"€{amount / 1_000_000:.2f} mln"
        if amount >= 1_000:
            return f"€{amount / 1_000:.1f}k"
        return f"€{amount:.2f}"
    except (ValueError, TypeError):
        return val


def _parse_money(val: str | None) -> float:
    """Parse Italian money string to float. Returns 0.0 on failure."""
    if not val:
        return 0.0
    try:
        return float(val.replace(".", "").replace(",", "."))
    except (ValueError, TypeError):
        return 0.0


def _absorption_rate(fin: str | None, pag: str | None) -> str:
    """Compute absorption rate (pagamenti / finanziamento × 100)."""
    f = _parse_money(fin)
    p = _parse_money(pag)
    if f > 0:
        return f"{(p / f) * 100:.1f}%"
    return "N/D"


def _fmt_project_summary(p: dict) -> str:
    """Format a compact project summary from list results."""
    cod = p.get("cod_locale_progetto", "N/D")
    cup = p.get("cup", "")
    titolo = (p.get("oc_titolo_progetto", "N/D") or "N/D")[:120]
    tema = p.get("oc_tema_sintetico", "N/D")
    stato = p.get("oc_stato_progetto", "N/D")
    fin_raw = p.get("oc_finanz_tot_pub_netto")
    pag_raw = p.get("tot_pagamenti")
    fin = _fmt_money(fin_raw)
    pag = _fmt_money(pag_raw)
    tasso = _absorption_rate(fin_raw, pag_raw)

    # Show CUP if available
    cup_str = f" | CUP: {cup}" if cup else ""

    # Show max 3 soggetti — prioritise attuatore role
    soggetti = p.get("soggetti", [])
    attuatori = []
    altri = []
    for s in soggetti:
        if isinstance(s, dict):
            nome = (s.get("denominazione", "N/D") or "N/D")[:80]
            ruoli = s.get("ruoli", [])
            ruoli_str = ", ".join(ruoli) if isinstance(ruoli, list) else str(ruoli)
            if isinstance(ruoli, list) and any("ttuator" in r.lower() for r in ruoli):
                attuatori.append(f"\n  Attuatore: {nome}")
            else:
                altri.append(f"\n  Soggetto: {nome} ({ruoli_str})")
    # Show attuatori first, then others, max 3 total
    soggetti_str = "".join((attuatori + altri)[:3])
    if len(soggetti) > 3:
        soggetti_str += f"\n  ... e altri {len(soggetti) - 3} soggetti"

    # Show max 3 territori
    terr_list = p.get("territori", [])
    territori_str = ""
    if terr_list:
        territori_str = f"\n  Territori: {', '.join(str(t) for t in terr_list[:3])}"
        if len(terr_list) > 3:
            territori_str += f" (+{len(terr_list) - 3} altri)"

    return (
        f"**{titolo}**\n"
        f"  Codice: {cod}{cup_str}\n"
        f"  Tema: {tema} | Stato: {stato}\n"
        f"  Finanziamento: {fin} | Pagamenti: {pag} | Assorbimento: {tasso}"
        f"{soggetti_str}"
        f"{territori_str}"
    )


async def search_projects(
    query: str | None = None,
    tema: str | None = None,
    natura: str | None = None,
    territorio: str | None = None,
    fonte: str | None = None,
    stato: str | None = None,
    programma: str | None = None,
    page: int = 1,
) -> str:
    """
    Search EU cohesion fund projects in Italy on OpenCoesione.

    USE THIS TOOL WHEN:
    - User asks about EU-funded projects in Italy
    - User asks about FESR, FSE, FSC, PNRR projects
    - User wants to find projects by topic, location, or funding source
    - User asks "quali progetti ci sono a [città]?"
    - User asks about projects in a specific sector (ambiente, trasporti, istruzione)

    THEN CALL:
    → Found results? → call get_project_detail with the codice_locale for full info
    → No results? → try broader terms or different tema slug

    DO NOT USE when:
    - User already has a codice_locale → use get_project_detail directly
    - User asks for aggregate totals → use get_territory_summary
    - User asks about beneficiaries → use search_beneficiaries

    Parameters:
    - query: free-text search in Italian (e.g. "scuola", "bonifica", "digitale")
    - tema: thematic area slug. Valid: ricerca-e-innovazione, reti-servizi-digitali,
      competitivita-imprese, energia, ambiente, cultura-e-turismo, trasporti,
      occupazione, inclusione-sociale, istruzione, capacita-amministrativa
    - natura: project nature slug. Valid: acquisto-beni-e-servizi, infrastrutture,
      incentivi-alle-imprese, contributi-a-persone, conferimenti-capitale
    - territorio: municipality/province/region name (e.g. "Napoli", "Sicilia").
      Resolved automatically.
    - fonte: funding source (e.g. "FS1420", "FS2127", "FSC1420")
    - stato: project status. Valid: concluso, in_corso, liquidato, non_avviato
    - programma: operational programme code (e.g. "2014IT16M2OP005")
    - page: page number (default 1)
    """
    params: dict[str, str] = {}
    if query:
        params["q"] = query
    if tema:
        params["tema"] = tema
    if natura:
        params["natura"] = natura
    if fonte:
        params["fonte"] = fonte
    if stato:
        params["stato"] = stato
    if programma:
        params["programma"] = programma
    if page and page > 1:
        params["page"] = str(page)

    # Resolve territory name to slug
    if territorio:
        slug = await find_territory_slug(territorio)
        if slug:
            params["territorio"] = slug
        else:
            return f"Territorio '{territorio}' non trovato. Usa list_reference_data con type='territori' per cercare il codice corretto."

    data = await api_get("/progetti.json", params=params)

    count = data.get("count", 0)
    results = data.get("results", [])
    current_page = data.get("current_page", 1)
    last_page = data.get("last_page", 1)

    if not results:
        hints = []
        if tema:
            hints.append("rimuovi il filtro tema")
        if fonte:
            hints.append("rimuovi il filtro fonte")
        if territorio:
            hints.append("prova con la provincia o regione invece del comune")
        suggestion = " Suggerimenti: " + ", ".join(hints) + "." if hints else ""
        return f"Nessun progetto trovato.{suggestion}"

    # Sort by financing descending (largest first) for relevance
    results_sorted = sorted(
        results,
        key=lambda p: _parse_money(p.get("oc_finanz_tot_pub_netto")),
        reverse=True,
    )

    lines = [
        f"**Trovati {count:,} progetti** (pagina {current_page}/{last_page}, "
        f"mostrati i {min(len(results_sorted), MAX_RESULTS)} più finanziati)\n"
    ]

    for p in results_sorted[:MAX_RESULTS]:
        lines.append(_fmt_project_summary(p))
        lines.append("")
        if len("\n".join(lines)) > SAFE_OUTPUT_CAP - 200:
            lines.append("... (ulteriori risultati omessi per limiti di spazio)")
            break

    if count > len(results_sorted):
        lines.append(f"→ Per più risultati: page={current_page + 1}")

    return _safe_return("\n".join(lines), "search_projects")


async def get_project_detail(codice_locale: str) -> str:
    """
    Get full detail of a single EU cohesion fund project by its codice_locale.

    USE THIS TOOL WHEN:
    - User asks for detail about a specific project
    - User has a codice_locale from search_projects results
    - User asks "mostrami il progetto [codice]"
    - User wants financial breakdown, phases, or beneficiary details

    DO NOT USE when:
    - User is browsing/searching → use search_projects first
    - User wants aggregate data → use get_territory_summary

    Parameters:
    - codice_locale: the project's local code (e.g. "1MISEREACTEU_NOTAX")
    """
    codice_clean = codice_locale.strip().lower()
    try:
        data = await api_get(f"/progetti/{codice_clean}.json")
    except Exception as e:
        if "404" in str(e):
            return f"Progetto con codice '{codice_locale}' non trovato. Verifica il codice_locale e riprova."
        raise

    titolo = data.get("oc_titolo_progetto", "N/D")
    sintesi = data.get("oc_sintesi_progetto", "")
    cod = data.get("cod_locale_progetto", codice_locale)
    cup = data.get("cup", "N/D")
    ciclo = data.get("oc_descr_ciclo", "N/D")
    tema = data.get("oc_tema_sintetico", "N/D")
    stato = data.get("oc_stato_progetto", "N/D")
    stato_proc = data.get("oc_stato_procedurale", "N/D")
    fase = data.get("oc_descr_fase_corrente", "N/D")

    # Financial data
    fin_pub_raw = data.get("oc_finanz_tot_pub_netto")
    pag_raw = data.get("tot_pagamenti")
    fin_pub = _fmt_money(fin_pub_raw)
    fin_ue = _fmt_money(data.get("oc_finanz_ue_netto"))
    pagamenti = _fmt_money(pag_raw)
    impegni = _fmt_money(data.get("impegni"))
    tasso = _absorption_rate(fin_pub_raw, pag_raw)

    # Dates
    data_inizio = data.get("oc_data_inizio_progetto", "N/D")
    data_fine_prev = data.get("oc_data_fine_progetto_prevista", "N/D")
    data_fine_eff = data.get("oc_data_fine_progetto_effettiva", "")

    lines = [
        f"# {titolo}",
        f"**Codice locale:** {cod} | **CUP:** {cup}",
        f"**Ciclo:** {ciclo} | **Tema:** {tema}",
        "",
    ]

    if sintesi:
        lines.append(f"**Sintesi:** {sintesi[:400]}")
        lines.append("")

    lines.extend([
        "## Stato",
        f"  Stato: {stato} | Procedurale: {stato_proc} | Fase: {fase}",
        "",
        "## Finanziamento",
        f"  Finanziamento pubblico totale: {fin_pub}",
        f"  Di cui UE: {fin_ue}",
        f"  Impegni: {impegni} | Pagamenti: {pagamenti}",
        f"  **Tasso di assorbimento: {tasso}**",
        "",
        "## Date",
        f"  Inizio: {data_inizio} | Fine prevista: {data_fine_prev}",
    ])
    if data_fine_eff:
        lines.append(f"  Fine effettiva: {data_fine_eff}")

    # Subjects — show attuatore first, then others, cap at 5
    soggetti = data.get("soggetti", [])
    if soggetti:
        lines.append("")
        lines.append("## Soggetti")
        attuatori = []
        altri = []
        for s in soggetti:
            if isinstance(s, dict):
                nome = (s.get("denominazione", "N/D") or "N/D")[:80]
                cf = s.get("codice_fiscale", "")
                ruoli = s.get("ruoli", [])
                ruoli_str = ", ".join(ruoli) if isinstance(ruoli, list) else str(ruoli)
                entry = f"  - **{nome}** (CF: {cf}) — {ruoli_str}"
                if isinstance(ruoli, list) and any("ttuator" in r.lower() for r in ruoli):
                    attuatori.append(entry)
                else:
                    altri.append(entry)
        for entry in (attuatori + altri)[:5]:
            lines.append(entry)
        if len(soggetti) > 5:
            lines.append(f"  ... e altri {len(soggetti) - 5} soggetti")

    # Territories
    territori = data.get("territori", [])
    if territori:
        lines.append("")
        lines.append("## Localizzazioni")
        for t in territori[:5]:
            if isinstance(t, dict):
                lines.append(f"  - {t.get('denominazione', 'N/D')}")
            else:
                lines.append(f"  - {t}")
        if len(territori) > 5:
            lines.append(f"  ... e altri {len(territori) - 5} territori")

    # Link
    link = data.get("oc_link", "")
    if link:
        lines.append("")
        lines.append(f"Pagina: {link}")

    return _safe_return("\n".join(lines), "get_project_detail")


async def search_beneficiaries(
    query: str | None = None,
    codice_fiscale: str | None = None,
    tema: str | None = None,
    ruolo: str | None = None,
    territorio: str | None = None,
    page: int = 1,
) -> str:
    """
    Search organisations (beneficiaries, implementing bodies) on OpenCoesione.

    USE THIS TOOL WHEN:
    - User asks about who is receiving EU funds
    - User asks about a specific organisation or company
    - User asks "chi attua i progetti FESR in Puglia?"
    - User wants to find a beneficiary by name or tax code (P.IVA / codice fiscale)
    - RPCT/transparency check: verify if a named entity is a beneficiary

    THEN CALL:
    → To see their projects, use search_projects with the subject name
    → If only one result, full detail is shown automatically

    DO NOT USE when:
    - User asks about projects → use search_projects
    - User wants aggregate statistics → use get_territory_summary

    Parameters:
    - query: free-text search for organisation name or tax code (in Italian).
      Also accepts codice fiscale / P.IVA as query text.
    - codice_fiscale: direct lookup by tax code (codice fiscale or P.IVA).
      If provided, fetches the subject detail directly via /soggetti/{cf}.json
    - tema: thematic area slug filter
    - ruolo: role filter slug (e.g. "attuatore", "programmatore", "beneficiario")
    - territorio: territory name (resolved automatically to slug)
    - page: page number (default 1)
    """
    # Direct lookup by codice fiscale
    if codice_fiscale:
        cf_clean = codice_fiscale.strip()
        try:
            data = await api_get(f"/soggetti/{cf_clean}.json")
            nome = data.get("denominazione", "")
            # Check if we got a real record (not an empty shell)
            if not nome or nome == "N/D":
                return f"Soggetto con codice fiscale '{cf_clean}' non trovato nel sistema."
            cf = data.get("codice_fiscale", cf_clean)
            ruoli_list = data.get("ruoli", [])
            ruoli_str = ", ".join(ruoli_list) if isinstance(ruoli_list, list) else str(ruoli_list)
            n_progetti = data.get("progetti", "N/D")
            costo = _fmt_money(data.get("costo_pubblico"))

            lines = [
                f"# {nome}",
                f"**Codice fiscale / P.IVA:** {cf}",
                f"**Ruoli:** {ruoli_str}",
                f"**Progetti collegati:** {n_progetti} | **Costo pubblico:** {costo}",
            ]
            temi = data.get("temi", [])
            if temi and isinstance(temi, list):
                lines.append(f"**Temi:** {', '.join(temi[:5])}")
            return _safe_return("\n".join(lines), "search_beneficiaries")
        except Exception:
            return f"Soggetto con codice fiscale '{cf_clean}' non trovato."

    params: dict[str, str] = {}
    if query:
        params["q"] = query
    if tema:
        params["tema"] = tema
    if ruolo:
        params["ruolo"] = ruolo
    if page and page > 1:
        params["page"] = str(page)

    if territorio:
        slug = await find_territory_slug(territorio)
        if slug:
            params["territorio"] = slug
        else:
            return f"Territorio '{territorio}' non trovato."

    data = await api_get("/soggetti.json", params=params)

    count = data.get("count", 0)
    results = data.get("results", [])
    current_page = data.get("current_page", 1)
    last_page = data.get("last_page", 1)

    if not results:
        return "Nessun soggetto trovato con i filtri specificati."

    lines = [
        f"**Trovati {count:,} soggetti** (pagina {current_page}/{last_page}, mostrati {min(len(results), MAX_RESULTS)})\n"
    ]

    for s in results[:MAX_RESULTS]:
        nome = s.get("denominazione", "N/D")
        ruoli = s.get("ruoli", [])
        ruoli_str = ", ".join(ruoli) if isinstance(ruoli, list) else str(ruoli)
        progetti = s.get("progetti", "N/D")
        costo = _fmt_money(s.get("costo_pubblico"))

        lines.append(f"**{nome}**")
        lines.append(f"  Ruoli: {ruoli_str} | Progetti: {progetti} | Costo: {costo}")
        lines.append("")

    if count > MAX_RESULTS:
        lines.append(f"→ Per altri risultati: page={current_page + 1}")

    return _safe_return("\n".join(lines), "search_beneficiaries")


async def get_territory_summary(territorio: str) -> str:
    """
    Get aggregate EU cohesion fund statistics for a territory (region, province, or municipality).

    USE THIS TOOL WHEN:
    - User asks "quanto è stato speso in [regione/comune]?"
    - User asks about absorption rate or payment progress
    - User asks for aggregate funding data for a territory
    - User asks "qual è il tasso di assorbimento in Sicilia?"

    DO NOT USE when:
    - User wants specific project details → use search_projects + get_project_detail
    - User wants to find organisations → use search_beneficiaries

    Parameters:
    - territorio: name of the territory (e.g. "Napoli", "Sicilia", "Puglia", "Roma")
      Will be resolved to the correct slug automatically.
    """
    slug = await find_territory_slug(territorio)
    if not slug:
        return f"Territorio '{territorio}' non trovato. Prova con il nome completo del comune, provincia o regione."

    data = await api_get(f"/aggregati/territori/{slug}.json")

    contesto = data.get("contesto", {})
    agg = data.get("aggregati", {})
    totali = agg.get("totali", {})

    nome = contesto.get("nome_territorio", territorio) if isinstance(contesto, dict) else territorio
    tipo = contesto.get("tipo_territorio", "") if isinstance(contesto, dict) else ""
    popolazione = contesto.get("popolazione", "") if isinstance(contesto, dict) else ""

    tipo_map = {"C": "Comune", "P": "Provincia", "R": "Regione", "N": "Nazionale", "E": "Estero"}
    tipo_label = tipo_map.get(tipo, tipo)

    costo_pub = _fmt_money(totali.get("costo_pubblico"))
    costo_coesione = _fmt_money(totali.get("costo_pubblico_coesione"))
    pagamenti = _fmt_money(totali.get("pagamenti"))
    pagamenti_coesione = _fmt_money(totali.get("pagamenti_coesione"))
    n_progetti = totali.get("progetti", "N/D")

    tasso = _absorption_rate(totali.get("costo_pubblico"), totali.get("pagamenti"))
    tasso_coesione = _absorption_rate(
        totali.get("costo_pubblico_coesione"), totali.get("pagamenti_coesione")
    )

    lines = [
        f"# Riepilogo fondi di coesione — {nome} ({tipo_label})",
        "",
    ]
    if popolazione:
        lines.append(f"**Popolazione:** {popolazione:,}" if isinstance(popolazione, int) else f"**Popolazione:** {popolazione}")
    lines.extend([
        "",
        "## Totali",
        f"  Progetti: {n_progetti:,}" if isinstance(n_progetti, int) else f"  Progetti: {n_progetti}",
        f"  Costo pubblico totale: {costo_pub}",
        f"  Di cui coesione: {costo_coesione}",
        f"  Pagamenti totali: {pagamenti}",
        f"  Di cui coesione: {pagamenti_coesione}",
        "",
        "## Tasso di assorbimento",
        f"  Generale (pagamenti/costo pubblico): {tasso}",
        f"  Solo coesione: {tasso_coesione}",
    ])

    # Breakdown by tema if available
    temi = agg.get("temi_sintetici", [])
    if temi:
        lines.append("")
        lines.append("## Ripartizione per tema")
        for t in temi[:11]:
            if isinstance(t, dict):
                desc = t.get("descrizione_breve", t.get("descrizione", "N/D"))
                cp_t = _fmt_money(t.get("costo_pubblico"))
                pg_t = _fmt_money(t.get("pagamenti"))
                n = t.get("progetti", "")
                lines.append(f"  - {desc}: {cp_t} finanziati, {pg_t} pagati ({n} progetti)")

    lines.append("")
    lines.append(f"Dati aggiornati al: {data.get('data_aggiornamento', 'N/D')}")
    lines.append("Fonte: OpenCoesione (CC BY-SA 3.0)")

    return _safe_return("\n".join(lines))


async def list_reference_data(
    type: str,
    query: str | None = None,
) -> str:
    """
    List reference codes and labels from OpenCoesione (themes, natures, programmes, territories).

    USE THIS TOOL WHEN:
    - User asks "quali temi esistono?" or "che aree tematiche ci sono?"
    - User asks for the territory code of a municipality
    - User needs to know valid filter values before searching
    - User asks about operational programmes

    DO NOT USE when:
    - User wants project data → use search_projects
    - User wants aggregate stats → use get_territory_summary

    Parameters:
    - type: one of "temi", "nature", "programmi", "territori"
    - query: optional text filter (for territori and programmi searches).
      For territories: searches by name. For programmes: searches by description or fonte code.
    """
    type_lower = type.lower().strip()

    if type_lower == "temi":
        items = await get_temi()
        lines = ["**Temi (aree tematiche)**\n"]
        for t in items:
            slug = t.get("slug", "")
            desc = t.get("descrizione_breve", "")
            lines.append(f"  - `{slug}` — {desc}")
        return _safe_return("\n".join(lines))

    elif type_lower == "nature":
        items = await get_nature()
        lines = ["**Nature (tipologie di intervento)**\n"]
        for n in items:
            slug = n.get("slug", "")
            desc = n.get("descrizione_breve", "")
            lines.append(f"  - `{slug}` — {desc}")
        return _safe_return("\n".join(lines))

    elif type_lower == "programmi":
        items = await get_programmi()
        if query:
            q_lower = query.lower()
            items = [
                p for p in items
                if q_lower in p.get("descrizione", "").lower()
                or q_lower in p.get("codice", "").lower()
                or q_lower in p.get("slug", "").lower()
            ]
        lines = [f"**Programmi operativi** ({len(items)} trovati)\n"]
        for p in items[:MAX_RESULTS]:
            codice = p.get("codice", "")
            desc = p.get("descrizione", "")
            lines.append(f"  - `{codice}` — {desc}")
        if len(items) > MAX_RESULTS:
            lines.append(f"\n→ Mostrati {MAX_RESULTS} di {len(items)}. Usa un filtro query più specifico.")
        return _safe_return("\n".join(lines))

    elif type_lower == "territori":
        if not query:
            return "Per cercare territori, specifica un parametro query (es. query='roma', query='napoli', query='sicilia')."
        matches = await search_territories(query)

        tipo_map = {"C": "Comune", "P": "Provincia", "R": "Regione", "N": "Nazionale", "E": "Estero"}

        lines = [f"**Territori** ({len(matches)} trovati)\n"]
        for t in matches[:MAX_RESULTS]:
            slug = t.get("slug", "")
            nome = t.get("denominazione", "")
            tipo = tipo_map.get(t.get("tipo", ""), t.get("tipo", ""))
            lines.append(f"  - `{slug}` — {nome} ({tipo})")
        if len(matches) > MAX_RESULTS:
            lines.append(f"\n→ Mostrati {MAX_RESULTS} di {len(matches)}. Specifica un filtro query più preciso.")
        return _safe_return("\n".join(lines))

    else:
        return f"Tipo '{type}' non valido. Valori ammessi: temi, nature, programmi, territori"
