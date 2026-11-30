"""Load Shopee affiliate product links from a public Google Sheet (CSV export)."""

from __future__ import annotations

import csv
import io
import logging
from typing import Any

import requests

from src.utils import get_env_var

logger = logging.getLogger("threads_autoposter.sheets_loader")


def fetch_affiliate_links_from_sheet(account_name: str | None = None) -> list[dict[str, Any]]:
    """Fetch affiliate links from Google Sheets CSV export.

    Expected columns in the sheet (case-insensitive):
    - account (optional: if empty, applies to all accounts)
    - product_name
    - url
    - description (optional)
    """
    sheet_id = get_env_var("GOOGLE_SHEET_ID")
    sheet_name = get_env_var("GOOGLE_SHEET_NAME", "link_shoope")
    if not sheet_id:
        return []

    csv_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name}"
    try:
        resp = requests.get(csv_url, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Failed to fetch Google Sheet '%s': %s", sheet_name, exc)
        return []

    text = resp.text.strip()
    if not text:
        return []

    reader = csv.DictReader(io.StringIO(text))
    links: list[dict[str, Any]] = []
    for row in reader:
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        url = norm.get("url") or norm.get("link") or ""
        product_name = norm.get("product_name") or norm.get("produk") or norm.get("nama_produk") or ""
        if not url or not product_name:
            continue

        row_account = norm.get("account") or norm.get("akun") or ""
        if account_name and row_account and row_account != account_name:
            continue

        links.append(
            {
                "id": norm.get("id") or "",
                "product_name": product_name,
                "url": url,
                "description": norm.get("description") or norm.get("deskripsi") or "",
                "price": norm.get("price") or norm.get("harga") or "",
                "topic_tag": norm.get("topic_tag") or norm.get("community") or norm.get("topic") or "",
            }
        )

    logger.info("Loaded %d affiliate link(s) from Google Sheet '%s'.", len(links), sheet_name)
    return links


def fetch_new_products_from_sheet() -> list[dict[str, Any]]:
    """Fetch all rows from Google Sheet where tag/status is 'new' (case-insensitive)."""
    sheet_id = get_env_var("GOOGLE_SHEET_ID")
    sheet_name = get_env_var("GOOGLE_SHEET_NAME", "link_shoope")
    if not sheet_id:
        return []

    csv_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name}"
    try:
        resp = requests.get(csv_url, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Failed to fetch Google Sheet '%s': %s", sheet_name, exc)
        return []

    text = resp.text.strip()
    if not text:
        return []

    reader = csv.DictReader(io.StringIO(text))
    items: list[dict[str, Any]] = []
    for row in reader:
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        status_key = next((k for k in norm if k.startswith("status_product")), None)
        acc_key = next((k for k in norm if k.startswith("account")), None)

        tag_val = (
            (norm.get(status_key) if status_key else "")
            or norm.get("tag")
            or norm.get("status")
            or ""
        ).lower()
        if tag_val != "new":
            continue

        url = norm.get("url") or norm.get("link") or ""
        product_name = norm.get("product_name") or norm.get("produk") or norm.get("nama_produk") or ""
        if not url or not product_name:
            continue

        items.append(
            {
                "id": norm.get("id") or "",
                "account": (norm.get(acc_key) if acc_key else "") or norm.get("akun") or "",
                "product_name": product_name,
                "url": url,
                "description": norm.get("description") or norm.get("deskripsi") or "",
                "price": norm.get("price") or norm.get("harga") or "",
                "topic_tag": norm.get("topic_tag") or norm.get("community") or norm.get("topic") or "",
            }
        )

    logger.info("Found %d 'new' product(s) in Google Sheet '%s'.", len(items), sheet_name)
    return items


def update_sheet_tag(
    url: str,
    tag: str | None = None,
    post_count: int | None = None,
    status_product: str | None = None,
    product_id: str | None = None,
    topic_tag: str | None = None,
) -> bool:
    """Update 'tag', 'post_count', 'status_product', 'id', and/or 'topic_tag' in Google Sheet."""
    webhook_url = get_env_var("GOOGLE_SHEET_WEBHOOK_URL")
    if not webhook_url or not url:
        return False

    sheet_name = get_env_var("GOOGLE_SHEET_NAME", "link_shoope")
    payload: dict[str, Any] = {
        "sheet_name": sheet_name,
        "url": url,
    }
    if tag is not None:
        payload["tag"] = tag
    if post_count is not None:
        payload["post_count"] = post_count
    if status_product is not None:
        payload["status_product"] = status_product
    if product_id is not None:
        payload["id"] = product_id
    if topic_tag is not None:
        payload["topic_tag"] = topic_tag
    try:
        resp = requests.post(webhook_url, json=payload, timeout=15)
        resp.raise_for_status()
        logger.info("Updated Google Sheet for %s -> %s", url, resp.text)
        return True
    except requests.RequestException as exc:
        logger.warning("Failed to update Google Sheet tag for %s: %s", url, exc)
        return False
