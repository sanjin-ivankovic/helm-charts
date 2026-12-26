"""Tests for publish_chart.py.

ChartPublisher orchestrates:
  - chart_version_exists() — `helm show chart` probe for idempotency
  - publish_chart() — full happy path with idempotent skip
  - _push_to_registry() — `helm push` + error logging
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

import pytest

import publish_chart


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _make_package(packages_dir: Path, chart_name: str, version: str) -> Path:
    """Create a fake tarball just so the path exists."""
    packages_dir.mkdir(parents=True, exist_ok=True)
    pkg = packages_dir / f"{chart_name}-{version}.tgz"
    pkg.write_bytes(b"\x1f\x8b\x08\x00")  # gzip magic header
    return pkg


# helm's stderr for a chart or version the registry does not have.
NOT_FOUND = (
    1,
    "",
    'Error: failed to perform "FetchReference" on source: '
    "reg.test/team/charts/alpha:1.0.0: not found\n",
)


# --------------------------------------------------------------------------
# registry_path
# --------------------------------------------------------------------------


class TestRegistryPath:
    @pytest.mark.parametrize("value", ["gitlab.example.com/group/project", ""])
    def test_ignores_ci_registry_image(self, monkeypatch: pytest.MonkeyPatch, value: str):
        # GitLab predefines CI_REGISTRY_IMAGE to its own registry; set or blank,
        # it must never redirect the push.
        monkeypatch.setenv("CI_REGISTRY_IMAGE", value)
        monkeypatch.setenv("REGISTRY_HOST", "harbor.example.com")
        monkeypatch.setenv("REGISTRY_OWNER", "homelab")
        monkeypatch.setenv("REGISTRY_PROJECT", "helm-charts")
        assert publish_chart.registry_path() == "harbor.example.com/example-org/helm-charts"

    def test_falls_back_to_default(self, monkeypatch: pytest.MonkeyPatch):
        for v in ("CI_REGISTRY_IMAGE", "REGISTRY_HOST", "REGISTRY_OWNER",
                  "REGISTRY_PROJECT"):
            monkeypatch.delenv(v, raising=False)
        assert publish_chart.registry_path() == "registry.example.com/example-org/helm-charts"

    def test_custom_host_owner_project(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("CI_REGISTRY_IMAGE", raising=False)
        monkeypatch.setenv("REGISTRY_HOST", "registry.test")
        monkeypatch.setenv("REGISTRY_OWNER", "myorg")
        monkeypatch.setenv("REGISTRY_PROJECT", "charts")
        assert publish_chart.registry_path() == "registry.test/myorg/charts"


# --------------------------------------------------------------------------
# chart_version_exists — wraps `helm show chart`
# --------------------------------------------------------------------------


class TestChartVersionExists:
    def test_returns_true_when_helm_succeeds(self, tmp_path: Path):
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run_helm", return_value=(0, "found", "")):
            assert p.chart_version_exists("reg.test/team/charts",
                                          "alpha", "1.0.0") is True

    def test_returns_false_when_helm_fails(self, tmp_path: Path):
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run_helm", return_value=NOT_FOUND):
            assert p.chart_version_exists("reg.test/team/charts",
                                          "alpha", "1.0.0") is False

    def test_registry_error_raises(self, tmp_path: Path):
        # Anything but "not found" (auth, network, 5xx) must not read as
        # "missing", or the publish pushes over a version that may exist.
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        err = (1, "", 'Error: failed to perform "FetchReference": unauthorized\n')
        with patch.object(p.cmd_runner, "run_helm", return_value=err):
            with pytest.raises(publish_chart.RegistryError, match="unauthorized"):
                p.chart_version_exists("reg.test/team/charts", "alpha", "1.0.0")

    def test_uses_correct_helm_args(self, tmp_path: Path):
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run_helm") as mock:
            mock.return_value = (0, "", "")
            p.chart_version_exists("reg.test/team", "myapp", "2.0.0")
        args, kwargs = mock.call_args
        # Verify the positional helm args: show chart oci://reg.test/team/myapp
        # --version 2.0.0
        assert args[0] == "show"
        assert args[1] == "chart"
        assert "oci://reg.test/team/myapp" in args
        assert "2.0.0" in args


# --------------------------------------------------------------------------
# publish_chart (full flow)
# --------------------------------------------------------------------------


class TestPublishChart:
    def test_chart_not_found_returns_false(self, tmp_path: Path,
                                           caplog: pytest.LogCaptureFixture):
        # No chart exists at all.
        p = publish_chart.ChartPublisher(
            charts_dir=str(tmp_path / "charts"),
            packages_dir=str(tmp_path / "pkgs"),
        )
        with caplog.at_level(logging.ERROR):
            assert p.publish_chart("ghost") is False

    def test_missing_package_returns_false(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        make_chart(charts_dir, "alpha", version="1.0.0")
        p = publish_chart.ChartPublisher(
            charts_dir=str(charts_dir),
            packages_dir=str(tmp_path / "pkgs"),  # empty, no .tgz
        )
        with patch.object(p.cmd_runner, "run_helm", return_value=(0, "", "")):
            assert p.publish_chart("alpha") is False

    def test_idempotent_skip_when_version_exists(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        _make_package(pkgs_dir, "alpha", "1.0.0")
        p = publish_chart.ChartPublisher(
            charts_dir=str(charts_dir),
            packages_dir=str(pkgs_dir),
        )
        with patch.object(p.cmd_runner, "run_helm") as mock:
            # chart_version_exists() → True; never attempts push.
            mock.return_value = (0, "", "")
            assert p.publish_chart("alpha") is True
            # `helm show chart` was called once; `helm push` was NOT.
            push_calls = [c for c in mock.call_args_list
                          if c.args and c.args[0] == "push"]
            assert push_calls == []

    def test_push_when_version_missing(
        self, make_chart, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("REGISTRY_HOST", "reg.test")
        monkeypatch.setenv("REGISTRY_OWNER", "team")
        monkeypatch.setenv("REGISTRY_PROJECT", "charts")
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        pkg = _make_package(pkgs_dir, "alpha", "1.0.0")
        p = publish_chart.ChartPublisher(
            charts_dir=str(charts_dir),
            packages_dir=str(pkgs_dir),
        )
        # show chart → 1 (not found); push → 0 (success).
        with patch.object(p.cmd_runner, "run_helm",
                          side_effect=[NOT_FOUND, (0, "ok", "")]) as mock:
            assert p.publish_chart("alpha") is True
        show, push = mock.call_args_list
        assert show.args[0] == "show"
        assert push.args == ("push", str(pkg), "oci://reg.test/team/charts", "--debug")

    def test_push_failure_returns_false(
        self, make_chart, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        _make_package(pkgs_dir, "alpha", "1.0.0")
        p = publish_chart.ChartPublisher(
            charts_dir=str(charts_dir),
            packages_dir=str(pkgs_dir),
        )
        with caplog.at_level(logging.ERROR):
            with patch.object(p.cmd_runner, "run_helm",
                              side_effect=[NOT_FOUND, (1, "", "auth failed")]):
                assert p.publish_chart("alpha") is False
        # Error log includes the actionable hints.
        joined = "\n".join(r.message for r in caplog.records)
        assert "auth failed" in joined
        assert "helm registry login" in joined


# --------------------------------------------------------------------------
# main()
# --------------------------------------------------------------------------


class TestMain:
    def test_neither_arg_errors(self, tmp_path: Path):
        with patch("sys.argv",
                   ["publish_chart.py", "--charts-dir", str(tmp_path)]):
            with pytest.raises(SystemExit) as exc:
                publish_chart.main()
        assert exc.value.code == 2  # argparse error

    def test_missing_input_file_exits_failure(self, tmp_path: Path):
        with patch("sys.argv",
                   ["publish_chart.py", "--input-file",
                    str(tmp_path / "nope.txt")]):
            with pytest.raises(SystemExit) as exc:
                publish_chart.main()
        assert exc.value.code == 1

    def test_empty_input_file_exits_success(self, tmp_path: Path):
        f = tmp_path / "empty.txt"
        f.write_text("")
        with patch("sys.argv", ["publish_chart.py", "--input-file", str(f)]):
            with pytest.raises(SystemExit) as exc:
                publish_chart.main()
        assert exc.value.code == 0

    def test_single_chart_success(
        self, make_chart, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.delenv("CI_REGISTRY_IMAGE", raising=False)
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        _make_package(pkgs_dir, "alpha", "1.0.0")
        with patch("publish_chart.CommandRunner.run_helm",
                   side_effect=[NOT_FOUND, (0, "", "")]):
            with patch("sys.argv",
                       ["publish_chart.py", "alpha",
                        "--charts-dir", str(charts_dir),
                        "--packages-dir", str(pkgs_dir)]):
                with pytest.raises(SystemExit) as exc:
                    publish_chart.main()
        assert exc.value.code == 0

    def test_input_file_with_failure_exits_1(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        _make_package(pkgs_dir, "alpha", "1.0.0")
        f = tmp_path / "list.txt"
        f.write_text("alpha\n")
        # show → not exist, push → fail
        with patch("publish_chart.CommandRunner.run_helm",
                   side_effect=[NOT_FOUND, (1, "", "bad creds")]):
            with patch("sys.argv",
                       ["publish_chart.py",
                        "--input-file", str(f),
                        "--charts-dir", str(charts_dir),
                        "--packages-dir", str(pkgs_dir),
                        "--verbose"]):
                with pytest.raises(SystemExit) as exc:
                    publish_chart.main()
        assert exc.value.code == 1

    def test_one_failure_does_not_stop_the_others(
        self, make_chart, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        for name in ("alpha", "beta"):
            make_chart(charts_dir, name)
            _make_package(pkgs_dir, name, "1.0.0")
        f = tmp_path / "list.txt"
        f.write_text("alpha\nbeta\n")
        # alpha: missing, push fails. beta: missing, push succeeds.
        with (
            patch("publish_chart.setup_logging"),  # it would remove caplog's handler
            caplog.at_level(logging.INFO),
            patch("publish_chart.CommandRunner.run_helm",
                  side_effect=[NOT_FOUND, (1, "", "bad creds"),
                               NOT_FOUND, (0, "", "")]),
            patch("sys.argv",
                  ["publish_chart.py", "--input-file", str(f),
                   "--charts-dir", str(charts_dir),
                   "--packages-dir", str(pkgs_dir)]),
            pytest.raises(SystemExit) as exc,
        ):
            publish_chart.main()
        assert exc.value.code == 1
        assert "Published 1 chart(s)" in caplog.text
        assert "Publishing failed for 1 chart(s)" in caplog.text


# --------------------------------------------------------------------------
# chart_signature_verifies — wraps `cosign verify`
# --------------------------------------------------------------------------


class TestChartSignatureVerifies:
    def test_verifies(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("COSIGN_PUB", "/keys/cosign.pub")
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run", return_value=(0, "", "")) as mock:
            assert p.chart_signature_verifies("reg.test/charts", "alpha", "1.0.0")
        assert mock.call_args.args[0] == [
            "cosign", "verify", "--key", "/keys/cosign.pub",
            "--rekor-threshold=0", "reg.test/charts/alpha:1.0.0",
        ]

    def test_unsigned(self, tmp_path: Path):
        p = publish_chart.ChartPublisher(charts_dir=str(tmp_path))
        with patch.object(p.cmd_runner, "run", return_value=(1, "", "no signatures found")):
            assert not p.chart_signature_verifies("reg.test/charts", "alpha", "1.0.0")


class TestPublishChartRegistryError:
    def test_registry_error_fails_the_chart(self, make_chart, tmp_path: Path):
        charts_dir = tmp_path / "charts"
        pkgs_dir = tmp_path / "pkgs"
        make_chart(charts_dir, "alpha", version="1.0.0")
        _make_package(pkgs_dir, "alpha", "1.0.0")
        p = publish_chart.ChartPublisher(charts_dir=str(charts_dir), packages_dir=str(pkgs_dir))
        with patch.object(p.cmd_runner, "run_helm", return_value=(1, "", "Error: 503")) as mock:
            assert p.publish_chart("alpha") is False
        # Only the existence check ran: no push after an unknown answer.
        assert mock.call_count == 1
