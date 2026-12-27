# -*- coding: utf-8 -*-
"""Betik 8 Sırt-Vadi Testi için pytest doğrulaması (yalnızca test_verisi/)."""

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from sirt_vadi_testi import build_parser, run_sirt_vadi_testi, simulate_retention
from tepe_akis import _level_pool_route

TV = os.path.join(ROOT, "test_verisi")
CIKTI = os.path.join(TV, "cikti_betik8_test")


def test_sirt_vadi_ve_hacim_korunumu(tmp_path):
    """tutma=0 -> azalma=0; tutma=V_yay -> Yaylacık katkısı=0; seviye-havuz hacim korunumu <%1."""
    # Test verisinde Yaylacık etiketi ekleyerek çalıştır
    import geopandas as gpd
    g = gpd.read_file(os.path.join(TV, "cikti_tam", "akis_hacmi.gpkg"), layer="akis_hacmi").copy()
    g.loc[:3, "mahalle"] = "Yaylacık"
    akis_test = str(tmp_path / "akis_yay.gpkg")
    g.to_file(akis_test, layer="akis_hacmi", driver="GPKG")

    out_dir = str(tmp_path / "out")
    args = build_parser().parse_args([
        "--config", "config.yaml",
        "--yagis", "80", "49.6", "25",
        "--dis-cn", "85", "90",
        "--akis-gpkg", akis_test,
        "--cikti-dizini", out_dir,
    ])
    run_sirt_vadi_testi(args)

    diz = pd.read_csv(os.path.join(out_dir, "sirt_vadi_diz.csv"))
    # tutma = 0 iken azalma = 0
    adim1 = diz[diz["yaylacik_tutulan_m3"] == 0.0]
    assert len(adim1) > 0
    assert (adim1["hacim_azalma_m3"] == 0.0).all()
    assert (adim1["tepe_azalma_m3_s"] == 0.0).all()

    # tutma = Yaylacık toplam akışı iken Yaylacık hacim katkısı 0 -> hacim_azalma == yaylacik_tutulan
    son = diz[diz["adim"] == 20]
    assert np.allclose(son["hacim_azalma_m3"], son["yaylacik_tutulan_m3"], rtol=0.01)

    # Level-pool hacim korunumu: giren = çıkan + depolanan (%1 tolerans)
    dt_sec = 600.0
    inflow = np.array([0.0, 0.2, 0.8, 1.5, 0.6, 0.1, 0.0, 0.0])
    outflow, storage = _level_pool_route(inflow, dt_sec, 1000.0, 1000.0, 0.15, 0.61)
    giren = float(np.sum(inflow) * dt_sec)
    cikan_ve_tutulan = float(np.sum(outflow) * dt_sec + storage[-1])
    assert abs(giren - cikan_ve_tutulan) / max(giren, 1.0) < 0.01


def test_tetikli_tutma_hacim_ve_sifir_kapasite():
    """Tetikli işletmede hacim korunmalı; kapasite=0 iken etki=0 olmalıdır."""
    dt_sec = 600.0
    t_hr = np.arange(0.0, 28.0 + 1e-6, dt_sec / 3600.0)
    inflow = np.exp(-0.5 * ((t_hr - 12.0) / 1.0) ** 2) * 5.0
    v_in = float(np.sum(inflow) * dt_sec)

    # Kapasite = 0 iken etki 0
    out0 = simulate_retention(inflow, dt_sec, 0.0, mode="tetikli", t_hr=t_hr, t_peak_hr=12.0, x_min=15.0)
    assert np.allclose(out0, inflow)

    # Tetikli işletmede hacim korunur ve tepe düşer
    out_t = simulate_retention(inflow, dt_sec, 6000.0, mode="tetikli", t_hr=t_hr, t_peak_hr=12.0, x_min=15.0)
    v_out = float(np.sum(out_t) * dt_sec)
    assert abs(v_out - v_in) / max(v_in, 1.0) < 1e-4
    assert float(np.max(out_t)) < float(np.max(inflow))
