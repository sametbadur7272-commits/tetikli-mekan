# -*- coding: utf-8 -*-
"""Mimari Çizim Araçları (cizim/) Testleri — yalnızca test_verisi ve uydurma içerik."""

import os
import sys

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point, box

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from cizim.diyagram_ciz import build_parser as dy_p, run_diyagram_ciz
from cizim.kesit_ciz import build_parser as ks_p, run_kesit_ciz
from cizim.pafta_yerlestir import build_parser as py_p, run_pafta_yerlestir
from cizim.sunum_uret import build_parser as su_p, run_sunum_uret
from cizim.vaziyet_ciz import build_parser as vz_p, run_vaziyet_ciz

TV = os.path.join(ROOT, "test_verisi")
OUT = os.path.join(TV, "cikti_tam", "cizim_test")


def test_cizim_araclari_mimari_uydurma():
    """Tüm çizim araçları mimari kalitede, katmanlı SVG ve uydurma içerikle çalışmalıdır."""
    os.makedirs(OUT, exist_ok=True)

    # 1. vaziyet_ciz: Bahçekapı Parkı altlığı üzerinde uydurma 3 çokgen (tasarım çıktısı değil, test!)
    osm_er = os.path.join(ROOT, "veri", "knde_osm_v5_erisim.gpkg")
    park_g = gpd.read_file(osm_er, layer="parklar")
    bp = park_g[park_g["name"].astype(str).str.contains("Bahçekapı", na=False)].geometry.iloc[0]
    cx, cy = bp.centroid.x, bp.centroid.y
    dummy_gpkg = os.path.join(OUT, "test_tasarim_bahcekapi.gpkg")
    gpd.GeoDataFrame(
        [
            {"tip": "su_meydani", "sembol": "", "geometry": box(cx - 25, cy - 30, cx + 15, cy + 5)},
            {"tip": "yagmur_bahcesi", "sembol": "", "geometry": box(cx + 20, cy - 10, cx + 45, cy + 25)},
            {"tip": "biyo_hendek", "sembol": "", "geometry": box(cx - 35, cy + 15, cx - 5, cy + 40)},
            {"tip": "su_meydani", "sembol": "sensor", "geometry": Point(cx + 15, cy - 25)},
        ],
        crs=park_g.crs,
    ).to_file(dummy_gpkg, layer="tasarim", driver="GPKG")

    vz_out = run_vaziyet_ciz(vz_p().parse_args([
        "--tasarim", dummy_gpkg,
        "--altlik-sinir", osm_er,
        "--altlik-filtre", "Bahçekapı",
        "--binalar", os.path.join(ROOT, "veri", "knde_osm_v4.gpkg"),
        "--yollar", osm_er,
        "--baslik", "Deneme Vaziyet Planı (Bahçekapı Altlığı + Uydurma 3 Çokgen)",
        "--cikti", os.path.join(OUT, "test_vaziyet"),
        "--cevrimdisi",
    ]))
    assert os.path.exists(vz_out)
    assert os.path.exists(os.path.join(OUT, "test_vaziyet.svg"))

    # 2. kesit_ciz: iki bölmeli hazne (uydurma ölçülerle, kuru + sağanak, kitaplık siluetleri)
    kesit_yaml = os.path.join(OUT, "kesit_ornek.yaml")
    with open(kesit_yaml, "w", encoding="utf-8") as f:
        f.write(
            'baslik: "Deneme İki Bölmeli Hazne Kesiti (Uydurma)"\n'
            "genislik_m: 26.0\n"
            "durumlar: [kuru, saganak]\n"
            "katmanlar:\n"
            '  - ad: "Yüzey Pasif Bölme (Kum-Kompost)"\n'
            "    kalinlik_m: 0.35\n"
            '    tarama: ".."\n'
            '    renk: "#bbf7d0"\n'
            "    x_bas_m: 0.0\n"
            "    x_bit_m: 14.0\n"
            '  - ad: "Çakıl Yastık"\n'
            "    kalinlik_m: 0.30\n"
            '    tarama: "oo"\n'
            '    renk: "#e2e8f0"\n'
            "    x_bas_m: 0.0\n"
            "    x_bit_m: 26.0\n"
            '  - ad: "Tetikli Yeraltı Kaset Bölmesi"\n'
            "    kalinlik_m: 1.20\n"
            '    tarama: "++"\n'
            '    renk: "#ddd6fe"\n'
            "    x_bas_m: 14.0\n"
            "    x_bit_m: 26.0\n"
            '    durum_kuru: "bos"\n'
            '    durum_saganak: "dolu"\n'
            "su_seviyeleri:\n"
            "  kuru_gun_m: -0.45\n"
            "  saganak_m: 0.25\n"
            "siluetler:\n"
            "  - x_m: 3.0\n"
            '    tur: "agac_gorunusu"\n'
            "  - x_m: 8.5\n"
            '    tur: "insan_yetiskin"\n'
            "  - x_m: 10.5\n"
            '    tur: "insan_cocuk"\n'
            "  - x_m: 16.5\n"
            '    tur: "insan_tekerlekli_sandalye"\n'
            "semboller:\n"
            "  - x_m: 14.0\n"
            "    y_m: -0.4\n"
            '    ad: "vana"\n'
            "  - x_m: 24.0\n"
            "    y_m: -0.2\n"
            '    ad: "sensor"\n'
        )
    ks_out = run_kesit_ciz(ks_p().parse_args(["--yaml", kesit_yaml, "--cikti", os.path.join(OUT, "test_kesit"), "--cevrimdisi"]))
    assert os.path.exists(ks_out)

    # 3. diyagram_ciz: 3 sütunlu sarı/turuncu/kırmızı tetik düzeni
    diy_yaml = os.path.join(OUT, "diyagram_ornek.yaml")
    with open(diy_yaml, "w", encoding="utf-8") as f:
        f.write(
            'baslik: "Deneme 3 Aşamalı Tetik Düzeni (Uydurma)"\n'
            'duzen: "tetik_3_sutun"\n'
            "kutular:\n"
            '  - baslik: "SARI: Hazırlık"\n'
            '    metin: "MGM tahmin eşiği"\n'
            '    renk: "#eab308"\n'
            '    ikon: "telefon_sms"\n'
            '  - baslik: "TURUNCU: Ön Açılış"\n'
            '    metin: "Sensör tetik X=12 dk"\n'
            '    renk: "#ea580c"\n'
            '    ikon: "sensor"\n'
            '  - baslik: "KIRMIZI: Tepe Tıraşlama"\n'
            '    metin: "Vana tam açık"\n'
            '    renk: "#b91c1c"\n'
            '    ikon: "vana"\n'
        )
    dy_out = run_diyagram_ciz(dy_p().parse_args(["--yaml", diy_yaml, "--cikti", os.path.join(OUT, "test_diyagram"), "--cevrimdisi"]))
    assert os.path.exists(dy_out)

    # 4. pafta_yerlestir: büyük vaziyet (>=%50) + 2 kesit + 1 diyagram + 3 metin bloğu
    duz_yaml = os.path.join(OUT, "duzen_ornek.yaml")
    vz_p_fwd = vz_out.replace("\\", "/")
    ks_p_fwd = ks_out.replace("\\", "/")
    dy_p_fwd = dy_out.replace("\\", "/")
    with open(duz_yaml, "w", encoding="utf-8") as f:
        f.write(
            'pafta_no: "2/2"\n'
            'tarih: "10 Aralık 2026"\n'
            'kaynak_satiri: "Test pafta düzeni (12 sütunlu ızgara)"\n'
            "metinler:\n"
            '  - baslik: "Deneme Pafta Başlığı (48 pt)"\n'
            "    baslik_pt: 48\n"
            '    metin: "Kısa metin bloğu 1 (18 pt)."\n'
            "    metin_pt: 18\n"
            "    sutun_bas: 1\n"
            "    y_mm: 572\n"
            "    w_mm: 270\n"
            "    h_mm: 55\n"
            '  - baslik: ""\n'
            "    baslik_pt: 48\n"
            '    metin: "Kısa metin bloğu 2 (18 pt)."\n'
            "    metin_pt: 18\n"
            "    sutun_bas: 5\n"
            "    y_mm: 572\n"
            "    w_mm: 250\n"
            "    h_mm: 40\n"
            '  - baslik: ""\n'
            "    baslik_pt: 48\n"
            '    metin: "Kısa metin bloğu 3 (18 pt)."\n'
            "    metin_pt: 18\n"
            "    sutun_bas: 9\n"
            "    y_mm: 572\n"
            "    w_mm: 250\n"
            "    h_mm: 40\n"
            "gorseller:\n"
            f'  - yol: "{vz_p_fwd}"\n'
            '    baslik: "Ana Vaziyet"\n'
            "    ana_cizim: true\n"
            "    sutun_bas: 1\n"
            "    sutun_bit: 7\n"
            "    y_mm: 45\n"
            "    h_mm: 465\n"
            f'  - yol: "{ks_p_fwd}"\n'
            '    baslik: "Kesit 1-2"\n'
            "    sutun_bas: 8\n"
            "    sutun_bit: 12\n"
            "    y_mm: 285\n"
            "    h_mm: 225\n"
            f'  - yol: "{dy_p_fwd}"\n'
            '    baslik: "Tetik Diyagramı"\n'
            "    sutun_bas: 8\n"
            "    sutun_bit: 12\n"
            "    y_mm: 45\n"
            "    h_mm: 215\n"
        )
    py_out = run_pafta_yerlestir(py_p().parse_args(["--yaml", duz_yaml, "--cikti", os.path.join(OUT, "test_pafta"), "--cevrimdisi"]))
    assert os.path.exists(py_out)

    # 5. sunum_uret
    sun_yaml = os.path.join(OUT, "sunum_ornek.yaml")
    with open(sun_yaml, "w", encoding="utf-8") as f:
        f.write(
            "slaytlar:\n"
            '  - baslik: "Slayt 1: Deneme Vaziyet"\n'
            f'    gorsel: "{vz_p_fwd}"\n'
            '  - baslik: "Slayt 2: Deneme Diyagram"\n'
            f'    gorsel: "{dy_p_fwd}"\n'
        )
    su_out = run_sunum_uret(su_p().parse_args(["--yaml", sun_yaml, "--cikti", os.path.join(OUT, "test_sunum"), "--cevrimdisi"]))
    assert os.path.exists(su_out)
