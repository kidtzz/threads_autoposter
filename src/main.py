"""CLI entry point for Threads Autoposter."""

from __future__ import annotations

import argparse
import sys
import uuid

from src.content_generator import generate_drafts
from src.scheduler import assign_schedules, post_due, run_loop
from src.sheets_loader import fetch_affiliate_links_from_sheet, fetch_new_products_from_sheet, update_sheet_tag
from src.threads_client import ThreadsAPIError, ThreadsClient
from src.token_manager import TokenManager
from src.web import run_web_server
from src.utils import (
    HISTORY_PATH,
    JAKARTA_TZ,
    QUEUE_PATH,
    get_account_by_name,
    load_accounts_config,
    load_env,
    load_json_list,
    save_json_list,
    setup_logging,
)


def cmd_check_tokens() -> int:
    """Check token status for all accounts."""
    tm = TokenManager()
    results = tm.check_all_tokens()
    print("\n=== STATUS TOKEN AKUN THREADS ===")
    for r in results:
        print(
            f"- {r['account']:12s} | user_id={r['user_id']} | token={r['token_masked']} "
            f"| status={r['status']} | sisa={r['days_remaining']} | username=@{r['verified_username']}"
        )
        if r["error"]:
            print(f"  error: {r['error']}")
    print()
    return 0


def cmd_generate(
    account_name: str,
    count: int,
    auto_approve: bool,
    dry_run: bool,
    only_url: str | None = None,
) -> int:
    """Generate content drafts for an account."""
    account = get_account_by_name(account_name)
    drafts = generate_drafts(
        account,
        count=count,
        auto_approve=auto_approve,
        dry_run=dry_run,
        only_url=only_url,
    )
    print(f"\nBerhasil membuat {len(drafts)} draft untuk '{account_name}':")
    for d in drafts:
        print(f"  [{d['id']}] ({d['type']}, {d['status']}) {d['text']}")
    print()
    return 0


def cmd_review() -> int:
    """Interactive terminal review for pending drafts."""
    queue = load_json_list(QUEUE_PATH)
    pending = [item for item in queue if item.get("status") == "pending"]

    if not pending:
        print("Tidak ada draft berstatus 'pending' untuk direview.")
        return 0

    print(f"\n=== REVIEW DRAFT ({len(pending)} pending) ===")
    for item in queue:
        if item.get("status") != "pending":
            continue

        print("\n" + "-" * 60)
        print(f"ID      : {item['id']}")
        print(f"Akun    : {item['account']}")
        print(f"Tipe    : {item['type']}")
        print(f"Panjang : {len(item['text'])}/500 karakter")
        print(f"Teks    :\n{item['text']}")
        print("-" * 60)

        while True:
            choice = input("[a]pprove / [e]dit / [r]eject / [s]kip / [q]uit: ").strip().lower()
            if choice == "a":
                item["status"] = "approved"
                print(f"Draft [{item['id']}] -> APPROVED")
                break
            if choice == "e":
                new_text = input("Masukkan teks baru (kosongkan untuk batal): ").strip()
                if new_text:
                    if len(new_text) > 500:
                        print(f"Terlalu panjang ({len(new_text)}/500). Coba lagi.")
                        continue
                    item["text"] = new_text
                    item["status"] = "approved"
                    print(f"Draft [{item['id']}] -> EDITED & APPROVED")
                    break
            elif choice == "r":
                item["status"] = "rejected"
                print(f"Draft [{item['id']}] -> REJECTED")
                break
            elif choice == "s":
                print(f"Draft [{item['id']}] -> tetap pending")
                break
            elif choice == "q":
                queue = assign_schedules(queue)
                save_json_list(QUEUE_PATH, queue)
                print("Review dihentikan. Perubahan tersimpan.")
                return 0
            else:
                print("Pilihan tidak dikenal. Gunakan a, e, r, s, atau q.")

    queue = assign_schedules(queue)
    save_json_list(QUEUE_PATH, queue)
    print("\nReview selesai. Perubahan tersimpan ke data/queue.json.")
    return 0


def cmd_post_now(account_name: str, text: str, dry_run: bool) -> int:
    """Publish a single text post immediately."""
    account = get_account_by_name(account_name)
    tm = TokenManager()
    user_id, token = tm.ensure_valid_token(account)

    if not dry_run and (not user_id or not token):
        print(f"Error: Kredensial untuk '{account_name}' belum lengkap di .env / tokens.json.")
        return 1

    client = ThreadsClient()
    try:
        res = client.publish_text(
            user_id=user_id or "dry_run_user",
            access_token=token or "dry_run_token",
            text=text,
            dry_run=dry_run,
        )
        print(f"Hasil post-now: {res}")
        return 0
    except (ThreadsAPIError, ValueError) as exc:
        print(f"Gagal post-now: {exc}")
        return 1


def cmd_blast(auto_approve: bool, post_now_flag: bool, dry_run: bool) -> int:
    """Blast: generate drafts for all 'new' rows in Google Sheet, optionally approve & post all."""
    new_items = fetch_new_products_from_sheet()
    if not new_items:
        print("Tidak ada produk berstatus 'new' di Google Sheet.")
        return 0

    all_accounts = load_accounts_config()
    total_drafts: list[dict] = []

    for item in new_items:
        target_accounts = (
            [get_account_by_name(item["account"])]
            if item.get("account")
            else all_accounts
        )
        for acc in target_accounts:
            drafts = generate_drafts(
                acc,
                count=1,
                auto_approve=auto_approve,
                dry_run=dry_run,
                only_url=item["url"],
            )
            total_drafts.extend(drafts)
        if not dry_run:
            pid = item.get("id") or f"P-{uuid.uuid4().hex[:6]}"
            if not item.get("id"):
                update_sheet_tag(item["url"], product_id=pid)

    print(f"\nBlast selesai generate {len(total_drafts)} draft.")
    if not post_now_flag:
        return 0

    if not auto_approve:
        print("Tambahkan --auto-approve jika ingin langsung posting dengan --post-now.")
        return 0

    from datetime import datetime

    queue = load_json_list(QUEUE_PATH)
    history = load_json_list(HISTORY_PATH)
    tm = TokenManager()
    client = ThreadsClient()
    draft_ids = {d["id"] for d in total_drafts}
    remaining = []

    for q in queue:
        if q["id"] not in draft_ids:
            remaining.append(q)
            continue

        acc = get_account_by_name(q["account"])
        user_id, token = tm.ensure_valid_token(acc)
        try:
            res = client.publish_text(
                user_id=user_id or "dry_run_user",
                access_token=token or "dry_run_token",
                text=q["text"],
                dry_run=dry_run,
                topic_tag=q.get("topic_tag"),
                link_attachment=q.get("product_url"),
            )
            q["status"] = "dry_run_posted" if dry_run else "posted"
            q["posted_at"] = datetime.now(JAKARTA_TZ).isoformat()
            q["platform_post_id"] = res.get("id")
            history.append(q)
            if not dry_run and q.get("product_url"):
                url = q["product_url"]
                cnt = sum(1 for h in history if h.get("status") == "posted" and h.get("product_url") == url)
                update_sheet_tag(
                    url,
                    tag=f"posted_{cnt}x",
                    post_count=cnt,
                    status_product="no",
                    topic_tag=q.get("topic_tag"),
                )
            print(f"  [POSTED] {q['account']} -> {q['id']}")
        except (ThreadsAPIError, ValueError) as exc:
            print(f"  [FAILED] {q['account']} -> {q['id']}: {exc}")
            remaining.append(q)

    save_json_list(QUEUE_PATH, remaining)
    save_json_list(HISTORY_PATH, history)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="threads-autoposter",
        description="Otomatisasi posting konten ke Threads via official Threads API.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulasi tanpa benar-benar memanggil endpoint publish.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check-tokens", help="Cek status token semua akun.")

    gen_parser = subparsers.add_parser("generate", help="Generate draft konten AI.")
    gen_parser.add_argument("--account", required=True, help="Nama akun di config/accounts.yaml.")
    gen_parser.add_argument("--count", type=int, default=1, help="Jumlah draft yang dibuat.")
    gen_parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Langsung set status draft ke 'approved' (default: 'pending').",
    )

    repost_parser = subparsers.add_parser(
        "repost",
        help="Generate konten baru untuk produk yang sama (maks 3x post).",
    )
    repost_parser.add_argument("--account", required=True, help="Nama akun di config/accounts.yaml.")
    repost_parser.add_argument("--id", dest="product_id", default=None, help="ID produk di Google Sheet (opsional).")
    repost_parser.add_argument("--url", default=None, help="URL produk spesifik (opsional).")
    repost_parser.add_argument("--count", type=int, default=1, help="Jumlah draft yang dibuat.")
    repost_parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Langsung set status draft ke 'approved' (default: 'pending').",
    )

    blast_parser = subparsers.add_parser(
        "blast",
        help="Generate semua produk berstatus 'new' di Google Sheet (bisa langsung approve & post).",
    )
    blast_parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Langsung approve semua draft hasil blast.",
    )
    blast_parser.add_argument(
        "--post-now",
        action="store_true",
        help="Langsung posting semua draft hasil blast (wajib dengan --auto-approve).",
    )

    web_parser = subparsers.add_parser("web", help="Jalankan Web UI lokal di localhost.")
    web_parser.add_argument("--port", type=int, default=8000, help="Port Web UI (default: 8000).")

    subparsers.add_parser("review", help="Review draft 'pending' satu per satu di terminal.")
    subparsers.add_parser("post-due", help="Posting semua draft 'approved' yang sudah jatuh tempo.")
    subparsers.add_parser("run", help="Jalankan loop scheduler (Asia/Jakarta).")

    now_parser = subparsers.add_parser("post-now", help="Test posting manual langsung.")
    now_parser.add_argument("--account", required=True, help="Nama akun di config/accounts.yaml.")
    now_parser.add_argument("--text", required=True, help="Teks postingan (maks 500 karakter).")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI main entry point."""
    load_env()
    setup_logging()

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "check-tokens":
        return cmd_check_tokens()
    if args.command == "generate":
        return cmd_generate(args.account, args.count, args.auto_approve, args.dry_run)
    if args.command == "repost":
        target_url = args.url
        if args.product_id and not target_url:
            links = fetch_affiliate_links_from_sheet(args.account)
            match = next((p for p in links if p.get("id") == args.product_id), None)
            if not match:
                print(f"ID produk '{args.product_id}' tidak ditemukan di Google Sheet untuk {args.account}.")
                return 1
            target_url = match["url"]
        return cmd_generate(
            args.account,
            args.count,
            args.auto_approve,
            args.dry_run,
            only_url=target_url,
        )
    if args.command == "blast":
        return cmd_blast(args.auto_approve, args.post_now, args.dry_run)
    if args.command == "web":
        run_web_server(host="0.0.0.0", port=args.port)
        return 0
    if args.command == "review":
        return cmd_review()
    if args.command == "post-due":
        post_due(dry_run=args.dry_run)
        return 0
    if args.command == "run":
        run_loop(dry_run=args.dry_run)
        return 0
    if args.command == "post-now":
        return cmd_post_now(args.account, args.text, args.dry_run)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
