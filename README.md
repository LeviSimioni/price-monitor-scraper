# Price Monitor Scraper

[![CI](https://github.com/LeviSimioni/price-monitor-scraper/actions/workflows/ci.yml/badge.svg)](https://github.com/LeviSimioni/price-monitor-scraper/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Pydantic v2](https://img.shields.io/badge/pydantic-v2-E92063)
![Polars](https://img.shields.io/badge/polars-exports-CD792C)
![Ruff](https://img.shields.io/badge/code%20style-ruff-D7FF64)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

A modular, production-ready Python pipeline for **automated competitor price monitoring, stock-change tracking, and structured catalog extraction**.

Built with **Python 3.12+**, **async `httpx`** (plus optional **Playwright** for JS-rendered storefronts), **`tenacity`** exponential backoff, **Pydantic v2** strict validation, **SQLite** snapshot diffing, **Polars** transformations/exports (`CSV`, `JSON`, `Parquet`), and **Slack/Discord** webhook alerts with local dry-run support.

---

## Business Problem & Solution

### The Problem
E-commerce, merchandising, and pricing teams rely on external catalog data to stay competitive, but ad-hoc scraping scripts break in production:
- Transient `429`/`5xx` responses abort full runs halfway through.
- Unvalidated HTML parsing silently injects malformed prices, encoding artifacts (`Â£`), or duplicate SKUs into downstream dashboards.
- Flat CSV dumps overwrite previous runs, making it impossible to detect price drops, price hikes, or stockouts automatically.
- Site-specific selectors are tangled with storage and export logic, turning every new storefront into a rewrite.

### The Solution
`price-monitor-scraper` separates **transport**, **site parsing**, **schema validation**, **historical diffing**, **analytics export**, and **alert delivery** into independent, testable components:
- **Adapter-first architecture:** Plug in any new e-commerce catalog by implementing a single `BaseSiteAdapter` class without touching storage, Polars exports, or alerting.
- **Resilient extraction:** Async `httpx` with bounded concurrency, polite request-per-second rate limiting, and `tenacity` exponential backoff with jitter. Switch to `--fetcher playwright` when a target requires JavaScript rendering.
- **Strict data contracts:** Every extracted item is validated and normalized through Pydantic v2 (`Decimal` pricing, ISO currency codes, bounded ratings, normalized SKUs) and deduplicated by SKU and canonical URL.
- **Automated change intelligence:** Every run persists timestamped snapshots in SQLite and compares against the previous snapshot per SKU to emit structured **price-drop**, **price-hike**, and **stock-change** events.
- **Analytics-ready delivery:** Polars cleans and aggregates the dataset into `products.csv`, `products.json`, `products.parquet`, `category_summary.json`, and `diff_report.json`, while dispatching Slack/Discord webhook alerts (or saving a formatted dry-run payload locally).

---

## Architecture

```mermaid
flowchart LR
    CLI["CLI / Docker Runner"] --> Pipe["PriceMonitorPipeline"]
    Pipe --> Fetch["Async Fetcher Layer\n(httpx + tenacity OR Playwright)\nRate Limiter + Semaphore"]
    Fetch --> Target["Target Storefront\n(books.toscrape.com sandbox)"]
    Fetch --> Adapter["Site Adapter\n(BaseSiteAdapter)"]
    Adapter --> Val["Pydantic v2 Validation\n& SKU/URL Deduplication"]
    Val --> DB[("SQLite Snapshot Store\n(Historical Diff Engine)")]
    DB --> Diff["DiffReport\n(Drops, Hikes, Stockouts)"]
    Val --> Polars["Polars Cleaning &\nCategory Aggregation"]
    Polars --> Exports["output/\nCSV · JSON · Parquet\ncategory_summary.json"]
    Diff --> Alerts["Webhook Notifier\n(Slack / Discord / Dry-Run)"]
```

---

## Quick Start

### 1. Local Setup (Python 3.12+)

```bash
git clone https://github.com/LeviSimioni/price-monitor-scraper.git
cd price-monitor-scraper

python -m venv .venv
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# macOS/Linux:          source .venv/bin/activate

pip install -e ".[dev]"
```

Run a live 5-page scrape against the public sandbox catalog (`https://books.toscrape.com`) and export all formats:

```bash
python -m price_monitor run --pages 5 --export all
```

Inspect stored run history or track price history for a specific SKU:

```bash
python -m price_monitor history --limit 10
python -m price_monitor history --sku ccd9ffa25efabdea
```

### 2. Optional Playwright Backend (JS-Rendered Targets)

```bash
pip install -e ".[browser]"
playwright install chromium

python -m price_monitor run --pages 2 --fetcher playwright --export all
```

### 3. One-Command Docker Execution

```bash
docker compose up --build
```

The container runs as a non-root user and persists the SQLite snapshot database in `./data/price_monitor.db` and all exported datasets in `./output/`.

---

## CLI Options & Configuration

All runtime settings can be configured via `.env` (see [`.env.example`](.env.example)) or CLI flags:

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--source` | `books_toscrape` | Registered site adapter name |
| `--pages` | `5` | Maximum catalog listing pages to crawl |
| `--category` | `None` | Optional category slug filter (e.g. `poetry_23`) |
| `--fetcher` | `http` | Transport backend: `http` (async `httpx`) or `playwright` |
| `--export` | `all` | Export formats: `all`, `csv`, `json`, `parquet`, `none` |
| `--no-details` | `False` | Skip per-product detail requests (listing fields only) |
| `--concurrency` | `5` | Maximum in-flight async requests |
| `--rate-limit` | `5.0` | Polite global ceiling in requests/second |
| `--webhook-url` | `None` | Slack or Discord webhook URL (`PRICE_MONITOR_WEBHOOK_URL`) |
| `--webhook-format` | `slack` | Payload schema: `slack` (Block Kit) or `discord` (Embeds) |
| `--dry-run` | `False` | Save and display webhook JSON locally without sending HTTP POST |

---

## Real Sample Output

Running `python -m price_monitor run --pages 5 --export all` scraped **5 catalog pages (100 products + 100 detail pages)** in ~22 seconds at a polite 5 req/s rate limit with zero validation errors:

### Run Summary (stdout)
```json
{
  "run_id": "run-20261204T234307Z-c1abda",
  "source": "books_toscrape",
  "fetcher": "http",
  "pages_requested": 5,
  "pages_scraped": 5,
  "raw_items_parsed": 100,
  "duplicates_removed": 0,
  "validation_errors": 0,
  "records_saved": 100,
  "diff": {
    "new_products": 100,
    "price_changes": [],
    "stock_changes": []
  },
  "exported_files": [
    "output/products.csv",
    "output/products.json",
    "output/category_summary.json",
    "output/products.parquet",
    "output/diff_report.json",
    "output/alert_payload.json"
  ],
  "alert_dispatched": false,
  "alert_dry_run": true
}
```

### Extracted Products (`output/products.csv` excerpt)
```csv
sku,title,category,price,currency,in_stock,availability_text,stock_count,rating,product_url
ccd9ffa25efabdea,Wall and Piece,Art,44.18,GBP,true,In stock (18 available),18,4,https://books.toscrape.com/catalogue/wall-and-piece_971/index.html
2597b5a345f45e1b,The Dirty Little Secrets of Getting Your Dream Job,Business,33.34,GBP,true,In stock (19 available),19,4,https://books.toscrape.com/catalogue/the-dirty-little-secrets-of-getting-your-dream-job_994/index.html
9f6568e9c95f60b0,The Bear and the Piano,Childrens,36.89,GBP,true,In stock (18 available),18,1,https://books.toscrape.com/catalogue/the-bear-and-the-piano_967/index.html
```

### Polars Category Aggregation (`output/category_summary.json` excerpt)
```json
[
  {
    "category": "Sequential Art",
    "product_count": 14,
    "avg_price": 31.91,
    "min_price": 10.16,
    "max_price": 52.29,
    "in_stock_rate_pct": 100.0,
    "avg_rating": 2.86
  },
  {
    "category": "Nonfiction",
    "product_count": 12,
    "avg_price": 32.48,
    "min_price": 16.77,
    "max_price": 56.06,
    "in_stock_rate_pct": 100.0,
    "avg_rating": 3.08
  },
  {
    "category": "Poetry",
    "product_count": 7,
    "avg_price": 36.24,
    "min_price": 14.27,
    "max_price": 57.31,
    "in_stock_rate_pct": 100.0,
    "avg_rating": 2.57
  }
]
```

### Webhook Dry-Run Payload (`output/alert_payload.json`)
When `PRICE_MONITOR_WEBHOOK_URL` is unset (or `--dry-run` is passed), the notifier generates the exact Slack Block Kit or Discord Embed JSON locally for safe testing:

```json
{
  "text": "Price Monitor Run Complete (books_toscrape) - 100 products tracked, 100 new",
  "blocks": [
    {
      "type": "header",
      "text": {
        "type": "plain_text",
        "text": "Price Monitor Run Complete (books_toscrape) - 100 products tracked, 100 new"
      }
    },
    {
      "type": "section",
      "fields": [
        { "type": "mrkdwn", "text": "*Run ID:*\n`run-20261204T234307Z-c1abda`" },
        { "type": "mrkdwn", "text": "*Source:*\n`books_toscrape`" },
        { "type": "mrkdwn", "text": "*Records Saved:*\n100" },
        { "type": "mrkdwn", "text": "*New Products:*\n100" }
      ]
    }
  ]
}
```

---

## Plugging In a New E-Commerce Target

To monitor any custom storefront, implement `BaseSiteAdapter` and register it in `src/price_monitor/adapters/__init__.py`:

```python
from price_monitor.adapters.base import BaseSiteAdapter, ListingItem, PageParseResult

class AcmeStoreAdapter(BaseSiteAdapter):
    source_name = "acme_store"
    base_url = "https://store.example.com"

    def start_url(self, category: str | None = None) -> str:
        return f"{self.base_url}/catalog"

    def parse_listing_page(self, html: str, page_url: str) -> PageParseResult:
        ...

    def parse_detail_page(self, html: str, item: ListingItem) -> ListingItem:
        ...
```

All retries, rate limiting, Pydantic validation, SKU deduplication, SQLite price/stock diffing, Polars exports, and webhook alerts work automatically with zero changes.

---

## Testing & Code Quality

The entire `pytest` suite runs **100% offline** using deterministic local HTML fixtures — no external network dependency in CI:

```bash
ruff check .
ruff format --check .
pytest
```

Test coverage includes:
- Offline HTML listing & detail parsing (pagination, relative URLs, ratings, stock count, mojibake cleanup)
- Strict Pydantic v2 field validation & normalization
- SKU and canonical URL deduplication + graceful fallback on single-page fetch errors
- Cross-run SQLite diff detection (price drops, price increases, stockouts, new SKUs, SKU history)
- Polars multi-format export verification (`CSV`, `JSON`, `Parquet`, `category_summary.json`)
- Slack/Discord webhook payload formatting and local dry-run persistence

GitHub Actions (`.github/workflows/ci.yml`) runs `ruff check`, `ruff format --check`, and `pytest` automatically on every push and Pull Request.

---

## Project Structure

```text
price-monitor-scraper/
├── .github/workflows/ci.yml        # Automated Ruff + Pytest CI pipeline
├── src/price_monitor/
│   ├── adapters/                   # Decoupled storefront adapters (books.toscrape.com)
│   ├── fetchers/                   # Async httpx + tenacity & optional Playwright fetchers
│   ├── storage/                    # SQLite snapshot persistence & price/stock diff engine
│   ├── alerts.py                   # Slack/Discord webhook notifier + dry-run mode
│   ├── cli.py                      # CLI (`run` and `history` subcommands)
│   ├── config.py                   # Pydantic Settings (.env + CLI overrides)
│   ├── exporters.py                # Polars cleaning, aggregation & CSV/JSON/Parquet export
│   ├── logging_config.py           # Structured JSON logger
│   ├── pipeline.py                 # End-to-end async orchestrator
│   └── schemas.py                  # Strict Pydantic v2 data contracts
├── tests/                          # 100% offline pytest suite + local HTML fixtures
├── Dockerfile                      # Production Python 3.12-slim non-root container
├── docker-compose.yml              # One-command local run with mounted data/ and output/
└── pyproject.toml                  # Dependencies, Ruff, and Pytest configuration
```

---

## Ethical Scraping & Target Notice

The default adapter targets [`https://books.toscrape.com`](https://books.toscrape.com), a public sandbox explicitly built for scraping demos and automated testing. When adapting this pipeline to production targets, always comply with target terms of service, `robots.txt` policies, and conservative rate limits.

## License

MIT — see [LICENSE](LICENSE).
