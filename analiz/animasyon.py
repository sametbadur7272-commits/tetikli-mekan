# -*- coding: utf-8 -*-
"""D8 Akış Ağında Zaman Adımlı Yüzey Akışı Yayılım Animasyonu (GIF)."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation, PillowWriter

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def run_animasyon(args: argparse.Namespace) -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    genel = cfg.get("genel", {})
    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi").copy()

    n = len(cells)
    yerel = cells["yerel_hacim_m3"].astype(float).values
    downstream = cells["memba_yon_indeks"].astype(int).values
    elev = cells["ort_yukseklik_m"].astype(float).values

    # Yukarıdan aşağıya kademeli dalga adımları
    adimlar = max(int(args.adim_sayisi), 4)
    sirali = np.argsort(-elev, kind="mergesort")
    gruplar = np.array_split(sirali, adimlar)

    durumlar = []
    biriken = np.zeros(n, dtype=float)
    for g in gruplar:
        for i in g:
            biriken[i] += yerel[i]
            j = int(downstream[i])
            if 0 <= j < n:
                biriken[j] += biriken[i]
        durumlar.append(biriken.copy())

    vmax = max(float(np.max(durumlar[-1])), 1.0)
    fig, ax = plt.subplots(figsize=(7.5, 6.5), dpi=130)

    def update(frame_idx: int):
        ax.clear()
        cells["_anim_val"] = durumlar[frame_idx]
        cells.plot(column="_anim_val", cmap="YlGnBu", vmin=0, vmax=vmax, linewidth=0.6, edgecolor="#333333", ax=ax)
        ax.set_title(f"Yüzey Akışı Birikim Yayılımı – Adım {frame_idx + 1}/{adimlar}", fontsize=11, fontweight="bold")
        ax.set_xlabel("Doğu (m)")
        ax.set_ylabel("Kuzey (m)")

    anim = FuncAnimation(fig, update, frames=len(durumlar), interval=500, repeat=True)
    gif_out = os.path.join(cikti, "akis_animasyonu.gif")
    anim.save(gif_out, writer=PillowWriter(fps=2))
    plt.close(fig)

    log_varsayimlar(
        "animasyon.py",
        [f"{adimlar} zaman adımlı akış yayılım animasyonu üretildi: {os.path.basename(gif_out)}."],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return gif_out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Yüzey Akışı Yayılım Animasyonu (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--adim-sayisi", type=int, default=6)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_animasyon(build_parser().parse_args())
