from contextvars import ContextVar

import pytest

_current_step: ContextVar[dict | None] = ContextVar("bdd_current_step", default=None)


@pytest.hookimpl
def pytest_bdd_before_step(request, feature, scenario, step, step_func):
    print(f"[BDD] before_step: {step.name} (line {getattr(step, 'line_number', None)})")
    _current_step.set(
        {
            "feature": getattr(feature, "filename", None),
            "scenario": scenario.name,
            "step_name": step.name,
            "line_number": getattr(step, "line_number", None),
            "keyword": getattr(step, "keyword", None),
        }
    )


@pytest.hookimpl
def pytest_bdd_after_step(request, feature, scenario, step, step_func, step_func_args):
    _current_step.set(None)


def _bdd_step_prefix() -> str:
    """Возвращает префикс с информацией о текущем BDD-шаге.

    Если хук ещё не сработал (или мы вне BDD-шага), возвращает пустую строку.
    """
    step = _current_step.get()
    if not step:
        return ""
    line = f":{step['line_number']}" if step.get("line_number") else ""
    feature = step.get("feature") or "feature"
    return (
        f"[{feature}{line}] "
        f"сценарий={step['scenario']!r}, "
        f"шаг={step['keyword'] or ''} {step['step_name']!r}\n"
    )
