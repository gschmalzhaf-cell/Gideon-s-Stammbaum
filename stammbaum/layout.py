"""Layout-Engine: berechnet Positionen für Nachfahren-, Ahnen- und Sanduhrbaum.

Reine Logik (ohne GUI), vollständig testbar. Koordinaten sind die
Mittelpunkte der Personen-Boxen. Alle Verbindungen werden als saubere
orthogonale (rechtwinklige) Stammbaum-Linien erzeugt.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Family, FamilyTree

BOX_W = 200.0
BOX_H = 72.0
H_GAP = 32.0       # horizontaler Abstand zwischen Zweigen/Geschwistern
COUPLE_GAP = 24.0  # Abstand zwischen Partner-Boxen
V_GAP = 64.0       # vertikaler Abstand zwischen Generationen (Rand zu Rand)
MARGIN = 24.0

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


@dataclass
class Edge:
    x1: float
    y1: float
    x2: float
    y2: float
    kind: str = "line"       # "line" | "couple" | "child" | "twin"
    label: str = ""          # z. B. Hochzeitsjahr ("oo 1974"), "adopt." oder "Zwillinge"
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
        yr = _extract_year(fam.divorce_date) if fam.divorce_date else ""
        return f"o|o {yr}" if yr else "o|o"
    if rel == "separated":
        yr = _extract_year(fam.divorce_date) if fam.divorce_date else ""
        return f"o/o {yr}" if yr else "o/o"
    if rel == "unmarried":
        yr = _extract_year(fam.marriage_date) if fam.marriage_date else ""
        return f"♥ {yr}" if yr else "♥"
    if rel == "partnership":
        yr = _extract_year(fam.marriage_date) if fam.marriage_date else ""
        return f"∞ {yr}" if yr else "∞"
    if rel == "widowed":
        yr = _extract_year(fam.marriage_date) if fam.marriage_date else ""
        return f"† {yr}" if yr else "†"
    # married (Standard)
    if fam.marriage_date:
        yr = _extract_year(fam.marriage_date)
        return f"oo {yr}" if yr else "oo"
    if fam.divorce_date:
        yr = _extract_year(fam.divorce_date)
        return f"o|o {yr}" if yr else "o|o"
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


def _layout_descendants_core(
    tree: FamilyTree,
    root_ids: list[str] | None = None,
    include_unclaimed: bool = True,
) -> Layout:
    """Kern-Implementierung des Nachfahren-Layouts."""
    layout = Layout()
    if not tree.persons:
        return layout

    effective_roots = [r for r in (root_ids or []) if r in tree.persons]
    if not effective_roots:
        effective_roots = tree.top_roots()

    # Jede Person darf nur einmal als Haupt-Knoten im Baum platziert werden
    claimed: set[str] = set()

    @dataclass
    class _Unit:
        primary: str
        partners: list[tuple[str, Family]]
        children_by_fam: list[tuple[int, Family, list["_Unit"]]]
        width: float = BOX_W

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
            for cid in fam.child_ids:
                cu = build_unit(cid)
                if cu is not None:
                    c_units.append(cu)
            if c_units:
                children_by_fam.append((fam_partner_idx.get(fam.id, -1), fam, c_units))

        # Bei >= 2 Partnern: Kinder nach visueller Partner-Reihenfolge ordnen
        # (partner_0 links, Einzelkinder mittig, partner_1 rechts, partner_2+ weiter rechts)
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
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * COUPLE_GAP
        all_children = [cu for _, _, c_list in children_by_fam for cu in c_list]
        if all_children:
            children_w = sum(cu.width for cu in all_children) + H_GAP * (len(all_children) - 1)
            unit.width = max(own_w, children_w)
        else:
            unit.width = own_w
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

    def place_unit(unit: _Unit, left_x: float, y: float) -> float:
        """Platziert Einheit in [left_x, left_x + unit.width] und liefert primary_x."""
        center_x = left_x + unit.width / 2
        n_partners = len(unit.partners)
        num_boxes = 1 + n_partners
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * COUPLE_GAP
        first_cx = center_x - own_w / 2 + BOX_W / 2

        all_children = [cu for _, _, c_list in unit.children_by_fam for cu in c_list]
        children_w = (
            sum(cu.width for cu in all_children) + H_GAP * (len(all_children) - 1)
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
                left_block_w = sum(cu.width for cu in left_group_children) + H_GAP * (
                    len(left_group_children) - 1
                )
                split_x = children_left_x + left_block_w + H_GAP / 2
                ideal_first_cx = split_x - (BOX_W + COUPLE_GAP)
                min_first_cx = left_x + BOX_W / 2
                max_first_cx = left_x + unit.width - own_w + BOX_W / 2
                first_cx = max(min_first_cx, min(max_first_cx, ideal_first_cx))

        partner_xs: dict[int, float] = {}
        if n_partners == 0:
            primary_x = first_cx
            layout.nodes.append(Node(x=primary_x, y=y, person_id=unit.primary))
        elif n_partners == 1:
            primary_x = first_cx
            p0_x = first_cx + (BOX_W + COUPLE_GAP)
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
            primary_x = first_cx + (BOX_W + COUPLE_GAP)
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
                px = first_cx + (idx + 1) * (BOX_W + COUPLE_GAP)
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
            child_y = y + BOX_H + V_GAP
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
                    cx += cu.width + H_GAP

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
                    mid_y_override = gap_top + 14.0 + (22.0 * fam_pos / (n_fams - 1))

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
        cur_x += u.width + H_GAP * 1.5

    _finalize_bounds(layout)
    return layout


def layout_descendants(tree: FamilyTree, root_ids: list[str] | None = None) -> Layout:
    """Nachfahrenbaum: Wurzeln oben, Kinder darunter (Paare nebeneinander)."""
    return _layout_descendants_core(tree, root_ids, include_unclaimed=True)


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
) -> Layout:
    if view == "ancestors" and focus_id and focus_id in tree.persons:
        return layout_ancestors(tree, focus_id)
    if view == "hourglass" and focus_id and focus_id in tree.persons:
        return layout_hourglass(tree, focus_id)
    return layout_descendants(tree, root_ids)
