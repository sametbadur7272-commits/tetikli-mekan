# -*- coding: utf-8 -*-
"""Tema Kartı Göstergeleri: Elektrifikasyon (duyarlılıklı), Sıfır Atık, Yeşil Sanayi, Farkındalık."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def run_kart_gostergeleri(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    kcfg = cfg.get("kart_gostergeleri", {})
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)
    kart = str(args.kart).lower()
    secilenler = ["elektrifikasyon", "sifir_atik", "yesil_sanayi", "farkindalik"] if kart == "hepsi" else [kart]

    rows = []
    notlar = []
    vars_rows = []

    if "elektrifikasyon" in secilenler:
        ec = kcfg.get("elektrifikasyon", {})
        cati_path = resolve_path(base_dir, args.catilar or vy.get("binalar_gpkg", ""))
        cati_gdf = gpd.read_file(cati_path, layer=args.catilar_katman) if (args.catilar_katman and os.path.exists(cati_path)) else gpd.read_file(cati_path)
        cati_m2 = float(cati_gdf.geometry.area.sum())
        kap_oran = float(args.panel_kaplama if args.panel_kaplama is not None else ec.get("panel_kaplama_orani", 0.50))
        kwp_m2 = float(args.panel_verim if args.panel_verim is not None else ec.get("panel_verim_kwp_m2", 0.20))
        ur_def = float(ec.get("izmir_yillik_uretim_kwh_kwp", 1400.0))
        ur_low = float(ec.get("duyarlilik_dusuk_kwh_kwp", 1400.0))
        ur_high = float(ec.get("duyarlilik_yuksek_kwh_kwp", 1700.0))
        kurulu_kwp = cati_m2 * kap_oran * kwp_m2
        kaynak = str(ec.get("kaynak", "varsayım"))
        byuk = ec.get("batarya_yukleri_w", {})
        tot_w = float(byuk.get("sensor_w", 5.0)) + float(byuk.get("vana_w", 15.0)) + float(byuk.get("pompa_w", 250.0)) + float(byuk.get("led_aydinlatma_w", 60.0))
        rows.append({"kart": "elektrifikasyon", "gosterge": "Seçilen çatı alanı (m²)", "deger": round(cati_m2, 1), "kaynak": kaynak})
        rows.append({"kart": "elektrifikasyon", "gosterge": "Kurulu PV gücü (kWp)", "deger": round(kurulu_kwp, 1), "kaynak": f"kaplama={kap_oran}, verim={kwp_m2} kWp/m²"})
        rows.append({"kart": "elektrifikasyon", "gosterge": f"Yıllık üretim – Varsayılan {ur_def:.0f} kWh/kWp (kWh)", "deger": round(kurulu_kwp * ur_def, 1), "kaynak": kaynak})
        rows.append({"kart": "elektrifikasyon", "gosterge": f"Yıllık üretim – Duyarlılık {ur_low:.0f}–{ur_high:.0f} kWh/kWp (kWh)", "deger": f"{kurulu_kwp*ur_low:,.0f}–{kurulu_kwp*ur_high:,.0f}", "kaynak": kaynak})
        rows.append({"kart": "elektrifikasyon", "gosterge": "Batarya kesinti kritik yükü (W)", "deger": round(tot_w, 1), "kaynak": str(byuk.get("kaynak", "varsayım"))})
        vars_rows.extend([
            {"kart": "elektrifikasyon", "parametre": "Yıllık üretim (kWh/kWp)", "deger": ur_def, "kaynak": kaynak, "durum": "varsayım"},
            {"kart": "elektrifikasyon", "parametre": "Çatı kaplama oranı", "deger": kap_oran, "kaynak": "tipik değer, sahada doğrulanmalı", "durum": "varsayım"},
            {"kart": "elektrifikasyon", "parametre": "Batarya kesinti yükleri (W)", "deger": f"sensör={byuk.get('sensor_w',5)}, vana={byuk.get('vana_w',15)}, pompa={byuk.get('pompa_w',250)}, LED={byuk.get('led_aydinlatma_w',60)}", "kaynak": str(byuk.get("kaynak", "varsayım")), "durum": "varsayım"},
        ])
        notlar.append(f"Elektrifikasyon: çatı={cati_m2:,.1f} m², kurulu={kurulu_kwp:,.1f} kWp | {ur_def:.0f} kWh/kWp={kurulu_kwp*ur_def:,.0f} kWh (MEB 60 kWp≈80–100 bin kWh kontrolü); batarya yükü={tot_w:.0f} W (varsayım).")

    if "sifir_atik" in secilenler:
        sc = kcfg.get("sifir_atik", {})
        yol_path = resolve_path(base_dir, args.yollar or vy.get("yollar_gpkg", ""))
        akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
        yollar = gpd.read_file(yol_path, layer=args.yollar_katman) if args.yollar_katman else gpd.read_file(yol_path)
        cells = gpd.read_file(akis_gpkg, layer="akis_hacmi")
        if yollar.crs != cells.crs:
            yollar = yollar.to_crs(cells.crs)
        yol_ic = yollar[yollar.geometry.intersects(cells.geometry.union_all())]
        yol_m = float(yol_ic.geometry.intersection(cells.geometry.union_all()).length.sum())
        aralik = float(sc.get("mazgal_araligi_m", 40.0))
        mazgal_say = int(np.ceil(yol_m / max(aralik, 1.0)))
        cak_cells = cells[cells["toplam_hacim_m3"] >= cells["toplam_hacim_m3"].nlargest(min(6, len(cells))).min()]
        cak_yol = yollar[yollar.geometry.intersects(cak_cells.geometry.union_all())]
        kritik_yol_m = float(cak_yol.geometry.intersection(cak_cells.geometry.union_all()).length.sum())
        kritik_mazgal = int(np.ceil(kritik_yol_m / max(aralik, 1.0)))
        rows.append({"kart": "sifir_atik", "gosterge": "Akış koridoru yol uzunluğu / temizlik rotası (m)", "deger": round(yol_m, 1), "kaynak": "OSM yollar"})
        rows.append({"kart": "sifir_atik", "gosterge": "Tahmini mazgal sayısı", "deger": mazgal_say, "kaynak": f"mazgal aralığı={aralik} m (varsayım)"})
        rows.append({"kart": "sifir_atik", "gosterge": "Kritik mazgal (akış hattı ∩ çakışma hücresi)", "deger": kritik_mazgal, "kaynak": "akış hattı ∩ çakışma hücresi"})
        vars_rows.append({"kart": "sifir_atik", "parametre": "Mazgal aralığı (m)", "deger": aralik, "kaynak": "kentsel tipik değer", "durum": "varsayım"})
        notlar.append(f"Sıfır Atık: yol={yol_m:,.1f} m -> {mazgal_say} mazgal (kritik çakışma hücresi={kritik_mazgal}).")

    if "yesil_sanayi" in secilenler:
        yc = kcfg.get("yesil_sanayi", {})
        detay_csv = os.path.join(cikti, "tutma_mudahale_detay.csv")
        alt_m3 = float(pd.read_csv(detay_csv)["alt_katman_m3"].sum()) if os.path.exists(detay_csv) else 0.0
        yogunluk = float(yc.get("agrega_yogunluk_ton_m3", 1.65))
        mesafe_km = float(args.tasima_mesafesi_km if args.tasima_mesafesi_km is not None else yc.get("tasima_mesafesi_km", 10.0))
        maks_mesafe = float(yc.get("maks_kazanc_mesafesi_km", 14.0))
        co2_k = float(yc.get("co2_tasarruf_kg_ton", 12.0))

        kurtarilan_yikinti_ton = alt_m3 * yogunluk
        cikarilmayan_dogal_ton = alt_m3 * yogunluk
        co2_durum = "UYARI: kazanç belirsiz (>14 km)" if mesafe_km > maks_mesafe else f"tahmini kazanç (~{kurtarilan_yikinti_ton * co2_k:,.1f} kg CO2)"

        co2_aralik = str(yc.get("co2_azaltim_aralik_yuzde", "20-65"))
        rows.append({"kart": "yesil_sanayi", "gosterge": "Depolamadan kurtarılan yıkıntı (ton)", "deger": round(kurtarilan_yikinti_ton, 1), "kaynak": f"alt katman={alt_m3:.1f} m³ × {yogunluk} t/m³ (varsayım)"})
        rows.append({"kart": "yesil_sanayi", "gosterge": "Çıkarılmayan doğal agrega (ton)", "deger": round(cikarilmayan_dogal_ton, 1), "kaynak": "1:1 ikame varsayımı"})
        rows.append({"kart": "yesil_sanayi", "gosterge": f"İkincil CO2 (taşıma={mesafe_km:.1f} km)", "deger": f"{co2_durum} | aralık %{co2_aralik}", "kaynak": f"eşik={maks_mesafe:.0f} km (varsayım)"})
        vars_rows.extend([
            {"kart": "yesil_sanayi", "parametre": "Geri kazanılmış agrega yoğunluğu (t/m³)", "deger": yogunluk, "kaynak": "tipik agrega yoğunluğu", "durum": "varsayım"},
            {"kart": "yesil_sanayi", "parametre": "CO2 azaltım aralığı (%)", "deger": f"%{co2_aralik}", "kaynak": "literatür aralığı", "durum": "varsayım"},
        ])
        notlar.append(f"Yeşil Sanayi: kurtarılan yıkıntı={kurtarilan_yikinti_ton:,.1f} ton | çıkarılmayan doğal agrega={cikarilmayan_dogal_ton:,.1f} ton | CO2 azaltım aralığı=%{co2_aralik} (varsayım).")

    if "farkindalik" in secilenler:
        b4_cfg = cfg.get("betik4_uyari_kapsama", {})
        yas65_oran_cfg = float(b4_cfg.get("yas_65_arti_orani", 0.128))
        yas65_kaynak = str(b4_cfg.get("yas_65_arti_kaynak", "varsayım (İzmir %12,8, 2023, Kantik ve Ayhan 2025)"))
        vars_rows.append({"kart": "farkindalik", "parametre": "65+ nüfus oranı", "deger": f"%{yas65_oran_cfg*100:.1f}", "kaynak": yas65_kaynak, "durum": "varsayım"})
        uy_csv = os.path.join(cikti, "uyari_ozet.csv")
        if os.path.exists(uy_csv):
            udf = pd.read_csv(uy_csv)
            son = udf.iloc[-1]
            rows.append({"kart": "farkindalik", "gosterge": "Genel nüfus uyarı kapsaması (%)", "deger": float(son["genel_kapsama_yuzde"]), "kaynak": "uyari_ozet.csv"})
            rows.append({"kart": "farkindalik", "gosterge": "65+ nüfus uyarı kapsaması (%)", "deger": float(son["yas_65_arti_kapsama_yuzde"]), "kaynak": "uyari_ozet.csv"})
            notlar.append(f"Farkındalık: genel=%{son['genel_kapsama_yuzde']}, 65+=%{son['yas_65_arti_kapsama_yuzde']}.")

        if args.direkler:
            direk_path = resolve_path(base_dir, args.direkler)
            if not os.path.exists(direk_path):
                raise FileNotFoundError(f"HATA: Su izi direği katmanı bulunamadı: {direk_path}")
            b4 = cfg.get("betik4_uyari_kapsama", {})
            mesafe_m = float(args.direk_mesafe_m if args.direk_mesafe_m is not None else float(b4.get("bilgi_noktasi_sure_dk", 10.0)) * float(b4.get("yurume_hizi_m_dk", 70.0)))
            yas65_oran = float(b4.get("yas_65_arti_orani", 0.11))

            uy_gpkg = os.path.join(cikti, "uyari_kapsama.gpkg")
            if os.path.exists(uy_gpkg):
                cells_pop = gpd.read_file(uy_gpkg, layer="uyari_kapsama")
            else:
                akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(cikti, "akis_hacmi.gpkg"))
                cells_pop = gpd.read_file(akis_gpkg, layer="akis_hacmi")
                nuf_path = resolve_path(base_dir, args.nufus or vy.get("nufus_csv", ""))
                if nuf_path and os.path.exists(nuf_path) and "h3_id" in cells_pop.columns:
                    ndf = pd.read_csv(nuf_path)
                    if "nufus_tahmini" in ndf.columns:
                        cells_pop = cells_pop.merge(ndf[["h3_id", "nufus_tahmini"]], on="h3_id", how="left")
                if "nufus_tahmini" not in cells_pop.columns:
                    cells_pop["nufus_tahmini"] = 0.0
                cells_pop["nufus_65_arti"] = cells_pop["nufus_tahmini"].fillna(0.0).astype(float) * yas65_oran

            direkler = gpd.read_file(direk_path)
            if direkler.crs != cells_pop.crs:
                direkler = direkler.to_crs(cells_pop.crs)
            buf = direkler.geometry.buffer(mesafe_m).union_all()
            mask = cells_pop.geometry.intersects(buf)

            tot_pop = max(float(cells_pop["nufus_tahmini"].sum()), 1e-6)
            tot_65 = max(float(cells_pop["nufus_65_arti"].sum()), 1e-6)
            kap_pop = float(cells_pop.loc[mask, "nufus_tahmini"].sum())
            kap_65 = float(cells_pop.loc[mask, "nufus_65_arti"].sum())

            rows.append({"kart": "farkindalik", "gosterge": "Su izi direği sayısı", "deger": int(len(direkler)), "kaynak": os.path.basename(direk_path)})
            rows.append({"kart": "farkindalik", "gosterge": f"Direk kapsaması – genel nüfus ({mesafe_m:.0f} m)", "deger": f"{kap_pop:,.1f} (%{kap_pop/tot_pop*100:.1f})", "kaynak": f"yürüme={mesafe_m:.0f} m"})
            rows.append({"kart": "farkindalik", "gosterge": f"Direk kapsaması – 65+ nüfus ({mesafe_m:.0f} m)", "deger": f"{kap_65:,.1f} (%{kap_65/tot_65*100:.1f})", "kaynak": f"65+ oranı={yas65_oran} (varsayım)"})
            notlar.append(f"Su izi direkleri ({len(direkler)} nokta, {mesafe_m:.0f} m): genel={kap_pop:,.1f} (%{kap_pop/tot_pop*100:.1f}), 65+={kap_65:,.1f} (%{kap_65/tot_65*100:.1f}).")

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(cikti, f"kart_gostergeleri_{kart}.csv"), index=False, encoding="utf-8")

    vdf = pd.DataFrame(vars_rows)
    if len(vdf) > 0:
        vdf.to_csv(os.path.join(cikti, "kart_varsayimlari.csv"), index=False, encoding="utf-8")
        print("=== KART VARSAYIMLARI TABLOSU ===")
        print(vdf.to_string(index=False))

    fig, ax = plt.subplots(figsize=(10.5, max(3.5, 0.45 * len(df) + 1.5)), dpi=180)
    ax.axis("off")
    if len(df) > 0:
        tbl = ax.table(cellText=df.values, colLabels=["Kart", "Gösterge", "Değer", "Kaynak / Varsayım"], loc="center", cellLoc="left")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(8)
        tbl.scale(1, 1.4)
    ax.set_title(f"Tema Kartı Göstergeleri ({kart})", fontsize=12, fontweight="bold")
    plt.tight_layout()
    fig.savefig(os.path.join(cikti, f"kart_gostergeleri_{kart}.png"), dpi=180)
    plt.close(fig)

    log_varsayimlar("kart_gostergeleri.py", notlar or [f"Kart={kart}"], cikti, genel.get("varsayimlar_dosyasi", "varsayimlar.txt"))
    return df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Tema Kartı Göstergeleri Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--kart", default="hepsi", choices=["elektrifikasyon", "sifir_atik", "yesil_sanayi", "farkindalik", "hepsi"])
    p.add_argument("--catilar", default=None)
    p.add_argument("--catilar-katman", default="binalar")
    p.add_argument("--panel-kaplama", type=float, default=None)
    p.add_argument("--panel-verim", type=float, default=None)
    p.add_argument("--tasima-mesafesi-km", type=float, default=None)
    p.add_argument("--yollar", default=None)
    p.add_argument("--yollar-katman", default=None)
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--direkler", default=None, help="Su izi direği nokta katmanı (bilgi noktası)")
    p.add_argument("--direk-mesafe-m", type=float, default=None, help="Su izi direği yürüme mesafesi (m)")
    p.add_argument("--nufus", default=None, help="Nüfus CSV yolu")
    p.add_argument("--cevrimdisi", action="store_true", help="Tamamen yerel dosyalarla çalışır")
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_kart_gostergeleri(build_parser().parse_args())
