# -*- coding: utf-8 -*-
"""Betik 2: 3 Bileşenli Tutma Kapasitesi, Sızma Senaryoları, Boşalma Süresi ve Önceden Boşaltma."""

from __future__ import annotations

import argparse
import os
from typing import Dict, List, Tuple

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ortak import add_scale_and_north, load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def _recompute_scs_q(cn: np.ndarray, p_mm: float, ia_katsayi: float) -> np.ndarray:
    cn_c = np.clip(cn, 30.0, 99.0)
    s_mm = 25400.0 / cn_c - 254.0
    ia_mm = ia_katsayi * s_mm
    return np.where(p_mm > ia_mm, ((p_mm - ia_mm) ** 2) / (p_mm - ia_mm + s_mm), 0.0)


def _compute_intervention_components(
    row: pd.Series,
    alan_m2: float,
    ulasan_m3: float,
    turler_cfg: Dict[str, dict],
    sizma_mm_saat: float,
    olay_suresi_saat: float,
    onceki_doluluk: float,
    bosalma_esik: float,
    bosalma_esik_okul: float,
) -> Dict[str, float | str]:
    tur = str(row.get("tur", "yagmur_bahcesi")).strip().lower()
    ad = str(row.get("ad", tur))
    tcfg = turler_cfg.get(tur, turler_cfg.get("yagmur_bahcesi", {}))
    etk = float(tcfg.get("etkinlik", 0.80))

    # (a) Yüzey biriktirme
    der_raw = row.get("derinlik_m", np.nan)
    if tur == "biyo_hendek_kademeli":
        set_h = float(row.get("set_yuksekligi_m", tcfg.get("set_yuksekligi_m", 0.30))) if pd.notna(row.get("set_yuksekligi_m", np.nan)) else float(tcfg.get("set_yuksekligi_m", 0.30))
        set_l = float(row.get("set_araligi_m", tcfg.get("set_araligi_m", 10.0))) if pd.notna(row.get("set_araligi_m", np.nan)) else float(tcfg.get("set_araligi_m", 10.0))
        egim = float(row.get("egim", tcfg.get("egim", 0.03))) if pd.notna(row.get("egim", np.nan)) else float(tcfg.get("egim", 0.03))
        d_yuzey = max(0.05, set_h - 0.5 * egim * set_l)
    else:
        d_yuzey = float(der_raw) if (pd.notna(der_raw) and float(der_raw) > 0) else float(tcfg.get("biriktirme_derinligi_m", 0.25))

    yuzey_m3 = alan_m2 * d_yuzey

    # (b) Alt katman depolama (çakıl=0.35, modüler kaset=0.95)
    kalinlik = float(tcfg.get("katman_kalinligi_m", 0.30))
    bosluk = float(tcfg.get("bosluk_orani", 0.35))
    alt_katman_m3 = alan_m2 * kalinlik * bosluk

    kap_raw = row.get("kapasite_m3", np.nan)
    depolama_brut = float(kap_raw) if (pd.notna(kap_raw) and float(kap_raw) > 0) else (yuzey_m3 + alt_katman_m3)
    depolama_net = depolama_brut * (1.0 - onceki_doluluk)

    # (c) Sızma süresi = suyun birikmiş kaldığı süre; toplam tutma müdahaleye ulaşan akışı aşamaz
    is_okul_sm = (tur in ("okul_su_meydani", "okul_bahcesi_su_meydani")) or (tur == "su_meydani" and "okul" in ad.lower())
    esik_saat = bosalma_esik_okul if is_okul_sm else bosalma_esik

    if tur in ("yeralti_depo", "yesil_cati") or sizma_mm_saat <= 0:
        eff_sizma = 0.0
        birikim_suresi_saat = 0.0
        sizma_m3 = 0.0
        bosalma_saat = 999.0 if depolama_net > 0 else 0.0
        uyari = f"UYARI: >{esik_saat:.0f} sa ({'okul kullanımı için uzun' if is_okul_sm else 'geçirimsiz/tahliye gerekli'})" if bosalma_saat > esik_saat else "Normal"
    else:
        eff_sizma = sizma_mm_saat
        q_inf_m3_h = alan_m2 * (eff_sizma / 1000.0)
        # Fiilen depolanabilen miktar (ulaşan suyla sınırlı)
        fiili_depolanan = min(depolama_net, ulasan_m3)
        bosalma_saat = (fiili_depolanan / q_inf_m3_h) if q_inf_m3_h > 0 else 0.0
        # Suyun birikmiş kaldığı süre: olay süresi + boşalma süresi, ancak ulaşan toplam su / sızma hızını aşamaz
        birikim_suresi_saat = min(olay_suresi_saat + bosalma_saat, ulasan_m3 / q_inf_m3_h) if ulasan_m3 > 0 else 0.0
        sizma_m3 = min(ulasan_m3, q_inf_m3_h * birikim_suresi_saat)
        if bosalma_saat > esik_saat:
            uyari = f"UYARI: >{esik_saat:.0f} sa ({'okul kullanımı için uzun' if is_okul_sm else 'yavaş boşalma'})"
        else:
            uyari = "Normal"

    # Müdahaleye ulaşan akış hacmini aşamaz
    toplam_kapasite = min(ulasan_m3, (depolama_net + sizma_m3) * etk)

    return {
        "ulasan_akis_m3": round(ulasan_m3, 1),
        "yuzey_m3": round(yuzey_m3, 1),
        "alt_katman_m3": round(alt_katman_m3, 1),
        "birikim_suresi_saat": round(birikim_suresi_saat, 1),
        "sizma_m3": round(sizma_m3, 1),
        "toplam_kapasite_m3": round(toplam_kapasite, 1),
        "bosalma_saat": round(bosalma_saat, 1),
        "bosalma_uyari": uyari,
    }


def _run_single_scenario(
    cells_in: gpd.GeoDataFrame,
    mud: gpd.GeoDataFrame,
    b1: dict,
    b2: dict,
    p_mm: float,
    sizma_adi: str,
    sizma_mm_saat: float,
    onceden_bosaltma: bool,
    akis_gpkg: str,
) -> Tuple[gpd.GeoDataFrame, pd.DataFrame, dict]:
    cells = cells_in.copy()
    ia_katsayi = float(b1.get("ia_katsayisi", 0.2))
    turler_cfg = b2.get("turler", {})
    olay_suresi = float(b2.get("olay_suresi_saat", 24.0))
    bosalma_esik = float(b2.get("bosalma_esik_saat", 48.0))
    bosalma_esik_okul = float(b2.get("bosalma_esik_okul_saat", 24.0))
    onceki_doluluk = 0.0 if onceden_bosaltma else float(b2.get("onceki_doluluk_orani", 0.30))
    cn_gecirgen = float(b2.get("gecirgen_kaplama_cn", 76))

    n = len(cells)
    depo_hucre = np.zeros(n, dtype=float)
    gecirgen_oran = np.zeros(n, dtype=float)
    mud_adlari = [[] for _ in range(n)]
    sindex = cells.sindex
    mud_detay = []

    toplam_once = cells["toplam_hacim_m3"].astype(float).values
    for _, row in mud.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty or geom.area <= 0:
            continue
        alan_m2 = float(geom.area)
        tur = str(row.get("tur", "yagmur_bahcesi")).strip().lower()
        ad = str(row.get("ad", tur))

        cand = list(sindex.intersection(geom.bounds))
        inter = {i: float(cells.geometry.iloc[i].intersection(geom).area) for i in cand}
        inter = {i: v for i, v in inter.items() if v > 0}
        tot_i = sum(inter.values())
        if tot_i <= 0:
            continue
        # Müdahaleye ulaşan akış hacmi (kesişen hücrelerin payına göre)
        ulasan_m3 = float(sum(toplam_once[i] * min(1.0, ia / max(float(cells["alan_m2"].iloc[i]), 1.0)) for i, ia in inter.items()))
        ulasan_m3 = max(ulasan_m3, float(sum(toplam_once[i] * (ia / tot_i) for i, ia in inter.items())) * 0.25)

        comp = _compute_intervention_components(row, alan_m2, ulasan_m3, turler_cfg, sizma_mm_saat, olay_suresi, onceki_doluluk, bosalma_esik, bosalma_esik_okul)
        mud_detay.append({"ad": ad, "tur": tur, "alan_m2": round(alan_m2, 1), **comp})

        for i, ia in inter.items():
            mud_adlari[i].append(ad)
            if tur == "gecirgen_kaplama":
                gecirgen_oran[i] += ia / max(float(cells["alan_m2"].iloc[i]), 1.0)
            depo_hucre[i] += float(comp["toplam_kapasite_m3"]) * (ia / tot_i)

    gecirgen_oran = np.clip(gecirgen_oran, 0.0, 1.0)
    cn_once = cells["cn_agirlikli"].astype(float).values
    cn_sonra = cn_once * (1.0 - gecirgen_oran) + np.minimum(cn_once, cn_gecirgen) * gecirgen_oran
    q_sonra = _recompute_scs_q(cn_sonra, p_mm, ia_katsayi)
    yerel_once = cells["yerel_hacim_m3"].astype(float).values
    yerel_cn_sonra = (q_sonra / 1000.0) * cells["alan_m2"].astype(float).values
    cn_tutulan = np.maximum(0.0, yerel_once - yerel_cn_sonra)

    elev = cells["ort_yukseklik_m"].astype(float).values
    downstream = cells["memba_yon_indeks"].astype(int).values
    order = list(np.argsort(-elev, kind="mergesort"))

    gelen_sonra = np.zeros(n, dtype=float)
    toplam_sonra = np.zeros(n, dtype=float)
    gercek_tutulan = np.zeros(n, dtype=float)
    for i in order:
        giren = yerel_cn_sonra[i] + gelen_sonra[i]
        t_depo = min(giren, depo_hucre[i])
        gercek_tutulan[i] = cn_tutulan[i] + t_depo
        toplam_sonra[i] = max(0.0, giren - t_depo)
        j = downstream[i]
        if 0 <= j < n:
            gelen_sonra[j] += toplam_sonra[i]

    toplam_once = cells["toplam_hacim_m3"].astype(float).values
    azalma_m3 = np.maximum(0.0, toplam_once - toplam_sonra)
    cells["cn_sonra"] = np.round(cn_sonra, 2)
    cells["yerel_sonra_m3"] = np.round(yerel_cn_sonra, 1)
    cells["toplam_sonra_m3"] = np.round(toplam_sonra, 1)
    cells["tutulan_hacim_m3"] = np.round(gercek_tutulan, 1)
    cells["azalma_m3"] = np.round(azalma_m3, 1)
    cells["azalma_yuzde"] = np.round(np.where(toplam_once > 0, (azalma_m3 / toplam_once) * 100.0, 0.0), 2)
    cells["mudahale_ad"] = [", ".join(sorted(set(x))) if x else "" for x in mud_adlari]

    # Alan dışı havza paydası
    dis_havza_m3 = 0.0
    havza_gpkg = os.path.join(os.path.dirname(akis_gpkg), "vrb_memba_havzasi.gpkg")
    if os.path.exists(havza_gpkg):
        hgdf = gpd.read_file(havza_gpkg)
        if "alan_disi_ha" in hgdf.columns and len(hgdf) > 0:
            dis_ha = float(hgdf["alan_disi_ha"].iloc[0])
            dis_cn = float(b1.get("dis_havza_cn", 90))
            q_dis = float(_recompute_scs_q(np.array([dis_cn]), p_mm, ia_katsayi)[0])
            dis_havza_m3 = (q_dis / 1000.0) * (dis_ha * 10000.0)

    tot_tutulan = float(cells["tutulan_hacim_m3"].sum())
    tot_yerel = float(cells["yerel_hacim_m3"].sum())
    havza_once = tot_yerel + dis_havza_m3
    uyari_say = sum(1 for d in mud_detay if "UYARI" in str(d["bosalma_uyari"]))

    ozet = {
        "sizma_senaryo": sizma_adi,
        "sizma_mm_saat": sizma_mm_saat,
        "onceden_bosaltma": int(onceden_bosaltma),
        "toplam_yerel_akis_once_m3": round(tot_yerel, 1),
        "havza_toplam_akis_once_m3": round(havza_once, 1),
        "toplam_tutulan_m3": round(tot_tutulan, 1),
        "tutulan_alan_ici_orani_yuzde": round((tot_tutulan / tot_yerel * 100.0) if tot_yerel > 0 else 0.0, 2),
        "tutulan_vrb_havza_orani_yuzde": round((tot_tutulan / havza_once * 100.0) if havza_once > 0 else 0.0, 2),
        "bosalma_48sa_uyari_sayisi": uyari_say,
        "etkilenen_tahmini_nufus": round(float(cells.loc[cells["azalma_m3"] > 0.1, "nufus_tahmini"].sum()), 1),
    }
    return cells, pd.DataFrame(mud_detay), ozet


def run_tutma_kapasitesi(args: argparse.Namespace) -> gpd.GeoDataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    b1 = cfg.get("betik1_akis_hacmi", {})
    b2 = cfg.get("betik2_tutma_kapasitesi", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)
    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti_dizini, "akis_hacmi.gpkg"))
    mudahale_path = resolve_path(base_dir, args.mudahale)
    nufus_path = resolve_path(base_dir, args.nufus or vy.get("nufus_csv", ""))
    p_mm = float(args.yagis_mm if args.yagis_mm is not None else b1.get("yagis_mm", 80.0))

    cells = gpd.read_file(akis_gpkg, layer=args.akis_katman).copy()
    mud = gpd.read_file(mudahale_path, layer=args.mudahale_katman).copy() if args.mudahale_katman else gpd.read_file(mudahale_path).copy()
    if mud.crs != cells.crs:
        mud = mud.to_crs(cells.crs)

    if nufus_path and os.path.exists(nufus_path):
        ndf = pd.read_csv(nufus_path)
        cols = [c for c in ["h3_id", "nufus_tahmini", "sentez_sinif"] if c in ndf.columns and (c not in cells.columns or c == "h3_id")]
        if len(cols) > 1 and "h3_id" in cells.columns:
            cells = cells.merge(ndf[cols], on="h3_id", how="left")
    if "nufus_tahmini" not in cells.columns:
        cells["nufus_tahmini"] = 0.0
    cells["nufus_tahmini"] = cells["nufus_tahmini"].fillna(0.0).astype(float)

    sizma_map = b2.get("sizma_senaryolari_mm_saat", {"dusuk": 0.0, "orta": 15.0, "yuksek": 40.0})
    secili_sen = str(args.sizma_senaryosu or "orta").lower()
    onceden = bool(args.onceden_bosaltma)

    # 3 sızma senaryosu + önceden boşaltma karşılaştırması
    sen_rows = []
    ana_cells, ana_detay, ana_ozet = None, None, None
    for s_ad in ("dusuk", "orta", "yuksek"):
        s_val = float(sizma_map.get(s_ad, 0.0))
        c_out, d_out, o_out = _run_single_scenario(cells, mud, b1, b2, p_mm, s_ad, s_val, onceden, akis_gpkg)
        sen_rows.append(o_out)
        if s_ad == secili_sen:
            ana_cells, ana_detay, ana_ozet = c_out, d_out, o_out

    # Önceden boşaltma karşıt durumu
    _, _, karsit_ozet = _run_single_scenario(cells, mud, b1, b2, p_mm, secili_sen, float(sizma_map.get(secili_sen, 15.0)), not onceden, akis_gpkg)
    fark_bosaltma = abs(float(ana_ozet["toplam_tutulan_m3"]) - float(karsit_ozet["toplam_tutulan_m3"]))

    assert ana_cells is not None and ana_detay is not None and ana_ozet is not None
    ana_cells.to_file(os.path.join(cikti_dizini, "tutma_kapasitesi.gpkg"), layer="tutma_kapasitesi", driver="GPKG")
    ana_cells.drop(columns=["geometry"]).to_csv(os.path.join(cikti_dizini, "tutma_kapasitesi.csv"), index=False, encoding="utf-8")
    ana_detay.to_csv(os.path.join(cikti_dizini, "tutma_mudahale_detay.csv"), index=False, encoding="utf-8")
    pd.DataFrame([ana_ozet]).to_csv(os.path.join(cikti_dizini, "tutma_ozet.csv"), index=False, encoding="utf-8")
    pd.DataFrame(sen_rows).to_csv(os.path.join(cikti_dizini, "tutma_sizma_senaryolari.csv"), index=False, encoding="utf-8")

    # Harita
    vmax = max(float(ana_cells["toplam_hacim_m3"].max()), 1.0)
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 6.8), dpi=200, sharex=True, sharey=True)
    ana_cells.plot(column="toplam_hacim_m3", cmap="YlGnBu", vmin=0, vmax=vmax, linewidth=0.5, edgecolor="#333333",
                   legend=True, legend_kwds={"label": "Toplam Akış (m³)", "shrink": 0.72}, ax=axes[0])
    axes[0].set_title("ÖNCE: Müdahale Öncesi Akış", fontsize=11, fontweight="bold")
    ana_cells.plot(column="toplam_sonra_m3", cmap="YlGnBu", vmin=0, vmax=vmax, linewidth=0.5, edgecolor="#333333",
                   legend=True, legend_kwds={"label": "Toplam Akış (m³)", "shrink": 0.72}, ax=axes[1])
    mud.boundary.plot(ax=axes[1], color="#d9381e", linewidth=1.8)
    axes[1].set_title(f"SONRA ({secili_sen} sızma, tutulan: {ana_ozet['toplam_tutulan_m3']:,.1f} m³)", fontsize=11, fontweight="bold")
    add_scale_and_north(axes[1], tuple(ana_cells.total_bounds))
    fig.text(0.01, 0.01, cfg.get("betik5_pafta_gorsel", {}).get("kaynak_notu", "BUCASU"), fontsize=7.5, color="#444444")
    plt.tight_layout(rect=[0, 0.03, 1, 0.96])
    fig.savefig(os.path.join(cikti_dizini, "tutma_kapasitesi.png"), dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "Betik 2 - tutma_kapasitesi.py",
        [
            f"3 bileşenli hacim: (a) yüzey biriktirme, (b) alt katman (çakıl 0,35 / kaset 0,95), (c) sızma ({b2.get('olay_suresi_saat', 24)} saat). Tüm parametreler tipik değerdir, sahada doğrulanmalıdır.",
            "Sızma senaryoları: " + " | ".join(f"{r['sizma_senaryo']} ({r['sizma_mm_saat']} mm/sa): {r['toplam_tutulan_m3']} m³ (alan içi %{r['tutulan_alan_ici_orani_yuzde']}, 48sa uyarı={r['bosalma_48sa_uyari_sayisi']})" for r in sen_rows),
            f"Tahmine dayalı --onceden_bosaltma={'AÇIK' if onceden else 'KAPALI'} (önceki doluluk=%{b2.get('onceki_doluluk_orani', 0.3)*100:.0f}). İki durum arasındaki tutma farkı = {fark_bosaltma:,.1f} m³.",
        ],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return ana_cells


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="3 Bileşenli Tutma Kapasitesi Hesap Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--akis-gpkg", default=None, help="Betik 1 çıktısı akis_hacmi.gpkg")
    p.add_argument("--akis-katman", default="akis_hacmi", help="akis_hacmi katman adı")
    p.add_argument("--mudahale", required=True, help="Kullanıcının girdiği müdahale poligon katmanı")
    p.add_argument("--mudahale-katman", default=None, help="Müdahale katman adı")
    p.add_argument("--nufus", default=None, help="Nüfus CSV yolu")
    p.add_argument("--yagis-mm", type=float, default=None, help="Yağış miktarı P (mm)")
    p.add_argument("--sizma-senaryosu", default="orta", choices=["dusuk", "orta", "yuksek"], help="Ana çıktı için sızma senaryosu")
    p.add_argument("--onceden_bosaltma", "--onceden-bosaltma", dest="onceden_bosaltma", action="store_true", help="Depolar olay başında boş kabul edilsin")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_tutma_kapasitesi(build_parser().parse_args())
