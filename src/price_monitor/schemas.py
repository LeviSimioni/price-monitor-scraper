"""Strict Pydantic v2 schemas for scraped products, diffs, runs, and alert payloads."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class ProductRecord(BaseModel):
    """Validated normalized representation of a scraped catalog item."""

    model_config = ConfigDict(str_strip_whitespace=True, frozen=True)

    sku: str = Field(min_length=2, max_length=128)
    title: str = Field(min_length=1, max_length=500)
    category: str = Field(default="Catalog", min_length=1, max_length=120)
    price: Decimal = Field(gt=Decimal("0"), max_digits=12, decimal_places=2)
    currency: str = Field(default="GBP", min_length=3, max_length=3)
    in_stock: bool
    availability_text: str = Field(min_length=1, max_length=120)
    stock_count: int | None = Field(default=None, ge=0)
    rating: int = Field(ge=0, le=5)
    product_url: HttpUrl
    source: str = Field(min_length=1, max_length=64)
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("SKU must not be blank")
        return normalized

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if not code.isalpha() or len(code) != 3:
            raise ValueError("Currency must be a 3-letter ISO code")
        return code

    @field_validator("price", mode="before")
    @classmethod
    def coerce_price(cls, value: Any) -> Decimal:
        if isinstance(value, Decimal):
            return value.quantize(Decimal("0.01"))
        return Decimal(str(value)).quantize(Decimal("0.01"))


class PriceChangeEvent(BaseModel):
    """Detected price increase or decrease between consecutive snapshots."""

    model_config = ConfigDict(frozen=True)

    sku: str
    title: str
    product_url: str
    currency: str
    previous_price: Decimal
    current_price: Decimal
    delta: Decimal
    percent_change: float
    direction: Literal["drop", "increase"]


class StockChangeEvent(BaseModel):
    """Detected inventory availability transition between snapshots."""

    model_config = ConfigDict(frozen=True)

    sku: str
    title: str
    product_url: str
    previous_in_stock: bool
    current_in_stock: bool
    previous_stock_count: int | None = None
    current_stock_count: int | None = None


class DiffReport(BaseModel):
    """Aggregated change summary produced by comparing a run to stored history."""

    new_products: int = 0
    price_changes: list[PriceChangeEvent] = Field(default_factory=list)
    stock_changes: list[StockChangeEvent] = Field(default_factory=list)

    @property
    def price_drops(self) -> list[PriceChangeEvent]:
        return [event for event in self.price_changes if event.direction == "drop"]

    @property
    def price_increases(self) -> list[PriceChangeEvent]:
        return [event for event in self.price_changes if event.direction == "increase"]

    @property
    def has_alerts(self) -> bool:
        return bool(self.price_changes or self.stock_changes)


class RunSummary(BaseModel):
    """Execution metadata and quality counters for a single pipeline run."""

    run_id: str
    source: str
    fetcher: str
    pages_requested: int
    pages_scraped: int
    raw_items_parsed: int
    duplicates_removed: int
    validation_errors: int
    records_saved: int
    diff: DiffReport
    exported_files: list[str] = Field(default_factory=list)
    alert_dispatched: bool = False
    alert_dry_run: bool = True
    started_at: datetime
    finished_at: datetime
