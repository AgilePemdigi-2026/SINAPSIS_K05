"""Konfigurasi eksperimen SUMO + TraCI untuk SINAPSIS.

Semua angka di sini adalah ASUMSI EKSPERIMEN yang harus ditulis eksplisit di paper
(IV.H.3 meminta laju aliran jenuh, warm-up, durasi, dan Fixed-Time dicatat).
Ubah di sini, jangan di tempat lain, supaya satu sumber kebenaran.
"""
from __future__ import annotations

# --- Topologi: persimpangan 4 lengan, lalu lintas lajur kiri ---------------
ARMS = ["N", "S", "E", "W"]  # urutan HARUS sama dengan indeks lajur mesin LIF
ARM_NAMES = {"N": "Utara", "S": "Selatan", "E": "Timur", "W": "Barat"}
OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}
ARM_LENGTH_M = 500.0      # panjang tiap lengan masuk (m); panjang agar antrean tidak meluap
SPEED_MS = 13.89          # 50 km/jam

# --- Waktu simulasi ---------------------------------------------------------
STEP_LENGTH_S = 1.0       # dikunci seragam (selaras interval telemetri 1 detik)
WARMUP_S = 600            # kendaraan yang berangkat saat warm-up tidak dihitung
MEASURE_S = 3600          # jendela evaluasi (1 jam)
DRAIN_CAP_S = 1800        # batas tambahan agar kendaraan jendela evaluasi sempat selesai
SEEDS = list(range(1, 21))  # minimal 20 seed (bukan hanya seed 42)

# --- Keselamatan sinyal (Tabel VI / IX): sama untuk ketiga pengontrol ---------
YELLOW_S = 3
ALLRED_S = 2
FIXED_GREEN_S = 30        # Pengontrol A: hijau tetap per lengan, bergilir U-S-T-B
FAILSAFE_GREEN_S = 10     # mode fail-safe mesin LIF (10 detik per siklus)

# --- Komposisi kendaraan (ASUMSI, kota Indonesia: banyak roda dua) -------------
VTYPE_PROB = {"car": 0.60, "motorcycle": 0.30, "bus": 0.03, "truck": 0.07}
SMP = {"car": 1.0, "bus": 2.0, "truck": 2.5, "motorcycle": 0.4}  # Tabel III
VTYPE_PARAMS = {
    "car":        dict(vClass="passenger",  length="4.5",  minGap="2.5", accel="2.6", decel="4.5", maxSpeed="13.89"),
    "motorcycle": dict(vClass="motorcycle", length="2.2",  minGap="1.0", accel="3.0", decel="4.5", maxSpeed="13.89"),
    "bus":        dict(vClass="bus",        length="12.0", minGap="2.5", accel="1.2", decel="4.0", maxSpeed="11.11"),
    "truck":      dict(vClass="truck",      length="8.0",  minGap="2.5", accel="1.3", decel="4.0", maxSpeed="11.11"),
}

# --- Pembagian arah belok dari tiap lengan -----------------------------------
SHARE_STRAIGHT = 0.6
SHARE_EACH_SIDE = 0.2

# --- Skenario (kendaraan/jam per lengan, ASUMSI - kalibrasi lewat uji pilot) -----
# hour = jam simulasi yang diberikan ke mesin LIF adaptif (menentukan ambang V_th):
#   10 -> 0,76 (normal) | 4 -> 0,996 (malam) | 20 -> 0,441 (sibuk)
# offline = jendela waktu (detik, dihitung dari AWAL jendela evaluasi, sesudah warm-up) saat sensor mati (hanya S4).
SCENARIOS = {
    "S1": dict(name="Normal (Off-Peak)", hour=10,
               demand={"N": 280, "S": 240, "E": 140, "W": 100}, offline=[]),
    "S2": dict(name="Malam (Night)", hour=4,
               demand={"N": 60, "S": 50, "E": 30, "W": 20}, offline=[]),
    "S3": dict(name="Jam Sibuk (Rush Hour)", hour=20,
               demand={"N": 360, "S": 320, "E": 220, "W": 160}, offline=[]),
    "S4": dict(name="Gangguan Sensor (Fail-Safe)", hour=10,
               demand={"N": 280, "S": 240, "E": 140, "W": 100},
               offline=[(600, 1200), (2400, 2700)]),
}

CONTROLLERS = {
    "A": "Fixed-Time",
    "B": "SNN-LIF Non-Adaptive",
    "C": "SNN-LIF Adaptive (SINAPSIS)",
}

METRICS = {
    "awt": ("Average Waiting Time", "detik/kendaraan"),
    "aql": ("Average Queue Length", "kendaraan/lengan"),
    "att": ("Average Travel Time", "detik/kendaraan"),
    "throughput_veh_h": ("Throughput", "kendaraan/jam"),
}
