"""Decoupled site adapter interface for plugging in e-commerce targets."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ListingItem:
    """Intermediate unvalidated product payload extracted from a catalog listing page."""

    sku: str
    title: str
    category: str
    price: str
    currency: str
    in_stock: bool
    availability_text: str
    stock_count: int | None
    rating: int
    product_url: str
    source: str

    def to_record_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "title": self.title,
            "category": self.category,
            "price": self.price,
            "currency": self.currency,
            "in_stock": self.in_stock,
            "availability_text": self.availability_text,
            "stock_count": self.stock_count,
            "rating": self.rating,
            "product_url": self.product_url,
            "source": self.source,
        }


@dataclass(frozen=True, slots=True)
class PageParseResult:
    """Parsed listing items plus the optional pagination link for the next page."""

    items: list[ListingItem]
    next_page_url: str | None


class BaseSiteAdapter(ABC):
    """Abstract adapter encapsulating site-specific URL rules and HTML selectors."""

    source_name: str = ""
    base_url: str = ""

    @abstractmethod
    def start_url(self, category: str | None = None) -> str:
        """Return the initial listing page URL to start crawling."""

    @abstractmethod
    def parse_listing_page(self, html: str, page_url: str) -> PageParseResult:
        """Extract product cards and next-page link from a listing page."""

    @abstractmethod
    def parse_detail_page(self, html: str, item: ListingItem) -> ListingItem:
        """Enrich a listing item with detail-page metadata (exact SKU, category, stock count)."""
