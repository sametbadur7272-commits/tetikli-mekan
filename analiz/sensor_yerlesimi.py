# -*- coding: utf-8 -*-
"""Betik 3: Akış Eşiğini Aşan Yol Düğümlerinde Açgözlü Maksimum Kapsama ile Sensör Yerleşimi."""

from __future__ import annotations

import argparse
import os
from typing import List, Set, Tuple

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from shapely.geometry import Point

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _extract_road_nodes(yollar: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Yol çizgilerinin başlangıç/bitiş ve kırılma düğümlerinden tekil aday noktaları çıkarır."""
    pts: Dict[Tuple[float, float], Point] = {}
    for geom in yollar.geometry:
        if geom is None or geom.is_empty:
            continue
        geoms = list(geom.geoms) if geom.geom_type == "MultiLineString" else [geom]
        for g in geoms:
            coords = list(g.coords)
            if not coords:
                continue
            for x, y in (coords[0], coords[-1]):
                key = (round(float(x), 1), round(float(y), 1))
                if key not in pts:
                    pts[key] = Point(x, y)
    return gpd.GeoDataFrame(
        [{"dugum_id": f"D_{i:04d}", "geometry": pt} for i, pt in enumerate(pts.values())],
        crs=yollar.crs,
    )


def _sample_raster(points: gpd.GeoDataFrame, tif_path: str) -> np.ndarray:
    vals = np.zeros(len(points), dtype=float)
    if not tif_path or not os.path.exists(tif_path):
        return vals
    with rasterio.open(tif_path) as src:
        pts_r = points.to_crs(src.crs) if points.crs != src.crs else points
        coords = [(g.x, g.y) for g in pts_r.geometry]
        sampled = list(src.sample(coords))
        nodata = src.nodata
        for i, v in enumerate(sampled):
            val = float(v[0])
            if nodata is not None and val == nodata:
                val = 0.0
            vals[i] = val if np.isfinite(val) else 0.0
    return vals


def run_sensor_yerlesimi(args: argparse.Namespace) -> gpd.GeoDataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b3 = cfg.get("betik3_sensor_yerlesimi", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)

    hucreler_path = resolve_path(base_dir, args.hucreler or vy["hucreler_gpkg"])
    hucreler_layer = args.hucreler_katman or vy.get("hucreler_katman", "aday_69")
    yollar_path = resolve_path(base_dir, args.yollar or vy.get("yollar_gpkg", ""))
    yollar_layer = vy.get("yollar_katman", "yollar")
    akis_path = resolve_path(base_dir, args.akis or vy.get("akis_tif", ""))
    puan_path = resolve_path(base_dir, args.puanlama or vy.get("puanlama_csv", ""))
    nufus_path = resolve_path(base_dir, args.nufus or vy.get("nufus_csv", ""))

    akis_esigi = float(args.akis_esigi if args.akis_esigi is not None else b3.get("akis_esigi", 500.0))
    k_sensor = int(args.sensor_sayisi if args.sensor_sayisi is not None else b3.get("sensor_sayisi_k", 5))
    yaricap_m = float(args.yaricap_m if args.yaricap_m is not None else b3.get("kapsama_yaricapi_m", 150.0))

    cells = gpd.read_file(hucreler_path, layer=hucreler_layer).copy()
    if "h3_id" not in cells.columns:
        cells["h3_id"] = [f"H_{i:04d}" for i in range(len(cells))]

    # Tehlike puanı ve nüfus ağırlığı
    if puan_path and os.path.exists(puan_path):
        pdf = pd.read_csv(puan_path)
        if "sel_tehlike_puan" in pdf.columns and "h3_id" in pdf.columns:
            cells = cells.merge(pdf[["h3_id", "sel_tehlike_puan"]], on="h3_id", how="left")
    if "sel_tehlike_puan" not in cells.columns:
        cells["sel_tehlike_puan"] = cells["R_top_h100_pct"] if "R_top_h100_pct" in cells.columns else 0.5
    cells["sel_tehlike_puan"] = cells["sel_tehlike_puan"].fillna(0.5).astype(float)

    if nufus_path and os.path.exists(nufus_path):
        ndf = pd.read_csv(nufus_path)
        if "nufus_tahmini" in ndf.columns and "h3_id" in ndf.columns:
            cells = cells.merge(ndf[["h3_id", "nufus_tahmini"]], on="h3_id", how="left")
    if "nufus_tahmini" not in cells.columns:
        cells["nufus_tahmini"] = 100.0
    cells["nufus_tahmini"] = cells["nufus_tahmini"].fillna(0.0).astype(float)

    cells["agirlik"] = np.maximum(0.01, cells["sel_tehlike_puan"].values * np.maximum(cells["nufus_tahmini"].values, 1.0))

    # Yol düğümlerini çıkar ve çalışma alanı içinde filtrele
    yollar = gpd.read_file(yollar_path, layer=yollar_layer)
    if yollar.crs != cells.crs:
        yollar = yollar.to_crs(cells.crs)
    alan_tampon = cells.geometry.union_all().buffer(50.0)
    yollar_ic = yollar[yollar.geometry.intersects(alan_tampon)].copy()
    dugumler = _extract_road_nodes(yollar_ic)
    dugumler = dugumler[dugumler.geometry.within(alan_tampon)].reset_index(drop=True)
    dugumler["akis_birikimi"] = _sample_raster(dugumler, akis_path)
    dugumler["tur"] = "yol_dugumu"

    adaylar = dugumler[dugumler["akis_birikimi"] >= akis_esigi].copy().reset_index(drop=True)
    if len(adaylar) == 0:
        adaylar = dugumler.nlargest(min(10, len(dugumler)), "akis_birikimi").copy().reset_index(drop=True)

    # Dış havzadan 69 hücreye giriş noktaları (tur = havza_girisi)
    zorunlu_idx: List[int] = []
    havza_giris_path = resolve_path(base_dir, args.havza_giris or os.path.join(cikti_dizini, "havza_giris_noktalari.gpkg"))
    if havza_giris_path and os.path.exists(havza_giris_path):
        hg = gpd.read_file(havza_giris_path)
        if hg.crs != cells.crs:
            hg = hg.to_crs(cells.crs)
        hg["tur"] = "havza_girisi"
        cols_keep = [c for c in ["dugum_id", "tur", "akis_birikimi", "geometry"] if c in hg.columns]
        start_hg = len(adaylar)
        adaylar = gpd.GeoDataFrame(pd.concat([adaylar, hg[cols_keep]], ignore_index=True), crs=cells.crs)
        if args.zorunlu_havza_girisi:
            zorunlu_idx.extend(range(start_hg, len(adaylar)))

    # Opsiyonel zorunlu noktalar
    if args.zorunlu_noktalar:
        zp = resolve_path(base_dir, args.zorunlu_noktalar)
        if os.path.exists(zp):
            zgdf = gpd.read_file(zp)
            if zgdf.crs != cells.crs:
                zgdf = zgdf.to_crs(cells.crs)
            for idx, zrow in zgdf.iterrows():
                pt = zrow.geometry.centroid if zrow.geometry.geom_type != "Point" else zrow.geometry
                adaylar = pd.concat([
                    adaylar,
                    gpd.GeoDataFrame([{"dugum_id": f"Z_{idx:03d}", "tur": "zorunlu", "akis_birikimi": akis_esigi, "geometry": pt}], crs=cells.crs),
                ], ignore_index=True)
                zorunlu_idx.append(len(adaylar) - 1)
            adaylar = gpd.GeoDataFrame(adaylar, crs=cells.crs)

    # Her aday düğümün kapsadığı hücreler
    cell_geoms = list(cells.geometry)
    kapsama_kumeleri: List[Set[int]] = []
    for pt in adaylar.geometry:
        buf = pt.buffer(yaricap_m)
        cov = {ci for ci, cg in enumerate(cell_geoms) if buf.intersects(cg)}
        kapsama_kumeleri.append(cov)

    # Açgözlü maksimum kapsama
    secilen: List[int] = []
    kapsanan_hucreler: Set[int] = set()
    weights = cells["agirlik"].values

    for zi in zorunlu_idx:
        if len(secilen) < k_sensor:
            secilen.append(zi)
            kapsanan_hucreler |= kapsama_kumeleri[zi]

    while len(secilen) < min(k_sensor, len(adaylar)):
        best_i = -1
        best_gain = -1.0
        for i in range(len(adaylar)):
            if i in secilen:
                continue
            yeni = kapsama_kumeleri[i] - kapsanan_hucreler
            gain = float(sum(weights[c] for c in yeni))
            if gain > best_gain:
                best_gain = gain
                best_i = i
        if best_i == -1:
            break
        secilen.append(best_i)
        kapsanan_hucreler |= kapsama_kumeleri[best_i]

    secilen_gdf = adaylar.iloc[secilen].copy().reset_index(drop=True)
    secilen_gdf["sensor_sira"] = np.arange(1, len(secilen_gdf) + 1)
    secilen_gdf["kapsanan_hucre_sayisi"] = [len(kapsama_kumeleri[i]) for i in secilen]
    secilen_gdf["zorunlu"] = [1 if i in zorunlu_idx else 0 for i in secilen]

    cells["kapsandi"] = [1 if i in kapsanan_hucreler else 0 for i in range(len(cells))]
    toplam_hucre = len(cells)
    kapsanan_hucre_say = int(cells["kapsandi"].sum())
    hucre_oran = (kapsanan_hucre_say / toplam_hucre * 100.0) if toplam_hucre > 0 else 0.0
    toplam_nufus = float(cells["nufus_tahmini"].sum())
    kapsanan_nufus = float(cells.loc[cells["kapsandi"] == 1, "nufus_tahmini"].sum())
    nufus_oran = (kapsanan_nufus / toplam_nufus * 100.0) if toplam_nufus > 0 else 0.0

    # Çıktılar
    gpkg_out = os.path.join(cikti_dizini, "sensor_yerlesimi.gpkg")
    csv_out = os.path.join(cikti_dizini, "sensor_yerlesimi.csv")
    png_out = os.path.join(cikti_dizini, "sensor_yerlesimi.png")

    secilen_gdf.to_file(gpkg_out, layer="secilen_sensorler", driver="GPKG")
    cells.to_file(gpkg_out, layer="kapsanan_hucreler", driver="GPKG")
    secilen_gdf.drop(columns=["geometry"]).to_csv(csv_out, index=False, encoding="utf-8")

    fig, ax = plt.subplots(figsize=(8.8, 7.6), dpi=200)
    cells.plot(column="agirlik", cmap="YlOrRd", linewidth=0.5, edgecolor="#555555", alpha=0.82,
               legend=True, legend_kwds={"label": "Ağırlık (Tehlike × Nüfus)", "shrink": 0.72}, ax=ax)
    if len(secilen_gdf) > 0:
        secilen_gdf.buffer(yaricap_m).plot(ax=ax, facecolor="none", edgecolor="#0284c7", linewidth=1.6, linestyle="--")
        secilen_gdf.plot(ax=ax, color="#0369a1", markersize=70, edgecolor="white", linewidth=1.2, zorder=15)
        for _, r in secilen_gdf.iterrows():
            ax.annotate(f"S{int(r['sensor_sira'])}", (r.geometry.x, r.geometry.y), xytext=(4, 4),
                        textcoords="offset points", fontsize=8.5, fontweight="bold", color="#0c4a6e", zorder=16)
    ax.set_title(f"Sensör Yerleşimi (k={len(secilen_gdf)}, r={yaricap_m:.0f} m | Kapsanan Nüfus: %{nufus_oran:.1f})",
                 fontsize=11.5, fontweight="bold", pad=10)
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(cells.total_bounds))
    fig.text(0.01, 0.01, cfg.get("betik5_pafta_gorsel", {}).get("kaynak_notu", "BUCASU"), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(png_out, dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "Betik 3 - sensor_yerlesimi.py",
        [
            f"Aday düğüm ölçütü: akış birikimi >= {akis_esigi:.1f} üzerindeki yol düğümleri (toplam aday = {len(adaylar)}).",
            f"Yöntem: Açgözlü maksimum kapsama (ağırlık = sel_tehlike_puan × nufus_tahmini), k = {k_sensor}, kapsama yarıçapı = {yaricap_m:.0f} m.",
            f"Özet: Seçilen sensör = {len(secilen_gdf)} | Kapsanan hücre = {kapsanan_hucre_say}/{toplam_hucre} (%{hucre_oran:.1f}) | Kapsanan nüfus = {kapsanan_nufus:,.1f}/{toplam_nufus:,.1f} (%{nufus_oran:.1f}).",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return secilen_gdf


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Sensör Yerleşimi Hesap Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--hucreler", default=None, help="Hücre poligonları GPKG")
    p.add_argument("--hucreler-katman", default=None, help="Hücre katman adı")
    p.add_argument("--yollar", default=None, help="Yollar GPKG")
    p.add_argument("--akis", default=None, help="Akış birikimi GeoTIFF")
    p.add_argument("--puanlama", default=None, help="Puanlama referans CSV")
    p.add_argument("--nufus", default=None, help="Nüfus CSV")
    p.add_argument("--akis-esigi", type=float, default=None, help="Akış birikimi eşiği")
    p.add_argument("--sensor-sayisi", type=int, default=None, help="Sensör sayısı k")
    p.add_argument("--yaricap-m", type=float, default=None, help="Kapsama yarıçapı (m)")
    p.add_argument("--zorunlu-noktalar", default=None, help="Opsiyonel zorunlu noktalar vektör dosyası")
    p.add_argument("--havza-giris", default=None, help="Havza giriş noktaları GPKG (havza_giris_noktalari.gpkg)")
    p.add_argument("--zorunlu-havza-girisi", action="store_true", help="Havza giriş noktalarını zorunlu tut")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_sensor_yerlesimi(build_parser().parse_args())
