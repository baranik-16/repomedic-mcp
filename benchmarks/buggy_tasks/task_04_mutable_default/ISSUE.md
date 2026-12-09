# Issue: Task tags and metadata bleed across unrelated tasks and cloned templates

Users noticed state corruption in `task_registry.py`:
1. Creating a new `Task` without specifying `tags` or `metadata` causes tags/metadata added to one task to appear on other tasks created later.
2. Cloning a template task via `TaskRegistry.clone_task()` and mutating the clone's `tags` or `metadata` also mutates the original template.
3. Calling `add_tags()` with duplicate tags adds duplicates instead of preserving unique order.

Fix `task_registry.py` so all tests in `test_task_registry.py` pass without modifying the test suite.
