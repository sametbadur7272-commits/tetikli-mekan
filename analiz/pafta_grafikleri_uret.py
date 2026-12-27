# -*- coding: utf-8 -*-
"""Pafta 1 Analiz Grafikleri Üretici (BUCASU).

Yalnızca analiz grafikleri üretir (tasarım/öneri/eşik müdahalesi içermez).
Çıktılar: cikti/pafta_grafikleri/ altında PDF + SVG + 300 dpi PNG.
"""

from __future__ import annotations

import argparse
import os
from typing import List

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import pandas as pd

from ortak import load_config, resolve_path
from tutma_kapasitesi import _recompute_scs_q

PALETTE = {
    "vrb": "#1e3a5f",
    "yaylacik": "#0f766e",
    "dis": "#94a3b8",
    "cn85": "#2563eb",
    "cn90": "#991b1b",
    "giris": "#0284c7",
    "gri_bant": "#e5e7eb",
}


def _load_fonts(base_dir: str) -> None:
    fdir = os.path.join(base_dir, "fontlar")
    loaded = False
    if os.path.isdir(fdir):
        for fn in ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf", "NotoSansDisplay.ttf", "NotoSansMath-Regular.ttf"):
            fp = os.path.join(fdir, fn)
            if os.path.exists(fp):
                try:
                    font_manager.fontManager.addfont(fp)
                    loaded = True
                except Exception:
                    pass
    plt.rcParams["font.family"] = ["Noto Sans", "Noto Sans Math", "DejaVu Sans"] if loaded else "DejaVu Sans"
    plt.rcParams["axes.facecolor"] = "white"
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["svg.fonttype"] = "path"
    plt.rcParams["pdf.fonttype"] = 42


def _save_all(fig, out_base: str, src_note: str) -> None:
    fig.text(0.02, 0.012, src_note, fontsize=9.5, color="#4b5563")
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.png", dpi=300)
    plt.close(fig)


def run_pafta_grafikleri(args: argparse.Namespace) -> List[str]:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    _load_fonts(base_dir)
    cfg = load_config(resolve_path(base_dir, args.config))
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})
    b1 = cfg.get("betik1_akis_hacmi", {})

    analiz_dir = resolve_path(base_dir, args.analiz_dizini or os.path.join(genel.get("cikti_dizini", "cikti"), "analiz"))
    out_dir = resolve_path(base_dir, args.cikti_dizini or os.path.join(genel.get("cikti_dizini", "cikti"), "pafta_grafikleri"))
    os.makedirs(out_dir, exist_ok=True)

    cells = gpd.read_file(os.path.join(analiz_dir, "akis_hacmi.gpkg"), layer="akis_hacmi")
    havza = gpd.read_file(os.path.join(analiz_dir, "vrb_memba_havzasi.gpkg"))
    giris = gpd.read_file(os.path.join(analiz_dir, "havza_giris_noktalari.gpkg"))
    mah = gpd.read_file(resolve_path(base_dir, vy["mahalleler_gpkg"]), layer=vy.get("mahalleler_katman", "mahalleler"))
    if mah.crs != cells.crs:
        mah = mah.to_crs(cells.crs)

    produced: List[str] = []

    # a) Havza Haritası
    fig, ax = plt.subplots(figsize=(10, 7.5))
    fig.subplots_adjust(left=0.04, right=0.98, top=0.91, bottom=0.07)
    havza.plot(ax=ax, facecolor="#f1f5f9", edgecolor=PALETTE["dis"], linewidth=1.8, linestyle="--", label="Dış Memba Havzası (%78)")
    cells.plot(ax=ax, facecolor="#dbeafe", edgecolor=PALETTE["vrb"], linewidth=0.6, label="Alan İçi (69 H3 Hücresi, %22)")
    mah.boundary.plot(ax=ax, color="#111111", linewidth=2.0, linestyle="-.", label="Mahalle Sınırları (VRB / Yaylacık)")
    giris.plot(ax=ax, color=PALETTE["giris"], edgecolor="white", markersize=60, zorder=10, label=f"Havza Giriş Noktaları ({len(giris)} nokta)")
    for _, mr in mah.iterrows():
        c = mr.geometry.representative_point()
        ax.text(c.x, c.y, str(mr["mahalle"]), fontsize=12, fontweight="bold", ha="center",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#111111", alpha=0.9))
    ax.set_title("VRB Memba Havzası, Alan İçi / Alan Dışı Ayrımı ve 19 Giriş Noktası", fontsize=15, fontweight="bold", pad=10)
    ax.legend(loc="upper right", fontsize=10, frameon=True, facecolor="white")
    ax.axis("off")
    p1 = os.path.join(out_dir, "01_havza_haritasi")
    _save_all(fig, p1, "Kaynak: Copernicus GLO-30 DEM D8 akış analizi, Buca Mahalle Sınırları (EPSG:5253).")
    produced.append(p1)

    # b) Yağış–Akış Eğrisi (5–100 mm)
    ia_k = float(b1.get("ia_katsayisi", 0.2))
    alan_ici_m2 = float(cells["alan_m2"].sum())
    cn_ici = float(np.average(cells["cn_agirlikli"], weights=cells["alan_m2"]))
    alan_disi_m2 = float(havza["alan_disi_ha"].iloc[0] * 10000.0) if "alan_disi_ha" in havza.columns else 0.0
    p_vals = np.linspace(5.0, 100.0, 96)

    def _tot_vol(p_arr, cn_dis):
        q_i = _recompute_scs_q(np.full_like(p_arr, cn_ici), p_arr, ia_k) / 1000.0 * alan_ici_m2
        q_d = _recompute_scs_q(np.full_like(p_arr, cn_dis), p_arr, ia_k) / 1000.0 * alan_disi_m2
        return q_i + q_d

    v85 = _tot_vol(p_vals, 85.0)
    v90 = _tot_vol(p_vals, 90.0)
    fig, ax = plt.subplots(figsize=(10, 6.5))
    fig.subplots_adjust(left=0.11, right=0.96, top=0.89, bottom=0.14)
    ax.plot(p_vals, v85 / 1000.0, color=PALETTE["cn85"], lw=2.6, label="Dış Havza CN=85")
    ax.plot(p_vals, v90 / 1000.0, color=PALETTE["cn90"], lw=2.6, label="Dış Havza CN=90")
    for p_pt, lbl in ((25.0, "25 mm\n(Düşük sağanak)"), (49.6, "49,6 mm\n(MGM 26-27.01.2026)"), (80.0, "80 mm\n(MGM 29.01.2026)")):
        y90 = float(_tot_vol(np.array([p_pt]), 90.0)[0]) / 1000.0
        ax.scatter([p_pt], [y90], color=PALETTE["cn90"], s=70, zorder=8)
        ax.annotate(f"{lbl}\n{y90:,.1f} bin m³", xy=(p_pt, y90), xytext=(p_pt - 6, y90 + 25),
                    fontsize=10, fontweight="bold", ha="center",
                    arrowprops=dict(arrowstyle="-", color="#64748b", lw=0.8))
    ax.set_title("Yağış–Akış Eğrisi: VRB Çıkışına İnen Toplam Hacim (5–100 mm)", fontsize=15, fontweight="bold", pad=10)
    ax.set_xlabel("24 Saatlik Yağış (mm)", fontsize=12, fontweight="bold")
    ax.set_ylabel("VRB'ye İnen Toplam Akış (bin m³)", fontsize=12, fontweight="bold")
    ax.tick_params(labelsize=11)
    ax.legend(fontsize=11, loc="upper left")
    ax.grid(True, linestyle=":", alpha=0.5)
    p2 = os.path.join(out_dir, "02_yagis_akis_egrisi")
    _save_all(fig, p2, "Kaynak: SCS-CN (USDA TR-55), MGM Buca yağış kayıtları (26-29.01.2026), OSM + Copernicus DEM.")
    produced.append(p2)

    # c) Sırt–Vadi Test Grafiği
    diz_df = pd.read_csv(os.path.join(analiz_dir, "sirt_vadi_diz.csv"))
    fig, ax = plt.subplots(figsize=(10, 6.5))
    fig.subplots_adjust(left=0.10, right=0.96, top=0.89, bottom=0.14)
    ax.axvspan(0.0, 14.328, color=PALETTE["gri_bant"], alpha=0.85, label="Etkisiz bölge (≤14.328 m³, ±%0,5 model belirsizliği)")
    ax.axvline(6.0, color="#111111", linestyle="--", linewidth=2.0, label="6.000 m³ gerçekçi açık alan ölçeği")
    for dcn, col in ((85, PALETTE["cn85"]), (90, PALETTE["cn90"])):
        sub = diz_df[diz_df["dis_cn"] == dcn].sort_values("yaylacik_tutulan_m3")
        ax.plot(sub["yaylacik_tutulan_m3"] / 1000.0, sub["tepe_azalma_yuzde"], marker="o", ms=5, lw=2.6, color=col, label=f"Dış Havza CN={dcn}")
    ax.axhline(0.0, color="#6b7280", lw=0.8)
    ax.set_title("Sırt–Vadi Testi: Yaylacık Tutma Hacmi – VRB Tepe Debisi Azalması (P=80 mm)", fontsize=14.5, fontweight="bold", pad=10)
    ax.set_xlabel("Yaylacık'ta Tutulan Hacim (bin m³)", fontsize=12, fontweight="bold")
    ax.set_ylabel("VRB Tepe Debisi Azalması (%)", fontsize=12, fontweight="bold")
    ax.tick_params(labelsize=11)
    ax.legend(fontsize=10.5, loc="upper left")
    ax.grid(True, linestyle=":", alpha=0.5)
    p3 = os.path.join(out_dir, "03_sirt_vadi_grafik")
    _save_all(fig, p3, "Kaynak: BUCASU Sırt–Vadi Testi (sirt_vadi_diz.csv), SCS Tip II (24 sa), Seviye-Havuz Öteleme.")
    produced.append(p3)

    # d) Kaynak Payları (80 mm, yığılmış çubuk)
    pay_df = pd.read_csv(os.path.join(analiz_dir, "sirt_vadi_pay.csv"))
    p80_pay = pay_df[pay_df["yagis_mm"] == 80.0]
    fig, ax = plt.subplots(figsize=(10, 6.5))
    fig.subplots_adjust(left=0.10, right=0.96, top=0.89, bottom=0.16)
    cats = ["Hacim Payı\n(CN=85)", "Tepe Payı\n(CN=85)", "Hacim Payı\n(CN=90)", "Tepe Payı\n(CN=90)"]
    yay_vals, vrb_vals, dis_vals = [], [], []
    for dcn in (85, 90):
        s = p80_pay[p80_pay["dis_cn"] == dcn]
        y_row = s[s["kaynak"].str.contains("Yaylacık")].iloc[0]
        v_row = s[s["kaynak"].str.contains("VRB")].iloc[0]
        d_row = s[s["kaynak"].str.contains("Alan dışı")].iloc[0]
        yay_vals.extend([float(y_row["toplam_hacim_payi_yuzde"]), float(y_row["tepe_debi_payi_yuzde"])])
        vrb_vals.extend([float(v_row["toplam_hacim_payi_yuzde"]), float(v_row["tepe_debi_payi_yuzde"])])
        dis_vals.extend([float(d_row["toplam_hacim_payi_yuzde"]), float(d_row["tepe_debi_payi_yuzde"])])
    x = np.arange(len(cats))
    ax.bar(x, yay_vals, width=0.52, color=PALETTE["yaylacik"], label="Yaylacık Hücreleri")
    ax.bar(x, vrb_vals, width=0.52, bottom=yay_vals, color=PALETTE["vrb"], label="VRB Kendi Hücreleri")
    bot2 = np.array(yay_vals) + np.array(vrb_vals)
    ax.bar(x, dis_vals, width=0.52, bottom=bot2, color=PALETTE["dis"], label="Alan Dışı Memba Havzası")
    for i in range(len(cats)):
        ax.text(x[i], yay_vals[i] / 2, f"%{yay_vals[i]:.1f}", ha="center", va="center", color="white", fontsize=11, fontweight="bold")
        ax.text(x[i], yay_vals[i] + vrb_vals[i] / 2, f"%{vrb_vals[i]:.1f}", ha="center", va="center", color="white", fontsize=11, fontweight="bold")
        ax.text(x[i], bot2[i] + dis_vals[i] / 2, f"%{dis_vals[i]:.1f}", ha="center", va="center", color="#111111", fontsize=11, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(cats, fontsize=11.5, fontweight="bold")
    ax.set_ylim(0, 108)
    ax.set_ylabel("Pay (%)", fontsize=12, fontweight="bold")
    ax.set_title("VRB Çıkışında Kaynak Payları (P = 80 mm, SCS Tip II)", fontsize=15, fontweight="bold", pad=10)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.10), ncol=3, fontsize=11)
    p4 = os.path.join(out_dir, "04_kaynak_paylari")
    _save_all(fig, p4, "Kaynak: BUCASU sirt_vadi_pay.csv (SCS-CN, Kirpich Tc, SCS Üçgen Birim Hidrografı).")
    produced.append(p4)

    # e) Uyarı Süresi (yatay zaman çizgisi: MGM saat vs Sensör dakika)
    uy_df = pd.read_csv(os.path.join(analiz_dir, "uyari_suresi.csv"))
    mgm_saat = float(cfg.get("uyari_suresi", {}).get("mgm_uyari_suresi_saat", 6.0))
    t_min = float(uy_df["sensor_uyari_suresi_dk"].min())
    t_med = float(uy_df["sensor_uyari_suresi_dk"].median())
    t_max = float(uy_df["sensor_uyari_suresi_dk"].max())

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10.5, 6.2), gridspec_kw={"height_ratios": [1, 1.3]})
    fig.subplots_adjust(left=0.18, right=0.95, top=0.87, bottom=0.14, hspace=0.45)
    # Üst şerit: Tahmin Katmanı (saat)
    ax1.barh([0], [mgm_saat], height=0.45, color=PALETTE["cn85"], alpha=0.85)
    ax1.text(mgm_saat / 2, 0, "MGM tahmini: saatler önce (6 saat örnek, varsayım)", ha="center", va="center", color="white", fontsize=11.5, fontweight="bold")
    ax1.set_yticks([0])
    ax1.set_yticklabels(["Tahmin\nKatmanı"], fontsize=11, fontweight="bold")
    ax1.set_xlim(0, mgm_saat + 1.0)
    ax1.set_xlabel("Uyarı Süresi (saat)", fontsize=11, fontweight="bold")
    ax1.grid(True, axis="x", linestyle=":", alpha=0.5)

    # Alt şerit: Sensör Katmanı (dakika)
    ax2.barh([0], [t_max - t_min], left=t_min, height=0.45, color=PALETTE["yaylacik"], alpha=0.85, label="Sensör – VRB ulaşma aralığı")
    ax2.plot([t_med], [0], "o", color="#f59e0b", markersize=11, zorder=8)
    ax2.text(t_max + 0.5, 0, f"En hızlı: {t_min:.1f} dk | Medyan: {t_med:.1f} dk | En uzak: {t_max:.1f} dk", va="center", fontsize=11, fontweight="bold", color="#111111")
    ax2.set_yticks([0])
    ax2.set_yticklabels(["Sensör\nKatmanı"], fontsize=11, fontweight="bold")
    ax2.set_xlim(0, max(t_max + 14.0, 30.0))
    ax2.set_xlabel("Akış Yolu Ulaşma Süresi (dakika)", fontsize=11, fontweight="bold")
    ax2.grid(True, axis="x", linestyle=":", alpha=0.5)
    fig.suptitle("İki Katmanlı Uyarı Süresi Zaman Çizgisi (Tahmin vs. Sensör Akış Süresi)", fontsize=15, fontweight="bold", y=0.96)
    p5 = os.path.join(out_dir, "05_uyari_suresi")
    _save_all(fig, p5, "Kaynak: BUCASU uyari_suresi.csv; MGM erken uyarı süresi (varsayım) + TR-55 yüzey akış hızı (v=6.196*sqrt(S)).")
    produced.append(p5)

    # f) Tetikli vs Pasif Tutma (06_tetikli_tutma + 07_tetikli_yerel)
    tet_csv = os.path.join(analiz_dir, "tetikli_tutma_sonuclari.csv")
    if os.path.exists(tet_csv):
        tdf = pd.read_csv(tet_csv)
        sub_t = tdf[(tdf["konum"] == "Yaylacık hücreleri") & (tdf["yagis_mm"] == 80.0) & (tdf["dis_cn"] == 90)]
        pas = sub_t[sub_t["isletme"] == "pasif"].sort_values("kapasite_m3")
        tet12 = sub_t[(sub_t["isletme"] == "tetikli") & (sub_t["x_dk"] == 12)].sort_values("kapasite_m3")
        t_grp = sub_t[sub_t["isletme"] == "tetikli"].groupby("kapasite_m3")["vrb_tepe_azalma_yuzde"]
        t_min_band = t_grp.min().reindex(pas["kapasite_m3"]).values
        t_max_band = t_grp.max().reindex(pas["kapasite_m3"]).values

        fig, ax = plt.subplots(figsize=(10, 6.5))
        fig.subplots_adjust(left=0.10, right=0.96, top=0.89, bottom=0.14)
        ax.fill_between(pas["kapasite_m3"] / 1000.0, t_min_band, t_max_band, color="#fca5a5", alpha=0.35, label="Tetikli X=0–30 dk duyarlılık bandı")
        ax.plot(pas["kapasite_m3"] / 1000.0, pas["vrb_tepe_azalma_yuzde"], marker="o", ms=6, lw=2.6, color="#6b7280", label="Pasif işletme (baştan dolu)")
        ax.plot(tet12["kapasite_m3"] / 1000.0, tet12["vrb_tepe_azalma_yuzde"], marker="s", ms=6, lw=2.8, color=PALETTE["cn90"], label="Tetikli işletme (X=12 dk, sensör medyanı)")
        ax.axvline(6.0, color="#111111", linestyle="--", linewidth=2.0, label="6.000 m³ hazne ölçeği")
        ax.axhline(0.0, color="#9ca3af", lw=0.8)
        ax.set_title("Pasif ve Tetikli (Zamanlı) Tutma (Yaylacık, dt=1 dk, P=80 mm, CN=90)", fontsize=14, fontweight="bold", pad=10)
        ax.set_xlabel("Hazne Kapasitesi (bin m³)", fontsize=12, fontweight="bold")
        ax.set_ylabel("VRB Tepe Debisi Azalması (%)", fontsize=12, fontweight="bold")
        ax.tick_params(labelsize=11)
        ax.legend(fontsize=10, loc="upper left")
        ax.grid(True, linestyle=":", alpha=0.5)
        p6 = os.path.join(out_dir, "06_tetikli_tutma")
        _save_all(fig, p6, "Kaynak: BUCASU tetikli_tutma_sonuclari.csv (dt=1 dk); sensör medyanı 12,3 dk (aralık 1–16,5 dk).")
        produced.append(p6)

        # g) 6 Çakışma Hücresi Yerel Koruma (07_tetikli_yerel)
        sub_y = tdf[(tdf["konum"] == "6 çakışma hücresi açık alanları") & (tdf["yagis_mm"] == 80.0) & (tdf["dis_cn"] == 90)]
        pas_y = sub_y[sub_y["isletme"] == "pasif"].sort_values("kapasite_m3")
        tet12_y = sub_y[(sub_y["isletme"] == "tetikli") & (sub_y["x_dk"] == 12)].sort_values("kapasite_m3")
        y_grp = sub_y[sub_y["isletme"] == "tetikli"].groupby("kapasite_m3")["yerel_6_hucre_tepe_azalma_yuzde"]
        fig, ax = plt.subplots(figsize=(10, 6.5))
        fig.subplots_adjust(left=0.10, right=0.96, top=0.89, bottom=0.14)
        ax.fill_between(pas_y["kapasite_m3"] / 1000.0, y_grp.min().reindex(pas_y["kapasite_m3"]).values, y_grp.max().reindex(pas_y["kapasite_m3"]).values, color="#93c5fd", alpha=0.35, label="Tetikli X=0–30 dk duyarlılık bandı")
        ax.plot(pas_y["kapasite_m3"] / 1000.0, pas_y["yerel_6_hucre_tepe_azalma_yuzde"], marker="o", ms=6, lw=2.6, color="#6b7280", label="Pasif işletme (yerel 6 hücre)")
        ax.plot(tet12_y["kapasite_m3"] / 1000.0, tet12_y["yerel_6_hucre_tepe_azalma_yuzde"], marker="s", ms=6, lw=2.8, color=PALETTE["cn85"], label="Tetikli işletme (X=12 dk, yerel tepeye göre)")
        ax.axvline(6.0, color="#111111", linestyle="--", linewidth=2.0, label="6.000 m³ hazne ölçeği")
        ax.set_title("6 Çakışma Hücresi Yerel Tepe Azalması (Kendi Tepe Zamanına Göre, dt=1 dk)", fontsize=14, fontweight="bold", pad=10)
        ax.set_xlabel("Hazne Kapasitesi (bin m³)", fontsize=12, fontweight="bold")
        ax.set_ylabel("Yerel 6 Hücre Tepe Azalması (%)", fontsize=12, fontweight="bold")
        ax.tick_params(labelsize=11)
        ax.legend(fontsize=10, loc="lower right")
        ax.grid(True, linestyle=":", alpha=0.5)
        p7 = os.path.join(out_dir, "07_tetikli_yerel")
        _save_all(fig, p7, "Kaynak: BUCASU tetikli_tutma_sonuclari.csv; tetikleme 6 hücrenin kendi tepe zamanına göredir.")
        produced.append(p7)

    # h) İki Bölmeli Hazne Testi (08_iki_bolme)
    iki_csv = os.path.join(analiz_dir, "iki_bolme_sonuclari.csv")
    if os.path.exists(iki_csv):
        idf = pd.read_csv(iki_csv)
        sub_i = idf[idf["dis_cn"] == 90]
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.8))
        fig.subplots_adjust(left=0.07, right=0.97, top=0.84, bottom=0.18, wspace=0.24)
        for vt, col, mk in ((6000.0, PALETTE["cn85"], "o"), (8000.0, PALETTE["cn90"], "s")):
            s = sub_i[sub_i["toplam_kapasite_m3"] == vt]
            x_idx = np.arange(len(s))
            ax1.plot(x_idx, s["vrb_tepe_azalma_yuzde"], marker=mk, ms=7, lw=2.6, color=col, label=f"Toplam {vt:,.0f} m³")
            ax2.plot(x_idx, s["yerel_6_tepe_azalma_yuzde"], marker=mk, ms=7, lw=2.6, color=col, label=f"Toplam {vt:,.0f} m³")
            ax1.set_xticks(x_idx)
            ax1.set_xticklabels(s["oran"], fontsize=10.5, fontweight="bold")
            ax2.set_xticks(x_idx)
            ax2.set_xticklabels(s["oran"], fontsize=10.5, fontweight="bold")
        ax1.set_title("VRB Çıkışı Tepe Azalması (%)", fontsize=12.5, fontweight="bold")
        ax1.set_xlabel("Pasif Yüzey / Tetikli Yeraltı Oranı (%)", fontsize=11, fontweight="bold")
        ax1.set_ylabel("Tepe Azalması (%)", fontsize=11, fontweight="bold")
        ax1.grid(True, ls=":", alpha=0.5)
        ax1.legend(fontsize=10)
        ax2.set_title("6 Çakışma Hücresi Yerel Tepe Azalması (%)", fontsize=12.5, fontweight="bold")
        ax2.set_xlabel("Pasif Yüzey / Tetikli Yeraltı Oranı (%)", fontsize=11, fontweight="bold")
        ax2.set_ylabel("Yerel Tepe Azalması (%)", fontsize=11, fontweight="bold")
        ax2.grid(True, ls=":", alpha=0.5)
        ax2.legend(fontsize=10)
        fig.suptitle("İki Bölmeli Hazne Testi: Pasif Yüzey + Tetikli Yeraltı (P=80 mm, CN=90, X=12 dk)", fontsize=14, fontweight="bold", y=0.95)
        p8 = os.path.join(out_dir, "08_iki_bolme")
        _save_all(fig, p8, "Kaynak: BUCASU iki_bolme_sonuclari.csv (dt=1 dk, X=12 dk sensör medyanı).")
        produced.append(p8)

    print(f"PAFTA_GRAFIKLERI_TAMAMLANDI: {len(produced)} grafik ({len(produced)*3} dosya) -> {out_dir}")
    return produced


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Pafta 1 Analiz Grafikleri Üretici (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--analiz-dizini", default=None)
    p.add_argument("--cikti-dizini", default=None)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    run_pafta_grafikleri(build_parser().parse_args())
