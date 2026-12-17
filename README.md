# SINAPSIS: Sistem AI Neuromorfik Adaptif Pengendali Arus Lalu Lintas

*Integrated AI Traffic Flow Analytics Platform. Studi Kasus: Persimpangan Padat*

Proyek praktikum **Pembangunan Perangkat Lunak (I4)**, Kelompok 5, Sistem Informasi, Fakultas Sains dan Teknologi, Universitas Airlangga, 2026.
Klien (studi kasus): Dinas Perhubungan (Dishub).

**Demo (server)**: https://sinapsis.caiis.ai.id

---

## Daftar isi

1. [Tentang proyek](#tentang-proyek)
2. [Struktur repositori](#struktur-repositori)
3. [Instalasi dari nol (clean install)](#instalasi-dari-nol-clean-install)
   - [Prasyarat](#1-prasyarat)
   - [Opsi A: Python lokal](#opsi-a-python-lokal-direkomendasikan-untuk-mencoba)
   - [Opsi B: Docker](#opsi-b-docker)
   - [Akun demo](#akun-demo)
   - [Menjalankan tes](#menjalankan-tes)
   - [Mengatasi masalah umum](#mengatasi-masalah-umum)
4. [Mencoba aplikasi (alur singkat)](#mencoba-aplikasi-alur-singkat)
5. [Membaca dashboard](#membaca-dashboard)
6. [Komponen AI](#komponen-ai)
7. [Dokumentasi lanjutan](#dokumentasi-lanjutan)
8. [Cabang (branch) dan alur Git](#cabang-branch-dan-alur-git)
9. [Tracker sprint](#tracker-sprint)
10. [Tim](#tim)

---

## Tentang proyek

Lampu lalu lintas konvensional memakai durasi tetap (*fixed-timer*) sehingga tidak menyesuaikan kepadatan yang berubah-ubah.
SINAPSIS mengatur durasi lampu secara adaptif memakai model neuron *Leaky Integrate-and-Fire* (LIF), menghitung kendaraan dari
foto atau video persimpangan dengan YOLOv8, dan memprediksi kepadatan jam berikutnya dengan model yang dilatih dari data.
Seluruhnya dipantau lewat dashboard web untuk petugas Dishub.

Proyek ini murni perangkat lunak (tanpa perangkat keras lampu). Sumber data lalu lintas berupa dataset yang diputar ulang
serta foto/video yang diunggah administrator.

**Fitur utama**

| Fitur | Keterangan |
|---|---|
| Login dan peran | Administrator dan Petugas Lalu Lintas (JWT), termasuk lupa dan reset kata sandi |
| Dashboard pemantauan | Peta GIS, diagram dan animasi persimpangan, tampilan CCTV, peringatan kemacetan, sensor offline |
| Keputusan sinyal adaptif | Mesin LIF dengan *interlocking* (satu lajur hijau), *anti-starvation*, dan mode *fail-safe* |
| Deteksi kendaraan | YOLOv8 dari foto atau video yang diunggah administrator |
| Prediksi kepadatan | Perkiraan jam berikutnya (ensemble gradient boosting + jaringan spiking) |
| Kelola sistem | Registrasi persimpangan (3 sampai 8 lengan, aturan belok), parameter AI, pengguna, ekspor CSV |

---

## Struktur repositori

| Folder / file | Isi |
|---|---|
| `backend/` | API FastAPI + SQLite, mesin LIF, model prediksi terlatih, halaman web, tes otomatis. Detail: [`backend/README.md`](backend/README.md) |
| `backend/app/templates`, `backend/app/static` | Halaman web (HTML, CSS, JavaScript) yang dilayani server |
| `frontend/` | Prototipe halaman statis awal. Detail: [`frontend/README.md`](frontend/README.md) |
| `docs/` | Dokumen kerja tim, termasuk [alur kerja Git](docs/GIT_WORKFLOW.md) |
| `legacy-neric/` | Arsip prototipe lomba NERIC (MSU iREX 2026) |
| `Dockerfile`, `docker-compose.yml` | Menjalankan aplikasi lewat Docker |
| `yolov8n.pt` | Bobot YOLOv8 pralatih (ukuran sekitar 6 MB) |

---

## Instalasi dari nol (clean install)

Panduan ini menganggap komputer belum memiliki proyek, *library*, maupun database. Semua data awal (dataset, model prediksi,
akun demo, lima persimpangan contoh) sudah ikut di repositori atau dibuat otomatis, sehingga **tidak ada berkas yang perlu diunduh terpisah**.

### 1. Prasyarat

| Perangkat lunak | Versi | Keterangan |
|---|---|---|
| Git | terbaru | Untuk mengambil kode |
| Python | **3.10 atau lebih baru** (Docker memakai 3.13) | Untuk Opsi A |
| Docker + Docker Compose | terbaru | Hanya untuk Opsi B |
| Browser | Chrome, Edge, atau Firefox terbaru | Untuk membuka aplikasi |
| FFmpeg | opsional | Hanya jika ingin mengunggah **video** secara lokal (Opsi A). Image Docker sudah menyertakannya |
| Node.js | opsional | Hanya untuk menjalankan tes JavaScript. Bila tidak ada, tes itu dilewati |

Tidak perlu memasang database. Database memakai SQLite dan dibuat otomatis.

### Opsi A: Python lokal (direkomendasikan untuk mencoba)

**Windows (PowerShell)**

```powershell
git clone https://github.com/AgilePemdigi-2026/SINAPSIS_K05.git
cd SINAPSIS_K05\backend
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload
```

**macOS / Linux**

```bash
git clone https://github.com/AgilePemdigi-2026/SINAPSIS_K05.git
cd SINAPSIS_K05/backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Setelah muncul `Application startup complete.`, buka:

| Alamat | Isi |
|---|---|
| http://127.0.0.1:8000/ | Halaman login |
| http://127.0.0.1:8000/dashboard | Dashboard pemantauan lalu lintas |
| http://127.0.0.1:8000/docs | Dokumentasi API interaktif (Swagger) |

Saat pertama dijalankan, server membuat berkas `backend/sinapsis.db`, mengisi **dua akun demo** dan **lima persimpangan contoh**
(Gubeng, Pemuda, Raya, Wonokromo, Kertajaya). Untuk memakai pengaturan sendiri, edit `backend/.env`.

**Berkas konfigurasi `.env`** (disalin dari `.env.example`, **jangan** mengunggah `.env` asli ke GitHub)

| Variabel | Bawaan | Fungsi |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./sinapsis.db` | Lokasi database |
| `SECRET_KEY` | *ganti sendiri* | Kunci penandatangan token login. **Ubah menjadi teks acak yang panjang** sebelum dipakai bersama |
| `ACCESS_TOKEN_MINUTES` | `480` | Lama sesi login (menit) |
| `SEED_DEMO_DATA` | `true` | Mengisi akun dan persimpangan contoh saat tabel masih kosong |
| `DASHBOARD_PUBLIC` | `true` | `true` = dashboard dapat dibuka tanpa login |
| `EXPOSE_RESET_TOKEN` | `true` | Menampilkan token reset kata sandi pada respons API (hanya untuk demo, matikan di produksi) |
| `PILOT_INTERSECTION_ID` | `1` | Persimpangan yang memutar ulang `traffic.csv` |
| `MAX_VEHICLES` | `20` | Kapasitas satu lajur untuk menghitung kepadatan |

**Deteksi YOLOv8 nyata (opsional).** Paket `ultralytics` tidak ikut `requirements.txt` karena berat (menarik PyTorch).
Tanpa paket ini, seluruh aplikasi tetap berjalan, tetapi unggah foto/video untuk deteksi akan ditolak dengan pesan galat. Untuk mengaktifkannya:

```powershell
pip install ultralytics
```

Bobot `yolov8n.pt` tersedia di root repositori. Jika berkasnya tidak ditemukan saat model dimuat, `ultralytics` mengunduhnya otomatis (perlu internet).

### Opsi B: Docker

```bash
git clone https://github.com/AgilePemdigi-2026/SINAPSIS_K05.git
cd SINAPSIS_K05
docker compose up --build
```

`docker-compose.yml` memetakan port 8000 di dalam kontainer ke **port acak** di komputer. Cari port-nya dengan:

```bash
docker compose port web 8000
```

Hasilnya misalnya `0.0.0.0:32768`, lalu buka `http://localhost:32768/dashboard`.
Catatan: database berada di dalam kontainer sehingga **data ikut hilang saat kontainer dibuat ulang** (`--build` atau `down`). Image ini tidak memasang `ultralytics` (lihat catatan YOLOv8 di atas).

### Akun demo

Dibuat otomatis saat server pertama kali berjalan. **Hanya untuk pengembangan dan demo, jangan dipakai di produksi.**

| Username | Password | Peran |
|---|---|---|
| `admin_sinapsis` | `adminSecure2026` | Administrator |
| `petugas_lalin01` | `petugasPass123` | Petugas Lalu Lintas |

Untuk memakai `/docs`: jalankan `POST /api/auth/login`, salin `access_token`, klik **Authorize**, lalu tempel.

### Menjalankan tes

Dari folder `backend/` dengan lingkungan virtual aktif:

```powershell
pytest -q
```

Hasil yang diharapkan: seluruh tes lulus. Jumlah tes bertambah seiring sprint, dan beberapa tes dilewati bila Node.js tidak terpasang.

### Melatih ulang model prediksi (opsional)

```powershell
python scripts/train_models.py
```

Membutuhkan sekitar 2 sampai 3 menit dan menimpa isi `backend/data/models/`. Jalankan bila muncul pesan `gbm.joblib tidak dapat dimuat`
(beda versi scikit-learn). Sistem tetap berjalan memakai jaringan spiking saja sampai model dilatih ulang.

### Mengatasi masalah umum

| Gejala | Penyebab dan solusi |
|---|---|
| `ModuleNotFoundError` | Lingkungan virtual belum aktif atau paket belum terpasang. Jalankan `.\venv\Scripts\activate` lalu `pip install -r requirements.txt` |
| PowerShell menolak mengaktifkan venv | Jalankan `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, lalu ulangi |
| `Address already in use` | Server lain masih berjalan. Hentikan dengan `Ctrl+C`, atau pakai port lain: `uvicorn app.main:app --port 8001` |
| Dashboard kosong saat pertama dibuka | Tunggu beberapa detik atau tekan **Refresh Data** |
| Unggah foto/video ditolak (galat 503) | Paket `ultralytics` belum terpasang. Jalankan `pip install ultralytics` |
| Unggah video gagal diproses | FFmpeg belum terpasang (Opsi A). Pasang FFmpeg dan pastikan perintah `ffmpeg` dapat dipanggil |
| Port Docker tidak diketahui | Jalankan `docker compose port web 8000` |
| Ingin mengulang data dari awal | Hentikan server, hapus `backend/sinapsis.db`, jalankan lagi |

---

## Mencoba aplikasi (alur singkat)

1. Buka http://127.0.0.1:8000/ lalu masuk sebagai `admin_sinapsis`.
2. Di **Dashboard**, pilih persimpangan, lalu bandingkan mode **Animasi** dan **CCTV**. Tekan **Refresh Data** untuk memajukan satu siklus.
3. Buka **Kelola Sistem → Persimpangan Terdaftar**, pilih persimpangan, lalu **Update Vision** untuk mengunggah foto atau video (perlu `ultralytics`).
4. Buka **Kelola Sistem → Parameter Sistem** untuk mengubah ambang spike dan durasi hijau. Perubahan berlaku pada siklus berikutnya.
5. Buka **Kelola Sistem → Tambah Persimpangan** untuk menggambar lengan persimpangan di peta dan mengatur aturan belok.

**Memicu banner kemacetan untuk demo:** login di `/docs`, lalu `POST /api/monitoring/cycle` dengan isi
`{"id_persimpangan": 1, "vehicle_counts": [19, 3, 3, 3], "simulated_hour": 20}`. Matikan **Mode otomatis** agar tampilan
tidak langsung tertimpa siklus berikutnya.

---

## Membaca dashboard

| Bagian | Arti |
|---|---|
| Diagram persimpangan | Lengan persimpangan dengan lampu (hijau/kuning/merah) dan sisa waktunya. Mode **Animasi** menampilkan arus kendaraan, mode **CCTV** menampilkan hasil deteksi tiap lengan |
| Peta dan daftar status | Lancar, Padat (jalur terpadat ≥ 50% kapasitas), Kritis (≥ 85%). Klik titik peta atau baris untuk mengganti diagram |
| Keputusan otak AI | Tabel lajur, status lampu, jumlah kendaraan, potensial membran, dan lencana mode (LIF Adaptif atau Fail-Safe) |
| Banner merah | Peringatan kemacetan saat ada simpang Kritis |
| Banner sensor | Sensor offline pada sebagian simpang. Simpang itu beralih ke mode *fail-safe* (timer tetap bergilir) |
| Prediksi jam berikutnya | Perkiraan kepadatan jam depan dari model terlatih. Angka merah melewati ambang peringatan dini (80%) |
| Ringkasan per persimpangan | Ringkasan tiap simpang dari siklus terakhir |
| Mode otomatis | Memajukan satu siklus data tiap 11, 12, atau 15 detik. Matikan lalu pakai **Refresh Data** untuk satu langkah manual |

Catatan: "Waktu data (simulasi dataset)" adalah waktu pada dataset (2017) yang diputar ulang, bukan waktu nyata.

**Mengapa spike jarang muncul?** Ambang spike mengikuti periode (hasil kalibrasi dari data): jam sibuk 0,44, jam normal 0,76, jam malam 0,996.
Pada jam normal sebuah jalur harus berisi sekitar 18 dari 20 kendaraan secara bertahan agar neuron menembak, sedangkan pada jam sibuk sekitar 12.
Pada jam malam neuron tidak mungkin menembak. Karena itu spike banyak terlihat pada jam sibuk dan hampir tidak ada pada jam normal atau malam.

---

## Komponen AI

| Komponen | Jenis | Dilatih dari data? | Keterangan |
|---|---|---|---|
| Mesin keputusan LIF | Model neuron (rumus) dengan threshold adaptif dan skor prioritas | Tidak; parameter **dikalibrasi** dari data | [`backend/docs/calibration_report.md`](backend/docs/calibration_report.md) |
| Prediksi kepadatan jam berikutnya | Gradient boosting + jaringan spiking LIF (ensemble) | **Ya**, dari `traffic.csv` | MAE uji 0,1077 melawan 0,1338 pada pembanding "jam depan = jam ini" (sekitar 19,5% lebih kecil). [`backend/docs/model_report.md`](backend/docs/model_report.md) |
| Deteksi kendaraan YOLOv8 | Computer vision | Bobot pralatih (`yolov8n.pt`) | Dipakai untuk foto/video yang diunggah. Membutuhkan paket `ultralytics` (opsional) |

**Keterbatasan yang perlu diketahui**

- Akurasi YOLOv8 pada data persimpangan Indonesia belum dievaluasi dengan data berlabel.
- Belum terintegrasi dengan Live-Cam karena hardware terbatas

---

## Dokumentasi lanjutan

| Dokumen | Isi |
|---|---|
| [`backend/README.md`](backend/README.md) | Arsitektur, variabel lingkungan, daftar endpoint |
| [`backend/docs/calibration_report.md`](backend/docs/calibration_report.md) | Kalibrasi parameter LIF dari data |
| [`backend/docs/model_report.md`](backend/docs/model_report.md) | Pelatihan dan evaluasi model prediksi |
| [`backend/docs/progress/`](backend/docs/progress/) | Catatan progres tiap tahap |
| [`frontend/README.md`](frontend/README.md) | Folder frontend dan bentuk data API |
| [`docs/GIT_WORKFLOW.md`](docs/GIT_WORKFLOW.md) | Alur kerja Git kelompok |

---

## Cabang (branch) dan alur Git

| Branch | Isi |
|---|---|
| `main` | Hasil akhir yang sudah ditinjau PM. **Jalankan versi ini untuk melihat hasil final.** |
| `sprint-1`, `sprint-2`, `sprint-3` | Pekerjaan pada sprint tersebut (sudah digabung ke `main`) |
| `dev/<nama>` | Branch pribadi anggota untuk mencatat progres dan kontribusi |

Aturan lengkap ada di [`docs/GIT_WORKFLOW.md`](docs/GIT_WORKFLOW.md).

---

## Tracker sprint

> **Aturan:** setiap sprint yang selesai ditulis di bagian ini oleh PM pada saat Sprint Review, lalu digabung ke `main`.
> Jangan menghapus atau menimpa sprint sebelumnya; tambahkan sprint baru di bawahnya.

<details>
<summary>Buka tracker sprint</summary>

### Burndown (poin)

| Titik | Ideal | Aktual |
|---|---|---|
| Awal | 43 | 43 |
| Akhir Sprint 1 | 27 | 27 |
| Akhir Sprint 2 | 12 | _(isi saat Sprint Review)_ |
| Akhir Sprint 3 | 0 | _(isi saat Sprint Review)_ |

Aktual hanya dikurangi untuk backlog yang memenuhi Definition of Done.

### Sprint 1: Fondasi backend, mesin AI, dan dashboard

- **Periode:** _(isi tanggal mulai sampai selesai)_
- **Status:** _(ubah menjadi "Selesai" saat Sprint Review)_
- **Target:** 16 poin

| ID | Backlog | Poin | Bukti |
|---|---|---|---|
| F2 | Dashboard pemantauan lalu lintas (diagram dan status simpang) | 4 | Halaman `/dashboard`, `backend/tests/test_dashboard_ui.py` |
| F4 | Core AI neuromorfik LIF (potensial membran dan spike) | 5 | `backend/app/services/neuromorphic.py`, `backend/docs/calibration_report.md` |
| F6 | Parameter sistem AI (spike threshold, durasi hijau) | 3 | `PUT /api/admin/parameters`, `backend/tests/test_admin.py` |
| F13 | Prediksi kepadatan jam berikutnya (model terlatih) | 4 | `backend/docs/model_report.md`, `backend/tests/test_ml.py` |

### Sprint 2 dan Sprint 3

_(PM mengisi periode, status, dan hasil saat Sprint Review.)_

</details>

---

## Tim

Kelompok 5 Sistem Informasi, Universitas Airlangga.

| Nama | NIM |
|---|---|
| Arya Satya Andhika Akbar | 187241003 |
| Hassya Azzamahksyari Oksigendaru | 187241019 |
| Muhammad Rizki Fahrezi | 187241075 |
| Ryandar Anugrah Fajr | 187241094 |
