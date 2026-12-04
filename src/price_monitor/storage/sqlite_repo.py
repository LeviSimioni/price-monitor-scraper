"""SQLite repository for snapshot persistence and automated price/stock diff detection."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from price_monitor.schemas import DiffReport, PriceChangeEvent, ProductRecord, StockChangeEvent

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    fetcher TEXT NOT NULL,
    pages_scraped INTEGER NOT NULL,
    records_saved INTEGER NOT NULL,
    duplicates_removed INTEGER NOT NULL,
    validation_errors INTEGER NOT NULL,
    price_changes INTEGER NOT NULL,
    stock_changes INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    source TEXT NOT NULL,
    sku TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    price TEXT NOT NULL,
    currency TEXT NOT NULL,
    in_stock INTEGER NOT NULL,
    availability_text TEXT NOT NULL,
    stock_count INTEGER,
    rating INTEGER NOT NULL,
    product_url TEXT NOT NULL,
    scraped_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_source_sku_id
    ON product_snapshots (source, sku, id DESC);

CREATE INDEX IF NOT EXISTS idx_snapshots_run_id
    ON product_snapshots (run_id);
"""


class SnapshotRepository:
    """Stores product snapshots in SQLite and detects changes across pipeline runs."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def get_latest_snapshots(self, source: str) -> dict[str, dict[str, Any]]:
        """Return the most recent stored snapshot per SKU for a given source."""
        query = """
        SELECT s.*
        FROM product_snapshots s
        INNER JOIN (
            SELECT sku, MAX(id) AS max_id
            FROM product_snapshots
            WHERE source = ?
            GROUP BY sku
        ) latest
            ON s.id = latest.max_id
        """
        with self._connect() as conn:
            rows = conn.execute(query, (source,)).fetchall()
        return {str(row["sku"]): dict(row) for row in rows}

    def compute_diff(self, source: str, records: Sequence[ProductRecord]) -> DiffReport:
        """Compare incoming validated records against the latest persisted snapshots."""
        previous_by_sku = self.get_latest_snapshots(source)

        new_products = 0
        price_changes: list[PriceChangeEvent] = []
        stock_changes: list[StockChangeEvent] = []

        for record in records:
            prev = previous_by_sku.get(record.sku)
            if prev is None:
                new_products += 1
                continue

            prev_price = Decimal(str(prev["price"])).quantize(Decimal("0.01"))
            if record.price != prev_price:
                delta = (record.price - prev_price).quantize(Decimal("0.01"))
                pct = float((delta / prev_price) * Decimal("100")) if prev_price > 0 else 0.0
                price_changes.append(
                    PriceChangeEvent(
                        sku=record.sku,
                        title=record.title,
                        product_url=str(record.product_url),
                        currency=record.currency,
                        previous_price=prev_price,
                        current_price=record.price,
                        delta=delta,
                        percent_change=round(pct, 2),
                        direction="drop" if delta < 0 else "increase",
                    )
                )

            prev_in_stock = bool(prev["in_stock"])
            prev_stock_count = prev["stock_count"]
            availability_changed = record.in_stock != prev_in_stock
            stock_count_changed = (
                prev_stock_count is not None
                and record.stock_count is not None
                and int(prev_stock_count) != record.stock_count
            )
            if availability_changed or stock_count_changed:
                stock_changes.append(
                    StockChangeEvent(
                        sku=record.sku,
                        title=record.title,
                        product_url=str(record.product_url),
                        previous_in_stock=prev_in_stock,
                        current_in_stock=record.in_stock,
                        previous_stock_count=(
                            int(prev_stock_count) if prev_stock_count is not None else None
                        ),
                        current_stock_count=record.stock_count,
                    )
                )

        return DiffReport(
            new_products=new_products,
            price_changes=price_changes,
            stock_changes=stock_changes,
        )

    def save_run(
        self,
        *,
        run_id: str,
        source: str,
        fetcher: str,
        pages_scraped: int,
        duplicates_removed: int,
        validation_errors: int,
        records: Sequence[ProductRecord],
        diff: DiffReport,
        started_at: datetime,
        finished_at: datetime,
    ) -> None:
        """Persist run metadata and product snapshots in a single atomic transaction."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, source, fetcher, pages_scraped, records_saved,
                    duplicates_removed, validation_errors, price_changes,
                    stock_changes, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    source,
                    fetcher,
                    pages_scraped,
                    len(records),
                    duplicates_removed,
                    validation_errors,
                    len(diff.price_changes),
                    len(diff.stock_changes),
                    started_at.isoformat(),
                    finished_at.isoformat(),
                ),
            )
            conn.executemany(
                """
                INSERT INTO product_snapshots (
                    run_id, source, sku, title, category, price, currency,
                    in_stock, availability_text, stock_count, rating,
                    product_url, scraped_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        record.source,
                        record.sku,
                        record.title,
                        record.category,
                        f"{record.price:.2f}",
                        record.currency,
                        int(record.in_stock),
                        record.availability_text,
                        record.stock_count,
                        record.rating,
                        str(record.product_url),
                        record.scraped_at.isoformat(),
                    )
                    for record in records
                ],
            )

    def list_recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return recent pipeline run records ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_sku_history(self, sku: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return historical price and stock snapshots for a specific SKU."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, sku, title, price, currency, in_stock, stock_count, scraped_at
                FROM product_snapshots
                WHERE sku = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (sku.strip().lower(), limit),
            ).fetchall()
        return [dict(row) for row in rows]
