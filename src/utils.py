"""Utility functions for logging, configuration, JSON storage, and secret masking."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "accounts.yaml"
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
QUEUE_PATH = DATA_DIR / "queue.json"
HISTORY_PATH = DATA_DIR / "history.json"
TOKENS_PATH = DATA_DIR / "tokens.json"

JAKARTA_TZ = ZoneInfo("Asia/Jakarta")


def ensure_dirs() -> None:
    """Ensure data and logs directories exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure logging to console and logs/app.log."""
    ensure_dirs()
    logger = logging.getLogger("threads_autoposter")
    if logger.handlers:
        return logger

    logger.setLevel(level)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    file_handler = logging.FileHandler(LOGS_DIR / "app.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def mask_secret(secret: str | None) -> str:
    """Mask a token or secret so it is never printed in full."""
    if not secret:
        return "<empty>"
    if len(secret) <= 8:
        return "****"
    return f"{secret[:4]}...{secret[-4:]}"


def load_env() -> None:
    """Load environment variables from .env if present."""
    env_path = BASE_DIR / ".env"
    load_dotenv(dotenv_path=env_path)


def load_accounts_config(path: Path = CONFIG_PATH) -> list[dict[str, Any]]:
    """Load account configurations from YAML."""
    if not path.exists():
        raise FileNotFoundError(f"Accounts config not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    accounts = data.get("accounts", [])
    if not isinstance(accounts, list):
        raise ValueError("Invalid accounts.yaml format: 'accounts' must be a list.")
    return accounts


def get_account_by_name(name: str) -> dict[str, Any]:
    """Find an account config by its 'name' field."""
    for acc in load_accounts_config():
        if acc.get("name") == name:
            return acc
    raise ValueError(f"Account '{name}' not found in config/accounts.yaml")


def load_json_list(path: Path) -> list[dict[str, Any]]:
    """Load a JSON list from disk, returning [] if missing or empty."""
    ensure_dirs()
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            return []
        data = json.loads(content)
        return data if isinstance(data, list) else []


def save_json_list(path: Path, items: list[dict[str, Any]]) -> None:
    """Save a list of dicts to a JSON file."""
    ensure_dirs()
    with path.open("w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def load_json_dict(path: Path) -> dict[str, Any]:
    """Load a JSON dict from disk, returning {} if missing or empty."""
    ensure_dirs()
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            return {}
        data = json.loads(content)
        return data if isinstance(data, dict) else {}


def save_json_dict(path: Path, data: dict[str, Any]) -> None:
    """Save a dict to a JSON file."""
    ensure_dirs()
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_env_var(key: str, default: str = "") -> str:
    """Read an environment variable safely."""
    return os.getenv(key, default).strip()
