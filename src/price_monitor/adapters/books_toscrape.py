"""Site adapter for the public sandbox catalog https://books.toscrape.com."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from price_monitor.adapters.base import BaseSiteAdapter, ListingItem, PageParseResult

_RATING_MAP: dict[str, int] = {
    "Zero": 0,
    "One": 1,
    "Two": 2,
    "Three": 3,
    "Four": 4,
    "Five": 5,
}

_CURRENCY_MAP: dict[str, str] = {
    "£": "GBP",
    "$": "USD",
    "€": "EUR",
}

_PRICE_PATTERN = re.compile(r"([£$€])?\s*([0-9]+(?:\.[0-9]{1,2})?)")
_STOCK_COUNT_PATTERN = re.compile(r"\((\d+)\s+available\)", re.IGNORECASE)


def _parse_price(raw_price: str) -> tuple[str, str]:
    cleaned = raw_price.replace("\u00c2", "").strip()
    match = _PRICE_PATTERN.search(cleaned)
    if not match:
        raise ValueError(f"Unable to parse price from {raw_price!r}")
    symbol, amount = match.group(1) or "£", match.group(2)
    currency = _CURRENCY_MAP.get(symbol, "GBP")
    return amount, currency


def _parse_rating(card: Tag) -> int:
    rating_el = card.select_one("p.star-rating")
    if rating_el is None:
        return 0
    classes = rating_el.get("class") or []
    for cls in classes:
        if cls in _RATING_MAP:
            return _RATING_MAP[cls]
    return 0


def _parse_stock_count(text: str) -> int | None:
    match = _STOCK_COUNT_PATTERN.search(text)
    return int(match.group(1)) if match else None


def _slug_sku_from_url(product_url: str) -> str:
    path_parts = [part for part in urlparse(product_url).path.split("/") if part]
    if len(path_parts) >= 2 and path_parts[-1] == "index.html":
        return path_parts[-2].lower()
    return (path_parts[-1] if path_parts else "unknown").lower()


class BooksToScrapeAdapter(BaseSiteAdapter):
    """Adapter for https://books.toscrape.com supporting listing and detail enrichment."""

    source_name = "books_toscrape"
    base_url = "https://books.toscrape.com"

    def start_url(self, category: str | None = None) -> str:
        if category:
            slug = category.strip().lower().replace(" ", "-")
            return f"{self.base_url}/catalogue/category/books/{slug}/index.html"
        return f"{self.base_url}/catalogue/page-1.html"

    def parse_listing_page(self, html: str, page_url: str) -> PageParseResult:
        soup = BeautifulSoup(html, "html.parser")
        category = self._extract_listing_category(soup)
        items: list[ListingItem] = []

        for card in soup.select("article.product_pod"):
            link = card.select_one("h3 a")
            price_el = card.select_one("p.price_color")
            availability_el = card.select_one("p.availability")
            if link is None or price_el is None:
                continue

            href = str(link.get("href", "")).strip()
            if not href:
                continue

            product_url = urljoin(page_url, href)
            title = str(link.get("title") or link.get_text(strip=True)).strip()
            amount, currency = _parse_price(price_el.get_text(strip=True))
            availability_text = (
                " ".join(availability_el.get_text(strip=True).split())
                if availability_el is not None
                else "Unknown"
            )
            in_stock = "in stock" in availability_text.lower()
            rating = _parse_rating(card)

            items.append(
                ListingItem(
                    sku=_slug_sku_from_url(product_url),
                    title=title,
                    category=category,
                    price=amount,
                    currency=currency,
                    in_stock=in_stock,
                    availability_text=availability_text,
                    stock_count=_parse_stock_count(availability_text),
                    rating=rating,
                    product_url=product_url,
                    source=self.source_name,
                )
            )

        next_link = soup.select_one("li.next a")
        next_page_url = (
            urljoin(page_url, str(next_link.get("href", "")).strip())
            if next_link is not None and next_link.get("href")
            else None
        )

        return PageParseResult(items=items, next_page_url=next_page_url)

    def parse_detail_page(self, html: str, item: ListingItem) -> ListingItem:
        soup = BeautifulSoup(html, "html.parser")

        table_data: dict[str, str] = {}
        for row in soup.select("table.table tr"):
            header = row.find("th")
            value = row.find("td")
            if header is not None and value is not None:
                table_data[header.get_text(strip=True).lower()] = value.get_text(strip=True)

        sku = table_data.get("upc", item.sku).strip().lower()
        availability_text = table_data.get("availability", item.availability_text).strip()
        in_stock = "in stock" in availability_text.lower()
        stock_count = _parse_stock_count(availability_text)

        price = item.price
        currency = item.currency
        raw_price = table_data.get("price (incl. tax)")
        if raw_price:
            price, currency = _parse_price(raw_price)

        category = item.category
        breadcrumbs = [
            " ".join(li.get_text(strip=True).split())
            for li in soup.select("ul.breadcrumb li")
            if li.get_text(strip=True)
        ]
        # Breadcrumb format: Home > Books > <Category> > <Book Title>
        if len(breadcrumbs) >= 4:
            category = breadcrumbs[2]

        return ListingItem(
            sku=sku,
            title=item.title,
            category=category,
            price=price,
            currency=currency,
            in_stock=in_stock,
            availability_text=availability_text,
            stock_count=stock_count,
            rating=item.rating,
            product_url=item.product_url,
            source=item.source,
        )

    @staticmethod
    def _extract_listing_category(soup: BeautifulSoup) -> str:
        header = soup.select_one("div.page-header h1")
        if header is None:
            return "Catalog"
        heading = " ".join(header.get_text(strip=True).split())
        if not heading or heading.lower() == "all products":
            return "Catalog"
        return heading
