"""End-to-end async scraping, validation, deduplication, diffing, export, and alerting pipeline."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from price_monitor.adapters.base import BaseSiteAdapter, ListingItem
from price_monitor.alerts import WebhookFormat, dispatch_alert
from price_monitor.exporters import ExportFormat, export_outputs
from price_monitor.fetchers.base import AsyncFetcher
from price_monitor.schemas import ProductRecord, RunSummary
from price_monitor.storage.sqlite_repo import SnapshotRepository

logger = logging.getLogger(__name__)


def deduplicate_records(records: Sequence[ProductRecord]) -> tuple[list[ProductRecord], int]:
    """Deduplicate validated records by SKU and canonical product URL."""
    seen_skus: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[ProductRecord] = []
    removed = 0

    for record in records:
        canonical_url = str(record.product_url).rstrip("/").lower()
        if record.sku in seen_skus or canonical_url in seen_urls:
            removed += 1
            continue
        seen_skus.add(record.sku)
        seen_urls.add(canonical_url)
        unique.append(record)

    return unique, removed


class PriceMonitorPipeline:
    """Orchestrates extraction, schema validation, snapshot diffing, exports, and alerts."""

    def __init__(
        self,
        *,
        adapter: BaseSiteAdapter,
        fetcher: AsyncFetcher,
        repository: SnapshotRepository,
        output_dir: Path,
        webhook_url: str | None = None,
        webhook_format: WebhookFormat = "slack",
        dry_run_alerts: bool = False,
    ) -> None:
        self._adapter = adapter
        self._fetcher = fetcher
        self._repository = repository
        self._output_dir = Path(output_dir)
        self._webhook_url = webhook_url
        self._webhook_format = webhook_format
        self._dry_run_alerts = dry_run_alerts

    async def _enrich_item(self, item: ListingItem) -> ListingItem:
        try:
            detail_page = await self._fetcher.fetch(item.product_url)
            return self._adapter.parse_detail_page(detail_page.html, item)
        except Exception as exc:
            logger.warning(
                "Falling back to listing-page data after detail fetch failed",
                extra={
                    "event": "detail_fetch_fallback",
                    "product_url": item.product_url,
                    "error": str(exc),
                },
            )
            return item

    async def run(
        self,
        *,
        max_pages: int = 5,
        category: str | None = None,
        enrich_details: bool = True,
        export_format: ExportFormat = "all",
    ) -> RunSummary:
        """Execute a complete monitoring run and persist all artifacts."""
        run_id = f"run-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        started_at = datetime.now(UTC)

        logger.info(
            "Starting price monitor pipeline run",
            extra={
                "event": "pipeline_start",
                "run_id": run_id,
                "source": self._adapter.source_name,
                "fetcher": self._fetcher.name,
                "max_pages": max_pages,
                "category": category,
                "enrich_details": enrich_details,
            },
        )

        listing_items: list[ListingItem] = []
        pages_scraped = 0
        current_url: str | None = self._adapter.start_url(category=category)

        while current_url and pages_scraped < max_pages:
            fetch_result = await self._fetcher.fetch(current_url)
            parsed = self._adapter.parse_listing_page(fetch_result.html, fetch_result.url)
            listing_items.extend(parsed.items)
            pages_scraped += 1

            logger.info(
                "Scraped catalog listing page",
                extra={
                    "event": "page_scraped",
                    "run_id": run_id,
                    "page_number": pages_scraped,
                    "items_found": len(parsed.items),
                    "url": fetch_result.url,
                },
            )
            current_url = parsed.next_page_url

        if enrich_details and listing_items:
            enriched_items = list(
                await asyncio.gather(*(self._enrich_item(item) for item in listing_items))
            )
        else:
            enriched_items = listing_items

        validated_records: list[ProductRecord] = []
        validation_errors = 0
        for item in enriched_items:
            try:
                validated_records.append(ProductRecord.model_validate(item.to_record_dict()))
            except ValidationError as exc:
                validation_errors += 1
                logger.warning(
                    "Discarded invalid product payload",
                    extra={
                        "event": "validation_error",
                        "run_id": run_id,
                        "product_url": item.product_url,
                        "errors": exc.errors(),
                    },
                )

        deduped_records, duplicates_removed = deduplicate_records(validated_records)
        diff = self._repository.compute_diff(self._adapter.source_name, deduped_records)

        finished_at = datetime.now(UTC)
        self._repository.save_run(
            run_id=run_id,
            source=self._adapter.source_name,
            fetcher=self._fetcher.name,
            pages_scraped=pages_scraped,
            duplicates_removed=duplicates_removed,
            validation_errors=validation_errors,
            records=deduped_records,
            diff=diff,
            started_at=started_at,
            finished_at=finished_at,
        )

        exported_files = export_outputs(
            records=deduped_records,
            diff=diff,
            output_dir=self._output_dir,
            export_format=export_format,
        )

        dispatched, is_dry_run, payload_path = await dispatch_alert(
            run_id=run_id,
            source=self._adapter.source_name,
            records_saved=len(deduped_records),
            diff=diff,
            output_dir=self._output_dir,
            webhook_url=self._webhook_url,
            webhook_format=self._webhook_format,
            dry_run=self._dry_run_alerts,
        )
        exported_files.append(str(payload_path))

        summary = RunSummary(
            run_id=run_id,
            source=self._adapter.source_name,
            fetcher=self._fetcher.name,
            pages_requested=max_pages,
            pages_scraped=pages_scraped,
            raw_items_parsed=len(listing_items),
            duplicates_removed=duplicates_removed,
            validation_errors=validation_errors,
            records_saved=len(deduped_records),
            diff=diff,
            exported_files=exported_files,
            alert_dispatched=dispatched,
            alert_dry_run=is_dry_run,
            started_at=started_at,
            finished_at=finished_at,
        )

        logger.info(
            "Price monitor pipeline run finished",
            extra={
                "event": "pipeline_complete",
                "run_id": run_id,
                "records_saved": summary.records_saved,
                "duplicates_removed": summary.duplicates_removed,
                "price_changes": len(diff.price_changes),
                "stock_changes": len(diff.stock_changes),
                "exported_files": len(exported_files),
            },
        )
        return summary
