"""Tes bagian Python (tanpa SUMO). Integrasi SUMO sungguhan diuji lewat `python check_env.py`."""
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sinapsis_exp import config as C  # noqa: E402
from sinapsis_exp.adapters import FakeAdapter  # noqa: E402
from sinapsis_exp.metrics import Vehicle, compute_metrics  # noqa: E402
from sinapsis_exp.runner import run_one  # noqa: E402

BACKEND = os.environ.get("SINAPSIS_BACKEND") or str(ROOT.parent / "backend")
HAVE_ENGINE = (Path(BACKEND) / "app" / "services" / "neuromorphic.py").exists()
needs_engine = pytest.mark.skipif(not HAVE_ENGINE, reason="folder backend SINAPSIS tidak ditemukan")


def veh(depart, wait, dur, arm="N", vt="car", delay=0.0, fin=True):
    return Vehicle(depart=depart + delay, depart_delay=delay, wait=wait, duration=dur if fin else None,
                   arrival=(depart + delay + dur) if fin else None, vtype=vt, arm=arm, finished=fin)


def test_metrics_window_and_values():
    vs = [
        veh(100, 99, 200),                 # warm-up: tidak dihitung
        veh(700, 10, 50, "N"),             # dihitung
        veh(800, 30, 70, "S", "bus"),      # dihitung
        veh(900, 20, 0, "E", fin=False),   # dihitung untuk AWT, tidak untuk ATT
        veh(5000, 5, 50),                  # setelah jendela: tidak dihitung
    ]
    m = compute_metrics(vs, [60.0, 0, 0, 0], 3600, warmup=600, measure=3600)
    assert m["n_veh"] == 3 and m["n_unfinished"] == 1
    assert m["awt"] == pytest.approx((10 + 30 + 20) / 3)
    assert m["att"] == pytest.approx((50 + 70) / 2)
    assert m["aql"] == pytest.approx(60 / (3600 * 4))
    assert m["throughput_veh_h"] == pytest.approx(2)  # dua tiba di jendela / 1 jam
    assert m["throughput_smp_h"] == pytest.approx(1.0 + 2.0)


def test_depart_delay_counts_as_waiting():
    m = compute_metrics([veh(700, 10, 50, delay=40)], [0, 0, 0, 0], 10, warmup=600, measure=3600)
    assert m["awt"] == pytest.approx(50) and m["awt_net"] == pytest.approx(10)
    assert m["att"] == pytest.approx(90)


def test_fixed_time_rotates_and_is_constant():
    from sinapsis_exp.controllers import FixedTime
    c = FixedTime()
    out = [c.decide(0, [0] * 4, [0] * 4) for _ in range(8)]
    assert [o[0] for o in out] == [0, 1, 2, 3, 0, 1, 2, 3]
    assert {o[1] for o in out} == {C.FIXED_GREEN_S}


@needs_engine
def test_lif_controllers_one_green_and_failsafe():
    from sinapsis_exp.controllers import make_controller
    for code in "BC":
        c = make_controller(code, "S3", BACKEND)
        for counts in ([19, 3, 3, 3], [17, 17, 3, 3], [0, 0, 0, 0], [5, 5, 5, 5]):
            arm, dur, mode = c.decide(0, counts, [float(x) for x in counts])
            assert arm in range(4) and 10 <= dur <= 60
        fs = [c.decide(0, [9, 9, 9, 9], [9.0] * 4, sensor_ok=False) for _ in range(5)]
        assert all(d == C.FAILSAFE_GREEN_S and m == "FAIL_SAFE" for _, d, m in fs)
        assert [a for a, _, _ in fs] == [0, 1, 2, 3, 0] or len({a for a, _, _ in fs}) == 4


@needs_engine
def test_threshold_adaptive_vs_static():
    from sinapsis_exp.controllers import make_controller
    b, c = make_controller("B", "S3", BACKEND), make_controller("C", "S3", BACKEND)
    assert b.describe()["threshold_used"] == pytest.approx(0.76)
    assert c.describe()["threshold_used"] == pytest.approx(0.441)
    assert make_controller("C", "S2", BACKEND).describe()["threshold_used"] == pytest.approx(0.996)
    assert make_controller("C", "S1", BACKEND).describe()["threshold_used"] == pytest.approx(0.76)


@needs_engine
@pytest.mark.parametrize("code", ["A", "B", "C"])
def test_run_one_fake_is_deterministic_and_sane(code):
    from sinapsis_exp.controllers import make_controller
    kw = dict(warmup=60, measure=600, drain_cap=600)
    r1 = run_one(FakeAdapter(), make_controller(code, "S1", BACKEND), "S1", 7, **kw)
    r2 = run_one(FakeAdapter(), make_controller(code, "S1", BACKEND), "S1", 7, **kw)
    assert r1["awt"] == r2["awt"] and r1["n_veh"] == r2["n_veh"]
    assert r1["n_veh"] > 0 and r1["throughput_veh_h"] > 0 and not math.isnan(r1["att"])
    assert sum(r1[f"green_share_{a}"] for a in C.ARMS) == pytest.approx(1.0)


@needs_engine
def test_s4_uses_failsafe_only_for_lif_controllers():
    from sinapsis_exp.controllers import make_controller
    kw = dict(warmup=60, measure=1500, drain_cap=600)  # jendela offline 600-1200 s ada di dalam
    res = {c: run_one(FakeAdapter(), make_controller(c, "S4", BACKEND), "S4", 3, **kw) for c in "ABC"}
    assert res["A"]["failsafe_share"] == 0
    assert res["B"]["failsafe_share"] > 0.05 and res["C"]["failsafe_share"] > 0.05


@needs_engine
def test_end_to_end_fake_and_analyze(tmp_path):
    out = tmp_path / "res"
    cmd = [sys.executable, str(ROOT / "run_experiments.py"), "--backend", "fake", "--seeds", "1-3",
           "--warmup", "60", "--measure", "600", "--drain-cap", "600", "--backend-path", BACKEND, "--out", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, str(ROOT / "analyze.py"), "--in", str(out)], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    a = out / "analisis"
    for f in ("tabel_hasil.md", "tabel_hasil.csv", "ringkasan_otomatis.md", "grafik_awt.png", "grafik_aql.png",
              "grafik_att.png", "grafik_throughput_veh_h.png"):
        assert (a / f).exists() and (a / f).stat().st_size > 0
    assert "BUKAN simulasi SUMO" in (a / "ringkasan_otomatis.md").read_text(encoding="utf-8")
    # resume: jalankan lagi, tidak ada simulasi baru
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert "0 simulasi akan dijalankan" in r.stdout
