"""Fetch Indonesia real-time trends and convert them into affiliate-relevant content angles."""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from typing import Any

import requests

logger = logging.getLogger("threads_autoposter.trends")

TRENDS_RSS_URL = "https://trends.google.com/trending/rss?geo=ID"
_CACHE_TTL_SECONDS = 1800  # 30 minutes
_cache: dict[str, Any] = {"ts": 0.0, "items": []}


def _fetch_raw_trends(limit: int = 12) -> list[str]:
    try:
        resp = requests.get(TRENDS_RSS_URL, timeout=10)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        titles: list[str] = []
        for item in root.findall(".//item")[:limit]:
            title_el = item.find("title")
            if title_el is not None and title_el.text:
                titles.append(title_el.text.strip())
        return titles
    except (requests.RequestException, ET.ParseError) as exc:
        logger.warning("Failed to fetch Google Trends RSS: %s", exc)
        return []


def get_indonesia_trends(limit: int = 5, force_refresh: bool = False) -> list[dict[str, str]]:
    """Return affiliate-relevant content angles based on current Indonesia context/trends."""
    now = time.time()
    if not force_refresh and _cache["items"] and (now - _cache["ts"] < _CACHE_TTL_SECONDS):
        return _cache["items"][:limit]

    raw_trends = _fetch_raw_trends(limit=12)
    try:
        from src.content_generator import get_ai_provider

        provider = get_ai_provider()
        sys_p = (
            "Kamu adalah strategist konten Threads untuk affiliate Shopee Indonesia "
            "(niche: Perlengkapan Rumah & Dapur, Gadget & Meja Kerja, Fashion & Skincare)."
        )
        usr_p = (
            f"Tren Google Indonesia hari ini: {', '.join(raw_trends) if raw_trends else 'tidak tersedia'}.\n"
            "Buat 4 ide angle konten singkat yang RELATE untuk jualan/review produk affiliate di Threads "
            "(abaikan berita bola/politik/artis yang tidak nyambung; fokus ke cuaca, musim, kebiasaan harian, gajian, atau masalah rumah/kerja/gaya).\n"
            "Format output: 1 baris per ide, maksimal 8 kata per baris, tanpa nomor atau bullet."
        )
        raw = provider.generate_text(sys_p, usr_p)
        lines = [ln.strip("-•* 0123456789.") for ln in raw.splitlines() if ln.strip()]
        items = [{"title": ln, "traffic": ""} for ln in lines[:limit] if ln]
        if items:
            _cache["ts"] = now
            _cache["items"] = items
            return items
    except Exception as exc:
        logger.warning("Failed to generate affiliate trend angles: %s", exc)

    fallback = [
        {"title": "Cuaca panas/hujan -> solusi praktis harian", "traffic": ""},
        {"title": "Masalah rumah & dapur biar gak ribet", "traffic": ""},
        {"title": "Setup meja kerja rapi & produktif", "traffic": ""},
        {"title": "Barang worth-it buat harian", "traffic": ""},
    ]
    return fallback[:limit]
