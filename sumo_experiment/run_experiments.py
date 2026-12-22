#!/usr/bin/env python3
"""Jalankan eksperimen: skenario x pengontrol x seed (paralel), simpan ke results/raw.csv.

Contoh:
  python run_experiments.py --backend sumo --jobs 4            # eksperimen penuh (4 skenario x 3 x 20 seed)
  python run_experiments.py --backend sumo --seeds 1 2 --controllers A --scenarios S1 S3   # uji pilot
  python run_experiments.py --backend fake --seeds 1-3 --out results_fake                   # uji alur tanpa SUMO
Hasil yang disimpan per baris di raw.jsonl, sehingga bila terhenti bisa dilanjutkan (resume otomatis).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from sinapsis_exp import config as C  # noqa: E402


def parse_seeds(tokens):
    seeds = []
    for tok in tokens:
        if "-" in tok:
            a, b = tok.split("-")
            seeds += list(range(int(a), int(b) + 1))
        else:
            seeds.append(int(tok))
    return seeds


def _worker(task: dict) -> dict:
    """Dijalankan di proses terpisah (aman untuk Windows 'spawn')."""
    from sinapsis_exp.adapters import FakeAdapter, SumoAdapter
    from sinapsis_exp.controllers import make_controller
    from sinapsis_exp.runner import run_one

    t0 = time.time()
    ctrl = make_controller(task["controller"], task["scenario"], task.get("backend_path"))
    if task["backend"] == "sumo":
        adapter = SumoAdapter(Path(task["workdir"]), Path(task["net"]), {k: Path(v) for k, v in task["routes"].items()})
    else:
        adapter = FakeAdapter()
    res = run_one(adapter, ctrl, task["scenario"], task["seed"],
                  warmup=task["warmup"], measure=task["measure"], drain_cap=task["drain_cap"])
    res["sumo_version"] = adapter.version
    res["wall_s"] = round(time.time() - t0, 2)
    res["controller_info"] = json.dumps(ctrl.describe(), ensure_ascii=False)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["sumo", "fake"], default="sumo")
    ap.add_argument("--scenarios", nargs="+", default=list(C.SCENARIOS))
    ap.add_argument("--controllers", nargs="+", default=list(C.CONTROLLERS))
    ap.add_argument("--seeds", nargs="+", default=["1-20"], help="contoh: 1-20  atau  1 2 3")
    ap.add_argument("--jobs", type=int, default=1, help="jumlah proses paralel")
    ap.add_argument("--out", default=None, help="folder hasil (default results/ atau results_fake/)")
    ap.add_argument("--workdir", default=None, help="folder kerja SUMO (default <out>/sumo_files)")
    ap.add_argument("--backend-path", default=None, help="folder backend SINAPSIS_K05/backend")
    ap.add_argument("--warmup", type=float, default=C.WARMUP_S)
    ap.add_argument("--measure", type=float, default=C.MEASURE_S)
    ap.add_argument("--drain-cap", type=float, default=C.DRAIN_CAP_S)
    ap.add_argument("--no-resume", action="store_true", help="abaikan hasil lama, mulai dari nol")
    a = ap.parse_args()

    out = Path(a.out or ("results" if a.backend == "sumo" else "results_fake"))
    out.mkdir(parents=True, exist_ok=True)
    workdir = Path(a.workdir) if a.workdir else out / "sumo_files"
    seeds = parse_seeds(a.seeds)

    net, routes = None, {}
    if a.backend == "sumo":
        from sinapsis_exp.netgen import build_all
        built = build_all(workdir)
        net, routes = str(built["net"]), {k: str(v) for k, v in built["routes"].items()}
        print(f"[OK] jaringan dan rute dibuat di {workdir}")

    jsonl = out / "raw.jsonl"
    done = set()
    rows = []
    if jsonl.exists() and not a.no_resume:
        for line in jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows.append(r)
                done.add((r["scenario"], r["controller"], int(r["seed"]), r["backend"]))
    elif jsonl.exists():
        jsonl.unlink()

    tasks = []
    for s in a.scenarios:
        for c in a.controllers:
            for sd in seeds:
                if (s, c, sd, a.backend) in done:
                    continue
                tasks.append(dict(scenario=s, controller=c, seed=sd, backend=a.backend,
                                  workdir=str(workdir), net=net, routes=routes,
                                  backend_path=a.backend_path, warmup=a.warmup,
                                  measure=a.measure, drain_cap=a.drain_cap))
    total = len(tasks)
    print(f"[INFO] {total} simulasi akan dijalankan ({len(done)} sudah ada), jobs={a.jobs}, backend={a.backend}")

    t0 = time.time()
    with open(jsonl, "a", encoding="utf-8") as fh:
        def record(r):
            rows.append(r)
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.flush()

        if a.jobs <= 1:
            for i, t in enumerate(tasks, 1):
                r = _worker(t)
                record(r)
                print(f"  [{i}/{total}] {t['scenario']} {t['controller']} seed={t['seed']} "
                      f"AWT={r['awt']:.1f}s AQL={r['aql']:.2f} ATT={r['att']:.1f}s "
                      f"TP={r['throughput_veh_h']:.0f}/jam unfinished={r['n_unfinished']} ({r['wall_s']}s)")
        else:
            with ProcessPoolExecutor(max_workers=a.jobs) as ex:
                futs = {ex.submit(_worker, t): t for t in tasks}
                for i, f in enumerate(as_completed(futs), 1):
                    t = futs[f]
                    try:
                        r = f.result()
                    except Exception as e:
                        print(f"  [GAGAL] {t['scenario']} {t['controller']} seed={t['seed']}: {e}")
                        continue
                    record(r)
                    print(f"  [{i}/{total}] {t['scenario']} {t['controller']} seed={t['seed']} "
                          f"AWT={r['awt']:.1f}s TP={r['throughput_veh_h']:.0f}/jam ({r['wall_s']}s)")

    import pandas as pd
    df = pd.DataFrame(rows).drop(columns=["controller_info"], errors="ignore")
    df.to_csv(out / "raw.csv", index=False)
    meta = {
        "dibuat": datetime.now().isoformat(timespec="seconds"),
        "backend": a.backend,
        "sumo_version": next((r.get("sumo_version") for r in rows if r.get("sumo_version")), ""),
        "seeds": seeds, "warmup_s": a.warmup, "measure_s": a.measure, "drain_cap_s": a.drain_cap,
        "step_length_s": C.STEP_LENGTH_S, "yellow_s": C.YELLOW_S, "allred_s": C.ALLRED_S,
        "fixed_green_s": C.FIXED_GREEN_S, "failsafe_green_s": C.FAILSAFE_GREEN_S,
        "arm_length_m": C.ARM_LENGTH_M, "vtype_prob": C.VTYPE_PROB, "smp": C.SMP,
        "scenarios": {k: v for k, v in C.SCENARIOS.items()},
        "controller_info": {f"{r['scenario']}/{r['controller']}": json.loads(r["controller_info"])
                            for r in rows if r.get("controller_info")},
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[SELESAI] {len(rows)} baris -> {out/'raw.csv'} ({time.time()-t0:.0f} detik)")
    if a.backend == "fake":
        print("[PERINGATAN] backend 'fake' = model mainan untuk uji kode, BUKAN hasil SUMO.")


if __name__ == "__main__":
    main()
