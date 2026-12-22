#!/usr/bin/env python3
"""Pemeriksaan lingkungan + uji asap (smoke test) SUMO. JALANKAN INI PERTAMA KALI.

  python check_env.py                      # bila folder ini ada di root repo SINAPSIS_K05
  python check_env.py --backend-path C:\\...\\SINAPSIS_K05\\backend

Bila ada baris [GAGAL], salin seluruh keluaran ini dan kirim ke asisten untuk diperbaiki.
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def ok(msg): print(f"[OK]    {msg}")
def bad(msg): print(f"[GAGAL] {msg}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend-path", default=None)
    a = ap.parse_args()
    failed = False

    print(f"Python {sys.version.split()[0]} di {sys.executable}")
    for mod in ("numpy", "pandas", "scipy", "matplotlib", "dotenv", "traci", "sumolib"):
        try:
            m = importlib.import_module(mod)
            ok(f"modul {mod} {getattr(m, '__version__', '')}")
        except Exception as e:
            bad(f"modul {mod} tidak bisa diimpor ({e}). Lihat PANDUAN.md bagian 1")
            failed = True

    print(f"SUMO_HOME = {os.environ.get('SUMO_HOME', '(belum diatur)')}")
    from sinapsis_exp.netgen import find_binary
    for b in ("sumo", "netconvert"):
        try:
            ok(f"biner {b}: {find_binary(b)}")
        except Exception as e:
            bad(str(e))
            failed = True

    try:
        from sinapsis_exp.controllers import make_controller
        for code in "ABC":
            make_controller(code, "S3", a.backend_path)
        ok("mesin LIF SINAPSIS (IntersectionEngine) berhasil diimpor")
    except Exception as e:
        bad(f"mesin LIF: {e}")
        failed = True

    if failed:
        print("\nPerbaiki baris [GAGAL] di atas dulu, lalu jalankan ulang.")
        sys.exit(1)

    print("\nUji asap: membangun jaringan dan menjalankan 3 pengontrol masing-masing ±8 menit waktu simulasi ...")
    try:
        from sinapsis_exp.adapters import SumoAdapter
        from sinapsis_exp.controllers import make_controller
        from sinapsis_exp.netgen import build_all
        from sinapsis_exp.runner import run_one

        tmp = Path(tempfile.mkdtemp(prefix="sinapsis_smoke_"))
        built = build_all(tmp)
        ok(f"jaringan dibuat: {built['net']}")
        for code in "ABC":
            ad = SumoAdapter(tmp, built["net"], built["routes"])
            res = run_one(ad, make_controller(code, "S3", a.backend_path), "S3", 1,
                          warmup=60, measure=300, drain_cap=300)
            ok(f"pengontrol {code}: {res['n_veh']} kendaraan, AWT={res['awt']:.1f}s, AQL={res['aql']:.2f}, "
               f"ATT={res['att']:.1f}s, TP={res['throughput_veh_h']:.0f}/jam, belum selesai={res['n_unfinished']} "
               f"[{ad.version}]")
            if res["n_veh"] == 0:
                bad("tidak ada kendaraan terhitung. Periksa jaringan/rute")
                failed = True
    except Exception:
        bad("uji asap gagal:")
        traceback.print_exc()
        sys.exit(1)

    print("\nSemua pemeriksaan lulus." if not failed else "\nAda masalah, lihat di atas.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
