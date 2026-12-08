"""Layout-Engine: berechnet Positionen für Nachfahren- und Ahnenbaum.

Reine Logik (ohne GUI), damit sie testbar ist. Koordinaten sind die
Mittelpunkte der Personen-Boxen; Breite/Höhe der Boxen kommen aus dem
Theme.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import FamilyTree

BOX_W = 190.0
BOX_H = 64.0
H_GAP = 30.0       # horizontaler Abstand zwischen Boxen
COUPLE_GAP = 16.0  # Abstand zwischen Partner-Boxen
V_GAP = 70.0       # vertikaler Abstand zwischen Generationen


@dataclass
class Node:
    x: float
    y: float
    person_id: str
    partner_id: str | None = None  # bei Paar-Knoten: zweite Person rechts daneben


@dataclass
class Edge:
    x1: float
    y1: float
    x2: float
    y2: float
    kind: str = "line"  # "line" | "couple" | "child"


@dataclass
class Layout:
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0

    def node_map(self) -> dict[str, Node]:
        return {n.person_id: n for n in self.nodes}


def _couple_width() -> float:
    return 2 * BOX_W + COUPLE_GAP


def layout_descendants(tree: FamilyTree, root_ids: list[str]) -> Layout:
    """Nachfahrenbaum: Wurzeln oben, Kinder darunter (Paare nebeneinander)."""
    layout = Layout()
    if not root_ids:
        return layout

    pos: dict[str, float] = {}  # person_id -> center-x der Einheit
    placed: set[str] = set()
    y_level: dict[str, float] = {}

    def unit_of(pid: str) -> list[str]:
        """Liefert die Personen der Anzeige-Einheit (Person + Partner mit Kindern)."""
        for fam in tree.families_with_children(pid):
            others = [p for p in fam.partner_ids if p != pid]
            return [pid] + others
        return [pid]

    def subtree_width(unit: list[str]) -> float:
        pid = unit[0]
        child_units: list[list[str]] = []
        for fam in tree.families_with_children(pid):
            for cid in fam.child_ids:
                if cid in tree.persons and cid not in placed:
                    child_units.append(unit_of(cid))
        if not child_units:
            return max(BOX_W * len(unit) + COUPLE_GAP * (len(unit) - 1), BOX_W)
        total = sum(subtree_width(cu) for cu in child_units)
        total += H_GAP * (len(child_units) - 1)
        return max(total, BOX_W * len(unit) + COUPLE_GAP * (len(unit) - 1))

    def place(unit: list[str], center_x: float, y: float) -> None:
        width = BOX_W * len(unit) + COUPLE_GAP * (len(unit) - 1)
        x = center_x - width / 2 + BOX_W / 2
        for i, pid in enumerate(unit):
            partner = unit[1] if i == 0 and len(unit) > 1 else (unit[0] if i == 1 else None)
            layout.nodes.append(Node(x=x, y=y, person_id=pid,
                                     partner_id=partner if i == 0 else None))
            pos[pid] = x
            y_level[pid] = y
            placed.add(pid)
            x += BOX_W + COUPLE_GAP
        if len(unit) > 1:
            layout.edges.append(Edge(pos[unit[0]], y, pos[unit[1]], y, kind="couple"))
        pid = unit[0]
        child_units = [unit_of(cid) for fam in tree.families_with_children(pid)
                       for cid in fam.child_ids if cid in tree.persons and cid not in placed]
        if child_units:
            total = sum(subtree_width(cu) for cu in child_units) + H_GAP * (len(child_units) - 1)
            cx = center_x - total / 2
            child_y = y + BOX_H / 2 + V_GAP
            for cu in child_units:
                w = subtree_width(cu)
                place(cu, cx + w / 2, child_y)
                layout.edges.append(Edge(center_x, y + BOX_H / 2,
                                         cx + w / 2, child_y - BOX_H / 2, kind="child"))
                cx += w + H_GAP

    total = sum(subtree_width(unit_of(r)) for r in root_ids if r in tree.persons)
    total += H_GAP * max(0, len([r for r in root_ids if r in tree.persons]) - 1)
    cx = total / 2
    for r in root_ids:
        if r not in tree.persons or r in placed:
            continue
        w = subtree_width(unit_of(r))
        place(unit_of(r), cx + w / 2, BOX_H / 2 + 20)
        cx += w + H_GAP

    if layout.nodes:
        xs = [n.x for n in layout.nodes]
        ys = [n.y for n in layout.nodes]
        layout.width = max(xs) - min(xs) + BOX_W
        layout.height = max(ys) - min(ys) + BOX_H
    return layout


def layout_ancestors(tree: FamilyTree, person_id: str, max_generations: int = 8) -> Layout:
    """Ahnenbaum: Startperson unten, Eltern darüber (Vater links, Mutter rechts)."""
    layout = Layout()
    if person_id not in tree.persons:
        return layout

    def place(pid: str, center_x: float, y: float, gen: int) -> float:
        """Platziert Person und rekursiv die Eltern. Gibt die nötige Breite zurück."""
        layout.nodes.append(Node(x=center_x, y=y, person_id=pid))
        if gen >= max_generations:
            return BOX_W
        parents = tree.parents(pid)
        father = next((p for p in parents if p.gender == "m"), parents[0] if parents else None)
        mother = next((p for p in parents if p.gender == "f"), None)
        if father is None and mother is not None:
            father, mother = mother, None
        kids = [p for p in (father, mother) if p is not None]
        if not kids:
            return BOX_W
        child_y = y - BOX_H / 2 - V_GAP
        widths = [place(p.id, 0, child_y, gen + 1) for p in kids]
        total = sum(widths) + H_GAP * (len(kids) - 1)
        x = center_x - total / 2
        for p, w in zip(kids, widths):
            node = next(n for n in layout.nodes if n.person_id == p.id)
            node.x = x + w / 2
            layout.edges.append(Edge(center_x, y - BOX_H / 2, node.x, child_y + BOX_H / 2, kind="child"))
            x += w + H_GAP
        return max(total, BOX_W)

    w = place(person_id, 0, 0, 0)
    min_x = min(n.x for n in layout.nodes)
    max_x = max(n.x for n in layout.nodes)
    min_y = min(n.y for n in layout.nodes)
    max_y = max(n.y for n in layout.nodes)
    dx = BOX_W / 2 + 20 - min_x
    dy = -(max_y + BOX_H / 2 + 20)
    for n in layout.nodes:
        n.x += dx
        n.y += dy
    for e in layout.edges:
        e.x1 += dx
        e.y1 += dy
        e.x2 += dx
        e.y2 += dy
    layout.width = max_x - min_x + BOX_W
    layout.height = max_y - min_y + BOX_H
    layout.width = w
    return layout


def layout_for_view(tree: FamilyTree, root_ids: list[str], view: str,
                    focus_id: str | None = None) -> Layout:
    if view == "ancestors" and focus_id:
        return layout_ancestors(tree, focus_id)
    return layout_descendants(tree, root_ids)
