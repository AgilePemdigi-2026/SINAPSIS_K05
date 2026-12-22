# Eksperimen SUMO + TraCI SINAPSIS: panduan menjalankan

Tujuan: membandingkan tiga pengontrol (A Fixed-Time, B SNN-LIF Non-Adaptive, C SNN-LIF Adaptive) pada
empat skenario (S1 Normal, S2 Malam, S3 Jam Sibuk, S4 Gangguan Sensor) dengan 20 seed, lalu menghitung
AWT, AQL, ATT, dan Throughput sesuai Subbab IV.H paper.

**Aturan emas:** angka di paper hanya boleh berasal dari `results/raw.csv` hasil SUMO di komputermu.
Folder `results_fake/` (kalau ada) adalah uji kode dengan model mainan dan **tidak boleh dilaporkan**.

## 1. Pasang SUMO dan Python

Pilih salah satu.

**Opsi A, lewat pip (paling mudah):**
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```
Paket `eclipse-sumo` membawa program `sumo` dan `netconvert`.

**Opsi B, installer resmi** dari https://sumo.dlr.de/docs/Downloads.php, lalu atur variabel lingkungan
`SUMO_HOME` ke folder pemasangan (contoh `C:\Program Files (x86)\Eclipse\Sumo`), buka terminal baru, lalu:
```powershell
pip install numpy pandas scipy matplotlib python-dotenv tabulate pytest traci sumolib
```

## 2. Letakkan folder ini di repositori

Salin folder `sumo_experiment/` ke root clone repo: `SINAPSIS_K05/sumo_experiment/`.
Skrip otomatis menemukan `../backend` dan memakai **mesin LIF yang sama persis** dengan aplikasi.
Kalau ditaruh di tempat lain, tambahkan `--backend-path C:\jalur\SINAPSIS_K05\backend`.

## 3. Pemeriksaan lingkungan (WAJIB pertama)

```powershell
cd SINAPSIS_K05\sumo_experiment
python check_env.py
```
Semua baris harus `[OK]` dan terakhir ada "Semua pemeriksaan lulus". Kalau ada `[GAGAL]`,
**salin seluruh keluarannya dan kirim ke aku**. Bagian integrasi SUMO belum bisa kuuji di sini,
jadi galat pertama di komputermu itu normal.

## 4. Uji pilot (kalibrasi beban, ±10 menit)

```powershell
python run_experiments.py --seeds 1 2 --controllers A --scenarios S1 S3 --out results_pilot
```
Lihat `results_pilot/raw.csv`:
- `mean_count_N/S/E/W` pada S1: paper menyebut referensi ±8, 7, 4, 3 kendaraan per lengan. Kalau jauh,
  ubah `demand` S1 di `sinapsis_exp/config.py` (angka kendaraan/jam per lengan).
- `depart_delay_mean` pada S3-A harus kecil (puluhan detik paling banyak). Kalau ratusan detik, jaringan
  terlalu jenuh, kurangi `demand` S3.
- `n_unfinished` idealnya 0.
- `wall_s` = lama satu simulasi, untuk memperkirakan total waktu (240 simulasi / jumlah `--jobs`).

Setelah selesai kalibrasi, **angka `demand`, komposisi kendaraan, dan seluruh nilai di `config.py` ditulis
di paper (IV.H.3)** dan **tidak boleh diubah lagi** setelah eksperimen penuh dimulai.

## 5. Eksperimen penuh (4 skenario x 3 pengontrol x 20 seed = 240 simulasi)

```powershell
python run_experiments.py --jobs 4
```
Boleh dihentikan (Ctrl+C) dan dilanjutkan dengan perintah yang sama; simulasi yang sudah selesai dilewati.
Gunakan `--no-resume` kalau mau mengulang dari nol (misalnya setelah mengubah `config.py`).

## 6. Analisis

```powershell
python analyze.py --in results
```
Keluaran di `results/analisis/`:

| File | Dipakai untuk |
|---|---|
| `tabel_hasil.md` / `.csv` | Tabel hasil (mean ± SD, Δ% terhadap Fixed-Time) untuk Results |
| `grafik_awt.png`, `grafik_aql.png`, `grafik_att.png`, `grafik_throughput_veh_h.png` | Gambar perbandingan (batang = rata-rata, garis = SD, arsir membedakan pengontrol) |
| `ringkasan_statistik.csv` | Semua angka + p-value (Welch dan Mann-Whitney) |
| `ringkasan_otomatis.md` | Fakta per skenario, catatan kualitas data, indikator starvation, temuan yang merugikan C |

Kirim `raw.csv`, `meta.json`, dan `ringkasan_otomatis.md` ke aku. Aku bantu menulis Results & Discussion
dari angka aslinya.

## 7. Yang HARUS ditulis jujur di paper

1. **Prediksi GBM-SNN tidak dipakai di SUMO** (butuh riwayat per jam 24 jam per lengan). Ubah Tabel IX baris
   pengontrol C. Konsekuensinya, B dan C memakai ambang yang sama di jam normal; hasil B = C identik
   di S1 dan S4 itu wajar. Perbedaan B vs C hanya mungkin muncul di S3 (0,441) dan S2 (0,996), itu pun
   hanya bila lonjakan spike mengubah keputusan.
2. **Skenario S4 darurat dihapus.** Daftar skenario jadi S1, S2, S3, dan Gangguan Sensor (diberi nomor S4).
   Rapikan teks "lima skenario", Tabel II, Subbab IV.E, dan metrik ATT "pada skenario S4".
3. **Throughput** pada beban rendah (S1, S2) praktis sama dengan permintaan, jadi selisihnya kecil dan
   bukan bukti keunggulan. Throughput baru bermakna di S3 bila jaringan jenuh.
4. **Fixed-Time 30 detik per lengan** adalah baseline sederhana yang tidak dioptimalkan (bukan Webster).
   Sebut ini sebagai batasan.
5. Kalau C **tidak lebih baik** dari A atau B pada skenario tertentu, laporkan apa adanya. IV.H.5.d paper
   sudah mewajibkannya, dan `ringkasan_otomatis.md` menandainya.
6. Satu persimpangan, satu lajur per lengan, tanpa pejalan kaki dan tanpa sepeda motor sublane:
   hasil tidak bisa digeneralisasi ke persimpangan nyata. Data lalu lintas adalah permintaan sintetis (asumsi).
7. Uji statistik memakai dua sampel independen (20 seed per pengontrol). SUMO tidak menjamin
   bangkitan kendaraan identik antarpengontrol pada seed yang sama, jadi uji berpasangan tidak dipakai.

## 8. Menyimpan ke Git (alur biasamu)

```powershell
git checkout -b dev/andhika-sumo-experiment
git add sumo_experiment/sinapsis_exp
git add sumo_experiment/tests
git add sumo_experiment/run_experiments.py sumo_experiment/analyze.py sumo_experiment/check_env.py
git add sumo_experiment/requirements.txt sumo_experiment/PANDUAN.md
git add sumo_experiment/results/raw.csv sumo_experiment/results/meta.json sumo_experiment/results/analisis
```
Jangan `git add .`, dan jangan commit `results*/sumo_files`, `results_fake`, atau `results_pilot`.
Commit tanpa trailer Claude, lalu merge ke `main` dan push seperti biasa.

## Struktur kode

| File | Isi |
|---|---|
| `sinapsis_exp/config.py` | Semua asumsi eksperimen (satu-satunya tempat mengubah angka) |
| `sinapsis_exp/netgen.py` | Membuat jaringan jalan dan rute SUMO |
| `sinapsis_exp/controllers.py` | Pengontrol A, B, C (B dan C memakai `IntersectionEngine` asli) |
| `sinapsis_exp/adapters.py` | `SumoAdapter` (TraCI) dan `FakeAdapter` (hanya untuk uji kode) |
| `sinapsis_exp/runner.py` | Satu simulasi: fase hijau, kuning, all-red, perekaman metrik |
| `sinapsis_exp/metrics.py` | Rumus AWT, AQL, ATT, Throughput |
| `tests/` | Tes otomatis bagian Python: `pytest -q tests` |
