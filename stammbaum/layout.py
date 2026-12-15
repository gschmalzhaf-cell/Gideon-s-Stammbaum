"""Layout-Engine: berechnet Positionen für Nachfahren-, Ahnen- und Sanduhrbaum.

Reine Logik (ohne GUI), vollständig testbar. Koordinaten sind die
Mittelpunkte der Personen-Boxen. Alle Verbindungen werden als saubere
orthogonale (rechtwinklige) Stammbaum-Linien erzeugt.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math

from .model import Family, FamilyTree, date_sort_key

BOX_W = 200.0
BOX_H = 72.0
H_GAP = 32.0             # horizontaler Abstand zwischen Zweigen/Geschwistern
COUPLE_GAP = 58.0        # großzügiger Abstand zwischen Partner-Boxen (für volle Daten)
V_GAP = 64.0             # vertikaler Abstand zwischen Generationen (Rand zu Rand)
MARGIN = 24.0

HORIZ_COUPLE_GAP = 36.0  # vertikaler Abstand zwischen Partner-Boxen im Horizontal-Layout
HORIZ_GEN_GAP = 84.0     # horizontaler Abstand zwischen Generationen im Horizontal-Layout
HORIZ_V_GAP = 28.0       # vertikaler Abstand zwischen Geschwister-Zweigen im Horizontal-Layout

RADIAL_RING_STEP = 236.0 # Mindest-Radiuszuwachs pro Ring (garantiert überlappungsfrei)
RADIAL_MIN_CHORD = 244.0 # Mindest-Sehnenabstand zwischen Nachbarboxen auf einem Ring

_CHILD_RELATION_LABELS = {
    "adopted": "adopt.",
    "foster": "Pflege",
    "step": "Stief",
}


@dataclass
class Node:
    x: float
    y: float
    person_id: str
    partner_id: str | None = None  # optionales Metadatum (Partner hat eigenen Node)
    page_ref: str = ""             # z. B. "→ S. 2" im Mehrseiten-Buchmodus


@dataclass
class Edge:
    x1: float
    y1: float
    x2: float
    y2: float
    kind: str = "line"       # "line" | "couple" | "child" | "twin"
    label: str = ""          # z. B. Hochzeitsdatum ("oo 12.06.1974"), "adopt." oder "Zwillinge"
    style: str = "solid"     # "solid" | "dashed" | "dotted" | "double"
    relation_type: str = ""  # "married"|"unmarried"|"partnership"|"divorced"|"separated"|"widowed"|"adopted"|"foster"|"step"|"twin"|""


@dataclass
class Layout:
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0

    def node_map(self) -> dict[str, Node]:
        return {n.person_id: n for n in self.nodes}


def _extract_year(date_text: str) -> str:
    for token in date_text.replace(".", " ").replace("-", " ").split():
        if len(token) == 4 and token.isdigit():
            return token
    return date_text.strip()


def _format_family_date(date_text: str) -> str:
    """Gibt das vollständige lesbare Datum zurück (z. B. '12.06.1974' oder '1974')."""
    text = (date_text or "").strip()
    if not text:
        return ""
    if len(text) <= 14:
        return text
    return _extract_year(text)


def _family_relation_type(fam: Family) -> str:
    rel = getattr(fam, "relation_type", "married") or "married"
    if rel == "married" and fam.divorce_date and not fam.marriage_date:
        return "divorced"
    return rel


def _relation_edge_style(rel: str) -> str:
    return {
        "married": "solid",
        "widowed": "solid",
        "unmarried": "dashed",
        "separated": "dashed",
        "divorced": "dotted",
        "partnership": "double",
    }.get(rel, "solid")


def _family_label(fam: Family) -> str:
    rel = _family_relation_type(fam)
    if rel == "divorced":
        dt = _format_family_date(fam.divorce_date)
        return f"o|o {dt}" if dt else "o|o"
    if rel == "separated":
        dt = _format_family_date(fam.divorce_date)
        return f"o/o {dt}" if dt else "o/o"
    if rel == "unmarried":
        dt = _format_family_date(fam.marriage_date)
        return f"♥ {dt}" if dt else "♥"
    if rel == "partnership":
        dt = _format_family_date(fam.marriage_date)
        return f"∞ {dt}" if dt else "∞"
    if rel == "widowed":
        dt = _format_family_date(fam.marriage_date)
        return f"† {dt}" if dt else "†"
    # married (Standard)
    if fam.marriage_date:
        dt = _format_family_date(fam.marriage_date)
        return f"oo {dt}" if dt else "oo"
    if fam.divorce_date:
        dt = _format_family_date(fam.divorce_date)
        return f"o|o {dt}" if dt else "o|o"
    return ""


def _twin_group_label(count: int) -> str:
    if count == 2:
        return "Zwillinge"
    if count == 3:
        return "Drillinge"
    return f"{count}-linge"


def _add_orthogonal_children_edges(
    layout: Layout,
    parent_x: float,
    parent_bottom_y: float,
    child_centers: list[tuple[float, float]],
    child_relations: list[str] | None = None,
    twin_index_groups: list[list[int]] | None = None,
    mid_y_override: float | None = None,
) -> None:
    """Verbindet Elternpunkt mit allen Kindern über eine saubere waagerechte Linie.

    Zwillings-/Mehrlingsgruppen werden über einen gemeinsamen Verzweigungspunkt
    mit umgekehrten V-Linien (Chevron, kind='twin') angebunden.
    """
    if not child_centers:
        return
    child_top_y = child_centers[0][1] - BOX_H / 2
    mid_y = (
        mid_y_override
        if mid_y_override is not None
        else parent_bottom_y + (child_top_y - parent_bottom_y) * 0.5
    )
    # Senkrecht von Eltern bis zur Verteilerlinie
    layout.edges.append(Edge(parent_x, parent_bottom_y, parent_x, mid_y, kind="child"))

    valid_twin_groups: list[list[int]] = []
    twin_members: set[int] = set()
    if twin_index_groups:
        n_children = len(child_centers)
        for grp in twin_index_groups:
            cleaned: list[int] = []
            for idx in grp:
                if 0 <= idx < n_children and idx not in twin_members and idx not in cleaned:
                    cleaned.append(idx)
            if len(cleaned) >= 2:
                valid_twin_groups.append(cleaned)
                twin_members.update(cleaned)

    bus_xs: list[float] = [
        cx for idx, (cx, _) in enumerate(child_centers) if idx not in twin_members
    ]
    twin_mids: list[float] = []
    for grp in valid_twin_groups:
        t_mid = sum(child_centers[i][0] for i in grp) / len(grp)
        twin_mids.append(t_mid)
        bus_xs.append(t_mid)

    left_x = min(min(bus_xs), parent_x)
    right_x = max(max(bus_xs), parent_x)
    if right_x - left_x > 0.5:
        layout.edges.append(Edge(left_x, mid_y, right_x, mid_y, kind="child"))

    # Normale Einzelkinder (senkrechte Verbindung)
    for idx, (cx, cy) in enumerate(child_centers):
        if idx in twin_members:
            continue
        crel = (
            child_relations[idx]
            if (child_relations and idx < len(child_relations))
            else "biological"
        )
        if crel and crel != "biological":
            layout.edges.append(
                Edge(
                    cx,
                    mid_y,
                    cx,
                    cy - BOX_H / 2,
                    kind="child",
                    label=_CHILD_RELATION_LABELS.get(crel, crel),
                    style="dashed",
                    relation_type=crel,
                )
            )
        else:
            layout.edges.append(Edge(cx, mid_y, cx, cy - BOX_H / 2, kind="child"))

    # Zwillings- / Mehrlingsgruppen (diagonale Chevron-Linien ab (twin_mid_x, mid_y))
    for grp, twin_mid_x in zip(valid_twin_groups, twin_mids):
        t_label = _twin_group_label(len(grp))
        for pos, idx in enumerate(grp):
            cx, cy = child_centers[idx]
            crel = (
                child_relations[idx]
                if (child_relations and idx < len(child_relations))
                else "biological"
            )
            is_non_bio = bool(crel and crel != "biological")
            layout.edges.append(
                Edge(
                    twin_mid_x,
                    mid_y,
                    cx,
                    cy - BOX_H / 2,
                    kind="twin",
                    label=t_label if pos == 0 else "",
                    style="dashed" if is_non_bio else "solid",
                    relation_type=crel if is_non_bio else "twin",
                )
            )


@dataclass
class _Unit:
    primary: str
    partners: list[tuple[str, Family]]
    children_by_fam: list[tuple[int, Family, list["_Unit"]]]
    width: float = BOX_W
    height: float = BOX_H


def _birth_sort_key(tree: FamilyTree, pid: str) -> tuple[int, str]:
    """Liefert (0, iso_date) für Personen mit lesbarem Geburtsdatum, sonst (1, '')."""
    p = tree.persons.get(pid)
    if p is None:
        return (1, "")
    dk = date_sort_key(p.birth_date)
    if dk:
        return (0, dk)
    return (1, "")


def _sorted_child_ids(tree: FamilyTree, fam: Family) -> list[str]:
    """Sortiert die Kinder einer Familie streng vom ältesten zum jüngsten.

    Nutzt `tree.sorted_child_ids(fam)` falls vorhanden, sonst direkt nach
    `date_sort_key(p.birth_date)` aufsteigend (Kinder ohne Datum zuletzt in
    ihrer ursprünglichen Reihenfolge). Zwillings-/Mehrlingsgruppen bleiben
    zusammenhängend und werden nach dem frühesten Geburtsdatum ihrer Gruppe
    einsortiert.
    """
    raw_ids = list(fam.child_ids)
    if len(raw_ids) < 2:
        return raw_ids

    sorter = getattr(tree, "sorted_child_ids", None)
    if callable(sorter):
        base_ids = list(sorter(fam))
    else:
        base_ids = raw_ids

    ordered_ids: list[str] = []
    seen_ids: set[str] = set()
    for cid in base_ids:
        if cid not in seen_ids:
            seen_ids.add(cid)
            ordered_ids.append(cid)

    if len(ordered_ids) < 2:
        return ordered_ids

    pos_map = {cid: idx for idx, cid in enumerate(ordered_ids)}

    # Zwillings-/Mehrlingsgruppen zusammenfassen
    raw_groups = getattr(fam, "twin_groups", None) or []
    pid_to_group: dict[str, list[str]] = {}
    assigned: set[str] = set()
    for raw in raw_groups:
        if not raw:
            continue
        members: list[str] = []
        seen_in_grp: set[str] = set()
        for cid in raw:
            if cid in pos_map and cid not in assigned and cid not in seen_in_grp:
                seen_in_grp.add(cid)
                members.append(cid)
        if len(members) >= 2:
            members.sort(key=lambda cid: (*_birth_sort_key(tree, cid), pos_map[cid]))
            for cid in members:
                pid_to_group[cid] = members
                assigned.add(cid)

    blocks: list[list[str]] = []
    emitted: set[str] = set()
    for cid in ordered_ids:
        if cid in emitted:
            continue
        grp = pid_to_group.get(cid)
        if grp:
            blocks.append(grp)
            emitted.update(grp)
        else:
            blocks.append([cid])
            emitted.add(cid)

    def _block_sort_key(block: list[str]) -> tuple[int, str, int]:
        earliest_date = min(_birth_sort_key(tree, cid) for cid in block)
        earliest_pos = min(pos_map[cid] for cid in block)
        return (earliest_date[0], earliest_date[1], earliest_pos)

    blocks.sort(key=_block_sort_key)
    return [cid for block in blocks for cid in block]


def _sort_roots_oldest_first(tree: FamilyTree, roots: list[str]) -> list[str]:
    """Ordnet mehrere Wurzelpersonen so, dass der älteste Stammvater/-mutter zuerst kommt."""
    if len(roots) < 2:
        return list(roots)

    def _root_key(item: tuple[int, str]) -> tuple[int, str, int]:
        orig_idx, pid = item
        candidates = [pid, *(sp.id for sp in tree.spouses(pid))]
        earliest = min(_birth_sort_key(tree, cid) for cid in candidates)
        return (earliest[0], earliest[1], orig_idx)

    return [pid for _, pid in sorted(enumerate(roots), key=_root_key)]


def _reorder_for_twins(
    c_units: list[_Unit], fam: Family
) -> tuple[list[_Unit], list[list[int]]]:
    """Sortiert Kinder so um, dass Zwillinge/Mehrlinge nebeneinander liegen."""
    raw_groups = getattr(fam, "twin_groups", None) or []
    if not raw_groups or len(c_units) < 2:
        return c_units, []

    unit_by_id = {cu.primary: cu for cu in c_units}
    order_pos = {cu.primary: i for i, cu in enumerate(c_units)}
    pid_to_group: dict[str, list[str]] = {}
    assigned: set[str] = set()
    for raw in raw_groups:
        if not raw:
            continue
        members = [
            pid for pid in raw
            if pid in unit_by_id and pid not in assigned
        ]
        # Duplikate innerhalb derselben Gruppe entfernen, Reihenfolge aus c_units erhalten
        seen_in_grp: set[str] = set()
        unique_members: list[str] = []
        for pid in members:
            if pid not in seen_in_grp:
                seen_in_grp.add(pid)
                unique_members.append(pid)
        unique_members.sort(key=lambda pid: order_pos[pid])
        if len(unique_members) >= 2:
            for pid in unique_members:
                pid_to_group[pid] = unique_members
                assigned.add(pid)

    if not pid_to_group:
        return c_units, []

    reordered: list[_Unit] = []
    emitted: set[str] = set()
    twin_index_groups: list[list[int]] = []
    for cu in c_units:
        if cu.primary in emitted:
            continue
        grp = pid_to_group.get(cu.primary)
        if grp:
            indices: list[int] = []
            for pid in grp:
                if pid not in emitted:
                    indices.append(len(reordered))
                    reordered.append(unit_by_id[pid])
                    emitted.add(pid)
            if len(indices) >= 2:
                twin_index_groups.append(indices)
        else:
            reordered.append(cu)
            emitted.add(cu.primary)
    return reordered, twin_index_groups


def _build_descendant_units(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    include_unclaimed: bool = True,
    h_gap: float = H_GAP,
    couple_gap: float = COUPLE_GAP,
) -> list[_Unit]:
    """Baut die hierarchische Einheiten-Struktur für Nachfahren-Layouts auf."""
    if not tree.persons:
        return []

    effective_roots = [r for r in (root_ids or []) if r in tree.persons]
    if not effective_roots:
        effective_roots = _sort_roots_oldest_first(tree, tree.top_roots())

    # Jede Person darf nur einmal als Haupt-Knoten im Baum platziert werden
    claimed: set[str] = set()

    def build_unit(pid: str) -> _Unit | None:
        if pid in claimed or pid not in tree.persons:
            return None
        claimed.add(pid)
        fams = tree.partner_families(pid)
        partners: list[tuple[str, Family]] = []
        fam_partner_idx: dict[str, int] = {}

        for fam in fams:
            others = [p for p in fam.partner_ids if p != pid and p in tree.persons]
            if others:
                for other in others:
                    if other not in claimed:
                        claimed.add(other)
                        fam_partner_idx[fam.id] = len(partners)
                        partners.append((other, fam))
                    else:
                        # Bereits als Partner gelistet? Index suchen
                        existing = next((i for i, (op, _) in enumerate(partners) if op == other), -1)
                        fam_partner_idx[fam.id] = existing
            else:
                fam_partner_idx[fam.id] = -1

        children_by_fam: list[tuple[int, Family, list[_Unit]]] = []
        for fam in fams:
            c_units: list[_Unit] = []
            for cid in _sorted_child_ids(tree, fam):
                cu = build_unit(cid)
                if cu is not None:
                    c_units.append(cu)
            if c_units:
                children_by_fam.append((fam_partner_idx.get(fam.id, -1), fam, c_units))

        # Bei >= 2 Partnern: Kinder nach visueller Partner-Reihenfolge ordnen
        # (partner_0 links/oben, Einzelkinder mittig, partner_1 rechts/unten, partner_2+ weiter außen)
        if len(partners) >= 2 and len(children_by_fam) > 1:
            def _fam_sort_key(item: tuple[int, Family, list[_Unit]]) -> int:
                p_idx = item[0]
                if p_idx == 0:
                    return 0
                if p_idx < 0:
                    return 1
                return p_idx + 1

            children_by_fam.sort(key=_fam_sort_key)

        unit = _Unit(primary=pid, partners=partners, children_by_fam=children_by_fam)
        num_boxes = 1 + len(partners)
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * couple_gap
        own_h = num_boxes * BOX_H + max(0, num_boxes - 1) * HORIZ_COUPLE_GAP
        all_children = [cu for _, _, c_list in children_by_fam for cu in c_list]
        if all_children:
            children_w = sum(cu.width for cu in all_children) + h_gap * (len(all_children) - 1)
            children_h = sum(cu.height for cu in all_children) + HORIZ_V_GAP * (len(all_children) - 1)
            unit.width = max(own_w, children_w)
            unit.height = max(own_h, children_h)
        else:
            unit.width = own_w
            unit.height = own_h
        return unit

    root_units: list[_Unit] = []
    for r in effective_roots:
        u = build_unit(r)
        if u is not None:
            root_units.append(u)

    if include_unclaimed:
        # Eventuell noch nicht erreichte Personen (z. B. neu hinzugefügte Einzelpersonen)
        for pid in tree.persons:
            if pid not in claimed:
                u = build_unit(pid)
                if u is not None:
                    root_units.append(u)

    return root_units


def _layout_descendants_core(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    include_unclaimed: bool = True,
    h_gap: float = H_GAP,
    couple_gap: float = COUPLE_GAP,
    v_gap: float = V_GAP,
) -> Layout:
    """Kern-Implementierung des Nachfahren-Layouts."""
    layout = Layout()
    root_units = _build_descendant_units(
        tree,
        root_ids,
        include_unclaimed=include_unclaimed,
        h_gap=h_gap,
        couple_gap=couple_gap,
    )
    if not root_units:
        return layout

    def place_unit(unit: _Unit, left_x: float, y: float) -> float:
        """Platziert Einheit in [left_x, left_x + unit.width] und liefert primary_x."""
        center_x = left_x + unit.width / 2
        n_partners = len(unit.partners)
        num_boxes = 1 + n_partners
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * couple_gap
        first_cx = center_x - own_w / 2 + BOX_W / 2

        all_children = [cu for _, _, c_list in unit.children_by_fam for cu in c_list]
        children_w = (
            sum(cu.width for cu in all_children) + h_gap * (len(all_children) - 1)
            if all_children
            else 0.0
        )
        children_left_x = center_x - children_w / 2

        # Bei >= 2 Partnern: Hauptperson möglichst nah an der Trennstelle zwischen
        # linker Familie (partner_0) und rechter Familie (partner_1+) ausrichten,
        # strikt innerhalb [left_x, left_x + unit.width] geklemmt (keine Überlappungen).
        if n_partners >= 2 and all_children:
            left_group_children = [
                cu for p_idx, _, c_list in unit.children_by_fam if p_idx == 0 for cu in c_list
            ]
            right_group_children = [
                cu for p_idx, _, c_list in unit.children_by_fam if p_idx != 0 for cu in c_list
            ]
            if left_group_children and right_group_children:
                left_block_w = sum(cu.width for cu in left_group_children) + h_gap * (
                    len(left_group_children) - 1
                )
                split_x = children_left_x + left_block_w + h_gap / 2
                ideal_first_cx = split_x - (BOX_W + couple_gap)
                min_first_cx = left_x + BOX_W / 2
                max_first_cx = left_x + unit.width - own_w + BOX_W / 2
                first_cx = max(min_first_cx, min(max_first_cx, ideal_first_cx))

        partner_xs: dict[int, float] = {}
        if n_partners == 0:
            primary_x = first_cx
            layout.nodes.append(Node(x=primary_x, y=y, person_id=unit.primary))
        elif n_partners == 1:
            primary_x = first_cx
            p0_x = first_cx + (BOX_W + couple_gap)
            partner_xs[0] = p0_x
            layout.nodes.append(Node(x=primary_x, y=y, person_id=unit.primary))
            partner_id, fam = unit.partners[0]
            layout.nodes.append(Node(x=p0_x, y=y, person_id=partner_id))
            rel = _family_relation_type(fam)
            layout.edges.append(
                Edge(
                    primary_x + BOX_W / 2,
                    y,
                    p0_x - BOX_W / 2,
                    y,
                    kind="couple",
                    label=_family_label(fam),
                    style=_relation_edge_style(rel),
                    relation_type=rel,
                )
            )
        else:
            # >= 2 Partner: [partner_0, primary, partner_1, partner_2, ...]
            p0_x = first_cx
            primary_x = first_cx + (BOX_W + couple_gap)
            partner_xs[0] = p0_x

            p0_id, fam0 = unit.partners[0]
            layout.nodes.append(Node(x=p0_x, y=y, person_id=p0_id))
            layout.nodes.append(Node(x=primary_x, y=y, person_id=unit.primary))

            rel0 = _family_relation_type(fam0)
            layout.edges.append(
                Edge(
                    p0_x + BOX_W / 2,
                    y,
                    primary_x - BOX_W / 2,
                    y,
                    kind="couple",
                    label=_family_label(fam0),
                    style=_relation_edge_style(rel0),
                    relation_type=rel0,
                )
            )

            for idx in range(1, n_partners):
                partner_id, fam = unit.partners[idx]
                px = first_cx + (idx + 1) * (BOX_W + couple_gap)
                partner_xs[idx] = px
                layout.nodes.append(Node(x=px, y=y, person_id=partner_id))
                rel = _family_relation_type(fam)
                style = _relation_edge_style(rel)
                lbl = _family_label(fam)
                if idx == 1:
                    layout.edges.append(
                        Edge(
                            primary_x + BOX_W / 2,
                            y,
                            px - BOX_W / 2,
                            y,
                            kind="couple",
                            label=lbl,
                            style=style,
                            relation_type=rel,
                        )
                    )
                else:
                    # 3.+ Partner: orthogonale Überkopf-Ehebrücke direkt von primary zu partner_k
                    bridge_y = y - BOX_H / 2 - 14.0 - (idx - 2) * 14.0
                    start_x = min(
                        primary_x + (idx - 2) * 12.0,
                        primary_x + BOX_W / 2 - 12.0,
                    )
                    layout.edges.append(
                        Edge(
                            start_x,
                            y - BOX_H / 2,
                            start_x,
                            bridge_y,
                            kind="couple",
                            style=style,
                            relation_type=rel,
                        )
                    )
                    layout.edges.append(
                        Edge(
                            start_x,
                            bridge_y,
                            px,
                            bridge_y,
                            kind="couple",
                            label=lbl,
                            style=style,
                            relation_type=rel,
                        )
                    )
                    layout.edges.append(
                        Edge(
                            px,
                            bridge_y,
                            px,
                            y - BOX_H / 2,
                            kind="couple",
                            style=style,
                            relation_type=rel,
                        )
                    )

        if all_children:
            cx = children_left_x
            child_y = y + BOX_H + v_gap
            n_fams = len(unit.children_by_fam)
            gap_top = y + BOX_H / 2
            for fam_pos, (p_idx, fam, c_list) in enumerate(unit.children_by_fam):
                ordered_c_list, twin_index_groups = _reorder_for_twins(c_list, fam)
                child_centers: list[tuple[float, float]] = []
                fam_crels = getattr(fam, "child_relations", {}) or {}
                c_rels: list[str] = []
                for cu in ordered_c_list:
                    child_cx = place_unit(cu, cx, child_y)
                    child_centers.append((child_cx, child_y))
                    c_rels.append(fam_crels.get(cu.primary, "biological"))
                    cx += cu.width + h_gap

                if p_idx in partner_xs:
                    if n_partners == 1:
                        anchor_x = (primary_x + partner_xs[0]) / 2
                        anchor_y = y
                    elif p_idx == 0:
                        anchor_x = (partner_xs[0] + primary_x) / 2
                        anchor_y = y
                    elif p_idx == 1:
                        anchor_x = (primary_x + partner_xs[1]) / 2
                        anchor_y = y
                    else:
                        # 3.+ Partner: Kinder hängen sauber unter diesem Partner
                        anchor_x = partner_xs[p_idx]
                        anchor_y = y + BOX_H / 2
                else:
                    anchor_x = primary_x
                    anchor_y = y + BOX_H / 2

                mid_y_override: float | None = None
                if n_fams > 1:
                    base_off = min(14.0, v_gap * 0.28)
                    span_off = min(22.0, v_gap * 0.44)
                    mid_y_override = gap_top + base_off + (span_off * fam_pos / (n_fams - 1))

                _add_orthogonal_children_edges(
                    layout,
                    anchor_x,
                    anchor_y,
                    child_centers,
                    c_rels,
                    twin_index_groups=twin_index_groups,
                    mid_y_override=mid_y_override,
                )

        return primary_x

    cur_x = MARGIN
    start_y = MARGIN + BOX_H / 2
    for u in root_units:
        place_unit(u, cur_x, start_y)
        cur_x += u.width + h_gap * 1.5

    _finalize_bounds(layout)
    return layout


def layout_descendants(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    *,
    h_gap: float = H_GAP,
    couple_gap: float = COUPLE_GAP,
    v_gap: float = V_GAP,
) -> Layout:
    """Nachfahrenbaum: Wurzeln oben, Kinder darunter (Paare nebeneinander)."""
    return _layout_descendants_core(
        tree,
        root_ids,
        include_unclaimed=True,
        h_gap=h_gap,
        couple_gap=couple_gap,
        v_gap=v_gap,
    )


def layout_ancestors(tree: FamilyTree, person_id: str, max_generations: int = 8) -> Layout:
    """Ahnenbaum: Startperson unten, Eltern darüber (Vater links, Mutter rechts)."""
    layout = Layout()
    if person_id not in tree.persons:
        return layout

    @dataclass
    class _AncNode:
        person_id: str
        parents: list["_AncNode"]
        width: float = BOX_W
        depth: int = 0

    def build_anc(pid: str, gen: int, path: frozenset[str]) -> _AncNode:
        if gen >= max_generations:
            return _AncNode(person_id=pid, parents=[], width=BOX_W, depth=gen)
        parents = [p for p in tree.parents(pid) if p.id not in path]
        father = next((p for p in parents if p.gender == "m"), None)
        mother = next((p for p in parents if p.gender == "f"), None)
        others = [p for p in parents if p is not father and p is not mother]
        ordered = [p for p in (father, mother, *others) if p is not None][:2]
        next_path = path | {pid}
        p_nodes = [build_anc(p.id, gen + 1, next_path) for p in ordered]
        if p_nodes:
            pw = sum(pn.width for pn in p_nodes) + H_GAP * (len(p_nodes) - 1)
            w = max(BOX_W, pw)
        else:
            w = BOX_W
        return _AncNode(person_id=pid, parents=p_nodes, width=w, depth=gen)

    root = build_anc(person_id, 0, frozenset())

    def max_depth(node: _AncNode) -> int:
        if not node.parents:
            return node.depth
        return max(max_depth(p) for p in node.parents)

    top_gen = max_depth(root)

    def _child_rel_for(child_pid: str) -> str:
        for fam in tree.parent_families(child_pid):
            crels = getattr(fam, "child_relations", {}) or {}
            if child_pid in crels and crels[child_pid] != "biological":
                return crels[child_pid]
        return "biological"

    def place_anc(node: _AncNode, left_x: float) -> tuple[float, float]:
        cx = left_x + node.width / 2
        # Höchste Generation (top_gen) liegt oben bei MARGIN + BOX_H/2
        y = MARGIN + BOX_H / 2 + (top_gen - node.depth) * (BOX_H + V_GAP)
        layout.nodes.append(Node(x=cx, y=y, person_id=node.person_id))

        if node.parents:
            pw = sum(pn.width for pn in node.parents) + H_GAP * (len(node.parents) - 1)
            px = cx - pw / 2
            parent_centers: list[tuple[float, float]] = []
            for pn in node.parents:
                pcx, pcy = place_anc(pn, px)
                parent_centers.append((pcx, pcy))
                px += pn.width + H_GAP

            # Orthogonale Verbindung nach oben zu den Eltern
            child_top = y - BOX_H / 2
            parent_bottom = parent_centers[0][1] + BOX_H / 2
            mid_y = parent_bottom + (child_top - parent_bottom) * 0.5
            crel = _child_rel_for(node.person_id)
            if crel != "biological":
                layout.edges.append(
                    Edge(
                        cx,
                        child_top,
                        cx,
                        mid_y,
                        kind="child",
                        label=_CHILD_RELATION_LABELS.get(crel, crel),
                        style="dashed",
                        relation_type=crel,
                    )
                )
            else:
                layout.edges.append(Edge(cx, child_top, cx, mid_y, kind="child"))
            xs = [pcx for pcx, _ in parent_centers]
            left_e = min(min(xs), cx)
            right_e = max(max(xs), cx)
            if right_e - left_e > 0.5:
                layout.edges.append(Edge(left_e, mid_y, right_e, mid_y, kind="child"))
            for pcx, pcy in parent_centers:
                layout.edges.append(Edge(pcx, mid_y, pcx, pcy + BOX_H / 2, kind="child"))
        return cx, y

    place_anc(root, MARGIN)
    _finalize_bounds(layout)
    return layout


def layout_hourglass(
    tree: FamilyTree,
    focus_id: str,
    max_ancestor_generations: int = 6,
) -> Layout:
    """Sanduhr-Layout: Fokusperson (mit Partnern) in der Mitte, Ahnen oben, Nachfahren unten."""
    combined = Layout()
    if focus_id not in tree.persons:
        return combined

    # Untere Hälfte: Fokusperson + Partner in der obersten Zeile, Nachfahren darunter
    desc_layout = _layout_descendants_core(tree, [focus_id], include_unclaimed=False)
    # Obere Hälfte: Fokusperson in der untersten Zeile, Ahnen darüber
    anc_layout = layout_ancestors(tree, focus_id, max_generations=max_ancestor_generations)

    desc_map = desc_layout.node_map()
    anc_map = anc_layout.node_map()
    desc_focus = desc_map.get(focus_id)
    anc_focus = anc_map.get(focus_id)

    if desc_focus is None:
        return anc_layout

    # Alle Knoten und Kanten der unteren Hälfte übernehmen
    combined.nodes.extend(desc_layout.nodes)
    combined.edges.extend(desc_layout.edges)
    desc_ids = set(desc_map.keys())

    if anc_focus is not None:
        dx = desc_focus.x - anc_focus.x
        dy = desc_focus.y - anc_focus.y
        for n in anc_layout.nodes:
            # Fokusperson selbst (und eventuelle Duplikate aus der unteren Hälfte) auslassen
            if n.person_id == focus_id and abs(n.y - anc_focus.y) < 1.0:
                continue
            if n.person_id in desc_ids:
                continue
            combined.nodes.append(
                Node(x=n.x + dx, y=n.y + dy, person_id=n.person_id, partner_id=n.partner_id)
            )
        for e in anc_layout.edges:
            combined.edges.append(
                Edge(
                    x1=e.x1 + dx,
                    y1=e.y1 + dy,
                    x2=e.x2 + dx,
                    y2=e.y2 + dy,
                    kind=e.kind,
                    label=e.label,
                    style=e.style,
                    relation_type=e.relation_type,
                )
            )

    _finalize_bounds(combined)
    return combined


def layout_tree_up(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    *,
    h_gap: float = H_GAP,
    couple_gap: float = COUPLE_GAP,
    v_gap: float = V_GAP,
) -> Layout:
    """Lebensbaum-Layout: älteste Vorfahren unten (Wurzeln), Nachfahren wachsen nach oben."""
    layout = _layout_descendants_core(
        tree,
        root_ids,
        include_unclaimed=True,
        h_gap=h_gap,
        couple_gap=couple_gap,
        v_gap=v_gap,
    )
    if not layout.nodes:
        return layout

    max_y = max(n.y for n in layout.nodes) + BOX_H / 2
    if layout.edges:
        max_y = max(max_y, max(max(e.y1, e.y2) for e in layout.edges))

    for n in layout.nodes:
        n.y = max_y - n.y
    for e in layout.edges:
        e.y1 = max_y - e.y1
        e.y2 = max_y - e.y2

    _finalize_bounds(layout)
    return layout


def _add_horizontal_children_edges(
    layout: Layout,
    parent_x: float,
    parent_y: float,
    child_centers: list[tuple[float, float]],
    child_relations: list[str] | None = None,
    twin_index_groups: list[list[int]] | None = None,
    mid_x_override: float | None = None,
) -> None:
    """Verbindet Elternpunkt links mit Kindern rechts über eine senkrechte Verteilerlinie.

    Zwillings-/Mehrlingsgruppen werden über einen gemeinsamen Verzweigungspunkt
    mit vertikalem Chevron ⟨ (kind='twin') angebunden.
    """
    if not child_centers:
        return
    child_left_x = child_centers[0][0] - BOX_W / 2
    mid_x = (
        mid_x_override
        if mid_x_override is not None
        else parent_x + (child_left_x - parent_x) * 0.5
    )
    # Waagerecht von Eltern bis zur senkrechten Verteilerlinie
    layout.edges.append(Edge(parent_x, parent_y, mid_x, parent_y, kind="child"))

    valid_twin_groups: list[list[int]] = []
    twin_members: set[int] = set()
    if twin_index_groups:
        n_children = len(child_centers)
        for grp in twin_index_groups:
            cleaned: list[int] = []
            for idx in grp:
                if 0 <= idx < n_children and idx not in twin_members and idx not in cleaned:
                    cleaned.append(idx)
            if len(cleaned) >= 2:
                valid_twin_groups.append(cleaned)
                twin_members.update(cleaned)

    bus_ys: list[float] = [
        cy for idx, (_, cy) in enumerate(child_centers) if idx not in twin_members
    ]
    twin_mids: list[float] = []
    for grp in valid_twin_groups:
        t_mid = sum(child_centers[i][1] for i in grp) / len(grp)
        twin_mids.append(t_mid)
        bus_ys.append(t_mid)

    top_y = min(min(bus_ys), parent_y)
    bottom_y = max(max(bus_ys), parent_y)
    if bottom_y - top_y > 0.5:
        layout.edges.append(Edge(mid_x, top_y, mid_x, bottom_y, kind="child"))

    # Normale Einzelkinder (waagerechte Verbindung)
    for idx, (cx, cy) in enumerate(child_centers):
        if idx in twin_members:
            continue
        crel = (
            child_relations[idx]
            if (child_relations and idx < len(child_relations))
            else "biological"
        )
        if crel and crel != "biological":
            layout.edges.append(
                Edge(
                    mid_x,
                    cy,
                    cx - BOX_W / 2,
                    cy,
                    kind="child",
                    label=_CHILD_RELATION_LABELS.get(crel, crel),
                    style="dashed",
                    relation_type=crel,
                )
            )
        else:
            layout.edges.append(Edge(mid_x, cy, cx - BOX_W / 2, cy, kind="child"))

    # Zwillings- / Mehrlingsgruppen (vertikales Chevron ⟨ ab (mid_x, twin_mid_y))
    for grp, twin_mid_y in zip(valid_twin_groups, twin_mids):
        t_label = _twin_group_label(len(grp))
        for pos, idx in enumerate(grp):
            cx, cy = child_centers[idx]
            crel = (
                child_relations[idx]
                if (child_relations and idx < len(child_relations))
                else "biological"
            )
            is_non_bio = bool(crel and crel != "biological")
            layout.edges.append(
                Edge(
                    mid_x,
                    twin_mid_y,
                    cx - BOX_W / 2,
                    cy,
                    kind="twin",
                    label=t_label if pos == 0 else "",
                    style="dashed" if is_non_bio else "solid",
                    relation_type=crel if is_non_bio else "twin",
                )
            )


def layout_horizontal(tree: FamilyTree, root_ids: list[str] | None = None) -> Layout:
    """Horizontales Links-nach-Rechts-Layout: Generationen fließen von links nach rechts.

    Ideal für große Familien im Hochformat (z. B. A4-Portrait): Paare stehen
    untereinander, Geschwister/Zweige stapeln sich vertikal, Kinder verzweigen nach rechts.
    """
    layout = Layout()
    root_units = _build_descendant_units(tree, root_ids, include_unclaimed=True)
    if not root_units:
        return layout

    def place_unit_horiz(unit: _Unit, x: float, top_y: float) -> float:
        """Platziert Einheit in [top_y, top_y + unit.height] bei Spalte x, liefert primary_y."""
        center_y = top_y + unit.height / 2
        n_partners = len(unit.partners)
        num_boxes = 1 + n_partners
        own_h = num_boxes * BOX_H + max(0, num_boxes - 1) * HORIZ_COUPLE_GAP
        first_cy = center_y - own_h / 2 + BOX_H / 2

        all_children = [cu for _, _, c_list in unit.children_by_fam for cu in c_list]
        children_h = (
            sum(cu.height for cu in all_children) + HORIZ_V_GAP * (len(all_children) - 1)
            if all_children
            else 0.0
        )
        children_top_y = center_y - children_h / 2

        if n_partners >= 2 and all_children:
            top_group_children = [
                cu for p_idx, _, c_list in unit.children_by_fam if p_idx == 0 for cu in c_list
            ]
            bottom_group_children = [
                cu for p_idx, _, c_list in unit.children_by_fam if p_idx != 0 for cu in c_list
            ]
            if top_group_children and bottom_group_children:
                top_block_h = sum(cu.height for cu in top_group_children) + HORIZ_V_GAP * (
                    len(top_group_children) - 1
                )
                split_y = children_top_y + top_block_h + HORIZ_V_GAP / 2
                ideal_first_cy = split_y - (BOX_H + HORIZ_COUPLE_GAP)
                min_first_cy = top_y + BOX_H / 2
                max_first_cy = top_y + unit.height - own_h + BOX_H / 2
                first_cy = max(min_first_cy, min(max_first_cy, ideal_first_cy))

        partner_ys: dict[int, float] = {}
        if n_partners == 0:
            primary_y = first_cy
            layout.nodes.append(Node(x=x, y=primary_y, person_id=unit.primary))
        elif n_partners == 1:
            primary_y = first_cy
            p0_y = first_cy + (BOX_H + HORIZ_COUPLE_GAP)
            partner_ys[0] = p0_y
            layout.nodes.append(Node(x=x, y=primary_y, person_id=unit.primary))
            partner_id, fam = unit.partners[0]
            layout.nodes.append(Node(x=x, y=p0_y, person_id=partner_id))
            rel = _family_relation_type(fam)
            layout.edges.append(
                Edge(
                    x,
                    primary_y + BOX_H / 2,
                    x,
                    p0_y - BOX_H / 2,
                    kind="couple",
                    label=_family_label(fam),
                    style=_relation_edge_style(rel),
                    relation_type=rel,
                )
            )
        else:
            # >= 2 Partner: [partner_0, primary, partner_1, partner_2, ...] vertikal gestapelt
            p0_y = first_cy
            primary_y = first_cy + (BOX_H + HORIZ_COUPLE_GAP)
            partner_ys[0] = p0_y

            p0_id, fam0 = unit.partners[0]
            layout.nodes.append(Node(x=x, y=p0_y, person_id=p0_id))
            layout.nodes.append(Node(x=x, y=primary_y, person_id=unit.primary))

            rel0 = _family_relation_type(fam0)
            layout.edges.append(
                Edge(
                    x,
                    p0_y + BOX_H / 2,
                    x,
                    primary_y - BOX_H / 2,
                    kind="couple",
                    label=_family_label(fam0),
                    style=_relation_edge_style(rel0),
                    relation_type=rel0,
                )
            )

            for idx in range(1, n_partners):
                partner_id, fam = unit.partners[idx]
                py = first_cy + (idx + 1) * (BOX_H + HORIZ_COUPLE_GAP)
                partner_ys[idx] = py
                layout.nodes.append(Node(x=x, y=py, person_id=partner_id))
                rel = _family_relation_type(fam)
                style = _relation_edge_style(rel)
                lbl = _family_label(fam)
                if idx == 1:
                    layout.edges.append(
                        Edge(
                            x,
                            primary_y + BOX_H / 2,
                            x,
                            py - BOX_H / 2,
                            kind="couple",
                            label=lbl,
                            style=style,
                            relation_type=rel,
                        )
                    )
                else:
                    # 3.+ Partner: orthogonale Seitenbrücke links an den Boxen vorbei
                    bridge_x = x - BOX_W / 2 - 14.0 - (idx - 2) * 14.0
                    start_y = min(
                        primary_y + (idx - 2) * 10.0,
                        primary_y + BOX_H / 2 - 10.0,
                    )
                    layout.edges.append(
                        Edge(
                            x - BOX_W / 2,
                            start_y,
                            bridge_x,
                            start_y,
                            kind="couple",
                            style=style,
                            relation_type=rel,
                        )
                    )
                    layout.edges.append(
                        Edge(
                            bridge_x,
                            start_y,
                            bridge_x,
                            py,
                            kind="couple",
                            label=lbl,
                            style=style,
                            relation_type=rel,
                        )
                    )
                    layout.edges.append(
                        Edge(
                            bridge_x,
                            py,
                            x - BOX_W / 2,
                            py,
                            kind="couple",
                            style=style,
                            relation_type=rel,
                        )
                    )

        if all_children:
            cy = children_top_y
            child_x = x + BOX_W + HORIZ_GEN_GAP
            n_fams = len(unit.children_by_fam)
            gap_left = x + BOX_W / 2
            for fam_pos, (p_idx, fam, c_list) in enumerate(unit.children_by_fam):
                ordered_c_list, twin_index_groups = _reorder_for_twins(c_list, fam)
                child_centers: list[tuple[float, float]] = []
                fam_crels = getattr(fam, "child_relations", {}) or {}
                c_rels: list[str] = []
                for cu in ordered_c_list:
                    child_cy = place_unit_horiz(cu, child_x, cy)
                    child_centers.append((child_x, child_cy))
                    c_rels.append(fam_crels.get(cu.primary, "biological"))
                    cy += cu.height + HORIZ_V_GAP

                if p_idx in partner_ys:
                    if n_partners == 1:
                        anchor_y = (primary_y + partner_ys[0]) / 2
                        anchor_x = x
                    elif p_idx == 0:
                        anchor_y = (partner_ys[0] + primary_y) / 2
                        anchor_x = x
                    elif p_idx == 1:
                        anchor_y = (primary_y + partner_ys[1]) / 2
                        anchor_x = x
                    else:
                        anchor_y = partner_ys[p_idx]
                        anchor_x = x + BOX_W / 2
                else:
                    anchor_y = primary_y
                    anchor_x = x + BOX_W / 2

                mid_x_override: float | None = None
                if n_fams > 1:
                    mid_x_override = gap_left + 16.0 + (28.0 * fam_pos / (n_fams - 1))
                else:
                    mid_x_override = gap_left + HORIZ_GEN_GAP * 0.5

                _add_horizontal_children_edges(
                    layout,
                    anchor_x,
                    anchor_y,
                    child_centers,
                    c_rels,
                    twin_index_groups=twin_index_groups,
                    mid_x_override=mid_x_override,
                )

        return primary_y

    cur_y = MARGIN
    start_x = MARGIN + BOX_W / 2
    for u in root_units:
        place_unit_horiz(u, start_x, cur_y)
        cur_y += u.height + HORIZ_V_GAP * 1.5

    _finalize_bounds(layout)
    return layout


def _box_border_point(cx: float, cy: float, tx: float, ty: float) -> tuple[float, float]:
    """Berechnet den Schnittpunkt des Strahls (cx, cy) -> (tx, ty) mit dem Box-Rand."""
    dx = tx - cx
    dy = ty - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy
    hw = BOX_W / 2
    hh = BOX_H / 2
    scale_x = hw / abs(dx) if abs(dx) > 1e-6 else float("inf")
    scale_y = hh / abs(dy) if abs(dy) > 1e-6 else float("inf")
    t = min(scale_x, scale_y, 1.0)
    return cx + dx * t, cy + dy * t


def _layout_radial_cluster(root_unit: _Unit) -> Layout:
    """Erzeugt ein kreisförmiges/fächerförmiges Radial-Layout für eine Wurzel-Einheit."""
    layout = Layout()

    # 1) Gewichte (Blatt-/Box-Bedarf) pro Teilbaum bestimmen
    weights: dict[int, int] = {}

    def compute_weight(u: _Unit) -> int:
        k = 1 + len(u.partners)
        all_c = [cu for _, _, c_list in u.children_by_fam for cu in c_list]
        if not all_c:
            w = k
        else:
            w = max(k, sum(compute_weight(cu) for cu in all_c))
        weights[id(u)] = w
        return w

    compute_weight(root_unit)

    # 2) Tiefen- und Winkel-Sektoren (Wedges) zuweisen
    # depth 0 = Wurzel im Zentrum; depth >= 1 = konzentrische Ringe
    unit_info: dict[int, tuple[int, float, float, _Unit]] = {}
    depth_units: dict[int, list[_Unit]] = {}

    def assign_wedges(u: _Unit, depth: int, a_start: float, a_end: float) -> None:
        unit_info[id(u)] = (depth, a_start, a_end, u)
        depth_units.setdefault(depth, []).append(u)
        # Kinder nach Familien + Zwillings-Reihenfolge einsammeln
        ordered_children: list[_Unit] = []
        for _, fam, c_list in u.children_by_fam:
            ordered_c, _ = _reorder_for_twins(c_list, fam)
            ordered_children.extend(ordered_c)
        if not ordered_children:
            return
        total_cw = sum(weights[id(c)] for c in ordered_children)
        cur_a = a_start
        span = a_end - a_start
        for c in ordered_children:
            c_span = span * (weights[id(c)] / total_cw)
            assign_wedges(c, depth + 1, cur_a, cur_a + c_span)
            cur_a += c_span

    # Startwinkel -pi/2 (oben), voller Kreis 2*pi
    assign_wedges(root_unit, 0, -math.pi / 2, 3 * math.pi / 2)

    # 3) Wurzel-Einheit (depth 0) horizontal um (0, 0) platzieren
    positions: dict[str, tuple[float, float]] = {}
    unit_partner_pos: dict[int, dict[int, tuple[float, float]]] = {}

    n_root_p = len(root_unit.partners)
    n_root_boxes = 1 + n_root_p
    root_own_w = n_root_boxes * BOX_W + max(0, n_root_boxes - 1) * COUPLE_GAP
    root_first_cx = -root_own_w / 2 + BOX_W / 2
    root_p_pos: dict[int, tuple[float, float]] = {}

    if n_root_p == 0:
        positions[root_unit.primary] = (0.0, 0.0)
        layout.nodes.append(Node(x=0.0, y=0.0, person_id=root_unit.primary))
    elif n_root_p == 1:
        px0 = root_first_cx
        px1 = root_first_cx + (BOX_W + COUPLE_GAP)
        positions[root_unit.primary] = (px0, 0.0)
        p0_id, fam0 = root_unit.partners[0]
        positions[p0_id] = (px1, 0.0)
        root_p_pos[0] = (px1, 0.0)
        layout.nodes.append(Node(x=px0, y=0.0, person_id=root_unit.primary))
        layout.nodes.append(Node(x=px1, y=0.0, person_id=p0_id))
        rel0 = _family_relation_type(fam0)
        layout.edges.append(
            Edge(
                px0 + BOX_W / 2,
                0.0,
                px1 - BOX_W / 2,
                0.0,
                kind="couple",
                label=_family_label(fam0),
                style=_relation_edge_style(rel0),
                relation_type=rel0,
            )
        )
    else:
        p0_x = root_first_cx
        prim_x = root_first_cx + (BOX_W + COUPLE_GAP)
        p0_id, fam0 = root_unit.partners[0]
        positions[p0_id] = (p0_x, 0.0)
        positions[root_unit.primary] = (prim_x, 0.0)
        root_p_pos[0] = (p0_x, 0.0)
        layout.nodes.append(Node(x=p0_x, y=0.0, person_id=p0_id))
        layout.nodes.append(Node(x=prim_x, y=0.0, person_id=root_unit.primary))
        rel0 = _family_relation_type(fam0)
        layout.edges.append(
            Edge(
                p0_x + BOX_W / 2,
                0.0,
                prim_x - BOX_W / 2,
                0.0,
                kind="couple",
                label=_family_label(fam0),
                style=_relation_edge_style(rel0),
                relation_type=rel0,
            )
        )
        for idx in range(1, n_root_p):
            pid_p, fam = root_unit.partners[idx]
            px = root_first_cx + (idx + 1) * (BOX_W + COUPLE_GAP)
            positions[pid_p] = (px, 0.0)
            root_p_pos[idx] = (px, 0.0)
            layout.nodes.append(Node(x=px, y=0.0, person_id=pid_p))
            rel = _family_relation_type(fam)
            style = _relation_edge_style(rel)
            lbl = _family_label(fam)
            if idx == 1:
                layout.edges.append(
                    Edge(
                        prim_x + BOX_W / 2,
                        0.0,
                        px - BOX_W / 2,
                        0.0,
                        kind="couple",
                        label=lbl,
                        style=style,
                        relation_type=rel,
                    )
                )
            else:
                bx1, by1 = _box_border_point(prim_x, 0.0, px, -BOX_H / 2 - 14.0)
                bx2, by2 = _box_border_point(px, 0.0, prim_x, -BOX_H / 2 - 14.0)
                layout.edges.append(
                    Edge(bx1, by1, bx2, by2, kind="couple", label=lbl, style=style, relation_type=rel)
                )
    unit_partner_pos[id(root_unit)] = root_p_pos

    # Maximaler Abstand der Wurzel-Box-Mittelpunkte vom Zentrum (0, 0)
    root_max_r = max((math.hypot(x, y) for x, y in positions.values()), default=0.0)

    # 4) Konzentrische Ringe (depth >= 1) berechnen — garantiert überlappungsfrei
    max_depth = max(depth_units.keys(), default=0)
    ring_radii: dict[int, float] = {0: root_max_r}

    for depth in range(1, max_depth + 1):
        units_at_d = depth_units.get(depth, [])
        if not units_at_d:
            continue
        total_boxes = sum(1 + len(u.partners) for u in units_at_d)
        r_est = max(
            ring_radii[depth - 1] + RADIAL_RING_STEP,
            (total_boxes * RADIAL_MIN_CHORD) / (2.0 * math.pi),
        )

        # Winkel für alle Boxen dieses Rings innerhalb ihres jeweiligen Wedges berechnen
        ring_box_angles: list[tuple[float, str]] = []
        unit_box_order: dict[int, list[tuple[float, str, int | None, Family | None]]] = {}
        desired_step = (
            2.0 * math.asin(min(0.95, RADIAL_MIN_CHORD / (2.0 * r_est)))
            if r_est > 1.0
            else 0.5
        )

        for u in units_at_d:
            _, a_start, a_end, _ = unit_info[id(u)]
            span = a_end - a_start
            a_mid = (a_start + a_end) / 2.0
            k = 1 + len(u.partners)
            if k == 1:
                ordered_slots: list[tuple[str, int | None, Family | None]] = [
                    (u.primary, None, None)
                ]
            elif k == 2:
                p0_id, fam0 = u.partners[0]
                ordered_slots = [(u.primary, None, None), (p0_id, 0, fam0)]
            else:
                p0_id, fam0 = u.partners[0]
                ordered_slots = [(p0_id, 0, fam0), (u.primary, None, None)]
                for idx in range(1, len(u.partners)):
                    pid_p, fam = u.partners[idx]
                    ordered_slots.append((pid_p, idx, fam))

            step = min(span / k, max(span / max(weights[id(u)], 1), desired_step))
            entries: list[tuple[float, str, int | None, Family | None]] = []
            for i, (pid_s, p_idx, fam_s) in enumerate(ordered_slots):
                ang = a_mid + (i - (k - 1) / 2.0) * step
                entries.append((ang, pid_s, p_idx, fam_s))
                ring_box_angles.append((ang, pid_s))
            unit_box_order[id(u)] = entries

        # Minimalen Winkelabstand auf dem gesamten Ring prüfen & Radius ggf. anpassen
        if len(ring_box_angles) >= 2:
            sorted_angs = sorted(a % (2.0 * math.pi) for a, _ in ring_box_angles)
            min_dtheta = min(
                (
                    sorted_angs[(i + 1) % len(sorted_angs)] - sorted_angs[i]
                    + (2.0 * math.pi if i + 1 == len(sorted_angs) else 0.0)
                )
                for i in range(len(sorted_angs))
            )
            if min_dtheta > 1e-6:
                sin_half = math.sin(min(min_dtheta, math.pi) / 2.0)
                if sin_half > 1e-6:
                    r_needed = RADIAL_MIN_CHORD / (2.0 * sin_half)
                    r_est = max(r_est, r_needed)

        ring_radii[depth] = r_est

        # Boxen und Paar-Kanten für diesen Ring erzeugen
        for u in units_at_d:
            entries = unit_box_order[id(u)]
            p_pos_map: dict[int, tuple[float, float]] = {}
            for ang, pid_s, p_idx, _ in entries:
                nx = r_est * math.cos(ang)
                ny = r_est * math.sin(ang)
                positions[pid_s] = (nx, ny)
                layout.nodes.append(Node(x=nx, y=ny, person_id=pid_s))
                if p_idx is not None:
                    p_pos_map[p_idx] = (nx, ny)
            unit_partner_pos[id(u)] = p_pos_map

            # Paar-Kanten zwischen primary und Partnern
            prim_x, prim_y = positions[u.primary]
            for idx, (pid_p, fam) in enumerate(u.partners):
                px, py = positions[pid_p]
                rel = _family_relation_type(fam)
                sx, sy = _box_border_point(prim_x, prim_y, px, py)
                ex, ey = _box_border_point(px, py, prim_x, prim_y)
                layout.edges.append(
                    Edge(
                        sx,
                        sy,
                        ex,
                        ey,
                        kind="couple",
                        label=_family_label(fam),
                        style=_relation_edge_style(rel),
                        relation_type=rel,
                    )
                )

    # 5) Radiale Eltern -> Kind-Kanten (inkl. Zwillings-Chevrons) erzeugen
    def emit_child_edges(u: _Unit) -> None:
        prim_x, prim_y = positions[u.primary]
        p_pos_map = unit_partner_pos.get(id(u), {})
        for p_idx, fam, c_list in u.children_by_fam:
            ordered_c, twin_index_groups = _reorder_for_twins(c_list, fam)
            fam_crels = getattr(fam, "child_relations", {}) or {}
            if p_idx in p_pos_map:
                px, py = p_pos_map[p_idx]
                anchor_x = (prim_x + px) / 2.0
                anchor_y = (prim_y + py) / 2.0
                anchor_is_box = False
            else:
                anchor_x, anchor_y = prim_x, prim_y
                anchor_is_box = True

            twin_members: set[int] = set()
            valid_twins: list[list[int]] = []
            for grp in twin_index_groups:
                cleaned = [i for i in grp if 0 <= i < len(ordered_c) and i not in twin_members]
                if len(cleaned) >= 2:
                    valid_twins.append(cleaned)
                    twin_members.update(cleaned)

            for idx, cu in enumerate(ordered_c):
                if idx in twin_members:
                    continue
                cx, cy = positions[cu.primary]
                sx, sy = (
                    _box_border_point(anchor_x, anchor_y, cx, cy)
                    if anchor_is_box
                    else (anchor_x, anchor_y)
                )
                ex, ey = _box_border_point(cx, cy, sx, sy)
                crel = fam_crels.get(cu.primary, "biological")
                if crel and crel != "biological":
                    layout.edges.append(
                        Edge(
                            sx,
                            sy,
                            ex,
                            ey,
                            kind="child",
                            label=_CHILD_RELATION_LABELS.get(crel, crel),
                            style="dashed",
                            relation_type=crel,
                        )
                    )
                else:
                    layout.edges.append(Edge(sx, sy, ex, ey, kind="child"))

            for grp in valid_twins:
                avg_x = sum(positions[ordered_c[i].primary][0] for i in grp) / len(grp)
                avg_y = sum(positions[ordered_c[i].primary][1] for i in grp) / len(grp)
                sx, sy = (
                    _box_border_point(anchor_x, anchor_y, avg_x, avg_y)
                    if anchor_is_box
                    else (anchor_x, anchor_y)
                )
                apex_x = sx + (avg_x - sx) * 0.55
                apex_y = sy + (avg_y - sy) * 0.55
                layout.edges.append(Edge(sx, sy, apex_x, apex_y, kind="child"))
                t_label = _twin_group_label(len(grp))
                for pos, idx in enumerate(grp):
                    cu = ordered_c[idx]
                    cx, cy = positions[cu.primary]
                    ex, ey = _box_border_point(cx, cy, apex_x, apex_y)
                    crel = fam_crels.get(cu.primary, "biological")
                    is_non_bio = bool(crel and crel != "biological")
                    layout.edges.append(
                        Edge(
                            apex_x,
                            apex_y,
                            ex,
                            ey,
                            kind="twin",
                            label=t_label if pos == 0 else "",
                            style="dashed" if is_non_bio else "solid",
                            relation_type=crel if is_non_bio else "twin",
                        )
                    )

            for cu in ordered_c:
                emit_child_edges(cu)

    emit_child_edges(root_unit)
    _finalize_bounds(layout)
    return layout


def layout_radial(tree: FamilyTree, root_ids: list[str] | None = None) -> Layout:
    """Verspieltes Fächer-/Kreis-Layout: Wurzel im Zentrum, Generationen auf Ringen."""
    root_units = _build_descendant_units(tree, root_ids, include_unclaimed=True)
    if not root_units:
        return Layout()

    if len(root_units) == 1:
        return _layout_radial_cluster(root_units[0])

    # Mehrere getrennte Wurzel-Cluster sauber nebeneinander anordnen
    combined = Layout()
    offset_x = 0.0
    for ru in root_units:
        sub = _layout_radial_cluster(ru)
        for n in sub.nodes:
            combined.nodes.append(
                Node(
                    x=n.x + offset_x,
                    y=n.y,
                    person_id=n.person_id,
                    partner_id=n.partner_id,
                    page_ref=n.page_ref,
                )
            )
        for e in sub.edges:
            combined.edges.append(
                Edge(
                    x1=e.x1 + offset_x,
                    y1=e.y1,
                    x2=e.x2 + offset_x,
                    y2=e.y2,
                    kind=e.kind,
                    label=e.label,
                    style=e.style,
                    relation_type=e.relation_type,
                )
            )
        offset_x += sub.width + H_GAP * 2.0

    _finalize_bounds(combined)
    return combined


def _finalize_bounds(layout: Layout) -> None:
    if not layout.nodes:
        layout.width = 0.0
        layout.height = 0.0
        return
    min_x = min(n.x for n in layout.nodes) - BOX_W / 2
    max_x = max(n.x for n in layout.nodes) + BOX_W / 2
    min_y = min(n.y for n in layout.nodes) - BOX_H / 2
    max_y = max(n.y for n in layout.nodes) + BOX_H / 2
    if layout.edges:
        min_x = min(min_x, min(min(e.x1, e.x2) for e in layout.edges))
        max_x = max(max_x, max(max(e.x1, e.x2) for e in layout.edges))
        min_y = min(min_y, min(min(e.y1, e.y2) for e in layout.edges) - 10.0)
        max_y = max(max_y, max(max(e.y1, e.y2) for e in layout.edges))
    # Normalisieren, damit alles sauber ab MARGIN startet
    dx = MARGIN - min_x
    dy = MARGIN - min_y
    if abs(dx) > 0.01 or abs(dy) > 0.01:
        for n in layout.nodes:
            n.x += dx
            n.y += dy
        for e in layout.edges:
            e.x1 += dx
            e.y1 += dy
            e.x2 += dx
            e.y2 += dy
    layout.width = (max_x - min_x) + 2 * MARGIN
    layout.height = (max_y - min_y) + 2 * MARGIN


def layout_for_view(
    tree: FamilyTree,
    root_ids: list[str],
    view: str,
    focus_id: str | None = None,
    layout_style: str = "classic",
) -> Layout:
    if view == "ancestors" and focus_id and focus_id in tree.persons:
        return layout_ancestors(tree, focus_id)
    if view == "hourglass" and focus_id and focus_id in tree.persons:
        return layout_hourglass(tree, focus_id)
    style = (layout_style or "classic").strip().lower()
    if style == "tree_up":
        return layout_tree_up(tree, root_ids)
    if style == "horizontal":
        return layout_horizontal(tree, root_ids)
    if style == "radial":
        return layout_radial(tree, root_ids)
    return layout_descendants(tree, root_ids)


# --- Ausrichtungs-Empfehlung & Intelligente Mehrseiten-Aufteilung ----


def recommend_orientation(layout: Layout) -> str:
    """Empfiehlt 'landscape' bei breiten Bäumen (> 1,25× Höhe), sonst 'portrait'."""
    return "landscape" if layout.width > layout.height * 1.25 else "portrait"


def _build_subtree_from_ids(
    tree: FamilyTree,
    keep_ids: set[str],
    preferred_roots: list[str] | None = None,
) -> FamilyTree:
    """Erstellt einen eigenständigen Teil-Stammbaum aus einer festen Personenmenge."""
    sub = FamilyTree()
    sub.persons = {pid: p for pid, p in tree.persons.items() if pid in keep_ids}
    for fid, fam in tree.families.items():
        p_ids = [p for p in fam.partner_ids if p in keep_ids]
        c_ids = [c for c in fam.child_ids if c in keep_ids]
        if p_ids or c_ids:
            c_set = set(c_ids)
            sub_twins = [
                grp
                for grp in ([cid for cid in g if cid in c_set] for g in fam.twin_groups)
                if len(grp) >= 2
            ]
            sub.families[fid] = Family(
                id=fam.id,
                partner_ids=p_ids,
                child_ids=c_ids,
                marriage_date=fam.marriage_date,
                marriage_place=fam.marriage_place,
                divorce_date=fam.divorce_date,
                divorce_place=fam.divorce_place,
                marriage_verse=fam.marriage_verse,
                note=fam.note,
                events=list(fam.events),
                relation_type=fam.relation_type,
                child_relations={
                    cid: fam.child_relations[cid]
                    for cid in c_ids
                    if cid in fam.child_relations
                },
                twin_groups=sub_twins,
            )
    valid_roots = [r for r in (preferred_roots or []) if r in sub.persons]
    sub.root_ids = valid_roots if valid_roots else _sort_roots_oldest_first(sub, sub.top_roots())
    return sub


def split_tree_into_branches(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    max_persons_per_page: int = 16,
) -> list[dict]:
    """Teilt große Stammbäume sauber in eine Übersicht + lesbare Zweig-Seiten auf.

    Rückgabe: Liste von Seiten-Dicts:
      {"title": str, "tree": FamilyTree, "root_ids": list[str],
       "page_refs": dict[str, str], "back_ref": str}
    """
    roots = [r for r in (root_ids or []) if r in tree.persons]
    if not roots:
        roots = _sort_roots_oldest_first(tree, tree.top_roots())

    budget = max(4, int(max_persons_per_page))
    if not tree.persons or len(tree.persons) <= budget:
        return [
            {
                "title": "Gesamtübersicht",
                "tree": tree,
                "root_ids": roots,
                "page_refs": {},
                "back_ref": "",
            }
        ]

    pages: list[dict] = []

    def _add_split_page(
        src_tree: FamilyTree,
        cur_roots: list[str],
        page_title: str,
        back_ref: str,
        depth: int = 0,
    ) -> None:
        my_page_no = len(pages) + 1
        page_refs: dict[str, str] = {}
        page_entry: dict = {
            "title": page_title,
            "tree": src_tree,
            "root_ids": list(cur_roots),
            "page_refs": page_refs,
            "back_ref": back_ref,
        }
        pages.append(page_entry)

        # Wurzelgeneration + Partner einsammeln
        overview_ids: set[str] = set()
        immediate_children: list[str] = []
        seen_children: set[str] = set()

        for r in cur_roots:
            if r not in src_tree.persons:
                continue
            overview_ids.add(r)
            for sp in src_tree.spouses(r):
                overview_ids.add(sp.id)
            for fam in src_tree.partner_families(r):
                for cid in _sorted_child_ids(src_tree, fam):
                    if cid in src_tree.persons and cid not in seen_children and cid not in overview_ids:
                        seen_children.add(cid)
                        immediate_children.append(cid)

        # Direkte Kinder + deren Partner gehören immer auf die Übersichtsseite
        for cid in immediate_children:
            overview_ids.add(cid)
            for sp in src_tree.spouses(cid):
                overview_ids.add(sp.id)

        # Entscheiden, welche Kinder eigene Zweig-Seiten bekommen
        branch_children: list[str] = []
        for cid in immediate_children:
            sub_ids = src_tree.subtree_ids(cid, "descendants")
            has_grandchildren = bool(src_tree.children(cid))
            if has_grandchildren and (
                len(sub_ids) > 2 or len(overview_ids | sub_ids) > budget
            ):
                branch_children.append(cid)
            elif has_grandchildren:
                # Winziger Teilbaum (<= 2 Personen, passt noch ins Budget): direkt mit aufnehmen
                overview_ids.update(sub_ids)

        if not branch_children:
            # Kein Kind hat einen größeren Nachfahren-Teilbaum -> ganze src_tree auf dieser Seite
            page_entry["tree"] = src_tree
            page_entry["root_ids"] = list(cur_roots)
            return

        overview_tree = _build_subtree_from_ids(src_tree, overview_ids, cur_roots)
        page_entry["tree"] = overview_tree
        page_entry["root_ids"] = list(overview_tree.root_ids)

        # Zweig-Seiten erzeugen (bei sehr großen Zweigen rekursiv weiter aufteilen)
        for cid in branch_children:
            target_page_no = len(pages) + 1
            page_refs[cid] = f"→ S. {target_page_no}"
            branch_tree = src_tree.subtree(cid, "descendants")
            person = src_tree.get_person(cid)
            branch_title = f"Zweig: {person.full_name()}" if person else f"Zweig {target_page_no}"
            branch_back = f"← Übersicht S. {my_page_no}"

            if (
                len(branch_tree.persons) > budget * 1.5
                and len(branch_tree.persons) < len(src_tree.persons)
                and depth < 6
            ):
                _add_split_page(
                    branch_tree,
                    [cid],
                    branch_title,
                    branch_back,
                    depth=depth + 1,
                )
            else:
                pages.append(
                    {
                        "title": branch_title,
                        "tree": branch_tree,
                        "root_ids": [cid],
                        "page_refs": {},
                        "back_ref": branch_back,
                    }
                )

    _add_split_page(tree, roots, "Übersicht", "")
    return pages


def split_tree_by_generations(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    gens_per_page: int = 2,
) -> list[dict]:
    """Teilt einen Stammbaum nach Generationstiefe in überlappende Seiten (z. B. Gen 1–2, 2–3, 3–4)."""
    roots = [r for r in (root_ids or []) if r in tree.persons]
    if not roots:
        roots = _sort_roots_oldest_first(tree, tree.top_roots())

    span = max(1, int(gens_per_page))
    if not tree.persons:
        return [
            {
                "title": "Generation 1",
                "tree": tree,
                "root_ids": [],
                "page_refs": {},
                "back_ref": "",
            }
        ]

    # BFS-Generationstiefe bestimmen (Partner teilen dieselbe Generation)
    gen_of: dict[str, int] = {}

    def _bfs_from(start_ids: list[str]) -> None:
        q: deque[str] = deque()
        for sid in start_ids:
            if sid in tree.persons and sid not in gen_of:
                gen_of[sid] = 0
                q.append(sid)
        while q:
            pid = q.popleft()
            g = gen_of[pid]
            for sp in tree.spouses(pid):
                if sp.id not in gen_of:
                    gen_of[sp.id] = g
                    q.append(sp.id)
            for child in tree.children(pid):
                if child.id not in gen_of:
                    gen_of[child.id] = g + 1
                    q.append(child.id)

    _bfs_from(roots)
    # Eventuelle unverbundene Personen ebenfalls erfassen
    for pid in tree.persons:
        if pid not in gen_of:
            _bfs_from([pid])

    max_gen = max(gen_of.values(), default=0)
    if max_gen + 1 <= span:
        title = f"Generation 1–{max_gen + 1}" if max_gen > 0 else "Generation 1"
        return [
            {
                "title": title,
                "tree": tree,
                "root_ids": roots,
                "page_refs": {},
                "back_ref": "",
            }
        ]

    # Überlappende Generationen-Spreads erzeugen (Schrittweite = max(1, span - 1))
    step = max(1, span - 1)
    ranges: list[tuple[int, int]] = []
    start = 0
    while start <= max_gen:
        end = min(max_gen, start + span - 1)
        ranges.append((start, end))
        if end >= max_gen:
            break
        start += step

    pages: list[dict] = []
    for idx, (g_start, g_end) in enumerate(ranges):
        page_no = idx + 1
        keep_ids = {pid for pid, g in gen_of.items() if g_start <= g <= g_end}
        start_gen_ids = [pid for pid in tree.persons if pid in keep_ids and gen_of[pid] == g_start]
        sub = _build_subtree_from_ids(tree, keep_ids, preferred_roots=None)
        sub_roots = _sort_roots_oldest_first(sub, sub.top_roots())
        if not sub_roots and start_gen_ids:
            sub_roots = [start_gen_ids[0]]
            sub.root_ids = list(sub_roots)

        page_refs: dict[str, str] = {}
        if idx + 1 < len(ranges):
            for pid in keep_ids:
                if gen_of[pid] == g_end and any(
                    gen_of.get(c.id, -1) > g_end for c in tree.children(pid)
                ):
                    page_refs[pid] = f"→ S. {page_no + 1}"

        if idx > 0:
            prev_s, prev_e = ranges[idx - 1]
            prev_lbl = f"{prev_s + 1}–{prev_e + 1}" if prev_e > prev_s else f"{prev_s + 1}"
            back_ref = f"← Gen. {prev_lbl} (S. {page_no - 1})"
        else:
            back_ref = ""

        title = f"Generation {g_start + 1}–{g_end + 1}" if g_end > g_start else f"Generation {g_start + 1}"
        pages.append(
            {
                "title": title,
                "tree": sub,
                "root_ids": list(sub_roots),
                "page_refs": page_refs,
                "back_ref": back_ref,
            }
        )

    return pages


# ---------------------------------------------------------------------------
# Dynamisches, immer lesbares Layout & formatabhängige Seitenaufteilung (2b)
# ---------------------------------------------------------------------------

MIN_READABLE_SCALE = 0.55     # Karten >= 110 × 40 pt, Namensschrift >= 6.8 pt
MIN_READABLE_NAME_FS = 6.8    # strikte Mindest-Schriftgröße für Personennamen (pt)
MIN_READABLE_SUB_FS = 5.5     # strikte Mindest-Schriftgröße für Lebensdaten (pt)

# (Stufe, h_gap, couple_gap, v_gap, Ziel-Skalierung ab der diese Stufe ausreicht)
COMPACT_SPACING_TIERS: tuple[tuple[str, float, float, float, float], ...] = (
    ("spacious", H_GAP, COUPLE_GAP, V_GAP, 0.72),
    ("balanced", 20.0, 40.0, 44.0, 0.62),
    ("compact", 12.0, 28.0, 32.0, MIN_READABLE_SCALE),
    ("ultra_compact", 8.0, 22.0, 24.0, 0.0),
)


def measure_layout_fit(
    layout: Layout,
    avail_w: float,
    avail_h: float,
    max_scale: float = 1.65,
    min_readable_scale: float = MIN_READABLE_SCALE,
) -> dict:
    """Berechnet reale Inhaltsgröße, Skalierung und Lesbarkeits-Metriken für eine Seitenfläche."""
    eff_w = max(float(avail_w), 50.0)
    eff_h = max(float(avail_h), 50.0)
    if not layout.nodes:
        return {
            "content_w": 0.0,
            "content_h": 0.0,
            "scale": 1.0,
            "card_w": BOX_W,
            "card_h": BOX_H,
            "name_font_pt": 10.0,
            "sub_font_pt": 7.6,
            "fits_readably": True,
        }

    min_x = min(n.x for n in layout.nodes) - BOX_W / 2.0
    max_x = max(n.x for n in layout.nodes) + BOX_W / 2.0
    min_y = min(n.y for n in layout.nodes) - BOX_H / 2.0
    max_y = max(n.y for n in layout.nodes) + BOX_H / 2.0
    if layout.edges:
        min_x = min(min_x, min(min(e.x1, e.x2) for e in layout.edges))
        max_x = max(max_x, max(max(e.x1, e.x2) for e in layout.edges))
        min_y = min(min_y, min(min(e.y1, e.y2) for e in layout.edges) - 10.0)
        max_y = max(max_y, max(max(e.y1, e.y2) for e in layout.edges))

    content_w = max(max_x - min_x, BOX_W)
    content_h = max(max_y - min_y, BOX_H)
    scale = min(eff_w / content_w, eff_h / content_h, max_scale)
    name_fs = max(MIN_READABLE_NAME_FS, min(12.5, 10.0 * scale))
    sub_fs = max(MIN_READABLE_SUB_FS, min(9.8, 7.6 * scale))
    return {
        "content_w": content_w,
        "content_h": content_h,
        "scale": scale,
        "card_w": BOX_W * scale,
        "card_h": BOX_H * scale,
        "name_font_pt": name_fs,
        "sub_font_pt": sub_fs,
        "fits_readably": scale >= min_readable_scale - 1e-6,
    }


def estimate_page_capacity(
    avail_w: float,
    avail_h: float,
    min_readable_scale: float = MIN_READABLE_SCALE,
) -> dict:
    """Schätzt formatabhängig, wie viele Karten-Spalten und Generationen lesbar auf eine Seite passen."""
    eff_w = max(float(avail_w), 120.0)
    eff_h = max(float(avail_h), 120.0)
    s = max(0.35, float(min_readable_scale))
    # Kompakte Karten-Schrittweite bei minimal lesbarer Skalierung
    col_pitch = (BOX_W + 20.0) * s
    gen_pitch = (BOX_H + 34.0) * s
    max_cols = max(2, int(eff_w // col_pitch))
    max_gens = max(2, int(eff_h // gen_pitch))
    gens_per_page = max(2, min(4, max_gens))
    max_persons = max(4, min(32, int(max_cols * min(max_gens, 3.2))))
    return {
        "max_cols": max_cols,
        "max_gens": max_gens,
        "gens_per_page": gens_per_page,
        "max_persons_per_page": max_persons,
    }


def layout_dynamic(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    avail_w: float = 780.0,
    avail_h: float = 480.0,
    view: str = "all",
    focus_id: str | None = None,
    layout_style: str = "classic",
    min_readable_scale: float = MIN_READABLE_SCALE,
    allow_ultra_compact: bool = False,
) -> tuple[Layout, dict]:
    """Berechnet ein dynamisch an (avail_w, avail_h) angepasstes Layout.

    Komprimiert zunächst intelligent die Abstände zwischen Karten und Generationen,
    bevor Schriftgrößen verkleinert werden. Liefert ``(Layout, metrics)``.
    """
    roots = [r for r in (root_ids or []) if r in tree.persons]
    if not roots and tree.persons:
        roots = _sort_roots_oldest_first(tree, tree.top_roots())

    style = (layout_style or "classic").strip().lower()
    supports_gap_tuning = (
        view not in ("ancestors", "hourglass") and style in ("classic", "tree_up")
    )

    if not supports_gap_tuning:
        lay = layout_for_view(tree, roots, view, focus_id, layout_style=layout_style)
        metrics = measure_layout_fit(lay, avail_w, avail_h, min_readable_scale=min_readable_scale)
        metrics["tier"] = "default"
        return lay, metrics

    tiers = COMPACT_SPACING_TIERS if allow_ultra_compact else COMPACT_SPACING_TIERS[:3]
    best_lay: Layout | None = None
    best_metrics: dict | None = None

    for tier_name, h_gap, couple_gap, v_gap, target_scale in tiers:
        if style == "tree_up":
            lay = layout_tree_up(tree, roots, h_gap=h_gap, couple_gap=couple_gap, v_gap=v_gap)
        else:
            lay = layout_descendants(tree, roots, h_gap=h_gap, couple_gap=couple_gap, v_gap=v_gap)
        metrics = measure_layout_fit(lay, avail_w, avail_h, min_readable_scale=min_readable_scale)
        metrics["tier"] = tier_name
        metrics["h_gap"] = h_gap
        metrics["couple_gap"] = couple_gap
        metrics["v_gap"] = v_gap

        if best_metrics is None or metrics["scale"] > best_metrics["scale"] + 1e-6:
            best_lay = lay
            best_metrics = metrics

        eff_target = max(target_scale, min_readable_scale) if target_scale > 0 else min_readable_scale
        if metrics["scale"] >= eff_target - 1e-6:
            return lay, metrics

    assert best_lay is not None and best_metrics is not None
    return best_lay, best_metrics


def _chunk_children_to_fit(
    src_tree: FamilyTree,
    base_ids: set[str],
    cur_roots: list[str],
    children_ids: list[str],
    avail_w: float,
    avail_h: float,
    layout_style: str,
    min_readable_scale: float,
) -> list[tuple[list[str], FamilyTree, Layout, dict]]:
    """Teilt eine breite Kinderliste in lesbare Gruppen auf, sodass jede Gruppe auf die Seite passt."""
    chunks: list[tuple[list[str], FamilyTree, Layout, dict]] = []
    idx = 0
    n = len(children_ids)
    while idx < n:
        cur_chunk: list[str] = []
        best_tuple: tuple[list[str], FamilyTree, Layout, dict] | None = None
        while idx < n:
            cid = children_ids[idx]
            cand_chunk = cur_chunk + [cid]
            cand_ids = set(base_ids)
            for ch in cand_chunk:
                cand_ids.add(ch)
                for sp in src_tree.spouses(ch):
                    cand_ids.add(sp.id)
            cand_tree = _build_subtree_from_ids(src_tree, cand_ids, cur_roots)
            cand_lay, cand_m = layout_dynamic(
                cand_tree,
                cand_tree.root_ids,
                avail_w,
                avail_h,
                layout_style=layout_style,
                min_readable_scale=min_readable_scale,
            )
            if cand_m["fits_readably"] or not cur_chunk:
                cur_chunk = cand_chunk
                best_tuple = (cur_chunk, cand_tree, cand_lay, cand_m)
                idx += 1
                if not cand_m["fits_readably"]:
                    # Einzelnes Kind (+ Partner) erreicht Grenze -> trotzdem abschließen
                    break
            else:
                break
        if best_tuple is not None:
            chunks.append(best_tuple)
    return chunks


def split_tree_into_pages(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    avail_w: float = 780.0,
    avail_h: float = 480.0,
    layout_style: str = "classic",
    min_readable_scale: float = MIN_READABLE_SCALE,
    strategy: str = "auto",
) -> list[dict]:
    """Teilt einen Stammbaum formatabhängig & dynamisch in garantiert lesbare Seiten auf.

    Prüft für jede Seite das tatsächliche Layout gegen ``(avail_w, avail_h)`` und
    sorgt dafür, dass jede Seite ``scale >= min_readable_scale`` einhält (sofern
    strukturell teilbar). Kleine Bäume bleiben automatisch auf einer Seite.

    Rückgabe: Liste von Seiten-Dicts:
      {"title", "tree", "root_ids", "layout", "page_refs", "back_ref", "fit_metrics"}
    """
    roots = [r for r in (root_ids or []) if r in tree.persons]
    if not roots and tree.persons:
        roots = _sort_roots_oldest_first(tree, tree.top_roots())

    if not tree.persons:
        empty_lay = Layout()
        return [
            {
                "title": "Gesamtübersicht",
                "tree": tree,
                "root_ids": [],
                "layout": empty_lay,
                "page_refs": {},
                "back_ref": "",
                "fit_metrics": measure_layout_fit(
                    empty_lay, avail_w, avail_h, min_readable_scale=min_readable_scale
                ),
            }
        ]

    # 1. Passt der gesamte Baum bereits lesbar auf eine einzige Seite?
    whole_lay, whole_m = layout_dynamic(
        tree,
        roots,
        avail_w,
        avail_h,
        layout_style=layout_style,
        min_readable_scale=min_readable_scale,
    )
    if whole_m["fits_readably"]:
        return [
            {
                "title": "Gesamtübersicht",
                "tree": tree,
                "root_ids": list(roots),
                "layout": whole_lay,
                "page_refs": {},
                "back_ref": "",
                "fit_metrics": whole_m,
            }
        ]

    # 2. Strategie "generations": formatabhängige Generationstiefe + Breiten-Chunking
    if strategy == "generations":
        cap = estimate_page_capacity(avail_w, avail_h, min_readable_scale=min_readable_scale)
        # Bei Bäumen, die nicht auf 1 Seite passen, max. 2 Generationen pro Spread
        # (oder 3 bei sehr hohen/großen Formaten wie A3), damit jede Generationen-Seite
        # lesbar bleibt und klare Seitenverweise (→ S. 2, ...) erhält.
        gens_span = 2 if cap["max_cols"] <= 6 else min(3, cap["gens_per_page"])
        raw_gen_pages = split_tree_by_generations(
            tree, roots, gens_per_page=max(2, gens_span)
        )
        # Erst je Generationen-Spread die (ggf. horizontal aufgeteilten) Teilseiten sammeln
        spread_groups: list[list[dict]] = []
        for gp in raw_gen_pages:
            g_tree: FamilyTree = gp["tree"]
            g_roots: list[str] = gp.get("root_ids") or g_tree.root_ids
            g_lay, g_m = layout_dynamic(
                g_tree,
                g_roots,
                avail_w,
                avail_h,
                layout_style=layout_style,
                min_readable_scale=min_readable_scale,
            )
            if g_m["fits_readably"] or len(g_roots) <= 1:
                spread_groups.append(
                    [
                        {
                            "title": gp["title"],
                            "tree": g_tree,
                            "root_ids": list(g_roots),
                            "layout": g_lay,
                            "page_refs": dict(gp.get("page_refs") or {}),
                            "back_ref": gp.get("back_ref", ""),
                            "fit_metrics": g_m,
                        }
                    ]
                )
            else:
                # Zu breite Generationen-Seite in lesbare Teil-Seiten nach Wurzeln zerlegen
                sub_chunks: list[tuple[list[str], FamilyTree, Layout, dict]] = []
                r_idx = 0
                while r_idx < len(g_roots):
                    cur_r: list[str] = []
                    best_c = None
                    while r_idx < len(g_roots):
                        cand_r = cur_r + [g_roots[r_idx]]
                        keep: set[str] = set()
                        for rid in cand_r:
                            keep.update(g_tree.subtree_ids(rid, "descendants"))
                        c_tree = _build_subtree_from_ids(g_tree, keep, cand_r)
                        c_lay, c_m = layout_dynamic(
                            c_tree,
                            c_tree.root_ids,
                            avail_w,
                            avail_h,
                            layout_style=layout_style,
                            min_readable_scale=min_readable_scale,
                        )
                        if c_m["fits_readably"] or not cur_r:
                            cur_r = cand_r
                            best_c = (cur_r, c_tree, c_lay, c_m)
                            r_idx += 1
                            if not c_m["fits_readably"]:
                                break
                        else:
                            break
                    if best_c is not None:
                        sub_chunks.append(best_c)
                grp_pages: list[dict] = []
                for c_i, (_cr, c_tree, c_lay, c_m) in enumerate(sub_chunks, start=1):
                    c_refs = {
                        pid: ref
                        for pid, ref in (gp.get("page_refs") or {}).items()
                        if pid in c_tree.persons
                    }
                    c_title = (
                        f"{gp['title']} (Teil {c_i}/{len(sub_chunks)})"
                        if len(sub_chunks) > 1
                        else gp["title"]
                    )
                    grp_pages.append(
                        {
                            "title": c_title,
                            "tree": c_tree,
                            "root_ids": list(c_tree.root_ids),
                            "layout": c_lay,
                            "page_refs": c_refs,
                            "back_ref": gp.get("back_ref", ""),
                            "fit_metrics": c_m,
                        }
                    )
                spread_groups.append(grp_pages)

        # Exakte Start-Seitennummer je Spread berechnen und page_refs darauf ausrichten
        spread_start_page: list[int] = []
        cursor = 1
        for grp in spread_groups:
            spread_start_page.append(cursor)
            cursor += len(grp)

        result_pages: list[dict] = []
        for s_idx, grp in enumerate(spread_groups):
            next_page_no = (
                spread_start_page[s_idx + 1] if s_idx + 1 < len(spread_groups) else None
            )
            for p_entry in grp:
                if next_page_no is not None and p_entry["page_refs"]:
                    p_entry["page_refs"] = {
                        pid: f"→ S. {next_page_no}" for pid in p_entry["page_refs"]
                    }
                result_pages.append(p_entry)
        return result_pages

    # 3. Strategie "auto" / "smart_branches": rekursive, layout-verifizierte Zweig-Aufteilung
    pages: list[dict] = []

    def _split_recursive(
        src_tree: FamilyTree,
        cur_roots: list[str],
        page_title: str,
        back_ref: str,
        depth: int = 0,
    ) -> None:
        valid_roots = [r for r in cur_roots if r in src_tree.persons]
        if not valid_roots:
            valid_roots = _sort_roots_oldest_first(src_tree, src_tree.top_roots())

        lay, m = layout_dynamic(
            src_tree,
            valid_roots,
            avail_w,
            avail_h,
            layout_style=layout_style,
            min_readable_scale=min_readable_scale,
        )
        if m["fits_readably"] or len(src_tree.persons) <= 2 or depth >= 8:
            pages.append(
                {
                    "title": page_title,
                    "tree": src_tree,
                    "root_ids": list(valid_roots),
                    "layout": lay,
                    "page_refs": {},
                    "back_ref": back_ref,
                    "fit_metrics": m,
                }
            )
            return

        # Mehrere unabhängige Wurzel-Komponenten? Erst sauber nach Wurzeln gruppieren!
        if len(valid_roots) > 1:
            # Prüfen, ob Wurzeln getrennte Teilbäume bilden
            root_subtrees: list[tuple[str, set[str]]] = []
            seen_all: set[str] = set()
            for r in valid_roots:
                if r in seen_all:
                    continue
                s_ids = src_tree.subtree_ids(r, "descendants")
                seen_all.update(s_ids)
                root_subtrees.append((r, s_ids))
            if len(root_subtrees) > 1:
                r_idx = 0
                group_no = 0
                while r_idx < len(root_subtrees):
                    group_no += 1
                    cur_group_roots: list[str] = []
                    cur_group_ids: set[str] = set()
                    best_group = None
                    while r_idx < len(root_subtrees):
                        r_id, r_ids = root_subtrees[r_idx]
                        cand_roots = cur_group_roots + [r_id]
                        cand_ids = cur_group_ids | r_ids
                        cand_tree = _build_subtree_from_ids(src_tree, cand_ids, cand_roots)
                        cand_lay, cand_m = layout_dynamic(
                            cand_tree,
                            cand_tree.root_ids,
                            avail_w,
                            avail_h,
                            layout_style=layout_style,
                            min_readable_scale=min_readable_scale,
                        )
                        if cand_m["fits_readably"] or not cur_group_roots:
                            cur_group_roots = cand_roots
                            cur_group_ids = cand_ids
                            best_group = (cand_roots, cand_tree, cand_lay, cand_m)
                            r_idx += 1
                            if not cand_m["fits_readably"]:
                                break
                        else:
                            break
                    if best_group is not None:
                        g_roots, g_tree, g_lay, g_m = best_group
                        if g_m["fits_readably"]:
                            p0 = src_tree.get_person(g_roots[0])
                            lbl = (
                                f"Linie: {p0.full_name()}"
                                if (len(g_roots) == 1 and p0)
                                else f"{page_title} ({group_no})"
                            )
                            pages.append(
                                {
                                    "title": lbl,
                                    "tree": g_tree,
                                    "root_ids": list(g_roots),
                                    "layout": g_lay,
                                    "page_refs": {},
                                    "back_ref": back_ref,
                                    "fit_metrics": g_m,
                                }
                            )
                        else:
                            p0 = src_tree.get_person(g_roots[0])
                            lbl = f"Linie: {p0.full_name()}" if p0 else f"{page_title} ({group_no})"
                            _split_recursive(g_tree, g_roots, lbl, back_ref, depth=depth + 1)
                return

        # Einzelne Wurzel (oder Paar): Wurzel + Partner + direkte Kinder erfassen
        base_ids: set[str] = set()
        immediate_children: list[str] = []
        seen_children: set[str] = set()
        for r in valid_roots:
            base_ids.add(r)
            for sp in src_tree.spouses(r):
                base_ids.add(sp.id)
            for fam in src_tree.partner_families(r):
                for cid in _sorted_child_ids(src_tree, fam):
                    if cid in src_tree.persons and cid not in seen_children and cid not in base_ids:
                        seen_children.add(cid)
                        immediate_children.append(cid)

        if not immediate_children:
            pages.append(
                {
                    "title": page_title,
                    "tree": src_tree,
                    "root_ids": list(valid_roots),
                    "layout": lay,
                    "page_refs": {},
                    "back_ref": back_ref,
                    "fit_metrics": m,
                }
            )
            return

        overview_ids = set(base_ids)
        for cid in immediate_children:
            overview_ids.add(cid)
            for sp in src_tree.spouses(cid):
                overview_ids.add(sp.id)

        # Welche Kinder haben eigene Nachfahren?
        children_with_desc = [cid for cid in immediate_children if src_tree.children(cid)]

        # Fall A: Keine Enkelkinder (flache, sehr breite Familie) -> Kinder lesbar aufteilen
        if not children_with_desc:
            chunks = _chunk_children_to_fit(
                src_tree,
                base_ids,
                valid_roots,
                immediate_children,
                avail_w,
                avail_h,
                layout_style,
                min_readable_scale,
            )
            for c_i, (_ch, c_tree, c_lay, c_m) in enumerate(chunks, start=1):
                c_title = (
                    f"{page_title} (Teil {c_i}/{len(chunks)})"
                    if len(chunks) > 1
                    else page_title
                )
                pages.append(
                    {
                        "title": c_title,
                        "tree": c_tree,
                        "root_ids": list(c_tree.root_ids),
                        "layout": c_lay,
                        "page_refs": {},
                        "back_ref": back_ref,
                        "fit_metrics": c_m,
                    }
                )
            return

        # Fall B: Übersicht + Zweig-Seiten
        # Kleine Nachfahren-Teilbäume (<= 2 Personen) direkt mit auf die Übersicht nehmen,
        # solange die Übersicht damit noch lesbar bleibt!
        branch_children: list[str] = []
        for cid in children_with_desc:
            sub_ids = src_tree.subtree_ids(cid, "descendants")
            cand_ids = overview_ids | sub_ids
            if len(sub_ids) <= 3:
                cand_tree = _build_subtree_from_ids(src_tree, cand_ids, valid_roots)
                _cand_lay, cand_m = layout_dynamic(
                    cand_tree,
                    cand_tree.root_ids,
                    avail_w,
                    avail_h,
                    layout_style=layout_style,
                    min_readable_scale=min_readable_scale,
                )
                if cand_m["fits_readably"]:
                    overview_ids = cand_ids
                    continue
            branch_children.append(cid)

        # Tiefe schmale Kette (nur 1 Kind mit Nachfahren): so viele Generationen wie lesbar
        # auf diese Seite packen, bevor auf die nächste Seite umgebrochen wird!
        if len(branch_children) == 1 and len(immediate_children) <= 2:
            frontier = branch_children[0]
            while True:
                next_children: list[str] = []
                for fam in src_tree.partner_families(frontier):
                    for gcid in _sorted_child_ids(src_tree, fam):
                        if gcid in src_tree.persons and gcid not in overview_ids:
                            next_children.append(gcid)
                if not next_children:
                    branch_children = []
                    break
                cand_ids = set(overview_ids)
                for gcid in next_children:
                    cand_ids.add(gcid)
                    for sp in src_tree.spouses(gcid):
                        cand_ids.add(sp.id)
                cand_tree = _build_subtree_from_ids(src_tree, cand_ids, valid_roots)
                _cand_lay, cand_m = layout_dynamic(
                    cand_tree,
                    cand_tree.root_ids,
                    avail_w,
                    avail_h,
                    layout_style=layout_style,
                    min_readable_scale=min_readable_scale,
                )
                if not cand_m["fits_readably"]:
                    break
                overview_ids = cand_ids
                next_with_desc = [gc for gc in next_children if src_tree.children(gc)]
                if len(next_with_desc) == 1 and len(next_children) <= 2:
                    frontier = next_with_desc[0]
                    branch_children = [frontier]
                else:
                    branch_children = next_with_desc
                    break

        overview_tree = _build_subtree_from_ids(src_tree, overview_ids, valid_roots)
        ov_lay, ov_m = layout_dynamic(
            overview_tree,
            overview_tree.root_ids,
            avail_w,
            avail_h,
            layout_style=layout_style,
            min_readable_scale=min_readable_scale,
        )

        # Übersicht eintragen (falls zu breit, automatisch in lesbare Teil-Übersichten zerlegen!)
        def _emit_branches(ov_entry: dict, ov_page_no: int, b_ids: list[str]) -> None:
            for cid in b_ids:
                target_page_no = len(pages) + 1
                ov_entry["page_refs"][cid] = f"→ S. {target_page_no}"
                branch_tree = src_tree.subtree(cid, "descendants")
                person = src_tree.get_person(cid)
                branch_title = (
                    f"Zweig: {person.full_name()}" if person else f"Zweig {target_page_no}"
                )
                branch_back = f"← Übersicht S. {ov_page_no}"
                if len(branch_tree.persons) < len(src_tree.persons):
                    _split_recursive(
                        branch_tree,
                        [cid],
                        branch_title,
                        branch_back,
                        depth=depth + 1,
                    )
                else:
                    b_lay, b_m = layout_dynamic(
                        branch_tree,
                        [cid],
                        avail_w,
                        avail_h,
                        layout_style=layout_style,
                        min_readable_scale=min_readable_scale,
                    )
                    pages.append(
                        {
                            "title": branch_title,
                            "tree": branch_tree,
                            "root_ids": [cid],
                            "layout": b_lay,
                            "page_refs": {},
                            "back_ref": branch_back,
                            "fit_metrics": b_m,
                        }
                    )

        if ov_m["fits_readably"]:
            my_page_no = len(pages) + 1
            entry: dict = {
                "title": page_title,
                "tree": overview_tree,
                "root_ids": list(overview_tree.root_ids),
                "layout": ov_lay,
                "page_refs": {},
                "back_ref": back_ref,
                "fit_metrics": ov_m,
            }
            pages.append(entry)
            _emit_branches(entry, my_page_no, branch_children)
        else:
            # Selbst die Übersicht ist breiter als die Seite -> direkte Kinder chunkweise aufteilen
            # und zugehörige Zweig-Seiten direkt hinter jedem Übersichts-Teil einfügen.
            branch_set = set(branch_children)
            chunks = _chunk_children_to_fit(
                src_tree,
                base_ids,
                valid_roots,
                immediate_children,
                avail_w,
                avail_h,
                layout_style,
                min_readable_scale,
            )
            for c_i, (ch_list, c_tree, c_lay, c_m) in enumerate(chunks, start=1):
                c_page_no = len(pages) + 1
                c_title = (
                    f"{page_title} (Teil {c_i}/{len(chunks)})"
                    if len(chunks) > 1
                    else page_title
                )
                c_entry: dict = {
                    "title": c_title,
                    "tree": c_tree,
                    "root_ids": list(c_tree.root_ids),
                    "layout": c_lay,
                    "page_refs": {},
                    "back_ref": back_ref,
                    "fit_metrics": c_m,
                }
                pages.append(c_entry)
                chunk_branches = [cid for cid in ch_list if cid in branch_set]
                _emit_branches(c_entry, c_page_no, chunk_branches)

    _split_recursive(tree, roots, "Übersicht", "")
    return pages


