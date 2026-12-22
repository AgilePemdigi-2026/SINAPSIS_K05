"""Tiga pengontrol yang dibandingkan (Tabel IX paper).

A  Fixed-Time           : hijau tetap bergilir, tanpa memakai sensor.
B  SNN-LIF Non-Adaptive : mesin LIF asli SINAPSIS, ambang V_th TETAP (0,76) di semua jam, tanpa prediksi.
C  SNN-LIF Adaptive     : mesin LIF asli SINAPSIS, ambang adaptif menurut jam (0,76 / 0,441 / 0,996).

B dan C memakai kelas IntersectionEngine yang SAMA dengan aplikasi (backend/app/services/neuromorphic.py),
jadi yang dievaluasi memang kode proyek. Semua pengontrol memberi tepat satu lengan hijau per siklus
(interlocking), sehingga perbandingan tidak dimenangkan oleh pelanggaran keselamatan.

Catatan penting (tulis di paper): modul prediksi GBM-SNN TIDAK ikut dalam simulasi SUMO karena
membutuhkan riwayat per jam 24 jam per lengan yang tidak ada di SUMO. Akibatnya pada skenario berjam
normal (S1, S4) pengontrol B dan C memakai ambang yang sama (0,76) dan hasilnya identik; perbedaan
B vs C hanya muncul di S2 (malam, 0,996) dan S3 (sibuk, 0,441).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import config as C


def load_engine(backend_path: str | os.PathLike | None = None):
    """Impor IntersectionEngine/Params/settings dari folder backend repositori."""
    cand = []
    if backend_path:
        cand.append(Path(backend_path))
    if os.environ.get("SINAPSIS_BACKEND"):
        cand.append(Path(os.environ["SINAPSIS_BACKEND"]))
    here = Path(__file__).resolve()
    cand += [here.parents[2] / "backend", here.parents[1] / "backend"]  # folder ini di root repo
    for p in cand:
        if (p / "app" / "services" / "neuromorphic.py").exists():
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
            from app.services.neuromorphic import IntersectionEngine, Params  # type: ignore
            from app.core.config import settings  # type: ignore

            return IntersectionEngine, Params, settings
    raise FileNotFoundError(
        "Folder backend SINAPSIS tidak ditemukan. Letakkan folder ini di root repositori, "
        "atau jalankan dengan --backend /jalur/ke/SINAPSIS_K05/backend"
    )


class FixedTime:
    """Pengontrol A."""

    code = "A"

    def __init__(self, **_):
        self._i = -1

    def decide(self, t, counts, loads, sensor_ok=True):
        self._i = (self._i + 1) % len(C.ARMS)
        return self._i, C.FIXED_GREEN_S, "FIXED"

    def describe(self):
        return {"fixed_green_s": C.FIXED_GREEN_S}


class LIFController:
    """Pengontrol B (adaptive=False) dan C (adaptive=True)."""

    def __init__(self, adaptive: bool, hour: int, backend_path=None):
        Engine, Params, settings = load_engine(backend_path)
        self.code = "C" if adaptive else "B"
        self.adaptive = adaptive
        self.hour = hour
        self.engine = Engine(len(C.ARMS))
        # Non-adaptif: daftar jam sibuk/malam dikosongkan -> ambang selalu = basis (0,76).
        self.params = Params() if adaptive else Params(rush_hours=[], night_hours=[])
        if self.params.amber != C.YELLOW_S:
            raise ValueError(
                f"Kuning mesin LIF ({self.params.amber}s) != YELLOW_S eksperimen ({C.YELLOW_S}s). "
                "Samakan agar ketiga pengontrol memakai transisi keselamatan yang sama."
            )
        self._settings = settings

    def decide(self, t, counts, loads, sensor_ok=True):
        if not sensor_ok:
            res = self.engine.fail_safe_step(self.params, fixed_green=C.FAILSAFE_GREEN_S)
        else:
            res = self.engine.step(
                list(counts), self.hour, self.params,
                effective_loads=list(loads), predicted=None,  # tanpa koridor darurat, tanpa prediksi
            )
        greens = [ln for ln in res["lanes"] if ln["sinyal"] == "HIJAU"]
        if len(greens) != 1:  # interlocking: harus tepat satu
            raise RuntimeError(f"Mesin LIF memberi {len(greens)} lengan hijau (harus 1)")
        g = greens[0]
        return int(g["lane_index"]), int(g["durasi"]), str(g["mode_operasi"])

    def describe(self):
        s = self._settings
        thr = self.params.threshold_for(self.hour)
        return {
            "adaptive": self.adaptive, "hour": self.hour, "threshold_used": thr[0], "period": thr[1],
            "spike_threshold_base": self.params.spike_threshold,
            "min_green": self.params.min_green, "max_green": self.params.max_green,
            "amber": self.params.amber, "max_red_cycles": self.params.max_red_cycles,
            "ALPHA": s.ALPHA, "BETA": s.BETA, "LEAK": s.LEAK, "REFRACTORY": s.REFRACTORY,
            "MAX_VEHICLES": s.MAX_VEHICLES, "EMERGENCY_RATIO(critical)": s.EMERGENCY_RATIO,
            "RUSH_FACTOR": s.RUSH_FACTOR, "NIGHT_FACTOR": s.NIGHT_FACTOR,
            "prediction": "tidak dipakai di SUMO",
        }


def make_controller(code: str, scenario: str, backend_path=None):
    if code == "A":
        return FixedTime()
    hour = C.SCENARIOS[scenario]["hour"]
    if code == "B":
        return LIFController(False, hour, backend_path)
    if code == "C":
        return LIFController(True, hour, backend_path)
    raise ValueError(f"Pengontrol tidak dikenal: {code}")
