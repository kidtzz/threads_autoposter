# Commands `threads_autoposter`

```powershell
cd D:\Programming\000_sidehustle\affiliate_engine\threads_autoposter
```

**Blast (semua produk `status_product = new` di Google Sheet)**
```powershell
python -m src.main blast                            # Generate draft saja (masuk review)
python -m src.main blast --auto-approve             # Generate + langsung approve semua
python -m src.main blast --auto-approve --post-now  # Generate + approve + langsung post semua
```

**Manual (per akun)**
```powershell
python -m src.main generate --account akun_rumah --count 3  # Buat 3 draft AI
python -m src.main review                                   # Review draft (a=approve, e=edit, r=reject)
python -m src.main post-due                                 # Post draft yang jadwalnya sudah tiba
```

**Repost (maks 3x per produk)**
```powershell
python -m src.main repost --account akun_rumah --count 1           # Buat konten baru (produk acak)
python -m src.main repost --account akun_rumah --id P-a1b2c3         # Repost berdasarkan ID di Google Sheet
```

**Web UI (Dashboard Lokal)**
```powershell
python -m src.main web --port 8000                               # Buka http://127.0.0.1:8000 di browser
```

**Lainnya**
```powershell
python -m src.main check-tokens                                   # Cek status token semua akun
python -m src.main run                                            # Jalankan scheduler otomatis (Ctrl+C untuk stop)
python -m src.main post-now --account akun_tech --text "Isi post" # Test posting manual langsung
python -m src.main --dry-run post-due                             # Simulasi tanpa benar-benar posting
```
