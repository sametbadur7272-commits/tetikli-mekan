# -*- coding: utf-8 -*-
"""Betik 8: Sırt–Vadi Testi ve Açık Alan Tutma Potansiyeli Analizi.

Yalnızca sayısal analiz ve düz metin raporu üretir; tasarım katmanı, öneri veya pafta görseli üretmez.
"""

from __future__ import annotations

import argparse
import os
import re
from typing import Dict, List, Tuple

import geopandas as gpd
import numpy as np
import pandas as pd

from akis_hacmi import build_parser as p1_parser, run_akis_hacmi
from ortak import load_config, resolve_path
from tepe_akis import _convolve_uh, _level_pool_route, _scs_type2_cumulative
from tutma_kapasitesi import _recompute_scs_q


def _parse_hstore(raw: object, key: str) -> str:
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return ""
    m = re.search(rf'"{re.escape(key)}"\s*=>\s*"([^"]+)"', str(raw))
    return m.group(1).strip() if m else ""


def _resolve_osm_name_and_op(
    row: pd.Series,
    layer_gdf: gpd.GeoDataFrame,
    tur: str,
    extra_school_gdf: gpd.GeoDataFrame | None = None,
    binalar_gdf: gpd.GeoDataFrame | None = None,
) -> Tuple[str, str]:
    ad = ""
    for c in ("name", "ad"):
        v = row.get(c, None)
        if pd.notna(v) and str(v).strip() and str(v).strip().lower() != "nan":
            ad = str(v).strip()
            break
    if not ad:
        ad = _parse_hstore(row.get("other_tags", ""), "name:tr")
    if not ad and len(layer_gdf) > 0:
        geom = row.geometry
        cand = layer_gdf[layer_gdf.geometry.covers(geom.centroid) | layer_gdf.geometry.contains(geom)]
        for _, cr in cand.iterrows():
            cn = cr.get("name", None)
            if pd.notna(cn) and str(cn).strip() and str(cn).strip().lower() != "nan":
                ad = str(cn).strip()
                break
            ctr = _parse_hstore(cr.get("other_tags", ""), "name:tr")
            if ctr:
                ad = ctr
                break
    if not ad and tur == "okullar":
        geom = row.geometry
        if extra_school_gdf is not None and len(extra_school_gdf) > 0:
            sc = extra_school_gdf[extra_school_gdf.geometry.intersects(geom)]
            names = []
            for _, sr in sc.iterrows():
                sn = sr.get("name", None)
                sval = str(sn).strip() if (pd.notna(sn) and str(sn).strip() and str(sn).strip().lower() != "nan") else _parse_hstore(sr.get("other_tags", ""), "name:tr")
                if sval and sval not in names:
                    names.append(sval)
            if names:
                ad = " / ".join(names)
        if not ad and binalar_gdf is not None and len(binalar_gdf) > 0:
            bins = binalar_gdf[binalar_gdf.geometry.intersects(geom)]
            names = []
            for _, br in bins.iterrows():
                bn = br.get("name", None)
                bval = str(bn).strip() if (pd.notna(bn) and str(bn).strip() and str(bn).strip().lower() != "nan") else _parse_hstore(br.get("other_tags", ""), "name:tr")
                if bval and bval not in names:
                    names.append(bval)
            if names:
                ad = " / ".join(names)
    if not ad:
        oid = row.get("osm_way_id", None)
        if pd.isna(oid) or not str(oid).strip():
            oid = row.get("osm_id", "")
        oid_str = str(int(float(oid))) if (pd.notna(oid) and str(oid).replace(".", "", 1).isdigit()) else str(oid or "bilinmiyor")
        tur_tr = {"parklar": "Park", "okullar": "Okul", "otoparklar": "Otopark", "bos_alanlar": "Boş Alan"}.get(tur, tur)
        ad = f"Adsız {tur_tr} (OSM {oid_str})"

    op = ""
    for c in ("operator", "isletici"):
        v = row.get(c, None)
        if pd.notna(v) and str(v).strip():
            op = str(v).strip()
            break
    if not op:
        op = _parse_hstore(row.get("other_tags", ""), "operator")
    return ad, op


def simulate_retention(
    q_in: np.ndarray,
    dt_sec: float,
    v_cap: float,
    mode: str = "pasif",
    t_hr: Optional[np.ndarray] = None,
    t_peak_hr: Optional[float] = None,
    x_min: float = 15.0,
    drain_hours: float = 24.0,
) -> np.ndarray:
    """Pasif veya tetikli (tepe zamanından X dk önce açılan) hazne işletmesi.

    Tutulan hacim 24 saatte orifisle boşaltılır; toplam hacim korunur.
    """
    n = len(q_in)
    if v_cap <= 0.0 or n == 0:
        return q_in.copy()

    n_drain = max(1, int(round(drain_hours * 3600.0 / dt_sec)))
    q_out = np.zeros(n + n_drain, dtype=float)
    q_out[:n] = q_in.copy()

    if mode == "tetikli" and t_hr is not None and t_peak_hr is not None:
        t_open = float(t_peak_hr) - (float(x_min) / 60.0)
        start_idx = int(np.searchsorted(t_hr, t_open, side="left"))
    else:
        start_idx = 0

    stored = 0.0
    last_cap_idx = start_idx
    for i in range(max(0, start_idx), n):
        if stored >= v_cap - 1e-9:
            break
        take = min(q_out[i], (v_cap - stored) / dt_sec)
        q_out[i] -= take
        stored += take * dt_sec
        last_cap_idx = i

    if stored > 0.0:
        peak_in_idx = int(np.argmax(q_in))
        d_start = min(n, max(last_cap_idx + 1, peak_in_idx + int(round(3600.0 / dt_sec))))
        q_release = stored / (n_drain * dt_sec)
        q_out[d_start:d_start + n_drain] += q_release

    return q_out


def _source_hydrograph(
    area_m2: float,
    cn: float,
    L_m: float,
    slope: float,
    p_mm: float,
    ia_k: float,
    dt_min: float,
    t_hr: np.ndarray,
    dur_hr: float,
) -> Tuple[np.ndarray, float, float]:
    if area_m2 <= 0:
        return np.zeros_like(t_hr), 0.0, 0.0
    tc_min = 0.01947 * (max(L_m, 30.0) ** 0.77) * (max(slope, 0.002) ** -0.385)
    s_mm = 25400.0 / np.clip(cn, 30.0, 99.0) - 254.0
    ia_mm = ia_k * s_mm

    t_eff = np.clip(t_hr * (24.0 / dur_hr), 0.0, 24.0)
    p_cum = p_mm * _scs_type2_cumulative(t_eff)
    q_cum = np.where(p_cum > ia_mm, ((p_cum - ia_mm) ** 2) / (p_cum - ia_mm + s_mm), 0.0)
    ex_mm = np.diff(q_cum, prepend=0.0)
    q_m3_s = _convolve_uh(ex_mm, area_m2 / 1e6, tc_min, dt_min)
    vol_m3 = float((q_cum[-1] / 1000.0) * area_m2)
    return q_m3_s, vol_m3, tc_min


def run_sirt_vadi_testi(args: argparse.Namespace) -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b1 = cfg.get("betik1_akis_hacmi", {})
    b2 = cfg.get("betik2_tutma_kapasitesi", {})
    ta = cfg.get("tepe_akis", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or os.path.join(genel.get("cikti_dizini", "cikti"), "analiz"))
    os.makedirs(cikti, exist_ok=True)

    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    if not os.path.exists(akis_gpkg):
        a1 = p1_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
        for k in ("hucreler", "hucreler_katman", "dem", "binalar", "yollar", "yesil"):
            if getattr(args, k, None) is not None:
                setattr(a1, k, getattr(args, k))
        run_akis_hacmi(a1)

    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi").copy()
    havza_gpkg = os.path.join(os.path.dirname(akis_gpkg), "vrb_memba_havzasi.gpkg")
    havza_gdf = gpd.read_file(havza_gpkg) if os.path.exists(havza_gpkg) else None
    alan_disi_m2 = float(havza_gdf["alan_disi_ha"].iloc[0] * 10000.0) if (havza_gdf is not None and "alan_disi_ha" in havza_gdf.columns) else 0.0

    ia_k = float(b1.get("ia_katsayisi", 0.2))
    dt_min = float(ta.get("zaman_adimi_dk", 10.0))
    orifis_cap = float(ta.get("bosaltma_agzi_capi_m", 0.15))
    cd = float(ta.get("orifis_cd", 0.61))
    kisa_saat = float(ta.get("kisa_sureli_yagis_saat", 6.0))

    yay_mask = cells["mahalle"] == "Yaylacık"
    vrb_ic_mask = ~yay_mask
    yay_m2 = float(cells.loc[yay_mask, "alan_m2"].sum())
    vrb_ic_m2 = float(cells.loc[vrb_ic_mask, "alan_m2"].sum())
    yay_cn = float(np.average(cells.loc[yay_mask, "cn_agirlikli"], weights=cells.loc[yay_mask, "alan_m2"])) if yay_m2 > 0 else 88.0
    vrb_ic_cn = float(np.average(cells.loc[vrb_ic_mask, "cn_agirlikli"], weights=cells.loc[vrb_ic_mask, "alan_m2"])) if vrb_ic_m2 > 0 else 90.0

    cikis_pts = cells[cells["cikis_noktasi"] == 1].geometry.centroid
    cikis_c = cikis_pts.union_all().centroid if len(cikis_pts) > 0 else cells.geometry.centroid.iloc[-1]
    cikis_elev = float(cells[cells["cikis_noktasi"] == 1]["ort_yukseklik_m"].min()) if (cells["cikis_noktasi"] == 1).any() else float(cells["ort_yukseklik_m"].min())

    def _geom_L_S(sub_gdf: gpd.GeoDataFrame, default_L: float) -> Tuple[float, float]:
        if len(sub_gdf) == 0:
            return default_L, 0.03
        d_max = float(sub_gdf.geometry.centroid.distance(cikis_c).max())
        L_val = max(d_max, 150.0)
        dz = max(float(sub_gdf["ort_yukseklik_m"].max()) - cikis_elev, 2.0)
        return L_val, max(dz / L_val, 0.005)

    L_vrb, S_vrb = _geom_L_S(cells[vrb_ic_mask], 600.0)
    L_yay, S_yay = _geom_L_S(cells[yay_mask], 1100.0)
    if havza_gdf is not None and len(havza_gdf) > 0:
        b_bounds = havza_gdf.total_bounds
        L_dis = max(float(np.hypot(b_bounds[2] - b_bounds[0], b_bounds[3] - b_bounds[1])), 1500.0)
    else:
        L_dis = 2200.0
    S_dis = max(S_yay * 0.9, 0.025)

    t_hr = np.arange(0.0, 28.0 + 1e-6, dt_min / 60.0)

    # A1 & A3: Pay ve Zamanlama
    pay_rows, zamanlama_rows = [], []
    for dur_hr in (24.0, kisa_saat):
        for p_mm in args.yagis:
            for d_cn in args.dis_cn:
                q_yay, v_yay, tc_yay = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, p_mm, ia_k, dt_min, t_hr, dur_hr)
                q_vrb, v_vrb, tc_vrb = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, p_mm, ia_k, dt_min, t_hr, dur_hr)
                q_dis, v_dis, tc_dis = _source_hydrograph(alan_disi_m2, float(d_cn), L_dis, S_dis, p_mm, ia_k, dt_min, t_hr, dur_hr)

                q_tot = q_yay + q_vrb + q_dis
                v_tot = max(v_yay + v_vrb + v_dis, 1e-6)
                pk_idx = int(np.argmax(q_tot))
                qp_tot = max(float(q_tot[pk_idx]), 1e-9)

                zamanlama_rows.append({
                    "sure_saat": dur_hr, "yagis_mm": p_mm, "dis_cn": d_cn,
                    "tp_yay_dk": round(float(t_hr[int(np.argmax(q_yay))] * 60.0), 1),
                    "tp_vrb_dk": round(float(t_hr[int(np.argmax(q_vrb))] * 60.0), 1),
                    "tp_dis_dk": round(float(t_hr[int(np.argmax(q_dis))] * 60.0), 1),
                    "tp_toplam_dk": round(float(t_hr[pk_idx] * 60.0), 1),
                })

                if dur_hr == 24.0:
                    for ad, vv, qarr in [
                        ("Yaylacık hücreleri", v_yay, q_yay),
                        ("VRB'nin kendi hücreleri", v_vrb, q_vrb),
                        (f"Alan dışı havza (CN={int(d_cn)})", v_dis, q_dis),
                    ]:
                        pay_rows.append({
                            "yagis_mm": p_mm, "dis_cn": int(d_cn), "kaynak": ad,
                            "hacim_m3": round(vv, 1), "toplam_hacim_payi_yuzde": round(vv / v_tot * 100.0, 2),
                            "tepe_debi_m3_s": round(float(qarr[pk_idx]), 4), "tepe_debi_payi_yuzde": round(float(qarr[pk_idx]) / qp_tot * 100.0, 2),
                        })

    pay_df = pd.DataFrame(pay_rows)
    pay_df.to_csv(os.path.join(cikti, "sirt_vadi_pay.csv"), index=False, encoding="utf-8")

    # A2: Diz noktası (20 adım; tekdüze artış sonrası marjinal ölçüt + ±%0,5 belirsizlik bandı)
    diz_rows, diz_ozet, cakisma_artisi_list = [], {}, []
    for d_cn in args.dis_cn:
        p_ana = float(args.yagis[0])
        q_yay, v_yay, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, p_ana, ia_k, dt_min, t_hr, 24.0)
        q_vrb, v_vrb, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, p_ana, ia_k, dt_min, t_hr, 24.0)
        q_dis, v_dis, _ = _source_hydrograph(alan_disi_m2, float(d_cn), L_dis, S_dis, p_ana, ia_k, dt_min, t_hr, 24.0)

        q_tot_once = q_yay + q_vrb + q_dis
        v_tot_once = v_yay + v_vrb + v_dis
        qp_once = float(np.max(q_tot_once))
        tp_once_dk = float(t_hr[int(np.argmax(q_tot_once))] * 60.0)

        v_adimlar = np.linspace(0.0, v_yay, 20)
        tepe_azalma_pct_arr = []
        for idx_s, v_tut in enumerate(v_adimlar):
            if v_tut <= 0.0:
                q_yay_sonra, v_yay_sonra = q_yay.copy(), v_yay
            else:
                q_yay_sonra, _ = _level_pool_route(q_yay, dt_min * 60.0, v_tut, max(v_tut / 0.50, 1.0), orifis_cap, cd)
                v_yay_sonra = max(0.0, v_yay - v_tut)

            q_tot_sonra = q_yay_sonra + q_vrb + q_dis
            qp_sonra = float(np.max(q_tot_sonra))
            tp_sonra_dk = float(t_hr[int(np.argmax(q_tot_sonra))] * 60.0)

            h_az_m3 = v_tot_once - (v_yay_sonra + v_vrb + v_dis)
            t_az_m3s = qp_once - qp_sonra
            t_az_pct = (t_az_m3s / qp_once * 100.0) if qp_once > 0 else 0.0
            tepe_azalma_pct_arr.append(t_az_pct)

            if qp_sonra > qp_once + 1e-6:
                cakisma_artisi_list.append(f"CN={d_cn}, V_tut={v_tut:.1f} m³ (+{qp_sonra - qp_once:.4f} m³/s)")

            durum_notu = "etkisiz (model belirsizliği içinde)" if abs(t_az_pct) <= 0.5 and idx_s > 0 else "normal"
            diz_rows.append({
                "adim": idx_s + 1, "yagis_mm": p_ana, "dis_cn": int(d_cn),
                "yaylacik_tutulan_m3": round(float(v_tut), 1),
                "vrb_toplam_hacim_once_m3": round(v_tot_once, 1),
                "vrb_toplam_hacim_sonra_m3": round(v_yay_sonra + v_vrb + v_dis, 1),
                "hacim_azalma_m3": round(h_az_m3, 1),
                "hacim_azalma_yuzde": round((h_az_m3 / v_tot_once * 100.0) if v_tot_once > 0 else 0.0, 2),
                "tepe_debi_once_m3_s": round(qp_once, 4),
                "tepe_debi_sonra_m3_s": round(qp_sonra, 4),
                "tepe_azalma_m3_s": round(t_az_m3s, 4),
                "tepe_azalma_yuzde": round(t_az_pct, 2),
                "tepe_zamani_once_dk": round(tp_once_dk, 1),
                "tepe_zamani_sonra_dk": round(tp_sonra_dk, 1),
                "tepe_kayma_dk": round(tp_sonra_dk - tp_once_dk, 1),
                "yorum": durum_notu,
            })

        y_arr = np.array(tepe_azalma_pct_arr)
        d2 = np.abs(np.diff(y_arr, n=2))
        diz_d2_m3 = float(v_adimlar[int(np.argmax(d2)) + 1]) if len(d2) > 0 else 0.0

        # Tekdüze artış başladıktan sonra (<%0,5 / 1000 m³) marjinal diz noktası
        mono_bas = 1
        for k in range(1, len(y_arr)):
            if y_arr[k] > 1.0 and all(y_arr[m] >= y_arr[m - 1] - 1e-6 for m in range(k, len(y_arr))):
                mono_bas = k
                break
        diz_marj_m3 = float(v_adimlar[-1])
        for k in range(mono_bas + 1, len(v_adimlar)):
            dv_bin = (v_adimlar[k] - v_adimlar[k - 1]) / 1000.0
            dy = y_arr[k] - y_arr[k - 1]
            if dv_bin > 0 and (dy / dv_bin) < 0.5:
                diz_marj_m3 = float(v_adimlar[k])
                break
        etkisiz_ust = float(max([v_adimlar[i] for i in range(len(y_arr)) if abs(y_arr[i]) <= 0.5] or [0.0]))
        diz_ozet[int(d_cn)] = {"d2_m3": diz_d2_m3, "marj_m3": diz_marj_m3, "etkisiz_ust_m3": etkisiz_ust, "maks_azalma_pct": float(y_arr[-1])}

    pd.DataFrame(diz_rows).to_csv(os.path.join(cikti, "sirt_vadi_diz.csv"), index=False, encoding="utf-8")

    # ------------------------------------------------------------------
    # Part B: Tüm VRB + Yaylacık Açık Alanları (200 m² eleme, oransal akış, yerel_fayda_%)
    # ------------------------------------------------------------------
    nuf_path = resolve_path(base_dir, vy.get("nufus_csv", ""))
    if nuf_path and os.path.exists(nuf_path) and "h3_id" in cells.columns:
        ndf = pd.read_csv(nuf_path)
        if "sentez_sinif" in ndf.columns and "sentez_sinif" not in cells.columns:
            cells = cells.merge(ndf[["h3_id", "sentez_sinif"]], on="h3_id", how="left")

    if "sentez_sinif" in cells.columns and (cells["sentez_sinif"] == "İkisi de Yüksek").any():
        cak_idx_set = set(cells.index[cells["sentez_sinif"] == "İkisi de Yüksek"])
    else:
        cak_idx_set = set(cells["toplam_hacim_m3"].nlargest(min(6, len(cells))).index)

    u69 = cells.geometry.union_all()
    osm_erisim = resolve_path(base_dir, args.osm_erisim) if args.osm_erisim else resolve_path(base_dir, vy.get("yollar_gpkg", ""))
    acik_layers = {}
    if osm_erisim and os.path.exists(osm_erisim):
        for lyr in ("parklar", "okullar", "otoparklar", "bos_alanlar"):
            try:
                g = gpd.read_file(osm_erisim, layer=lyr)
                if len(g) > 0:
                    if g.crs != cells.crs:
                        g = g.to_crs(cells.crs)
                    g["tur"] = lyr
                    acik_layers[lyr] = g
            except Exception:
                continue

    sizma_orta = float(b2.get("sizma_senaryolari_mm_saat", {}).get("orta", 15.0))
    olay_sa = float(b2.get("olay_suresi_saat", 24.0))
    downstream = cells["memba_yon_indeks"].astype(int).values
    n_cells = len(cells)

    # Binalar ve ekstra okul noktaları (bina oturumu düşme + okul adı çözme)
    bin_path = resolve_path(base_dir, args.binalar or vy.get("binalar_gpkg", ""))
    binalar_gdf = None
    extra_school_gdf = None
    if bin_path and os.path.exists(bin_path):
        try:
            binalar_gdf = gpd.read_file(bin_path, layer=vy.get("binalar_katman", "binalar"))
            if len(binalar_gdf) > 0 and binalar_gdf.crs != cells.crs:
                binalar_gdf = binalar_gdf.to_crs(cells.crs)
        except Exception:
            binalar_gdf = None
        try:
            extra_school_gdf = gpd.read_file(bin_path, layer="okullar")
            if len(extra_school_gdf) > 0 and extra_school_gdf.crs != cells.crs:
                extra_school_gdf = extra_school_gdf.to_crs(cells.crs)
        except Exception:
            extra_school_gdf = None

    # Yollar ve DEM (D8 tabanlı yönlendirilebilir yol akışı için)
    yollar_gdf = None
    if osm_erisim and os.path.exists(osm_erisim):
        try:
            yollar_gdf = gpd.read_file(osm_erisim, layer=vy.get("yollar_katman", "yollar"))
            if len(yollar_gdf) > 0 and yollar_gdf.crs != cells.crs:
                yollar_gdf = yollar_gdf.to_crs(cells.crs)
        except Exception:
            yollar_gdf = None
    if yollar_gdf is None and args.yollar and os.path.exists(resolve_path(base_dir, args.yollar)):
        try:
            yollar_gdf = gpd.read_file(resolve_path(base_dir, args.yollar), layer=vy.get("yollar_katman", "yollar"))
            if len(yollar_gdf) > 0 and yollar_gdf.crs != cells.crs:
                yollar_gdf = yollar_gdf.to_crs(cells.crs)
        except Exception:
            yollar_gdf = None

    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    dem_arr = None
    dem_tf = None
    d8_rc = None
    if dem_path and os.path.exists(dem_path):
        try:
            import rasterio
            with rasterio.open(dem_path) as ds:
                dem_arr = ds.read(1).astype(float)
                dem_tf = ds.transform
                nd = ds.nodata
                if nd is not None:
                    dem_arr[dem_arr == nd] = np.nan
            # D8 en dik iniş komşusu
            rows_d, cols_d = dem_arr.shape
            d8_r = np.full((rows_d, cols_d), -1, dtype=np.int32)
            d8_c = np.full((rows_d, cols_d), -1, dtype=np.int32)
            max_slp = np.zeros((rows_d, cols_d), dtype=float)
            px = abs(dem_tf.a)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    dist = px * (1.41421356 if (dr != 0 and dc != 0) else 1.0)
                    r0, r1 = max(0, -dr), min(rows_d, rows_d - dr)
                    c0, c1 = max(0, -dc), min(cols_d, cols_d - dc)
                    dz = dem_arr[r0:r1, c0:c1] - dem_arr[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
                    slp = dz / dist
                    better = np.isfinite(slp) & (slp > max_slp[r0:r1, c0:c1])
                    rr, cc = np.where(better)
                    d8_r[r0 + rr, c0 + cc] = r0 + rr + dr
                    d8_c[r0 + rr, c0 + cc] = c0 + cc + dc
                    max_slp[r0 + rr, c0 + cc] = slp[rr, cc]
            d8_rc = (d8_r, d8_c, rows_d, cols_d)
        except Exception:
            dem_arr = None
            d8_rc = None

    p80_val = 80.0
    q_road_m = float(_recompute_scs_q(np.array([float(b1.get("cn_tablosu", {}).get("cati_asfalt", 98))]), p80_val, ia_k)[0] / 1000.0)
    road_w = float(b1.get("yol_genislik_m", 7.0))

    def _yonlendirilebilir_yol_akisi(cand_geom) -> float:
        if yollar_gdf is None or len(yollar_gdf) == 0 or dem_arr is None or d8_rc is None:
            return 0.0
        from shapely.geometry import Point
        d8_r, d8_c, rows_d, cols_d = d8_rc
        ring50 = cand_geom.buffer(50.0).difference(cand_geom)
        idx_hits = list(yollar_gdf.sindex.intersection(ring50.bounds))
        if not idx_hits:
            return 0.0
        # Aday alan içi minimum kot
        bx0, by0, bx1, by1 = cand_geom.bounds
        c_min_r, c_min_c = ~dem_tf * (bx0, by1)
        c_max_r, c_max_c = ~dem_tf * (bx1, by0)
        r_lo, r_hi = max(0, int(np.floor(c_min_c)) - 1), min(rows_d, int(np.ceil(c_max_c)) + 2)
        c_lo, c_hi = max(0, int(np.floor(c_min_r)) - 1), min(cols_d, int(np.ceil(c_max_r)) + 2)
        sub_z = dem_arr[r_lo:r_hi, c_lo:c_hi]
        valid_z = sub_z[np.isfinite(sub_z)]
        min_z_area = float(np.min(valid_z)) if len(valid_z) > 0 else -1e9

        tot_road_m3 = 0.0
        for r_geom in yollar_gdf.geometry.iloc[idx_hits]:
            inter = r_geom.intersection(ring50)
            if inter.is_empty or inter.length <= 0:
                continue
            parts = list(inter.geoms) if hasattr(inter, "geoms") else [inter]
            for seg in parts:
                if seg.length <= 0:
                    continue
                n_sub = max(1, int(np.ceil(seg.length / 20.0)))
                sub_len = seg.length / n_sub
                for k_s in range(n_sub):
                    pt = seg.interpolate((k_s + 0.5) / n_sub, normalized=True)
                    col_f, row_f = ~dem_tf * (pt.x, pt.y)
                    rr, cc = int(np.floor(row_f)), int(np.floor(col_f))
                    if not (0 <= rr < rows_d and 0 <= cc < cols_d):
                        continue
                    z0 = dem_arr[rr, cc]
                    if not np.isfinite(z0) or z0 < min_z_area:
                        continue
                    # D8 izle: alanın içine giriyorsa zaten alana akıyordur; girmeden yanından geçip aşağı akıyorsa ekle
                    cr, cc_cur = rr, cc
                    enters_area = False
                    for _ in range(15):
                        nr, nc = int(d8_r[cr, cc_cur]), int(d8_c[cr, cc_cur])
                        if nr < 0 or nc < 0:
                            break
                        px_x, px_y = dem_tf * (nc + 0.5, nr + 0.5)
                        if cand_geom.contains(Point(px_x, px_y)):
                            enters_area = True
                            break
                        cr, cc_cur = nr, nc
                    if not enters_area:
                        tot_road_m3 += sub_len * road_w * q_road_m
        return tot_road_m3

    def _find_downstream_flood_cell(start_idx: int) -> int:
        cur = start_idx
        seen = set()
        while 0 <= cur < n_cells and cur not in seen:
            if cur in cak_idx_set:
                return cur
            seen.add(cur)
            nxt = int(downstream[cur])
            if nxt < 0:
                return cur
            cur = nxt
        return start_idx

    acik_rows = []
    for lyr, lgdf in acik_layers.items():
        in69 = lgdf[lgdf.geometry.intersects(u69)]
        for _, ar in in69.iterrows():
            inter_g = ar.geometry.intersection(u69)
            a_m2 = float(inter_g.area)
            if a_m2 < 200.0:
                continue

            ad, isletici = _resolve_osm_name_and_op(ar, lgdf, lyr, extra_school_gdf=extra_school_gdf, binalar_gdf=binalar_gdf)

            # Okul alanlarından OSM bina oturumlarını düş
            acik_m2 = a_m2
            if lyr == "okullar" and binalar_gdf is not None and len(binalar_gdf) > 0:
                b_idx = list(binalar_gdf.sindex.intersection(inter_g.bounds))
                if b_idx:
                    bins_in = binalar_gdf.geometry.iloc[b_idx]
                    bins_in = bins_in[bins_in.intersects(inter_g)]
                    if len(bins_in) > 0:
                        acik_m2 = max(0.0, float(inter_g.difference(bins_in.union_all()).area))

            # Hücre kesişim paylarına göre oransal ulaşan akış
            hit_idx = [i for i in range(n_cells) if cells.geometry.iloc[i].intersects(inter_g)]
            if not hit_idx:
                continue
            ulasan = 0.0
            area_by_mah: Dict[str, float] = {}
            in_cak = False
            for i in hit_idx:
                c_area = max(float(cells["alan_m2"].iloc[i]), 1.0)
                i_area = float(cells.geometry.iloc[i].intersection(inter_g).area)
                ulasan += float(cells["toplam_hacim_m3"].iloc[i]) * min(1.0, i_area / c_area)
                mh = str(cells["mahalle"].iloc[i])
                area_by_mah[mh] = area_by_mah.get(mh, 0.0) + i_area
                if i in cak_idx_set:
                    in_cak = True

            mahalle_ana = max(area_by_mah, key=area_by_mah.get)
            dom_cell = max(hit_idx, key=lambda i: float(cells.geometry.iloc[i].intersection(inter_g).area))
            hedef_cell = _find_downstream_flood_cell(dom_cell)
            hedef_akis = max(float(cells["toplam_hacim_m3"].iloc[hedef_cell]), 1.0)

            def _capped_pot(der_m: float) -> Tuple[float, float, float, float]:
                yuzey = acik_m2 * der_m
                alt_k = acik_m2 * 0.35 * 0.35
                q_inf = acik_m2 * (sizma_orta / 1000.0)
                bosalma_sa = (yuzey + alt_k) / max(q_inf, 1e-6)
                birikim_sa = min(olay_sa + bosalma_sa, ulasan / max(q_inf, 1e-6)) if ulasan > 0 else 0.0
                sizma = q_inf * birikim_sa
                tot = min(ulasan, yuzey + alt_k + sizma)
                # Bileşenleri ulaşan akış sınırına göre oransal ölçekle
                ham_tot = max(yuzey + alt_k + sizma, 1e-6)
                olcek = min(1.0, ulasan / ham_tot)
                return yuzey * olcek, alt_k * olcek, sizma * olcek, tot

            y15, a15, s15, t15 = _capped_pot(0.15)
            y30, a30, s30, t30 = _capped_pot(0.30)
            y50, a50, s50, t50 = _capped_pot(0.50)

            ek_kapasite = max(0.0, acik_m2 * 0.30 - ulasan)
            yol_akisi = _yonlendirilebilir_yol_akisi(inter_g)
            yerel_fayda = min(100.0, (min(t30, hedef_akis) / hedef_akis) * 100.0)
            acik_rows.append({
                "ad": ad,
                "tur": lyr,
                "mahalle": mahalle_ana,
                "alan_m2": round(a_m2, 1),
                "acik_alan_m2": round(acik_m2, 1),
                "ulasan_akis_m3": round(ulasan, 1),
                "potansiyel_015_m3": round(t15, 1),
                "potansiyel_030_m3": round(t30, 1),
                "potansiyel_050_m3": round(t50, 1),
                "alt_katman_030_m3": round(a30, 1),
                "sizma_030_m3": round(s30, 1),
                "ek_kapasite_m3": round(ek_kapasite, 1),
                "yonlendirilebilir_yol_akisi_m3": round(yol_akisi, 1),
                "isletici": isletici,
                "cakisma_hucresinde_mi": "evet" if in_cak else "hayır",
                "yerel_fayda_yuzde": round(yerel_fayda, 2),
            })

    ACIK_COLS = [
        "ad", "tur", "mahalle", "alan_m2", "acik_alan_m2", "ulasan_akis_m3",
        "potansiyel_015_m3", "potansiyel_030_m3", "potansiyel_050_m3",
        "alt_katman_030_m3", "sizma_030_m3", "ek_kapasite_m3", "yonlendirilebilir_yol_akisi_m3",
        "isletici", "cakisma_hucresinde_mi", "yerel_fayda_yuzde",
    ]
    acik_df = pd.DataFrame(acik_rows, columns=ACIK_COLS)
    if len(acik_df) > 0:
        acik_df = acik_df.sort_values(["cakisma_hucresinde_mi", "potansiyel_030_m3"], ascending=[False, False]).reset_index(drop=True)
    acik_df.to_csv(os.path.join(cikti, "acik_alan_potansiyeli.csv"), index=False, encoding="utf-8")

    # 6 çakışma hücresi ve tüm adaylar için tutma_potansiyeli.csv
    cak_df = acik_df[acik_df["cakisma_hucresinde_mi"] == "evet"] if len(acik_df) > 0 else acik_df
    p80_alan_ici = float(cells["yerel_hacim_m3"].sum())
    vrb_inen = float(cells[cells["cikis_noktasi"] == 1]["toplam_hacim_m3"].sum())
    p80 = 80.0
    dis85 = float(_recompute_scs_q(np.array([85.0]), p80, ia_k)[0] / 1000.0 * alan_disi_m2)
    dis90 = float(_recompute_scs_q(np.array([90.0]), p80, ia_k)[0] / 1000.0 * alan_disi_m2)

    # Havza geneli okul+park 0,30 m (ulaşan akış = havza toplamıyla sınırlı, "üst sınır")
    havza_acik_ha = 0.0
    if acik_layers and havza_gdf is not None and len(havza_gdf) > 0:
        hg = havza_gdf.geometry.iloc[0]
        for lyr in ("parklar", "okullar"):
            if lyr in acik_layers:
                in_h = acik_layers[lyr][acik_layers[lyr].geometry.intersects(hg)]
                if len(in_h) > 0:
                    havza_acik_ha += float(in_h.geometry.intersection(hg).area.sum() / 10000.0)
    havza_ham_30 = havza_acik_ha * 10000.0 * 0.30

    tutma_rows = []
    for col, lbl in [("potansiyel_015_m3", "0,15 m (6 çakışma hücresi)"), ("potansiyel_030_m3", "0,30 m (6 çakışma hücresi)"), ("potansiyel_050_m3", "0,50 m (6 çakışma hücresi)")]:
        vol = float(cak_df[col].sum()) if len(cak_df) > 0 else 0.0
        for dcn, dvol in ((85, dis85), (90, dis90)):
            htot = p80_alan_ici + dvol
            tutma_rows.append({
                "derinlik": lbl, "dis_cn": dcn, "hacim_m3": round(vol, 1),
                "oran_alan_ici": round(vol / max(p80_alan_ici, 1.0), 4),
                "oran_dis_havza": round(vol / max(dvol, 1.0), 4) if dvol > 0 else 0.0,
                "oran_havza_toplami": round(vol / max(htot, 1.0), 4),
                "oran_vrbye_inen": round(vol / max(vrb_inen + dvol, 1.0), 4),
            })

    # Tüm mahalle içi (VRB + Yaylacık) aday alanlar 0,30 m
    tum_mah_30 = float(acik_df["potansiyel_030_m3"].sum()) if len(acik_df) > 0 else 0.0
    for dcn, dvol in ((85, dis85), (90, dis90)):
        htot = p80_alan_ici + dvol
        tutma_rows.append({
            "derinlik": "0,30 m (tüm VRB+Yaylacık adayları)", "dis_cn": dcn, "hacim_m3": round(tum_mah_30, 1),
            "oran_alan_ici": round(tum_mah_30 / max(p80_alan_ici, 1.0), 4),
            "oran_dis_havza": round(tum_mah_30 / max(dvol, 1.0), 4) if dvol > 0 else 0.0,
            "oran_havza_toplami": round(tum_mah_30 / max(htot, 1.0), 4),
            "oran_vrbye_inen": round(tum_mah_30 / max(vrb_inen + dvol, 1.0), 4),
        })

    pd.DataFrame(tutma_rows).to_csv(os.path.join(cikti, "tutma_potansiyeli.csv"), index=False, encoding="utf-8")

    # 0,30 m 6-hücre tepe debisi etkisi
    pot30_cak = float(cak_df["potansiyel_030_m3"].sum()) if len(cak_df) > 0 else 0.0
    cak_ha = float(cak_df["alan_m2"].sum() / 10000.0) if len(cak_df) > 0 else 0.0
    q_yay80, _, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, p80, ia_k, dt_min, t_hr, 24.0)
    q_vrb80, _, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, p80, ia_k, dt_min, t_hr, 24.0)
    q_dis90, _, _ = _source_hydrograph(alan_disi_m2, 90.0, L_dis, S_dis, p80, ia_k, dt_min, t_hr, 24.0)
    q_80_once = q_yay80 + q_vrb80 + q_dis90
    q_80_sonra, _ = _level_pool_route(q_80_once, dt_min * 60.0, pot30_cak, max(cak_ha * 10000.0, 1.0), orifis_cap, cd)
    pot30_tepe_azalma = ((float(np.max(q_80_once)) - float(np.max(q_80_sonra))) / max(float(np.max(q_80_once)), 1e-9)) * 100.0
    pot30_gecikme = float((t_hr[int(np.argmax(q_80_sonra))] - t_hr[int(np.argmax(q_80_once))]) * 60.0)

    # D. Rapor (betik8_rapor.txt)
    p80_cn90_yay_tepe = pay_df[(pay_df["yagis_mm"] == float(args.yagis[0])) & (pay_df["dis_cn"] == int(args.dis_cn[-1])) & (pay_df["kaynak"].str.contains("Yaylacık"))]["tepe_debi_payi_yuzde"].iloc[0]
    anlamli = "Evet" if p80_cn90_yay_tepe >= 15.0 else "Hayır"
    d_info = diz_ozet[int(args.dis_cn[-1])]
    cakis_cevap = "Çakıştırıyor (geciktirme VRB tepesini artırıyor)" if cakisma_artisi_list else "Ayırıyor (tepeyi artırmıyor)"

    rapor_lines = [
        "Bu bir analiz çıktısıdır; tasarım önerisi içermez.",
        "",
        "=== BETİK 8: SIRT-VADİ TESTİ VE TUTMA POTANSİYELİ RAPORU ===",
        "Yöntemler: SCS-CN (USDA TR-55), Kirpich (1940) Tc, SCS Tip II (24 sa, varsayım), SCS Üçgen Birim Hidrografı, Seviye-Havuz (Storage-Indication) Öteleme.",
        "",
        "--- A1. VRB Çıkışında Kaynak Payları (24 sa, SCS Tip II) ---",
    ]
    for _, r in pay_df.iterrows():
        rapor_lines.append(f"  P={r['yagis_mm']} mm | Dış CN={r['dis_cn']} | {r['kaynak']}: Hacim={r['hacim_m3']:,.1f} m³ (%{r['toplam_hacim_payi_yuzde']}), Tepe Payı=%{r['tepe_debi_payi_yuzde']}")

    rapor_lines.append("\n--- A2. Diz Noktası Analizi (Yaylacık Tutma 0 -> Toplam Akış) ---")
    for dcn, info in diz_ozet.items():
        rapor_lines.append(
            f"  Dış CN={dcn}: ±%0,5 tepede etkisiz bölge (model belirsizliği içinde) <= {info['etkisiz_ust_m3']:,.1f} m³ | "
            f"İkinci fark diz noktası = {info['d2_m3']:,.1f} m³ | Tekdüze artış sonrası marjinal (<%0,5/1000 m³) diz noktası = {info['marj_m3']:,.1f} m³ | Maks azalma = %{info['maks_azalma_pct']:.2f}"
        )

    rapor_lines.append("\n--- A3. Zamanlama ve Duyarlılık (24 sa vs 6 sa) ---")
    for zr in zamanlama_rows:
        rapor_lines.append(f"  Süre={zr['sure_saat']} sa | P={zr['yagis_mm']} mm | CN={zr['dis_cn']}: tp_Yay={zr['tp_yay_dk']} dk, tp_VRB={zr['tp_vrb_dk']} dk, tp_Dış={zr['tp_dis_dk']} dk, tp_Toplam={zr['tp_toplam_dk']} dk")
    rapor_lines.append(f"  Geciktirme VRB tepesini artırıyor mu? {'EVET: ' + '; '.join(cakisma_artisi_list[:5]) if cakisma_artisi_list else 'Hayır.'}")

    rapor_lines.extend([
        "\n--- B. Açık Alan Tutma Potansiyeli (200 m² üstü, bina oturumu düşülmüş, ulaşan akışla sınırlı) ---",
        f"  6 çakışma hücresi açık alan = {cak_ha:.4f} ha (2,40 ha tahminiyle fark = {cak_ha - 2.40:+.4f} ha) | Tüm VRB+Yaylacık adayları = {len(acik_df)} alan ({acik_df['acik_alan_m2'].sum()/10000:.2f} ha açık alan).",
        f"  6 çakışma hücresi 0,30 m toplam tutma ({pot30_cak:,.1f} m³) VRB tepesini (P=80 mm, CN=90) %{pot30_tepe_azalma:.2f} düşürür, +{pot30_gecikme:.1f} dk geciktirir.",
        "\n--- A4. Sonuç Satırı (3 Evet/Hayır) ---",
        f"1. Yaylacık, VRB'deki tepe debinin anlamlı bir kısmını (>= %15) oluşturuyor mu? {anlamli} (%{p80_cn90_yay_tepe:.2f}).",
        f"2. Belirgin bir diz noktası var mı, kaç m³? Evet (ikinci fark: {d_info['d2_m3']:,.1f} m³; tekdüze sonrası marjinal: {d_info['marj_m3']:,.1f} m³; <= {d_info['etkisiz_ust_m3']:,.1f} m³ etkisiz).",
        f"3. Yaylacık'ta geciktirme tepeleri ayırıyor mu, çakıştırıyor mu? {cakis_cevap}.",
    ])

    with open(os.path.join(cikti, "betik8_rapor.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(rapor_lines) + "\n")

    # ------------------------------------------------------------------
    # E. Tetikli (Zamanlı) Tutma Testi (dt = 1 dk, P=80 ve 49.6 mm; CN=85 ve 90)
    # ------------------------------------------------------------------
    cak_mask = cells.index.isin(cak_idx_set)
    cak_m2 = float(cells.loc[cak_mask, "alan_m2"].sum())
    cak_cn = float(np.average(cells.loc[cak_mask, "cn_agirlikli"], weights=cells.loc[cak_mask, "alan_m2"])) if cak_m2 > 0 else 90.0
    L_cak, S_cak = _geom_L_S(cells[cak_mask], 500.0)

    dt_t = 1.0
    dt_t_sec = 60.0
    t_hr_t = np.arange(0.0, 28.0 + 1e-6, dt_t / 60.0)
    kaps_list = [2000.0, 4000.0, 6000.0, 8000.0, 10000.0, 15000.0, 20000.0]
    x_vals = [0.0, 5.0, 10.0, 12.0, 15.0, 20.0, 30.0]
    tet_rows = []
    kotu_neden_list: List[str] = []

    # 16 adayın kendi gelen su payları
    cand_ulasan = acik_df["ulasan_akis_m3"].astype(float).values if len(acik_df) > 0 else np.array([1.0])
    cand_pot30 = acik_df["potansiyel_030_m3"].astype(float).values if len(acik_df) > 0 else np.array([0.0])

    for p_mm in [p for p in args.yagis if p >= 40.0]:
        for d_cn in args.dis_cn:
            q_yay, v_yay_t, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_vrb, v_vrb_t, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_dis, _, _ = _source_hydrograph(alan_disi_m2, float(d_cn), L_dis, S_dis, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_6cak, _, _ = _source_hydrograph(cak_m2, cak_cn, L_cak, S_cak, p_mm, ia_k, dt_t, t_hr_t, 24.0)

            q_base = q_yay + q_vrb + q_dis
            qp_base = max(float(np.max(q_base)), 1e-9)
            tp_base_hr = float(t_hr_t[int(np.argmax(q_base))])
            qp_6_base = max(float(np.max(q_6cak)), 1e-9)
            tp_6_hr = float(t_hr_t[int(np.argmax(q_6cak))])

            # (a) Yaylacık ve (b) 6 çakışma hücresi
            for k_ad, q_target, q_other, tp_local in [
                ("Yaylacık hücreleri", q_yay, q_vrb + q_dis, tp_base_hr),
                ("6 çakışma hücresi açık alanları", q_6cak, (q_yay + q_vrb - q_6cak) + q_dis, tp_6_hr),
            ]:
                for v_cap in kaps_list:
                    q_pas = simulate_retention(q_target, dt_t_sec, v_cap, mode="pasif", t_hr=t_hr_t)
                    q_tot_p = q_pas.copy()
                    q_tot_p[:len(q_other)] += q_other
                    red_p = ((qp_base - float(np.max(q_tot_p))) / qp_base) * 100.0
                    del_p = (int(np.argmax(q_tot_p)) - int(np.argmax(q_base))) * dt_t
                    yerel_p = ((qp_6_base - float(np.max(q_pas))) / qp_6_base) * 100.0 if "6 çakışma" in k_ad else np.nan
                    tet_rows.append({
                        "konum": k_ad, "yagis_mm": p_mm, "dis_cn": int(d_cn),
                        "kapasite_m3": v_cap, "etkin_kapasite_m3": v_cap,
                        "isletme": "pasif", "x_dk": np.nan,
                        "vrb_tepe_azalma_yuzde": round(red_p, 2), "vrb_tepe_gecikme_dk": round(del_p, 1),
                        "yerel_6_hucre_tepe_azalma_yuzde": round(yerel_p, 2) if np.isfinite(yerel_p) else np.nan,
                    })
                    for x_dk in x_vals:
                        q_tet_vrb = simulate_retention(q_target, dt_t_sec, v_cap, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_base_hr, x_min=x_dk)
                        q_tot_t = q_tet_vrb.copy()
                        q_tot_t[:len(q_other)] += q_other
                        red_t = ((qp_base - float(np.max(q_tot_t))) / qp_base) * 100.0
                        del_t = (int(np.argmax(q_tot_t)) - int(np.argmax(q_base))) * dt_t
                        if "6 çakışma" in k_ad:
                            q_tet_loc = simulate_retention(q_6cak, dt_t_sec, v_cap, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_local, x_min=x_dk)
                            yerel_t = ((qp_6_base - float(np.max(q_tet_loc))) / qp_6_base) * 100.0
                            if yerel_t < yerel_p - 0.05 and len(kotu_neden_list) < 3:
                                kotu_neden_list.append(
                                    f"6 hücre yerel (P={p_mm}, V={v_cap:.0f}, X={x_dk:.0f} dk): tetikli %{yerel_t:.2f} < pasif %{yerel_p:.2f} "
                                    "(neden: X dk penceresi 6 hücrenin dik yükselen kolunun tamamını yakalamadan önce açıldığı için ilk tepe kısmı geçer)."
                                )
                        else:
                            yerel_t = np.nan
                        tet_rows.append({
                            "konum": k_ad, "yagis_mm": p_mm, "dis_cn": int(d_cn),
                            "kapasite_m3": v_cap, "etkin_kapasite_m3": v_cap,
                            "isletme": "tetikli", "x_dk": int(x_dk),
                            "vrb_tepe_azalma_yuzde": round(red_t, 2), "vrb_tepe_gecikme_dk": round(del_t, 1),
                            "yerel_6_hucre_tepe_azalma_yuzde": round(yerel_t, 2) if np.isfinite(yerel_t) else np.nan,
                        })

            # (c) 16 aday toplamı: her aday kendi gelen su hidrografıyla ötelenir
            q_vrb_yay = q_yay + q_vrb
            v_tot_ic = max(v_yay_t + v_vrb_t, 1.0)
            w_cands = np.clip(cand_ulasan / v_tot_ic, 0.0, 1.0)
            if w_cands.sum() > 0.99:
                w_cands = w_cands * (0.99 / w_cands.sum())
            q_unrouted = q_vrb_yay * (1.0 - w_cands.sum()) + q_dis

            for v_cap in kaps_list:
                olcek_cap = min(1.0, v_cap / max(tum_mah_30, 1.0))
                eff_tot = float((cand_pot30 * olcek_cap).sum())
                # Pasif
                q_cands_p = np.zeros(len(t_hr_t) + int(round(24.0 * 60.0)), dtype=float)
                for wi, ci_pot in zip(w_cands, cand_pot30):
                    q_ci = q_vrb_yay * wi
                    q_res_p = simulate_retention(q_ci, dt_t_sec, ci_pot * olcek_cap, mode="pasif", t_hr=t_hr_t)
                    q_cands_p[:len(q_res_p)] += q_res_p
                q_cands_p[:len(q_unrouted)] += q_unrouted
                red_p = ((qp_base - float(np.max(q_cands_p))) / qp_base) * 100.0
                del_p = (int(np.argmax(q_cands_p)) - int(np.argmax(q_base))) * dt_t
                tet_rows.append({
                    "konum": "16 aday toplamı (VRB+Yaylacık)", "yagis_mm": p_mm, "dis_cn": int(d_cn),
                    "kapasite_m3": v_cap, "etkin_kapasite_m3": round(eff_tot, 1),
                    "isletme": "pasif", "x_dk": np.nan,
                    "vrb_tepe_azalma_yuzde": round(red_p, 2), "vrb_tepe_gecikme_dk": round(del_p, 1),
                    "yerel_6_hucre_tepe_azalma_yuzde": np.nan,
                })
                for x_dk in x_vals:
                    q_cands_t = np.zeros_like(q_cands_p)
                    for wi, ci_pot in zip(w_cands, cand_pot30):
                        q_ci = q_vrb_yay * wi
                        q_res_t = simulate_retention(q_ci, dt_t_sec, ci_pot * olcek_cap, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_base_hr, x_min=x_dk)
                        q_cands_t[:len(q_res_t)] += q_res_t
                    q_cands_t[:len(q_unrouted)] += q_unrouted
                    red_t = ((qp_base - float(np.max(q_cands_t))) / qp_base) * 100.0
                    del_t = (int(np.argmax(q_cands_t)) - int(np.argmax(q_base))) * dt_t
                    tet_rows.append({
                        "konum": "16 aday toplamı (VRB+Yaylacık)", "yagis_mm": p_mm, "dis_cn": int(d_cn),
                        "kapasite_m3": v_cap, "etkin_kapasite_m3": round(eff_tot, 1),
                        "isletme": "tetikli", "x_dk": int(x_dk),
                        "vrb_tepe_azalma_yuzde": round(red_t, 2), "vrb_tepe_gecikme_dk": round(del_t, 1),
                        "yerel_6_hucre_tepe_azalma_yuzde": np.nan,
                    })

    tet_df = pd.DataFrame(tet_rows)
    tet_df.to_csv(os.path.join(cikti, "tetikli_tutma_sonuclari.csv"), index=False, encoding="utf-8")

    # Rapor: tetikli_tutma_rapor.txt (X=12 dk sensör medyanı, X=0..30 dk duyarlılığı)
    def _pick(kon, cap, isl, x=None):
        m = (tet_df["konum"] == kon) & (tet_df["yagis_mm"] == 80.0) & (tet_df["dis_cn"] == 90) & (tet_df["kapasite_m3"] == cap) & (tet_df["isletme"] == isl)
        if x is not None:
            m = m & (tet_df["x_dk"] == x)
        return float(tet_df.loc[m, "vrb_tepe_azalma_yuzde"].iloc[0])

    t_lines = [
        "Bu bir analiz çıktısıdır; tasarım katmanı veya öneri içermez.",
        "=== BETİK 8 EK ANALİZİ: PASİF VE TETİKLİ (ZAMANLI) TUTMA TESTİ (dt=1 dk) ===",
        "Kural: Tetikli işletmede hazne girişi kapalıdır; beklenen tepe zamanından X dk önce (X=0,5,10,12,15,20,30 dk) açılır, 24 saatte boşalır.",
        "Sensör uyarı süresi dağılımı (uyari_suresi.csv): 1,0–16,5 dk (medyan 12,3 dk -> X=12 dk gerçekçi sensör aralığı içinde).",
        "",
        "--- P=80 mm, Dış CN=90 Özet Tablosu (X=12 dk sensör medyanı) ---",
    ]
    sub_r = tet_df[(tet_df["yagis_mm"] == 80.0) & (tet_df["dis_cn"] == 90) & ((tet_df["isletme"] == "pasif") | (tet_df["x_dk"] == 12))]
    for _, rr in sub_r.iterrows():
        yl = f" | Yerel 6 hücre azalma=%{rr['yerel_6_hucre_tepe_azalma_yuzde']:.2f}" if pd.notna(rr["yerel_6_hucre_tepe_azalma_yuzde"]) else ""
        t_lines.append(f"  {rr['konum']} | V={rr['etkin_kapasite_m3']:,.0f} m³ | {rr['isletme']} | VRB Tepe Azalma=%{rr['vrb_tepe_azalma_yuzde']:.2f} | Gecikme=+{rr['vrb_tepe_gecikme_dk']:.0f} dk{yl}")
    if kotu_neden_list:
        t_lines.append("\n--- Yerel Tetikli < Pasif Durum Notları ---")
        t_lines.extend([f"  {kn}" for kn in kotu_neden_list])
    t_lines.extend([
        "",
        f"1) Yaylacık 10.000 m³ hazne pasif işletmede VRB tepesini %{_pick('Yaylacık hücreleri', 10000.0, 'pasif'):.2f}, tetikli işletmede (X=12 dk) %{_pick('Yaylacık hücreleri', 10000.0, 'tetikli', 12):.2f} düşürür.",
        f"2) 16 aday toplamı ({tum_mah_30:,.0f} m³) pasif işletmede VRB tepesini %{_pick('16 aday toplamı (VRB+Yaylacık)', 20000.0, 'pasif'):.2f}, tetikli işletmede (X=12 dk) %{_pick('16 aday toplamı (VRB+Yaylacık)', 20000.0, 'tetikli', 12):.2f} düşürür.",
        f"3) 6.000 m³ hazne (Yaylacık) pasif işletmede VRB tepesini %{_pick('Yaylacık hücreleri', 6000.0, 'pasif'):.2f}, tetikli işletmede (X=12 dk) %{_pick('Yaylacık hücreleri', 6000.0, 'tetikli', 12):.2f} düşürür.",
    ])
    with open(os.path.join(cikti, "tetikli_tutma_rapor.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(t_lines) + "\n")

    # ------------------------------------------------------------------
    # F. İki Bölmeli Hazne Testi (Pasif Yüzey + Tetikli Yeraltı, dt=1 dk, X=12 dk)
    # ------------------------------------------------------------------
    iki_rows = []
    oranlar = [(100, 0), (70, 30), (50, 50), (30, 70), (0, 100)]
    for p_mm in (80.0,):
        for d_cn in args.dis_cn:
            q_yay, _, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_vrb, _, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_dis, _, _ = _source_hydrograph(alan_disi_m2, float(d_cn), L_dis, S_dis, p_mm, ia_k, dt_t, t_hr_t, 24.0)
            q_6cak, _, _ = _source_hydrograph(cak_m2, cak_cn, L_cak, S_cak, p_mm, ia_k, dt_t, t_hr_t, 24.0)

            q_base = q_yay + q_vrb + q_dis
            qp_base = max(float(np.max(q_base)), 1e-9)
            tp_base_hr = float(t_hr_t[int(np.argmax(q_base))])
            qp_6_base = max(float(np.max(q_6cak)), 1e-9)
            tp_6_hr = float(t_hr_t[int(np.argmax(q_6cak))])

            for v_tot in (6000.0, 8000.0):
                for r_pas, r_tet in oranlar:
                    v_pas = v_tot * (r_pas / 100.0)
                    v_tet = v_tot * (r_tet / 100.0)
                    # VRB ölçeği (Yaylacık bölünmüş hazne)
                    q_p1 = simulate_retention(q_yay, dt_t_sec, v_pas, mode="pasif", t_hr=t_hr_t)
                    q_p1_storm = q_p1[:len(t_hr_t)]
                    q_p1_tail = q_p1[len(t_hr_t):]
                    q_p2 = simulate_retention(q_p1_storm, dt_t_sec, v_tet, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_base_hr, x_min=12.0)
                    q_tot_both = np.zeros(len(t_hr_t) + int(round(24.0 * 60.0)), dtype=float)
                    q_tot_both[:len(q_p2)] += q_p2
                    q_tot_both[len(t_hr_t):len(t_hr_t) + len(q_p1_tail)] += q_p1_tail
                    q_tot_both[:len(t_hr_t)] += (q_vrb + q_dis)
                    vrb_red = ((qp_base - float(np.max(q_tot_both))) / qp_base) * 100.0

                    # Yerel 6 çakışma hücresi ölçeği
                    ql_1 = simulate_retention(q_6cak, dt_t_sec, v_pas, mode="pasif", t_hr=t_hr_t)
                    ql_1_tail = ql_1[len(t_hr_t):]
                    ql_2 = simulate_retention(ql_1[:len(t_hr_t)], dt_t_sec, v_tet, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_6_hr, x_min=12.0)
                    ql_both = np.zeros_like(q_tot_both)
                    ql_both[:len(ql_2)] += ql_2
                    ql_both[len(t_hr_t):len(t_hr_t) + len(ql_1_tail)] += ql_1_tail
                    yerel_red = ((qp_6_base - float(np.max(ql_both))) / qp_6_base) * 100.0

                    iki_rows.append({
                        "yagis_mm": p_mm, "dis_cn": int(d_cn), "toplam_kapasite_m3": v_tot,
                        "oran": f"{r_pas}/{r_tet}", "pasif_yuzde": r_pas, "tetikli_yuzde": r_tet,
                        "yerel_6_tepe_azalma_yuzde": round(yerel_red, 2),
                        "vrb_tepe_azalma_yuzde": round(vrb_red, 2),
                        "denge_puani": round(min(yerel_red, vrb_red) + 0.5 * (yerel_red + vrb_red), 2),
                    })

    iki_df = pd.DataFrame(iki_rows)
    iki_df.to_csv(os.path.join(cikti, "iki_bolme_sonuclari.csv"), index=False, encoding="utf-8")

    ib_lines = [
        "Bu bir analiz çıktısıdır; tasarım katmanı veya öneri içermez.",
        "=== BETİK 8 EK ANALİZİ: İKİ BÖLMELİ HAZNE TESTİ (PASİF YÜZEY + TETİKLİ YERALTI, X=12 dk) ===",
        "",
    ]
    for _, rr in iki_df.iterrows():
        ib_lines.append(
            f"  CN={int(rr['dis_cn'])} | V={rr['toplam_kapasite_m3']:,.0f} m³ | Oran (Pasif/Tetikli)={rr['oran']} | "
            f"6 Hücre Yerel Azalma=%{rr['yerel_6_tepe_azalma_yuzde']:.2f} | VRB Tepe Azalma=%{rr['vrb_tepe_azalma_yuzde']:.2f}"
        )
    sub_90 = iki_df[iki_df["dis_cn"] == int(args.dis_cn[-1])]
    for vt in (6000.0, 8000.0):
        best = sub_90[sub_90["toplam_kapasite_m3"] == vt].sort_values("denge_puani", ascending=False).iloc[0]
        ib_lines.append(
            f"\nEn iyi denge ({vt:,.0f} m³, CN={int(best['dis_cn'])}): {best['oran']} (pasif/tetikli) -> "
            f"6 hücre yerel=%{best['yerel_6_tepe_azalma_yuzde']:.2f}, VRB tepe=%{best['vrb_tepe_azalma_yuzde']:.2f}."
        )
    with open(os.path.join(cikti, "iki_bolme_rapor.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(ib_lines) + "\n")

    # Alan-bazlı (her alan yalnızca kendi gelen su hidrografından tutar) karşılaştırma
    yay_cands = acik_df[acik_df["mahalle"] == "Yaylacık"] if len(acik_df) > 0 else pd.DataFrame()
    yay_ulasan = yay_cands["ulasan_akis_m3"].astype(float).values if len(yay_cands) > 0 else np.array([0.0])
    yay_pot30 = yay_cands["potansiyel_030_m3"].astype(float).values if len(yay_cands) > 0 else np.array([0.0])
    tot_yay_pot30 = max(float(yay_pot30.sum()), 1.0)

    ab_lines = [
        "",
        "--- Alan-Bazlı (Kendi Hidrografı) vs. Toplam-Hidrograf Karşılaştırması (P=80 mm, X=12 dk) ---",
        f"Yaylacık adayları ({len(yay_cands)} alan): toplam ulaşan akış={yay_ulasan.sum():,.1f} m³, toplam 0,30 m potansiyel={yay_pot30.sum():,.1f} m³",
    ]
    for d_cn in args.dis_cn:
        q_yay, v_yay_t, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_vrb, _, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_dis, _, _ = _source_hydrograph(alan_disi_m2, float(d_cn), L_dis, S_dis, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_base = q_yay + q_vrb + q_dis
        qp_base = max(float(np.max(q_base)), 1e-9)
        tp_base_hr = float(t_hr_t[int(np.argmax(q_base))])

        w_y = np.clip(yay_ulasan / max(v_yay_t, 1.0), 0.0, 1.0)
        if w_y.sum() > 0.99:
            w_y = w_y * (0.99 / w_y.sum())
        q_rem = q_yay * (1.0 - w_y.sum()) + q_vrb + q_dis

        for r_pas, r_tet in ((100, 0), (50, 50), (30, 70), (0, 100)):
            q_sum = np.zeros(len(t_hr_t) + int(round(24.0 * 60.0)), dtype=float)
            for wi, ui_cap in zip(w_y, yay_pot30):
                q_ci = q_yay * wi
                v_pas_i = ui_cap * (r_pas / 100.0)
                v_tet_i = ui_cap * (r_tet / 100.0)
                qp1 = simulate_retention(q_ci, dt_t_sec, v_pas_i, mode="pasif", t_hr=t_hr_t)
                qp2 = simulate_retention(qp1[:len(t_hr_t)], dt_t_sec, v_tet_i, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_base_hr, x_min=12.0)
                q_sum[:len(qp2)] += qp2
                q_sum[len(t_hr_t):len(t_hr_t) + len(qp1[len(t_hr_t):])] += qp1[len(t_hr_t):]
            q_sum[:len(t_hr_t)] += q_rem
            ab_vrb_red = ((qp_base - float(np.max(q_sum))) / qp_base) * 100.0

            # Toplam-hidrograf karşılığı (8.000 m³)
            m_tot = iki_df[(iki_df["dis_cn"] == int(d_cn)) & (iki_df["toplam_kapasite_m3"] == 8000.0) & (iki_df["oran"] == f"{r_pas}/{r_tet}")]
            tot_vrb_red = float(m_tot["vrb_tepe_azalma_yuzde"].iloc[0]) if len(m_tot) > 0 else 0.0
            ab_lines.append(
                f"  CN={int(d_cn)} | Oran={r_pas}/{r_tet} | Alan-Bazlı ({tot_yay_pot30:,.0f} m³): VRB=%{ab_vrb_red:.2f} | Toplam-Hidrograf (8.000 m³): VRB=%{tot_vrb_red:.2f}"
            )

    with open(os.path.join(cikti, "iki_bolme_rapor.txt"), "a", encoding="utf-8") as f:
        f.write("\n".join(ab_lines) + "\n")

    # ------------------------------------------------------------------
    # G. Yaylacık Ana Akış Hatları + 7 Yaylacık Adayı Tetikli Savak Analizi
    # ------------------------------------------------------------------
    yol_akis_gpkg = os.path.join(os.path.dirname(akis_gpkg), "akis_yollari.gpkg")
    if os.path.exists(yol_akis_gpkg) and len(yay_cands) > 0:
        ay_gdf = gpd.read_file(yol_akis_gpkg)
        if ay_gdf.crs != cells.crs:
            ay_gdf = ay_gdf.to_crs(cells.crs)
        if "toplam_hacim_m3" not in ay_gdf.columns and "h3_id" in ay_gdf.columns:
            ay_gdf = ay_gdf.merge(cells[["h3_id", "toplam_hacim_m3"]], on="h3_id", how="left")
        ay_gdf["toplam_hacim_m3"] = ay_gdf["toplam_hacim_m3"].fillna(0.0).astype(float)

        q_yay80, v_yay80_t, _ = _source_hydrograph(yay_m2, yay_cn, L_yay, S_yay, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_vrb80, _, _ = _source_hydrograph(vrb_ic_m2, vrb_ic_cn, L_vrb, S_vrb, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_dis90, _, _ = _source_hydrograph(alan_disi_m2, float(args.dis_cn[-1]), L_dis, S_dis, 80.0, ia_k, dt_t, t_hr_t, 24.0)
        q_base90 = q_yay80 + q_vrb80 + q_dis90
        qp_base90 = max(float(np.max(q_base90)), 1e-9)
        tp_base90_hr = float(t_hr_t[int(np.argmax(q_base90))])

        # Yaylacık aday geometrilerini bul
        yay_geoms: List[Tuple[str, object]] = []
        for _, yr in yay_cands.iterrows():
            yad = str(yr["ad"])
            ytur = str(yr["tur"])
            lg = acik_layers.get(ytur)
            g_match = None
            if lg is not None and len(lg) > 0:
                in_y = lg[lg.geometry.intersects(u69)]
                for _, gr in in_y.iterrows():
                    gn, _ = _resolve_osm_name_and_op(gr, lg, ytur, extra_school_gdf=extra_school_gdf, binalar_gdf=binalar_gdf)
                    if gn == yad:
                        g_match = gr.geometry.intersection(u69)
                        break
            if g_match is not None:
                yay_geoms.append((yad, g_match))

        savak_rows = []
        savak_rapor = [
            "Bu bir analiz çıktısıdır; tasarım katmanı veya öneri içermez.",
            "=== YAYLACIK ANA AKIŞ HATLARI VE TETİKLİ SAVAK ANALİZİ (P=80 mm, CN=90, X=12 dk) ===",
            "",
        ]
        for yad, yg in yay_geoms:
            h30 = ay_gdf[ay_gdf.geometry.intersects(yg.buffer(30.0))]
            h50 = ay_gdf[ay_gdf.geometry.intersects(yg.buffer(50.0))]
            v30 = float(h30["toplam_hacim_m3"].max()) if len(h30) > 0 else 0.0
            v50 = float(h50["toplam_hacim_m3"].max()) if len(h50) > 0 else 0.0
            oran_yay = (v50 / max(v_yay80_t, 1.0)) * 100.0

            w_hat = min(1.0, v50 / max(v_yay80_t, 1.0))
            q_hat = q_yay80 * w_hat
            q_rem_hat = q_yay80 * (1.0 - w_hat) + q_vrb80 + q_dis90
            qp_hat = max(float(np.max(q_hat)), 1e-9)
            tp_hat_hr = float(t_hr_t[int(np.argmax(q_hat))]) if v50 > 0 else tp_base90_hr

            max_vrb_red = 0.0
            for v_cap in (2000.0, 4000.0, 6000.0, 8000.0):
                eff_c = min(v_cap, v50)
                if eff_c > 0:
                    q_sv = simulate_retention(q_hat, dt_t_sec, eff_c, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_base90_hr, x_min=12.0)
                    q_tot_sv = q_sv.copy()
                    q_tot_sv[:len(q_rem_hat)] += q_rem_hat
                    vrb_r = ((qp_base90 - float(np.max(q_tot_sv))) / qp_base90) * 100.0
                    q_sv_loc = simulate_retention(q_hat, dt_t_sec, eff_c, mode="tetikli", t_hr=t_hr_t, t_peak_hr=tp_hat_hr, x_min=12.0)
                    loc_r = ((qp_hat - float(np.max(q_sv_loc))) / qp_hat) * 100.0
                else:
                    vrb_r, loc_r = 0.0, 0.0
                max_vrb_red = max(max_vrb_red, vrb_r)
                savak_rows.append({
                    "aday": yad, "hat_30m_m3": round(v30, 1), "hat_50m_m3": round(v50, 1),
                    "yaylacik_orani_yuzde": round(oran_yay, 2), "kapasite_m3": v_cap,
                    "etkin_tutma_m3": round(eff_c, 1),
                    "vrb_tepe_azalma_yuzde": round(vrb_r, 2), "yerel_hat_azalma_yuzde": round(loc_r, 2),
                })

            mumkun = "mümkün" if (v50 >= 2000.0 and max_vrb_red >= 0.5) else "mümkün değil"
            savak_rapor.append(
                f"  {yad}: 30m hat={v30:,.1f} m³, 50m hat={v50:,.1f} m³ (Yaylacık'ın %{oran_yay:.2f}'i) | "
                f"Ana akış hattından tetikli alma, {yad} için {mumkun}; VRB tepesi en fazla %{max_vrb_red:.2f} düşer."
            )

        pd.DataFrame(savak_rows).to_csv(os.path.join(cikti, "ana_akis_savak_sonuclari.csv"), index=False, encoding="utf-8")
        with open(os.path.join(cikti, "ana_akis_savak_rapor.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(savak_rapor) + "\n")

    print(f"BETIK8_TAMAMLANDI: {os.path.join(cikti, 'betik8_rapor.txt')}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Betik 8: Sırt-Vadi Testi ve Tutma Potansiyeli (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--yagis", nargs="+", type=float, default=[80.0, 49.6, 25.0])
    p.add_argument("--dis-cn", nargs="+", type=int, default=[85, 90])
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--hucreler", default=None)
    p.add_argument("--hucreler-katman", default=None)
    p.add_argument("--dem", default=None)
    p.add_argument("--binalar", default=None)
    p.add_argument("--yollar", default=None)
    p.add_argument("--osm-erisim", default=None)
    p.add_argument("--yesil", default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_sirt_vadi_testi(build_parser().parse_args())
