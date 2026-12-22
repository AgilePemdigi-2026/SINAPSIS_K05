#!/usr/bin/env python3
"""Agregasi hasil: tabel mean ± SD, persen perubahan terhadap Fixed-Time, uji statistik, grafik.

Pakai:  python analyze.py --in results            (hasil SUMO)
        python analyze.py --in results_fake       (uji alur; grafik diberi cap 'BUKAN SUMO')
Keluaran (folder <in>/analisis/): tabel_hasil.md, tabel_hasil.csv, ringkasan_statistik.csv,
ringkasan_otomatis.md, grafik_<metrik>.png
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sinapsis_exp import config as C  # noqa: E402

LOWER_BETTER = {"awt": True, "aql": True, "att": True, "throughput_veh_h": False}
ALPHA = 0.05
# Palet kategorikal tervalidasi (slot 1-3) + arsir sebagai penanda kedua (aman untuk cetak hitam-putih)
COLORS = {"A": "#257de0", "B": "#f47230", "C": "#00b894"}
HATCH = {"A": "", "B": "//", "C": "xx"}


def fmt(x, nd=2, comma=True):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    s = f"{x:.{nd}f}"
    return s.replace(".", ",") if comma else s


def welch_and_mwu(x, y):
    """Dua sampel independen (20 seed per pengontrol). Kembalikan (p_welch, p_mwu, identik)."""
    from scipy import stats
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) == len(y) and np.allclose(x, y, equal_nan=True):
        return 1.0, 1.0, True
    try:
        pw = float(stats.ttest_ind(x, y, equal_var=False, nan_policy="omit").pvalue)
    except Exception:
        pw = float("nan")
    try:
        pm = float(stats.mannwhitneyu(x, y, alternative="two-sided").pvalue)
    except Exception:
        pm = float("nan")
    return pw, pm, False


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for sc in C.SCENARIOS:
        for m in C.METRICS:
            base = df[(df.scenario == sc) & (df.controller == "A")][m].dropna()
            for ctrl in C.CONTROLLERS:
                v = df[(df.scenario == sc) & (df.controller == ctrl)][m].dropna()
                if v.empty:
                    continue
                row = dict(scenario=sc, metric=m, controller=ctrl, n=len(v),
                           mean=v.mean(), sd=v.std(ddof=1) if len(v) > 1 else float("nan"),
                           median=v.median(), min=v.min(), max=v.max())
                row["pct_vs_A"] = (v.mean() - base.mean()) / base.mean() * 100 if len(base) and base.mean() else float("nan")
                if ctrl != "A" and len(base) > 1 and len(v) > 1:
                    row["p_welch_vs_A"], row["p_mwu_vs_A"], _ = welch_and_mwu(v, base)
                if ctrl == "C":
                    vb = df[(df.scenario == sc) & (df.controller == "B")][m].dropna()
                    if len(vb) > 1 and len(v) > 1:
                        row["pct_vs_B"] = (v.mean() - vb.mean()) / vb.mean() * 100 if vb.mean() else float("nan")
                        row["p_welch_vs_B"], row["p_mwu_vs_B"], row["identik_vs_B"] = welch_and_mwu(v, vb)
                rows.append(row)
    return pd.DataFrame(rows)


def make_tables(df, summ, out: Path):
    lines = []
    wide_rows = []
    for m, (label, unit) in C.METRICS.items():
        lines.append(f"### {label} ({unit})\n")
        lines.append("| Skenario | A: Fixed-Time | B: SNN-LIF Non-Adaptive | C: SNN-LIF Adaptive | Δ C vs A (%) | Δ B vs A (%) |")
        lines.append("|---|---|---|---|---|---|")
        for sc, scd in C.SCENARIOS.items():
            cells, rec = [], {"metrik": label, "skenario": f"{sc} {scd['name']}"}
            for ctrl in C.CONTROLLERS:
                r = summ[(summ.scenario == sc) & (summ.metric == m) & (summ.controller == ctrl)]
                if r.empty:
                    cells.append("n/a"); rec[ctrl] = "n/a"; continue
                r = r.iloc[0]
                txt = f"{fmt(r['mean'])} ± {fmt(r['sd'])}"
                cells.append(txt); rec[ctrl] = txt
                if ctrl != "A":
                    rec[f"delta_{ctrl}_vs_A_%"] = round(r["pct_vs_A"], 2)
            rc = summ[(summ.scenario == sc) & (summ.metric == m) & (summ.controller == "C")]
            rb = summ[(summ.scenario == sc) & (summ.metric == m) & (summ.controller == "B")]
            dc = f"{fmt(rc.iloc[0]['pct_vs_A'], 1)}" if not rc.empty else "n/a"
            db = f"{fmt(rb.iloc[0]['pct_vs_A'], 1)}" if not rb.empty else "n/a"
            lines.append(f"| {sc} {scd['name']} | " + " | ".join(cells) + f" | {dc} | {db} |")
            wide_rows.append(rec)
        lines.append("")
    n = df.groupby(["scenario", "controller"]).size().min()
    lines.append(f"*Nilai = rata-rata ± simpangan baku lintas seed (n = {n} seed per sel). "
                 "Δ% = perubahan rata-rata relatif terhadap Fixed-Time (negatif = lebih rendah).*")
    (out / "tabel_hasil.md").write_text("\n".join(lines), encoding="utf-8")
    pd.DataFrame(wide_rows).to_csv(out / "tabel_hasil.csv", index=False)


def make_figures(df, summ, out: Path, fake: bool):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#666666", "axes.labelcolor": "#191919",
                         "xtick.color": "#191919", "ytick.color": "#191919"})
    scs = list(C.SCENARIOS)
    for m, (label, unit) in C.METRICS.items():
        fig, axes = plt.subplots(1, len(scs), figsize=(10.5, 3.3), dpi=200, constrained_layout=True)
        for ax, sc in zip(np.atleast_1d(axes), scs):
            for i, ctrl in enumerate(C.CONTROLLERS):
                r = summ[(summ.scenario == sc) & (summ.metric == m) & (summ.controller == ctrl)]
                if r.empty:
                    continue
                r = r.iloc[0]
                ax.bar(i, r["mean"], width=0.62, color=COLORS[ctrl], hatch=HATCH[ctrl],
                       edgecolor="white", linewidth=0.8,
                       yerr=None if math.isnan(r["sd"]) else r["sd"],
                       error_kw=dict(ecolor="#191919", elinewidth=1, capsize=3, capthick=1))
                top = r["mean"] + (0 if math.isnan(r["sd"]) else r["sd"])
                ax.annotate(fmt(r["mean"], 1), (i, top), xytext=(0, 3), textcoords="offset points",
                            ha="center", va="bottom", fontsize=7.5, color="#191919")
            ax.set_xticks(range(len(C.CONTROLLERS)))
            ax.set_xticklabels(list(C.CONTROLLERS))
            ax.set_title(f"{sc}: {C.SCENARIOS[sc]['name']}", fontsize=8.5, color="#191919")
            ax.yaxis.grid(True, color="#e5e5e5", linewidth=0.6)
            ax.set_axisbelow(True)
            ax.margins(y=0.18)
        np.atleast_1d(axes)[0].set_ylabel(f"{label} ({unit})")
        handles = [plt.Rectangle((0, 0), 1, 1, facecolor=COLORS[c], hatch=HATCH[c], edgecolor="white")
                   for c in C.CONTROLLERS]
        fig.legend(handles, [f"{c}: {n}" for c, n in C.CONTROLLERS.items()], loc="outside upper center",
                   ncol=3, frameon=False, fontsize=8.5)
        if fake:
            fig.text(0.5, 0.5, "DATA UJI (MODEL MAINAN)\nBUKAN HASIL SUMO", ha="center", va="center",
                     fontsize=26, color="#cc0000", alpha=0.22, rotation=15)
        fig.savefig(out / f"grafik_{m}.png")
        plt.close(fig)


def make_auto_summary(df, summ, out: Path, fake: bool):
    L = ["# Ringkasan otomatis (fakta dari data, tanpa interpretasi)\n"]
    if fake:
        L.append("> **PERINGATAN: data ini dari model mainan (backend 'fake'), BUKAN simulasi SUMO. Jangan dilaporkan.**\n")
    L.append("Uji: Welch t-test dan Mann-Whitney U (dua sampel independen, 20 seed per pengontrol), α = 0,05. Sebuah selisih hanya disebut signifikan bila KEDUA uji signifikan.\n")
    flags = []
    for sc, scd in C.SCENARIOS.items():
        L.append(f"## {sc}: {scd['name']}\n")
        for m, (label, unit) in C.METRICS.items():
            sub = summ[(summ.scenario == sc) & (summ.metric == m)]
            if sub.empty:
                continue
            lower = LOWER_BETTER[m]
            bv = sub["mean"].min() if lower else sub["mean"].max()
            best_codes = " = ".join(sub[np.isclose(sub["mean"], bv, rtol=1e-9, atol=1e-12)]["controller"])
            parts = ", ".join(f"{r.controller} {fmt(r['mean'])} ± {fmt(r['sd'])}" for _, r in sub.iterrows())
            L.append(f"- **{label}** ({unit}): {parts}. Terbaik (nilai rata-rata): **{best_codes}**.")
            for ctrl in ("B", "C"):
                r = sub[sub.controller == ctrl]
                if r.empty or "p_welch_vs_A" not in r.columns:
                    continue
                r = r.iloc[0]
                if pd.isna(r.get("p_welch_vs_A")):
                    continue
                better = (r["pct_vs_A"] < 0) if lower else (r["pct_vs_A"] > 0)
                sig_w, sig_m = r["p_welch_vs_A"] < ALPHA, r["p_mwu_vs_A"] < ALPHA
                sig = sig_w and sig_m
                verdict = "lebih baik" if better else "lebih buruk"
                if sig:
                    sig_txt = "signifikan (kedua uji)"
                elif sig_w or sig_m:
                    sig_txt = "BELUM KONKLUSIF (hanya satu uji yang signifikan; jangan diklaim signifikan)"
                else:
                    sig_txt = "TIDAK signifikan"
                L.append(f"  - {ctrl} vs A: {fmt(r['pct_vs_A'], 1)}% ({verdict}); Welch p = {fmt(r['p_welch_vs_A'], 4)}, "
                         f"MWU p = {fmt(r['p_mwu_vs_A'], 4)} → {sig_txt}.")
                if ctrl == "C" and not pd.isna(r.get("p_welch_vs_B", float("nan"))):
                    if r.get("identik_vs_B"):
                        L.append("  - C vs B: identik pada seluruh seed.")
                    else:
                        L.append(f"  - C vs B: {fmt(r['pct_vs_B'], 1)}%; Welch p = {fmt(r['p_welch_vs_B'], 4)}, "
                                 f"MWU p = {fmt(r['p_mwu_vs_B'], 4)} → "
                                 f"{'signifikan' if (r['p_welch_vs_B'] < ALPHA and r['p_mwu_vs_B'] < ALPHA) else 'TIDAK signifikan'}.")
                if (not better) and sig:
                    flags.append(f"{sc} {label}: {ctrl} signifikan LEBIH BURUK dari Fixed-Time ({fmt(r['pct_vs_A'],1)}%)")
        L.append("")

    # Cek B vs C identik, serta kendaraan belum selesai, serta fail-safe
    L.append("## Catatan kualitas data\n")
    for sc in C.SCENARIOS:
        b = df[(df.scenario == sc) & (df.controller == "B")].sort_values("seed")
        c = df[(df.scenario == sc) & (df.controller == "C")].sort_values("seed")
        if len(b) and len(b) == len(c) and np.allclose(b["awt"].values, c["awt"].values, equal_nan=True):
            L.append(f"- {sc}: hasil B dan C **identik** pada seluruh seed. Artinya perbedaan ambang V_th tidak mengubah "
                     "keputusan pada skenario ini (ambang sama di jam normal, atau tidak ada lonjakan spike yang melewati "
                     "ambang) dan prediksi GBM-SNN tidak dipakai di SUMO. Tulis apa adanya di paper.")
    unf = df[df.n_unfinished > 0].groupby(["scenario", "controller"]).n_unfinished.agg(["count", "sum"])
    if len(unf):
        L.append("- Kendaraan belum selesai saat batas drain tercapai (ATT bias rendah, perlu dicatat):")
        for (sc, ctrl), r in unf.iterrows():
            L.append(f"  - {sc}/{ctrl}: {int(r['sum'])} kendaraan pada {int(r['count'])} run.")
    else:
        L.append("- Semua kendaraan jendela evaluasi sempat menyelesaikan perjalanan (n_unfinished = 0).")
    fs = df[df.scenario == "S4"].groupby("controller").failsafe_share.mean()
    if len(fs):
        L.append("- S4, porsi keputusan fail-safe: " + ", ".join(f"{k}: {fmt(v*100,1)}%" for k, v in fs.items()) + ".")
    mx = df.groupby(["scenario", "controller"]).wait_max.mean().unstack()
    L.append("\n## Waktu tunggu maksimum rata-rata (indikator starvation), detik\n")
    try:
        L.append(mx.round(1).to_markdown())
    except Exception:  # paket 'tabulate' tidak terpasang
        L.append(mx.round(1).to_string())
    gs = df.groupby(["scenario", "controller"])[[f"green_share_{a}" for a in C.ARMS]].mean().round(3)
    L.append("\n## Porsi waktu hijau per lengan (U, S, T, B)\n")
    L.append(gs.to_string())
    if flags:
        L.append("\n## ⚠ Temuan yang merugikan pengontrol adaptif (WAJIB dilaporkan, IV.H.5.d)\n")
        L += [f"- {f}" for f in flags]
    (out / "ringkasan_otomatis.md").write_text("\n".join(L), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="results")
    a = ap.parse_args()
    inp = Path(a.inp)
    df = pd.read_csv(inp / "raw.csv")
    fake = bool((df["backend"] == "fake").any())
    out = inp / "analisis"
    out.mkdir(exist_ok=True)
    summ = summarize(df)
    summ.to_csv(out / "ringkasan_statistik.csv", index=False)
    make_tables(df, summ, out)
    make_figures(df, summ, out, fake)
    make_auto_summary(df, summ, out, fake)
    print(f"[OK] analisis ditulis ke {out}")
    for f in sorted(out.iterdir()):
        print("  -", f.name)


if __name__ == "__main__":
    main()
