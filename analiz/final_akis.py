# -*- coding: utf-8 -*-
"""Final Günü Tek Komut Akışı (BUCASU).

QGIS'te çizilen tasarim.gpkg çokgenlerini okur; tutma hacmi, boşalma süresi,
boşalma süresi uyarısı, kalem bazlı maliyet, kurum/finansman tablosu,
pafta etiket listesi ve seçilen tema kartı göstergesini üretir.
"""

from __future__ import annotations

import argparse
import math
import os
import time
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd

from kart_gostergeleri import build_parser as kg_parser, run_kart_gostergeleri
from ortak import load_config, resolve_path


def create_empty_tasarim_template(path: str, crs_epsg: int = 5253) -> str:
    """Yalnızca alan tanımlarını içeren boş tasarim.gpkg şablonu üretir."""
    gdf = gpd.GeoDataFrame(
        {
            "tip": pd.Series(dtype="str"),
            "derinlik_m": pd.Series(dtype="float64"),
            "mekan_adi": pd.Series(dtype="str"),
            "mekan_turu": pd.Series(dtype="str"),
        },
        geometry=gpd.GeoSeries([], crs=f"EPSG:{crs_epsg}"),
        crs=f"EPSG:{crs_epsg}",
    )
    gdf.to_file(path, layer="tasarim", driver="GPKG")
    return path


def _infer_mekan_turu(mekan_adi: str, explicit_tur: object, acik_row: Optional[pd.Series]) -> str:
    if pd.notna(explicit_tur) and str(explicit_tur).strip():
        t = str(explicit_tur).strip().lower()
        if "okul" in t or "lise" in t:
            return "okul"
        if "otopark" in t:
            return "otopark"
        if "park" in t:
            return "park"
    if acik_row is not None:
        t2 = str(acik_row.get("tur", "")).lower()
        if "okul" in t2:
            return "okul"
        if "otopark" in t2:
            return "otopark"
        if "park" in t2:
            return "park"
    nm = mekan_adi.lower()
    if any(k in nm for k in ("okul", "lise", "ilkokul", "ortaokul")):
        return "okul"
    if "otopark" in nm:
        return "otopark"
    if "park" in nm:
        return "park"
    return "varsayilan"


def _compute_itemized_cost(
    tip: str,
    alan_m2: float,
    perim_m: float,
    derinlik_m: float,
    katman_m: float,
    csb_cfg: dict,
    vars_cfg: dict,
) -> tuple[float, float, str]:
    """Her tip için kalem bazlı maliyet (ÇŞİDB pozları + varsayım kalemleri; ortak donanım hariç)."""
    p_kazi = float(csb_cfg.get("makineyle_kazi", {}).get("deger", 91.18))
    p_cakil = float(csb_cfg.get("kirmatas_cakil_drenaj", {}).get("deger", 1112.63))
    p_geo = float(csb_cfg.get("geotekstil_serilmesi", {}).get("deger", 64.48))
    p_kap = float(csb_cfg.get("beton_parke_tasi_dosenmesi", {}).get("deger", 1025.28))
    p_bord = float(csb_cfg.get("bordur", {}).get("deger", 360.19))

    p_toprak = float(vars_cfg.get("bitkisel_toprak", {}).get("deger", 450.0))

    items: List[tuple[str, float]] = []
    # Kazı ve alt katman (tüm tiplerde)
    kazi_m3 = alan_m2 * (derinlik_m + katman_m)
    items.append((f"Kazı (15.120.1001, {kazi_m3:,.1f} m³)", kazi_m3 * p_kazi))

    cakil_m3 = alan_m2 * katman_m
    items.append((f"Kırmataş/çakıl (15.125.1006, {cakil_m3:,.1f} m³)", cakil_m3 * p_cakil))

    items.append((f"Geotekstil (15.245.1001, {alan_m2:,.0f} m²)", alan_m2 * p_geo))

    # Kaplama yalnızca kaplanan yüzeylerde; biyo-hendek ve yağmur bahçesinde kaplama yok
    if tip in ("su_meydani", "gecirgen_kaplama"):
        items.append((f"Kaplama (15.435.1005, {alan_m2:,.0f} m²)", alan_m2 * p_kap))

    if tip != "yeralti_depo":
        items.append((f"Bordür (15.435.1213, {perim_m:,.0f} m)", perim_m * p_bord))

    varsayim_tl = 0.0
    if tip in ("yagmur_bahcesi", "biyo_hendek", "biyo_hendek_kademeli"):
        toprak_m3 = alan_m2 * 0.25
        v_toprak = toprak_m3 * p_toprak
        items.append((f"Bitkisel toprak (varsayım) ({toprak_m3:,.1f} m³)", v_toprak))
        varsayim_tl += v_toprak

    tot_tl = sum(v for _, v in items)
    detail = " | ".join(f"{k}: {v:,.0f} TL" for k, v in items)
    return tot_tl, varsayim_tl, detail


def _compute_type_benchmarks(turler_cfg: dict, csb_cfg: dict, vars_cfg: dict, sizma_orta: float, olay_sa: float) -> Dict[str, float]:
    """Config'den her tip için ortalama TL/m³ hesaplar (1000 m² referans alan)."""
    res: Dict[str, float] = {}
    ref_a, ref_p = 1000.0, 130.0
    for t_name, t_cfg in turler_cfg.items():
        if t_name == "yesil_cati":
            continue
        d = float(t_cfg.get("biriktirme_derinligi_m", 0.30))
        k = float(t_cfg.get("katman_kalinligi_m", 0.30))
        b = float(t_cfg.get("bosluk_orani", 0.35))
        yuzey = ref_a * d
        alt_k = ref_a * k * b
        q_inf = ref_a * (sizma_orta / 1000.0)
        bos_sa = (yuzey + alt_k) / max(q_inf, 1e-6)
        vol = yuzey + alt_k + q_inf * min(olay_sa + bos_sa, olay_sa)
        cost, _, _ = _compute_itemized_cost(t_name, ref_a, ref_p, d, k, csb_cfg, vars_cfg)
        res[t_name] = round(cost / max(vol, 1.0), 0)
    return res


def run_final_akis(args: argparse.Namespace) -> pd.DataFrame:
    t0 = time.perf_counter()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    genel = cfg.get("genel", {})
    b2 = cfg.get("betik2_tutma_kapasitesi", {})
    ta = cfg.get("tepe_akis", {})
    turler_cfg = b2.get("turler", {})
    mal_root = cfg.get("maliyet", {})
    csb_cfg = mal_root.get("csb_kalemleri", {})
    vars_cfg = mal_root.get("varsayim_kalemleri", {})
    kim_cfg = cfg.get("kim_yapar_kim_oder", {})

    if args.sablon:
        sablon_path = resolve_path(base_dir, args.tasarim)
        create_empty_tasarim_template(sablon_path, int(genel.get("crs_epsg", 5253)))
        print(f"SABLON_URETILDI: {sablon_path}")
        return pd.DataFrame()

    cikti = resolve_path(base_dir, args.cikti_dizini or os.path.join(genel.get("cikti_dizini", "cikti"), "final"))
    os.makedirs(cikti, exist_ok=True)

    tasarim_path = resolve_path(base_dir, args.tasarim)
    if not os.path.exists(tasarim_path):
        raise FileNotFoundError(f"Tasarım katmanı bulunamadı: {tasarim_path}")

    try:
        gdf = gpd.read_file(tasarim_path, layer="tasarim")
    except Exception:
        gdf = gpd.read_file(tasarim_path)

    if len(gdf) == 0:
        raise ValueError(f"Tasarım katmanı boş ({tasarim_path}). Lütfen QGIS'te en az bir çokgen çizin.")

    if gdf.crs is not None and gdf.crs.to_epsg() != int(genel.get("crs_epsg", 5253)):
        gdf = gdf.to_crs(epsg=int(genel.get("crs_epsg", 5253)))

    acik_csv = resolve_path(base_dir, args.acik_csv or os.path.join(genel.get("cikti_dizini", "cikti"), "analiz", "acik_alan_potansiyeli.csv"))
    acik_df = pd.read_csv(acik_csv) if os.path.exists(acik_csv) else pd.DataFrame()

    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(genel.get("cikti_dizini", "cikti"), "analiz", "akis_hacmi.gpkg"))
    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi") if os.path.exists(akis_gpkg) else None

    sizma_orta = float(b2.get("sizma_senaryolari_mm_saat", {}).get("orta", 15.0))
    olay_sa = float(b2.get("olay_suresi_saat", 24.0))
    esik_okul_sa = float(b2.get("bosalma_esik_okul_saat", 24.0))
    esik_genel_sa = float(b2.get("bosalma_esik_saat", 48.0))
    orifis_d0_cm = float(ta.get("bosaltma_agzi_capi_m", 0.15)) * 100.0

    rows: List[Dict[str, object]] = []
    etiket_lines: List[str] = ["=== PAFTA ETİKET LİSTESİ ==="]
    tot_varsayim_tl = 0.0
    kalan_sinir_by_mekan: Dict[str, float] = {}
    bosluk_varsayim_kullanildi = False

    _tip_not_map = {
        "su_meydani": f"Yüzey + çakıl boşluk depolama; orifis {orifis_d0_cm:.0f} cm, kuru gün spor alanı",
        "yagmur_bahcesi": "Bitkisel toprak katmanı (varsayım) + çakıl drenaj",
        "biyo_hendek": "1,5 m genişlikte sığ iletim/tutma şeridi; bitkisel toprak (varsayım)",
        "gecirgen_kaplama": "Avlu/otopark geçirgen beton parke kaplama",
        "yeralti_depo": "Modüler kaset alt katman depolama",
    }

    for idx, r in gdf.iterrows():
        geom = r.geometry
        if geom is None or geom.is_empty:
            continue
        tip = str(r.get("tip") or "su_meydani").strip()
        if tip not in turler_cfg:
            continue
        if geom.geom_type in ("LineString", "MultiLineString"):
            geom = geom.buffer(0.75)  # 1.5 m genişlikli biyo-hendek şeridi
        elif geom.geom_type == "Point":
            continue
        alan_m2 = float(geom.area)
        perim_m = float(geom.length)
        mekan_adi = str(r.get("mekan_adi") or f"Mekân {idx + 1}").strip()
        t_cfg = turler_cfg.get(tip, turler_cfg.get("su_meydani", {}))

        der_raw = r.get("derinlik_m", None)
        derinlik_m = float(der_raw) if (pd.notna(der_raw) and float(der_raw) >= 0.0) else float(t_cfg.get("biriktirme_derinligi_m", 0.30))
        katman_m = float(t_cfg.get("katman_kalinligi_m", 0.30))
        if "bosluk_orani" in t_cfg and t_cfg.get("bosluk_orani") is not None:
            bosluk = float(t_cfg["bosluk_orani"])
        else:
            bosluk = 0.35
            bosluk_varsayim_kullanildi = True

        acik_row = None
        ulasan_sinir = np.inf
        if len(acik_df) > 0:
            m = acik_df[acik_df["ad"].astype(str).str.lower() == mekan_adi.lower()]
            if len(m) == 0:
                m = acik_df[acik_df["ad"].astype(str).str.contains(mekan_adi[:12], case=False, na=False)]
            if len(m) > 0:
                acik_row = m.iloc[0]
                ulasan_sinir = float(acik_row.get("ulasan_akis_m3", 0.0)) + float(acik_row.get("yonlendirilebilir_yol_akisi_m3", 0.0))

        if not np.isfinite(ulasan_sinir) and cells is not None and len(cells) > 0:
            hits = cells[cells.geometry.intersects(geom)]
            if len(hits) > 0:
                ulasan_sinir = sum(
                    float(hr["toplam_hacim_m3"]) * min(1.0, float(hr.geometry.intersection(geom).area) / max(float(hr["alan_m2"]), 1.0))
                    for _, hr in hits.iterrows()
                )

        yuzey = alan_m2 * derinlik_m
        alt_k = alan_m2 * katman_m * bosluk
        anlik_dep = yuzey + alt_k
        q_inf = alan_m2 * (sizma_orta / 1000.0)
        bosalma_sa = anlik_dep / max(q_inf, 1e-6)
        if mekan_adi not in kalan_sinir_by_mekan:
            kalan_sinir_by_mekan[mekan_adi] = ulasan_sinir
        kalan_sinir = kalan_sinir_by_mekan[mekan_adi]
        birikim_sa = min(olay_sa, kalan_sinir / max(q_inf, 1e-6)) if np.isfinite(kalan_sinir) else olay_sa
        sizma_24 = q_inf * birikim_sa
        ham_tot_24 = anlik_dep + sizma_24
        yonetilen_24 = min(ham_tot_24, kalan_sinir) if np.isfinite(kalan_sinir) else ham_tot_24
        if np.isfinite(kalan_sinir):
            kalan_sinir_by_mekan[mekan_adi] = max(0.0, kalan_sinir - yonetilen_24)

        mtur = _infer_mekan_turu(mekan_adi, r.get("mekan_turu", None), acik_row)
        hedef_sa = esik_okul_sa if mtur == "okul" else esik_genel_sa
        if bosalma_sa > hedef_sa:
            d_yeni_cm = orifis_d0_cm * math.sqrt(bosalma_sa / hedef_sa)
            d_fark_cm = d_yeni_cm - orifis_d0_cm
            hedef_der = max(0.0, (hedef_sa * q_inf / max(alan_m2, 1.0)) - katman_m * bosluk)
            der_fark = max(0.0, derinlik_m - hedef_der)
            uyari_str = f"UYARI (>{hedef_sa:.0f} sa): orifis +{d_fark_cm:.1f} cm ({orifis_d0_cm:.1f}->{d_yeni_cm:.1f} cm) veya derinlik -{der_fark:.2f} m"
        else:
            uyari_str = "Uygun"

        tot_tl, vars_tl, kalem_detay = _compute_itemized_cost(tip, alan_m2, perim_m, derinlik_m, katman_m, csb_cfg, vars_cfg)
        tot_varsayim_tl += vars_tl
        tl_per_m3_anlik = round(tot_tl / max(anlik_dep, 1e-6), 0)
        tl_per_m3_24sa = round(tot_tl / max(yonetilen_24, 1e-6), 0)
        k_info = kim_cfg.get(mtur, kim_cfg.get("varsayilan", {}))
        kim_yapar = str(k_info.get("kim_yapar", "Buca Belediyesi"))
        kim_oder = str(k_info.get("kim_oder", "İLBANK–Dünya Bankası kredisi, YİDEP eylemi"))

        no = len(rows) + 1
        not_str = _tip_not_map.get(tip, str(r.get("ad") or tip))
        rows.append({
            "no": no,
            "mekan_adi": mekan_adi,
            "tip": tip,
            "alan_m2": round(alan_m2, 1),
            "anlik_depolama_m3": round(anlik_dep, 1),
            "yonetilen_24sa_m3": round(yonetilen_24, 1),
            "bosalma_saat": round(bosalma_sa, 1),
            "UYARI": uyari_str,
            "maliyet_tl": round(tot_tl, 0),
            "tl_per_m3": tl_per_m3_anlik,
            "tl_per_m3_24sa": tl_per_m3_24sa,
            "not": not_str,
            "maliyet_kalemleri": kalem_detay,
            "kim_yapar": kim_yapar,
            "kim_oder": kim_oder,
        })
        etiket_lines.append(
            f"[{no}] {mekan_adi} | {tip} ({alan_m2:,.0f} m², d={derinlik_m:.2f} m) | "
            f"Anlık: {anlik_dep:,.1f} m³ | 24 sa: {yonetilen_24:,.1f} m³ | Boşalma: {bosalma_sa:.1f} sa ({uyari_str}) | "
            f"Maliyet: {tot_tl:,.0f} TL ({tl_per_m3_anlik:,.0f} TL/m³ anlık, {tl_per_m3_24sa:,.0f} TL/m³ 24sa) | Kalemler: {kalem_detay} | Uygulama: {kim_yapar}"
        )

    # Ortak donanım satırı (tasarim_lise.gpkg gerçek adetlerinden: sensör, vana, sel modu panosu, gösterge paneli)
    n_sens = int((gdf["tip"].astype(str) == "sensor").sum()) if "tip" in gdf.columns else 0
    n_vana = int((gdf["tip"].astype(str) == "bosaltma_vana").sum()) if "tip" in gdf.columns else 0
    n_pano = int((gdf["tip"].astype(str) == "sel_modu_panosu").sum()) if "tip" in gdf.columns else 0
    n_gost = int((gdf["tip"].astype(str) == "gosterge_paneli").sum()) if "tip" in gdf.columns else 0
    if n_sens + n_vana + n_pano + n_gost > 0:
        p_sens = float(vars_cfg.get("sensor", {}).get("deger", 18500.0))
        p_vana = float(vars_cfg.get("vana", {}).get("deger", 12000.0))
        p_pano = float(vars_cfg.get("pano", {}).get("deger", 9500.0))
        p_gost = float(vars_cfg.get("gosterge_paneli", {}).get("deger", p_pano))
        ortak_parts = []
        ortak_tl = 0.0
        if n_sens > 0:
            ortak_tl += n_sens * p_sens
            ortak_parts.append(f"Sensör (varsayım) ({n_sens} ad.): {n_sens * p_sens:,.0f} TL")
        if n_vana > 0:
            ortak_tl += n_vana * p_vana
            ortak_parts.append(f"Vana (varsayım) ({n_vana} ad.): {n_vana * p_vana:,.0f} TL")
        if n_pano > 0:
            ortak_tl += n_pano * p_pano
            ortak_parts.append(f"Sel modu panosu (varsayım) ({n_pano} ad.): {n_pano * p_pano:,.0f} TL")
        if n_gost > 0:
            ortak_tl += n_gost * p_gost
            ortak_parts.append(f"Gösterge paneli (varsayım) ({n_gost} ad.): {n_gost * p_gost:,.0f} TL")
        tot_varsayim_tl += ortak_tl
        k_ort = kim_cfg.get("okul", kim_cfg.get("varsayilan", {}))
        rows.append({
            "no": len(rows) + 1,
            "mekan_adi": rows[0]["mekan_adi"] if rows else "Ortak",
            "tip": "ortak_donanim",
            "alan_m2": 0.0,
            "anlik_depolama_m3": 0.0,
            "yonetilen_24sa_m3": 0.0,
            "bosalma_saat": None,
            "UYARI": "-",
            "maliyet_tl": round(ortak_tl, 0),
            "tl_per_m3": None,
            "tl_per_m3_24sa": None,
            "not": "Ortak izleme ve kontrol donanımı (tasarım katmanı gerçek adetleri, varsayım)",
            "maliyet_kalemleri": " | ".join(ortak_parts),
            "kim_yapar": str(k_ort.get("kim_yapar", "Buca Belediyesi")),
            "kim_oder": str(k_ort.get("kim_oder", "İLBANK–Dünya Bankası kredisi, YİDEP eylemi")),
        })

    tablo_df = pd.DataFrame(rows)
    toplam_alan = float(tablo_df["alan_m2"].sum()) if len(tablo_df) > 0 else 0.0
    toplam_anlik = float(tablo_df["anlik_depolama_m3"].sum()) if len(tablo_df) > 0 else 0.0
    toplam_24sa = float(tablo_df["yonetilen_24sa_m3"].sum()) if len(tablo_df) > 0 else 0.0
    toplam_tl = float(tablo_df["maliyet_tl"].sum()) if len(tablo_df) > 0 else 0.0
    ort_tl_m3_anlik = round(toplam_tl / max(toplam_anlik, 1e-6), 0)
    ort_tl_m3_24sa = round(toplam_tl / max(toplam_24sa, 1e-6), 0)
    vars_pct = (tot_varsayim_tl / max(toplam_tl, 1e-6)) * 100.0

    formul_notu = (
        "Formül: anlik_depolama_m3 = (alan×derinlik) + (alan×katman_kalinligi×bosluk_orani); "
        "yonetilen_24sa_m3 = min(anlik_depolama + 24sa sızma/orifis boşalma, gelen_su_siniri). "
        f"Kıyas: {mal_root.get('kiyas', {}).get('not', 'Benthemplein ~4,5 M€ / ~1.750 m³')}"
    )
    toplam_row = {
        "no": "TOPLAM",
        "mekan_adi": f"{max(0, len(rows) - (1 if n_sens + n_vana + n_pano + n_gost > 0 else 0))} mekân + ortak donanım",
        "tip": "-",
        "alan_m2": round(toplam_alan, 1),
        "anlik_depolama_m3": round(toplam_anlik, 1),
        "yonetilen_24sa_m3": round(toplam_24sa, 1),
        "bosalma_saat": None,
        "UYARI": "-",
        "maliyet_tl": round(toplam_tl, 0),
        "tl_per_m3": ort_tl_m3_anlik,
        "tl_per_m3_24sa": ort_tl_m3_24sa,
        "not": formul_notu,
        "maliyet_kalemleri": f"Varsayım kalemleri payı: %{vars_pct:.1f} ({tot_varsayim_tl:,.0f} TL)",
        "kim_yapar": "-",
        "kim_oder": "-",
    }
    tablo_out = pd.concat([tablo_df, pd.DataFrame([toplam_row])], ignore_index=True)
    tablo_path = os.path.join(cikti, "final_ozet_tablo.csv")
    tablo_out.to_csv(tablo_path, index=False, encoding="utf-8")

    vars_txt_path = os.path.join(cikti, "varsayimlar.txt")
    with open(vars_txt_path, "w", encoding="utf-8") as vf:
        vf.write(
            "BUCASU – FİNAL AKIŞ HESAPLAMA FORMÜLLERİ VE VARSAYIMLAR\n"
            "======================================================\n"
            "1) anlik_depolama_m3 = (alan_m2 * derinlik_m) + (alan_m2 * katman_kalinligi_m * bosluk_orani)\n"
            f"   - Gözeneklilik (bosluk_orani): config.yaml (su_meydani/yagmur_bahcesi/biyo_hendek/gecirgen_kaplama için tanımlı; tanımsızsa 0,35 varsayım{' [kullanıldı]' if bosluk_varsayim_kullanildi else ''}).\n"
            "2) yonetilen_24sa_m3 = min(anlik_depolama_m3 + q_inf * min(24 sa, kalan_sinir/q_inf), kalan_sinir)\n"
            f"   - Sızma hızı (orta senaryo): {sizma_orta:.1f} mm/saat | Olay süresi: {olay_sa:.1f} saat | Okul boşalma eşiği: {esik_okul_sa:.0f} saat.\n"
            "3) tl_per_m3 = maliyet_tl / anlik_depolama_m3 | tl_per_m3_24sa = maliyet_tl / yonetilen_24sa_m3.\n"
            f"4) Ortak donanım kalemleri (varsayım): {n_sens} sensör, {n_vana} vana, {n_pano} sel modu panosu, {n_gost} gösterge paneli; toplam varsayım payı %{vars_pct:.1f} ({tot_varsayim_tl:,.0f} TL).\n"
        )

    etiket_lines.append(f"\nTOPLAM MALİYET: {toplam_tl:,.0f} TL | Anlık: {ort_tl_m3_anlik:,.0f} TL/m³ | 24 sa: {ort_tl_m3_24sa:,.0f} TL/m³ | Varsayım kalemleri: %{vars_pct:.1f} ({tot_varsayim_tl:,.0f} TL)")
    etiket_lines.append("Yöntem: SCS-CN (USDA TR-55); birim fiyat: ÇŞİDB Aralık 2026 (poz no'larıyla); varsayım kalemler işaretli.")
    etiket_path = os.path.join(cikti, "pafta_etiket_listesi.txt")
    with open(etiket_path, "w", encoding="utf-8") as f:
        f.write("\n".join(etiket_lines) + "\n")

    kg_args_list = ["--config", args.config, "--kart", args.kart, "--cikti-dizini", cikti]
    if os.path.exists(akis_gpkg):
        kg_args_list.extend(["--akis-gpkg", akis_gpkg])
    if args.binalar:
        kg_args_list.extend(["--catilar", args.binalar])
    if args.yollar:
        kg_args_list.extend(["--yollar", args.yollar])
    if args.nufus:
        kg_args_list.extend(["--nufus", args.nufus])
    if args.direkler:
        kg_args_list.extend(["--direkler", args.direkler])
    run_kart_gostergeleri(kg_parser().parse_args(kg_args_list))

    elapsed = time.perf_counter() - t0
    print(f"FINAL_AKIS_TAMAMLANDI | Süre: {elapsed:.2f} sn | Toplam Maliyet: {toplam_tl:,.0f} TL | Çıktı: {cikti}")
    return tablo_df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Final Günü Tek Komut Akışı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--tasarim", default="tasarim.gpkg", help="QGIS tasarım poligonları GPKG")
    p.add_argument("--kart", default="elektrifikasyon", choices=["elektrifikasyon", "sifir_atik", "yesil_sanayi", "farkindalik"])
    p.add_argument("--sablon", action="store_true", help="Yalnızca boş tasarim.gpkg şablonu üretir")
    p.add_argument("--cevrimdisi", action="store_true", help="Tamamen yerel dosyalarla çalışır")
    p.add_argument("--acik-csv", default=None)
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--binalar", default=None)
    p.add_argument("--yollar", default=None)
    p.add_argument("--nufus", default=None)
    p.add_argument("--direkler", default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_final_akis(build_parser().parse_args())
