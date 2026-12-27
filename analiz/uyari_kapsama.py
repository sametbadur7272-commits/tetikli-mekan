# -*- coding: utf-8 -*-
"""Betik 4: Çok Kanallı Erken Uyarı Kapsama Hesabı (Genel Nüfus ve 65+)."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _within_distance_mask(cells: gpd.GeoDataFrame, pts_path: str | None, dist_m: float) -> np.ndarray:
    """Nokta katmanına yürüme mesafesi içindeki hücre maskesini döner."""
    if not pts_path or not os.path.exists(pts_path):
        return np.zeros(len(cells), dtype=float)
    pts = gpd.read_file(pts_path)
    if len(pts) == 0:
        return np.zeros(len(cells), dtype=float)
    if pts.crs != cells.crs:
        pts = pts.to_crs(cells.crs)
    buf = pts.geometry.buffer(dist_m).union_all()
    return cells.geometry.intersects(buf).astype(float).values


def run_uyari_kapsama(args: argparse.Namespace) -> gpd.GeoDataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b4 = cfg.get("betik4_uyari_kapsama", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)

    hucreler_path = resolve_path(base_dir, args.hucreler or vy["hucreler_gpkg"])
    hucreler_layer = args.hucreler_katman or vy.get("hucreler_katman", "aday_69")
    nufus_path = resolve_path(base_dir, args.nufus or vy.get("nufus_csv", ""))

    sms_oran = float(args.sms_penetrasyon if args.sms_penetrasyon is not None else b4.get("sms_penetrasyon", 0.85))
    muhtarlik_m = float(args.muhtarlik_mesafe_m if args.muhtarlik_mesafe_m is not None else b4.get("muhtarlik_mesafe_m", 400.0))
    bilgi_dk = float(args.bilgi_sure_dk if args.bilgi_sure_dk is not None else b4.get("bilgi_noktasi_sure_dk", 10.0))
    yurume_hizi = float(b4.get("yurume_hizi_m_dk", 70.0))
    bilgi_m = bilgi_dk * yurume_hizi
    komsu_oran = float(args.komsu_kapsama if args.komsu_kapsama is not None else b4.get("komsu_listesi_kapsama", 0.45))
    yas65_oran = float(args.yas65_orani if args.yas65_orani is not None else b4.get("yas_65_arti_orani", 0.11))

    try:
        cells = gpd.read_file(hucreler_path, layer=hucreler_layer).copy()
    except Exception:
        cells = gpd.read_file(hucreler_path).copy()
    if "h3_id" not in cells.columns:
        cells["h3_id"] = [f"H_{i:04d}" for i in range(len(cells))]

    if nufus_path and os.path.exists(nufus_path):
        ndf = pd.read_csv(nufus_path)
        if "nufus_tahmini" in ndf.columns and "h3_id" in ndf.columns:
            cells = cells.merge(ndf[["h3_id", "nufus_tahmini"]], on="h3_id", how="left")
    if "nufus_tahmini" not in cells.columns:
        cells["nufus_tahmini"] = 100.0
    cells["nufus_tahmini"] = cells["nufus_tahmini"].fillna(0.0).astype(float)
    cells["nufus_65_arti"] = np.round(cells["nufus_tahmini"].values * yas65_oran, 1)

    muh_path = resolve_path(base_dir, args.muhtarlik) if args.muhtarlik else None
    bilgi_path = resolve_path(base_dir, args.bilgi_noktalari) if args.bilgi_noktalari else None

    p_sms = np.full(len(cells), np.clip(sms_oran, 0.0, 1.0))
    p_sms_65 = np.full(len(cells), np.clip(sms_oran * 0.70, 0.0, 1.0))
    p_muh = _within_distance_mask(cells, muh_path, muhtarlik_m)
    p_bilgi = _within_distance_mask(cells, bilgi_path, bilgi_m)
    p_komsu = np.full(len(cells), np.clip(komsu_oran, 0.0, 1.0))

    # Bağımsız kanalların birleşik kapsaması: 1 - Π(1 - p_i)
    p_toplam = 1.0 - (1.0 - p_sms) * (1.0 - p_muh) * (1.0 - p_bilgi) * (1.0 - p_komsu)
    p_toplam_65 = 1.0 - (1.0 - p_sms_65) * (1.0 - p_muh) * (1.0 - p_bilgi) * (1.0 - p_komsu)

    cells["kapsama_sms_yuzde"] = np.round(p_sms * 100.0, 1)
    cells["kapsama_muhtarlik_yuzde"] = np.round(p_muh * 100.0, 1)
    cells["kapsama_bilgi_yuzde"] = np.round(p_bilgi * 100.0, 1)
    cells["kapsama_komsu_yuzde"] = np.round(p_komsu * 100.0, 1)
    cells["toplam_kapsama_yuzde"] = np.round(p_toplam * 100.0, 1)
    cells["toplam_kapsama_65_yuzde"] = np.round(p_toplam_65 * 100.0, 1)

    tot_pop = max(float(cells["nufus_tahmini"].sum()), 1e-6)
    tot_65 = max(float(cells["nufus_65_arti"].sum()), 1e-6)

    ozet_satirlar = [
        {"kanal": "SMS", "genel_kapsama_yuzde": round(float((cells["nufus_tahmini"] * p_sms).sum() / tot_pop * 100), 2),
         "yas_65_arti_kapsama_yuzde": round(float((cells["nufus_65_arti"] * p_sms_65).sum() / tot_65 * 100), 2)},
        {"kanal": "Muhtarlık", "genel_kapsama_yuzde": round(float((cells["nufus_tahmini"] * p_muh).sum() / tot_pop * 100), 2),
         "yas_65_arti_kapsama_yuzde": round(float((cells["nufus_65_arti"] * p_muh).sum() / tot_65 * 100), 2)},
        {"kanal": "Bilgi Noktası", "genel_kapsama_yuzde": round(float((cells["nufus_tahmini"] * p_bilgi).sum() / tot_pop * 100), 2),
         "yas_65_arti_kapsama_yuzde": round(float((cells["nufus_65_arti"] * p_bilgi).sum() / tot_65 * 100), 2)},
        {"kanal": "Komşu Listesi", "genel_kapsama_yuzde": round(float((cells["nufus_tahmini"] * p_komsu).sum() / tot_pop * 100), 2),
         "yas_65_arti_kapsama_yuzde": round(float((cells["nufus_65_arti"] * p_komsu).sum() / tot_65 * 100), 2)},
        {"kanal": "TOPLAM (Birleşik)", "genel_kapsama_yuzde": round(float((cells["nufus_tahmini"] * p_toplam).sum() / tot_pop * 100), 2),
         "yas_65_arti_kapsama_yuzde": round(float((cells["nufus_65_arti"] * p_toplam_65).sum() / tot_65 * 100), 2)},
    ]
    ozet_df = pd.DataFrame(ozet_satirlar)

    gpkg_out = os.path.join(cikti_dizini, "uyari_kapsama.gpkg")
    csv_out = os.path.join(cikti_dizini, "uyari_kapsama.csv")
    ozet_out = os.path.join(cikti_dizini, "uyari_ozet.csv")
    png_out = os.path.join(cikti_dizini, "uyari_kapsama.png")

    cells.to_file(gpkg_out, layer="uyari_kapsama", driver="GPKG")
    cells.drop(columns=["geometry"]).to_csv(csv_out, index=False, encoding="utf-8")
    ozet_df.to_csv(ozet_out, index=False, encoding="utf-8")

    fig, ax = plt.subplots(figsize=(8.8, 7.6), dpi=200)
    cells.plot(column="toplam_kapsama_65_yuzde", cmap="YlGn", vmin=0, vmax=100, linewidth=0.6, edgecolor="#333333",
               legend=True, legend_kwds={"label": "65+ Uyarı Kapsaması (%)", "shrink": 0.72}, ax=ax)
    ax.set_title(
        f"Çok Kanallı Uyarı Kapsaması (Genel: %{ozet_satirlar[-1]['genel_kapsama_yuzde']:.1f} | 65+: %{ozet_satirlar[-1]['yas_65_arti_kapsama_yuzde']:.1f})",
        fontsize=11.5, fontweight="bold", pad=10,
    )
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(cells.total_bounds))
    fig.text(0.01, 0.01, cfg.get("betik5_pafta_gorsel", {}).get("kaynak_notu", "BUCASU"), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(png_out, dpi=200)
    plt.close(fig)

    sms_kaynak = str(b4.get("sms_kaynak", "varsayım"))
    muh_kaynak = str(b4.get("muhtarlik_kaynak", "varsayım"))
    komsu_kaynak = str(b4.get("komsu_kaynak", "varsayım"))
    yas65_kaynak = str(b4.get("yas_65_arti_kaynak", "varsayım (doğrulanmadı)"))

    log_varsayimlar(
        "Betik 4 - uyari_kapsama.py",
        [
            f"SMS penetrasyonu = %{sms_oran*100:.0f} (kaynak: {sms_kaynak}); 65+ dijital erişim katsayısı = 0.70 (varsayım).",
            f"Muhtarlık yürüme mesafesi = {muhtarlik_m:.0f} m (kaynak: {muh_kaynak}).",
            f"Bilgi noktası yürüme süresi eşiği = {bilgi_dk:.0f} dk ({bilgi_m:.0f} m; hız = {yurume_hizi:.0f} m/dk, varsayım).",
            f"Komşu listesi kapsama oranı = %{komsu_oran*100:.0f} (kaynak: {komsu_kaynak}).",
            f"65+ nüfus oranı = {yas65_oran:.2f} × dasimetrik hücre nüfusu (kaynak: {yas65_kaynak}).",
            f"Özet: Genel toplam kapsama = %{ozet_satirlar[-1]['genel_kapsama_yuzde']:.1f} | 65+ toplam kapsama = %{ozet_satirlar[-1]['yas_65_arti_kapsama_yuzde']:.1f}.",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return cells


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Uyarı Kapsama Hesap Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--hucreler", default=None, help="Hücre poligonları GPKG")
    p.add_argument("--hucreler-katman", default=None, help="Hücre katman adı")
    p.add_argument("--nufus", default=None, help="Nüfus CSV")
    p.add_argument("--sms-penetrasyon", type=float, default=None, help="SMS penetrasyon oranı (0-1)")
    p.add_argument("--muhtarlik", default=None, help="Muhtarlık nokta katmanı (opsiyonel)")
    p.add_argument("--muhtarlik-mesafe-m", type=float, default=None, help="Muhtarlık yürüme mesafesi (m)")
    p.add_argument("--bilgi-noktalari", default=None, help="Kullanıcı bilgi noktaları katmanı (opsiyonel)")
    p.add_argument("--bilgi-sure-dk", type=float, default=None, help="Bilgi noktası yürüme süresi eşiği (dk)")
    p.add_argument("--komsu-kapsama", type=float, default=None, help="Komşu listesi kapsama oranı (0-1)")
    p.add_argument("--yas65-orani", type=float, default=None, help="65+ yaş nüfus oranı (0-1)")
    p.add_argument("--cevrimdisi", action="store_true", help="Tamamen yerel dosyalarla çalışır")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_uyari_kapsama(build_parser().parse_args())
