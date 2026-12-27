# -*- coding: utf-8 -*-
"""Yaya Ağı Üzerinde Gerçek Mesafe ve Yürüme Süresi ile Güvenli & Engelli Rotası."""

from __future__ import annotations

import argparse
import os
from typing import Dict, List, Tuple

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import LineString

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _build_graph(edges_gdf: gpd.GeoDataFrame, dem_path: str, high_risk_union, ceza: float, maks_egim_pct: float):
    node_idx: Dict[Tuple[float, float], int] = {}
    nodes: List[Tuple[float, float]] = []

    def get_id(pt: Tuple[float, float]) -> int:
        k = (round(float(pt[0]), 1), round(float(pt[1]), 1))
        if k not in node_idx:
            node_idx[k] = len(nodes)
            nodes.append(k)
        return node_idx[k]

    edge_rows = []
    for _, r in edges_gdf.iterrows():
        g = r.geometry
        if g is None or g.is_empty:
            continue
        geoms = list(g.geoms) if g.geom_type == "MultiLineString" else [g]
        for ln in geoms:
            coords = list(ln.coords)
            if len(coords) < 2:
                continue
            for a, b in zip(coords[:-1], coords[1:]):
                u, v = get_id(a), get_id(b)
                if u == v:
                    continue
                length = float(np.hypot(b[0] - a[0], b[1] - a[1]))
                if length <= 0:
                    continue
                seg = LineString([a, b])
                in_risk = bool(high_risk_union is not None and seg.intersects(high_risk_union))
                edge_rows.append({"u": u, "v": v, "len": length, "in_risk": in_risk, "geometry": seg})

    n_nodes = len(nodes)
    elevs = np.zeros(n_nodes, dtype=float)
    if dem_path and os.path.exists(dem_path) and n_nodes > 0:
        with rasterio.open(dem_path) as src:
            elevs = np.array([float(v[0]) for v in src.sample(nodes)], dtype=float)

    rows_n, cols_n, w_norm, w_guv, w_eng = [], [], [], [], []
    for er in edge_rows:
        u, v, length = er["u"], er["v"], er["len"]
        egim_pct = (abs(elevs[u] - elevs[v]) / max(length, 1.0)) * 100.0
        er["egim_pct"] = egim_pct
        pen = ceza if er["in_risk"] else 1.0
        for a, b in ((u, v), (v, u)):
            rows_n.append(a)
            cols_n.append(b)
            w_norm.append(length)
            w_guv.append(length * pen)
            w_eng.append(length * pen if egim_pct <= maks_egim_pct else np.inf)

    mask_eng = np.isfinite(w_eng)
    g_norm = csr_matrix((w_norm, (rows_n, cols_n)), shape=(n_nodes, n_nodes))
    g_guv = csr_matrix((w_guv, (rows_n, cols_n)), shape=(n_nodes, n_nodes))
    g_eng = csr_matrix((np.array(w_eng)[mask_eng], (np.array(rows_n)[mask_eng], np.array(cols_n)[mask_eng])), shape=(n_nodes, n_nodes))
    return np.array(nodes), g_norm, g_guv, g_eng, gpd.GeoDataFrame(edge_rows, crs=edges_gdf.crs)


def _trace_real_length_and_line(pred: np.ndarray, start_node: int, nodes: np.ndarray) -> Tuple[float, LineString | None]:
    """Seçilen rotanın cezalandırılmamış GERÇEK Öklid uzunluğunu (m) ve çizgisini döner."""
    cur = int(start_node)
    pts = []
    seen = set()
    real_len = 0.0
    while cur >= 0 and cur not in seen:
        seen.add(cur)
        pts.append(tuple(nodes[cur]))
        p = int(pred[cur])
        if p == -9999 or p == cur or p < 0:
            break
        real_len += float(np.hypot(nodes[p, 0] - nodes[cur, 0], nodes[p, 1] - nodes[cur, 1]))
        cur = p
    line = LineString(pts[::-1]) if len(pts) >= 2 else None
    return real_len, line


def run_guvenli_rota(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    gr_cfg = cfg.get("guvenli_rota", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    yaya_path = resolve_path(base_dir, args.yaya_agi or vy.get("yollar_gpkg", ""))
    binalar_path = resolve_path(base_dir, args.binalar or vy.get("binalar_gpkg", ""))
    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    hedef_path = resolve_path(base_dir, args.hedefler)

    ceza = float(args.ceza_carpani if args.ceza_carpani is not None else gr_cfg.get("yuksek_risk_ceza_carpani", 5.0))
    maks_egim = float(args.maks_egim_yuzde if args.maks_egim_yuzde is not None else gr_cfg.get("engelli_maks_egim_yuzde", 8.0))
    hiz_norm_m_dk = float(gr_cfg.get("yurume_hizi_normal_km_saat", 4.5)) * 1000.0 / 60.0
    hiz_eng_m_dk = float(gr_cfg.get("yurume_hizi_engelli_km_saat", 3.0)) * 1000.0 / 60.0

    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi")
    edges = gpd.read_file(yaya_path, layer=args.yaya_katman) if args.yaya_katman else gpd.read_file(yaya_path)
    if edges.crs != cells.crs:
        edges = edges.to_crs(cells.crs)
    edges = edges[edges.geometry.intersects(cells.geometry.union_all().buffer(100.0))].copy()

    hedefler = gpd.read_file(hedef_path)
    if hedefler.crs != cells.crs:
        hedefler = hedefler.to_crs(cells.crs)

    binalar = gpd.read_file(binalar_path, layer=args.binalar_katman) if (binalar_path and os.path.exists(binalar_path)) else cells.copy()
    if binalar.crs != cells.crs:
        binalar = binalar.to_crs(cells.crs)
    binalar = binalar[binalar.geometry.centroid.within(cells.geometry.union_all())].copy().reset_index(drop=True)

    esik_akis = float(cells["toplam_hacim_m3"].quantile(0.80))
    high_risk = cells[cells["toplam_hacim_m3"] >= esik_akis].geometry.union_all()

    nodes, g_norm, g_guv, g_eng, edges_seg = _build_graph(edges, dem_path, high_risk, ceza, maks_egim)

    def nearest_node(pt) -> int:
        return int(np.argmin(np.hypot(nodes[:, 0] - pt.x, nodes[:, 1] - pt.y)))

    hedef_nodes = [nearest_node(g.centroid) for g in hedefler.geometry]
    dist_n, pred_n, _ = dijkstra(g_norm, directed=False, indices=hedef_nodes, min_only=True, return_predecessors=True)
    dist_g, pred_g, _ = dijkstra(g_guv, directed=False, indices=hedef_nodes, min_only=True, return_predecessors=True)
    dist_e, pred_e, _ = dijkstra(g_eng, directed=False, indices=hedef_nodes, min_only=True, return_predecessors=True)

    rows = []
    rota_lines = []
    for idx, brow in binalar.iterrows():
        n_id = nearest_node(brow.geometry.centroid)
        dn = float(dist_n[n_id]) if np.isfinite(dist_n[n_id]) else np.nan
        dg_real, ln_g = _trace_real_length_and_line(pred_g, n_id, nodes) if np.isfinite(dist_g[n_id]) else (np.nan, None)
        de_real, _ = _trace_real_length_and_line(pred_e, n_id, nodes) if np.isfinite(dist_e[n_id]) else (np.nan, None)

        sure_norm = (dn / hiz_norm_m_dk) if np.isfinite(dn) else np.nan
        sure_guv = (dg_real / hiz_norm_m_dk) if np.isfinite(dg_real) else np.nan
        sure_eng = (de_real / hiz_eng_m_dk) if np.isfinite(de_real) else np.nan
        ek_m = (dg_real - dn) if (np.isfinite(dn) and np.isfinite(dg_real)) else np.nan
        ek_dk = (sure_guv - sure_norm) if (np.isfinite(sure_norm) and np.isfinite(sure_guv)) else np.nan

        rows.append({
            "bina_indeks": idx,
            "normal_mesafe_m": round(dn, 1) if np.isfinite(dn) else np.nan,
            "normal_sure_dk": round(sure_norm, 2) if np.isfinite(sure_norm) else np.nan,
            "guvenli_gercek_mesafe_m": round(dg_real, 1) if np.isfinite(dg_real) else np.nan,
            "guvenli_sure_dk": round(sure_guv, 2) if np.isfinite(sure_guv) else np.nan,
            "ek_mesafe_m": round(ek_m, 1) if np.isfinite(ek_m) else np.nan,
            "ek_sure_dk": round(ek_dk, 2) if np.isfinite(ek_dk) else np.nan,
            "engelli_gercek_mesafe_m": round(de_real, 1) if np.isfinite(de_real) else np.nan,
            "engelli_sure_dk": round(sure_eng, 2) if np.isfinite(sure_eng) else np.nan,
            "engelli_ulasilabilir": int(np.isfinite(de_real)),
        })
        if idx < 25 and ln_g is not None:
            rota_lines.append({"bina_indeks": idx, "tur": "guvenli", "geometry": ln_g})

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(cikti, "guvenli_rota.csv"), index=False, encoding="utf-8")
    rotasiz_guv = int(df["guvenli_gercek_mesafe_m"].isna().sum())
    rotasiz_eng = int((df["engelli_ulasilabilir"] == 0).sum())
    ort_ek_m = float(df["ek_mesafe_m"].mean()) if df["ek_mesafe_m"].notna().any() else 0.0
    ort_ek_dk = float(df["ek_sure_dk"].mean()) if df["ek_sure_dk"].notna().any() else 0.0

    rgdf = gpd.GeoDataFrame(rota_lines, crs=cells.crs) if rota_lines else gpd.GeoDataFrame(columns=["bina_indeks", "tur", "geometry"], crs=cells.crs)
    rgdf.to_file(os.path.join(cikti, "guvenli_rota.gpkg"), layer="guvenli_rotalar", driver="GPKG")

    fig, ax = plt.subplots(figsize=(8.8, 7.2), dpi=200)
    cells.plot(column="toplam_hacim_m3", cmap="YlOrRd", alpha=0.55, edgecolor="#64748b", linewidth=0.5, ax=ax)
    edges_seg.plot(ax=ax, color="#94a3b8", linewidth=0.8)
    if len(rgdf) > 0:
        rgdf.plot(ax=ax, color="#0284c7", linewidth=1.6)
    hedefler.geometry.centroid.plot(ax=ax, color="#15803d", marker="^", markersize=90, zorder=12)
    ax.set_title(f"Güvenli ve Engelli Rotası (Ek Mesafe Ort: +{ort_ek_m:.1f} m / +{ort_ek_dk:.2f} dk | Engelli Rotasız: {rotasiz_eng})", fontsize=10.5, fontweight="bold")
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(cells.total_bounds))
    plt.tight_layout()
    fig.savefig(os.path.join(cikti, "guvenli_rota.png"), dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "guvenli_rota.py",
        [
            f"Normal/güvenli hız = {gr_cfg.get('yurume_hizi_normal_km_saat', 4.5)} km/sa, engelli hızı = {gr_cfg.get('yurume_hizi_engelli_km_saat', 3.0)} km/sa (maks eğim %{maks_egim:.1f}).",
            f"Gerçek rota özeti: Toplam bina = {len(df)} | Ort. ek mesafe = +{ort_ek_m:.1f} m (+{ort_ek_dk:.2f} dk) | Güvenli rotasız = {rotasiz_guv} | Engelli rotasız = {rotasiz_eng}.",
        ],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Güvenli Tahliye ve Engelli Rotası Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--yaya-agi", default=None)
    p.add_argument("--yaya-katman", default=None)
    p.add_argument("--binalar", default=None)
    p.add_argument("--binalar-katman", default="binalar")
    p.add_argument("--dem", default=None)
    p.add_argument("--hedefler", required=True)
    p.add_argument("--ceza-carpani", type=float, default=None)
    p.add_argument("--maks-egim-yuzde", type=float, default=None)
    p.add_argument("--cevrimdisi", action="store_true", help="Tamamen yerel dosyalarla çalışır")
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_guvenli_rota(build_parser().parse_args())
