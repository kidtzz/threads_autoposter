"""Simple local Web UI for threads_autoposter using Python's built-in http.server."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from src.content_generator import generate_drafts
from src.scheduler import assign_schedules, post_due
from src.sheets_loader import fetch_affiliate_links_from_sheet, fetch_new_products_from_sheet, update_sheet_tag
from src.threads_client import ThreadsAPIError, ThreadsClient
from src.token_manager import TokenManager
from src.utils import (
    HISTORY_PATH,
    JAKARTA_TZ,
    LOGS_DIR,
    QUEUE_PATH,
    get_account_by_name,
    load_accounts_config,
    load_json_list,
    save_json_list,
)

logger = logging.getLogger("threads_autoposter.web")

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Threads Autoposter</title>
  <style>
    :root { --bg: #f4f5f7; --card: #fff; --border: #e5e7eb; --text: #111827; --muted: #6b7280; --primary: #111827; --ok: #16a34a; --danger: #dc2626; }
    * { box-sizing: border-box; }
    body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; max-width: 1180px; margin: 0 auto; padding: 20px 18px 40px; background: var(--bg); color: var(--text); line-height: 1.45; }
    .topbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 18px; }
    .topbar h1 { margin: 0; font-size: 22px; }
    .stats { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .stat-pill { background: #fff; border: 1px solid var(--border); padding: 5px 12px; border-radius: 99px; font-size: 13px; font-weight: 500; }
    .grid { display: grid; grid-template-columns: 380px 1fr; gap: 18px; align-items: start; }
    @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; box-shadow: 0 1px 2px rgba(0,0,0,0.03); }
    .card h3 { margin: 0 0 12px; font-size: 15px; display: flex; justify-content: space-between; align-items: center; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .col { display: flex; flex-direction: column; gap: 8px; }
    button { padding: 7px 12px; border: 1px solid #d1d5db; border-radius: 8px; background: #fff; cursor: pointer; font-size: 13px; font-weight: 500; transition: 0.15s; }
    button:hover { background: #f9fafb; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    button.primary { background: var(--primary); color: #fff; border-color: var(--primary); }
    button.primary:hover { background: #1f2937; }
    button.ok { background: var(--ok); color: #fff; border-color: var(--ok); }
    button.ok:hover { background: #15803d; }
    button.danger { background: var(--danger); color: #fff; border-color: var(--danger); }
    button.danger:hover { background: #b91c1c; }
    button.tab { padding: 4px 10px; font-size: 12px; border-radius: 99px; }
    button.tab.active { background: var(--primary); color: #fff; border-color: var(--primary); }
    input, select, textarea { padding: 7px 10px; border: 1px solid #d1d5db; border-radius: 8px; font-size: 13px; width: 100%; }
    textarea { min-height: 200px; margin: 8px 0 4px; font-family: inherit; resize: vertical; }
    .badge { display: inline-block; padding: 2px 9px; border-radius: 99px; font-size: 11px; font-weight: 600; background: #e5e7eb; }
    .badge.pending { background: #fef3c7; color: #92400e; }
    .badge.approved { background: #dcfce7; color: #166534; }
    .badge.rejected { background: #fee2e2; color: #991b1b; }
    .preview-box { background: #f9fafb; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 10px 12px; margin-top: 10px; font-size: 12.5px; }
    .draft-item { border-top: 1px solid #f3f4f6; padding: 14px 0; }
    .draft-item:first-child { border-top: none; padding-top: 2px; }
    .char-count { font-size: 11.5px; color: var(--muted); text-align: right; margin-bottom: 6px; }
    .char-count.over { color: var(--danger); font-weight: 600; }
    #log { background: #111827; color: #34d399; padding: 12px 14px; border-radius: 8px; font-family: Consolas, monospace; font-size: 12px; white-space: pre-wrap; min-height: 220px; max-height: 320px; overflow-y: auto; }
    .muted { color: var(--muted); font-size: 12.5px; }
  </style>
</head>
<body>
  <div class="topbar">
    <div>
      <h1>Threads Autoposter</h1>
      <div class="muted">Local control panel — generate, review, and publish</div>
    </div>
    <div class="stats">
      <span class="stat-pill">Drafts: <b id="sPending">0</b></span>
      <span class="stat-pill">Posted: <b id="sPosted">0</b></span>
      <button onclick="checkTokens(this)">Check Token</button>
    </div>
  </div>

  <div class="grid">
    <div>
      <div class="card">
        <h3>1. Blast from Google Sheet</h3>
        <div class="col">
          <button onclick="previewNewSheet(this)">Check New</button>
          <div id="newPreview" class="preview-box" style="display:none;"></div>
          <div class="row">
            <button class="primary" style="flex:1" onclick="runBlast(false, false, this)">Blast Draft</button>
            <button class="ok" style="flex:1" onclick="runBlast(true, true, this)">Blast &amp; Post</button>
          </div>
        </div>
      </div>

      <div class="card">
        <h3>Activity Log</h3>
        <div id="log">Ready.</div>
      </div>
    </div>

    <div>
      <div class="card">
        <h3>
          <span>Draft Queue (<span id="qCount">0</span>)</span>
          <div class="row">
            <button class="tab active" onclick="setFilter('all', this)">All</button>
            <button class="tab" onclick="setFilter('pending', this)">Drafts</button>
            <button class="ok" onclick="postDue(this)">Post Due</button>
          </div>
        </h3>
        <div id="queueList">Loading...</div>
        <div id="qPager" class="row" style="justify-content:center; gap:12px; margin-top:10px;"></div>
      </div>
    </div>
  </div>

  <div class="card">
    <h3 style="justify-content:center; gap:8px;">Recent History (<span id="hCount">0</span> Posted)</h3>
    <div id="historyList">Loading...</div>
    <div id="hPager" class="row" style="justify-content:center; gap:12px; margin-top:12px;"></div>
  </div>

  <div class="card">
    <h3>App Log (app.log)</h3>
    <pre id="serverLog" style="background:#111827; color:#34d399; padding:12px 14px; border-radius:8px; font-family:Consolas,monospace; font-size:12px; white-space:pre-wrap; max-height:260px; overflow-y:auto; margin:0;">Loading logs...</pre>
  </div>

  <script>
    let currentFilter = 'all';
    let qPage = 1;
    let hPage = 1;
    const PAGE_SIZE = 5;
    let cachedState = { accounts: [], queue: [], history: [] };

    function log(msg) {
      const el = document.getElementById('log');
      el.textContent = `[${new Date().toLocaleTimeString()}] ${msg}\\n` + el.textContent;
    }

    async function api(path, method = 'GET', body = null) {
      const opts = { method, headers: { 'Content-Type': 'application/json' } };
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      return await res.json();
    }

    function setFilter(f, btn) {
      currentFilter = f;
      qPage = 1;
      document.querySelectorAll('button.tab').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderQueue();
    }

    function updateCharCount(id) {
      const txt = document.getElementById(`txt-${id}`).value;
      const el = document.getElementById(`cnt-${id}`);
      el.textContent = `${txt.length}/500 chars`;
      el.className = txt.length > 500 ? 'char-count over' : 'char-count';
    }

    function renderQueue() {
      const allItems = cachedState.queue
        .filter(q => currentFilter === 'all' || q.status === currentFilter)
        .slice()
        .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
      document.getElementById('qCount').textContent = allItems.length;
      const totalPages = Math.max(1, Math.ceil(allItems.length / PAGE_SIZE));
      if (qPage > totalPages) qPage = totalPages;
      const items = allItems.slice((qPage - 1) * PAGE_SIZE, qPage * PAGE_SIZE);
      const qDiv = document.getElementById('queueList');
      if (!items.length) {
        qDiv.innerHTML = '<p class="muted">Tidak ada draft di kategori ini.</p>';
        document.getElementById('qPager').innerHTML = '';
        return;
      }
      qDiv.innerHTML = items.map(item => `
        <div class="draft-item">
          <div class="row" style="justify-content:space-between;">
            <div class="row">
              <b>[${item.id}]</b>
              <span>${item.account}</span>
              <span class="badge ${item.status}">${item.status}</span>
              ${item.topic_tag ? `<span class="badge">&gt; ${item.topic_tag}</span>` : ''}
              ${item.price ? `<span class="badge" style="background:#dbeafe;color:#1e40af;">${item.price}</span>` : ''}
              ${item.product_url ? `<a href="${item.product_url}" target="_blank" style="font-size:12px;color:#2563eb;text-decoration:none;">Open Link ↗</a>` : ''}
            </div>
            <span class="muted">${item.scheduled_time ? item.scheduled_time.replace('T', ' ').slice(0, 16) : 'unscheduled'}</span>
          </div>
          <textarea id="txt-${item.id}" oninput="updateCharCount('${item.id}')">${item.text}</textarea>
          <div id="cnt-${item.id}" class="char-count ${item.text.length > 500 ? 'over' : ''}">${item.text.length}/500 chars</div>
          <div class="row">
            ${(item.status === 'posted' || item.status === 'dry_run_posted')
              ? (item.product_url ? `<button onclick="repostItem('${item.account}', '${item.product_url}', this)">Repost</button>` : '')
              : `
                <button class="primary" onclick="postItemNow('${item.id}', this)">Post</button>
                <button onclick="regenerateDraft('${item.id}', this)">Regenerate</button>
                <button onclick="saveText('${item.id}')">Save</button>
                <button class="danger" onclick="deleteDraft('${item.id}')">Delete</button>
              `}
          </div>
        </div>
      `).join('');
      document.getElementById('qPager').innerHTML = totalPages > 1
        ? `<button ${qPage <= 1 ? 'disabled' : ''} onclick="qPage--; renderQueue();">Prev</button><span class="muted">Hal ${qPage}/${totalPages}</span><button ${qPage >= totalPages ? 'disabled' : ''} onclick="qPage++; renderQueue();">Next</button>`
        : '';
    }

    function renderHistory() {
      const allHist = cachedState.history.slice().reverse();
      document.getElementById('hCount').textContent = allHist.length;
      const totalPages = Math.max(1, Math.ceil(allHist.length / PAGE_SIZE));
      if (hPage > totalPages) hPage = totalPages;
      const recent = allHist.slice((hPage - 1) * PAGE_SIZE, hPage * PAGE_SIZE);
      const hDiv = document.getElementById('historyList');
      hDiv.innerHTML = recent.length ? recent.map(h => `
        <div class="draft-item" style="padding:10px 0;">
          <div class="row" style="justify-content:space-between; margin-bottom:4px;">
            <div class="row">
              <b>${h.account}</b>
              ${h.topic_tag ? `<span class="badge">&gt; ${h.topic_tag}</span>` : ''}
              ${h.price ? `<span class="badge" style="background:#dbeafe;color:#1e40af;">${h.price}</span>` : ''}
              ${h.product_url ? `<a href="${h.product_url}" target="_blank" style="font-size:12px;color:#2563eb;text-decoration:none;">Link ↗</a>` : ''}
            </div>
            <div class="row">
              <span class="muted">${(h.posted_at || '').replace('T', ' ').slice(0, 16)}</span>
              ${h.product_url ? `<button onclick="repostItem('${h.account}', '${h.product_url}', this)">Repost</button>` : ''}
            </div>
          </div>
          <details>
            <summary class="muted" style="font-weight:400; font-size:13px; color:#374151;">${h.text.replace(/\\n+/g, ' ').slice(0, 95)}${h.text.length > 95 ? '...' : ''}</summary>
            <div style="background:#f9fafb; border:1px solid #f3f4f6; border-radius:8px; padding:10px 12px; margin-top:6px; font-size:13px; color:#374151; white-space:pre-wrap;">${h.text.replace(/(https?:\/\/[^\s]+)/g, '<a href="$1" target="_blank" style="color:#2563eb;">$1</a>')}</div>
          </details>
        </div>
      `).join('') : '<p class="muted">Belum ada riwayat.</p>';
      document.getElementById('hPager').innerHTML = totalPages > 1
        ? `<button ${hPage <= 1 ? 'disabled' : ''} onclick="hPage--; renderHistory();">Prev</button><span class="muted">Hal ${hPage}/${totalPages}</span><button ${hPage >= totalPages ? 'disabled' : ''} onclick="hPage++; renderHistory();">Next</button>`
        : '';
    }

    async function loadState() {
      cachedState = await api('/api/state');

      document.getElementById('sPending').textContent = cachedState.queue.length;
      document.getElementById('sPosted').textContent = cachedState.history.length;

      renderQueue();
      renderHistory();
      document.getElementById('serverLog').textContent = cachedState.app_logs || 'Belum ada log.';
    }

    async function withLoading(btn, fn) {
      if (btn) btn.disabled = true;
      try { await fn(); } finally { if (btn) btn.disabled = false; }
    }

    async function previewNewSheet(btn) {
      await withLoading(btn, async () => {
        log('Mengecek produk baru di Google Sheet...');
        const res = await api('/api/sheet/new');
        const box = document.getElementById('newPreview');
        box.style.display = 'block';
        if (!res.items.length) {
          box.innerHTML = '<b>Tidak ada produk berstatus "new" di Google Sheet.</b>';
          log('Tidak ada produk baru.');
          return;
        }
        box.innerHTML = `<b>Ditemukan ${res.items.length} produk baru:</b><ul style="margin:6px 0 0;padding-left:18px;">` +
          res.items.map(i => `<li><b>${i.product_name}</b> (${i.account || 'semua akun'})</li>`).join('') +
          '</ul>';
        log(`Ditemukan ${res.items.length} produk baru. Silakan klik Blast.`);
      });
    }

    async function checkTokens(btn) {
      await withLoading(btn, async () => {
        log('Mengecek token...');
        const res = await api('/api/check-tokens');
        log(res.results.map(r => `${r.account}: ${r.status} (@${r.verified_username})`).join('\\n'));
      });
    }

    async function runBlast(autoApprove, postNow, btn) {
      await withLoading(btn, async () => {
        log('Menjalankan blast...');
        const res = await api('/api/blast', 'POST', { auto_approve: autoApprove, post_now: postNow });
        log(res.message);
        await loadState();
      });
    }

    async function repostItem(account, only_url, btn) {
      await withLoading(btn, async () => {
        log(`Generating repost untuk ${account}...`);
        const res = await api('/api/generate', 'POST', { account, count: 1, only_url });
        log(res.message);
        await loadState();
      });
    }

    async function postDue(btn) {
      await withLoading(btn, async () => {
        log('Menjalankan post-due...');
        const res = await api('/api/post-due', 'POST', {});
        log(res.message);
        await loadState();
      });
    }

    async function updateDraft(id, status) {
      const text = document.getElementById(`txt-${id}`).value;
      const res = await api('/api/queue/update', 'POST', { id, status, text });
      log(res.message);
      await loadState();
    }

    async function saveText(id) {
      const text = document.getElementById(`txt-${id}`).value;
      const res = await api('/api/queue/update', 'POST', { id, text });
      log(res.message);
      await loadState();
    }

    async function deleteDraft(id) {
      const res = await api('/api/queue/delete', 'POST', { id });
      log(res.message);
      await loadState();
    }

    async function regenerateDraft(id, btn) {
      await withLoading(btn, async () => {
        log(`Generating ulang draft [${id}]...`);
        const res = await api('/api/queue/regenerate', 'POST', { id });
        log(res.message);
        await loadState();
      });
    }

    async function postItemNow(id, btn) {
      await withLoading(btn, async () => {
        const text = document.getElementById(`txt-${id}`).value;
        log(`Memposting [${id}]...`);
        const res = await api('/api/queue/post-now', 'POST', { id, text });
        log(res.message);
        await loadState();
      });
    }

    async function refreshLogs() {
      const res = await api('/api/logs');
      const el = document.getElementById('serverLog');
      el.textContent = res.logs || 'Belum ada log dalam 2 hari terakhir.';
    }

    loadState();
    setInterval(refreshLogs, 3000);
  </script>
</body>
</html>
"""


def _get_recent_logs() -> str:
    """Return app.log lines from the last 2 days (today and yesterday)."""
    log_file = LOGS_DIR / "app.log"
    if not log_file.exists():
        return ""
    now = datetime.now(JAKARTA_TZ)
    valid_dates = {
        now.strftime("%Y-%m-%d"),
        (now - timedelta(days=1)).strftime("%Y-%m-%d"),
    }
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    recent = [ln for ln in lines if len(ln) >= 10 and ln[:10] in valid_dates]
    return "\n".join(reversed(recent[-100:]))


class WebHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the local dashboard."""

    def _send_json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw else {}

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("Web: " + format, *args)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json({"status": "ok"})
            return

        if path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/state":
            accounts = [
                {"name": a["name"], "username": a.get("username", "")}
                for a in load_accounts_config()
            ]
            price_map = {
                p["url"]: p["price"]
                for p in fetch_affiliate_links_from_sheet()
                if p.get("url") and p.get("price")
            }
            queue = load_json_list(QUEUE_PATH)
            history = load_json_list(HISTORY_PATH)
            for item in queue + history:
                url = item.get("product_url")
                if url and url in price_map:
                    item["price"] = price_map[url]
            self._send_json(
                {
                    "accounts": accounts,
                    "queue": queue,
                    "history": history,
                    "app_logs": _get_recent_logs(),
                }
            )
            return

        if path == "/api/logs":
            self._send_json({"logs": _get_recent_logs()})
            return

        if path == "/api/check-tokens":
            results = TokenManager().check_all_tokens()
            self._send_json({"results": results})
            return

        if path == "/api/sheet/new":
            items = fetch_new_products_from_sheet()
            self._send_json({"items": items})
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        data = self._read_json()

        if path == "/api/generate":
            acc = get_account_by_name(data["account"])
            count = int(data.get("count", 1))
            only_url = (data.get("only_url") or "").strip() or None
            product_id = (data.get("product_id") or "").strip()
            if not only_url and product_id:
                links = fetch_affiliate_links_from_sheet(acc["name"])
                match = next((p for p in links if p.get("id") == product_id), None)
                if not match:
                    self._send_json({"message": f"ID '{product_id}' tidak ditemukan."}, status=404)
                    return
                only_url = match["url"]
            drafts = generate_drafts(acc, count=count, only_url=only_url)
            self._send_json({"message": f"Berhasil generate {len(drafts)} draft."})
            return

        if path == "/api/blast":
            auto_approve = bool(data.get("auto_approve", False))
            post_now_flag = bool(data.get("post_now", False))
            new_items = fetch_new_products_from_sheet()
            if not new_items:
                self._send_json({"message": "Tidak ada produk 'new' di Google Sheet."})
                return

            all_accounts = load_accounts_config()
            total = 0
            for item in new_items:
                targets = (
                    [get_account_by_name(item["account"])]
                    if item.get("account")
                    else all_accounts
                )
                for acc in targets:
                    drafts = generate_drafts(
                        acc,
                        count=1,
                        auto_approve=auto_approve,
                        only_url=item["url"],
                    )
                    total += len(drafts)
                pid = item.get("id") or f"P-{uuid.uuid4().hex[:6]}"
                if not item.get("id"):
                    update_sheet_tag(item["url"], product_id=pid)

            if post_now_flag and auto_approve:
                queue = load_json_list(QUEUE_PATH)
                for q in queue:
                    if q.get("status") == "approved" and not q.get("scheduled_time"):
                        q["scheduled_time"] = datetime.now(JAKARTA_TZ).isoformat()
                save_json_list(QUEUE_PATH, queue)
                posted = post_due(dry_run=False)
                self._send_json({"message": f"Blast {total} draft selesai & {posted} berhasil dipost."})
                return

            self._send_json({"message": f"Blast selesai: {total} draft dibuat."})
            return

        if path == "/api/post-due":
            posted = post_due(dry_run=False)
            self._send_json({"message": f"post-due selesai: {posted} post dipublish."})
            return

        if path == "/api/queue/update":
            draft_id = data.get("id")
            queue = load_json_list(QUEUE_PATH)
            for q in queue:
                if q["id"] == draft_id:
                    if "text" in data:
                        q["text"] = data["text"]
                    if "status" in data:
                        q["status"] = data["status"]
                    break
            queue = assign_schedules(queue)
            save_json_list(QUEUE_PATH, queue)
            self._send_json({"message": f"Draft [{draft_id}] diperbarui."})
            return

        if path == "/api/queue/delete":
            draft_id = data.get("id")
            queue = [q for q in load_json_list(QUEUE_PATH) if q.get("id") != draft_id]
            save_json_list(QUEUE_PATH, queue)
            self._send_json({"message": f"Draft [{draft_id}] dihapus."})
            return

        if path == "/api/queue/regenerate":
            draft_id = data.get("id")
            queue = load_json_list(QUEUE_PATH)
            target = next((q for q in queue if q.get("id") == draft_id), None)
            if not target:
                self._send_json({"message": f"Draft [{draft_id}] tidak ditemukan."}, status=404)
                return
            acc = get_account_by_name(target["account"])
            new_drafts = generate_drafts(acc, count=1, only_url=target.get("product_url"))
            if not new_drafts:
                self._send_json({"message": "Gagal generate ulang (kuota produk habis atau AI error)."}, status=400)
                return
            fresh = new_drafts[0]
            # Reload queue, update target in-place, and remove the temporary fresh entry
            updated_queue = [q for q in load_json_list(QUEUE_PATH) if q.get("id") != fresh["id"]]
            for q in updated_queue:
                if q.get("id") == draft_id:
                    q["text"] = fresh["text"]
                    q["topic_tag"] = fresh.get("topic_tag")
                    break
            save_json_list(QUEUE_PATH, updated_queue)
            self._send_json({"message": f"Draft [{draft_id}] berhasil digenerate ulang."})
            return

        if path == "/api/queue/post-now":
            draft_id = data.get("id")
            queue = load_json_list(QUEUE_PATH)
            history = load_json_list(HISTORY_PATH)
            tm = TokenManager()
            client = ThreadsClient()
            remaining = []
            msg = f"Draft [{draft_id}] tidak ditemukan."

            for q in queue:
                if q["id"] != draft_id:
                    remaining.append(q)
                    continue
                text = data.get("text", q["text"])
                acc = get_account_by_name(q["account"])
                user_id, token = tm.ensure_valid_token(acc)
                try:
                    res = client.publish_text(
                        user_id=user_id,
                        access_token=token,
                        text=text,
                        topic_tag=q.get("topic_tag"),
                        link_attachment=q.get("product_url"),
                    )
                    q["text"] = text
                    q["status"] = "posted"
                    q["posted_at"] = datetime.now(JAKARTA_TZ).isoformat()
                    q["platform_post_id"] = res.get("id")
                    history.append(q)
                    if q.get("product_url"):
                        url = q["product_url"]
                        cnt = sum(
                            1 for h in history if h.get("status") == "posted" and h.get("product_url") == url
                        )
                        update_sheet_tag(
                            url,
                            tag=f"posted_{cnt}x",
                            post_count=cnt,
                            status_product="no",
                            topic_tag=q.get("topic_tag"),
                        )
                    msg = f"Berhasil post [{draft_id}] ke Threads!"
                except (ThreadsAPIError, ValueError) as exc:
                    msg = f"Gagal post [{draft_id}]: {exc}"
                    remaining.append(q)

            save_json_list(QUEUE_PATH, remaining)
            save_json_list(HISTORY_PATH, history)
            self._send_json({"message": msg})
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def run_web_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the local web UI server."""
    server = ThreadingHTTPServer((host, port), WebHandler)
    print(f"Web UI berjalan di http://{host}:{port} (Tekan Ctrl+C untuk berhenti)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb UI dihentikan.")
        server.server_close()
