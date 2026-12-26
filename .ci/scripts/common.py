"""
Shared utilities for CI scripts.

This module provides common functionality used across multiple CI scripts
to reduce code duplication and improve maintainability.
"""

import argparse
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any

import yaml


class ExitCode(IntEnum):
    """Standard exit codes for CI scripts."""

    SUCCESS = 0
    FAILURE = 1


class ChartError(Exception):
    """Base exception for chart-related errors."""

    pass


class ChartNotFoundError(ChartError):
    """Raised when a chart directory or Chart.yaml is not found."""

    pass


class ChartValidationError(ChartError):
    """Raised when chart validation fails."""

    pass


@dataclass(frozen=True)
class ChartMetadata:
    """Parsed Chart.yaml metadata."""

    name: str
    version: str
    app_version: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChartMetadata":
        """Create ChartMetadata from parsed YAML dict."""
        return cls(
            name=str(data.get("name", "")),
            version=str(data.get("version", "")),
            app_version=str(data.get("appVersion", "")),
        )


def registry_path() -> str:
    """OCI path charts publish to, without the oci:// prefix.

    Built from REGISTRY_HOST, REGISTRY_OWNER and REGISTRY_PROJECT only. GitLab
    predefines CI_REGISTRY_IMAGE to its own registry, so it is never read.
    """
    host = os.getenv("REGISTRY_HOST", "registry.example.com")
    owner = os.getenv("REGISTRY_OWNER", "homelab")
    project = os.getenv("REGISTRY_PROJECT", "helm-charts")
    return f"{host}/{owner}/{project}"


# Default per-command timeout. A hung registry or network stall then fails the
# command instead of holding the job until GitLab's job timeout.
COMMAND_TIMEOUT = 120

# Exit code reported for a command killed by its timeout (as timeout(1) does).
TIMEOUT_EXIT_CODE = 124


class CommandRunner:
    """Executes external commands with consistent error handling."""

    def __init__(self, cwd: Path | None = None, verbose: bool = False):
        self.cwd = cwd
        self.verbose = verbose
        self.logger = logging.getLogger(self.__class__.__name__)

    def run(
        self,
        args: list[str],
        timeout: int = COMMAND_TIMEOUT,
        stdin: str | None = None,
    ) -> tuple[int, str, str]:
        """
        Run a command and return exit code, stdout, stderr.

        A failed or timed-out command is returned, never raised: callers check
        the exit code.

        Args:
            args: Command and arguments to execute
            timeout: Seconds before the command is killed
            stdin: Text to feed the command on standard input

        Returns:
            Tuple of (exit_code, stdout, stderr)
        """
        if self.verbose:
            self.logger.debug(f"Running: {' '.join(args)}")

        try:
            result = subprocess.run(
                args,
                cwd=self.cwd,
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
            return (result.returncode, result.stdout, result.stderr)
        except subprocess.TimeoutExpired:
            return (TIMEOUT_EXIT_CODE, "", f"{args[0]} timed out after {timeout}s")

    def run_helm(
        self,
        subcommand: str,
        *args: str,
        timeout: int = COMMAND_TIMEOUT,
    ) -> tuple[int, str, str]:
        """
        Run a helm command.

        Args:
            subcommand: Helm subcommand (e.g., 'lint', 'package')
            args: Additional arguments
            timeout: Seconds before the command is killed

        Returns:
            Tuple of (exit_code, stdout, stderr)
        """
        return self.run(["helm", subcommand, *args], timeout=timeout)

    def run_git(
        self, *args: str, timeout: int = COMMAND_TIMEOUT
    ) -> tuple[int, str, str]:
        """
        Run a git command.

        Args:
            args: Git arguments
            timeout: Seconds before the command is killed

        Returns:
            Tuple of (exit_code, stdout, stderr)
        """
        return self.run(["git", *args], timeout=timeout)


class ChartHelper:
    """Helper methods for working with Helm charts."""

    def __init__(self, charts_dir: Path):
        self.charts_dir = Path(charts_dir)
        self.logger = logging.getLogger(self.__class__.__name__)

    def is_valid_chart(self, chart_name: str) -> bool:
        """
        Check if a chart name represents a valid Helm chart.

        Args:
            chart_name: Name of the chart directory

        Returns:
            True if valid chart, False otherwise
        """
        # Exclude empty names and dotfiles
        if not chart_name or chart_name.startswith("."):
            return False

        chart_path = self.charts_dir / chart_name

        # Must be a directory with Chart.yaml
        if not chart_path.is_dir():
            return False

        if not (chart_path / "Chart.yaml").exists():
            return False

        return True

    def get_chart_path(self, chart_name: str) -> Path:
        """
        Get path to a chart directory.

        Args:
            chart_name: Name of the chart

        Returns:
            Path to chart directory

        Raises:
            ChartNotFoundError: If chart doesn't exist
        """
        chart_path = self.charts_dir / chart_name

        if not chart_path.is_dir():
            raise ChartNotFoundError(f"Chart directory not found: {chart_path}")

        if not (chart_path / "Chart.yaml").exists():
            raise ChartNotFoundError(f"Chart.yaml not found in {chart_path}")

        return chart_path

    def read_chart_metadata(self, chart_name: str) -> ChartMetadata:
        """
        Read and parse Chart.yaml metadata.

        Args:
            chart_name: Name of the chart

        Returns:
            ChartMetadata object

        Raises:
            ChartNotFoundError: If Chart.yaml doesn't exist
            ChartValidationError: If Chart.yaml is invalid
        """
        chart_path = self.get_chart_path(chart_name)
        chart_yaml = chart_path / "Chart.yaml"

        try:
            with open(chart_yaml) as f:
                data = yaml.safe_load(f)

            if not isinstance(data, dict):
                raise ChartValidationError(f"Invalid Chart.yaml format in {chart_path}")

            return ChartMetadata.from_dict(data)

        except yaml.YAMLError as e:
            raise ChartValidationError(f"Failed to parse Chart.yaml: {e}") from e
        except OSError as e:
            raise ChartNotFoundError(f"Failed to read Chart.yaml: {e}") from e

    def get_all_charts(self) -> list[str]:
        """
        Get all valid charts in the charts directory.

        Returns:
            Sorted list of chart names
        """
        if not self.charts_dir.exists():
            self.logger.warning(f"Charts directory not found: {self.charts_dir}")
            return []

        charts: list[str] = []
        for item in self.charts_dir.iterdir():
            if self.is_valid_chart(item.name):
                charts.append(item.name)

        return sorted(charts)


def read_chart_list(input_file: Path) -> list[str]:
    """Read chart names from a file, one per line."""
    return [
        line.strip() for line in input_file.read_text().splitlines() if line.strip()
    ]


def chart_names_from_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> list[str]:
    """
    Chart names from --input-file or the chart_name argument.

    Exits when the input file is missing or neither is given.
    """
    if args.input_file:
        input_path = Path(args.input_file)
        if not input_path.exists():
            logging.getLogger(__name__).error(f"Input file not found: {input_path}")
            sys.exit(ExitCode.FAILURE)
        return read_chart_list(input_path)
    if args.chart_name:
        return [args.chart_name]
    parser.error("Either chart_name or --input-file must be provided")


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """
    Configure logging with consistent format.

    Args:
        level: Logging level (default: INFO)

    Returns:
        Root logger instance
    """
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s", force=True)
    return logging.getLogger()


def create_directory(path: Path, exist_ok: bool = True) -> None:
    """
    Create directory with parents.

    Args:
        path: Directory path to create
        exist_ok: If True, don't raise error if directory exists
    """
    path.mkdir(parents=True, exist_ok=exist_ok)
