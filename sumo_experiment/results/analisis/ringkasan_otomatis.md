# Ringkasan otomatis (fakta dari data, tanpa interpretasi)

Uji: Welch t-test dan Mann-Whitney U (dua sampel independen, 20 seed per pengontrol), α = 0,05. Sebuah selisih hanya disebut signifikan bila KEDUA uji signifikan.

## S1: Normal (Off-Peak)

- **Average Waiting Time** (detik/kendaraan): A 47,64 ± 3,11, B 63,41 ± 3,37, C 63,41 ± 3,37. Terbaik (nilai rata-rata): **A**.
  - B vs A: 33,1% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 33,1% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: 0,0%; Welch p = 1,0000, MWU p = 1,0000 → TIDAK signifikan.
- **Average Queue Length** (kendaraan/lengan): A 2,53 ± 0,22, B 3,37 ± 0,28, C 3,37 ± 0,28. Terbaik (nilai rata-rata): **A**.
  - B vs A: 32,9% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 32,9% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: 0,0%; Welch p = 1,0000, MWU p = 1,0000 → TIDAK signifikan.
- **Average Travel Time** (detik/kendaraan): A 137,74 ± 3,59, B 153,70 ± 3,67, C 153,70 ± 3,67. Terbaik (nilai rata-rata): **A**.
  - B vs A: 11,6% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 11,6% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: 0,0%; Welch p = 1,0000, MWU p = 1,0000 → TIDAK signifikan.
- **Throughput** (kendaraan/jam): A 767,05 ± 31,07, B 764,10 ± 30,13, C 764,10 ± 30,13. Terbaik (nilai rata-rata): **A**.
  - B vs A: -0,4% (lebih buruk); Welch p = 0,7622, MWU p = 0,8181 → TIDAK signifikan.
  - C vs A: -0,4% (lebih buruk); Welch p = 0,7622, MWU p = 0,8181 → TIDAK signifikan.
  - C vs B: 0,0%; Welch p = 1,0000, MWU p = 1,0000 → TIDAK signifikan.

## S2: Malam (Night)

- **Average Waiting Time** (detik/kendaraan): A 40,10 ± 3,33, B 35,18 ± 4,34, C 35,18 ± 4,34. Terbaik (nilai rata-rata): **B = C**.
  - B vs A: -12,3% (lebih baik); Welch p = 0,0003, MWU p = 0,0012 → signifikan (kedua uji).
  - C vs A: -12,3% (lebih baik); Welch p = 0,0003, MWU p = 0,0012 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Average Queue Length** (kendaraan/lengan): A 0,44 ± 0,05, B 0,39 ± 0,07, C 0,39 ± 0,07. Terbaik (nilai rata-rata): **B = C**.
  - B vs A: -12,2% (lebih baik); Welch p = 0,0063, MWU p = 0,0063 → signifikan (kedua uji).
  - C vs A: -12,2% (lebih baik); Welch p = 0,0063, MWU p = 0,0063 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Average Travel Time** (detik/kendaraan): A 126,48 ± 3,44, B 120,70 ± 4,63, C 120,70 ± 4,63. Terbaik (nilai rata-rata): **B = C**.
  - B vs A: -4,6% (lebih baik); Welch p = 0,0001, MWU p = 0,0004 → signifikan (kedua uji).
  - C vs A: -4,6% (lebih baik); Welch p = 0,0001, MWU p = 0,0004 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Throughput** (kendaraan/jam): A 159,65 ± 11,84, B 158,50 ± 11,92, C 158,50 ± 11,92. Terbaik (nilai rata-rata): **A**.
  - B vs A: -0,7% (lebih buruk); Welch p = 0,7612, MWU p = 0,7246 → TIDAK signifikan.
  - C vs A: -0,7% (lebih buruk); Welch p = 0,7612, MWU p = 0,7246 → TIDAK signifikan.
  - C vs B: identik pada seluruh seed.

## S3: Jam Sibuk (Rush Hour)

- **Average Waiting Time** (detik/kendaraan): A 92,30 ± 26,76, B 75,47 ± 3,29, C 75,08 ± 4,05. Terbaik (nilai rata-rata): **C**.
  - B vs A: -18,2% (lebih baik); Welch p = 0,0114, MWU p = 0,1136 → BELUM KONKLUSIF (hanya satu uji yang signifikan; jangan diklaim signifikan).
  - C vs A: -18,7% (lebih baik); Welch p = 0,0100, MWU p = 0,0679 → BELUM KONKLUSIF (hanya satu uji yang signifikan; jangan diklaim signifikan).
  - C vs B: -0,5%; Welch p = 0,7369, MWU p = 0,1333 → TIDAK signifikan.
- **Average Queue Length** (kendaraan/lengan): A 6,68 ± 1,98, B 5,60 ± 0,37, C 5,58 ± 0,41. Terbaik (nilai rata-rata): **C**.
  - B vs A: -16,1% (lebih baik); Welch p = 0,0262, MWU p = 0,1636 → BELUM KONKLUSIF (hanya satu uji yang signifikan; jangan diklaim signifikan).
  - C vs A: -16,6% (lebih baik); Welch p = 0,0232, MWU p = 0,1075 → BELUM KONKLUSIF (hanya satu uji yang signifikan; jangan diklaim signifikan).
  - C vs B: -0,5%; Welch p = 0,8220, MWU p = 0,5250 → TIDAK signifikan.
- **Average Travel Time** (detik/kendaraan): A 190,25 ± 31,75, B 167,70 ± 3,42, C 167,30 ± 4,27. Terbaik (nilai rata-rata): **C**.
  - B vs A: -11,8% (lebih baik); Welch p = 0,0051, MWU p = 0,0468 → signifikan (kedua uji).
  - C vs A: -12,1% (lebih baik); Welch p = 0,0045, MWU p = 0,0360 → signifikan (kedua uji).
  - C vs B: -0,2%; Welch p = 0,7442, MWU p = 0,1556 → TIDAK signifikan.
- **Throughput** (kendaraan/jam): A 1058,35 ± 28,71, B 1068,15 ± 38,00, C 1066,65 ± 36,77. Terbaik (nilai rata-rata): **B**.
  - B vs A: 0,9% (lebih baik); Welch p = 0,3637, MWU p = 0,2613 → TIDAK signifikan.
  - C vs A: 0,8% (lebih baik); Welch p = 0,4315, MWU p = 0,3367 → TIDAK signifikan.
  - C vs B: -0,1%; Welch p = 0,8997, MWU p = 0,9246 → TIDAK signifikan.

## S4: Gangguan Sensor (Fail-Safe)

- **Average Waiting Time** (detik/kendaraan): A 47,64 ± 3,11, B 62,47 ± 4,16, C 62,47 ± 4,16. Terbaik (nilai rata-rata): **A**.
  - B vs A: 31,1% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 31,1% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Average Queue Length** (kendaraan/lengan): A 2,53 ± 0,22, B 3,31 ± 0,29, C 3,31 ± 0,29. Terbaik (nilai rata-rata): **A**.
  - B vs A: 30,6% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 30,6% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Average Travel Time** (detik/kendaraan): A 137,74 ± 3,59, B 154,32 ± 5,02, C 154,32 ± 5,02. Terbaik (nilai rata-rata): **A**.
  - B vs A: 12,0% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs A: 12,0% (lebih buruk); Welch p = 0,0000, MWU p = 0,0000 → signifikan (kedua uji).
  - C vs B: identik pada seluruh seed.
- **Throughput** (kendaraan/jam): A 767,05 ± 31,07, B 764,05 ± 31,52, C 764,05 ± 31,52. Terbaik (nilai rata-rata): **A**.
  - B vs A: -0,4% (lebih buruk); Welch p = 0,7635, MWU p = 0,9460 → TIDAK signifikan.
  - C vs A: -0,4% (lebih buruk); Welch p = 0,7635, MWU p = 0,9460 → TIDAK signifikan.
  - C vs B: identik pada seluruh seed.

## Catatan kualitas data

- S1: hasil B dan C **identik** pada seluruh seed. Artinya perbedaan ambang V_th tidak mengubah keputusan pada skenario ini (ambang sama di jam normal, atau tidak ada lonjakan spike yang melewati ambang) dan prediksi GBM-SNN tidak dipakai di SUMO. Tulis apa adanya di paper.
- S2: hasil B dan C **identik** pada seluruh seed. Artinya perbedaan ambang V_th tidak mengubah keputusan pada skenario ini (ambang sama di jam normal, atau tidak ada lonjakan spike yang melewati ambang) dan prediksi GBM-SNN tidak dipakai di SUMO. Tulis apa adanya di paper.
- S4: hasil B dan C **identik** pada seluruh seed. Artinya perbedaan ambang V_th tidak mengubah keputusan pada skenario ini (ambang sama di jam normal, atau tidak ada lonjakan spike yang melewati ambang) dan prediksi GBM-SNN tidak dipakai di SUMO. Tulis apa adanya di paper.
- Semua kendaraan jendela evaluasi sempat menyelesaikan perjalanan (n_unfinished = 0).
- S4, porsi keputusan fail-safe: A: 0,0%, B: 49,0%, C: 49,0%.

## Waktu tunggu maksimum rata-rata (indikator starvation), detik

| scenario   |     A |     B |     C |
|:-----------|------:|------:|------:|
| S1         | 142.2 | 223   | 223   |
| S2         | 105.8 | 187.8 | 187.8 |
| S3         | 310.8 | 259   | 258   |
| S4         | 142.2 | 231.6 | 231.6 |

## Porsi waktu hijau per lengan (U, S, T, B)

                     green_share_N  green_share_S  green_share_E  green_share_W
scenario controller                                                            
S1       A                   0.245          0.245          0.255          0.255
         B                   0.252          0.238          0.253          0.258
         C                   0.252          0.238          0.253          0.258
S2       A                   0.245          0.245          0.255          0.255
         B                   0.314          0.281          0.238          0.168
         C                   0.314          0.281          0.238          0.168
S3       A                   0.245          0.245          0.255          0.255
         B                   0.289          0.266          0.229          0.217
         C                   0.288          0.262          0.228          0.222
S4       A                   0.245          0.245          0.255          0.255
         B                   0.257          0.243          0.253          0.248
         C                   0.257          0.243          0.253          0.248

## ⚠ Temuan yang merugikan pengontrol adaptif (WAJIB dilaporkan, IV.H.5.d)

- S1 Average Waiting Time: B signifikan LEBIH BURUK dari Fixed-Time (33,1%)
- S1 Average Waiting Time: C signifikan LEBIH BURUK dari Fixed-Time (33,1%)
- S1 Average Queue Length: B signifikan LEBIH BURUK dari Fixed-Time (32,9%)
- S1 Average Queue Length: C signifikan LEBIH BURUK dari Fixed-Time (32,9%)
- S1 Average Travel Time: B signifikan LEBIH BURUK dari Fixed-Time (11,6%)
- S1 Average Travel Time: C signifikan LEBIH BURUK dari Fixed-Time (11,6%)
- S4 Average Waiting Time: B signifikan LEBIH BURUK dari Fixed-Time (31,1%)
- S4 Average Waiting Time: C signifikan LEBIH BURUK dari Fixed-Time (31,1%)
- S4 Average Queue Length: B signifikan LEBIH BURUK dari Fixed-Time (30,6%)
- S4 Average Queue Length: C signifikan LEBIH BURUK dari Fixed-Time (30,6%)
- S4 Average Travel Time: B signifikan LEBIH BURUK dari Fixed-Time (12,0%)
- S4 Average Travel Time: C signifikan LEBIH BURUK dari Fixed-Time (12,0%)