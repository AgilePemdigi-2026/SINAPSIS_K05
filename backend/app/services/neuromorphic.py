"""
Mesin neuromorfik SINAPSIS (diturunkan dari brain.py pada proyek NERIC).

Alur satu siklus:
  jumlah kendaraan per jalur -> neuron LIF -> jaringan E-I (lateral inhibition)
  -> threshold adaptif (jam sibuk / normal / malam) -> skor prioritas -> durasi hijau.

Modul ini murni logika (tanpa database & tanpa FastAPI) sehingga mudah diuji.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from app.core.config import settings


SMP_WEIGHTS = {
    "car": 1.0,
    "bus": 2.0,
    "truck": 2.5,
    "motorcycle": 0.4,
}


@dataclass
class Params:
    """Parameter yang dapat diubah Administrator lewat fitur Kelola Sistem."""

    spike_threshold: float = settings.THRESHOLD_NORMAL  # basis threshold periode normal
    min_green: int = settings.GREEN_MIN
    max_green: int = settings.GREEN_MAX
    amber: int = settings.YELLOW
    max_red_cycles: int = 4
    # Periode jam; default dari config, dapat diganti hasil kalibrasi data
    rush_hours: list = field(default_factory=lambda: list(settings.RUSH_HOURS))
    night_hours: list = field(default_factory=lambda: list(settings.NIGHT_HOURS))

    def threshold_for(self, hour: int) -> tuple[float, str]:
        base = self.spike_threshold
        for s, e in self.rush_hours:
            if s <= hour < e:
                return round(base * settings.RUSH_FACTOR, 3), "JAM SIBUK"
        for s, e in self.night_hours:
            if s <= hour < e:
                return round(min(1.0, base * settings.NIGHT_FACTOR), 3), "JAM MALAM"
        return round(base, 3), "JAM NORMAL"


@dataclass
class LIFNeuron:
    """Satu jalur = satu neuron Leaky Integrate-and-Fire."""

    vm: float = 0.0
    spike: bool = False
    spike_strength: float = 0.0
    refractory: int = 0
    history: deque = field(default_factory=lambda: deque(maxlen=15))

    def update(self, count: float, threshold: float, external: float = 0.0) -> None:
        self.history.append(float(count))
        if self.refractory > 0:  # istirahat setelah spike
            self.refractory -= 1
            self.spike, self.spike_strength = False, 0.0
            return
        i_sensor = min(1.0, max(0.0, float(count) / settings.MAX_VEHICLES))
        vm = settings.ALPHA * i_sensor + settings.BETA * self.vm + external
        vm = min(1.0, max(0.0, vm))
        vm = max(0.0, vm - settings.LEAK)
        if vm >= threshold:
            self.spike, self.spike_strength = True, vm
            self.vm, self.refractory = 0.0, settings.REFRACTORY
        else:
            self.spike, self.spike_strength, self.vm = False, 0.0, vm

    def avg_density(self) -> float:
        return sum(self.history) / len(self.history) if self.history else 0.0

    def trend_score(self) -> float:
        """Skor tren sederhana: bandingkan rata-rata paruh akhir vs paruh awal."""
        h = list(self.history)[-8:]
        if len(h) < 4:
            return 0.1
        half = len(h) // 2
        delta = sum(h[half:]) / (len(h) - half) - sum(h[:half]) / half
        return 0.2 if delta > 1 else (0.0 if delta < -1 else 0.1)


class IntersectionEngine:
    """State neuron untuk satu persimpangan (4 jalur)."""

    def __init__(self, n_lanes: int = 4):
        self.neurons = [LIFNeuron() for _ in range(n_lanes)]
        self.cycle = 0
        self.wait_cycles = [0] * n_lanes
        self._failsafe_cursor = 0

    def _ei_signals(self) -> list[float]:
        sig = [0.0] * len(self.neurons)
        for i, n in enumerate(self.neurons):
            if n.spike:
                sig[i] += settings.EXCITATORY * n.spike_strength
                for j in range(len(self.neurons)):
                    if j != i:
                        sig[j] -= settings.INHIBITORY * n.spike_strength
        return [max(-0.3, min(0.3, s)) for s in sig]

    def _score(self, n: LIFNeuron, count: float, predicted: float | None = None) -> float:
        cur, dens = count / settings.MAX_VEHICLES, n.avg_density() / settings.MAX_VEHICLES
        if predicted is None:  # tanpa model prediksi (bobot asli NERIC)
            total = 0.40 * cur + 0.30 * n.spike_strength + 0.15 * n.trend_score() + 0.15 * dens
        else:  # prediksi jam berikutnya ikut menentukan prioritas (antisipasi lonjakan)
            total = (0.35 * cur + 0.25 * n.spike_strength + 0.10 * n.trend_score()
                     + 0.15 * dens + 0.15 * max(0.0, min(1.0, predicted)))
        return max(0.0, min(1.0, total))

    def step(
        self,
        counts: list[int],
        hour: int,
        params: Params,
        corridor_lanes: set[int] | None = None,
        predicted: list[float] | None = None,
        effective_loads: list[float] | None = None,
    ) -> dict:
        """
        Proses satu siklus. `corridor_lanes` berisi indeks jalur (0..3) yang sedang
        berada di koridor hijau darurat -> dipaksa HIJAU.
        """
        if len(counts) != len(self.neurons):
            raise ValueError(f"counts harus berisi {len(self.neurons)} nilai")
        if effective_loads is not None and len(effective_loads) != len(self.neurons):
            raise ValueError("effective_loads harus berisi satu nilai per jalur")
        self.cycle += 1
        counts = [max(0, min(settings.MAX_VEHICLES, int(c))) for c in counts]
        loads = (
            [max(0.0, float(load)) for load in effective_loads]
            if effective_loads is not None
            else [float(count) for count in counts]
        )
        threshold, period = params.threshold_for(hour)

        ei = self._ei_signals()
        for i, n in enumerate(self.neurons):
            n.update(loads[i], threshold, ei[i])

        if predicted is not None and len(predicted) != len(self.neurons):
            raise ValueError("predicted harus berisi satu nilai per jalur")
        scores = [
            self._score(
                n,
                loads[i],
                None if predicted is None else float(predicted[i]),
            )
            for i, n in enumerate(self.neurons)
        ]
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        rank = {lane: r + 1 for r, lane in enumerate(order)}

        critical = [i for i, c in enumerate(counts) if c >= settings.MAX_VEHICLES * settings.EMERGENCY_RATIO]
        corridor = corridor_lanes or set()
        green_lane = None
        mode_operasi = "ADAPTIF_AI"

        if corridor:
            candidates = [i for i in sorted(corridor) if i < len(self.neurons)]
            if candidates:
                green_lane = max(
                    candidates,
                    key=lambda i: (
                        scores[i],
                        self.wait_cycles[i],
                        loads[i],
                        -i,
                    ),
                )
                mode_operasi = "KORIDOR_DARURAT"
        else:
            starvation = [
                i for i, c in enumerate(counts)
                if c > 0 and self.wait_cycles[i] >= params.max_red_cycles
            ]
            if starvation:
                green_lane = max(
                    starvation,
                    key=lambda i: (
                        scores[i],
                        self.wait_cycles[i],
                        loads[i],
                        -i,
                    ),
                )
            elif critical:
                # Interlock critical lanes to one winner; refractory state and waiting time permit rotation.
                green_lane = max(
                    critical,
                    key=lambda i: (
                        scores[i],
                        self.wait_cycles[i],
                        loads[i],
                        -i,
                    ),
                )

        lanes = []
        for i, n in enumerate(self.neurons):
            if i == green_lane:
                signal = "HIJAU"
                dur = params.max_green
                if mode_operasi == "KORIDOR_DARURAT":
                    reason = "Koridor hijau darurat aktif"
                elif i in critical:
                    reason = f"Kepadatan kritis ({counts[i]}/{settings.MAX_VEHICLES})"
                elif counts[i] > 0 and self.wait_cycles[i] >= params.max_red_cycles:
                    reason = "Prioritas anti-starvation: lajur menunggu terlalu lama"
                elif rank[i] == 1:
                    dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                    reason = f"Prioritas utama, skor {scores[i]:.3f}"
                else:
                    dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                    reason = f"Prioritas #{rank[i]}, skor {scores[i]:.3f}"
            elif i in corridor:
                signal = "MERAH"
                dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                reason = "Menunggu giliran interlocking koridor darurat"
            elif i in critical:
                signal = "MERAH"
                dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                reason = "Menunggu giliran interlocking (lajur kritis)"
            elif rank[i] == 1 and green_lane is None:
                signal = "HIJAU"
                dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                reason = f"Prioritas utama, skor {scores[i]:.3f}"
                green_lane = i
            else:
                signal = "MERAH"
                dur = int(params.min_green + scores[i] * (params.max_green - params.min_green))
                reason = f"Prioritas #{rank[i]}, skor {scores[i]:.3f}"
            smp_load = round(loads[i], 4) if effective_loads is not None else None
            if signal == "HIJAU":
                self.wait_cycles[i] = 0
            elif counts[i] > 0:
                self.wait_cycles[i] += 1
            else:
                self.wait_cycles[i] = 0
            lanes.append(
                {
                    "lane_index": i,
                    "vehicle_count": counts[i],
                    "sinyal": signal,
                    "durasi": max(params.min_green, min(params.max_green, dur)),
                    "durasi_kuning": params.amber,
                    "alasan": reason,
                    "wait_cycles": self.wait_cycles[i],
                    "skor": round(scores[i], 4),
                    "smp_load": smp_load,
                    "membrane_potential": round(n.vm, 4),
                    "spike": n.spike,
                    "status_spike": n.spike,
                    "threshold": threshold,
                    "predicted_ratio": None if predicted is None else round(float(predicted[i]), 4),
                    "priority_rank": rank[i],
                    "peringkat": rank[i],
                    "priority_score": round(scores[i], 4),
                    "signal": signal,
                    "duration": max(params.min_green, min(params.max_green, dur)),
                    "reason": reason,
                    "mode_operasi": mode_operasi,
                    "sumber_data": "ADAPTIF_AI",
                }
            )
        return {
            "cycle": self.cycle,
            "period": period,
            "threshold": threshold,
            "critical_lanes": critical,
            "corridor_active": bool(corridor),
            "prediction_used": predicted is not None,
            "lanes": lanes,
        }

    def fail_safe_step(self, params: Params, fixed_green: int | None = None) -> dict:
        """
        Langkah mode Fail-Safe ketika sensor offline / data tidak tersedia (SRS 5.2).
        Menerapkan jadwal fixed-timer konvensional bergilir (round-robin):
        - Tepat satu jalur mendapatkan HIJAU secara bergantian per siklus.
        - Jalur lainnya MERAH (Interlocking Safety: tidak ada 2 jalur hijau bersamaan).
        - Durasi hijau konvensional tetap (fixed duration).
        - Potensial membran diistirahatkan (decay ke 0).
        """
        self.cycle += 1
        n_lanes = len(self.neurons)
        if n_lanes <= 0:
            raise ValueError("Fail-safe membutuhkan minimal satu jalur")
        active_lane = self._failsafe_cursor % n_lanes
        self._failsafe_cursor = (self._failsafe_cursor + 1) % n_lanes
        green_duration = fixed_green or params.min_green or 20

        lanes = []
        for i, n in enumerate(self.neurons):
            n.vm = max(0.0, n.vm - settings.LEAK)
            n.spike = False
            n.spike_strength = 0.0

            is_active = (i == active_lane)
            signal = "HIJAU" if is_active else "MERAH"
            reason = (
                f"Mode Fail-Safe: Jalur aktif rotasi fixed-timer ({i+1}/{n_lanes})"
                if is_active
                else "Mode Fail-Safe: Menunggu giliran (Interlocking Safety)"
            )
            lanes.append({
                "lane_index": i,
                "vehicle_count": 0,
                "sinyal": signal,
                "durasi": green_duration,
                "durasi_kuning": params.amber,
                "alasan": reason,
                "wait_cycles": self.wait_cycles[i] if i < len(self.wait_cycles) else 0,
                "skor": 1.0 if is_active else 0.0,
                "smp_load": None,
                "membrane_potential": round(n.vm, 4),
                "spike": False,
                "status_spike": False,
                "threshold": params.spike_threshold,
                "predicted_ratio": None,
                "priority_rank": 1 if is_active else (i + 2 if i < active_lane else i + 1),
                "peringkat": 1 if is_active else (i + 2 if i < active_lane else i + 1),
                "priority_score": 1.0 if is_active else 0.0,
                "signal": signal,
                "duration": green_duration,
                "reason": reason,
                "mode_operasi": "FAIL_SAFE",
                "sumber_data": "fail_safe",
            })

        return {
            "cycle": self.cycle,
            "period": "FAIL_SAFE_FIXED_TIMER",
            "threshold": params.spike_threshold,
            "critical_lanes": [],
            "corridor_active": False,
            "prediction_used": False,
            "fail_safe_active": True,
            "lanes": lanes,
        }
