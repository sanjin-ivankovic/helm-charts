#!/usr/bin/env python3
"""
Send pipeline notifications for chart publishing.

This script provides formatted console output and an optional ntfy
notification for pipeline milestones. The shared notify-ntfy component cannot
replace it: it has no way to stay silent when nothing was published.

Usage:
    python3 notify.py --type published --input-file changed-charts.txt

Environment Variables:
    REGISTRY_HOST, REGISTRY_OWNER, REGISTRY_PROJECT: registry the charts went to
    CI_COMMIT_SHORT_SHA: Short commit SHA
    CI_COMMIT_REF_NAME: Branch or tag name
    CI_PIPELINE_URL: Pipeline URL, opened when the notification is tapped
    NTFY_URL: ntfy server root, e.g. https://ntfy.example.com (optional)
    NTFY_TOKEN: ntfy access token with write access to the topic (optional)
    NTFY_TOPIC: ntfy topic (default: ci)
"""

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any

import ci_env
from common import ExitCode, read_chart_list, registry_path, setup_logging

logger = logging.getLogger(__name__)


class NotificationSender:
    """Sends pipeline notifications."""

    def __init__(self, notification_type: str):
        self.notification_type = notification_type
        self.registry_image = registry_path()
        self.commit_sha = ci_env.commit_short_sha()
        self.ref_name = ci_env.commit_ref_name()
        self.ntfy_url = os.getenv("NTFY_URL")
        self.ntfy_token = os.getenv("NTFY_TOKEN")
        self.ntfy_topic = os.getenv("NTFY_TOPIC") or "ci"
        self.pipeline_url = os.getenv("CI_PIPELINE_URL", "")

    def read_charts(self, input_file: Path) -> list[str]:
        """
        Read chart names from input file.

        Args:
            input_file: Path to file containing chart names

        Returns:
            List of chart names
        """
        if not input_file.exists():
            logger.warning(f"Input file not found: {input_file}")
            return []

        return read_chart_list(input_file)

    def print_published_notification(self, charts: list[str]) -> None:
        """Print console notification for published charts."""
        print()
        print("=" * 70)
        print("  CHARTS PUBLISHED SUCCESSFULLY")
        print("=" * 70)
        print()

        if charts:
            print("Published charts:")
            for chart in charts:
                print(f"  - {chart}")
            print()
            print("=" * 70)
            print(f"Registry:    {self.registry_image}")
            print(f"Commit:      {self.commit_sha}")
            print(f"Branch/Tag:  {self.ref_name}")
            print("=" * 70)
            print()
            print("Install with:")
            print(f"   helm pull oci://{self.registry_image}/<chart-name> \\")
            print("     --version <version>")
            print()

    def send_ntfy_notification(self, charts: list[str]) -> bool:
        """
        Publish an ntfy notification about published charts.

        Args:
            charts: List of chart names

        Returns:
            True if notification sent (or skipped), False otherwise
        """
        if not self.ntfy_url or not self.ntfy_token:
            logger.debug("NTFY_URL or NTFY_TOKEN not configured - skipping")
            return True

        if not charts:
            logger.debug("No charts to notify about - skipping ntfy notification")
            return True

        try:
            import requests  # type: ignore  # Lazy import, only if ntfy configured
        except ImportError:
            logger.warning(
                "requests library not available - skipping ntfy notification"
            )
            return False

        # JSON publishing to the server root keeps the title UTF-8 safe;
        # ntfy's header form only takes Latin-1.
        payload: dict[str, Any] = {
            "topic": self.ntfy_topic,
            "title": "Helm charts published",
            "message": (
                f"{', '.join(charts)}\n"
                f"{self.ref_name} · {self.commit_sha}\n"
                f"oci://{self.registry_image}"
            ),
            "tags": ["package"],
            "priority": 3,
        }
        if self.pipeline_url:
            payload["click"] = self.pipeline_url

        try:
            response = requests.post(
                self.ntfy_url.rstrip("/"),
                json=payload,
                headers={"Authorization": f"Bearer {self.ntfy_token}"},
                timeout=10,
            )
            response.raise_for_status()
            logger.info("ntfy notification sent successfully")
            return True
        except requests.exceptions.RequestException as e:
            logger.warning(f"ntfy notification failed: {e}")
            return False

    def notify(self, input_file: Path) -> bool:
        """
        Send notifications.

        Args:
            input_file: Path to file containing chart names

        Returns:
            True if notifications sent successfully, False otherwise
        """
        # Read charts
        charts = self.read_charts(input_file)

        # Print console notification
        if self.notification_type == "published":
            self.print_published_notification(charts)

            # Send ntfy notification (only for published)
            if charts:
                return self.send_ntfy_notification(charts)
        else:
            logger.error(f"Unknown notification type: {self.notification_type}")
            return False

        return True


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Send pipeline notifications")
    parser.add_argument(
        "--type",
        choices=["published"],
        required=True,
        help="Notification type",
    )
    parser.add_argument(
        "--input-file",
        type=str,
        required=True,
        help="File containing chart names (one per line)",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    args = parser.parse_args()

    # Setup logging
    setup_logging(level=logging.DEBUG if args.verbose else logging.INFO)

    # Send notifications
    sender = NotificationSender(notification_type=args.type)
    success = sender.notify(Path(args.input_file))

    sys.exit(ExitCode.SUCCESS if success else ExitCode.FAILURE)


if __name__ == "__main__":
    main()
