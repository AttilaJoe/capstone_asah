# Backend — UD Untung Lestari

FastAPI + PostgreSQL Supabase. Backend mengikuti kontrak FE pada branch `frontend`; jangan mengubah FE agar menyesuaikan implementasi backend.

## Status implementasi

Implementasi awal (belum dianggap siap produksi sampai pengujian integrasi selesai):
- [x] Struktur FastAPI dan konfigurasi environment
- [x] Koneksi PostgreSQL ke schema `app`
- [x] Health check database
- [x] Envelope respons sukses dan error sesuai FE
- [x] JWT Bearer authentication menggunakan `app.users`
- [x] CRUD master pengepul dan pabrik
- [x] Pembelian dan pembentukan lot dalam transaksi atomik
- [x] Pengeringan, penggilingan, dan validasi alokasi lot
- [x] Hasil produksi, mutasi, dan stok beras
- [x] Penjualan dengan proteksi stok tidak negatif
- [x] Biaya, dashboard, riwayat, dokumen PDF, dan proxy AI (perlu verifikasi URL layanan AI)
- [ ] Pengujian integrasi dan uji beban transaksi

## Menjalankan lokal

Gunakan Python 3.11 atau lebih baru.

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env
```

Isi `.env` dengan connection string PostgreSQL Supabase dan secret JWT acak. Jangan pernah commit `.env`, password database, atau service-role key.

Jalankan server:

```bash
uvicorn app.main:app --reload
```

- Health: http://localhost:8000/health
- Swagger: http://localhost:8000/docs
- API prefix: `/api/v1`

## Membuat akun login

```bash
python -m app.scripts.create_user --username admin --full-name "Administrator"
```

Password diminta secara interaktif. Tidak ada akun atau password default yang dibuat otomatis.

## Build image untuk deployment

Backend menyediakan `Dockerfile` agar dapat dijalankan pada hosting yang mendukung Docker.

Build dari folder `backend`:

```bash
docker build -t ud-untung-lestari-api .
```

Jalankan lokal dengan file environment yang sudah diisi:

```bash
docker run --rm --env-file .env -e PORT=8000 -p 8000:8000 ud-untung-lestari-api
```

Pada layanan hosting, masukkan variabel berikut melalui dashboard environment/secrets hosting (jangan dimasukkan ke image atau repository):

- `DATABASE_URL`: connection string PostgreSQL Supabase.
- `JWT_SECRET`: secret acak minimal 32 karakter.
- `CORS_ORIGINS`: origin FE Render yang sebenarnya (contoh `https://capstone-asah-web.onrender.com`).
- `AI_SERVICE_URL`: URL publik layanan AI.
- `AI_SERVICE_TIMEOUT_SECONDS`: 90.

Hosting harus meneruskan port melalui environment variable `PORT`. Endpoint `/health` memeriksa koneksi sekaligus keberadaan seluruh tabel wajib pada schema `app`.

## Integrasi FE

Set variabel FE:
```env
NEXT_PUBLIC_API_MOCKING=off
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

Di Render, `NEXT_PUBLIC_API_BASE_URL` harus berisi URL deployment FastAPI (contoh `https://capstone-asah-api.onrender.com`). Variabel rahasia database dan JWT hanya disimpan di environment backend.

## Endpoint yang sudah disediakan\n\n- Auth: `/auth/login`, `/auth/logout`, `/auth/me`\n- Master: `/pengepul`, `/pabrik` (GET/POST/PUT/DELETE)\n- Operasional: `/pembelian`, `/lot`, `/kloter-pengeringan`, `/kloter-penggilingan`\n- Produksi dan stok: `/hasil-produksi`, `/stok`, `/stok/mutasi`, `/penjualan`\n- Lainnya: `/biaya-operasional`, `/dashboard`, `/riwayat`, `/dokumen/*`, `/ai/*`\n\nSemua path di atas berada di bawah `/api/v1`.\n\n## Catatan database

Koneksi menetapkan `search_path=app,public`, sehingga query memakai tabel schema `app`. Schema `public` lama tidak diubah atau dihapus. RLS tetap aktif; FastAPI mengakses database dari server menggunakan kredensial PostgreSQL yang disimpan secara privat.
