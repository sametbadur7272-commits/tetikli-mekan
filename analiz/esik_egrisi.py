# -*- coding: utf-8 -*-
"""Betik 7: Yağış–Akış Eşik Eğrisi (Yalnızca Tehlike Analizi; Eşik/Kademe Seçmez)."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from akis_hacmi import build_parser as p1_parser, run_akis_hacmi
from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _scs_q(cn: np.ndarray | float, p_mm: float, ia_katsayi: float) -> np.ndarray | float:
    s_mm = 25400.0 / cn - 254.0
    ia_mm = ia_katsayi * s_mm
    return np.where(p_mm > ia_mm, ((p_mm - ia_mm) ** 2) / (p_mm - ia_mm + s_mm), 0.0)


def run_esik_egrisi(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b1 = cfg.get("betik1_akis_hacmi", {})
    b5 = cfg.get("betik5_pafta_gorsel", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)

    toprak_grubu = str(args.toprak_grubu or b1.get("hidrolojik_toprak_grubu", "C")).upper()
    ia_katsayi = float(b1.get("ia_katsayisi", 0.2))
    vrb_ad = b1.get("vrb_mahalle_adi", "Vali Rahmi Bey")
    fark = float(b1.get("toprak_grubu_fark", {}).get(toprak_grubu, 0))
    dpi = int(b5.get("dpi", 200))
    kaynak = str(b5.get("kaynak_notu", "BUCASU"))

    akis_gpkg = os.path.join(cikti_dizini, "akis_hacmi.gpkg")
    if not os.path.exists(akis_gpkg):
        a1 = p1_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti_dizini, "--toprak-grubu", toprak_grubu])
        for k in ("hucreler", "hucreler_katman", "binalar", "yollar", "dem", "akis", "yesil"):
            if getattr(args, k, None) is not None:
                setattr(a1, k, getattr(args, k))
        run_akis_hacmi(a1)

    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi").copy()
    cn = np.clip(cells["cn_agirlikli"].astype(float).values, 30.0, 99.0)
    alan_m2 = cells["alan_m2"].astype(float).values
    downstream = cells["memba_yon_indeks"].astype(int).values
    n = len(cells)
    indeg = np.zeros(n, dtype=int)
    for i in range(n):
        j = downstream[i]
        if 0 <= j < n:
            indeg[j] += 1
    q_topo = [i for i in range(n) if indeg[i] == 0]
    order = []
    idx_q = 0
    while idx_q < len(q_topo):
        u = q_topo[idx_q]
        idx_q += 1
        order.append(u)
        j = downstream[u]
        if 0 <= j < n:
            indeg[j] -= 1
            if indeg[j] == 0:
                q_topo.append(j)
    if len(order) < n:
        seen_o = set(order)
        order.extend([i for i in range(n) if i not in seen_o])

    vrb_cikis_mask = (cells["mahalle"] == vrb_ad) & (cells["cikis_noktasi"] == 1)
    if not vrb_cikis_mask.any():
        vrb_cikis_mask = cells["mahalle"] == vrb_ad
    if not vrb_cikis_mask.any():
        vrb_cikis_mask = cells["cikis_noktasi"] == 1

    # Alan dışı memba havzası alanı (ha)
    alan_disi_m2 = 0.0
    havza_gpkg = os.path.join(cikti_dizini, "vrb_memba_havzasi.gpkg")
    if os.path.exists(havza_gpkg):
        hgdf = gpd.read_file(havza_gpkg)
        if "alan_disi_ha" in hgdf.columns and len(hgdf) > 0:
            alan_disi_m2 = float(hgdf["alan_disi_ha"].iloc[0]) * 10000.0

    dis_cn_85 = float(np.clip(85.0 + fark, 30.0, 98.0))
    dis_cn_90 = float(np.clip(90.0 + fark, 30.0, 98.0))

    # Hücre bazında akış başlangıç eşiği Ia (mm)
    s_hucre = 25400.0 / cn - 254.0
    ia_hucre = ia_katsayi * s_hucre
    ia_min, ia_med, ia_max = float(np.min(ia_hucre)), float(np.median(ia_hucre)), float(np.max(ia_hucre))

    p_degerleri = np.arange(float(args.p_min), float(args.p_maks) + 1e-6, float(args.adim))
    satirlar = []

    for p_mm in p_degerleri:
        q_mm = _scs_q(cn, p_mm, ia_katsayi)
        yerel_m3 = (q_mm / 1000.0) * alan_m2
        gelen_m3 = np.zeros(n, dtype=float)
        toplam_m3 = yerel_m3.copy()
        for i in order:
            toplam_m3[i] = yerel_m3[i] + gelen_m3[i]
            j = downstream[i]
            if 0 <= j < n:
                gelen_m3[j] += toplam_m3[i]

        yagis_hacmi = (p_mm / 1000.0) * float(alan_m2.sum())
        alan_ici_akis = float(yerel_m3.sum())
        vrb_alan_ici = float(toplam_m3[vrb_cikis_mask.values].sum())

        q_dis_85 = float(_scs_q(dis_cn_85, p_mm, ia_katsayi))
        q_dis_90 = float(_scs_q(dis_cn_90, p_mm, ia_katsayi))
        vrb_havza_85 = vrb_alan_ici + (q_dis_85 / 1000.0) * alan_disi_m2
        vrb_havza_90 = vrb_alan_ici + (q_dis_90 / 1000.0) * alan_disi_m2
        katsayi = (alan_ici_akis / yagis_hacmi) if yagis_hacmi > 0 else 0.0

        satirlar.append({
            "yagis_mm": round(float(p_mm), 1),
            "yagis_hacmi_m3": round(yagis_hacmi, 1),
            "alan_ici_toplam_akis_m3": round(alan_ici_akis, 1),
            "vrb_alan_ici_m3": round(vrb_alan_ici, 1),
            "vrb_havza_dahil_cn85_m3": round(vrb_havza_85, 1),
            "vrb_havza_dahil_cn90_m3": round(vrb_havza_90, 1),
            "akis_katsayisi": round(katsayi, 4),
        })

    df = pd.DataFrame(satirlar)
    csv_out = os.path.join(cikti_dizini, "esik_egrisi.csv")
    png_out = os.path.join(cikti_dizini, "esik_egrisi.png")
    df.to_csv(csv_out, index=False, encoding="utf-8")

    # Grafik (Betik 5 stili, 200 dpi)
    fig, ax = plt.subplots(figsize=(9.5, 6.2), dpi=dpi)
    ax.plot(df["yagis_mm"], df["alan_ici_toplam_akis_m3"], color="#0284c7", linewidth=2.2, marker="o", markersize=3.5, label="Alan içi toplam akış (m³)")
    ax.plot(df["yagis_mm"], df["vrb_alan_ici_m3"], color="#0f766e", linewidth=2.0, linestyle="--", label="VRB'ye ulaşan alan içi hacim (m³)")
    ax.plot(df["yagis_mm"], df["vrb_havza_dahil_cn85_m3"], color="#f59e0b", linewidth=2.0, label="VRB havza dahil (Dış CN=85)")
    ax.plot(df["yagis_mm"], df["vrb_havza_dahil_cn90_m3"], color="#dc2626", linewidth=2.2, label="VRB havza dahil (Dış CN=90)")
    ax.fill_between(df["yagis_mm"], df["vrb_havza_dahil_cn85_m3"], df["vrb_havza_dahil_cn90_m3"], color="#fca5a5", alpha=0.25)

    # İki gözlenen olay dikey çizgiyle işaretlenir (eşik/kademe önerilmez)
    ax.axvline(49.6, color="#7c3aed", linestyle=":", linewidth=1.8)
    ax.text(49.6 + 1.0, df["vrb_havza_dahil_cn90_m3"].max() * 0.72, "26–27.01.2026\n49,6 mm (MGM Buca;\nsel yaşandı)", fontsize=8.5, color="#5b21b6", fontweight="bold")

    ax.axvline(80.0, color="#991b1b", linestyle="-.", linewidth=1.8)
    ax.text(80.0 + 1.0, df["vrb_havza_dahil_cn90_m3"].max() * 0.50, "29.01.2026\n80 mm (MGM Buca;\nsel yaşandı)", fontsize=8.5, color="#7f1d1d", fontweight="bold")

    ax.set_title(f"Yağış–Akış İlişkisi Eğrisi (SCS-CN, Toprak Grubu {toprak_grubu}, P = 5–100 mm)", fontsize=12, fontweight="bold", pad=10)
    ax.set_xlabel("24 Saatlik Toplam Yağış P (mm)")
    ax.set_ylabel("Akış Hacmi (m³)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left", fontsize=8.5, frameon=True)
    fig.text(0.01, 0.01, f"{kaynak} | Not: 24 saatlik toplam yağışa dayanır; saatlik şiddet verisi yoktur.", fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(png_out, dpi=dpi)
    plt.close(fig)

    log_varsayimlar(
        "Betik 7 - esik_egrisi.py",
        [
            f"Yöntem: Betik 1 SCS-CN ve DEM D8 yönlendirmesi ile P = {args.p_min:.0f}–{args.p_maks:.0f} mm ({args.adim:.0f} mm adım), toprak grubu = {toprak_grubu}.",
            f"Hücre bazında akış başlangıç eşiği (Ia): min = {ia_min:.2f} mm, medyan = {ia_med:.2f} mm, maks = {ia_max:.2f} mm.",
            f"Olay işaretleri: 26–27.01.2026, 49,6 mm (MGM Buca; sel yaşandı) ve 29.01.2026, 80 mm (MGM Buca; sel yaşandı). Betik eşik/kademe seçmez.",
            "24 saatlik toplam yağışa dayanır; saatlik şiddet verisi yoktur.",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Yağış–Akış Eğrisi Tehlike Analizi (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--toprak-grubu", default=None, help="Hidrolojik toprak grubu (A/B/C/D)")
    p.add_argument("--p-min", type=float, default=5.0, help="Başlangıç yağışı (mm)")
    p.add_argument("--p-maks", type=float, default=100.0, help="Bitiş yağışı (mm)")
    p.add_argument("--adim", type=float, default=5.0, help="Yağış adımı (mm)")
    p.add_argument("--hucreler", default=None, help="Opsiyonel hücre GPKG")
    p.add_argument("--hucreler-katman", default=None, help="Opsiyonel hücre katman adı")
    p.add_argument("--binalar", default=None, help="Opsiyonel binalar GPKG")
    p.add_argument("--yollar", default=None, help="Opsiyonel yollar GPKG")
    p.add_argument("--dem", default=None, help="Opsiyonel DEM GeoTIFF")
    p.add_argument("--akis", default=None, help="Opsiyonel akış birikimi GeoTIFF")
    p.add_argument("--yesil", default=None, help="Opsiyonel yeşil CSV")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_esik_egrisi(build_parser().parse_args())
