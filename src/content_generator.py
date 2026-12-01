"""AI content generator with pluggable providers (Gemini / Anthropic) and anti-duplicate check."""

from __future__ import annotations

import logging
import random
import uuid
from abc import ABC, abstractmethod
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from src.sheets_loader import fetch_affiliate_links_from_sheet
from src.utils import (
    HISTORY_PATH,
    JAKARTA_TZ,
    QUEUE_PATH,
    get_env_var,
    load_json_list,
    save_json_list,
)

logger = logging.getLogger("threads_autoposter.content_generator")

CONTENT_FORMATS = [
    "tips singkat",
    "opini atau pertanyaan pancingan diskusi",
    "cerita pendek yang relate",
    "review singkat produk",
    "fun fact ringan",
]


class BaseAIProvider(ABC):
    """Pluggable interface for AI text generation."""

    @abstractmethod
    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """Generate text from system and user prompts."""


class GeminiProvider(BaseAIProvider):
    """Google Gemini provider using google-genai SDK with model fallback."""

    FALLBACK_MODELS = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
    ]

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        from google import genai
        from google.genai import types

        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=30000),
        )
        self.model = model

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        from google.genai import errors as genai_errors

        models_to_try = [self.model] + [m for m in self.FALLBACK_MODELS if m != self.model]
        last_exc: Exception | None = None
        for model_name in models_to_try:
            try:
                response = self.client.models.generate_content(
                    model=model_name,
                    contents=f"{system_prompt}\n\n{user_prompt}",
                )
                return (response.text or "").strip()
            except genai_errors.APIError as exc:
                last_exc = exc
                logger.warning("Gemini model '%s' failed (%s); trying next fallback...", model_name, exc)
                continue
        raise last_exc if last_exc else RuntimeError("All Gemini models failed.")


class AnthropicProvider(BaseAIProvider):
    """Anthropic Claude provider using anthropic SDK."""

    def __init__(self, api_key: str, model: str = "claude-3-5-haiku-latest") -> None:
        import anthropic

        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        message = self.client.messages.create(
            model=self.model,
            max_tokens=400,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        blocks = [b.text for b in message.content if hasattr(b, "text")]
        return "\n".join(blocks).strip()


def get_ai_provider() -> BaseAIProvider:
    """Instantiate AI provider based on AI_PROVIDER and AI_API_KEY env vars."""
    provider_name = get_env_var("AI_PROVIDER", "gemini").lower()
    api_key = get_env_var("AI_API_KEY")
    if not api_key:
        raise ValueError("AI_API_KEY is not set in .env")

    if provider_name == "gemini":
        return GeminiProvider(api_key=api_key)
    if provider_name == "anthropic":
        return AnthropicProvider(api_key=api_key)
    raise ValueError(f"Unsupported AI_PROVIDER: {provider_name}. Use 'gemini' or 'anthropic'.")


def is_too_similar(candidate: str, existing_texts: list[str], threshold: float = 0.72) -> bool:
    """Check if candidate text is too similar to any existing post."""
    cand_norm = candidate.lower().strip()
    for old in existing_texts:
        ratio = SequenceMatcher(None, cand_norm, old.lower().strip()).ratio()
        if ratio >= threshold:
            return True
    return False


def _build_prompts(
    account: dict[str, Any],
    post_type: str,
    fmt: str,
    product: dict[str, Any] | None,
) -> tuple[str, str]:
    allowed = ", ".join(account.get("allowed_topics", []))
    forbidden = ", ".join(account.get("forbidden_topics", []))

    system_prompt = (
        f"Kamu adalah penulis konten Threads untuk akun {account.get('username', account['name'])}.\n"
        f"Persona: {account.get('persona', '')}\n"
        f"Niche: {account.get('niche', '')}\n"
        f"Tone: {account.get('tone', 'santai dan natural')}\n"
        f"Bahasa: {account.get('language', 'Indonesia santai')}\n"
        f"Topik yang boleh dibahas: {allowed}\n"
        f"Topik yang DILARANG: {forbidden}\n\n"
        "ATURAN KETAT:\n"
        "- Tulis dalam bahasa Indonesia santai dan natural seperti orang biasa ngetik di HP di Threads.\n"
        "- Tanda baca (titik, koma, huruf kapital) JANGAN terlalu rapi/baku seperti artikel—sesekali pakai huruf kecil di awal kalimat atau tanpa titik di akhir baris, biar terasa real manusia.\n"
        "- DILARANG pakai pembuka klise AI seperti 'Di era sekarang...', 'Tak dapat dipungkiri...', 'Pernahkah kamu...', atau 'Simak tips berikut!'.\n"
        "- Maksimal 1-2 emoji (atau tanpa emoji sama sekali) dan hindari tanda seru berlebihan.\n"
        "- Maksimal 480 karakter (WAJIB di bawah 500 karakter).\n"
        "- JANGAN membuat klaim palsu (testimoni palsu, klaim kesehatan/medis, atau harga/diskon yang dikarang).\n"
        "- Output HANYA teks postingan saja, tanpa tanda kutip pembuka/penutup atau penjelasan tambahan."
    )

    if post_type == "promo" and product:
        desc = product.get("description", "").strip() or "(tidak ada deskripsi tambahan, fokus pada kegunaan umum produk secara realistis)"
        user_prompt = (
            f"Buat 1 postingan Threads dengan gaya '{fmt}' yang terasa 100% seperti tulisan manusia biasa di Threads, "
            f"fokus pada solusi dari masalah sehari-hari.\n"
            f"- Produk: {product['product_name']}\n"
            f"- Detail realistis: {desc}\n"
            f"- Link: {product['url']}\n\n"
            "Panduan penulisan agar anti-skip, high-reach & manusiawi:\n"
            "1. Baris pertama WAJIB jadi hook anti-skip (kalimat pendek yang bikin orang berhenti scroll karena relate atau penasaran).\n"
            "2. Ceritakan bagaimana produk ini jadi solusi praktisnya secara jujur dan santai (jangan mengarang harga, diskon, atau klaim palsu).\n"
            "3. Pakai bahasa ngobrol Indonesia yang luwes (boleh pakai kata seperti 'sih', 'tuh', 'soalnya', 'lumayan', 'kepake'), jangan kaku seperti artikel atau brosur.\n"
            "4. Di akhir, beri ajakan ringan yang tulus dan tidak memaksa (misal: 'yang lagi ngalamin hal sama bisa cek di sini:' atau 'kalau lagi butuh, ini linknya:'), tanpa tagar #affiliate.\n"
            "5. Kalimat pendek-pendek (1-2 kalimat per baris) agar enak dibaca di Threads.\n\n"
            "FORMAT OUTPUT WAJIB:\n"
            "Baris 1: TOPIC: <1-3 kata nama komunitas/topik Threads yang paling cocok untuk produk & solusinya, misal: Tips Rumah, Gadget & Tech, Fashion Harian, Skincare, Parenting>\n"
            "Baris 2: ---\n"
            "Baris 3 dst: <isi postingan Threads>"
        )
    else:
        user_prompt = (
            f"Buat 1 postingan Threads non-promosi dengan format '{fmt}' sesuai niche dan persona akun. "
            "Jangan menyertakan link jualan."
        )

    return system_prompt, user_prompt


def _fallback_dry_run_text(
    account: dict[str, Any],
    post_type: str,
    fmt: str,
    product: dict[str, Any] | None,
    index: int,
) -> str:
    """Generate a deterministic-yet-varied sample draft when AI_API_KEY is absent in dry-run."""
    niche = account.get("niche", "harian")
    if post_type == "promo" and product:
        return (
            f"[{fmt}] Lagi beresin rutinitas {niche}, ternyata {product['product_name']} "
            f"kepake banget buat sehari-hari. Cek detailnya di sini: {product['url']} #affiliate"
        )[:495]
    return (
        f"[{fmt} #{index}] Kadang hal kecil di seputar {niche} justru paling kerasa efeknya "
        f"kalau dilakuin konsisten. Kalau versi kamu gimana?"
    )[:495]


MAX_POSTS_PER_PRODUCT = 3


def get_product_post_counts(history: list[dict[str, Any]]) -> dict[str, int]:
    """Count how many times each product URL has been posted."""
    counts: dict[str, int] = {}
    for item in history:
        if item.get("status") != "posted":
            continue
        url = item.get("product_url")
        if url:
            counts[url] = counts.get(url, 0) + 1
    return counts


def generate_drafts(
    account: dict[str, Any],
    count: int = 1,
    auto_approve: bool = False,
    dry_run: bool = False,
    only_url: str | None = None,
) -> list[dict[str, Any]]:
    """Generate `count` content drafts for an account and save them to data/queue.json."""
    queue = load_json_list(QUEUE_PATH)
    history = load_json_list(HISTORY_PATH)
    existing_texts = [item.get("text", "") for item in queue + history if item.get("text")]
    post_counts = get_product_post_counts(history)

    provider: BaseAIProvider | None = None
    try:
        provider = get_ai_provider()
    except ValueError as exc:
        if dry_run:
            logger.warning("AI provider unavailable (%s); using dry-run sample generator.", exc)
        else:
            raise

    sheet_links = fetch_affiliate_links_from_sheet(account["name"])
    yaml_links: list[dict[str, Any]] = account.get("affiliate_links", []) or []
    all_links: list[dict[str, Any]] = sheet_links if sheet_links else yaml_links

    if only_url:
        all_links = [p for p in all_links if p.get("url") == only_url]

    affiliate_links = [
        p for p in all_links if post_counts.get(p.get("url", ""), 0) < MAX_POSTS_PER_PRODUCT
    ]
    if all_links and not affiliate_links:
        logger.warning("Semua produk untuk %s sudah mencapai batas maksimal %dx post.", account["name"], MAX_POSTS_PER_PRODUCT)
        return []

    created_drafts: list[dict[str, Any]] = []

    for i in range(count):
        # Selalu gunakan produk dari sheet/config jika tersedia agar konten tetap sesuai konteks
        is_promo = bool(affiliate_links)
        post_type = "promo" if is_promo else "non-promo"
        fmt = random.choice(CONTENT_FORMATS)
        product = random.choice(affiliate_links) if is_promo else None
        logger.info("Generating draft %d/%d (%s, %s)...", i + 1, count, post_type, fmt)

        sheet_topic = (product.get("topic_tag") if product else None) or ""
        topic_tag = sheet_topic or account.get("default_topic") or None

        text = ""
        for attempt in range(3):
            if provider is not None:
                sys_p, usr_p = _build_prompts(account, post_type, fmt, product)
                raw = provider.generate_text(sys_p, usr_p)
                if "---" in raw and raw.lstrip().upper().startswith("TOPIC:"):
                    header_part, body_part = raw.split("---", 1)
                    ai_topic = header_part.split(":", 1)[1].strip().strip(".")
                    if not sheet_topic and ai_topic:
                        topic_tag = ai_topic[:40]
                    text = body_part.strip()
                else:
                    text = raw.strip()
            else:
                text = _fallback_dry_run_text(account, post_type, fmt, product, i + 1 + attempt)

            if post_type == "promo" and product and product.get("url"):
                if product["url"] not in text:
                    text = f"{text.rstrip()}\n{product['url']}"

            if len(text) > 500:
                text = text[:497].rstrip() + "..."

            if not is_too_similar(text, existing_texts):
                break
            logger.info("Draft too similar to existing post, regenerating (attempt %d)...", attempt + 1)

        draft = {
            "id": str(uuid.uuid4())[:8],
            "account": account["name"],
            "text": text,
            "type": post_type,
            "product_name": product["product_name"] if product else None,
            "product_url": product["url"] if product else None,
            "price": product.get("price") if product else None,
            "topic_tag": topic_tag,
            "scheduled_time": None,
            "status": "approved" if auto_approve else "pending",
            "created_at": datetime.now(JAKARTA_TZ).isoformat(),
        }
        queue.append(draft)
        existing_texts.append(text)
        created_drafts.append(draft)
        logger.info(
            "Generated %s draft [%s] for %s (%s)",
            post_type,
            draft["id"],
            account["name"],
            draft["status"],
        )

    save_json_list(QUEUE_PATH, queue)
    return created_drafts
