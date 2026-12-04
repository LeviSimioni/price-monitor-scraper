"""Command-line interface for running scrapes and inspecting snapshot history."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from price_monitor.adapters import get_adapter
from price_monitor.config import Settings
from price_monitor.fetchers import AsyncFetcher, HttpxFetcher, PlaywrightFetcher
from price_monitor.logging_config import configure_logging
from price_monitor.pipeline import PriceMonitorPipeline
from price_monitor.storage import SnapshotRepository


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for `python -m price_monitor`."""
    parser = argparse.ArgumentParser(
        prog="price_monitor",
        description="Resilient async price monitoring and structured data extraction pipeline.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Execute a scraping and price-diffing run.")
    run_parser.add_argument(
        "--source",
        default="books_toscrape",
        help="Site adapter to run (default: books_toscrape).",
    )
    run_parser.add_argument(
        "--pages",
        type=int,
        default=5,
        help="Maximum number of catalog listing pages to scrape (default: 5).",
    )
    run_parser.add_argument(
        "--category",
        default=None,
        help="Optional category slug to filter (e.g. 'poetry_23').",
    )
    run_parser.add_argument(
        "--fetcher",
        choices=("http", "playwright"),
        default="http",
        help="Transport backend: async httpx or headless Playwright (default: http).",
    )
    run_parser.add_argument(
        "--export",
        choices=("all", "csv", "json", "parquet", "none"),
        default="all",
        help="Output dataset format(s) to generate in output/ (default: all).",
    )
    run_parser.add_argument(
        "--no-details",
        action="store_true",
        help="Skip per-product detail page fetches (faster, listing-only fields).",
    )
    run_parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="SQLite database file path (overrides PRICE_MONITOR_DB_PATH).",
    )
    run_parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for exported files and alert payloads.",
    )
    run_parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="Maximum concurrent requests.",
    )
    run_parser.add_argument(
        "--rate-limit",
        type=float,
        default=None,
        help="Maximum requests per second.",
    )
    run_parser.add_argument(
        "--webhook-url",
        default=None,
        help="Slack or Discord incoming webhook URL.",
    )
    run_parser.add_argument(
        "--webhook-format",
        choices=("slack", "discord"),
        default=None,
        help="Webhook payload format (default: slack).",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not send live webhook requests; write and display the JSON payload locally.",
    )
    run_parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default=None,
        help="Structured JSON log verbosity.",
    )

    history_parser = subparsers.add_parser(
        "history",
        help="Inspect recent pipeline runs or SKU price history stored in SQLite.",
    )
    history_parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="SQLite database file path.",
    )
    history_parser.add_argument(
        "--sku",
        default=None,
        help="Optional SKU to inspect historical snapshots for.",
    )
    history_parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum rows to display (default: 10).",
    )

    return parser


def _create_fetcher(fetcher_name: str, settings: Settings) -> AsyncFetcher:
    if fetcher_name == "playwright":
        return PlaywrightFetcher(
            concurrency=min(settings.concurrency, 3),
            requests_per_second=min(settings.requests_per_second, 2.0),
            timeout_seconds=settings.timeout_seconds,
            max_retries=settings.max_retries,
            user_agent=settings.user_agent,
        )
    return HttpxFetcher(
        concurrency=settings.concurrency,
        requests_per_second=settings.requests_per_second,
        timeout_seconds=settings.timeout_seconds,
        max_retries=settings.max_retries,
        user_agent=settings.user_agent,
    )


async def _execute_run(args: argparse.Namespace, settings: Settings) -> int:
    adapter = get_adapter(args.source)
    repository = SnapshotRepository(settings.db_path)

    async with _create_fetcher(args.fetcher, settings) as fetcher:
        pipeline = PriceMonitorPipeline(
            adapter=adapter,
            fetcher=fetcher,
            repository=repository,
            output_dir=settings.output_dir,
            webhook_url=settings.webhook_url,
            webhook_format=settings.webhook_format,
            dry_run_alerts=args.dry_run,
        )
        summary = await pipeline.run(
            max_pages=args.pages,
            category=args.category,
            enrich_details=not args.no_details,
            export_format=args.export,
        )

    print(summary.model_dump_json(indent=2))

    if summary.alert_dry_run:
        payload_file = settings.output_dir / "alert_payload.json"
        if payload_file.exists():
            print("\n--- Webhook Dry-Run Payload ---")
            print(payload_file.read_text(encoding="utf-8"))

    return 0


def _execute_history(args: argparse.Namespace, settings: Settings) -> int:
    repository = SnapshotRepository(settings.db_path)
    if args.sku:
        rows = repository.get_sku_history(args.sku, limit=args.limit)
    else:
        rows = repository.list_recent_runs(limit=args.limit)
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    overrides: dict[str, object] = {}
    if getattr(args, "db_path", None) is not None:
        overrides["db_path"] = args.db_path
    if getattr(args, "output_dir", None) is not None:
        overrides["output_dir"] = args.output_dir
    if getattr(args, "concurrency", None) is not None:
        overrides["concurrency"] = args.concurrency
    if getattr(args, "rate_limit", None) is not None:
        overrides["requests_per_second"] = args.rate_limit
    if getattr(args, "webhook_url", None) is not None:
        overrides["webhook_url"] = args.webhook_url
    if getattr(args, "webhook_format", None) is not None:
        overrides["webhook_format"] = args.webhook_format
    if getattr(args, "log_level", None) is not None:
        overrides["log_level"] = args.log_level

    settings = Settings(**overrides)
    configure_logging(settings.log_level)

    if args.command == "run":
        return asyncio.run(_execute_run(args, settings))
    if args.command == "history":
        return _execute_history(args, settings)

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
