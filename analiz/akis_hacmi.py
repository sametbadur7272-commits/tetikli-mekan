# -*- coding: utf-8 -*-
"""Betik 1: SCS-CN Yüzey Akış Hacmi (Çift Sayımsız) ve DEM Üzerinde D8 Akış Yönlendirme."""

from __future__ import annotations

import argparse
import heapq
import os
from typing import Dict, List, Tuple

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize, shapes
from rasterio.mask import mask as rio_mask
from shapely.geometry import LineString, shape
from shapely.ops import unary_union

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _zonal_mean_raster(gdf: gpd.GeoDataFrame, tif_path: str) -> np.ndarray:
    """Her poligon için raster ortalamasını hesaplar (yoksa NaN)."""
    vals = np.full(len(gdf), np.nan, dtype=float)
    if not tif_path or not os.path.exists(tif_path):
        return vals
    with rasterio.open(tif_path) as src:
        gdf_r = gdf.to_crs(src.crs) if gdf.crs != src.crs else gdf
        nodata = src.nodata
        for idx, geom in enumerate(gdf_r.geometry):
            try:
                out, _ = rio_mask(src, [geom], crop=True, all_touched=True)
                arr = out[0].astype(float)
                if nodata is not None:
                    arr[arr == nodata] = np.nan
                arr = arr[np.isfinite(arr)]
                if arr.size > 0:
                    vals[idx] = float(np.mean(arr))
            except Exception:
                continue
    return vals


def _compute_impervious_and_landcover(
    cells: gpd.GeoDataFrame,
    binalar_path: str,
    binalar_layer: str,
    yollar_path: str,
    yollar_layer: str,
    yesil_csv: str,
    yol_genislik_m: float,
) -> pd.DataFrame:
    """Hücre başına geçirimsiz oran (bina+yol) ve geçirimli/yarı geçirimli arazi örtüsü paylarını hesaplar."""
    areas_m2 = cells.geometry.area.values.astype(float)

    if binalar_path and os.path.exists(binalar_path):
        binalar = gpd.read_file(binalar_path, layer=binalar_layer)
        if binalar.crs != cells.crs:
            binalar = binalar.to_crs(cells.crs)
        bina_oran = np.zeros(len(cells), dtype=float)
        sindex = binalar.sindex
        for i, geom in enumerate(cells.geometry):
            cand = list(sindex.intersection(geom.bounds))
            if cand:
                inter_area = binalar.iloc[cand].geometry.intersection(geom).area.sum()
                bina_oran[i] = min(1.0, float(inter_area) / max(areas_m2[i], 1.0))
    elif "bina_alan_orani" in cells.columns:
        bina_oran = np.clip(cells["bina_alan_orani"].astype(float).values, 0.0, 1.0)
    else:
        bina_oran = np.zeros(len(cells), dtype=float)

    if yollar_path and os.path.exists(yollar_path):
        yollar = gpd.read_file(yollar_path, layer=yollar_layer)
        if yollar.crs != cells.crs:
            yollar = yollar.to_crs(cells.crs)
        yol_oran = np.zeros(len(cells), dtype=float)
        sindex_y = yollar.sindex
        for i, geom in enumerate(cells.geometry):
            cand = list(sindex_y.intersection(geom.bounds))
            if cand:
                inter_len = yollar.iloc[cand].geometry.intersection(geom).length.sum()
                yol_oran[i] = min(1.0, (float(inter_len) * yol_genislik_m) / max(areas_m2[i], 1.0))
    elif "yol_uzunluk_m" in cells.columns:
        yol_oran = np.clip((cells["yol_uzunluk_m"].astype(float).values * yol_genislik_m) / np.maximum(areas_m2, 1.0), 0.0, 1.0)
    else:
        yol_oran = np.zeros(len(cells), dtype=float)

    gecirimsiz_oran = np.clip(bina_oran + yol_oran, 0.0, 1.0)

    yesil_oran = np.zeros(len(cells), dtype=float)
    if yesil_csv and os.path.exists(yesil_csv):
        ydf = pd.read_csv(yesil_csv)
        col = "genis_yesil_oran" if "genis_yesil_oran" in ydf.columns else ("park_oran" if "park_oran" in ydf.columns else None)
        if col and "h3_id" in cells.columns and "h3_id" in ydf.columns:
            merged = cells[["h3_id"]].merge(ydf[["h3_id", col]], on="h3_id", how="left")
            yesil_oran = np.clip(merged[col].fillna(0.0).astype(float).values, 0.0, 1.0)
    elif "park_oran" in cells.columns:
        yesil_oran = np.clip(cells["park_oran"].fillna(0.0).astype(float).values, 0.0, 1.0)

    # Kalan geçirimli/yarı geçirimli alan (çift sayım yok): park/yeşil + konut avlusu + boş/çıplak
    kalan_toplam = np.maximum(0.0, 1.0 - gecirimsiz_oran)
    yesil_pay = np.minimum(yesil_oran, kalan_toplam)
    kalan = np.maximum(0.0, kalan_toplam - yesil_pay)
    bos_bayrak = cells["bos_bayrak"].fillna(0).astype(int).values if "bos_bayrak" in cells.columns else np.zeros(len(cells), dtype=int)
    ciplak_pay = np.where(bos_bayrak == 1, kalan, 0.0)
    avlu_pay = np.where(bos_bayrak == 1, 0.0, kalan)

    return pd.DataFrame({
        "alan_m2": areas_m2,
        "bina_oran": np.round(bina_oran, 4),
        "yol_oran": np.round(yol_oran, 4),
        "gecirimsiz_oran": np.round(gecirimsiz_oran, 4),
        "yesil_pay": np.round(yesil_pay, 4),
        "ciplak_pay": np.round(ciplak_pay, 4),
        "avlu_pay": np.round(avlu_pay, 4),
    })


def _priority_flood_d8(dem: np.ndarray, res_x: float, res_y: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Priority-Flood çukur doldurma + D8 akış yönü ve akış birikimi."""
    rows, cols = dem.shape
    filled = dem.astype(float).copy()
    nan_mask = ~np.isfinite(filled)
    if nan_mask.any():
        filled[nan_mask] = float(np.nanmax(filled)) + 100.0

    visited = np.zeros((rows, cols), dtype=bool)
    pq: List[Tuple[float, int, int]] = []
    for r in range(rows):
        for c in (0, cols - 1):
            if not visited[r, c]:
                visited[r, c] = True
                heapq.heappush(pq, (filled[r, c], r, c))
    for c in range(cols):
        for r in (0, rows - 1):
            if not visited[r, c]:
                visited[r, c] = True
                heapq.heappush(pq, (filled[r, c], r, c))

    nbrs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    eps = 1e-4
    while pq:
        elev, r, c = heapq.heappop(pq)
        for dr, dc in nbrs:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and not visited[nr, nc]:
                visited[nr, nc] = True
                if filled[nr, nc] <= elev:
                    filled[nr, nc] = elev + eps
                heapq.heappush(pq, (filled[nr, nc], nr, nc))

    # D8 en dik iniş
    dists = [np.hypot(dr * res_x, dc * res_y) for dr, dc in nbrs]
    d8_next = np.full(rows * cols, -1, dtype=int)
    for r in range(rows):
        for c in range(cols):
            if r == 0 or r == rows - 1 or c == 0 or c == cols - 1:
                continue
            e0 = filled[r, c]
            best_s = 0.0
            best_idx = -1
            for (dr, dc), d in zip(nbrs, dists):
                nr, nc = r + dr, c + dc
                s = (e0 - filled[nr, nc]) / d
                if s > best_s:
                    best_s = s
                    best_idx = nr * cols + nc
            d8_next[r * cols + c] = best_idx

    # Akış birikimi (yüksekten alçağa)
    order = np.argsort(-filled.ravel(), kind="mergesort")
    acc = np.ones(rows * cols, dtype=float)
    for idx in order:
        nxt = d8_next[idx]
        if nxt >= 0:
            acc[nxt] += acc[idx]

    return filled, d8_next, acc.reshape(rows, cols)


def _trace_dem_d8(
    cells: gpd.GeoDataFrame,
    dem_path: str,
    vrb_ad: str,
) -> Tuple[np.ndarray, List[int], gpd.GeoDataFrame, Dict[str, object]]:
    """DEM üzerinde gerçek D8 akış yollarını ve VRB memba havzasını çıkarır."""
    n = len(cells)
    with rasterio.open(dem_path) as src:
        dem = src.read(1).astype(float)
        if src.nodata is not None:
            dem[dem == src.nodata] = np.nan
        transform = src.transform
        res_x, res_y = abs(transform.a), abs(transform.e)
        dem_crs = src.crs

    cells_r = cells.to_crs(dem_crs) if cells.crs != dem_crs else cells
    rows, cols = dem.shape
    filled, d8_next, acc = _priority_flood_d8(dem, res_x, res_y)

    # Hücreleri DEM ızgarasına rasterize et
    shapes_list = [(geom, idx) for idx, geom in enumerate(cells_r.geometry)]
    cell_grid = rasterize(shapes_list, out_shape=(rows, cols), transform=transform, fill=-1, dtype="int32")

    # Her hücre için temsilci piksel (hücre içindeki en yüksek akış birikimli piksel; yoksa merkez piksel)
    rep_pixel = np.full(n, -1, dtype=int)
    for i in range(n):
        mask_i = cell_grid == i
        if mask_i.any():
            ys, xs = np.where(mask_i)
            best_k = int(np.argmax(acc[ys, xs]))
            rep_pixel[i] = int(ys[best_k] * cols + xs[best_k])
        else:
            pt = cells_r.geometry.iloc[i].centroid
            r, c = rasterio.transform.rowcol(transform, pt.x, pt.y)
            r = int(np.clip(r, 0, rows - 1))
            c = int(np.clip(c, 0, cols - 1))
            rep_pixel[i] = r * cols + c

    # Her hücreden D8 yolunu izle -> ilk girdiği başka hücre downstream[i]
    downstream = np.full(n, -1, dtype=int)
    path_records = []
    flat_cell = cell_grid.ravel()

    for i in range(n):
        cur = int(rep_pixel[i])
        coords = []
        visited_px = set()
        target_cell = -1
        steps = 0
        while cur >= 0 and cur not in visited_px and steps < rows * cols:
            visited_px.add(cur)
            r, c = divmod(cur, cols)
            x, y = rasterio.transform.xy(transform, r, c)
            coords.append((x, y))
            cid = int(flat_cell[cur])
            if cid >= 0 and cid != i and target_cell == -1:
                target_cell = cid
                break
            cur = int(d8_next[cur])
            steps += 1
        downstream[i] = target_cell
        if len(coords) >= 2:
            path_records.append({
                "h3_id": cells["h3_id"].iloc[i],
                "mahalle": cells["mahalle"].iloc[i],
                "hedef_hucre": target_cell,
                "geometry": LineString(coords),
            })

    paths_gdf = gpd.GeoDataFrame(path_records, crs=dem_crs)
    if cells.crs != dem_crs and len(paths_gdf) > 0:
        paths_gdf = paths_gdf.to_crs(cells.crs)

    # Hücre elevasyonu (D8 akış sırası için temsilci piksel dolu yükseltisi)
    rep_elev = np.array([filled.ravel()[px] for px in rep_pixel], dtype=float)
    order = list(np.argsort(-rep_elev, kind="mergesort"))

    # Yaylacık -> VRB bağlantısı
    yay_indices = set(np.where(cells["mahalle"].values == "Yaylacık")[0])
    vrb_indices = set(np.where(cells["mahalle"].values == vrb_ad)[0])

    def reaches_vrb(start_i: int) -> bool:
        cur_c = downstream[start_i]
        seen = {start_i}
        while cur_c >= 0 and cur_c not in seen:
            if cur_c in vrb_indices:
                return True
            seen.add(cur_c)
            cur_c = downstream[cur_c]
        return False

    yay_reaches_vrb = {i: reaches_vrb(i) for i in yay_indices}
    yay_cikis_hucreler = [i for i in yay_indices if downstream[i] not in yay_indices]
    yay_cikis_vrb_ye_ulasan = [i for i in yay_cikis_hucreler if yay_reaches_vrb[i]]

    # VRB memba havzası: ters D8 grafiği (VRB hücrelerindeki tüm piksellerden yukarı izle)
    rev_adj: List[List[int]] = [[] for _ in range(rows * cols)]
    for u in range(rows * cols):
        v = int(d8_next[u])
        if v >= 0:
            rev_adj[v].append(u)

    vrb_pixels = np.where(np.isin(flat_cell, list(vrb_indices)))[0]
    basin_mask = np.zeros(rows * cols, dtype=bool)
    stack = list(vrb_pixels)
    for px in stack:
        basin_mask[px] = True
    while stack:
        u = stack.pop()
        for p_up in rev_adj[u]:
            if not basin_mask[p_up]:
                basin_mask[p_up] = True
                stack.append(p_up)

    basin_2d = basin_mask.reshape(rows, cols)
    px_area_ha = (res_x * res_y) / 10000.0
    havza_toplam_ha = float(basin_2d.sum() * px_area_ha)
    ic_mask = basin_2d & (cell_grid >= 0)
    dis_mask = basin_2d & (cell_grid < 0)
    havza_ic_ha = float(ic_mask.sum() * px_area_ha)
    havza_dis_ha = float(dis_mask.sum() * px_area_ha)

    # Havza poligonunu çıkar
    basin_polys = [shape(g) for g, v in shapes(basin_2d.astype(np.uint8), mask=basin_2d, transform=transform) if v == 1]
    basin_geom = unary_union(basin_polys) if basin_polys else None
    basin_gdf = gpd.GeoDataFrame(
        [{"ad": "VRB_Memba_Havzasi", "toplam_ha": round(havza_toplam_ha, 2), "alan_ici_ha": round(havza_ic_ha, 2), "alan_disi_ha": round(havza_dis_ha, 2), "geometry": basin_geom}],
        crs=dem_crs,
    )
    if cells.crs != dem_crs and basin_geom is not None:
        basin_gdf = basin_gdf.to_crs(cells.crs)

    # Havza giriş noktaları: alan dışından 69 hücreye giren yüksek akışlı DEM pikselleri
    giris_records = []
    seen_giris = set()
    for r in range(rows):
        for c in range(cols):
            if cell_grid[r, c] >= 0:
                continue
            u = r * cols + c
            v = int(d8_next[u])
            if v >= 0 and flat_cell[v] >= 0 and acc[r, c] >= 10.0:
                vr, vc = divmod(v, cols)
                if (vr, vc) in seen_giris:
                    continue
                seen_giris.add((vr, vc))
                gx, gy = rasterio.transform.xy(transform, vr, vc)
                from shapely.geometry import Point as ShpPoint
                giris_records.append({
                    "dugum_id": f"HG_{len(giris_records):03d}",
                    "tur": "havza_girisi",
                    "akis_birikimi": float(acc[r, c]),
                    "hedef_h3_id": str(cells["h3_id"].iloc[int(flat_cell[v])]),
                    "geometry": ShpPoint(gx, gy),
                })
    giris_gdf = gpd.GeoDataFrame(giris_records, crs=dem_crs) if giris_records else gpd.GeoDataFrame(
        columns=["dugum_id", "tur", "akis_birikimi", "hedef_h3_id", "geometry"], crs=dem_crs
    )
    if cells.crs != dem_crs and len(giris_gdf) > 0:
        giris_gdf = giris_gdf.to_crs(cells.crs)

    bilgi = {
        "rep_elev": rep_elev,
        "yay_reaches_vrb": yay_reaches_vrb,
        "yay_cikis_sayisi": len(yay_cikis_hucreler),
        "yay_cikis_vrb_sayisi": len(yay_cikis_vrb_ye_ulasan),
        "havza_toplam_ha": havza_toplam_ha,
        "havza_ic_ha": havza_ic_ha,
        "havza_dis_ha": havza_dis_ha,
        "basin_gdf": basin_gdf,
        "giris_gdf": giris_gdf,
    }
    return downstream, order, paths_gdf, bilgi


def run_akis_hacmi(args: argparse.Namespace) -> gpd.GeoDataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b1 = cfg.get("betik1_akis_hacmi", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)

    hucreler_path = resolve_path(base_dir, args.hucreler or vy["hucreler_gpkg"])
    hucreler_layer = args.hucreler_katman or vy.get("hucreler_katman", "aday_69")
    binalar_path = resolve_path(base_dir, args.binalar or vy.get("binalar_gpkg", ""))
    binalar_layer = vy.get("binalar_katman", "binalar")
    yollar_path = resolve_path(base_dir, args.yollar or vy.get("yollar_gpkg", ""))
    yollar_layer = vy.get("yollar_katman", "yollar")
    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    akis_path = resolve_path(base_dir, args.akis or vy.get("akis_tif", ""))
    yesil_path = resolve_path(base_dir, args.yesil or vy.get("yesil_csv", ""))

    p_mm = float(args.yagis_mm if args.yagis_mm is not None else b1.get("yagis_mm", 80.0))
    toprak_grubu = str(args.toprak_grubu or b1.get("hidrolojik_toprak_grubu", "C")).upper()
    yol_genislik = float(args.yol_genislik_m if args.yol_genislik_m is not None else b1.get("yol_genislik_m", 7.0))
    ia_katsayi = float(b1.get("ia_katsayisi", 0.2))
    vrb_ad = b1.get("vrb_mahalle_adi", "Vali Rahmi Bey")

    cn_tab = b1.get("cn_tablosu", {})
    fark = float(b1.get("toprak_grubu_fark", {}).get(toprak_grubu, 0))

    def adj_cn(val: float, is_impervious: bool = False) -> float:
        if is_impervious:
            return float(np.clip(val, 30.0, 99.0))
        return float(np.clip(val + fark, 30.0, 98.0))

    cn_cati = adj_cn(float(cn_tab.get("cati_asfalt", 98)), is_impervious=True)
    cn_avlu = adj_cn(float(cn_tab.get("konut_avlusu", 86)))
    cn_park = adj_cn(float(cn_tab.get("park_yesil", 74)))
    cn_ciplak = adj_cn(float(cn_tab.get("ciplak_bos", 86)))
    dis_havza_cn = adj_cn(float(b1.get("dis_havza_cn", 90)))

    cells = gpd.read_file(hucreler_path, layer=hucreler_layer).copy()
    if "h3_id" not in cells.columns:
        cells["h3_id"] = [f"H_{i:04d}" for i in range(len(cells))]
    if "mahalle" not in cells.columns:
        cells["mahalle"] = "Bilinmiyor"

    lc = _compute_impervious_and_landcover(cells, binalar_path, binalar_layer, yollar_path, yollar_layer, yesil_path, yol_genislik)
    for col in lc.columns:
        cells[col] = lc[col].values

    # Çift sayımsız ağırlıklı CN ve SCS-CN yüzey akışı
    cn_agirlikli = (
        cells["gecirimsiz_oran"] * cn_cati
        + cells["avlu_pay"] * cn_avlu
        + cells["ciplak_pay"] * cn_ciplak
        + cells["yesil_pay"] * cn_park
    )
    cn_agirlikli = np.clip(cn_agirlikli.values, 30.0, 99.0)
    s_mm = 25400.0 / cn_agirlikli - 254.0
    ia_mm = ia_katsayi * s_mm
    q_mm = np.where(p_mm > ia_mm, ((p_mm - ia_mm) ** 2) / (p_mm - ia_mm + s_mm), 0.0)
    yerel_m3 = (q_mm / 1000.0) * cells["alan_m2"].values

    elev = _zonal_mean_raster(cells, dem_path)
    akis_birikimi = _zonal_mean_raster(cells, akis_path)
    if np.isnan(akis_birikimi).any() and "ort_akis_birikimi" in cells.columns:
        akis_birikimi = np.where(np.isnan(akis_birikimi), cells["ort_akis_birikimi"].astype(float).values, akis_birikimi)

    # DEM üzerinde gerçek D8 akış yolları ve havza
    downstream, order, paths_gdf, d8_bilgi = _trace_dem_d8(cells, dem_path, vrb_ad)
    if np.isnan(elev).any():
        elev = d8_bilgi["rep_elev"]

    gelen_m3 = np.zeros(len(cells), dtype=float)
    toplam_m3 = yerel_m3.copy()
    for i in order:
        toplam_m3[i] = yerel_m3[i] + gelen_m3[i]
        j = downstream[i]
        if j >= 0:
            gelen_m3[j] += toplam_m3[i]

    cells["cn_agirlikli"] = np.round(cn_agirlikli, 2)
    cells["s_mm"] = np.round(s_mm, 2)
    cells["ia_mm"] = np.round(ia_mm, 2)
    cells["akis_q_mm"] = np.round(q_mm, 2)
    cells["ort_yukseklik_m"] = np.round(elev, 2)
    cells["ort_akis_birikimi"] = np.round(np.nan_to_num(akis_birikimi, nan=0.0), 1)
    cells["yerel_hacim_m3"] = np.round(yerel_m3, 1)
    cells["gelen_hacim_m3"] = np.round(gelen_m3, 1)
    cells["toplam_hacim_m3"] = np.round(toplam_m3, 1)
    cells["memba_yon_indeks"] = downstream
    cells["cikis_noktasi"] = (downstream == -1).astype(int)

    # Yaylacık -> VRB ulaşan hacim
    yay_mask = cells["mahalle"] == "Yaylacık"
    yay_toplam_yerel = float(cells.loc[yay_mask, "yerel_hacim_m3"].sum())
    yay_vrb_ulasan = float(sum(cells["yerel_hacim_m3"].iloc[i] for i, ok in d8_bilgi["yay_reaches_vrb"].items() if ok))
    yay_vrb_yuzde = (yay_vrb_ulasan / yay_toplam_yerel * 100.0) if yay_toplam_yerel > 0 else 0.0

    # VRB alan içi ve havza dahil hacim
    vrb_cikis_mask = (cells["mahalle"] == vrb_ad) & (cells["cikis_noktasi"] == 1)
    if not vrb_cikis_mask.any():
        vrb_cikis_mask = cells["mahalle"] == vrb_ad
    vrb_alan_ici_m3 = float(cells.loc[vrb_cikis_mask, "toplam_hacim_m3"].sum())

    basin_gdf = d8_bilgi["basin_gdf"]
    # Alan dışı CN duyarlılığı (85 ve 90) ve OSM kapsam kontrolü
    def _q_for_cn(cn_val: float) -> float:
        s_v = 25400.0 / cn_val - 254.0
        ia_v = ia_katsayi * s_v
        return float(((p_mm - ia_v) ** 2) / (p_mm - ia_v + s_v)) if p_mm > ia_v else 0.0

    dis_cn_85 = adj_cn(85.0)
    dis_cn_90 = adj_cn(90.0)
    dis_havza_m3_85 = (_q_for_cn(dis_cn_85) / 1000.0) * (d8_bilgi["havza_dis_ha"] * 10000.0)
    dis_havza_m3_90 = (_q_for_cn(dis_cn_90) / 1000.0) * (d8_bilgi["havza_dis_ha"] * 10000.0)
    dis_havza_m3 = (_q_for_cn(dis_havza_cn) / 1000.0) * (d8_bilgi["havza_dis_ha"] * 10000.0)
    vrb_havza_dahil_m3 = vrb_alan_ici_m3 + dis_havza_m3
    vrb_havza_dahil_85 = vrb_alan_ici_m3 + dis_havza_m3_85
    vrb_havza_dahil_90 = vrb_alan_ici_m3 + dis_havza_m3_90

    osm_kapsam_yuzde = 0.0
    if binalar_path and os.path.exists(binalar_path) and basin_gdf is not None and basin_gdf.geometry.iloc[0] is not None:
        try:
            bbox_gdf = gpd.read_file(binalar_path, layer="indirme_bbox")
            if bbox_gdf.crs != basin_gdf.crs:
                bbox_gdf = bbox_gdf.to_crs(basin_gdf.crs)
            hg = basin_gdf.geometry.iloc[0]
            bg = bbox_gdf.geometry.union_all()
            osm_kapsam_yuzde = float(hg.intersection(bg).area / max(hg.area, 1.0) * 100.0)
        except Exception:
            osm_kapsam_yuzde = 0.0

    # Çıktıları kaydet
    gpkg_out = os.path.join(cikti_dizini, "akis_hacmi.gpkg")
    csv_out = os.path.join(cikti_dizini, "akis_hacmi.csv")
    png_out = os.path.join(cikti_dizini, "akis_hacmi.png")
    havza_png_out = os.path.join(cikti_dizini, "akis_yollari_ve_havza.png")

    cells.to_file(gpkg_out, layer="akis_hacmi", driver="GPKG")
    if len(paths_gdf) > 0:
        paths_gdf.to_file(os.path.join(cikti_dizini, "akis_yollari.gpkg"), layer="akis_yollari", driver="GPKG")
    if basin_gdf is not None and len(basin_gdf) > 0:
        basin_gdf.to_file(os.path.join(cikti_dizini, "vrb_memba_havzasi.gpkg"), layer="vrb_memba_havzasi", driver="GPKG")
    giris_gdf = d8_bilgi["giris_gdf"]
    if len(giris_gdf) > 0:
        giris_gdf.to_file(os.path.join(cikti_dizini, "havza_giris_noktalari.gpkg"), layer="havza_giris_noktalari", driver="GPKG")
    cells.drop(columns=["geometry"]).to_csv(csv_out, index=False, encoding="utf-8")

    # Harita 1: Yüzey akış hacmi
    fig, ax = plt.subplots(figsize=(8.5, 7.5), dpi=200)
    cells.plot(column="toplam_hacim_m3", cmap="YlGnBu", linewidth=0.6, edgecolor="#333333", legend=True,
               legend_kwds={"label": "Toplam Akış Hacmi (m³)", "shrink": 0.72}, ax=ax)
    ax.set_title(f"Yüzey Akış Hacmi (SCS-CN, P = {p_mm:.1f} mm, Grup {toprak_grubu})", fontsize=12, fontweight="bold", pad=10)
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(cells.total_bounds))
    fig.text(0.01, 0.01, cfg.get("betik5_pafta_gorsel", {}).get("kaynak_notu", "BUCASU"), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(png_out, dpi=200)
    plt.close(fig)

    # Harita 2: Akış yolları ve VRB memba havzası ("Diger/Disi" -> "Geçiş alanı")
    cells_plot = cells.copy()
    cells_plot["mahalle_lejant"] = cells_plot["mahalle"].replace({"Diger/Disi": "Geçiş alanı"})
    fig2, ax2 = plt.subplots(figsize=(9.0, 7.8), dpi=200)
    if basin_gdf is not None and basin_gdf.geometry.iloc[0] is not None:
        basin_gdf.plot(ax=ax2, facecolor="#e0f2fe", edgecolor="#0284c7", linewidth=1.8, linestyle="--", alpha=0.55)
    cells_plot.plot(column="mahalle_lejant", categorical=True, cmap="Pastel2", linewidth=0.6, edgecolor="#444444", alpha=0.85, legend=True, ax=ax2)
    if len(paths_gdf) > 0:
        paths_gdf.plot(ax=ax2, color="#1d4ed8", linewidth=1.3, alpha=0.85)
    vrb_cikis_pts = cells[vrb_cikis_mask].geometry.centroid
    if len(vrb_cikis_pts) > 0:
        ax2.scatter(vrb_cikis_pts.x, vrb_cikis_pts.y, c="#dc2626", s=45, zorder=15, label="VRB Çıkış Hücresi")
    ax2.set_title(f"DEM D8 Akış Yolları ve VRB Memba Havzası (Havza: {d8_bilgi['havza_toplam_ha']:.1f} ha)", fontsize=11.5, fontweight="bold", pad=10)
    ax2.set_xlabel("Doğu (m)")
    ax2.set_ylabel("Kuzey (m)")
    b_bounds = basin_gdf.total_bounds if (basin_gdf is not None and basin_gdf.geometry.iloc[0] is not None) else cells.total_bounds
    add_scale_and_north(ax2, tuple(b_bounds))
    fig2.text(0.01, 0.01, cfg.get("betik5_pafta_gorsel", {}).get("kaynak_notu", "BUCASU"), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig2.savefig(havza_png_out, dpi=200)
    plt.close(fig2)

    yagis_m3 = (p_mm / 1000.0) * float(cells["alan_m2"].sum())
    akis_m3 = float(yerel_m3.sum())
    log_varsayimlar(
        "Betik 1 - akis_hacmi.py",
        [
            f"Yöntem: USDA TR-55 (Tablo 2-2a) SCS-CN, çift sayımsız yaklaşım (Ia = {ia_katsayi} * S), yağış P = {p_mm:.1f} mm, hidrolojik toprak grubu = {toprak_grubu}.",
            f"CN değerleri: bina+yol geçirimsiz={cn_cati:.0f}; kalan geçirimli/yarı geçirimli: konut avlusu={cn_avlu:.0f}, park/yeşil={cn_park:.0f}, boş/çıplak={cn_ciplak:.0f}.",
            f"Ortalama geçirimsizlik oranı = {cells['gecirimsiz_oran'].mean():.4f} | CN min/medyan/maks = {cn_agirlikli.min():.2f} / {np.median(cn_agirlikli):.2f} / {cn_agirlikli.max():.2f}.",
            f"DEM D8 akış yönlendirme: Çukur doldurulmuş DEM üzerinde gerçek D8 yolları. Çıkış hücresi sayısı = {int((downstream == -1).sum())}.",
            f"Yaylacık -> VRB bağlantısı: Yaylacık çıkış hücrelerinin {d8_bilgi['yay_cikis_vrb_sayisi']}/{d8_bilgi['yay_cikis_sayisi']} tanesi VRB'ye ulaşıyor; Yaylacık yerel akışının %{yay_vrb_yuzde:.1f}'i VRB'ye ulaşıyor.",
            f"VRB Memba Havzası: Toplam = {d8_bilgi['havza_toplam_ha']:.2f} ha (Alan içi = {d8_bilgi['havza_ic_ha']:.2f} ha, Alan dışı = {d8_bilgi['havza_dis_ha']:.2f} ha). OSM kapsamı = %{osm_kapsam_yuzde:.1f} (<%100 olduğu için dış CN=85 ve CN=90 duyarlılığı uygulandı).",
            f"Dış havza CN duyarlılığı: CN={dis_cn_85:.0f} ile VRB havza dahil = {vrb_havza_dahil_85:,.1f} m³ | CN={dis_cn_90:.0f} ile VRB havza dahil = {vrb_havza_dahil_90:,.1f} m³.",
            "DEM havzası yüzey akışını temsil eder; kapalı dere ve yağmur suyu şebekesi modele dahil değildir (İZSU verisi açık değil).",
            f"Özet: Yağış = {yagis_m3:,.1f} m³ | Yerel akış = {akis_m3:,.1f} m³ (katsayı={akis_m3/yagis_m3:.4f}) | VRB yalnız alan içi = {vrb_alan_ici_m3:,.1f} m³ | VRB havza dahil = {vrb_havza_dahil_m3:,.1f} m³.",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return cells


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="SCS-CN Yüzey Akış Hacmi Hesap Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası yolu")
    p.add_argument("--hucreler", default=None, help="Hücre poligonları GPKG yolu")
    p.add_argument("--hucreler-katman", default=None, help="Hücre katman adı")
    p.add_argument("--binalar", default=None, help="Binalar GPKG yolu")
    p.add_argument("--yollar", default=None, help="Yollar GPKG yolu")
    p.add_argument("--dem", default=None, help="DEM GeoTIFF yolu")
    p.add_argument("--akis", default=None, help="Akış birikimi GeoTIFF yolu")
    p.add_argument("--yesil", default=None, help="Yeşil alan oranları CSV yolu")
    p.add_argument("--yagis-mm", type=float, default=None, help="Yağış miktarı P (mm)")
    p.add_argument("--toprak-grubu", default=None, help="Hidrolojik toprak grubu (A/B/C/D)")
    p.add_argument("--yol-genislik-m", type=float, default=None, help="Ortalama yol genişliği (m)")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_akis_hacmi(build_parser().parse_args())
