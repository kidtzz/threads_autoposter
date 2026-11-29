# Threads Autoposter (Shopee Affiliate)

Project Python untuk mengotomatisasi pembuatan dan penjadwalan konten ke 3 akun Threads menggunakan **Threads API resmi (`graph.threads.net`)** dan AI content generator (Gemini / Anthropic).

## Fitur Utama
- **Resmi & Aman**: Menggunakan Threads API (`requests`), tanpa browser automation atau login username/password, dan tanpa fitur fake engagement.
- **Multi-Akun**: Mendukung banyak akun dengan persona, niche, jadwal, dan daftar link Shopee affiliate masing-masing di `config/accounts.yaml`.
- **Manajemen Token**: Cek masa berlaku token, verifikasi via `/me`, dan auto-refresh long-lived token jika sisa umur < 10 hari (disimpan ke `data/tokens.json`).
- **AI Content Generator**: Mendukung `gemini` atau `anthropic` (pluggable), variasi format konten (~75% non-promo, ~25% promo dengan `#affiliate`), anti-duplikat, dan tanpa klaim palsu.
- **Alur Review**: Draft masuk ke `data/queue.json` dengan status `pending`, lalu di-review (`approve` / `edit` / `reject`) sebelum diposting.
- **Scheduler**: Penjadwalan zona waktu `Asia/Jakarta` dengan jitter acak ±10–25 menit dan pencegahan tabrakan menit antar akun.
- **Siap Fase 2**: Arsitektur `BasePlatformClient` siap untuk ekspansi ke Instagram Graph API.

## Setup Virtualenv & Instalasi

```bash
cd threads_autoposter
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
```

## Konfigurasi `.env`

Salin `.env.example` menjadi `.env` lalu isi kredensial:

```bash
cp .env.example .env
```

Isi variabel berikut:
- `THREADS_APP_ID` & `THREADS_APP_SECRET`: Dari Meta for Developers App Anda.
- `ACCOUNT1_USER_ID`, `ACCOUNT1_TOKEN` (dan seterusnya untuk `ACCOUNT2`, `ACCOUNT3`): User ID Threads dan Long-Lived Access Token masing-masing akun.
- `AI_PROVIDER`: `gemini` atau `anthropic`.
- `AI_API_KEY`: API key sesuai provider yang dipilih.

## Cara Mendapatkan `user_id` & Token Threads
1. Buat aplikasi di [Meta for Developers](https://developers.facebook.com/) dan aktifkan produk **Threads API**.
2. Tambahkan scope `threads_basic` dan `threads_content_publish`.
3. Lakukan OAuth flow untuk mendapatkan short-lived token, lalu tukar menjadi **Long-Lived Token** (berlaku 60 hari) melalui endpoint `GET https://graph.threads.net/access_token?grant_type=th_exchange_token&client_secret=...&access_token=...`.
4. Panggil `GET https://graph.threads.net/v1.0/me?fields=id,username&access_token=...` untuk mendapatkan `user_id` Threads Anda.

## Contoh Command CLI

Selalu gunakan `--dry-run` terlebih dahulu untuk simulasi tanpa benar-benar memposting ke Threads:

```bash
# 1. Cek status token semua akun
python -m src.main check-tokens

# 2. Generate draft konten (default status: pending)
python -m src.main generate --account akun_tech --count 3

# 3. Review draft di terminal (approve / edit / reject)
python -m src.main review

# 4. Posting semua draft approved yang sudah jatuh tempo (simulasi dry-run)
python -m src.main --dry-run post-due

# 5. Jalankan scheduler loop (Ctrl+C untuk berhenti)
python -m src.main --dry-run run

# 6. Test posting manual
python -m src.main --dry-run post-now --account akun_tech --text "Halo Threads, test posting!"
```

## Troubleshooting Umum
- **Token Expired / Invalid**: Jalankan `python -m src.main check-tokens`. Jika sudah expired total, buat ulang long-lived token dari Meta Developer Dashboard dan perbarui `.env` atau hapus `data/tokens.json`.
- **Rate Limit / Publishing Limit**: Threads API membatasi jumlah posting harian. Sistem otomatis mengecek `threads_publishing_limit` sebelum posting.
- **Teks > 500 karakter**: Threads membatasi 500 karakter per post. Generator dan client akan memvalidasi panjang teks sebelum dikirim.
