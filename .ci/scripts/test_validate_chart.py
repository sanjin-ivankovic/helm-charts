"""
Unit tests for validate_chart.py

Tests the chart validation logic including:
- Helm lint execution
- Template rendering
- kubeconform schema check
- Error handling
"""

from pathlib import Path
from unittest.mock import patch

import pytest  # type: ignore

# Import the module under test
import validate_chart  # type: ignore


@pytest.fixture(autouse=True)
def kubeconform(monkeypatch):
    """Answers kubeconform (and any other direct run) with success."""
    monkeypatch.setenv("KUBECONFORM_KUBERNETES_VERSION", "1.2.3")
    with patch("validate_chart.CommandRunner.run", return_value=(0, "", "")) as run:
        yield run


def _validator(charts_dir: Path) -> validate_chart.ChartValidator:
    return validate_chart.ChartValidator(charts_dir=str(charts_dir))


class TestChartValidator:
    """Tests for ChartValidator.validate_chart()."""

    def test_success_lints_renders_and_checks_schemas(self, make_chart, tmp_path, kubeconform):
        chart = str(make_chart(tmp_path, "my-chart"))
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm", return_value=(0, "kind: A", "")) as helm:
            assert v.validate_chart("my-chart") is True
        # --strict as in `make lint`: CI must not be laxer than the local gate.
        assert [c.args for c in helm.call_args_list] == [
            ("lint", chart, "--strict"),
            ("template", "test-release", chart),
        ]
        kubeconform.assert_called_once_with(
            ["kubeconform", "-strict", "-summary", "-kubernetes-version", "1.2.3", "-"],
            stdin="kind: A")

    def test_schema_failure(self, make_chart, tmp_path, kubeconform, caplog):
        make_chart(tmp_path, "my-chart")
        kubeconform.return_value = (1, "Deployment app is invalid", "")
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm", return_value=(0, "", "")):
            assert v.validate_chart("my-chart") is False
        assert "Deployment app is invalid" in caplog.text

    def test_missing_kubernetes_version_fails(self, make_chart, tmp_path, monkeypatch, caplog):
        make_chart(tmp_path, "my-chart")
        monkeypatch.delenv("KUBECONFORM_KUBERNETES_VERSION")
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm", return_value=(0, "", "")):
            assert v.validate_chart("my-chart") is False
        assert "KUBECONFORM_KUBERNETES_VERSION is not set" in caplog.text

    def test_lint_failure_stops_before_rendering(self, make_chart, tmp_path):
        make_chart(tmp_path, "my-chart")
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm", return_value=(1, "", "x")) as helm:
            assert v.validate_chart("my-chart") is False
        assert helm.call_count == 1

    def test_template_failure(self, make_chart, tmp_path):
        make_chart(tmp_path, "my-chart")
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm",
                          side_effect=[(0, "", ""), (1, "", "x")]) as helm:
            assert v.validate_chart("my-chart") is False
        assert helm.call_count == 2

    def test_chart_not_found(self, tmp_path):
        assert _validator(tmp_path).validate_chart("ghost") is False

    def test_name_mismatch(self, make_chart, tmp_path, caplog):
        """A directory name that differs from the Chart.yaml name fails."""
        make_chart(tmp_path, "my-chart", name="different-name")
        v = _validator(tmp_path)
        with patch.object(v.cmd_runner, "run_helm", return_value=(0, "", "")) as helm:
            assert v.validate_chart("my-chart") is False
        helm.assert_not_called()
        assert "doesn't match" in caplog.text


def test_main_success(make_chart, tmp_path):
    """Test main function with successful validation."""
    charts_dir = tmp_path / "charts"
    make_chart(charts_dir, "test-chart")

    with patch("validate_chart.CommandRunner.run_helm") as mock_helm:
        mock_helm.return_value = (0, "Success", "")

        with patch(
            "sys.argv",
            ["validate_chart.py", "test-chart", "--charts-dir", str(charts_dir)],
        ):
            with pytest.raises(SystemExit) as exc_info:
                validate_chart.main()

            assert exc_info.value.code == 0


def test_main_failure(make_chart, tmp_path):
    """Test main function with validation failure."""
    charts_dir = tmp_path / "charts"
    make_chart(charts_dir, "test-chart")

    with patch("validate_chart.CommandRunner.run_helm") as mock_helm:
        mock_helm.return_value = (1, "", "Error")

        with patch(
            "sys.argv",
            ["validate_chart.py", "test-chart", "--charts-dir", str(charts_dir)],
        ):
            with pytest.raises(SystemExit) as exc_info:
                validate_chart.main()

            assert exc_info.value.code == 1


# --------------------------------------------------------------------------
# Additional tests filling coverage gaps
# --------------------------------------------------------------------------


class TestValidateChartInternalSteps:
    """Failure branches of the private _run_lint and _test_rendering."""

    def test_lint_failure_logs_stderr(
        self, make_chart, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ):
        charts_dir = tmp_path / "charts"
        make_chart(charts_dir, "broken")

        v = validate_chart.ChartValidator(charts_dir=str(charts_dir))
        with patch.object(v.cmd_runner, "run_helm",
                          return_value=(1, "lint stdout", "lint stderr")):
            ok = v._run_lint(charts_dir / "broken")
        assert ok is False
        # Lint failure path logs both stdout and stderr.
        joined = "\n".join(r.message for r in caplog.records)
        assert "lint stdout" in joined
        assert "lint stderr" in joined

    def test_rendering_failure_logs_stderr(
        self, make_chart, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ):
        charts_dir = tmp_path / "charts"
        make_chart(charts_dir, "broken")

        v = validate_chart.ChartValidator(charts_dir=str(charts_dir))
        with patch.object(v.cmd_runner, "run_helm",
                          return_value=(1, "", "template error")):
            rendered = v._test_rendering(charts_dir / "broken")
        assert rendered is None
        assert any("template error" in r.message for r in caplog.records)


class TestMainInputFileEdges:
    def test_missing_input_file_exits_failure(self, tmp_path: Path):
        with patch("sys.argv",
                   ["validate_chart.py", "--input-file",
                    str(tmp_path / "nope.txt"),
                    "--charts-dir", str(tmp_path)]):
            with pytest.raises(SystemExit) as exc:
                validate_chart.main()
        assert exc.value.code == 1

    def test_empty_input_file_exits_success(self, tmp_path: Path):
        input_file = tmp_path / "empty.txt"
        input_file.write_text("")
        with patch("sys.argv",
                   ["validate_chart.py", "--input-file", str(input_file),
                    "--charts-dir", str(tmp_path)]):
            with pytest.raises(SystemExit) as exc:
                validate_chart.main()
        assert exc.value.code == 0

    def test_input_file_with_charts_runs_validation(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        make_chart(charts_dir, "alpha")
        make_chart(charts_dir, "beta")
        input_file = tmp_path / "list.txt"
        input_file.write_text("alpha\nbeta\n")
        with patch("validate_chart.CommandRunner.run_helm",
                   return_value=(0, "", "")):
            with patch("sys.argv",
                       ["validate_chart.py",
                        "--input-file", str(input_file),
                        "--charts-dir", str(charts_dir)]):
                with pytest.raises(SystemExit) as exc:
                    validate_chart.main()
        assert exc.value.code == 0

    def test_neither_chart_name_nor_input_file_errors(self, tmp_path: Path):
        # argparse.error() raises SystemExit(2)
        with patch("sys.argv",
                   ["validate_chart.py",
                    "--charts-dir", str(tmp_path)]):
            with pytest.raises(SystemExit) as exc:
                validate_chart.main()
        # argparse exits with code 2.
        assert exc.value.code == 2
