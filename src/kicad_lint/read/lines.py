"""Finds out which wires of a sheet belong together."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from .sch_file import Point


class Groups:
    """Union-find over integers."""

    def __init__(self) -> None:
        self.parent: list[int] = []

    def new(self) -> int:
        self.parent.append(len(self.parent))
        return len(self.parent) - 1

    def find(self, node: int) -> int:
        parent = self.parent
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    def join(self, a: int, b: int) -> None:
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


class Lines:
    """Finds the wires that pass through a point."""

    def __init__(self, segments: Iterable[tuple[Point, Point]]) -> None:
        self.horizontal: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        self.vertical: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        self.sloped: list[tuple[Point, Point, int]] = []
        for index, ((x1, y1), (x2, y2)) in enumerate(segments):
            if y1 == y2:
                self.horizontal[y1].append((min(x1, x2), max(x1, x2), index))
            elif x1 == x2:
                self.vertical[x1].append((min(y1, y2), max(y1, y2), index))
            else:
                self.sloped.append(((x1, y1), (x2, y2), index))

    def through(self, point: Point) -> list[int]:
        x, y = point
        found = [i for low, high, i in self.horizontal.get(y, ()) if low <= x <= high]
        found += [i for low, high, i in self.vertical.get(x, ()) if low <= y <= high]
        for (x1, y1), (x2, y2), i in self.sloped:
            if min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
                length = max(abs(x2 - x1), abs(y2 - y1))
                if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) <= length:
                    found.append(i)
        return found
