"""B28: a fresh checkout can run both test suites in CI."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
REQUIREMENTS = ROOT / "requirements-test.txt"


def test_workflow_exists_and_targets_push_and_pr():
    text = WORKFLOW.read_text()
    assert "push:" in text
    assert "pull_request:" in text
    assert "workflow_dispatch:" in text


def test_workflow_installs_test_requirements_including_gui_and_http():
    text = WORKFLOW.read_text()
    assert "pip install -r requirements-test.txt" in text
    requirements = REQUIREMENTS.read_text()
    assert "aiohttp" in requirements
    assert "PySide6" in requirements


def test_workflow_runs_pytest_offscreen():
    text = WORKFLOW.read_text()
    assert "QT_QPA_PLATFORM: offscreen" in text
    assert "python -m pytest" in text


def test_workflow_runs_node_tests():
    text = WORKFLOW.read_text()
    assert "node --test tests/*.mjs tests/web/*.mjs" in text
    assert "jsdom" in text
