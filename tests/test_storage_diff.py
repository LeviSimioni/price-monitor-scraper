"""SQLite snapshot persistence and cross-run price/stock diff detection tests."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from price_monitor.schemas import ProductRecord
from price_monitor.storage.sqlite_repo import SnapshotRepository


def _make_record(
    *,
    sku: str,
    title: str,
    price: str,
    in_stock: bool = True,
    stock_count: int | None = 10,
) -> ProductRecord:
    return ProductRecord(
        sku=sku,
        title=title,
        category="Fiction",
        price=Decimal(price),
        currency="GBP",
        in_stock=in_stock,
        availability_text="In stock" if in_stock else "Out of stock",
        stock_count=stock_count,
        rating=4,
        product_url=f"https://books.toscrape.com/catalogue/{sku}/index.html",
        source="books_toscrape",
    )


def test_repository_detects_price_drops_hikes_and_stock_changes(tmp_path: Path) -> None:
    repo = SnapshotRepository(tmp_path / "monitor.db")
    now = datetime.now(UTC)

    run1_records = [
        _make_record(sku="sku-001", title="Book One", price="50.00", in_stock=True, stock_count=10),
        _make_record(sku="sku-002", title="Book Two", price="20.00", in_stock=True, stock_count=5),
        _make_record(
            sku="sku-003", title="Book Three", price="30.00", in_stock=True, stock_count=3
        ),
    ]
    diff1 = repo.compute_diff("books_toscrape", run1_records)
    assert diff1.new_products == 3
    assert diff1.price_changes == []
    assert diff1.stock_changes == []

    repo.save_run(
        run_id="run-1",
        source="books_toscrape",
        fetcher="http",
        pages_scraped=1,
        duplicates_removed=0,
        validation_errors=0,
        records=run1_records,
        diff=diff1,
        started_at=now,
        finished_at=now,
    )

    run2_records = [
        # Price drop (-20%)
        _make_record(sku="sku-001", title="Book One", price="40.00", in_stock=True, stock_count=10),
        # Price increase (+25%)
        _make_record(sku="sku-002", title="Book Two", price="25.00", in_stock=True, stock_count=5),
        # Stockout transition
        _make_record(
            sku="sku-003", title="Book Three", price="30.00", in_stock=False, stock_count=0
        ),
        # Brand new product
        _make_record(sku="sku-004", title="Book Four", price="15.00", in_stock=True, stock_count=8),
    ]
    diff2 = repo.compute_diff("books_toscrape", run2_records)

    assert diff2.new_products == 1
    assert len(diff2.price_drops) == 1
    assert diff2.price_drops[0].sku == "sku-001"
    assert diff2.price_drops[0].delta == Decimal("-10.00")
    assert diff2.price_drops[0].percent_change == -20.0

    assert len(diff2.price_increases) == 1
    assert diff2.price_increases[0].sku == "sku-002"
    assert diff2.price_increases[0].delta == Decimal("5.00")
    assert diff2.price_increases[0].percent_change == 25.0

    assert len(diff2.stock_changes) == 1
    assert diff2.stock_changes[0].sku == "sku-003"
    assert diff2.stock_changes[0].previous_in_stock is True
    assert diff2.stock_changes[0].current_in_stock is False

    repo.save_run(
        run_id="run-2",
        source="books_toscrape",
        fetcher="http",
        pages_scraped=1,
        duplicates_removed=0,
        validation_errors=0,
        records=run2_records,
        diff=diff2,
        started_at=now,
        finished_at=now,
    )

    runs = repo.list_recent_runs(limit=5)
    assert len(runs) == 2

    sku_history = repo.get_sku_history("sku-001")
    assert len(sku_history) == 2
    assert sku_history[0]["price"] == "40.00"
    assert sku_history[1]["price"] == "50.00"
