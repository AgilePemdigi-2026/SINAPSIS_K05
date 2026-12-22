"""Perhitungan empat metrik utama (AWT, AQL, ATT, Throughput). Fungsi murni, tanpa SUMO."""
from __future__ import annotations

from dataclasses import dataclass

from . import config as C


@dataclass
class Vehicle:
    depart: float            # waktu berangkat SEBENARNYA (detik simulasi)
    depart_delay: float      # selisih berangkat-sebenarnya vs seharusnya (antre masuk jaringan)
    wait: float              # total waktu berhenti di dalam jaringan (waitingTime SUMO)
    duration: float | None   # lama perjalanan dalam jaringan (None bila belum selesai)
    arrival: float | None    # waktu tiba (None bila belum selesai)
    vtype: str
    arm: str                 # lengan asal: N/S/E/W
    finished: bool

    @property
    def intended_depart(self) -> float:
        return self.depart - self.depart_delay


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def compute_metrics(vehicles: list[Vehicle], aql_sums: list[float], aql_steps: int,
                    warmup: float = C.WARMUP_S, measure: float = C.MEASURE_S) -> dict:
    """Metrik hanya dari kendaraan yang SEHARUSNYA berangkat di jendela [warmup, warmup+measure).

    AWT  = rata-rata (waitingTime + departDelay)   -> penundaan masuk dihitung sebagai menunggu
    ATT  = rata-rata (duration + departDelay)      -> hanya kendaraan yang selesai
    AQL  = rata-rata kendaraan berhenti per lengan per detik di jendela evaluasi
    TP   = kendaraan yang TIBA di jendela evaluasi per jam (juga dalam SMP/jam)
    """
    end = warmup + measure
    win = [v for v in vehicles if warmup <= v.intended_depart < end]
    fin = [v for v in win if v.finished]

    out = {
        "n_veh": len(win),
        "n_unfinished": len(win) - len(fin),
        "awt": _mean(v.wait + v.depart_delay for v in win),
        "awt_net": _mean(v.wait for v in win),          # tanpa penundaan masuk (pembanding)
        "wait_max": max((v.wait + v.depart_delay for v in win), default=float("nan")),
        "att": _mean((v.duration or 0.0) + v.depart_delay for v in fin),
        "depart_delay_mean": _mean(v.depart_delay for v in win),
    }
    arrived = [v for v in vehicles if v.finished and v.arrival is not None and warmup <= v.arrival < end]
    hours = measure / 3600.0
    out["throughput_veh_h"] = len(arrived) / hours
    out["throughput_smp_h"] = sum(C.SMP.get(v.vtype, 1.0) for v in arrived) / hours

    steps = max(1, aql_steps)
    for i, a in enumerate(C.ARMS):
        out[f"aql_{a}"] = aql_sums[i] / steps
        out[f"awt_{a}"] = _mean(v.wait + v.depart_delay for v in win if v.arm == a)
    out["aql"] = sum(aql_sums) / (steps * len(C.ARMS))
    return out
