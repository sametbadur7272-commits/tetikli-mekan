# -*- coding: utf-8 -*-
"""3B Arazi Yüzeyi ve Akış Hacmi Görselleştirme (havza_3b.py)."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import rasterio

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def run_havza_3b(args: argparse.Namespace) -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})
    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi")

    with rasterio.open(dem_path) as src:
        z = src.read(1).astype(float)
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
        tr = src.transform
        rows, cols = z.shape
        xs = tr.c + np.arange(cols) * tr.a
        ys = tr.f + np.arange(rows) * tr.e
        X, Y = np.meshgrid(xs, ys)

    # Hücre merkezlerini 3B yüzeye yerleştir
    cx = cells.geometry.centroid.x.values
    cy = cells.geometry.centroid.y.values
    cz = cells["ort_yukseklik_m"].astype(float).values + 2.0
    c_val = cells["toplam_hacim_m3"].astype(float).values

    fig = plt.figure(figsize=(10.0, 7.5), dpi=180)
    ax = fig.add_subplot(111, projection="3d")
    ax.plot_surface(X, Y, np.nan_to_num(z, nan=float(np.nanmin(z))), cmap="terrain", alpha=0.65, linewidth=0, antialiased=True)
    sc = ax.scatter(cx, cy, cz, c=c_val, cmap="YlGnBu", s=45, edgecolor="black", linewidth=0.5, depthshade=False)
    fig.colorbar(sc, ax=ax, shrink=0.55, pad=0.08, label="Toplam Akış Hacmi (m³)")

    ax.view_init(elev=35, azim=-55)
    ax.set_title("3B Arazi Modeli ve Hücre Akış Hacimleri", fontsize=12, fontweight="bold")
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    ax.set_zlabel("Yükselti (m)")
    plt.tight_layout()
    png_out = os.path.join(cikti, "havza_3b.png")
    fig.savefig(png_out, dpi=180)
    plt.close(fig)

    log_varsayimlar(
        "havza_3b.py",
        [f"3B DEM ve hücre akış görseli üretildi: {os.path.basename(png_out)}."],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return png_out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="3B Havza ve Akış Görselleştirici (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--dem", default=None)
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_havza_3b(build_parser().parse_args())
