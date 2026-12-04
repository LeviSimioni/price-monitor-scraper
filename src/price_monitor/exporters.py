"""Polars-based dataset cleaning, category aggregation, and multi-format export."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import polars as pl

from price_monitor.schemas import DiffReport, ProductRecord

ExportFormat = Literal["all", "csv", "json", "parquet", "none"]

_EMPTY_SCHEMA: dict[str, pl.DataType] = {
    "sku": pl.Utf8,
    "title": pl.Utf8,
    "category": pl.Utf8,
    "price": pl.Float64,
    "currency": pl.Utf8,
    "in_stock": pl.Boolean,
    "availability_text": pl.Utf8,
    "stock_count": pl.Int64,
    "rating": pl.Int64,
    "product_url": pl.Utf8,
    "source": pl.Utf8,
    "scraped_at": pl.Utf8,
}


def build_products_dataframe(records: Sequence[ProductRecord]) -> pl.DataFrame:
    """Convert validated ProductRecord instances into a clean, typed Polars DataFrame."""
    if not records:
        return pl.DataFrame(schema=_EMPTY_SCHEMA)

    rows = [
        {
            "sku": record.sku,
            "title": record.title,
            "category": record.category,
            "price": float(record.price),
            "currency": record.currency,
            "in_stock": record.in_stock,
            "availability_text": record.availability_text,
            "stock_count": record.stock_count,
            "rating": record.rating,
            "product_url": str(record.product_url),
            "source": record.source,
            "scraped_at": record.scraped_at.isoformat(),
        }
        for record in records
    ]

    return (
        pl.DataFrame(rows, schema=_EMPTY_SCHEMA)
        .with_columns(
            pl.col("title").str.strip_chars(),
            pl.col("category").str.strip_chars(),
            pl.col("price").round(2),
        )
        .unique(subset=["sku"], keep="first", maintain_order=True)
        .sort(["category", "price", "sku"])
    )


def build_category_summary(df: pl.DataFrame) -> pl.DataFrame:
    """Compute category-level price, stock, and rating aggregations using Polars."""
    if df.is_empty():
        return pl.DataFrame(
            schema={
                "category": pl.Utf8,
                "product_count": pl.UInt32,
                "avg_price": pl.Float64,
                "min_price": pl.Float64,
                "max_price": pl.Float64,
                "in_stock_rate_pct": pl.Float64,
                "avg_rating": pl.Float64,
            }
        )

    return (
        df.group_by("category")
        .agg(
            pl.len().alias("product_count"),
            pl.col("price").mean().round(2).alias("avg_price"),
            pl.col("price").min().round(2).alias("min_price"),
            pl.col("price").max().round(2).alias("max_price"),
            (pl.col("in_stock").mean() * 100.0).round(2).alias("in_stock_rate_pct"),
            pl.col("rating").mean().round(2).alias("avg_rating"),
        )
        .sort(["product_count", "category"], descending=[True, False])
    )


def export_outputs(
    records: Sequence[ProductRecord],
    diff: DiffReport,
    output_dir: Path,
    export_format: ExportFormat = "all",
) -> list[str]:
    """Export cleaned datasets, category aggregations, and diff report to disk."""
    if export_format == "none":
        return []

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    df = build_products_dataframe(records)
    summary_df = build_category_summary(df)
    written: list[str] = []

    if export_format in {"all", "csv"}:
        csv_path = output_dir / "products.csv"
        df.write_csv(csv_path)
        written.append(str(csv_path))

    if export_format in {"all", "json"}:
        json_path = output_dir / "products.json"
        json_path.write_text(
            json.dumps(df.to_dicts(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        written.append(str(json_path))

        summary_path = output_dir / "category_summary.json"
        summary_path.write_text(
            json.dumps(summary_df.to_dicts(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        written.append(str(summary_path))

    if export_format in {"all", "parquet"}:
        parquet_path = output_dir / "products.parquet"
        df.write_parquet(parquet_path)
        written.append(str(parquet_path))

    diff_path = output_dir / "diff_report.json"
    diff_path.write_text(
        diff.model_dump_json(indent=2),
        encoding="utf-8",
    )
    written.append(str(diff_path))

    return written
