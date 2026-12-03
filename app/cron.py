"""Scheduled entrypoint for cron, Docker, or a platform worker.

Set DRY_RUN=true to force sample data. Otherwise the runner uses a live model
when credentials exist and falls back to deterministic drafts when they do not.
A non-dry run attempts Slack delivery when SLACK_BOT_TOKEN is set.
"""

from __future__ import annotations

import argparse
import os

from orchestrators.daily_brief import run_daily_brief


def _env_dry_run() -> bool:
    return os.getenv("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scheduled founder council brief")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use deterministic sample data and skip live model calls",
    )
    args = parser.parse_args(argv)
    dry_run = bool(args.dry_run or _env_dry_run())
    brief = run_daily_brief(dry_run=True if dry_run else None, publish=not dry_run)
    print(brief.markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
