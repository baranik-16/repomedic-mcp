"""Directed dependency graph cycle detection and topological install order."""

from __future__ import annotations


class CircularDependencyError(ValueError):
    """Raised when a directed cycle exists in the dependency graph."""


def has_cycle(deps: dict[str, list[str]]) -> bool:
    """Return True iff the directed dependency graph contains a cycle.

    ``deps[pkg]`` lists packages that ``pkg`` depends on (edges ``pkg -> dep``).
    Nodes appearing only in dependency lists are valid leaf nodes with no dependencies.
    """
    visited: set[str] = set()

    def dfs(node: str) -> bool:
        if node in visited:
            return True
        visited.add(node)
        for dep in deps.get(node, []):
            if dfs(dep):
                return True
        return False

    for pkg in deps:
        if pkg not in visited and dfs(pkg):
            return True
    return False


def resolve_order(deps: dict[str, list[str]]) -> list[str]:
    """Return a valid installation order where every dependency appears before its dependents.

    Raises ``CircularDependencyError`` if a cycle exists.
    For determinism, nodes and edges are traversed in sorted order.
    """
    if has_cycle(deps):
        raise CircularDependencyError("Circular dependency detected")

    order: list[str] = []
    visited: set[str] = set()

    def dfs(node: str) -> None:
        if node in visited:
            return
        visited.add(node)
        order.append(node)
        for dep in sorted(deps.get(node, [])):
            dfs(dep)

    for pkg in sorted(deps.keys()):
        dfs(pkg)

    return order
