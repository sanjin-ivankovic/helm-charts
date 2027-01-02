#!/usr/bin/env python3
"""
Detect which Helm charts have changed based on git diff, or which are not
published yet.

The default mode analyzes git history to determine which charts in the charts/
directory have been modified and need to be validated.

--unpublished lists every chart whose Chart.yaml version is missing from the
registry instead. publish:charts uses it: a git diff only sees the charts of
its own push, so a version whose publish was canceled or failed would stay
unpublished for good; the registry check picks it up on the next release.

Usage:
    python3 detect_changes.py [--format json|text] [--output FILE] [--unpublished]

Environment Variables:
    CHARTS_DIR: Directory containing charts (default: charts)
    CI_COMMIT_BRANCH: Current branch name
    CI_COMMIT_BEFORE_SHA: Previous commit SHA (for main branch)
    CI_MERGE_REQUEST_TARGET_BRANCH_NAME: Target branch for MR (default: main)
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import ci_env
from common import (
    ChartHelper,
    CommandRunner,
    ExitCode,
    registry_path,
    setup_logging,
)
from publish_chart import ChartPublisher, RegistryError

logger = logging.getLogger(__name__)


class DiffError(Exception):
    """git diff could not produce the list of changed files."""


class ChartDetector:
    """Detects changed Helm charts in the repository."""

    def __init__(self, charts_dir: str = "charts"):
        self.chart_helper = ChartHelper(Path(charts_dir))
        self.cmd_runner = CommandRunner()
        self.base_ref = ci_env.merge_request_target_branch()

    def get_all_charts(self) -> list[str]:
        """
        Get all valid charts in the charts directory.

        Returns:
            Sorted list of chart names
        """
        return self.chart_helper.get_all_charts()

    def get_changed_files(self, comparison: str) -> set[str]:
        """
        Get changed files from git diff.

        Args:
            comparison: Git comparison string (e.g., "HEAD~1..HEAD")

        Returns:
            Set of changed file paths

        Raises:
            DiffError: git diff failed, so the changed files are unknown
        """
        try:
            # -z: without it git quotes and escapes non-ASCII paths.
            exit_code, stdout, stderr = self.cmd_runner.run_git(
                "diff", "--name-only", "-z", comparison
            )
        except Exception as e:
            raise DiffError(f"git diff {comparison}: {e}") from e

        if exit_code != 0:
            raise DiffError(f"git diff {comparison}: {stderr.strip() or f'exit {exit_code}'}")

        return {path for path in stdout.split("\0") if path}

    def extract_chart_names(self, files: set[str]) -> set[str]:
        """
        Extract chart names from file paths.

        Args:
            files: Set of file paths

        Returns:
            Set of chart names
        """
        chart_names: set[str] = set()
        charts_dir_str = str(self.chart_helper.charts_dir)

        for file_path in files:
            # Check if file is in charts directory
            if not file_path.startswith(f"{charts_dir_str}/"):
                continue

            # Extract chart name by getting relative path from charts_dir
            try:
                relative_path = Path(file_path).relative_to(charts_dir_str)
                if len(relative_path.parts) < 1:
                    continue

                chart_name = relative_path.parts[0]
            except ValueError:
                # Path is not relative to charts_dir
                continue

            # Validate it's a real chart
            if self.chart_helper.is_valid_chart(chart_name):
                chart_names.add(chart_name)
            else:
                logger.debug(f"Ignoring non-chart change: {file_path}")

        return chart_names

    def fetch_base_ref(self) -> None:
        """Fetch the base reference for comparison."""
        if not os.getenv("CI"):
            logger.debug("Not in CI environment, skipping fetch")
            return

        logger.info(f"Fetching base ref: {self.base_ref}")
        exit_code, _stdout, stderr = self.cmd_runner.run_git(
            "fetch", "origin", self.base_ref, "--depth=50"
        )
        if exit_code != 0:
            logger.warning(
                f"Failed to fetch {self.base_ref}: {stderr.strip() or f'exit {exit_code}'}"
            )

    def get_comparison_range(self) -> str | None:
        """
        Determine the git comparison range based on environment.

        Returns:
            Comparison string or None if should process all charts
        """
        current_branch = ci_env.commit_branch()

        # On main/master branch
        if current_branch in ("main", "master"):
            before_sha = ci_env.commit_before_sha()

            if before_sha and before_sha != "0" * 40:
                logger.info(f"Main branch: comparing {before_sha}..HEAD")
                return f"{before_sha}..HEAD"
            else:
                logger.info("Main branch (single commit): comparing HEAD~1..HEAD")
                return "HEAD~1..HEAD"

        # On feature branch or MR
        self.fetch_base_ref()

        exit_code, _stdout, _stderr = self.cmd_runner.run_git(
            "rev-parse", "--verify", "--quiet", f"origin/{self.base_ref}"
        )
        if exit_code == 0:
            logger.info(f"Comparing against base ref: origin/{self.base_ref}")
            return f"origin/{self.base_ref}...HEAD"
        else:
            # HEAD~1 would miss the earlier commits of a multi-commit MR.
            logger.warning(
                f"Could not find origin/{self.base_ref} - will process all charts"
            )
            return None

    def detect_unpublished(self, publisher: ChartPublisher | None = None) -> list[str]:
        """
        List the charts whose Chart.yaml version is not in the registry, or
        is there but does not verify against the signing key.

        Uses the publisher's own existence check, so detection and publish
        agree on the registry path and on what "exists" means. A registry
        error raises RegistryError and fails the job. A present but unsigned
        version is listed too: publish_chart skips its push (the version
        exists) and the publish loop signs it.

        Returns:
            Sorted list of chart names to publish or sign
        """
        publisher = publisher or ChartPublisher(
            charts_dir=str(self.chart_helper.charts_dir)
        )
        registry = registry_path()

        unpublished = []
        for chart in self.get_all_charts():
            version = self.chart_helper.read_chart_metadata(chart).version
            if not publisher.chart_version_exists(registry, chart, version):
                logger.info(f"{chart}:{version} not in the registry")
                unpublished.append(chart)
            elif not publisher.chart_signature_verifies(registry, chart, version):
                logger.warning(f"{chart}:{version} is published but unsigned; signing it")
                unpublished.append(chart)
            else:
                logger.debug(f"{chart}:{version} already published and signed")
        return unpublished

    def detect_changes(self) -> list[str]:
        """
        Detect which charts have changed.

        Returns:
            Sorted list of changed chart names
        """
        comparison = self.get_comparison_range()

        # Process all charts if no comparison range
        if comparison is None:
            return self.get_all_charts()

        # An unknown change set fails open: validating every chart costs a
        # minute, validating none lets a broken chart through green.
        try:
            changed_files = self.get_changed_files(comparison)
        except DiffError as e:
            logger.warning(f"{e} - will process all charts")
            return self.get_all_charts()

        if not changed_files:
            logger.warning("No files changed in this commit")
            return []

        chart_names = self.extract_chart_names(changed_files)

        if not chart_names:
            logger.warning("No charts changed in this commit")
            return []

        logger.info("Found changed charts:")
        for chart in sorted(chart_names):
            logger.info(f"  - {chart}")

        return sorted(chart_names)


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Detect changed Helm charts in the repository"
    )
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    parser.add_argument("--output", type=str, help="Output file (default: stdout)")
    parser.add_argument(
        "--charts-dir",
        type=str,
        default=os.getenv("CHARTS_DIR", "charts"),
        help="Charts directory (default: charts)",
    )
    parser.add_argument(
        "--unpublished",
        action="store_true",
        help="List charts whose Chart.yaml version is missing from the registry",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    args = parser.parse_args()

    # Setup logging
    setup_logging(level=logging.DEBUG if args.verbose else logging.INFO)

    # Detect changes
    detector = ChartDetector(charts_dir=args.charts_dir)
    try:
        changed_charts = (
            detector.detect_unpublished() if args.unpublished else detector.detect_changes()
        )
    except RegistryError as e:
        logger.error(str(e))
        sys.exit(ExitCode.FAILURE)

    # Format output
    if args.format == "json":
        output = json.dumps({"charts": changed_charts}, indent=2)
    else:
        output = "\n".join(changed_charts)
        if output:  # Add trailing newline if there's content
            output += "\n"

    # Write output
    if args.output:
        Path(args.output).write_text(output)
        logger.info(f"Wrote output to: {args.output}")
    else:
        print(output)

    # Print formatted summary (always to stdout)
    print("=" * 50)
    print("Changed charts detected:")
    if changed_charts:
        for chart in changed_charts:
            print(f"  - {chart}")
    else:
        print("  (none)")
    print("=" * 50)

    sys.exit(ExitCode.SUCCESS)


if __name__ == "__main__":
    main()
