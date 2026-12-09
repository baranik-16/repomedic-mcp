"""Unit tests for dep_graph.py."""

import pytest
from dep_graph import CircularDependencyError, has_cycle, resolve_order


def test_diamond_dag_is_not_a_cycle():
    deps = {
        "app": ["api", "auth"],
        "api": ["core"],
        "auth": ["core"],
        "core": [],
    }
    assert has_cycle(deps) is False
    order = resolve_order(deps)
    assert set(order) == {"app", "api", "auth", "core"}
    assert order.index("core") < order.index("api")
    assert order.index("core") < order.index("auth")
    assert order.index("api") < order.index("app")
    assert order.index("auth") < order.index("app")


def test_direct_and_indirect_cycles_detected():
    assert has_cycle({"a": ["b"], "b": ["a"]}) is True
    assert has_cycle({"a": ["b"], "b": ["c"], "c": ["a"]}) is True
    assert has_cycle({"self": ["self"]}) is True

    with pytest.raises(CircularDependencyError):
        resolve_order({"a": ["b"], "b": ["c"], "c": ["b"]})


def test_implicit_leaf_dependencies_included():
    deps = {"web": ["http", "json"]}
    assert has_cycle(deps) is False
    order = resolve_order(deps)
    assert set(order) == {"web", "http", "json"}
    assert order.index("http") < order.index("web")
    assert order.index("json") < order.index("web")


def test_disconnected_components_with_cycle_in_second():
    deps = {
        "clean_a": ["clean_b"],
        "clean_b": [],
        "x": ["y"],
        "y": ["z"],
        "z": ["x"],
    }
    assert has_cycle(deps) is True


def test_empty_and_single_node_graphs():
    assert has_cycle({}) is False
    assert resolve_order({}) == []
    assert resolve_order({"solo": []}) == ["solo"]
