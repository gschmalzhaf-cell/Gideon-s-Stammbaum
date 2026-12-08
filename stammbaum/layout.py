"""Layout-Engine: berechnet Positionen für Nachfahren- und Ahnenbaum.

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
    kind: str = "line"  # "line" | "couple" | "child"
    label: str = ""     # z. B. Hochzeitsjahr ("1974")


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


def _family_label(fam: Family) -> str:
    if fam.marriage_date:
        yr = _extract_year(fam.marriage_date)
        return f"oo {yr}" if yr else "oo"
    if fam.divorce_date:
        yr = _extract_year(fam.divorce_date)
        return f"o|o {yr}" if yr else "o|o"
    return ""


def _add_orthogonal_children_edges(
    layout: Layout,
    parent_x: float,
    parent_bottom_y: float,
    child_centers: list[tuple[float, float]],
) -> None:
    """Verbindet Elternpunkt mit allen Kindern über eine saubere waagerechte Linie."""
    if not child_centers:
        return
    child_top_y = child_centers[0][1] - BOX_H / 2
    mid_y = parent_bottom_y + (child_top_y - parent_bottom_y) * 0.5
    # Senkrecht von Eltern bis zur Verteilerlinie
    layout.edges.append(Edge(parent_x, parent_bottom_y, parent_x, mid_y, kind="child"))
    xs = [cx for cx, _ in child_centers]
    left_x = min(min(xs), parent_x)
    right_x = max(max(xs), parent_x)
    if right_x - left_x > 0.5:
        layout.edges.append(Edge(left_x, mid_y, right_x, mid_y, kind="child"))
    for cx, cy in child_centers:
        layout.edges.append(Edge(cx, mid_y, cx, cy - BOX_H / 2, kind="child"))


def layout_descendants(tree: FamilyTree, root_ids: list[str] | None = None) -> Layout:
    """Nachfahrenbaum: Wurzeln oben, Kinder darunter (Paare nebeneinander)."""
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
        children_by_fam: list[tuple[int, list["_Unit"]]]  # (partner_idx oder -1, child_units)
        width: float = BOX_W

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

        children_by_fam: list[tuple[int, list[_Unit]]] = []
        for fam in fams:
            c_units: list[_Unit] = []
            for cid in fam.child_ids:
                cu = build_unit(cid)
                if cu is not None:
                    c_units.append(cu)
            if c_units:
                children_by_fam.append((fam_partner_idx.get(fam.id, -1), c_units))

        unit = _Unit(primary=pid, partners=partners, children_by_fam=children_by_fam)
        num_boxes = 1 + len(partners)
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * COUPLE_GAP
        all_children = [cu for _, c_list in children_by_fam for cu in c_list]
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

    # Eventuell noch nicht erreichte Personen (z. B. neu hinzugefügte Einzelpersonen)
    for pid in tree.persons:
        if pid not in claimed:
            u = build_unit(pid)
            if u is not None:
                root_units.append(u)

    def place_unit(unit: _Unit, left_x: float, y: float) -> float:
        """Platziert Einheit in [left_x, left_x + unit.width] und liefert center_x."""
        center_x = left_x + unit.width / 2
        num_boxes = 1 + len(unit.partners)
        own_w = num_boxes * BOX_W + max(0, num_boxes - 1) * COUPLE_GAP
        first_cx = center_x - own_w / 2 + BOX_W / 2

        box_xs: list[float] = [first_cx]
        layout.nodes.append(Node(x=first_cx, y=y, person_id=unit.primary))

        for idx, (partner_id, fam) in enumerate(unit.partners):
            px = first_cx + (idx + 1) * (BOX_W + COUPLE_GAP)
            box_xs.append(px)
            layout.nodes.append(Node(x=px, y=y, person_id=partner_id))
            prev_x = box_xs[idx]
            layout.edges.append(
                Edge(
                    prev_x + BOX_W / 2,
                    y,
                    px - BOX_W / 2,
                    y,
                    kind="couple",
                    label=_family_label(fam),
                )
            )

        all_children = [cu for _, c_list in unit.children_by_fam for cu in c_list]
        if all_children:
            children_w = sum(cu.width for cu in all_children) + H_GAP * (len(all_children) - 1)
            cx = center_x - children_w / 2
            child_y = y + BOX_H + V_GAP
            for p_idx, c_list in unit.children_by_fam:
                child_centers: list[tuple[float, float]] = []
                for cu in c_list:
                    child_cx = place_unit(cu, cx, child_y)
                    child_centers.append((child_cx, child_y))
                    cx += cu.width + H_GAP
                if p_idx >= 0 and (p_idx + 1) < len(box_xs):
                    # Verbindung startet mittig zwischen beiden Partnern
                    anchor_x = (box_xs[0] + box_xs[p_idx + 1]) / 2 if p_idx == 0 else (box_xs[p_idx] + box_xs[p_idx + 1]) / 2
                    anchor_y = y
                else:
                    anchor_x = box_xs[0]
                    anchor_y = y + BOX_H / 2
                _add_orthogonal_children_edges(layout, anchor_x, anchor_y, child_centers)

        return center_x

    cur_x = MARGIN
    start_y = MARGIN + BOX_H / 2
    for u in root_units:
        place_unit(u, cur_x, start_y)
        cur_x += u.width + H_GAP * 1.5

    _finalize_bounds(layout)
    return layout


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


def _finalize_bounds(layout: Layout) -> None:
    if not layout.nodes:
        layout.width = 0.0
        layout.height = 0.0
        return
    min_x = min(n.x for n in layout.nodes) - BOX_W / 2
    max_x = max(n.x for n in layout.nodes) + BOX_W / 2
    min_y = min(n.y for n in layout.nodes) - BOX_H / 2
    max_y = max(n.y for n in layout.nodes) + BOX_H / 2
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
    return layout_descendants(tree, root_ids)
