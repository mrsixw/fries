"""Enforce the module API contract described in AGENTS.md."""

import ast
from pathlib import Path

import pytest

SOURCE_ROOT = Path(__file__).resolve().parent.parent / "src"
PARSER_PACKAGE = "opening_hours"
PARSER_WRAPPER = SOURCE_ROOT / "fries" / "osm" / "hours.py"
TESTS_ROOT = Path(__file__).resolve().parent
MODULES = sorted(SOURCE_ROOT.rglob("*.py"))
TEST_MODULES = sorted(TESTS_ROOT.glob("*.py"))


def module_name(path: Path) -> str:
    parts = path.relative_to(SOURCE_ROOT).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def declared_all(tree: ast.Module) -> list[str] | None:
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            return [elt.value for elt in node.value.elts]
    return None


@pytest.mark.parametrize("path", MODULES, ids=module_name)
def test_module_declares_all_and_only_public_names(path):
    names = declared_all(ast.parse(path.read_text()))
    assert names is not None, f"{module_name(path)} has no __all__"
    assert not [n for n in names if n.startswith("_")]


@pytest.mark.parametrize(
    "path",
    [*MODULES, *TEST_MODULES],
    ids=lambda p: p.relative_to(SOURCE_ROOT.parent).as_posix(),
)
def test_imports_from_fries_use_exported_public_names(path):
    """Applies to the tests as well: they use the public API like any caller."""
    exports = {module_name(p): declared_all(ast.parse(p.read_text())) for p in MODULES}
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("fries"):
            for alias in node.names:
                assert not alias.name.startswith("_"), alias.name
                assert alias.name in (
                    exports.get(node.module) or []
                ), f"{node.module} does not export {alias.name}"


@pytest.mark.parametrize("path", MODULES, ids=module_name)
def test_only_the_hours_wrapper_imports_the_parser(path):
    if path == PARSER_WRAPPER:
        return
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] != PARSER_PACKAGE for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != PARSER_PACKAGE
