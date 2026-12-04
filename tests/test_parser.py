"""Offline HTML parser tests using local fixtures."""

from __future__ import annotations

from pathlib import Path

from price_monitor.adapters.books_toscrape import BooksToScrapeAdapter

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_parse_listing_page_extracts_items_and_pagination() -> None:
    adapter = BooksToScrapeAdapter()
    html = (FIXTURES_DIR / "books_catalogue_page1.html").read_text(encoding="utf-8")
    page_url = "https://books.toscrape.com/catalogue/page-1.html"

    result = adapter.parse_listing_page(html, page_url)

    assert len(result.items) == 3
    assert result.next_page_url == "https://books.toscrape.com/catalogue/page-2.html"

    first = result.items[0]
    assert first.title == "A Light in the Attic"
    assert first.price == "51.77"
    assert first.currency == "GBP"
    assert first.rating == 3
    assert first.in_stock is True
    assert first.sku == "a-light-in-the-attic_1000"
    assert first.product_url == (
        "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
    )

    # Mojibake prefix ("Â£53.74") is normalized cleanly.
    second = result.items[1]
    assert second.price == "53.74"
    assert second.currency == "GBP"
    assert second.rating == 1

    third = result.items[2]
    assert third.in_stock is False
    assert third.rating == 5


def test_parse_detail_page_enriches_sku_category_and_stock_count() -> None:
    adapter = BooksToScrapeAdapter()
    listing_html = (FIXTURES_DIR / "books_catalogue_page1.html").read_text(encoding="utf-8")
    detail_html = (FIXTURES_DIR / "book_detail_sample.html").read_text(encoding="utf-8")

    listing = adapter.parse_listing_page(
        listing_html,
        "https://books.toscrape.com/catalogue/page-1.html",
    )
    enriched = adapter.parse_detail_page(detail_html, listing.items[0])

    assert enriched.sku == "a897fe39b1053632"
    assert enriched.category == "Poetry"
    assert enriched.in_stock is True
    assert enriched.stock_count == 22
    assert enriched.price == "51.77"
    assert enriched.currency == "GBP"
