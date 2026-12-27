# -*- coding: utf-8 -*-
"""İki Katmanlı Uyarı Süresi: Tahmin Katmanı (MGM, saat) ve Sensör Katmanı (akış süresi, dk)."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _sample_elev(pts_coords: list[tuple[float, float]], dem_path: str) -> np.ndarray:
    if not dem_path or not os.path.exists(dem_path):
        return np.zeros(len(pts_coords))
    with rasterio.open(dem_path) as src:
        return np.array([float(v[0]) for v in src.sample(pts_coords)], dtype=float)


def run_uyari_suresi(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    us_cfg = cfg.get("uyari_suresi", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    sensor_gpkg = resolve_path(base_dir, args.sensorler or os.path.join(cikti, "sensor_yerlesimi.gpkg"))
    giris_gpkg = resolve_path(base_dir, args.havza_giris or os.path.join(cikti, "havza_giris_noktalari.gpkg"))

    mgm_saat = float(args.mgm_uyari_saat if args.mgm_uyari_saat is not None else us_cfg.get("mgm_uyari_suresi_saat", 6.0))
    k_vel = float(us_cfg.get("yuzey_akisi_k_m_s", 6.196))
    min_s = float(us_cfg.get("min_egim", 0.002))

    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi")
    cikislar = cells[cells["cikis_noktasi"] == 1]
    if len(cikislar) == 0:
        cikislar = cells.nsmallest(1, "ort_yukseklik_m")
    cikis_union = cikislar.geometry.centroid.union_all()
    cikis_min_elev = float(cikislar["ort_yukseklik_m"].min())

    pts_list = []
    if os.path.exists(sensor_gpkg):
        sg = gpd.read_file(sensor_gpkg, layer="secilen_sensorler")
        for idx, r in sg.iterrows():
            pts_list.append({"nokta_id": str(r.get("dugum_id", f"S_{idx+1}")), "tur": "secilen_sensor", "geometry": r.geometry})
    if os.path.exists(giris_gpkg):
        gg = gpd.read_file(giris_gpkg)
        for idx, r in gg.iterrows():
            pts_list.append({"nokta_id": str(r.get("dugum_id", f"HG_{idx+1}")), "tur": "havza_girisi", "geometry": r.geometry})

    if not pts_list:
        for idx, r in cells.nlargest(3, "ort_yukseklik_m").iterrows():
            pts_list.append({"nokta_id": str(r["h3_id"]), "tur": "memba_hucre", "geometry": r.geometry.centroid})

    pts_gdf = gpd.GeoDataFrame(pts_list, crs=cells.crs)
    elevs = _sample_elev([(g.x, g.y) for g in pts_gdf.geometry], dem_path)
    dists = pts_gdf.geometry.distance(cikis_union).values.astype(float)
    slopes = np.maximum((elevs - cikis_min_elev) / np.maximum(dists, 10.0), min_s)
    vels = k_vel * np.sqrt(slopes)
    sure_dk = (dists / np.maximum(vels, 0.1)) / 60.0

    pts_gdf["cikis_mesafe_m"] = np.round(dists, 1)
    pts_gdf["egim"] = np.round(slopes, 4)
    pts_gdf["akis_hizi_m_s"] = np.round(vels, 2)
    pts_gdf["sensor_uyari_suresi_dk"] = np.round(sure_dk, 1)
    pts_gdf["tahmin_katmani_mgm_saat"] = mgm_saat

    pts_gdf.to_file(os.path.join(cikti, "uyari_suresi.gpkg"), layer="uyari_suresi", driver="GPKG")
    df_out = pts_gdf.drop(columns=["geometry"])
    df_out.to_csv(os.path.join(cikti, "uyari_suresi.csv"), index=False, encoding="utf-8")

    # İki katmanlı özet uyarı tablosu
    sensor_sub = df_out[df_out["tur"] == "secilen_sensor"] if (df_out["tur"] == "secilen_sensor").any() else df_out
    katmanli = pd.DataFrame([
        {
            "uyari_katmani": "Tahmin Katmanı (MGM)",
            "birim": "saat",
            "min_sure": mgm_saat,
            "medyan_sure": mgm_saat,
            "maks_sure": mgm_saat,
            "kaynak": str(us_cfg.get("mgm_kaynak", "MGM erken uyarı varsayımı")),
        },
        {
            "uyari_katmani": "Sensör Katmanı (Akış Süresi)",
            "birim": "dakika",
            "min_sure": round(float(sensor_sub["sensor_uyari_suresi_dk"].min()), 1),
            "medyan_sure": round(float(sensor_sub["sensor_uyari_suresi_dk"].median()), 1),
            "maks_sure": round(float(sensor_sub["sensor_uyari_suresi_dk"].max()), 1),
            "kaynak": str(us_cfg.get("varsayim_notu", "TR-55 akış hızı")),
        },
    ])
    katmanli.to_csv(os.path.join(cikti, "uyari_suresi_katmanli.csv"), index=False, encoding="utf-8")

    fig, ax = plt.subplots(figsize=(8.8, 7.2), dpi=200)
    cells.plot(ax=ax, color="#f1f5f9", edgecolor="#94a3b8", linewidth=0.5)
    pts_gdf.plot(column="sensor_uyari_suresi_dk", cmap="viridis", legend=True, markersize=80, edgecolor="black",
                 legend_kwds={"label": "Sensör Uyarı Süresi (dakika)", "shrink": 0.7}, ax=ax, zorder=10)
    cikislar.geometry.centroid.plot(ax=ax, color="#dc2626", marker="X", markersize=90, zorder=12)
    ax.set_title(f"İki Katmanlı Uyarı: Tahmin {mgm_saat:.0f} sa (MGM) | Sensör {sure_dk.min():.1f}–{sure_dk.max():.1f} dk", fontsize=11, fontweight="bold")
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(cells.total_bounds))
    fig.text(0.01, 0.01, str(us_cfg.get("varsayim_notu", "TR-55 akış hızı")), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(os.path.join(cikti, "uyari_suresi.png"), dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "uyari_suresi.py",
        [
            f"Tahmin katmanı: MGM uyarısı = {mgm_saat:.1f} saat ({us_cfg.get('mgm_kaynak', 'varsayım')}).",
            f"Sensör katmanı: {us_cfg.get('varsayim_notu', '')} | Sensör akış süresi min/medyan/maks = {sensor_sub['sensor_uyari_suresi_dk'].min():.1f} / {sensor_sub['sensor_uyari_suresi_dk'].median():.1f} / {sensor_sub['sensor_uyari_suresi_dk'].max():.1f} dk.",
        ],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return df_out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="İki Katmanlı Uyarı Süresi Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--dem", default=None)
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--sensorler", default=None)
    p.add_argument("--havza-giris", default=None)
    p.add_argument("--mgm-uyari-saat", type=float, default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_uyari_suresi(build_parser().parse_args())
