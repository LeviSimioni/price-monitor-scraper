"""Site adapter registry."""

from __future__ import annotations

from price_monitor.adapters.base import BaseSiteAdapter, ListingItem, PageParseResult
from price_monitor.adapters.books_toscrape import BooksToScrapeAdapter

_ADAPTERS: dict[str, type[BaseSiteAdapter]] = {
    BooksToScrapeAdapter.source_name: BooksToScrapeAdapter,
}


def get_adapter(source: str) -> BaseSiteAdapter:
    """Instantiate a registered site adapter by name."""
    adapter_cls = _ADAPTERS.get(source)
    if adapter_cls is None:
        supported = ", ".join(sorted(_ADAPTERS))
        raise ValueError(f"Unknown source {source!r}. Supported adapters: {supported}")
    return adapter_cls()


__all__ = [
    "BaseSiteAdapter",
    "BooksToScrapeAdapter",
    "ListingItem",
    "PageParseResult",
    "get_adapter",
]
