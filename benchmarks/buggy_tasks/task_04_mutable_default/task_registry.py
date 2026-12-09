"""In-memory task registry with templates and metadata tagging."""

from __future__ import annotations

from typing import Any


class Task:
    """Represents a trackable work item."""

    def __init__(
        self,
        task_id: str,
        title: str,
        tags: list[str] = [],
        metadata: dict[str, Any] = {},
    ) -> None:
        self.task_id = task_id
        self.title = title
        self.tags = tags
        self.metadata = metadata

    def add_tags(self, *new_tags: str) -> None:
        """Append unique tags while preserving insertion order."""
        for tag in new_tags:
            self.tags.append(tag)


class TaskRegistry:
    """Stores tasks and allows cloning tasks from existing templates."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    def create_task(
        self,
        task_id: str,
        title: str,
        tags: list[str] = [],
        metadata: dict[str, Any] = {},
    ) -> Task:
        if task_id in self._tasks:
            raise ValueError(f"Task '{task_id}' already exists")
        task = Task(task_id=task_id, title=title, tags=tags, metadata=metadata)
        self._tasks[task_id] = task
        return task

    def get(self, task_id: str) -> Task:
        if task_id not in self._tasks:
            raise KeyError(f"Task '{task_id}' not found")
        return self._tasks[task_id]

    def clone_task(self, source_id: str, new_id: str, new_title: str | None = None) -> Task:
        """Create an independent deep copy of an existing task under ``new_id``."""
        if new_id in self._tasks:
            raise ValueError(f"Task '{new_id}' already exists")
        src = self.get(source_id)
        cloned = Task(
            task_id=new_id,
            title=new_title if new_title is not None else src.title,
            tags=src.tags,
            metadata=src.metadata.copy(),
        )
        self._tasks[new_id] = cloned
        return cloned

    def find_by_tag(self, tag: str) -> list[Task]:
        return [task for task in self._tasks.values() if tag in task.tags]
