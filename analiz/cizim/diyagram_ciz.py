# -*- coding: utf-8 -*-
"""Mimari Kalitede Genel Diyagram Çizim Aracı (cizim/diyagram_ciz.py).

Kutu yüksekliği içeriğe göre ayarlanır (boş alan bırakmaz), metin >= 20 pt,
kenardan kenara oklar, kutu içi kitaplık/ ikonu ve katmanlı SVG.
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from cizim._svg_helper import draw_kitaplik_svg
from ortak import load_config, resolve_path
from pafta_grafikleri_uret import _load_fonts


def _box_edge_pt(cx: float, cy: float, bw: float, bh: float, tx: float, ty: float) -> tuple[float, float]:
    dx, dy = tx - cx, ty - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy
    sx = (bw / 2.0) / abs(dx) if abs(dx) > 1e-6 else 1e9
    sy = (bh / 2.0) / abs(dy) if abs(dy) > 1e-6 else 1e9
    t = min(sx, sy)
    return cx + dx * t, cy + dy * t


def run_diyagram_ciz(args: argparse.Namespace) -> str:
    _load_fonts(ROOT)
    _ = load_config(resolve_path(ROOT, args.stil))
    spec = load_config(resolve_path(ROOT, args.yaml))
    os.makedirs(os.path.dirname(os.path.abspath(args.cikti)), exist_ok=True)
    kitap_dir = os.path.join(ROOT, "kitaplik")

    duzen = str(spec.get("duzen", "yatay_zincir"))
    kutular = spec.get("kutular", [])
    n = max(len(kutular), 1)

    # İçeriğe göre kompakt kutu yüksekliği
    max_lines = max([str(k.get("metin", "")).count("\n") + 2 for k in kutular] + [2])
    bh = max(1.6, 0.75 + 0.55 * max_lines)
    fig_h = max(4.6, bh + 2.2) if duzen != "dikey_akis" else max(7.0, n * 1.8)

    fig, ax = plt.subplots(figsize=(15.0, fig_h))
    fig.subplots_adjust(left=0.02, right=0.98, top=0.86, bottom=0.04)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 5.0)
    ax.axis("off")

    coords = []
    default_cols = ["#1e3a5f", "#0f766e", "#2563eb"]
    if duzen == "tetik_3_sutun":
        default_cols = ["#eab308", "#ea580c", "#b91c1c"]
        bw = 2.75
        bh = min(3.4, max(2.2, 1.0 + 0.55 * max_lines))
        for i in range(n):
            coords.append((1.7 + i * (6.6 / max(n - 1, 1)), 2.5))
    elif duzen == "dikey_akis":
        bw, bh = 3.8, 1.0
        for i in range(n):
            coords.append((5.0, 4.2 - i * (3.4 / max(n - 1, 1))))
    elif duzen == "dongu":
        bw, bh = 2.3, 1.5
        for i in range(n):
            ang = math.pi / 2.0 - i * (2.0 * math.pi / n)
            coords.append((5.0 + 3.0 * math.cos(ang), 2.5 + 1.5 * math.sin(ang)))
    else:
        bw = 2.3
        for i in range(n):
            coords.append((1.5 + i * (7.0 / max(n - 1, 1)), 2.5))

    for i in range(n):
        if i < n - 1 or duzen == "dongu":
            cx, cy = coords[i]
            nx, ny = coords[(i + 1) % n]
            p_start = _box_edge_pt(cx, cy, bw + 0.14, bh + 0.14, nx, ny)
            p_end = _box_edge_pt(nx, ny, bw + 0.14, bh + 0.14, cx, cy)
            ax.annotate("", xy=p_end, xytext=p_start, arrowprops=dict(arrowstyle="-|>", lw=2.4, color="#1f2937"), zorder=3, gid="oklar")

    for i, (cx, cy) in enumerate(coords):
        k = kutular[i]
        renk = str(k.get("renk") or default_cols[i % len(default_cols)])
        ax.add_patch(FancyBboxPatch((cx - bw / 2, cy - bh / 2), bw, bh, boxstyle="round,pad=0.08", facecolor=renk, edgecolor="#111111", lw=1.5, zorder=5, gid="kutular"))
        ikon = str(k.get("ikon") or "")
        text_y = cy - 0.35 if ikon else cy
        if ikon:
            draw_kitaplik_svg(ax, os.path.join(kitap_dir, f"{ikon}.svg"), cx, cy + bh * 0.10, 0.55, 0.55, color="#111111" if renk.lower() in ("#eab308", "#facc15") else "white", lw=1.4, zorder=8, gid="ikonlar")
        txt_col = "#111111" if renk.lower() in ("#eab308", "#facc15") else "white"
        ax.text(cx, text_y, f"{k.get('baslik', '')}\n{k.get('metin', '')}", ha="center", va="center", color=txt_col, fontsize=20, fontweight="bold", zorder=9, gid="etiketler")

    ax.set_title(spec.get("baslik", "Diyagram"), fontsize=22, fontweight="bold")
    out_base = os.path.abspath(args.cikti)
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.png", dpi=300)
    plt.close(fig)
    print(f"DIYAGRAM_OK: {out_base}.png")
    return f"{out_base}.png"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Mimari Diyagram Çizim Aracı")
    p.add_argument("--yaml", required=True)
    p.add_argument("--stil", default="cizim/stil.yaml")
    p.add_argument("--cikti", required=True)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    run_diyagram_ciz(build_parser().parse_args())
