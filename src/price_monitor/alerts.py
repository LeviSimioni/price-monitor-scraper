"""Slack and Discord webhook alert formatting and delivery with local dry-run mode."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from price_monitor.schemas import DiffReport

logger = logging.getLogger(__name__)

WebhookFormat = Literal["slack", "discord"]


def build_alert_payload(
    *,
    run_id: str,
    source: str,
    records_saved: int,
    diff: DiffReport,
    webhook_format: WebhookFormat = "slack",
) -> dict[str, Any]:
    """Build a structured Slack Block Kit or Discord Embed JSON payload."""
    headline = (
        f"Price Monitor Alert ({source}) - "
        f"{len(diff.price_drops)} drops, {len(diff.price_increases)} hikes, "
        f"{len(diff.stock_changes)} stock updates"
    )
    if not diff.has_alerts:
        headline = (
            f"Price Monitor Run Complete ({source}) - "
            f"{records_saved} products tracked, {diff.new_products} new"
        )

    change_lines: list[str] = []
    for event in diff.price_changes[:10]:
        arrow = "DOWN" if event.direction == "drop" else "UP"
        change_lines.append(
            f"[{arrow}] {event.title} ({event.sku}): "
            f"{event.currency} {event.previous_price:.2f} -> {event.current_price:.2f} "
            f"({event.percent_change:+.2f}%)"
        )

    for event in diff.stock_changes[:10]:
        prev_label = "In stock" if event.previous_in_stock else "Out of stock"
        curr_label = "In stock" if event.current_in_stock else "Out of stock"
        change_lines.append(
            f"[STOCK] {event.title} ({event.sku}): {prev_label} -> {curr_label} "
            f"({event.previous_stock_count} -> {event.current_stock_count})"
        )

    details_text = (
        "\n".join(change_lines) if change_lines else "No price or stock changes detected."
    )

    if webhook_format == "discord":
        return {
            "username": "Price Monitor Bot",
            "embeds": [
                {
                    "title": headline,
                    "color": 3066993 if diff.price_drops else 3447003,
                    "timestamp": datetime.now(UTC).isoformat(),
                    "fields": [
                        {"name": "Run ID", "value": run_id, "inline": True},
                        {"name": "Records Saved", "value": str(records_saved), "inline": True},
                        {"name": "New SKUs", "value": str(diff.new_products), "inline": True},
                        {"name": "Detected Changes", "value": details_text[:1024], "inline": False},
                    ],
                }
            ],
        }

    return {
        "text": headline,
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": headline[:150]},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Run ID:*\n`{run_id}`"},
                    {"type": "mrkdwn", "text": f"*Source:*\n`{source}`"},
                    {"type": "mrkdwn", "text": f"*Records Saved:*\n{records_saved}"},
                    {"type": "mrkdwn", "text": f"*New Products:*\n{diff.new_products}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Detected Changes:*\n```{details_text}```"},
            },
        ],
    }


async def dispatch_alert(
    *,
    run_id: str,
    source: str,
    records_saved: int,
    diff: DiffReport,
    output_dir: Path,
    webhook_url: str | None = None,
    webhook_format: WebhookFormat = "slack",
    dry_run: bool = False,
    timeout_seconds: float = 10.0,
) -> tuple[bool, bool, Path]:
    """Send a webhook notification or persist a formatted dry-run payload locally.

    Returns (dispatched_remotely, is_dry_run, payload_file_path).
    """
    payload = build_alert_payload(
        run_id=run_id,
        source=source,
        records_saved=records_saved,
        diff=diff,
        webhook_format=webhook_format,
    )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    payload_path = output_dir / "alert_payload.json"
    formatted_json = json.dumps(payload, indent=2, ensure_ascii=False)
    payload_path.write_text(formatted_json, encoding="utf-8")

    effective_dry_run = dry_run or not webhook_url
    if effective_dry_run:
        logger.info(
            "Webhook running in dry-run mode; payload saved locally",
            extra={
                "event": "alert_dry_run",
                "format": webhook_format,
                "payload_path": str(payload_path),
                "has_changes": diff.has_alerts,
            },
        )
        return False, True, payload_path

    assert webhook_url is not None
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds)) as client:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=0.5, max=5.0),
            retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
            reraise=True,
        ):
            with attempt:
                response = await client.post(webhook_url, json=payload)
                response.raise_for_status()

    logger.info(
        "Webhook alert dispatched successfully",
        extra={
            "event": "alert_dispatched",
            "format": webhook_format,
            "payload_path": str(payload_path),
        },
    )
    return True, False, payload_path
