"""Unit tests for task_registry.py."""

import pytest
from task_registry import Task, TaskRegistry


def test_tasks_do_not_share_default_tags_or_metadata():
    t1 = Task("t1", "First")
    t2 = Task("t2", "Second")
    t1.add_tags("urgent")
    t1.metadata["owner"] = "alice"

    assert t1.tags == ["urgent"]
    assert t2.tags == []
    assert t2.metadata == {}


def test_registry_create_task_isolation():
    reg = TaskRegistry()
    a = reg.create_task("a", "Alpha")
    b = reg.create_task("b", "Beta")
    a.add_tags("backend", "p0")
    a.metadata["retries"] = 3

    assert b.tags == []
    assert b.metadata == {}
    assert [t.task_id for t in reg.find_by_tag("p0")] == ["a"]


def test_clone_task_is_deep_copy():
    reg = TaskRegistry()
    template = reg.create_task(
        "tmpl",
        "Deploy Pipeline",
        tags=["ops"],
        metadata={"steps": ["build", "test"], "env": {"region": "us-east"}},
    )
    clone = reg.clone_task("tmpl", "deploy-1", new_title="Deploy #1")
    clone.add_tags("prod")
    clone.metadata["steps"].append("release")
    clone.metadata["env"]["region"] = "eu-west"

    assert template.tags == ["ops"]
    assert template.metadata["steps"] == ["build", "test"]
    assert template.metadata["env"]["region"] == "us-east"
    assert clone.title == "Deploy #1"


def test_add_tags_deduplicates_preserving_order():
    t = Task("t1", "Dedup", tags=["a", "b"])
    t.add_tags("b", "c", "a", "d")
    assert t.tags == ["a", "b", "c", "d"]


def test_caller_list_mutation_does_not_leak_and_duplicate_id_raises():
    external_tags = ["init"]
    reg = TaskRegistry()
    task = reg.create_task("x", "External", tags=external_tags)
    external_tags.append("mutated-outside")
    assert task.tags == ["init"]

    with pytest.raises(ValueError):
        reg.create_task("x", "Duplicate")
