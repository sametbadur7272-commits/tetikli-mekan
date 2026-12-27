# -*- coding: utf-8 -*-
"""Betik 5: A1 Pafta İçin Standart Stil (200 dpi) Harita Görselleştirici."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt

from ortak import add_scale_and_north, load_config, load_offline_fonts, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _render_single_map(
    gdf: gpd.GeoDataFrame,
    column: str,
    title: str,
    legend_label: str,
    cmap: str,
    out_png: str,
    kaynak: str,
    dpi: int,
    mahalleler: gpd.GeoDataFrame | None = None,
    overlay_pts: gpd.GeoDataFrame | None = None,
) -> None:
    fig, ax = plt.subplots(figsize=(9.0, 7.8), dpi=dpi)
    gdf.plot(column=column, cmap=cmap, linewidth=0.55, edgecolor="#333333", legend=True,
             legend_kwds={"label": legend_label, "shrink": 0.72}, ax=ax)
    if mahalleler is not None and len(mahalleler) > 0:
        mahalleler.boundary.plot(ax=ax, color="#111827", linewidth=1.1, linestyle=":")
    if overlay_pts is not None and len(overlay_pts) > 0:
        overlay_pts.plot(ax=ax, color="#dc2626", markersize=60, edgecolor="white", linewidth=1.1, zorder=15)
    ax.set_title(title, fontsize=12, fontweight="bold", pad=10)
    ax.set_xlabel("Doğu (m)")
    ax.set_ylabel("Kuzey (m)")
    add_scale_and_north(ax, tuple(gdf.total_bounds))
    fig.text(0.01, 0.01, kaynak, fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_png, dpi=dpi)
    plt.close(fig)


def run_pafta_gorsel(args: argparse.Namespace) -> list[str]:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    font_adi = load_offline_fonts(base_dir)
    cfg = load_config(resolve_path(base_dir, args.config))
    b5 = cfg.get("betik5_pafta_gorsel", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)
    dpi = int(args.dpi if args.dpi is not None else b5.get("dpi", 200))
    kaynak = str(b5.get("kaynak_notu", "BUCASU"))

    if args.test:
        test_png = os.path.join(cikti_dizini, "font_test.png")
        fig, ax = plt.subplots(figsize=(8.0, 2.8), dpi=dpi)
        ax.axis("off")
        ax.text(0.5, 0.65, f"Aktif Font: {font_adi}", ha="center", va="center", fontsize=13, fontweight="bold")
        ax.text(0.5, 0.35, "Türkçe & Birim Testi: ğ, ş, ı, İ, ö, ü, ç, ³, ≈", ha="center", va="center", fontsize=14)
        fig.savefig(test_png, dpi=dpi)
        plt.close(fig)
        print(f"FONT_TEST_OK: {test_png} (font={font_adi})")
        return ["font_test.png"]

    mah_path = resolve_path(base_dir, vy.get("mahalleler_gpkg", ""))
    mah_gdf = gpd.read_file(mah_path, layer=vy.get("mahalleler_katman", "mahalleler")) if (mah_path and os.path.exists(mah_path)) else None

    uretilen: list[str] = []
    eslemeler = [
        ("akis_hacmi.gpkg", "akis_hacmi", "toplam_hacim_m3", "Yüzey Akış Hacmi (m³)", "Toplam Akış (m³)", "YlGnBu", "pafta_01_akis.png", None),
        ("tutma_kapasitesi.gpkg", "tutma_kapasitesi", "azalma_yuzde", "Tutma Sonrası Akış Azalması (%)", "Azalma (%)", "BuGn", "pafta_02_tutma.png", None),
        ("sensor_yerlesimi.gpkg", "kapsanan_hucreler", "agirlik", "Sensör Öncelik Ağırlığı ve Noktaları", "Tehlike × Nüfus", "YlOrRd", "pafta_03_sensor.png", "secilen_sensorler"),
        ("uyari_kapsama.gpkg", "uyari_kapsama", "toplam_kapsama_65_yuzde", "65+ Yaş Erken Uyarı Kapsaması (%)", "Kapsama (%)", "YlGn", "pafta_04_uyari.png", None),
    ]

    for gpkg_name, lyr, col, title, lbl, cmap, png_name, pt_lyr in eslemeler:
        gp = os.path.join(cikti_dizini, gpkg_name)
        if not os.path.exists(gp):
            continue
        gdf = gpd.read_file(gp, layer=lyr)
        pts = gpd.read_file(gp, layer=pt_lyr) if pt_lyr else None
        out_p = os.path.join(cikti_dizini, png_name)
        _render_single_map(gdf, col, title, lbl, cmap, out_p, kaynak, dpi, mah_gdf, pts)
        uretilen.append(png_name)

    log_varsayimlar(
        "Betik 5 - pafta_gorsel.py",
        [
            f"A1 pafta için tekil görseller {dpi} dpi çözünürlükle üretildi (tasarım/çözüm katmanı yok).",
            f"Üretilen pafta görselleri: {', '.join(uretilen) if uretilen else 'yok'}.",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return uretilen


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Pafta Görselleştirme Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    p.add_argument("--dpi", type=int, default=None, help="Çözünürlük (varsayılan 200)")
    p.add_argument("--test", action="store_true", help="Çevrimdışı font ve Türkçe karakter testi üret")
    return p


if __name__ == "__main__":
    run_pafta_gorsel(build_parser().parse_args())
