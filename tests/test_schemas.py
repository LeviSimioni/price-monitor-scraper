"""Strict Pydantic v2 schema validation tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from price_monitor.schemas import ProductRecord


def _valid_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "sku": "  A897FE39B1053632  ",
        "title": "  A Light in the Attic  ",
        "category": "Poetry",
        "price": "51.7",
        "currency": "gbp",
        "in_stock": True,
        "availability_text": "In stock (22 available)",
        "stock_count": 22,
        "rating": 4,
        "product_url": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
        "source": "books_toscrape",
    }
    payload.update(overrides)
    return payload


def test_product_record_normalizes_valid_input() -> None:
    record = ProductRecord.model_validate(_valid_payload())

    assert record.sku == "a897fe39b1053632"
    assert record.title == "A Light in the Attic"
    assert record.price == Decimal("51.70")
    assert record.currency == "GBP"
    assert record.rating == 4


@pytest.mark.parametrize(
    "invalid_override",
    [
        {"price": "0"},
        {"price": "-12.50"},
        {"rating": 6},
        {"rating": -1},
        {"currency": "US"},
        {"currency": "123"},
        {"sku": " "},
        {"product_url": "not-a-valid-url"},
        {"stock_count": -3},
    ],
)
def test_product_record_rejects_invalid_fields(invalid_override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ProductRecord.model_validate(_valid_payload(**invalid_override))
