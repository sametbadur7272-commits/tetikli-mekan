# -*- coding: utf-8 -*-
"""Betik 8 Tutma Potansiyeli ve Çevrimdışı Font Testleri."""

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pafta_gorsel import build_parser as pg_p, run_pafta_gorsel
from sirt_vadi_testi import build_parser as sv_p, run_sirt_vadi_testi

TV = os.path.join(ROOT, "test_verisi")


def test_tutma_potansiyeli_ve_font(tmp_path):
    """Oranlar 0-1 arasında olmalı, ulaşan akış sınırı çalışmalı ve pafta_gorsel --test geçmeli."""
    import geopandas as gpd
    from shapely.geometry import box

    cells = gpd.read_file(os.path.join(TV, "cikti_tam", "akis_hacmi.gpkg"), layer="akis_hacmi")
    c0 = cells.geometry.iloc[0].centroid
    osm_test = str(tmp_path / "osm_acik.gpkg")
    gpd.GeoDataFrame([{"name": "Test Park", "geometry": box(c0.x - 20, c0.y - 20, c0.x + 20, c0.y + 20)}], crs=cells.crs).to_file(osm_test, layer="parklar", driver="GPKG")

    out_dir = str(tmp_path / "out_pot")
    args = sv_p().parse_args([
        "--config", "config.yaml",
        "--yagis", "80",
        "--dis-cn", "90",
        "--akis-gpkg", os.path.join(TV, "cikti_tam", "akis_hacmi.gpkg"),
        "--osm-erisim", osm_test,
        "--cikti-dizini", out_dir,
    ])
    run_sirt_vadi_testi(args)

    pot = pd.read_csv(os.path.join(out_dir, "tutma_potansiyeli.csv"))
    for col in ("oran_alan_ici", "oran_dis_havza", "oran_havza_toplami", "oran_vrbye_inen"):
        assert (pot[col] >= 0.0).all() and (pot[col] <= 1.0).all()

    # Ulaşan akış sınırı kontrolü
    acik = pd.read_csv(os.path.join(out_dir, "acik_alan_potansiyeli.csv"))
    assert len(acik) == 1
    assert (acik["potansiyel_050_m3"] <= acik["ulasan_akis_m3"] + 0.1).all()

    # Çevrimdışı font testi
    res = run_pafta_gorsel(pg_p().parse_args(["--test", "--cikti-dizini", out_dir]))
    assert "font_test.png" in res
    assert os.path.exists(os.path.join(out_dir, "font_test.png"))
