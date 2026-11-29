"""Token management for Threads long-lived access tokens."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from src.utils import (
    TOKENS_PATH,
    get_env_var,
    load_accounts_config,
    load_json_dict,
    mask_secret,
    save_json_dict,
)

logger = logging.getLogger("threads_autoposter.token_manager")

GRAPH_BASE_URL = "https://graph.threads.net"
REFRESH_THRESHOLD_DAYS = 10


class TokenManager:
    """Manages reading, verifying, and refreshing Threads long-lived tokens."""

    def __init__(self) -> None:
        self._tokens_cache: dict[str, Any] = load_json_dict(TOKENS_PATH)

    def _save_cache(self) -> None:
        save_json_dict(TOKENS_PATH, self._tokens_cache)

    def get_credentials(self, account: dict[str, Any]) -> tuple[str, str]:
        """Return (user_id, access_token) prioritizing data/tokens.json over .env."""
        name = account["name"]
        env_prefix = account.get("env_prefix", "").upper()

        user_id = get_env_var(f"{env_prefix}_USER_ID")
        cached = self._tokens_cache.get(name, {})
        token = cached.get("access_token") or get_env_var(f"{env_prefix}_TOKEN")
        return user_id, token

    def verify_token(self, token: str) -> dict[str, Any]:
        """Verify token via GET /v1.0/me?fields=id,username."""
        if not token:
            return {"valid": False, "error": "Token is empty"}

        url = f"{GRAPH_BASE_URL}/v1.0/me"
        params = {"fields": "id,username", "access_token": token}
        try:
            resp = requests.get(url, params=params, timeout=15)
            data = resp.json()
            if resp.status_code == 200 and "id" in data:
                return {"valid": True, "id": data["id"], "username": data.get("username", "")}
            error_msg = data.get("error", {}).get("message", resp.text)
            return {"valid": False, "error": error_msg}
        except requests.RequestException as exc:
            return {"valid": False, "error": str(exc)}

    def refresh_token(self, account_name: str, token: str) -> str | None:
        """Refresh a long-lived Threads token via GET /refresh_access_token."""
        if not token:
            logger.warning("Cannot refresh empty token for %s", account_name)
            return None

        url = f"{GRAPH_BASE_URL}/refresh_access_token"
        params = {"grant_type": "th_refresh_token", "access_token": token}
        try:
            resp = requests.get(url, params=params, timeout=15)
            data = resp.json()
            if resp.status_code == 200 and "access_token" in data:
                new_token = data["access_token"]
                expires_in = int(data.get("expires_in", 5184000))  # default 60 days
                expires_at = (
                    datetime.now(timezone.utc) + timedelta(seconds=expires_in)
                ).isoformat()
                self._tokens_cache[account_name] = {
                    "access_token": new_token,
                    "expires_at": expires_at,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                self._save_cache()
                logger.info(
                    "Refreshed token for %s (%s), expires at %s",
                    account_name,
                    mask_secret(new_token),
                    expires_at,
                )
                return new_token

            error_msg = data.get("error", {}).get("message", resp.text)
            logger.error("Failed to refresh token for %s: %s", account_name, error_msg)
            return None
        except requests.RequestException as exc:
            logger.error("Network error refreshing token for %s: %s", account_name, exc)
            return None

    def days_remaining(self, account_name: str) -> float | None:
        """Return days remaining from cached expires_at, or None if unknown."""
        cached = self._tokens_cache.get(account_name, {})
        expires_at_str = cached.get("expires_at")
        if not expires_at_str:
            return None
        try:
            expires_at = datetime.fromisoformat(expires_at_str)
            delta = expires_at - datetime.now(timezone.utc)
            return delta.total_seconds() / 86400.0
        except ValueError:
            return None

    def ensure_valid_token(self, account: dict[str, Any]) -> tuple[str, str]:
        """Get credentials and auto-refresh if remaining lifetime < 10 days."""
        name = account["name"]
        user_id, token = self.get_credentials(account)
        remaining = self.days_remaining(name)
        if remaining is not None and remaining < REFRESH_THRESHOLD_DAYS:
            logger.info(
                "Token for %s has %.1f days left (< %d); refreshing...",
                name,
                remaining,
                REFRESH_THRESHOLD_DAYS,
            )
            refreshed = self.refresh_token(name, token)
            if refreshed:
                token = refreshed
        return user_id, token

    def check_all_tokens(self) -> list[dict[str, Any]]:
        """Check token status for all configured accounts."""
        results: list[dict[str, Any]] = []
        for account in load_accounts_config():
            name = account["name"]
            user_id, token = self.get_credentials(account)
            remaining = self.days_remaining(name)
            verification = self.verify_token(token)

            if not verification["valid"]:
                status = "expired/invalid"
            elif remaining is not None and remaining < REFRESH_THRESHOLD_DAYS:
                status = "hampir habis"
            else:
                status = "valid"

            results.append(
                {
                    "account": name,
                    "user_id": user_id or "<missing>",
                    "token_masked": mask_secret(token),
                    "status": status,
                    "days_remaining": f"{remaining:.1f}d" if remaining is not None else "unknown",
                    "verified_username": verification.get("username", "-"),
                    "error": verification.get("error", ""),
                }
            )
        return results
