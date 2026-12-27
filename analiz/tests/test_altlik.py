# -*- coding: utf-8 -*-
"""Betik 9 Altlık, Boş Pafta ve Çizim Kitaplığı Testleri."""

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from altlik_uret import build_parser, run_altlik_uret

TV = os.path.join(ROOT, "test_verisi")


def test_altlik_uret_cevrimdisi_ve_yasak_kelime_yok(tmp_path):
    """Altlık üretimi çevrimdışı çalışmalı ve yasaklı kelimeler (öneri, pilot, seçilen) içermemelidir."""
    import geopandas as gpd
    from shapely.geometry import box

    cells = gpd.read_file(os.path.join(TV, "cikti_tam", "akis_hacmi.gpkg"), layer="akis_hacmi")
    c0 = cells.geometry.iloc[0].centroid
    osm_test = str(tmp_path / "osm_acik.gpkg")
    gpd.GeoDataFrame([{"name": "Zeytin Parkı", "geometry": box(c0.x - 25, c0.y - 25, c0.x + 25, c0.y + 25)}], crs=cells.crs).to_file(osm_test, layer="parklar", driver="GPKG")

    acik_csv = str(tmp_path / "acik.csv")
    pd.DataFrame([{
        "ad": "Zeytin Parkı", "tur": "parklar", "mahalle": "Yaylacık",
        "alan_m2": 2500.0, "acik_alan_m2": 2500.0, "ulasan_akis_m3": 1000.0,
        "potansiyel_015_m3": 600.0, "potansiyel_030_m3": 900.0, "potansiyel_050_m3": 1000.0,
        "alt_katman_030_m3": 200.0, "sizma_030_m3": 200.0,
        "ek_kapasite_m3": 0.0, "yonlendirilebilir_yol_akisi_m3": 50.0,
        "isletici": "", "cakisma_hucresinde_mi": "hayır", "yerel_fayda_yuzde": 5.0,
    }]).to_csv(acik_csv, index=False, encoding="utf-8")

    out_root = str(tmp_path / "out_b9")
    args = build_parser().parse_args([
        "--config", "config.yaml",
        "--cevrimdisi",
        "--akis-gpkg", os.path.join(TV, "cikti_tam", "akis_hacmi.gpkg"),
        "--acik-csv", acik_csv,
        "--osm-erisim", osm_test,
        "--cikti-dizini", out_root,
    ])
    run_altlik_uret(args)

    for rel in (
        "altlik/mahalle_1-5000_A1.pdf", "altlik/mahalle_1-5000_A1.svg", "altlik/mahalle_1-5000_A1.dxf",
        "altlik/mahalle_1-5000_A3.pdf", "altlik/mahalle.qgz", "altlik/README.txt",
        "altlik/mekan/01_zeytin_parki_1-500_A1.pdf", "altlik/mekan/01_zeytin_parki_1-500_A1.dxf",
        "altlik/mekan/01_zeytin_parki_kesit_altligi.pdf",
        "bos_pafta/A1_pafta_1.pdf", "bos_pafta/A1_pafta_2.pdf", "bos_pafta/A1_pafta_1.qpt",
        "kitaplik/agac_plani.svg", "kitaplik/LISANS.txt",
    ):
        assert os.path.exists(os.path.join(out_root, rel)), f"Eksik çıktı: {rel}"

    readme_txt = open(os.path.join(out_root, "altlik/README.txt"), encoding="utf-8").read()
    assert "Bu klasörde tasarım öğesi yoktur." in readme_txt

    for root_dir, _, files in os.walk(out_root):
        for fn in files:
            if fn.endswith((".svg", ".txt", ".qpt")):
                txt = open(os.path.join(root_dir, fn), encoding="utf-8", errors="ignore").read().lower()
                for bad in ("öneri", "pilot", "seçilen"):
                    assert bad not in txt, f"Yasaklı kelime ({bad}) bulundu: {fn}"
