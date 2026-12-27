import ast
import re
import tomllib
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).parent.parent.parent.parent
PYPROJECT: Path = PROJECT_ROOT / "pyproject.toml"
TESTS_DIR: Path = PROJECT_ROOT / "app" / "tests"

BUILTIN_MARKERS: set[str] = {
    "parametrize",
    "skip",
    "skipif",
    "usefixtures",
    "tryfirst",
    "xfail",
}

_MARKER_RE: re.Pattern[str] = re.compile(r"^([a-z_][a-z0-9_]*)\s*:")


def get_registered_markers() -> set[str]:
    """Читает зарегистрированные маркеры из [tool.pytest.ini_options].markers."""
    with open(PYPROJECT, "rb") as f:
        config = tomllib.load(f)

    markers = (
        config.get("tool", {})
        .get("pytest", {})
        .get("ini_options", {})
        .get("markers", [])
    )

    registered: set[str] = set()
    for m in markers:
        if match := _MARKER_RE.match(m):
            registered.add(match.group(1))
    return registered


def get_used_markers() -> set[str]:
    """Сканирует app/tests/**/test_*.py (кроме meta/) и собирает все pytest.mark.*."""
    used: set[str] = set()
    for test_file in TESTS_DIR.rglob("test_*.py"):
        if "meta" in test_file.parts:
            continue
        tree = ast.parse(test_file.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and (
                    node.value.attr == "mark"
                    and isinstance(node.value.value, ast.Name)
                    and node.value.value.id == "pytest"
                )
            ):
                used.add(node.attr)
    return used - BUILTIN_MARKERS


def test_all_used_markers_are_registered() -> None:
    registered = get_registered_markers()
    used = get_used_markers()
    unregistered = used - registered
    assert not unregistered, (
        f"Используются, но не зарегистрированы маркеры: {sorted(unregistered)}\n"
        f"Добавьте их в [tool.pytest.ini_options].markers в pyproject.toml"
    )
