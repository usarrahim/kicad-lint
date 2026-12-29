"""Minimal reader for the s-expressions KiCad stores its files in."""

from __future__ import annotations

import re
from typing import Any

Node = list[Any]
"""A list whose first item is the tag. Other items are strings or nested nodes."""

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)', re.DOTALL)
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_ESCAPED = {"n": "\n", "r": "\r", "t": "\t"}


class SExprError(ValueError):
    """The text is not a complete s-expression."""


def parse(text: str) -> Node:
    """Parse ``text`` and return its first top-level expression."""
    outer: Node = []
    current = outer
    stack: list[Node] = []
    for quoted, bracket, word in _TOKEN.findall(text):
        if word:
            current.append(word)
        elif bracket == "(":
            child: Node = []
            current.append(child)
            stack.append(current)
            current = child
        elif bracket:
            if not stack:
                raise SExprError("unexpected closing bracket")
            current = stack.pop()
        elif "\\" in quoted:
            current.append(_ESCAPE.sub(lambda m: _ESCAPED.get(m[1], m[1]), quoted))
        else:
            current.append(quoted)
    if stack:
        raise SExprError("the file ends in the middle of an expression")
    if not outer or not isinstance(outer[0], list) or not outer[0]:
        raise SExprError("no expression found")
    return outer[0]


def children(node: Node, tag: str) -> list[Node]:
    """All direct children of ``node`` with the given tag."""
    return [n for n in node if isinstance(n, list) and n and n[0] == tag]


def child(node: Node, tag: str) -> Node | None:
    """The first direct child of ``node`` with the given tag."""
    for n in node:
        if isinstance(n, list) and n and n[0] == tag:
            return n
    return None


def text_of(node: Node, tag: str, default: str = "") -> str:
    """The first value of the child ``tag``, for example ``(unit 1)`` gives ``"1"``."""
    found = child(node, tag)
    if found is None or len(found) < 2 or isinstance(found[1], list):
        return default
    return str(found[1])


def flag(node: Node, tag: str, default: bool = False) -> bool:
    """Read a yes/no value. KiCad 6 to 8 write some flags as a bare word instead."""
    for n in node[1:]:
        if n == tag:
            return True
        if isinstance(n, list) and n and n[0] == tag:
            return len(n) < 2 or n[1] in ("yes", "true")
    return default
