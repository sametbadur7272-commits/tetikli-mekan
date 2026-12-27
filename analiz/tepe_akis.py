# -*- coding: utf-8 -*-
"""Tepe Akışı ve Seviye-Havuz (Level-Pool / Storage-Indication) Öteleme."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir

_SCS_TYPE2_HR = np.arange(0.0, 24.5, 1.0)
_SCS_TYPE2_FRAC = np.array([
    0.000, 0.011, 0.022, 0.035, 0.048, 0.063, 0.080, 0.099,
    0.120, 0.147, 0.181, 0.235, 0.663, 0.772, 0.820, 0.854,
    0.880, 0.902, 0.921, 0.938, 0.952, 0.965, 0.977, 0.989, 1.000,
])


def _scs_type2_cumulative(t_hr: np.ndarray) -> np.ndarray:
    return np.interp(t_hr, _SCS_TYPE2_HR, _SCS_TYPE2_FRAC)


def _convolve_uh(excess_mm: np.ndarray, area_km2: float, tc_min: float, dt_min: float) -> np.ndarray:
    dt_hr = dt_min / 60.0
    tc_hr = max(tc_min / 60.0, 0.05)
    tp_hr = 0.6 * tc_hr + 0.5 * dt_hr
    tb_hr = 2.67 * tp_hr
    qp_per_mm = (0.208 * area_km2) / max(tp_hr, 1e-4)

    n_uh = max(int(np.ceil(tb_hr / dt_hr)) + 1, 3)
    t_uh = np.arange(n_uh) * dt_hr
    uh = np.where(
        t_uh <= tp_hr,
        qp_per_mm * (t_uh / max(tp_hr, 1e-4)),
        np.maximum(0.0, qp_per_mm * (1.0 - (t_uh - tp_hr) / max(tb_hr - tp_hr, 1e-4))),
    )
    return np.convolve(excess_mm, uh)[: len(excess_mm)]


def _level_pool_route(inflow: np.ndarray, dt_sec: float, s_max_m3: float, alan_havuz_m2: float, orifis_cap_m: float, cd: float) -> Tuple[np.ndarray, np.ndarray]:
    """Storage-indication (seviye-havuz) öteleme: 2S/dt + O eğrisiyle çözüm."""
    if s_max_m3 <= 0 or alan_havuz_m2 <= 0:
        return inflow.copy(), np.zeros_like(inflow)

    a_orifis = np.pi * (orifis_cap_m / 2.0) ** 2
    h_max = s_max_m3 / alan_havuz_m2

    # Depolama (S) ve Çıkış (O) eğrisi (dolup taşma dahil)
    s_grid = np.linspace(0.0, s_max_m3 * 2.5, 400)
    h_grid = np.minimum(s_grid / alan_havuz_m2, h_max)
    o_orifis = cd * a_orifis * np.sqrt(2.0 * 9.81 * np.maximum(h_grid, 0.0))
    # Kapasite dolunca taşma savağı (geniş başlıklı savak yaklaşımı)
    h_over = np.maximum(0.0, (s_grid - s_max_m3) / alan_havuz_m2)
    o_spill = 1.7 * max(np.sqrt(alan_havuz_m2), 2.0) * (h_over ** 1.5)
    o_grid = o_orifis + o_spill
    lhs_grid = (2.0 * s_grid / dt_sec) + o_grid

    outflow = np.zeros_like(inflow)
    storage = np.zeros_like(inflow)
    s1 = 0.0
    o1 = 0.0
    for k in range(len(inflow) - 1):
        rhs = inflow[k] + inflow[k + 1] + (2.0 * s1 / dt_sec) - o1
        o2 = float(np.interp(rhs, lhs_grid, o_grid))
        s2 = float(np.interp(rhs, lhs_grid, s_grid))
        outflow[k + 1] = o2
        storage[k + 1] = s2
        s1, o1 = s2, o2
    return outflow, storage


def run_tepe_akis(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b1 = cfg.get("betik1_akis_hacmi", {})
    ta_cfg = cfg.get("tepe_akis", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi")
    p_mm = float(args.yagis_mm if args.yagis_mm is not None else b1.get("yagis_mm", 80.0))
    ia_k = float(b1.get("ia_katsayisi", 0.2))
    dt_min = float(args.zaman_adimi_dk if args.zaman_adimi_dk is not None else ta_cfg.get("zaman_adimi_dk", 10.0))
    orifis_cap = float(args.bosaltma_agzi_capi_m if args.bosaltma_agzi_capi_m is not None else ta_cfg.get("bosaltma_agzi_capi_m", 0.15))
    cd = float(ta_cfg.get("orifis_cd", 0.61))

    havza_gpkg = os.path.join(os.path.dirname(akis_gpkg), "vrb_memba_havzasi.gpkg")
    if os.path.exists(havza_gpkg):
        hgdf = gpd.read_file(havza_gpkg)
        area_ha = float(hgdf["toplam_ha"].iloc[0]) if "toplam_ha" in hgdf.columns else float(cells["alan_m2"].sum() / 10000.0)
    else:
        area_ha = float(cells["alan_m2"].sum() / 10000.0)
    area_km2 = area_ha / 100.0

    yollari_gpkg = os.path.join(os.path.dirname(akis_gpkg), "akis_yollari.gpkg")
    if os.path.exists(yollari_gpkg):
        ygdf = gpd.read_file(yollari_gpkg)
        L_m = float(ygdf.geometry.length.max()) if len(ygdf) > 0 else float(ta_cfg.get("varsayilan_akis_uzunlugu_m", 1200.0))
    else:
        L_m = float(ta_cfg.get("varsayilan_akis_uzunlugu_m", 1200.0))

    dz = max(float(cells["ort_yukseklik_m"].max() - cells["ort_yukseklik_m"].min()), 1.0)
    slope = max(dz / max(L_m, 100.0), 0.002)
    tc_min = 0.01947 * (L_m ** 0.77) * (slope ** -0.385)

    cn_ort = float(np.average(cells["cn_agirlikli"].astype(float).values, weights=cells["alan_m2"].astype(float).values))
    s_mm = 25400.0 / cn_ort - 254.0
    ia_mm = ia_k * s_mm

    t_hr = np.arange(0.0, 26.0 + 1e-6, dt_min / 60.0)
    p_cum = p_mm * _scs_type2_cumulative(np.minimum(t_hr, 24.0))
    q_cum_once = np.where(p_cum > ia_mm, ((p_cum - ia_mm) ** 2) / (p_cum - ia_mm + s_mm), 0.0)
    ex_once = np.diff(q_cum_once, prepend=0.0)
    debi_once = _convolve_uh(ex_once, area_km2, tc_min, dt_min)

    # Depolama yapan müdahaleleri oku (su_meydani, yeralti_depo, yagmur_bahcesi, biyo_hendek*)
    detay_csv = os.path.join(cikti, "tutma_mudahale_detay.csv")
    s_max_m3 = 0.0
    alan_havuz_m2 = 0.0
    if os.path.exists(detay_csv):
        ddf = pd.read_csv(detay_csv)
        dep_turler = {"su_meydani", "yeralti_depo", "yagmur_bahcesi", "biyo_hendek", "biyo_hendek_kademeli", "okul_su_meydani"}
        sub_d = ddf[ddf["tur"].astype(str).str.lower().isin(dep_turler)]
        if len(sub_d) > 0:
            s_max_m3 = float((sub_d["yuzey_m3"] + sub_d["alt_katman_m3"]).sum())
            alan_havuz_m2 = float(sub_d["alan_m2"].sum())

    if s_max_m3 > 0 and alan_havuz_m2 > 0:
        debi_sonra, depo_seri = _level_pool_route(debi_once, dt_min * 60.0, s_max_m3, alan_havuz_m2, orifis_cap, cd)
    else:
        debi_sonra = debi_once.copy()
        depo_seri = np.zeros_like(debi_once)

    qp_once = float(np.max(debi_once))
    tp_once_dk = float(t_hr[int(np.argmax(debi_once))] * 60.0)
    qp_sonra = float(np.max(debi_sonra))
    tp_sonra_dk = float(t_hr[int(np.argmax(debi_sonra))] * 60.0)
    azalma_yuzde = ((qp_once - qp_sonra) / qp_once * 100.0) if qp_once > 0 else 0.0
    gecikme_dk = tp_sonra_dk - tp_once_dk

    gecikme_not = "Normal öteleme gecikmesi"
    if gecikme_dk <= 0:
        gecikme_not = "Depolama hacmi tepe öncesi tamamen dolup savaktan taştı veya zaman adımı gecikmeden büyük."

    hid_df = pd.DataFrame({
        "zaman_saat": np.round(t_hr, 3),
        "yagis_birikimli_mm": np.round(p_cum, 2),
        "debi_once_m3_s": np.round(debi_once, 4),
        "debi_sonra_m3_s": np.round(debi_sonra, 4),
        "depolanan_m3": np.round(depo_seri, 1),
    })
    hid_df.to_csv(os.path.join(cikti, "tepe_akis_hidrograf.csv"), index=False, encoding="utf-8")

    ozet_df = pd.DataFrame([{
        "kirpich_tc_dk": round(tc_min, 2),
        "depolama_kapasite_m3": round(s_max_m3, 1),
        "bosaltma_agzi_capi_m": orifis_cap,
        "tepe_debi_once_m3_s": round(qp_once, 4),
        "tepe_debi_sonra_m3_s": round(qp_sonra, 4),
        "tepe_azalma_yuzde": round(azalma_yuzde, 2),
        "tepe_zamani_once_dk": round(tp_once_dk, 1),
        "tepe_zamani_sonra_dk": round(tp_sonra_dk, 1),
        "tepe_gecikmesi_dk": round(gecikme_dk, 1),
        "gecikme_notu": gecikme_not,
    }])
    ozet_df.to_csv(os.path.join(cikti, "tepe_akis_ozet.csv"), index=False, encoding="utf-8")

    fig, ax = plt.subplots(figsize=(9.5, 5.8), dpi=200)
    ax.plot(t_hr, debi_once, color="#dc2626", linewidth=2.2, label=f"Önce (Tepe: {qp_once:.3f} m³/s @ {tp_once_dk/60:.2f} sa)")
    if s_max_m3 > 0:
        ax.plot(t_hr, debi_sonra, color="#0284c7", linewidth=2.2, linestyle="--",
                label=f"Sonra Level-Pool (Tepe: {qp_sonra:.3f} m³/s @ {tp_sonra_dk/60:.2f} sa | -%{azalma_yuzde:.1f}, +{gecikme_dk:.0f} dk)")
    ax.set_title(f"Seviye-Havuz Ötelemeli Akış Hidrografı (Kirpich Tc={tc_min:.1f} dk, Orifis Ø={orifis_cap:.2f} m)", fontsize=11, fontweight="bold")
    ax.set_xlabel("Zaman (saat)")
    ax.set_ylabel("Debi (m³/s)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper right", fontsize=8.5)
    fig.text(0.01, 0.01, "Varsayım: 24 saatlik SCS Tip II tasarım yağışı ve seviye-havuz (storage-indication) ötelemesi | BUCASU", fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(os.path.join(cikti, "tepe_akis.png"), dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "tepe_akis.py",
        [
            f"Kirpich Tc = {tc_min:.2f} dk, SCS Tip II (varsayım), Level-Pool öteleme (S_max = {s_max_m3:,.1f} m³, orifis çapı = {orifis_cap} m, dt = {dt_min} dk).",
            f"Özet: Tepe debi önce = {qp_once:.4f} m³/s -> sonra = {qp_sonra:.4f} m³/s (-%{azalma_yuzde:.1f}) | Gecikme = +{gecikme_dk:.1f} dk ({gecikme_not}).",
        ],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return ozet_df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Tepe Akışı ve Seviye-Havuz Öteleme Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--yagis-mm", type=float, default=None)
    p.add_argument("--zaman-adimi-dk", type=float, default=None)
    p.add_argument("--bosaltma-agzi-capi-m", type=float, default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_tepe_akis(build_parser().parse_args())
