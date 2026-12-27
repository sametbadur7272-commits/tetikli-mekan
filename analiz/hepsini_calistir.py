# -*- coding: utf-8 -*-
"""BUCASU Final Günü Analiz Araç Seti - Tüm Betikleri Sırayla Çalıştırır."""

from __future__ import annotations

import argparse
import os
import time

from akis_hacmi import build_parser as p1_parser, run_akis_hacmi
from butunlesme_tablosu import build_parser as pb_parser, run_butunlesme
from esik_egrisi import build_parser as p7_parser, run_esik_egrisi
from guvenli_rota import build_parser as pg_parser, run_guvenli_rota
from kart_gostergeleri import build_parser as pk_parser, run_kart_gostergeleri
from maliyet import build_parser as pm_parser, run_maliyet
from ortak import load_config, resolve_path
from ozet_sayilar import build_parser as p6_parser, run_ozet_sayilar
from pafta_gorsel import build_parser as p5_parser, run_pafta_gorsel
from sensor_yerlesimi import build_parser as p3_parser, run_sensor_yerlesimi
from tepe_akis import build_parser as pt_parser, run_tepe_akis
from tutma_kapasitesi import build_parser as p2_parser, run_tutma_kapasitesi
from uyari_kapsama import build_parser as p4_parser, run_uyari_kapsama
from uyari_suresi import build_parser as pu_parser, run_uyari_suresi


def main() -> None:
    ap = argparse.ArgumentParser(description="BUCASU Tüm Analiz Betiklerini Sırayla Çalıştır")
    ap.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    ap.add_argument("--yagis-mm", type=float, default=None, help="Yağış P (mm)")
    ap.add_argument("--toprak-grubu", default=None, help="Hidrolojik toprak grubu (A/B/C/D)")
    ap.add_argument("--mudahale", default=None, help="Kullanıcının girdiği müdahale poligon katmanı (opsiyonel)")
    ap.add_argument("--sensor-sayisi", type=int, default=None, help="Sensör sayısı k")
    ap.add_argument("--yaricap-m", type=float, default=None, help="Sensör kapsama yarıçapı (m)")
    ap.add_argument("--zorunlu-havza-girisi", action="store_true", help="Havza giriş noktalarını sensörde zorunlu tut")
    ap.add_argument("--muhtarlik", default=None, help="Muhtarlık nokta katmanı (opsiyonel)")
    ap.add_argument("--bilgi-noktalari", default=None, help="Bilgi noktaları katmanı (opsiyonel)")
    ap.add_argument("--hedefler", default=None, help="Güvenli rota hedefleri katmanı (opsiyonel)")
    ap.add_argument("--yaya-agi", default=None, help="Yaya ağı katmanı (opsiyonel)")
    ap.add_argument("--kart", default="hepsi", help="Tema kartı göstergesi (elektrifikasyon/sifir_atik/yesil_sanayi/farkindalik/hepsi)")
    ap.add_argument("--hucreler", default=None, help="Özel hücre GPKG yolu (varsayılan config'den)")
    ap.add_argument("--hucreler-katman", default=None, help="Özel hücre katman adı")
    ap.add_argument("--binalar", default=None, help="Özel binalar GPKG")
    ap.add_argument("--yollar", default=None, help="Özel yollar GPKG")
    ap.add_argument("--dem", default=None, help="Özel DEM GeoTIFF")
    ap.add_argument("--akis", default=None, help="Özel akış birikimi GeoTIFF")
    ap.add_argument("--yesil", default=None, help="Özel yeşil oran CSV")
    ap.add_argument("--nufus", default=None, help="Özel nüfus CSV")
    ap.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    args = ap.parse_args()

    t0 = time.perf_counter()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    cikti = resolve_path(base_dir, args.cikti_dizini or cfg.get("genel", {}).get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)
    varsayim_yol = os.path.join(cikti, cfg.get("genel", {}).get("varsayimlar_dosyasi", "varsayimlar.txt"))
    if os.path.exists(varsayim_yol):
        os.remove(varsayim_yol)

    # Betik 1
    a1 = p1_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    for k in ("hucreler", "hucreler_katman", "binalar", "yollar", "dem", "akis", "yesil", "yagis_mm", "toprak_grubu"):
        setattr(a1, k, getattr(args, k))
    run_akis_hacmi(a1)

    # Betik 2 (müdahale katmanı verilmişse)
    if args.mudahale:
        a2 = p2_parser().parse_args(["--config", args.config, "--mudahale", args.mudahale, "--cikti-dizini", cikti])
        a2.yagis_mm = args.yagis_mm
        a2.nufus = args.nufus
        run_tutma_kapasitesi(a2)

    # Betik 3
    a3 = p3_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    for k in ("hucreler", "hucreler_katman", "yollar", "akis", "nufus", "sensor_sayisi", "yaricap_m"):
        setattr(a3, k, getattr(args, k))
    a3.zorunlu_havza_girisi = args.zorunlu_havza_girisi
    run_sensor_yerlesimi(a3)

    # Betik 4
    a4 = p4_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    for k in ("hucreler", "hucreler_katman", "nufus", "muhtarlik", "bilgi_noktalari"):
        setattr(a4, k, getattr(args, k))
    run_uyari_kapsama(a4)

    # Betik 5
    a5 = p5_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    run_pafta_gorsel(a5)

    # Betik 6
    a6 = p6_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    run_ozet_sayilar(a6)

    # Betik 7 (Yağış-akış eğrisi)
    a7 = p7_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    a7.toprak_grubu = args.toprak_grubu
    run_esik_egrisi(a7)

    # Kriter güçlendirme modülleri
    at = pt_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    at.yagis_mm = args.yagis_mm
    run_tepe_akis(at)

    au = pu_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
    au.dem = args.dem
    run_uyari_suresi(au)

    if args.mudahale:
        ab = pb_parser().parse_args(["--config", args.config, "--mudahale", args.mudahale, "--cikti-dizini", cikti])
        run_butunlesme(ab)
        am = pm_parser().parse_args(["--config", args.config, "--cikti-dizini", cikti])
        run_maliyet(am)

    if args.hedefler:
        ag = pg_parser().parse_args(["--config", args.config, "--hedefler", args.hedefler, "--cikti-dizini", cikti])
        for k in ("yaya_agi", "binalar", "dem"):
            setattr(ag, k, getattr(args, k))
        run_guvenli_rota(ag)

    ak = pk_parser().parse_args(["--config", args.config, "--kart", args.kart, "--cikti-dizini", cikti])
    ak.catilar = args.binalar
    ak.yollar = args.yollar
    run_kart_gostergeleri(ak)

    dt = time.perf_counter() - t0
    print(f"\nTAMAMLANDI: Tüm betikler {dt:.2f} saniyede çalıştı. Çıktılar: {cikti}")


if __name__ == "__main__":
    main()
