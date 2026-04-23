from __future__ import annotations

from pathlib import Path

from canshuxunyou.workflow import run_self_test
from conftest import make_work_dir


def test_workflow_synthetic() -> None:
    result = run_self_test(make_work_dir("workflow"), headless=True)
    assert result["Passed"] is True
    assert result["DetectedModule"] == "energy"
    assert result["GroupCount"] == 3
    assert result["LineMetricCount"] >= 6
    assert result["FigureCount"] >= 3
    assert result["TableCount"] >= 7
    assert Path(result["Dashboard"]).exists()
