"""Eigenständiger HTML-Familienbuch-Exporter mit Heritage-Illustrationen & Druck-CSS.

Erzeugt ein druckfertiges, reich illustriertes Familienbuch als eigenständige
HTML-Datei (inkl. eingebetteter Base64-Artworks aus ``assets/``, eingebetteter
SVG-Stammbaum-Übersicht, Familienzweigen, Personen-Porträts, Polaroid-Galerien,
Sprüchen/Versen und Zeitleiste) – komplett ohne Software-Branding und mit
sauberem Fallback, falls einzelne Grafikdateien fehlen.
"""

from __future__ import annotations

import datetime
import re
import tempfile
from html import escape as html_escape
from pathlib import Path

from .model import FamilyTree
from .themes import DEFAULT_THEME, RELATION_VISUALS, get_theme, get_theme_tokens


_VIEW_SUBTITLES = {
    "all": "Vollständiger Familienstammbaum",
    "descendants": "Nachkommen-Chronik",
    "ancestors": "Ahnentafel & Vorfahren",
    "hourglass": "Sanduhr-Chronik",
}


def _extract_sort_year(date_str: str) -> str:
    s = (date_str or "").strip()
    if not s:
        return "9999-99-99"
    m_dmy = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m_iso = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m_y = re.search(r"\b(\d{4})\b", s)
    if m_y:
        return f"{int(m_y.group(1)):04d}-00-00"
    return "9999-99-99"


def _relation_label(fam) -> str:
    rel_type = str(getattr(fam, "relation_type", "married") or "married").lower()
    spec = RELATION_VISUALS.get(rel_type)
    if spec:
        return str(spec.get("label_de", "Verheiratet"))
    return "Verheiratet"


def _relation_symbol(fam) -> str:
    rel_type = str(getattr(fam, "relation_type", "married") or "married").lower()
    if rel_type in ("divorced", "separated") or getattr(fam, "divorce_date", ""):
        return "⚮"
    if rel_type in ("unmarried", "partnership"):
        return "♥"
    return "⚭"


def _collect_timeline(tree: FamilyTree) -> list[dict]:
    entries: list[dict] = []
    for p in tree.persons.values():
        if p.birth_date:
            entries.append({
                "sort_key": _extract_sort_year(p.birth_date),
                "date": p.birth_date,
                "kind": "Geburt",
                "title": p.full_name(),
                "place": p.birth_place or "",
                "person_id": p.id,
            })
        if p.death_date:
            entries.append({
                "sort_key": _extract_sort_year(p.death_date),
                "date": p.death_date,
                "kind": "Sterbedatum",
                "title": p.full_name(),
                "place": p.death_place or "",
                "person_id": p.id,
            })
        for ev in getattr(p, "events", []) or []:
            if ev.date or ev.kind:
                entries.append({
                    "sort_key": _extract_sort_year(ev.date),
                    "date": ev.date or "–",
                    "kind": ev.kind or "Ereignis",
                    "title": p.full_name(),
                    "place": ev.place or "",
                    "person_id": p.id,
                })
    for fam in tree.families.values():
        if fam.marriage_date:
            names = [
                tree.persons[pid].full_name()
                for pid in fam.partner_ids
                if pid in tree.persons
            ]
            if names:
                entries.append({
                    "sort_key": _extract_sort_year(fam.marriage_date),
                    "date": fam.marriage_date,
                    "kind": "Hochzeit",
                    "title": " & ".join(names),
                    "place": fam.marriage_place or "",
                    "person_id": fam.partner_ids[0] if fam.partner_ids else "",
                })
    entries.sort(key=lambda e: (e["sort_key"], e["title"].casefold()))
    return entries


def _render_inline_tree_svg(
    tree: FamilyTree,
    view: str,
    focus_id: str | None,
    theme_name: str,
    layout_style: str,
    artwork: str | None,
    connector_style: str | None,
    custom_title: str | None,
    motto: str | None,
) -> str:
    """Rendert den eingebetteten SVG-Stammbaum als Inline-SVG-Fragment."""
    from .pdfexport import export_svg

    try:
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "inline_tree.svg"
            export_svg(
                tree,
                svg_path,
                view=view,
                focus_id=focus_id,
                theme_name=theme_name,
                layout_style=layout_style,
                artwork=artwork,
                connector_style=connector_style,
                custom_title=custom_title,
                motto=motto,
            )
            raw = svg_path.read_text(encoding="utf-8")
            # XML-Deklaration entfernen für sauberes Inline-HTML5-SVG
            idx = raw.find("<svg")
            return raw[idx:] if idx >= 0 else raw
    except Exception:
        return ""


def export_familienbuch_html(
    tree: FamilyTree,
    path: str | Path,
    view: str = "all",
    focus_id: str | None = None,
    theme_name: str = DEFAULT_THEME,
    layout_style: str = "classic",
    artwork: str | None = None,
    connector_style: str | None = None,
    custom_title: str | None = None,
    motto: str | None = None,
    include_tree_svg: bool = True,
    book_format: str = "a4_landscape",
) -> Path:
    """Exportiert ein druckreifes, reich illustriertes HTML-Familienbuch.

    Bettet verfügbare Heritage-Illustrationen (``book_cover_art.png``,
    ``corner_ornament.png``, ``tree_watermark.png``, ``crest.png``) als Base64
    ein, mit sauberem Vektor-Fallback bei fehlenden Assets. Enthält keinerlei
    Software-Branding und setzt ``@page`` sowie Seiten-Container exakt nach
    ``book_format`` (aus ``BOOK_FORMATS``).
    """
    from .pdfexport import (
        _blend_hex,
        _effective_artwork,
        _image_to_data_uri,
        _load_heritage_asset_data_uri,
        _person_initials,
        _person_name_changes,
        _sync_family_verses,
        get_book_format,
    )

    fmt = get_book_format(book_format)
    page_w_mm = float(fmt["width_mm"])
    page_h_mm = float(fmt["height_mm"])
    page_margin_mm = float(fmt["margin_mm"])
    fmt_key = str(fmt["key"])
    fmt_short = str(fmt["short_label"])

    def _mm(val: float) -> str:
        return f"{val:.1f}".rstrip("0").rstrip(".")

    page_w_css = f"{_mm(page_w_mm)}mm"
    page_h_css = f"{_mm(page_h_mm)}mm"
    page_margin_css = f"{_mm(page_margin_mm)}mm"
    cover_min_h_css = f"{_mm(max(110.0, page_h_mm - 2.0 * page_margin_mm - 12.0))}mm"
    shell_max_px = int(round(max(620.0, min(1420.0, page_w_mm * 3.6))))
    card_min_px = 260 if page_w_mm <= 170.0 else (340 if page_w_mm <= 220.0 else 420)
    print_grid_cols = "1fr 1fr" if page_w_mm >= 260.0 else "1fr"

    sub = tree.subtree(focus_id, view) if (focus_id and view != "all") else tree
    _sync_family_verses(sub, tree)

    theme = get_theme(theme_name)
    tokens = get_theme_tokens(theme)
    art = _effective_artwork(theme, artwork)
    is_dark = bool(theme.get("is_dark", False))
    card_rad = float(theme.get("card_radius", 8.0))
    accent = str(theme.get("accent", "#b08d57"))
    ornament = str(theme.get("ornament_color") or accent)
    bg = str(theme.get("bg", "#fbf4e6"))
    box_fill = str(theme.get("box_fill", "#fffdf7"))
    header_bg = str(theme.get("header_bg", box_fill))
    line_col = str(theme.get("line", "#8a7a5a"))
    text_col = str(theme.get("text", "#2b2b2b"))
    subtext_col = str(theme.get("subtext", "#6b6b6b"))
    shadow_col = str(theme.get("box_shadow") or _blend_hex(bg, "#000000", 0.12))
    soft_tint = _blend_hex(bg, accent, 0.12 if not is_dark else 0.20)
    border_soft = str(tokens.get("border_soft", line_col))

    # Kennzahlen, Nachnamen & Orte sammeln
    persons = list(sub.persons.values())
    persons.sort(key=lambda p: (_extract_sort_year(p.birth_date), p.full_name().casefold()))
    families = list(sub.families.values())
    timeline = _collect_timeline(sub)

    years = [int(e["sort_key"][:4]) for e in timeline if len(e["sort_key"]) >= 4 and e["sort_key"][:4].isdigit() and e["sort_key"][:4] != "9999"]
    year_span = (
        f"{min(years)} – {max(years)}"
        if years and min(years) != max(years)
        else (str(years[0]) if years else "–")
    )

    surname_counts: dict[str, int] = {}
    place_counts: dict[str, int] = {}
    for p in persons:
        for sn in (p.surname.strip(), p.birth_name.strip()):
            if sn:
                surname_counts[sn] = surname_counts.get(sn, 0) + 1
        for pl in (p.birth_place.strip(), p.death_place.strip()):
            if pl:
                place_counts[pl] = place_counts.get(pl, 0) + 1
    top_surnames = [k for k, _ in sorted(surname_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))]
    top_places = [k for k, _ in sorted(place_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))]

    focus_person = sub.get_person(focus_id) if (focus_id and view != "all") else None
    if custom_title and custom_title.strip():
        book_title = custom_title.strip()
    elif focus_person:
        book_title = f"Familienbuch – {focus_person.full_name()}"
    elif top_surnames:
        book_title = f"Familienbuch {top_surnames[0]}"
    else:
        book_title = "Familienbuch"

    book_subtitle = _VIEW_SUBTITLES.get(view, "Familienchronik")
    eff_motto = (motto if motto is not None else str(theme.get("motto") or "")).strip()
    today_str = datetime.date.today().strftime("%d.%m.%Y")

    # Heritage-Illustrationen laden (mit sauberem Fallback falls fehlend)
    use_art = art != "minimal"
    tint_dark = ornament if is_dark else None
    cover_art_uri = (
        _load_heritage_asset_data_uri("book_cover_art.png", max_px=420, opacity=1.0)
        or _load_heritage_asset_data_uri("crest.png", max_px=300, opacity=1.0)
        if use_art
        else None
    )
    crest_uri = _load_heritage_asset_data_uri("crest.png", max_px=120, opacity=1.0) if use_art else None
    corner_uri = (
        _load_heritage_asset_data_uri("corner_ornament.png", max_px=240, opacity=1.0, tint_hex=tint_dark)
        if use_art
        else None
    )
    watermark_uri = (
        _load_heritage_asset_data_uri("tree_watermark.png", max_px=520, opacity=1.0, tint_hex=tint_dark)
        if use_art
        else None
    )
    wm_opacity = max(0.06, min(0.14, float(tokens.get("watermark_opacity", 0.12))))
    orn_opacity = max(0.35, min(0.75, float(tokens.get("ornament_opacity", 0.62))))

    # Typografie (Chronik & Aquarell nutzt Bodoni Moda / Crimson Pro / Spline Sans Mono)
    is_chronik = (theme_name == "Chronik & Aquarell")
    if is_chronik:
        font_display = "'Bodoni Moda', Georgia, 'Times New Roman', serif"
        font_body = "'Crimson Pro', Georgia, serif"
        font_mono = "'Spline Sans Mono', ui-monospace, monospace"
    else:
        font_display = "Georgia, 'Palatino Linotype', 'Times New Roman', serif"
        font_body = "Georgia, 'Segoe UI', system-ui, serif"
        font_mono = "'Segoe UI', Helvetica, Arial, sans-serif"

    # Dekorativer Kapitel-Trenner
    def _chapter_divider() -> str:
        if crest_uri:
            return (
                '<div class="chapter-divider" aria-hidden="true">'
                '<span class="div-rule"></span>'
                f'<img class="div-crest" src="{crest_uri}" alt="">'
                '<span class="div-rule"></span>'
                "</div>"
            )
        return (
            '<div class="chapter-divider" aria-hidden="true">'
            '<span class="div-rule"></span>'
            '<span class="div-ornament">&#x2767;</span>'
            '<span class="div-rule"></span>'
            "</div>"
        )

    # Eingebetteter SVG-Stammbaum
    inline_svg = ""
    if include_tree_svg and persons:
        inline_svg = _render_inline_tree_svg(
            tree,
            view=view,
            focus_id=focus_id,
            theme_name=theme_name,
            layout_style=layout_style,
            artwork=artwork,
            connector_style=connector_style,
            custom_title=book_title,
            motto=eff_motto or None,
        )

    # Familienzweige-Karten
    photo_cache: dict[str, str | None] = {}

    def _photo_uri(photo_path: str) -> str | None:
        if not photo_path:
            return None
        if photo_path not in photo_cache:
            photo_cache[photo_path] = _image_to_data_uri(photo_path, max_px=220)
        return photo_cache[photo_path]

    family_cards: list[str] = []
    for fam in families:
        partners = [sub.persons[pid] for pid in fam.partner_ids if pid in sub.persons]
        children = [sub.persons[cid] for cid in sub.sorted_child_ids(fam) if cid in sub.persons]
        if not partners and not children:
            continue
        rel_lbl = _relation_label(fam)
        rel_sym = _relation_symbol(fam)
        partner_html: list[str] = []
        for idx, partner in enumerate(partners):
            if idx > 0:
                partner_html.append(f'<span class="rel-symbol" title="{html_escape(rel_lbl)}">{rel_sym}</span>')
            p_uri = _photo_uri(partner.photo)
            bar_col = str(theme.get({"m": "male_bar", "f": "female_bar"}.get(partner.gender, "diverse_bar"), accent))
            if p_uri:
                av = f'<img class="mini-avatar" src="{p_uri}" alt="{html_escape(partner.full_name())}" style="border-color:{bar_col}">'
            else:
                av = f'<span class="mini-monogram" style="border-color:{bar_col};color:{bar_col}">{html_escape(_person_initials(partner))}</span>'
            partner_html.append(
                f'<a class="partner-chip" href="#person-{html_escape(partner.id)}">'
                f"{av}<span><strong>{html_escape(partner.full_name())}</strong>"
                f'<small>{html_escape(partner.life_span())}</small></span></a>'
            )

        meta_bits: list[str] = [html_escape(rel_lbl)]
        if fam.marriage_date:
            meta_bits.append(f"⚭ {html_escape(fam.marriage_date)}")
        if fam.marriage_place:
            meta_bits.append(html_escape(fam.marriage_place))
        if getattr(fam, "divorce_date", ""):
            meta_bits.append(f"⚮ {html_escape(fam.divorce_date)}")

        verse_html = ""
        m_verse = (getattr(fam, "marriage_verse", "") or "").strip()
        if m_verse:
            verse_html = f'<blockquote class="verse-box">„{html_escape(m_verse)}“</blockquote>'

        children_html = ""
        if children:
            chips = "".join(
                f'<a class="child-pill" href="#person-{html_escape(c.id)}">'
                f'{html_escape(c.full_name())} <span class="muted">({html_escape(c.life_span())})</span></a>'
                for c in children
            )
            children_html = f'<div class="children-row"><span class="row-label">Kinder:</span> {chips}</div>'

        family_cards.append(
            '<article class="card family-card">'
            f'<div class="partners-row">{"".join(partner_html)}</div>'
            f'<div class="meta-line">{" · ".join(meta_bits)}</div>'
            f"{verse_html}"
            f"{children_html}"
            "</article>"
        )

    # Personen-Porträts & Lebensläufe
    person_cards: list[str] = []
    for p in persons:
        bar_col = str(theme.get({"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar"), accent))
        p_uri = _photo_uri(p.photo)
        if p_uri:
            avatar_html = f'<img class="person-avatar" src="{p_uri}" alt="{html_escape(p.full_name())}" style="border-color:{bar_col}">'
        else:
            avatar_html = f'<div class="person-monogram" style="border-color:{bar_col};color:{bar_col}">{html_escape(_person_initials(p))}</div>'

        name_changes = _person_name_changes(p)
        sub_name_html = f'<div class="birth-name">{html_escape(name_changes)}</div>' if name_changes else ""

        facts: list[str] = []
        if p.birth_date or p.birth_place:
            b_txt = " ".join(x for x in (p.birth_date, f"in {p.birth_place}" if p.birth_place else "") if x)
            facts.append(f"<span><strong>*</strong> {html_escape(b_txt)}</span>")
        if p.death_date or p.death_place:
            d_txt = " ".join(x for x in (p.death_date, f"in {p.death_place}" if p.death_place else "") if x)
            facts.append(f"<span><strong>†</strong> {html_escape(d_txt)}</span>")
        if getattr(p, "occupation", ""):
            facts.append(f"<span><strong>Beruf:</strong> {html_escape(p.occupation)}</span>")

        notes_html = ""
        if getattr(p, "notes", "") and p.notes.strip():
            notes_html = f'<p class="person-notes">{html_escape(p.notes.strip())}</p>'

        events_html = ""
        ev_items: list[str] = []
        for ev in getattr(p, "events", []) or []:
            ev_head = " · ".join(x for x in (ev.kind, ev.date, ev.place) if x)
            ev_note = f'<div class="ev-note">{html_escape(ev.note)}</div>' if getattr(ev, "note", "") else ""
            ev_verse = (
                f'<blockquote class="verse-box verse-sm">„{html_escape(ev.verse)}“</blockquote>'
                if getattr(ev, "verse", "")
                else ""
            )
            ev_imgs_html = ""
            imgs = getattr(ev, "images", []) or []
            if imgs:
                thumbs = []
                for im_path in imgs:
                    im_uri = _photo_uri(im_path)
                    if im_uri:
                        thumbs.append(
                            f'<figure class="polaroid"><img src="{im_uri}" alt="{html_escape(ev.kind or "Erinnerung")}">'
                            f'<figcaption>{html_escape(ev_head)}</figcaption></figure>'
                        )
                if thumbs:
                    ev_imgs_html = f'<div class="polaroid-grid">{"".join(thumbs)}</div>'
            ev_items.append(
                '<div class="event-item">'
                f'<div class="ev-head">{html_escape(ev_head)}</div>'
                f"{ev_note}{ev_verse}{ev_imgs_html}"
                "</div>"
            )
        if ev_items:
            events_html = f'<div class="events-list">{"".join(ev_items)}</div>'

        person_cards.append(
            f'<article class="card person-card" id="person-{html_escape(p.id)}" style="border-left-color:{bar_col}">'
            '<div class="person-head">'
            f"{avatar_html}"
            '<div class="person-title-wrap">'
            f'<h3>{html_escape(p.full_name())}</h3>'
            f"{sub_name_html}"
            f'<div class="facts-row">{"".join(facts)}</div>'
            "</div>"
            "</div>"
            f"{notes_html}"
            f"{events_html}"
            "</article>"
        )

    # Zeitleiste
    timeline_rows = "".join(
        '<tr>'
        f'<td class="tl-date">{html_escape(e["date"])}</td>'
        f'<td class="tl-kind"><span class="kind-pill">{html_escape(e["kind"])}</span></td>'
        f'<td class="tl-who">{html_escape(e["title"])}</td>'
        f'<td class="tl-place">{html_escape(e["place"])}</td>'
        "</tr>"
        for e in timeline
    )

    # Deckblatt-Ecken (4x gespiegelt per CSS)
    cover_corners_html = ""
    if corner_uri:
        cover_corners_html = (
            f'<img class="cover-corner tl" src="{corner_uri}" alt="" aria-hidden="true">'
            f'<img class="cover-corner tr" src="{corner_uri}" alt="" aria-hidden="true">'
            f'<img class="cover-corner bl" src="{corner_uri}" alt="" aria-hidden="true">'
            f'<img class="cover-corner br" src="{corner_uri}" alt="" aria-hidden="true">'
        )

    cover_medallion_html = (
        f'<div class="cover-medallion"><img src="{cover_art_uri}" alt=""></div>'
        if cover_art_uri
        else '<div class="cover-medallion-fallback" aria-hidden="true">&#x2767;</div>'
    )

    watermark_css = (
        f'background-image: url("{watermark_uri}");'
        if watermark_uri
        else "background-image: none;"
    )

    motto_block = f'<p class="cover-motto">„{html_escape(eff_motto)}“</p>' if eff_motto else ""
    places_summary = ", ".join(top_places[:5]) if top_places else "–"

    tree_section_html = ""
    if inline_svg:
        tree_section_html = (
            f"{_chapter_divider()}"
            '<section class="chapter" id="stammbaum">'
            '<h2 class="chapter-title">Stammbaum-Übersicht</h2>'
            f'<div class="tree-frame">{inline_svg}</div>'
            "</section>"
        )

    families_section_html = ""
    if family_cards:
        families_section_html = (
            f"{_chapter_divider()}"
            '<section class="chapter" id="familien">'
            '<h2 class="chapter-title">Familienzweige &amp; Ehen</h2>'
            f'<div class="cards-grid">{"".join(family_cards)}</div>'
            "</section>"
        )

    persons_section_html = (
        f"{_chapter_divider()}"
        '<section class="chapter" id="personen">'
        '<h2 class="chapter-title">Personen-Porträts &amp; Lebensläufe</h2>'
        f'<div class="cards-grid">{"".join(person_cards)}</div>'
        "</section>"
    )

    timeline_section_html = ""
    if timeline_rows:
        timeline_section_html = (
            f"{_chapter_divider()}"
            '<section class="chapter" id="zeitleiste">'
            '<h2 class="chapter-title">Familien-Zeitleiste</h2>'
            '<div class="table-wrap"><table class="timeline-table">'
            "<thead><tr><th>Datum</th><th>Ereignis</th><th>Person / Paar</th><th>Ort</th></tr></thead>"
            f"<tbody>{timeline_rows}</tbody>"
            "</table></div>"
            "</section>"
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html_escape(book_title)}</title>
  <style>
    :root {{
      --bg: {bg};
      --card: {box_fill};
      --header-bg: {header_bg};
      --accent: {accent};
      --ornament: {ornament};
      --line: {line_col};
      --border-soft: {border_soft};
      --text: {text_col};
      --subtext: {subtext_col};
      --shadow: {shadow_col};
      --soft-tint: {soft_tint};
      --card-radius: {card_rad:.1f}px;
      --font-display: {font_display};
      --font-body: {font_body};
      --font-mono: {font_mono};
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--text);
      font-family: var(--font-body);
      line-height: 1.58;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    .watermark-layer {{
      position: fixed;
      inset: 0;
      pointer-events: none;
      z-index: 0;
      {watermark_css}
      background-repeat: no-repeat;
      background-position: center center;
      background-size: min(68vw, 560px);
      opacity: {wm_opacity:.2f};
    }}
    .toolbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 22px;
      background: var(--header-bg);
      border-bottom: 1px solid var(--border-soft);
      font-family: var(--font-mono);
      font-size: 0.88rem;
    }}
    .toolbar nav {{ display: flex; flex-wrap: wrap; gap: 14px; }}
    .toolbar a {{
      color: var(--text);
      text-decoration: none;
      font-weight: 600;
    }}
    .toolbar a:hover {{ color: var(--accent); }}
    .print-btn {{
      border: 1px solid var(--accent);
      background: var(--accent);
      color: #ffffff;
      border-radius: calc(var(--card-radius) * 0.6);
      padding: 6px 14px;
      font-family: var(--font-mono);
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .book-shell {{
      position: relative;
      z-index: 1;
      max-width: min(96vw, {shell_max_px}px);
      margin: 26px auto 48px;
      padding: 0 20px;
    }}
    .cover {{
      position: relative;
      background: var(--card);
      border: 1.5px solid var(--line);
      border-radius: var(--card-radius);
      box-shadow: 0 10px 28px -10px var(--shadow);
      padding: 58px 46px 48px;
      text-align: center;
      overflow: hidden;
      page-break-after: always;
    }}
    .cover::before {{
      content: "";
      position: absolute;
      inset: 10px;
      border: 1px solid var(--ornament);
      border-radius: max(0px, calc(var(--card-radius) - 4px));
      pointer-events: none;
    }}
    .cover-corner {{
      position: absolute;
      width: 112px;
      height: 112px;
      object-fit: contain;
      opacity: {orn_opacity:.2f};
      pointer-events: none;
    }}
    .cover-corner.tl {{ top: 14px; left: 14px; }}
    .cover-corner.tr {{ top: 14px; right: 14px; transform: scaleX(-1); }}
    .cover-corner.bl {{ bottom: 14px; left: 14px; transform: scaleY(-1); }}
    .cover-corner.br {{ bottom: 14px; right: 14px; transform: scale(-1, -1); }}
    .cover-medallion {{
      margin: 0 auto 20px;
      width: 196px;
      height: 196px;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .cover-medallion img {{
      max-width: 100%;
      max-height: 100%;
      object-fit: contain;
    }}
    .cover-medallion-fallback {{
      font-size: 3.4rem;
      color: var(--accent);
      margin-bottom: 12px;
    }}
    .cover-kicker {{
      font-family: var(--font-mono);
      text-transform: uppercase;
      letter-spacing: 0.16em;
      font-size: 0.78rem;
      color: var(--accent);
      margin-bottom: 10px;
    }}
    .cover h1 {{
      font-family: var(--font-display);
      font-size: clamp(2rem, 4.2vw, 3rem);
      margin: 0 0 12px;
      line-height: 1.15;
    }}
    .cover-motto {{
      font-style: italic;
      font-size: 1.15rem;
      color: var(--subtext);
      max-width: 640px;
      margin: 0 auto 26px;
    }}
    .cover-stats {{
      display: inline-grid;
      grid-template-columns: repeat(4, minmax(110px, 1fr));
      gap: 14px;
      margin: 18px auto 16px;
      padding: 14px 20px;
      background: var(--soft-tint);
      border: 1px solid var(--border-soft);
      border-radius: var(--card-radius);
    }}
    .stat-num {{
      font-family: var(--font-display);
      font-size: 1.35rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .stat-lbl {{
      font-family: var(--font-mono);
      font-size: 0.74rem;
      color: var(--subtext);
      text-transform: uppercase;
      letter-spacing: 0.06em;
    }}
    .cover-meta {{
      font-size: 0.9rem;
      color: var(--subtext);
      margin-top: 16px;
    }}
    .chapter-divider {{
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 14px;
      margin: 34px 0 22px;
    }}
    .div-rule {{
      flex: 1;
      height: 1px;
      background: linear-gradient(to right, transparent, var(--line), transparent);
    }}
    .div-crest {{
      width: 34px;
      height: 34px;
      object-fit: contain;
    }}
    .div-ornament {{
      color: var(--accent);
      font-size: 1.3rem;
    }}
    .chapter-title {{
      font-family: var(--font-display);
      font-size: 1.65rem;
      margin: 0 0 18px;
      text-align: center;
      color: var(--text);
    }}
    .tree-frame {{
      background: var(--card);
      border: 1px solid var(--border-soft);
      border-radius: var(--card-radius);
      padding: 12px;
      overflow-x: auto;
      box-shadow: 0 4px 14px -6px var(--shadow);
    }}
    .tree-frame svg {{
      display: block;
      max-width: 100%;
      height: auto;
      margin: 0 auto;
    }}
    .cards-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax({card_min_px}px, 1fr));
      gap: 18px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border-soft);
      border-radius: var(--card-radius);
      padding: 18px 20px;
      box-shadow: 0 4px 12px -6px var(--shadow);
      break-inside: avoid;
    }}
    .person-card {{
      border-left: 4px solid var(--accent);
    }}
    .person-head {{
      display: flex;
      align-items: center;
      gap: 14px;
    }}
    .person-avatar, .person-monogram {{
      width: 56px;
      height: 56px;
      border-radius: 50%;
      border: 2px solid var(--accent);
      flex-shrink: 0;
      object-fit: cover;
    }}
    .person-monogram {{
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: var(--font-display);
      font-weight: 700;
      font-size: 1.1rem;
      background: var(--soft-tint);
    }}
    .person-title-wrap h3 {{
      margin: 0;
      font-family: var(--font-display);
      font-size: 1.18rem;
    }}
    .birth-name {{
      font-style: italic;
      font-size: 0.9rem;
      color: var(--subtext);
    }}
    .facts-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px 14px;
      margin-top: 4px;
      font-size: 0.88rem;
      color: var(--subtext);
    }}
    .person-notes {{
      margin: 12px 0 0;
      font-size: 0.95rem;
      white-space: pre-line;
    }}
    .partners-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}
    .partner-chip {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      text-decoration: none;
      color: var(--text);
    }}
    .partner-chip small {{
      display: block;
      font-size: 0.8rem;
      color: var(--subtext);
    }}
    .mini-avatar, .mini-monogram {{
      width: 36px;
      height: 36px;
      border-radius: 50%;
      border: 1.5px solid var(--accent);
      object-fit: cover;
      flex-shrink: 0;
    }}
    .mini-monogram {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-family: var(--font-display);
      font-size: 0.82rem;
      font-weight: 700;
      background: var(--soft-tint);
    }}
    .rel-symbol {{
      font-size: 1.25rem;
      color: var(--accent);
      padding: 0 4px;
    }}
    .meta-line {{
      margin-top: 8px;
      font-size: 0.86rem;
      color: var(--subtext);
    }}
    .verse-box {{
      margin: 10px 0 0;
      padding: 9px 14px;
      background: var(--soft-tint);
      border-left: 3px solid var(--accent);
      border-radius: 0 calc(var(--card-radius) * 0.5) calc(var(--card-radius) * 0.5) 0;
      font-style: italic;
      font-size: 0.94rem;
    }}
    .verse-sm {{ font-size: 0.88rem; padding: 6px 11px; }}
    .children-row {{
      margin-top: 10px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      font-size: 0.86rem;
    }}
    .row-label {{ font-weight: 600; color: var(--subtext); }}
    .child-pill {{
      display: inline-block;
      padding: 2px 9px;
      background: var(--header-bg);
      border: 1px solid var(--border-soft);
      border-radius: 999px;
      text-decoration: none;
      color: var(--text);
    }}
    .muted {{ color: var(--subtext); }}
    .events-list {{
      margin-top: 12px;
      padding-top: 10px;
      border-top: 1px dashed var(--border-soft);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .ev-head {{ font-weight: 600; font-size: 0.9rem; }}
    .ev-note {{ font-size: 0.88rem; color: var(--subtext); margin-top: 2px; }}
    .polaroid-grid {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 8px;
    }}
    .polaroid {{
      margin: 0;
      padding: 6px 6px 10px;
      background: #ffffff;
      color: #2b251c;
      border: 1px solid var(--border-soft);
      box-shadow: 0 3px 8px -3px var(--shadow);
      width: 132px;
      text-align: center;
    }}
    .polaroid img {{
      width: 100%;
      height: 92px;
      object-fit: cover;
      display: block;
    }}
    .polaroid figcaption {{
      margin-top: 5px;
      font-size: 0.72rem;
      color: #5c5144;
    }}
    .table-wrap {{
      background: var(--card);
      border: 1px solid var(--border-soft);
      border-radius: var(--card-radius);
      overflow-x: auto;
    }}
    .timeline-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.92rem;
    }}
    .timeline-table th, .timeline-table td {{
      padding: 9px 14px;
      text-align: left;
      border-bottom: 1px solid var(--border-soft);
    }}
    .timeline-table th {{
      background: var(--header-bg);
      font-family: var(--font-mono);
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
    }}
    .tl-date {{ font-family: var(--font-mono); white-space: nowrap; }}
    .kind-pill {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--soft-tint);
      color: var(--accent);
      font-size: 0.78rem;
      font-weight: 600;
    }}
    .book-footer {{
      text-align: center;
      margin-top: 38px;
      padding-top: 14px;
      border-top: 1px solid var(--border-soft);
      font-size: 0.82rem;
      color: var(--subtext);
    }}
    @media (max-width: 680px) {{
      .cards-grid {{ grid-template-columns: 1fr; }}
      .cover-stats {{ grid-template-columns: repeat(2, 1fr); }}
      .cover {{ padding: 42px 22px 34px; }}
      .cover-corner {{ width: 76px; height: 76px; }}
    }}
    @page {{
      size: {page_w_css} {page_h_css};
      margin: {page_margin_css};
    }}
    @media print {{
      .toolbar {{ display: none !important; }}
      .book-shell {{ margin: 0; padding: 0; max-width: none; }}
      .cover {{ box-shadow: none; min-height: {cover_min_h_css}; display: flex; flex-direction: column; justify-content: center; }}
      .card, .tree-frame, .table-wrap {{ box-shadow: none; }}
      .cards-grid {{ grid-template-columns: {print_grid_cols}; }}
    }}
  </style>
</head>
<body data-book-format="{html_escape(fmt_key)}">
  <div class="watermark-layer" aria-hidden="true"></div>
  <header class="toolbar">
    <nav>
      <a href="#deckblatt">Deckblatt</a>
      {"<a href='#stammbaum'>Stammbaum</a>" if inline_svg else ""}
      {"<a href='#familien'>Familien</a>" if family_cards else ""}
      <a href="#personen">Personen</a>
      {"<a href='#zeitleiste'>Zeitleiste</a>" if timeline_rows else ""}
    </nav>
    <button class="print-btn" type="button" onclick="window.print()">Drucken / PDF ({html_escape(fmt_short)})</button>
  </header>
  <main class="book-shell">
    <section class="cover" id="deckblatt">
      {cover_corners_html}
      {cover_medallion_html}
      <div class="cover-kicker">{html_escape(book_subtitle)}</div>
      <h1>{html_escape(book_title)}</h1>
      {motto_block}
      <div class="cover-stats">
        <div><div class="stat-num">{len(persons)}</div><div class="stat-lbl">Personen</div></div>
        <div><div class="stat-num">{len(families)}</div><div class="stat-lbl">Familien</div></div>
        <div><div class="stat-num">{html_escape(year_span)}</div><div class="stat-lbl">Zeitraum</div></div>
        <div><div class="stat-num">{len(timeline)}</div><div class="stat-lbl">Ereignisse</div></div>
      </div>
      <div class="cover-meta">Format: {html_escape(fmt_short)} · Orte: {html_escape(places_summary)} · Stand: {html_escape(today_str)}</div>
    </section>
    {tree_section_html}
    {families_section_html}
    {persons_section_html}
    {timeline_section_html}
    <footer class="book-footer">
      {html_escape(book_title)} · {html_escape(year_span)} · Stand {html_escape(today_str)}
    </footer>
  </main>
</body>
</html>
"""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_doc, encoding="utf-8")
    return out


# Kompaktes Alias & Re-Exporte für konsistente Buchformat-API
export_html = export_familienbuch_html
from .pdfexport import BOOK_FORMATS, DEFAULT_BOOK_FORMAT, get_book_format  # noqa: E402, F401
