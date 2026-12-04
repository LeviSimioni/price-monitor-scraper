"""Webhook payload formatting and dry-run dispatch tests."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from price_monitor.alerts import build_alert_payload, dispatch_alert
from price_monitor.schemas import DiffReport, PriceChangeEvent, StockChangeEvent


def _sample_diff() -> DiffReport:
    return DiffReport(
        new_products=2,
        price_changes=[
            PriceChangeEvent(
                sku="a897fe39b1053632",
                title="A Light in the Attic",
                product_url="https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
                currency="GBP",
                previous_price=Decimal("51.77"),
                current_price=Decimal("44.99"),
                delta=Decimal("-6.78"),
                percent_change=-13.10,
                direction="drop",
            )
        ],
        stock_changes=[
            StockChangeEvent(
                sku="sharp-objects_997",
                title="Sharp Objects",
                product_url="https://books.toscrape.com/catalogue/sharp-objects_997/index.html",
                previous_in_stock=True,
                current_in_stock=False,
                previous_stock_count=5,
                current_stock_count=0,
            )
        ],
    )


def test_build_slack_and_discord_payloads() -> None:
    diff = _sample_diff()

    slack = build_alert_payload(
        run_id="run-test-1",
        source="books_toscrape",
        records_saved=20,
        diff=diff,
        webhook_format="slack",
    )
    assert "blocks" in slack
    assert "1 drops" in slack["text"]

    discord = build_alert_payload(
        run_id="run-test-1",
        source="books_toscrape",
        records_saved=20,
        diff=diff,
        webhook_format="discord",
    )
    assert "embeds" in discord
    assert len(discord["embeds"]) == 1
    assert "A Light in the Attic" in discord["embeds"][0]["fields"][-1]["value"]


@pytest.mark.asyncio
async def test_dispatch_alert_dry_run_writes_json_file(tmp_path: Path) -> None:
    dispatched, is_dry_run, payload_path = await dispatch_alert(
        run_id="run-test-2",
        source="books_toscrape",
        records_saved=20,
        diff=_sample_diff(),
        output_dir=tmp_path,
        webhook_url=None,
        webhook_format="slack",
        dry_run=False,
    )

    assert dispatched is False
    assert is_dry_run is True
    assert payload_path.exists()

    parsed = json.loads(payload_path.read_text(encoding="utf-8"))
    assert parsed["blocks"][0]["type"] == "header"
