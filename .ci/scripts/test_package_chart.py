"""Tests for package_chart.py.

ChartPackager:
  - _package_chart: helm package
  - package_chart: full flow (lookup, package, verify .tgz)
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

import pytest

import package_chart


# --------------------------------------------------------------------------
# _package_chart (private helper)
# --------------------------------------------------------------------------


class TestPackageChartInternal:
    def test_success(self, tmp_path: Path):
        p = package_chart.ChartPackager(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run_helm", return_value=(0, "ok", "")):
            assert p._package_chart(tmp_path) is True

    def test_failure(self, tmp_path: Path, caplog: pytest.LogCaptureFixture):
        p = package_chart.ChartPackager(charts_dir=str(tmp_path))
        with caplog.at_level(logging.ERROR):
            with patch.object(p.cmd_runner, "run_helm",
                              return_value=(1, "helm-out-text", "helm-err-text")):
                assert p._package_chart(tmp_path) is False
        text = "\n".join(r.message for r in caplog.records)
        assert "helm-out-text" in text
        assert "helm-err-text" in text


# --------------------------------------------------------------------------
# package_chart full flow
# --------------------------------------------------------------------------


class TestPackageChartFlow:
    def test_chart_not_found(self, tmp_path: Path):
        p = package_chart.ChartPackager(
            charts_dir=str(tmp_path / "charts"),
            packages_dir=str(tmp_path / "pkgs"),
        )
        assert p.package_chart("ghost") is False

    def test_packages_chart(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")

        p = package_chart.ChartPackager(
            charts_dir=str(charts_dir), packages_dir=str(pkgs_dir)
        )

        # helm package "creates" the package — simulate by having the
        # patched run_helm side-effect actually write the tarball.
        def fake_helm(*args, **kwargs):
            pkgs_dir.mkdir(parents=True, exist_ok=True)
            (pkgs_dir / "alpha-1.0.0.tgz").write_bytes(b"\x1f\x8b")
            return (0, "ok", "")

        with patch.object(p.cmd_runner, "run_helm",
                          side_effect=fake_helm) as mock:
            assert p.package_chart("alpha") is True
        mock.assert_called_once_with(
            "package", str(charts_dir / "alpha"), "-d", str(pkgs_dir)
        )

    def test_package_failure(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        p = package_chart.ChartPackager(
            charts_dir=str(charts_dir), packages_dir=str(pkgs_dir)
        )
        with patch.object(p.cmd_runner, "run_helm",
                          return_value=(1, "", "package err")):
            assert p.package_chart("alpha") is False

    def test_missing_tgz_after_helm_success_returns_false(
        self, make_chart, tmp_path: Path
    ):
        """helm package returns 0 but the .tgz file isn't there for some reason.
        The verify step should catch it."""
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        p = package_chart.ChartPackager(
            charts_dir=str(charts_dir), packages_dir=str(pkgs_dir)
        )
        # helm returns success but doesn't actually create the .tgz.
        with patch.object(p.cmd_runner, "run_helm", return_value=(0, "", "")):
            assert p.package_chart("alpha") is False


# --------------------------------------------------------------------------
# main()
# --------------------------------------------------------------------------


class TestMain:
    def test_neither_arg_errors(self, tmp_path: Path):
        with patch("sys.argv",
                   ["package_chart.py", "--charts-dir", str(tmp_path)]):
            with pytest.raises(SystemExit) as exc:
                package_chart.main()
        assert exc.value.code == 2

    def test_missing_input_file_exits_failure(self, tmp_path: Path):
        with patch("sys.argv",
                   ["package_chart.py", "--input-file",
                    str(tmp_path / "nope")]):
            with pytest.raises(SystemExit) as exc:
                package_chart.main()
        assert exc.value.code == 1

    def test_empty_input_file_exits_success(self, tmp_path: Path):
        f = tmp_path / "empty.txt"
        f.write_text("")
        with patch("sys.argv",
                   ["package_chart.py", "--input-file", str(f)]):
            with pytest.raises(SystemExit) as exc:
                package_chart.main()
        assert exc.value.code == 0

    def test_single_chart_success(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")

        def fake_helm(*args, **kwargs):
            pkgs_dir.mkdir(parents=True, exist_ok=True)
            (pkgs_dir / "alpha-1.0.0.tgz").write_bytes(b"\x1f\x8b")
            return (0, "", "")

        with patch("package_chart.CommandRunner.run_helm",
                   side_effect=fake_helm):
            with patch("sys.argv",
                       ["package_chart.py", "alpha",
                        "--charts-dir", str(charts_dir),
                        "--packages-dir", str(pkgs_dir),
                        "--verbose"]):
                with pytest.raises(SystemExit) as exc:
                    package_chart.main()
        assert exc.value.code == 0

    def test_input_file_with_failure(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        f = tmp_path / "list.txt"
        f.write_text("alpha\n")

        with patch("package_chart.CommandRunner.run_helm",
                   return_value=(1, "", "err")):
            with patch("sys.argv",
                       ["package_chart.py", "--input-file", str(f),
                        "--charts-dir", str(charts_dir),
                        "--packages-dir", str(pkgs_dir)]):
                with pytest.raises(SystemExit) as exc:
                    package_chart.main()
        assert exc.value.code == 1
