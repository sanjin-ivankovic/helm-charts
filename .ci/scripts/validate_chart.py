#!/usr/bin/env python3
"""
Validate a Helm chart: helm lint --strict, template rendering and a
kubeconform schema check of the render.

Usage:
    python3 validate_chart.py CHART_NAME [--charts-dir DIR] [--verbose]

Environment Variables:
    CHARTS_DIR: Directory containing charts (default: charts)
    KUBECONFORM_KUBERNETES_VERSION: Kubernetes version of the schemas
        (required; ci-base and the Makefile set it)
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from common import (
    ChartHelper,
    ChartNotFoundError,
    ChartValidationError,
    CommandRunner,
    ExitCode,
    chart_names_from_args,
    setup_logging,
)

logger = logging.getLogger(__name__)


class ChartValidator:
    """Validates Helm charts."""

    def __init__(self, charts_dir: str = "charts", verbose: bool = False):
        self.chart_helper = ChartHelper(Path(charts_dir))
        self.cmd_runner = CommandRunner(verbose=verbose)

    def validate_chart(self, chart_name: str) -> bool:
        """
        Validate a Helm chart.

        Args:
            chart_name: Name of the chart to validate

        Returns:
            True if validation passed, False otherwise
        """
        logger.info("=" * 70)
        logger.info(f"Validating chart: {chart_name}")
        logger.info("=" * 70)

        # Get and verify chart path
        try:
            chart_path = self.chart_helper.get_chart_path(chart_name)
            metadata = self.chart_helper.read_chart_metadata(chart_name)

            logger.info(f"Chart name: {metadata.name}")
            logger.info(f"Chart version: {metadata.version}")
            logger.info(f"App version: {metadata.app_version}")

            # helm names the package after Chart.yaml; package and publish look
            # for it under the directory name.
            if chart_name != metadata.name:
                logger.error(
                    f"Chart directory name ({chart_name}) doesn't match "
                    f"Chart.yaml name ({metadata.name})"
                )
                return False
        except (ChartNotFoundError, ChartValidationError) as e:
            logger.error(str(e))
            return False

        # Step 1: Run helm lint
        if not self._run_lint(chart_path):
            return False

        # Step 2: Test template rendering
        rendered = self._test_rendering(chart_path)
        if rendered is None:
            return False

        # Step 3: Check the rendered objects against the Kubernetes schemas
        if not self._check_schema(rendered):
            return False

        logger.info("=" * 70)
        logger.info(f"✓ Chart validation PASSED: {chart_name}")
        logger.info("=" * 70)

        return True

    def _run_lint(self, chart_path: Path) -> bool:
        """Run helm lint on the chart."""
        logger.info("Step 1/3: Running helm lint...")

        exit_code, stdout, stderr = self.cmd_runner.run_helm(
            "lint", str(chart_path), "--strict"
        )

        if exit_code == 0:
            logger.info("✓ Lint passed")
            if stdout:
                logger.debug(f"Lint output:\n{stdout}")
            return True
        else:
            logger.error("✗ Lint failed")
            if stdout:
                logger.error(f"Stdout:\n{stdout}")
            if stderr:
                logger.error(f"Stderr:\n{stderr}")
            return False

    def _test_rendering(self, chart_path: Path) -> str | None:
        """Return the rendered manifests, or None when rendering fails."""
        logger.info("Step 2/3: Testing template rendering...")

        exit_code, stdout, stderr = self.cmd_runner.run_helm(
            "template", "test-release", str(chart_path)
        )

        if exit_code == 0:
            logger.info("✓ Template rendering passed")
            return stdout
        else:
            logger.error("✗ Template rendering failed")
            logger.error(
                f"Run 'helm template test-release {chart_path}' to see details"
            )
            if stderr:
                logger.error(f"Stderr:\n{stderr}")
            return None

    def _check_schema(self, rendered: str) -> bool:
        """Validate the rendered manifests with kubeconform.

        Only the stock Kubernetes schemas are loaded: a chart that ships a
        custom resource fails here until its schema location is added.
        """
        logger.info("Step 3/3: Checking Kubernetes schemas...")

        version = os.environ.get("KUBECONFORM_KUBERNETES_VERSION")
        if not version:
            logger.error("KUBECONFORM_KUBERNETES_VERSION is not set")
            return False

        exit_code, stdout, stderr = self.cmd_runner.run(
            ["kubeconform", "-strict", "-summary", "-kubernetes-version", version, "-"],
            stdin=rendered,
        )
        if exit_code == 0:
            logger.info(f"✓ Schema check passed: {stdout.strip()}")
            return True
        logger.error(f"✗ Schema check failed\n{stdout}{stderr}")
        return False


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Validate a Helm chart")
    parser.add_argument("chart_name", nargs="?", help="Name of the chart to validate")
    parser.add_argument(
        "--input-file",
        type=str,
        help="File containing chart names (one per line)",
    )
    parser.add_argument(
        "--charts-dir",
        type=str,
        default=os.getenv("CHARTS_DIR", "charts"),
        help="Charts directory (default: charts)",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    args = parser.parse_args()

    # Setup logging
    setup_logging(level=logging.DEBUG if args.verbose else logging.INFO)

    chart_names = chart_names_from_args(parser, args)

    # Validate charts
    validator = ChartValidator(charts_dir=args.charts_dir, verbose=args.verbose)
    failed_charts: list[str] = []

    for chart_name in chart_names:
        if not validator.validate_chart(chart_name):
            failed_charts.append(chart_name)

    # Report results
    if failed_charts:
        logger.error(f"\n✗ Validation failed for {len(failed_charts)} chart(s):")
        for chart in failed_charts:
            logger.error(f"  - {chart}")
        sys.exit(ExitCode.FAILURE)

    sys.exit(ExitCode.SUCCESS)


if __name__ == "__main__":
    main()
