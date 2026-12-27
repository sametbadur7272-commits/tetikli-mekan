# -*- coding: utf-8 -*-
"""Mimari Kalitede Genel Vaziyet Planı Çizim Aracı (cizim/vaziyet_ciz.py).

Binalar açık gri dolgu + ince kontur, yollar beyaz dolgu + gri kenar, ağaçlar küçük daire,
kot noktaları varsayılan kapalı (--kot-goster ile açılır); etiketlerde beyaz hale ve Türkçe sembol adları.
"""

from __future__ import annotations

import argparse
import os
import sys

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
from matplotlib import patheffects
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Patch, Rectangle
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from cizim._svg_helper import draw_kitaplik_svg
from ortak import load_config, resolve_path
from pafta_grafikleri_uret import _load_fonts

TR_SYM = {"sensor": "sensör", "vana": "vana", "pano": "pano"}


def run_vaziyet_ciz(args: argparse.Namespace) -> str:
    _load_fonts(ROOT)
    stil = load_config(resolve_path(ROOT, args.stil))
    tipler = stil.get("tipler", {})
    os.makedirs(os.path.dirname(os.path.abspath(args.cikti)), exist_ok=True)

    gdf = gpd.read_file(resolve_path(ROOT, args.tasarim))
    if len(gdf) == 0:
        raise ValueError("tasarim.gpkg boş.")

    if args.altlik_sinir and os.path.exists(resolve_path(ROOT, args.altlik_sinir)):
        sg = gpd.read_file(resolve_path(ROOT, args.altlik_sinir))
        if sg.crs != gdf.crs:
            sg = sg.to_crs(gdf.crs)
        if args.altlik_filtre:
            sg = sg[sg["name"].astype(str).str.contains(args.altlik_filtre, case=False, na=False)]
        bx0, by0, bx1, by1 = sg.total_bounds if len(sg) > 0 else gdf.total_bounds
    else:
        sg = None
        bx0, by0, bx1, by1 = gdf.total_bounds

    pad = max(bx1 - bx0, by1 - by0, 40.0) * 0.25
    final_df = pd.read_csv(resolve_path(ROOT, args.final_tablo)) if (args.final_tablo and os.path.exists(resolve_path(ROOT, args.final_tablo))) else pd.DataFrame()

    fig, ax = plt.subplots(figsize=(11.69, 8.27))
    fig.subplots_adjust(left=0.02, right=0.77, top=0.91, bottom=0.05)
    ax.set_xlim(bx0 - pad, bx1 + pad)
    ax.set_ylim(by0 - pad, by1 + pad)
    ax.set_aspect("equal")
    ax.axis("off")

    # Altlık: Binalar açık gri dolgu + ince kontur; Yollar beyaz dolgu + gri kenar
    if args.binalar and os.path.exists(resolve_path(ROOT, args.binalar)):
        bg = gpd.read_file(resolve_path(ROOT, args.binalar))
        if bg.crs != gdf.crs:
            bg = bg.to_crs(gdf.crs)
        sub_b = bg.cx[bx0 - pad:bx1 + pad, by0 - pad:by1 + pad]
        if len(sub_b) > 0:
            sub_b.plot(ax=ax, facecolor="#e5e7eb", edgecolor="#9ca3af", linewidth=0.5, zorder=1, gid="altlik_binalar")
    if args.yollar and os.path.exists(resolve_path(ROOT, args.yollar)):
        yg = gpd.read_file(resolve_path(ROOT, args.yollar))
        if yg.crs != gdf.crs:
            yg = yg.to_crs(gdf.crs)
        sub_y = yg.cx[bx0 - pad:bx1 + pad, by0 - pad:by1 + pad]
        if len(sub_y) > 0:
            sub_y.plot(ax=ax, color="#9ca3af", linewidth=3.8, zorder=2, gid="altlik_yollar")
            sub_y.plot(ax=ax, color="#ffffff", linewidth=2.4, zorder=2.5, gid="altlik_yollar")
    if sg is not None and len(sg) > 0:
        sg.boundary.plot(ax=ax, color="#475569", linewidth=1.2, linestyle="-", zorder=3, gid="altlik_sinir")

    halo = [patheffects.withStroke(linewidth=3.2, foreground="white")]
    legend_handles = []
    seen_types = set()
    placed_lbls = []
    kitap_dir = os.path.join(ROOT, "kitaplik")

    poly_no = 0
    for idx, r in gdf.iterrows():
        geom = r.geometry
        if geom is None or geom.is_empty:
            continue
        tip = str(r.get("tip") or "su_meydani")
        st = tipler.get(tip, tipler.get("su_meydani", {}))
        if geom.geom_type in ("Polygon", "MultiPolygon"):
            poly_no += 1
            gpd.GeoSeries([geom]).plot(
                ax=ax, facecolor=st.get("dolgu", "#bae6fd"), edgecolor=st.get("kenar", "#0369a1"),
                linewidth=float(st.get("kalinlik", 1.7)), hatch=st.get("hatch", ""), alpha=0.88, zorder=5, gid="tasarim_ogeleri",
            )
            if tip not in seen_types:
                seen_types.add(tip)
                legend_handles.append(Patch(facecolor=st.get("dolgu", "#bae6fd"), edgecolor=st.get("kenar", "#0369a1"), hatch=st.get("hatch", ""), label=st.get("etiket", tip)))

            c = geom.centroid
            lx, ly = c.x, c.y
            for px, py in placed_lbls:
                if abs(lx - px) < pad * 0.45 and abs(ly - py) < pad * 0.22:
                    ly += pad * 0.25
            placed_lbls.append((lx, ly))

            r_circ = max((bx1 - bx0) * 0.022, 3.0)
            ax.add_patch(Circle((lx, ly), r_circ, facecolor="#111111", edgecolor="white", lw=1.0, zorder=11, gid="etiketler"))
            ax.text(lx, ly, str(poly_no), color="white", fontsize=8.5, fontweight="bold", ha="center", va="center", zorder=12, gid="etiketler")

            m3_txt = ""
            if len(final_df) > 0:
                m = final_df[final_df["no"].astype(str) == str(poly_no)]
                if len(m) > 0:
                    m3_txt = f" {m.iloc[0]['tutulan_m3']} m³"
            ax.text(lx + r_circ * 1.4, ly, f"{st.get('etiket', tip)}{m3_txt}", fontsize=9.0, fontweight="bold", color="#111111", va="center", ha="left", path_effects=halo, zorder=12, gid="etiketler")
        elif geom.geom_type in ("LineString", "MultiLineString"):
            gpd.GeoSeries([geom]).plot(ax=ax, color=st.get("kenar", "#1d4ed8"), linewidth=2.0, linestyle="--", zorder=6, gid="tasarim_hatlar")
        elif geom.geom_type == "Point":
            sym = str(r.get("sembol") or "sensor")
            lbl_tr = TR_SYM.get(sym, sym)
            draw_kitaplik_svg(ax, os.path.join(kitap_dir, f"{sym}.svg"), geom.x, geom.y - 3, 6.0, 6.0, color="#b91c1c", gid="semboller")
            ax.text(geom.x + 4, geom.y, lbl_tr, fontsize=8.0, fontweight="bold", color="#b91c1c", va="center", path_effects=halo, zorder=12, gid="etiketler")

    cx, cy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
    ax.plot([bx0 - pad * 0.5, bx1 + pad * 0.5], [cy, cy], color="#991b1b", ls="-.", lw=1.2, zorder=8, gid="kesit_hatlari")
    ax.text(bx0 - pad * 0.5, cy, "A", fontsize=9, fontweight="bold", color="#991b1b", bbox=dict(boxstyle="circle", fc="white", ec="#991b1b"), zorder=12, gid="kesit_hatlari")
    ax.text(bx1 + pad * 0.5, cy, "A'", fontsize=9, fontweight="bold", color="#991b1b", bbox=dict(boxstyle="circle", fc="white", ec="#991b1b"), zorder=12, gid="kesit_hatlari")
    ax.plot([cx, cx], [by0 - pad * 0.5, by1 + pad * 0.5], color="#991b1b", ls="-.", lw=1.2, zorder=8, gid="kesit_hatlari")
    ax.text(cx, by0 - pad * 0.5, "B", fontsize=9, fontweight="bold", color="#991b1b", bbox=dict(boxstyle="circle", fc="white", ec="#991b1b"), zorder=12, gid="kesit_hatlari")
    ax.text(cx, by1 + pad * 0.5, "B'", fontsize=9, fontweight="bold", color="#991b1b", bbox=dict(boxstyle="circle", fc="white", ec="#991b1b"), zorder=12, gid="kesit_hatlari")

    ax.annotate("K", xy=(0.96, 0.96), xytext=(0.96, 0.88), xycoords="axes fraction", ha="center", fontweight="bold", arrowprops=dict(arrowstyle="-|>", lw=1.5), gid="olcek_kuzey")
    sx0, sy0 = bx0 - pad * 0.8, by0 - pad * 0.8
    bar_m = 50.0 if (bx1 - bx0) > 120.0 else 20.0
    ax.add_patch(Rectangle((sx0, sy0), bar_m / 2.0, (by1 - by0) * 0.015, fc="#111111", ec="#111111", gid="olcek_kuzey"))
    ax.add_patch(Rectangle((sx0 + bar_m / 2.0, sy0), bar_m / 2.0, (by1 - by0) * 0.015, fc="white", ec="#111111", gid="olcek_kuzey"))
    ax.text(sx0 + bar_m / 2.0, sy0 + (by1 - by0) * 0.025, f"{int(bar_m)} m", fontsize=8.5, ha="center", path_effects=halo, gid="olcek_kuzey")

    if legend_handles:
        fig.legend(handles=legend_handles, loc="upper left", bbox_to_anchor=(0.79, 0.88), fontsize=9.5, title="Lejant", title_fontsize=10.5)
    fig.suptitle(args.baslik, fontsize=14, fontweight="bold", x=0.02, ha="left", y=0.96)

    out_base = os.path.abspath(args.cikti)
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.png", dpi=300)
    plt.close(fig)
    print(f"VAZIYET_OK: {out_base}.png")
    return f"{out_base}.png"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Mimari Vaziyet Planı Çizim Aracı")
    p.add_argument("--tasarim", required=True)
    p.add_argument("--final-tablo", default=None)
    p.add_argument("--altlik-sinir", default=None)
    p.add_argument("--altlik-filtre", default=None)
    p.add_argument("--binalar", default=None)
    p.add_argument("--yollar", default=None)
    p.add_argument("--kot-goster", action="store_true")
    p.add_argument("--stil", default="cizim/stil.yaml")
    p.add_argument("--baslik", default="Vaziyet Planı")
    p.add_argument("--cikti", required=True)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    run_vaziyet_ciz(build_parser().parse_args())
