"""Satu kali simulasi (satu skenario x satu pengontrol x satu seed)."""
from __future__ import annotations

from collections import Counter

from . import config as C
from .metrics import compute_metrics

_COLOR = {"green": "G", "yellow": "y"}


def run_one(adapter, controller, scenario: str, seed: int, *,
            warmup: float = C.WARMUP_S, measure: float = C.MEASURE_S,
            drain_cap: float = C.DRAIN_CAP_S) -> dict:
    sc = C.SCENARIOS[scenario]
    offline = sc.get("offline", [])
    end_window = warmup + measure

    adapter.start(scenario, seed)
    phase, remaining, arm = "allred", 0, None
    aql_sums = [0.0] * len(C.ARMS)
    aql_steps = 0
    n_dec = 0
    cnt_sum = [0.0] * len(C.ARMS)
    green_time = [0.0] * len(C.ARMS)
    modes: Counter = Counter()

    try:
        while True:
            t = adapter.now()
            if t >= end_window:
                if adapter.n_active() == 0 or t >= end_window + drain_cap:
                    break
            if remaining <= 0:
                if phase == "green":
                    phase, remaining = "yellow", C.YELLOW_S
                elif phase == "yellow":
                    phase, remaining = "allred", C.ALLRED_S
                else:  # allred selesai (atau awal simulasi) -> keputusan baru
                    counts = adapter.arm_counts()
                    loads = adapter.arm_loads()
                    sensor_ok = not any(warmup + a <= t < warmup + b for a, b in offline)
                    arm, dur, mode = controller.decide(t, counts, loads, sensor_ok)
                    phase, remaining = "green", int(dur)
                    if warmup <= t < end_window:
                        n_dec += 1
                        modes[mode] += 1
                        green_time[arm] += dur
                        for i, c in enumerate(counts):
                            cnt_sum[i] += c
            adapter.set_signal(None if phase == "allred" else arm, _COLOR.get(phase, "r"))
            if warmup <= t < end_window:
                h = adapter.halting()
                for i, v in enumerate(h):
                    aql_sums[i] += v
                aql_steps += 1
            adapter.step()
            remaining -= 1
        sim_end = adapter.now()
    finally:
        vehicles = adapter.close()

    res = compute_metrics(vehicles, aql_sums, aql_steps, warmup, measure)
    tot_green = sum(green_time) or 1.0
    res.update({
        "scenario": scenario, "controller": controller.code, "seed": seed,
        "backend": adapter.backend, "sim_end_s": sim_end,
        "n_decisions": n_dec,
        "mean_green_s": sum(green_time) / n_dec if n_dec else float("nan"),
        "failsafe_share": modes.get("FAIL_SAFE", 0) / n_dec if n_dec else 0.0,
    })
    for i, a in enumerate(C.ARMS):
        res[f"mean_count_{a}"] = cnt_sum[i] / n_dec if n_dec else float("nan")
        res[f"green_share_{a}"] = green_time[i] / tot_green
    return res
