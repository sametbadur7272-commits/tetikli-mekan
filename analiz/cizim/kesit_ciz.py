# -*- coding: utf-8 -*-
"""Mimari Kalitede Genel Kesit Çizim Aracı (cizim/kesit_ciz.py).

Her bölme için bos/kismi/dolu durumu, kuru günde boş kaset ızgarası,
otomatik tuval genişliği, 2 satırlı kılavuzlu etiketler ve dolgu tonlu ağaç silueti.
"""

from __future__ import annotations

import argparse
import os
import sys
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Rectangle
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from cizim._svg_helper import draw_kitaplik_svg
from ortak import load_config, resolve_path
from pafta_grafikleri_uret import _load_fonts


def _draw_one_section(ax, spec: dict, stil: dict, durum: str, kitap_dir: str) -> None:
    genislik_m = float(spec.get("genislik_m", 24.0))
    katmanlar = spec.get("katmanlar", [])
    su = spec.get("su_seviyeleri", {})
    siluetler = spec.get("siluetler", [])
    semboller = spec.get("semboller", [])

    # Etiket uzunluğuna göre tuval sağ boşluğunu otomatik büyüt
    max_lbl_len = max([len(str(k.get("ad", ""))) for k in katmanlar] + [12])
    right_pad = max(11.0, min(18.0, 7.5 + max_lbl_len * 0.28))

    ax.axis("off")
    ax.set_xlim(-4.5, genislik_m + right_pad)

    tot_kal = sum(float(k.get("kalinlik_m", 0.3)) for k in katmanlar)
    ax.add_patch(Rectangle((0, -tot_kal - 0.8), genislik_m, 0.8, facecolor="#f5f5f4", edgecolor="#78716c", hatch="..", lw=0.7, zorder=1, gid="zemin_alti_toprak"))

    y_cur = 0.0
    label_positions = []
    for i, k in enumerate(katmanlar):
        kal = float(k.get("kalinlik_m", 0.3))
        ad = str(k.get("ad", "Katman"))
        hatch = str(k.get("tarama", "oo"))
        col = str(k.get("renk", "#e2e8f0"))
        x0 = float(k.get("x_bas_m", 0.0))
        x1 = float(k.get("x_bit_m", genislik_m))
        bolme_durum = str(k.get("durum_kuru" if durum == "kuru" else "durum_saganak", k.get("durum", "bos"))).lower()

        ax.add_patch(Rectangle((x0, y_cur - kal), x1 - x0, kal, facecolor=col, edgecolor="#111111", hatch=hatch, lw=1.0, zorder=3, gid="katmanlar"))

        # Bölme içi su dolgusu (bos -> dolgu yok, kismi -> %50, dolu -> %95)
        if bolme_durum in ("kismi", "dolu"):
            oran_su = 0.50 if bolme_durum == "kismi" else 0.92
            ax.add_patch(Rectangle((x0, y_cur - kal), x1 - x0, kal * oran_su, facecolor="#3b82f6", alpha=0.34, edgecolor="#1d4ed8", lw=0.9, zorder=5, gid="su_dolgusu"))

        # Ok uçlu derinlik ölçü çizgisi
        mx = x1 + 0.6 + (i % 2) * 0.9
        ax.annotate("", xy=(mx, y_cur), xytext=(mx, y_cur - kal), arrowprops=dict(arrowstyle="<->", lw=0.9, color="#111111"), zorder=10, gid="olcu_cizgileri")
        ax.text(mx + 0.25, y_cur - kal / 2, f"{kal:.2f} m", fontsize=7.5, va="center", color="#111111", gid="olcu_cizgileri")

        # İki satıra sarılmış dış etiket + dikey çakışma kontrolü
        lbl_wrapped = textwrap.fill(f"{ad} ({kal:.2f} m)", width=24)
        ly = y_cur - kal * 0.5
        for py in label_positions:
            if abs(ly - py) < 0.55:
                ly = py - 0.60
        label_positions.append(ly)
        ax.annotate(
            lbl_wrapped,
            xy=((x0 + x1) * 0.5, y_cur - kal * 0.5),
            xytext=(genislik_m + 2.8, ly),
            fontsize=8.0, fontweight="bold", va="center", ha="left",
            arrowprops=dict(arrowstyle="->", lw=0.75, color="#475569"),
            zorder=14, gid="etiketler",
        )
        y_cur -= kal

    # Yüzey su seviyesi (kuru / sağanak) — notlar çizim dışında kılavuz çizgiyle
    su_kot = su.get("kuru_gun_m" if durum == "kuru" else "saganak_m", None)
    if su_kot is not None and float(su_kot) > 0.0:
        sk = float(su_kot)
        ax.add_patch(Rectangle((0, 0.0), genislik_m, sk, facecolor="#3b82f6", alpha=0.30, edgecolor="#1d4ed8", lw=1.4, zorder=6, gid="su_dolgusu"))
        ax.annotate(
            f"Sağanak su seviyesi ({sk:+.2f} m)",
            xy=(genislik_m, sk),
            xytext=(genislik_m + 2.8, sk + 0.85),
            fontsize=8.2, fontweight="bold", color="#1d4ed8", ha="left", va="center",
            arrowprops=dict(arrowstyle="->", lw=0.8, color="#1d4ed8"),
            zorder=15, gid="etiketler",
        )
    elif durum == "kuru":
        ax.annotate(
            "Kuru gün: alt bölme BOŞ\n(yalnızca kaset ızgarası)",
            xy=(genislik_m, -1.0),
            xytext=(genislik_m + 2.8, 0.65),
            fontsize=8.0, color="#475569", ha="left", va="center",
            arrowprops=dict(arrowstyle="->", lw=0.8, color="#64748b"),
            zorder=15, gid="etiketler",
        )

    # Kitaplık SVG siluetleri (ağaç dolgu tonlu)
    for s in siluetler:
        sx = float(s.get("x_m", 5.0))
        tur = str(s.get("tur", "insan_yetiskin"))
        h_m = 4.2 if "agac" in tur else (1.25 if "cocuk" in tur else 1.72)
        w_m = 3.2 if "agac" in tur else 1.1
        if "agac" in tur:
            ax.add_patch(Circle((sx, 2.75), 1.35, facecolor="#bbf7d0", edgecolor="none", alpha=0.55, zorder=9, gid="siluetler"))
        draw_kitaplik_svg(ax, os.path.join(kitap_dir, f"{tur}.svg"), sx, 0.0, w_m, h_m, color="#15803d" if "agac" in tur else "#111111", zorder=11, gid="siluetler")

    for sm in semboller:
        sx = float(sm.get("x_m", 2.0))
        sy = float(sm.get("y_m", -0.5))
        ad_sym = str(sm.get("ad", "vana"))
        lbl_tr = {"sensor": "sensör", "vana": "vana", "pano": "pano"}.get(ad_sym, ad_sym)
        draw_kitaplik_svg(ax, os.path.join(kitap_dir, f"{ad_sym}.svg"), sx, sy, 0.85, 0.85, color="#b91c1c", gid="semboller")
        # Sembol etiketi çizimin altına kılavuz çizgiyle (figür ve taramaya binmez)
        ax.annotate(
            lbl_tr,
            xy=(sx, sy),
            xytext=(sx, -tot_kal - 1.25),
            fontsize=8.0, ha="center", va="top", color="#b91c1c", fontweight="bold",
            arrowprops=dict(arrowstyle="->", lw=0.75, color="#b91c1c"),
            zorder=15, gid="etiketler",
        )

    z_min, z_max = y_cur - 0.8, 4.6
    ax.set_ylim(z_min - 1.0, z_max + 0.4)
    ax.plot([-1.2, -1.2], [z_min, 2.0], color="#111111", lw=1.2, gid="kot_cetveli")
    for zv in np.arange(np.ceil(z_min), 2.1, 1.0):
        lbl = "±0,00 m" if abs(zv) < 1e-6 else f"{zv:+.2f} m".replace(".", ",")
        ax.plot([-1.6, -0.8], [zv, zv], color="#111111", lw=0.9, gid="kot_cetveli")
        ax.text(-1.8, zv, lbl, fontsize=7.5, ha="right", va="center", fontweight="bold" if abs(zv) < 1e-6 else "normal", gid="kot_cetveli")

    ax.text(0.0, z_max, f"{spec.get('baslik', 'Kesit')} — {'Kuru Gün' if durum == 'kuru' else 'Sağanak Durumu'}", fontsize=11.5, fontweight="bold", gid="baslik")


def run_kesit_ciz(args: argparse.Namespace) -> str:
    _load_fonts(ROOT)
    stil = load_config(resolve_path(ROOT, args.stil))
    spec = load_config(resolve_path(ROOT, args.yaml))
    os.makedirs(os.path.dirname(os.path.abspath(args.cikti)), exist_ok=True)
    kitap_dir = os.path.join(ROOT, "kitaplik")

    durumlar = spec.get("durumlar", ["kuru", "saganak"])
    fig, axes = plt.subplots(len(durumlar), 1, figsize=(13.5, 4.4 * len(durumlar)))
    if len(durumlar) == 1:
        axes = [axes]
    fig.subplots_adjust(left=0.04, right=0.98, top=0.94, bottom=0.04, hspace=0.18)

    for ax, d in zip(axes, durumlar):
        _draw_one_section(ax, spec, stil, str(d), kitap_dir)

    out_base = os.path.abspath(args.cikti)
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.png", dpi=300)
    plt.close(fig)
    print(f"KESIT_OK: {out_base}.png")
    return f"{out_base}.png"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Mimari Kesit Çizim Aracı")
    p.add_argument("--yaml", required=True)
    p.add_argument("--stil", default="cizim/stil.yaml")
    p.add_argument("--cikti", required=True)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    run_kesit_ciz(build_parser().parse_args())
