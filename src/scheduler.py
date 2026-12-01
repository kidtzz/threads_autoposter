"""Scheduler for assigning posting times with jitter and publishing due posts."""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timedelta
from typing import Any

from src.sheets_loader import update_sheet_tag
from src.threads_client import ThreadsAPIError, ThreadsClient
from src.token_manager import TokenManager
from src.utils import (
    HISTORY_PATH,
    JAKARTA_TZ,
    QUEUE_PATH,
    get_account_by_name,
    load_json_list,
    save_json_list,
)

logger = logging.getLogger("threads_autoposter.scheduler")


def _parse_hhmm_today(hhmm: str, base_date: datetime) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return base_date.replace(hour=hour, minute=minute, second=0, microsecond=0)


def _avoid_minute_collision(candidate: datetime, occupied_minutes: set[str]) -> datetime:
    """Shift candidate by +1 minute until no other account posts in the same minute."""
    while candidate.strftime("%Y-%m-%d %H:%M") in occupied_minutes:
        candidate += timedelta(minutes=1)
    return candidate


def assign_schedules(queue: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assign scheduled_time (Asia/Jakarta) with ±10-25m jitter, respecting posts_per_day."""
    now = datetime.now(JAKARTA_TZ)
    occupied_minutes: set[str] = set()
    daily_counts: dict[tuple[str, str], int] = {}

    for item in queue:
        if item.get("scheduled_time"):
            try:
                dt = datetime.fromisoformat(item["scheduled_time"])
                occupied_minutes.add(dt.strftime("%Y-%m-%d %H:%M"))
                key = (item["account"], dt.strftime("%Y-%m-%d"))
                daily_counts[key] = daily_counts.get(key, 0) + 1
            except ValueError:
                pass

    for item in queue:
        if item.get("status") != "approved" or item.get("scheduled_time"):
            continue

        account = get_account_by_name(item["account"])
        hours: list[str] = account.get("posting_hours", ["09:00", "15:00"])
        max_per_day = int(account.get("posts_per_day", 2))

        day_offset = 0
        while True:
            target_date = now + timedelta(days=day_offset)
            date_str = target_date.strftime("%Y-%m-%d")
            if daily_counts.get((item["account"], date_str), 0) < max_per_day:
                chosen_hhmm = random.choice(hours)
                base_dt = _parse_hhmm_today(chosen_hhmm, target_date)
                if base_dt > now:
                    break
            day_offset += 1

        jitter_minutes = random.choice([-1, 1]) * random.randint(10, 25)
        scheduled_dt = base_dt + timedelta(minutes=jitter_minutes)
        scheduled_dt = _avoid_minute_collision(scheduled_dt, occupied_minutes)

        occupied_minutes.add(scheduled_dt.strftime("%Y-%m-%d %H:%M"))
        sched_date_key = (item["account"], scheduled_dt.strftime("%Y-%m-%d"))
        daily_counts[sched_date_key] = daily_counts.get(sched_date_key, 0) + 1
        item["scheduled_time"] = scheduled_dt.isoformat()
        logger.info(
            "Scheduled post [%s] for %s at %s",
            item["id"],
            item["account"],
            item["scheduled_time"],
        )

    return queue


def post_due(dry_run: bool = False) -> int:
    """Publish all approved posts whose scheduled_time <= now (or unscheduled approved posts)."""
    queue = load_json_list(QUEUE_PATH)
    queue = assign_schedules(queue)
    save_json_list(QUEUE_PATH, queue)

    history = load_json_list(HISTORY_PATH)
    token_manager = TokenManager()
    client = ThreadsClient()

    now = datetime.now(JAKARTA_TZ)
    posted_count = 0
    remaining_queue: list[dict[str, Any]] = []

    for item in queue:
        if item.get("status") != "approved":
            remaining_queue.append(item)
            continue

        sched_str = item.get("scheduled_time")
        if sched_str:
            sched_dt = datetime.fromisoformat(sched_str)
            if sched_dt > now:
                remaining_queue.append(item)
                continue

        account = get_account_by_name(item["account"])
        user_id, token = token_manager.ensure_valid_token(account)

        if not dry_run and (not user_id or not token):
            logger.error("Missing credentials for %s; skipping post [%s].", item["account"], item["id"])
            remaining_queue.append(item)
            continue

        try:
            res = client.publish_text(
                user_id=user_id or "dry_run_user",
                access_token=token or "dry_run_token",
                text=item["text"],
                dry_run=dry_run,
                topic_tag=item.get("topic_tag"),
                link_attachment=item.get("product_url"),
            )
            item["status"] = "dry_run_posted" if dry_run else "posted"
            item["posted_at"] = datetime.now(JAKARTA_TZ).isoformat()
            item["platform_post_id"] = res.get("id")
            history.append(item)
            posted_count += 1

            if not dry_run and item.get("product_url"):
                url = item["product_url"]
                total_for_url = sum(
                    1 for h in history if h.get("status") == "posted" and h.get("product_url") == url
                )
                update_sheet_tag(
                    url,
                    tag=f"posted_{total_for_url}x",
                    post_count=total_for_url,
                    status_product="no",
                    topic_tag=item.get("topic_tag"),
                )
        except (ThreadsAPIError, ValueError) as exc:
            logger.error("Failed to publish post [%s] for %s: %s", item["id"], item["account"], exc)
            item["last_error"] = str(exc)
            remaining_queue.append(item)

    save_json_list(QUEUE_PATH, remaining_queue)
    save_json_list(HISTORY_PATH, history)
    logger.info("post-due finished: %d post(s) processed (dry_run=%s).", posted_count, dry_run)
    return posted_count


def run_loop(dry_run: bool = False, poll_interval: int = 30) -> None:
    """Run continuous scheduler loop checking for due posts."""
    logger.info("Starting scheduler loop (Asia/Jakarta, dry_run=%s, interval=%ds)...", dry_run, poll_interval)
    try:
        while True:
            post_due(dry_run=dry_run)
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        logger.info("Scheduler loop stopped by user.")
