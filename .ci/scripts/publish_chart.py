#!/usr/bin/env python3
"""
Publish a Helm chart to OCI registry with idempotency.

This script publishes a packaged Helm chart to an OCI registry, handling:
- Idempotency checks (skip if version exists)
- Detailed error reporting

Usage:
    python3 publish_chart.py CHART_NAME [--charts-dir DIR] [--packages-dir DIR]

Environment Variables:
    CHARTS_DIR: Directory containing charts (default: charts)
    PACKAGES_DIR: Directory with packaged charts (default: .packages)
    REGISTRY_HOST: Registry hostname (default: registry.example.com)
    REGISTRY_OWNER: Registry owner (default: homelab)
    REGISTRY_PROJECT: Registry project (default: helm-charts)
    COSIGN_PUB: Public key charts are verified against (default: cosign.pub)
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
    registry_path,
    setup_logging,
)

logger = logging.getLogger(__name__)

# helm push uploads the whole package; give it longer than a lookup.
PUSH_TIMEOUT = 300


class RegistryError(Exception):
    """The registry could not say whether a chart version exists."""


class ChartPublisher:
    """Publishes Helm charts to OCI registries."""

    def __init__(
        self,
        charts_dir: str = "charts",
        packages_dir: str = ".packages",
        verbose: bool = False,
    ):
        self.chart_helper = ChartHelper(Path(charts_dir))
        self.cmd_runner = CommandRunner(verbose=verbose)
        self.charts_dir = Path(charts_dir)
        self.packages_dir = Path(packages_dir)

    def chart_version_exists(
        self, registry: str, chart_name: str, version: str
    ) -> bool:
        """
        Check if a chart version already exists in the registry.

        Args:
            registry: Registry path (without oci:// prefix)
            chart_name: Chart name
            version: Chart version

        Returns:
            True if version exists, False if the registry reports it not found

        Raises:
            RegistryError: any other failure (auth, network, 5xx). Reading it
                as "missing" would push over a version that may exist.
        """
        logger.info(f"Checking if {chart_name}:{version} exists in registry...")

        exit_code, _stdout, stderr = self.cmd_runner.run_helm(
            "show",
            "chart",
            f"oci://{registry}/{chart_name}",
            "--version",
            version,
        )

        if exit_code == 0:
            return True
        # helm reports a missing chart or version as "...: not found".
        if stderr.rstrip().endswith(": not found"):
            return False
        lines = [line for line in stderr.splitlines() if line.strip()]
        raise RegistryError(
            f"cannot tell whether {chart_name}:{version} exists: "
            f"{lines[-1] if lines else f'helm exited {exit_code}'}"
        )

    def chart_signature_verifies(
        self, registry: str, chart_name: str, version: str
    ) -> bool:
        """
        Check that a published chart verifies against the signing key.

        A chart whose signing failed after the push, and whose rollback
        delete failed too, stays in the registry unsigned; this is how the
        next pipeline finds it and signs it.
        """
        key = os.getenv("COSIGN_PUB", "cosign.pub")
        exit_code, _stdout, _stderr = self.cmd_runner.run(
            [
                "cosign",
                "verify",
                "--key",
                key,
                "--rekor-threshold=0",
                f"{registry}/{chart_name}:{version}",
            ],
        )
        return exit_code == 0

    def publish_chart(self, chart_name: str) -> bool:
        """
        Publish a Helm chart to OCI registry.

        Args:
            chart_name: Name of the chart to publish

        Returns:
            True if publishing succeeded, False otherwise
        """
        logger.info("=" * 70)
        logger.info(f"Publishing chart: {chart_name}")
        logger.info("=" * 70)

        # Get chart metadata
        try:
            chart_path = self.chart_helper.get_chart_path(chart_name)
            metadata = self.chart_helper.read_chart_metadata(chart_name)
            logger.info(f"Chart version: {metadata.version}")
        except (ChartNotFoundError, ChartValidationError) as e:
            logger.error(str(e))
            return False

        # Verify package exists
        package_file = self.packages_dir / f"{chart_name}-{metadata.version}.tgz"
        if not package_file.exists():
            logger.error(f"Package file not found: {package_file}")
            logger.error("Run package_chart.py first to create the package")
            return False

        registry = registry_path()
        logger.info(f"Target: {registry}/{chart_name}:{metadata.version}")

        # Idempotency check
        try:
            exists = self.chart_version_exists(registry, chart_name, metadata.version)
        except RegistryError as e:
            logger.error(str(e))
            return False
        if exists:
            logger.warning("=" * 70)
            logger.warning(
                f"Chart {chart_name}:{metadata.version} already exists in registry"
            )
            logger.warning("Skipping push to prevent overwrite")
            logger.warning("=" * 70)
            logger.warning("To publish a new version:")
            logger.warning(f"  1. Bump version in {chart_path}/Chart.yaml")
            logger.warning("  2. Re-run package and publish steps")
            return True  # Not an error - idempotent behavior

        logger.info("Version does not exist - proceeding with push")

        # Push to registry
        return self._push_to_registry(
            package_file, registry, chart_name, metadata.version
        )

    def _push_to_registry(
        self,
        package_file: Path,
        registry: str,
        chart_name: str,
        version: str,
    ) -> bool:
        """Push chart package to registry."""
        logger.info("Pushing chart to registry...")

        exit_code, _stdout, stderr = self.cmd_runner.run_helm(
            "push",
            str(package_file),
            f"oci://{registry}",
            "--debug",
            timeout=PUSH_TIMEOUT,
        )

        if exit_code == 0:
            logger.info("=" * 70)
            logger.info(f"✓ Successfully published: {chart_name}:{version}")
            logger.info("=" * 70)
            logger.info("Pull with:")
            logger.info(f"  helm pull oci://{registry}/{chart_name} --version {version}")
            logger.info("")
            logger.info("Install with:")
            logger.info(
                f"  helm install my-release oci://{registry}/{chart_name} --version {version}"
            )
            return True
        else:
            logger.error("=" * 70)
            logger.error(f"✗ Failed to push {chart_name}:{version}")
            logger.error("=" * 70)
            logger.error("Common causes:")
            logger.error("  1. Not logged in to registry")
            logger.error(
                f"     → Run: echo $PASSWORD | helm registry login {registry} -u $USER --password-stdin"
            )
            logger.error("  2. Insufficient permissions")
            logger.error("     → Verify your registry access rights")
            logger.error("  3. Registry path doesn't exist")
            logger.error(f"     → Verify: oci://{registry}")
            logger.error("  4. Network connectivity issues")
            logger.error(f"     → Test: curl https://{registry}/v2/")

            if stderr:
                logger.error(f"\nError details:\n{stderr}")

            return False


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Publish a Helm chart to OCI registry")
    parser.add_argument("chart_name", nargs="?", help="Name of the chart to publish")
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
    parser.add_argument(
        "--packages-dir",
        type=str,
        default=os.getenv("PACKAGES_DIR", ".packages"),
        help="Packages directory (default: .packages)",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    args = parser.parse_args()

    # Setup logging
    setup_logging(level=logging.DEBUG if args.verbose else logging.INFO)

    chart_names = chart_names_from_args(parser, args)

    # Publish charts
    publisher = ChartPublisher(
        charts_dir=args.charts_dir, packages_dir=args.packages_dir, verbose=args.verbose
    )
    failed_charts: list[str] = []
    published_count = 0

    for chart_name in chart_names:
        if publisher.publish_chart(chart_name):
            published_count += 1
        else:
            failed_charts.append(chart_name)

    # Report results
    logger.info(f"\nPublished {published_count} chart(s)")
    if failed_charts:
        logger.error(f"\n✗ Publishing failed for {len(failed_charts)} chart(s):")
        for chart in failed_charts:
            logger.error(f"  - {chart}")
        sys.exit(ExitCode.FAILURE)

    sys.exit(ExitCode.SUCCESS)


if __name__ == "__main__":
    main()
