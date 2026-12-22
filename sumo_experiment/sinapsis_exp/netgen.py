"""Membuat jaringan jalan (.net.xml) dan permintaan lalu lintas (.rou.xml) SUMO."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config as C


def find_binary(name: str) -> str:
    """Cari biner SUMO (sumo, netconvert). Urutan: sumolib, SUMO_HOME/bin, PATH."""
    try:
        import sumolib  # type: ignore

        return sumolib.checkBinary(name)
    except Exception:
        pass
    home = os.environ.get("SUMO_HOME")
    if home:
        for cand in (Path(home) / "bin" / name, Path(home) / "bin" / f"{name}.exe"):
            if cand.exists():
                return str(cand)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(
        f"Biner SUMO '{name}' tidak ditemukan. Pasang SUMO dan atur SUMO_HOME "
        f"(lihat PANDUAN.md bagian 1)."
    )


def write_network(outdir: Path) -> Path:
    """Persimpangan 4 lengan (1 lajur per lengan), lajur kiri, lampu lalu lintas 'C'."""
    outdir.mkdir(parents=True, exist_ok=True)
    L = C.ARM_LENGTH_M
    pos = {"N": (0, L), "S": (0, -L), "E": (L, 0), "W": (-L, 0)}

    nod = ['<nodes>', '  <node id="C" x="0" y="0" type="traffic_light"/>']
    for a in C.ARMS:
        x, y = pos[a]
        nod.append(f'  <node id="n{a}" x="{x}" y="{y}" type="priority"/>')
    nod.append("</nodes>")

    edg = ["<edges>"]
    for a in C.ARMS:
        edg.append(f'  <edge id="{a}_in" from="n{a}" to="C" numLanes="1" speed="{C.SPEED_MS}"/>')
        edg.append(f'  <edge id="{a}_out" from="C" to="n{a}" numLanes="1" speed="{C.SPEED_MS}"/>')
    edg.append("</edges>")

    nod_f, edg_f, net_f = outdir / "net.nod.xml", outdir / "net.edg.xml", outdir / "net.net.xml"
    nod_f.write_text("\n".join(nod), encoding="utf-8")
    edg_f.write_text("\n".join(edg), encoding="utf-8")

    cmd = [
        find_binary("netconvert"),
        "--node-files", str(nod_f), "--edge-files", str(edg_f),
        "-o", str(net_f),
        "--lefthand", "true",
        "--no-turnarounds", "true",
        "--tls.default-type", "static",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not net_f.exists():
        sys.stderr.write(res.stdout + res.stderr)
        raise RuntimeError("netconvert gagal membuat jaringan jalan")
    return net_f


def write_routes(outdir: Path, scenario: str) -> Path:
    """File rute untuk satu skenario. Kendaraan dibangkitkan acak (probability) per seed SUMO.

    Aliran berhenti pada WARMUP+MEASURE; sesudahnya simulasi dikuras (drain) supaya
    semua kendaraan jendela evaluasi sempat menyelesaikan perjalanan (ATT tidak bias).
    """
    sc = C.SCENARIOS[scenario]
    end = C.WARMUP_S + C.MEASURE_S
    out = ["<routes>"]
    for vt, prm in C.VTYPE_PARAMS.items():
        attrs = " ".join(f'{k}="{v}"' for k, v in prm.items())
        out.append(f'  <vType id="{vt}" probability="{C.VTYPE_PROB[vt]}" sigma="0.5" {attrs}/>')
    out.append(f'  <vTypeDistribution id="mix" vTypes="{" ".join(C.VTYPE_PROB)}"/>')

    for a in C.ARMS:
        vph = sc["demand"][a]
        dests = {C.OPPOSITE[a]: C.SHARE_STRAIGHT}
        for b in C.ARMS:
            if b != a and b != C.OPPOSITE[a]:
                dests[b] = C.SHARE_EACH_SIDE
        for b, share in dests.items():
            p = vph * share / 3600.0
            out.append(
                f'  <flow id="{a}_{b}" type="mix" from="{a}_in" to="{b}_out" begin="0" end="{end}" '
                f'probability="{p:.6f}" departLane="best" departSpeed="max"/>'
            )
    out.append("</routes>")
    f = outdir / f"routes_{scenario}.rou.xml"
    f.write_text("\n".join(out), encoding="utf-8")
    return f


def build_all(outdir: Path) -> dict:
    net = write_network(outdir)
    routes = {s: write_routes(outdir, s) for s in C.SCENARIOS}
    return {"net": net, "routes": routes}
