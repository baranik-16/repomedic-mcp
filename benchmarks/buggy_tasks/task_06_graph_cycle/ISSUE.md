# Issue: Dependency resolver falsely reports cycles on diamond DAGs and emits wrong install order

Build-system users report two defects in `dep_graph.py`:
1. Valid diamond dependency graphs (where `app` depends on `auth` and `api`, and both depend on `core`) are rejected with `CircularDependencyError`.
2. `resolve_order()` returns packages in reverse order (dependents before their dependencies) and omits packages that are only referenced as dependencies.

Fix `dep_graph.py` so all tests in `test_dep_graph.py` pass without modifying the test suite.
