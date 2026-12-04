"""End-to-end offline pipeline tests covering deduplication, resilience, and Polars exports."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from price_monitor.adapters.books_toscrape import BooksToScrapeAdapter
from price_monitor.fetchers.base import AsyncFetcher, FetchResult
from price_monitor.pipeline import PriceMonitorPipeline, deduplicate_records
from price_monitor.schemas import ProductRecord
from price_monitor.storage.sqlite_repo import SnapshotRepository

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class OfflineFixtureFetcher(AsyncFetcher):
    """Deterministic in-memory fetcher serving local HTML fixtures."""

    name = "offline_fixture"

    def __init__(self, responses: dict[str, str], fail_urls: set[str] | None = None) -> None:
        self._responses = responses
        self._fail_urls = fail_urls or set()

    async def fetch(self, url: str) -> FetchResult:
        if url in self._fail_urls:
            raise RuntimeError(f"Simulated failure for {url}")
        html = self._responses.get(url)
        if html is None:
            raise KeyError(f"Unexpected URL requested in test: {url}")
        return FetchResult(url=url, status_code=200, html=html)


def test_deduplicate_records_removes_duplicate_sku_and_url() -> None:
    r1 = ProductRecord(
        sku="dup-sku",
        title="Item A",
        category="Books",
        price=Decimal("10.00"),
        currency="GBP",
        in_stock=True,
        availability_text="In stock",
        rating=4,
        product_url="https://books.toscrape.com/catalogue/item-a/index.html",
        source="books_toscrape",
    )
    r2_same_sku = r1.model_copy(
        update={"product_url": "https://books.toscrape.com/catalogue/item-a-copy/index.html"}
    )
    r3_same_url = r1.model_copy(
        update={
            "sku": "other-sku",
            "product_url": "https://books.toscrape.com/catalogue/item-a/index.html/",
        }
    )
    r4_unique = r1.model_copy(
        update={
            "sku": "unique-sku",
            "product_url": "https://books.toscrape.com/catalogue/item-b/index.html",
        }
    )

    unique, removed = deduplicate_records([r1, r2_same_sku, r3_same_url, r4_unique])
    assert removed == 2
    assert [r.sku for r in unique] == ["dup-sku", "unique-sku"]


@pytest.mark.asyncio
async def test_pipeline_runs_end_to_end_offline_and_exports_all_formats(tmp_path: Path) -> None:
    listing_html = (FIXTURES_DIR / "books_catalogue_page1.html").read_text(encoding="utf-8")
    detail_html = (FIXTURES_DIR / "book_detail_sample.html").read_text(encoding="utf-8")

    page1_url = "https://books.toscrape.com/catalogue/page-1.html"
    detail1_url = "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
    detail2_url = "https://books.toscrape.com/catalogue/tipping-the-velvet_999/index.html"
    detail3_url = "https://books.toscrape.com/catalogue/sharp-objects_997/index.html"

    # Simulate one failing detail page to verify graceful fallback to listing data.
    fetcher = OfflineFixtureFetcher(
        responses={
            page1_url: listing_html,
            detail1_url: detail_html,
        },
        fail_urls={detail2_url, detail3_url},
    )

    repo = SnapshotRepository(tmp_path / "data" / "test.db")
    output_dir = tmp_path / "output"

    pipeline = PriceMonitorPipeline(
        adapter=BooksToScrapeAdapter(),
        fetcher=fetcher,
        repository=repo,
        output_dir=output_dir,
        dry_run_alerts=True,
    )

    summary = await pipeline.run(max_pages=1, enrich_details=True, export_format="all")

    assert summary.pages_scraped == 1
    assert summary.records_saved == 3
    assert summary.validation_errors == 0
    assert summary.duplicates_removed == 0
    assert summary.alert_dry_run is True
    assert summary.alert_dispatched is False

    # Verify all exported files exist and contain valid structured data.
    csv_path = output_dir / "products.csv"
    json_path = output_dir / "products.json"
    parquet_path = output_dir / "products.parquet"
    summary_path = output_dir / "category_summary.json"
    diff_path = output_dir / "diff_report.json"
    alert_path = output_dir / "alert_payload.json"

    for path in (csv_path, json_path, parquet_path, summary_path, diff_path, alert_path):
        assert path.exists(), f"Missing expected export file: {path}"

    parquet_df = pl.read_parquet(parquet_path)
    assert parquet_df.height == 3
    assert "a897fe39b1053632" in parquet_df["sku"].to_list()

    category_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    categories = {row["category"]: row["product_count"] for row in category_summary}
    assert categories["Poetry"] == 1
    assert categories["Catalog"] == 2
