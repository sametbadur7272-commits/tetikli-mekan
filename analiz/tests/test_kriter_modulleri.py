# -*- coding: utf-8 -*-
"""Kriter güçlendirme modülleri için pytest testleri (yalnızca test_verisi/ üzerinde)."""

import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from butunlesme_tablosu import build_parser as pb, run_butunlesme
from guvenli_rota import build_parser as pg, run_guvenli_rota
from kart_gostergeleri import build_parser as pk, run_kart_gostergeleri
from maliyet import build_parser as pm, run_maliyet
from tepe_akis import build_parser as pt, run_tepe_akis
from uyari_suresi import build_parser as pu, run_uyari_suresi

TV = os.path.join(ROOT, "test_verisi")
CIKTI = os.path.join(TV, "cikti_tam")


def test_tepe_akis_level_pool():
    df = run_tepe_akis(pt().parse_args(["--cikti-dizini", CIKTI, "--yagis-mm", "80"]))
    assert df["kirpich_tc_dk"].iloc[0] > 0
    assert df["tepe_debi_once_m3_s"].iloc[0] > df["tepe_debi_sonra_m3_s"].iloc[0]
    assert df["tepe_gecikmesi_dk"].iloc[0] > 0
    assert os.path.exists(os.path.join(CIKTI, "tepe_akis.png"))


def test_uyari_suresi_iki_katmanli():
    df = run_uyari_suresi(pu().parse_args(["--dem", os.path.join(TV, "test_dem.tif"), "--cikti-dizini", CIKTI]))
    assert len(df) > 0
    assert (df["sensor_uyari_suresi_dk"] >= 0).all()
    kat = pd.read_csv(os.path.join(CIKTI, "uyari_suresi_katmanli.csv"))
    assert len(kat) == 2
    assert set(kat["birim"]) == {"saat", "dakika"}


def test_butunlesme_eksik_alan_uyarisi():
    df = run_butunlesme(pb().parse_args(["--mudahale", os.path.join(TV, "test_mudahale_v2.gpkg"), "--cikti-dizini", CIKTI]))
    assert len(df) == 4
    assert df["eksik_alan_uyarisi"].str.contains("UYARI").all()


def test_guvenli_rota_gercek_mesafe_ve_sure():
    df = run_guvenli_rota(pg().parse_args([
        "--yaya-agi", os.path.join(TV, "test_yollar.gpkg"),
        "--binalar", os.path.join(TV, "test_binalar.gpkg"),
        "--dem", os.path.join(TV, "test_dem.tif"),
        "--hedefler", os.path.join(TV, "test_bilgi.gpkg"),
        "--cikti-dizini", CIKTI,
    ]))
    valid = df.dropna(subset=["guvenli_gercek_mesafe_m", "normal_mesafe_m"])
    assert len(valid) > 0
    assert (valid["guvenli_gercek_mesafe_m"] >= valid["normal_mesafe_m"]).all()
    assert "guvenli_sure_dk" in df.columns and "ek_sure_dk" in df.columns


@pytest.mark.parametrize("kart", ["elektrifikasyon", "sifir_atik", "yesil_sanayi", "farkindalik"])
def test_kart_gostergeleri(kart):
    args = [
        "--kart", kart,
        "--catilar", os.path.join(TV, "test_binalar.gpkg"),
        "--yollar", os.path.join(TV, "test_yollar.gpkg"),
        "--tasima-mesafesi-km", "16",
        "--nufus", os.path.join(TV, "test_nufus.csv"),
        "--cikti-dizini", CIKTI,
    ]
    if kart == "farkindalik":
        args.extend(["--direkler", os.path.join(TV, "test_bilgi.gpkg")])
    df = run_kart_gostergeleri(pk().parse_args(args))
    assert len(df) > 0
    if kart == "yesil_sanayi":
        assert df["deger"].astype(str).str.contains("kazanç belirsiz").any()
    if kart == "farkindalik":
        assert df["gosterge"].str.contains("Su izi direği").any()


def test_maliyet_csb_2026():
    df = run_maliyet(pm().parse_args(["--cikti-dizini", CIKTI]))
    assert len(df) == 4
    assert df["kaynak"].str.contains("ÇŞİDB birim fiyat listesi, Aralık 2026").all()
