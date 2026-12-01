"""Threads API client and BasePlatformClient interface for Phase 2 (Instagram)."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any

import requests

logger = logging.getLogger("threads_autoposter.threads_client")

GRAPH_BASE_URL = "https://graph.threads.net"
MAX_TEXT_LENGTH = 500


class BasePlatformClient(ABC):
    """Abstract base class for social media platform clients (Threads, Instagram Phase 2)."""

    @abstractmethod
    def check_publishing_limit(self, user_id: str, access_token: str) -> dict[str, Any]:
        """Check remaining publishing quota for the account."""

    @abstractmethod
    def publish_text(
        self,
        user_id: str,
        access_token: str,
        text: str,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Publish a text-only post."""

    @abstractmethod
    def publish_image(
        self,
        user_id: str,
        access_token: str,
        text: str,
        image_url: str,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Publish an image post with a public image URL."""


class ThreadsAPIError(Exception):
    """Raised when Threads API returns an unrecoverable error."""


class ThreadsClient(BasePlatformClient):
    """Official Threads API client using requests (graph.threads.net)."""

    def __init__(self, max_retries: int = 3, base_backoff: float = 2.0) -> None:
        self.max_retries = max_retries
        self.base_backoff = base_backoff

    def _request_with_retry(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute HTTP request with exponential backoff on rate limits and 5xx errors."""
        last_error: str = ""
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.request(
                    method=method,
                    url=url,
                    params=params,
                    data=data,
                    timeout=20,
                )
                payload = resp.json() if resp.text else {}

                if resp.status_code == 200:
                    return payload

                error_info = payload.get("error", {})
                error_msg = error_info.get("message", resp.text)
                error_code = error_info.get("code")
                last_error = f"HTTP {resp.status_code} (code={error_code}): {error_msg}"

                # Retry on rate limit (429) or server errors (5xx)
                if resp.status_code in (429, 500, 502, 503, 504):
                    sleep_sec = self.base_backoff * (2 ** (attempt - 1))
                    logger.warning(
                        "Threads API transient error (%s). Retrying in %.1fs (%d/%d)...",
                        last_error,
                        sleep_sec,
                        attempt,
                        self.max_retries,
                    )
                    time.sleep(sleep_sec)
                    continue

                # 4xx client/auth errors are not retried
                raise ThreadsAPIError(last_error)

            except requests.RequestException as exc:
                last_error = str(exc)
                sleep_sec = self.base_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Network error calling Threads API (%s). Retrying in %.1fs (%d/%d)...",
                    last_error,
                    sleep_sec,
                    attempt,
                    self.max_retries,
                )
                time.sleep(sleep_sec)

        raise ThreadsAPIError(f"Threads API failed after {self.max_retries} attempts: {last_error}")

    def check_publishing_limit(self, user_id: str, access_token: str) -> dict[str, Any]:
        """Check Threads publishing limit via GET /v1.0/{user_id}/threads_publishing_limit."""
        url = f"{GRAPH_BASE_URL}/v1.0/{user_id}/threads_publishing_limit"
        params = {
            "fields": "quota_usage,config",
            "access_token": access_token,
        }
        return self._request_with_retry("GET", url, params=params)

    def _validate_text(self, text: str) -> None:
        if not text or not text.strip():
            raise ValueError("Post text cannot be empty.")
        if len(text) > MAX_TEXT_LENGTH:
            raise ValueError(
                f"Post text exceeds Threads {MAX_TEXT_LENGTH}-character limit ({len(text)} chars)."
            )

    def _create_container(
        self,
        user_id: str,
        access_token: str,
        media_type: str,
        text: str,
        image_url: str | None = None,
        topic_tag: str | None = None,
        link_attachment: str | None = None,
    ) -> str:
        """Create a Threads media container and return its creation_id."""
        url = f"{GRAPH_BASE_URL}/v1.0/{user_id}/threads"
        payload: dict[str, Any] = {
            "media_type": media_type,
            "text": text,
            "access_token": access_token,
        }
        if image_url:
            payload["image_url"] = image_url
        if topic_tag:
            payload["topic_tag"] = topic_tag
        if link_attachment and media_type == "TEXT":
            payload["link_attachment"] = link_attachment

        res = self._request_with_retry("POST", url, data=payload)
        creation_id = res.get("id")
        if not creation_id:
            raise ThreadsAPIError(f"Missing creation_id in container response: {res}")
        return str(creation_id)

    def _publish_container(self, user_id: str, access_token: str, creation_id: str) -> str:
        """Publish a created Threads container and return the published post ID."""
        url = f"{GRAPH_BASE_URL}/v1.0/{user_id}/threads_publish"
        payload = {
            "creation_id": creation_id,
            "access_token": access_token,
        }
        res = self._request_with_retry("POST", url, data=payload)
        post_id = res.get("id")
        if not post_id:
            raise ThreadsAPIError(f"Missing post id in publish response: {res}")
        return str(post_id)

    def publish_text(
        self,
        user_id: str,
        access_token: str,
        text: str,
        dry_run: bool = False,
        topic_tag: str | None = None,
        link_attachment: str | None = None,
    ) -> dict[str, Any]:
        """Publish a TEXT post to Threads (or simulate if dry_run=True)."""
        self._validate_text(text)

        if dry_run:
            logger.info("[DRY-RUN] Would publish TEXT to user_id=%s topic=%s link=%s (%d chars): %s", user_id, topic_tag, link_attachment, len(text), text)
            return {"status": "dry_run", "id": "dry_run_post_id", "text": text}

        limit_info = self.check_publishing_limit(user_id, access_token)
        logger.debug("Publishing limit for %s: %s", user_id, limit_info)

        creation_id = self._create_container(
            user_id=user_id,
            access_token=access_token,
            media_type="TEXT",
            text=text,
            topic_tag=topic_tag,
            link_attachment=link_attachment,
        )
        post_id = self._publish_container(user_id, access_token, creation_id)
        logger.info("Published TEXT post_id=%s for user_id=%s", post_id, user_id)
        return {"status": "published", "id": post_id, "creation_id": creation_id}

    def publish_image(
        self,
        user_id: str,
        access_token: str,
        text: str,
        image_url: str,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Publish an IMAGE post to Threads using a public image_url."""
        self._validate_text(text)
        if not image_url or not image_url.startswith(("http://", "https://")):
            raise ValueError("image_url must be a valid public http/https URL.")

        if dry_run:
            logger.info(
                "[DRY-RUN] Would publish IMAGE to user_id=%s url=%s (%d chars): %s",
                user_id,
                image_url,
                len(text),
                text,
            )
            return {"status": "dry_run", "id": "dry_run_image_post_id", "text": text}

        limit_info = self.check_publishing_limit(user_id, access_token)
        logger.debug("Publishing limit for %s: %s", user_id, limit_info)

        creation_id = self._create_container(
            user_id=user_id,
            access_token=access_token,
            media_type="IMAGE",
            text=text,
            image_url=image_url,
        )
        post_id = self._publish_container(user_id, access_token, creation_id)
        logger.info("Published IMAGE post_id=%s for user_id=%s", post_id, user_id)
        return {"status": "published", "id": post_id, "creation_id": creation_id}
