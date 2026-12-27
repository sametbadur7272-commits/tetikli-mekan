# -*- coding: utf-8 -*-
"""Betik 6: Tüm Çıktılardan Sunuma Girecek Özet Sayıları Tek Tabloda Toplar."""

from __future__ import annotations

import argparse
import os

import matplotlib.pyplot as plt
import pandas as pd

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def run_ozet_sayilar(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    genel = cfg.get("genel", {})

    cikti_dizini = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti_dizini, exist_ok=True)

    satirlar = []

    akis_csv = os.path.join(cikti_dizini, "akis_hacmi.csv")
    if os.path.exists(akis_csv):
        adf = pd.read_csv(akis_csv)
        satirlar.append({"gosterge": "Toplam yerel yüzey akış hacmi (m³)", "deger": round(float(adf["yerel_hacim_m3"].sum()), 1), "kaynak": "akis_hacmi.csv"})
        vrb_cikis = adf[(adf["mahalle"] == "Vali Rahmi Bey") & (adf["cikis_noktasi"] == 1)]["toplam_hacim_m3"].sum()
        satirlar.append({"gosterge": "VRB çıkışına ulaşan alan içi akış (m³)", "deger": round(float(vrb_cikis), 1), "kaynak": "akis_hacmi.csv"})

    tutma_ozet = os.path.join(cikti_dizini, "tutma_ozet.csv")
    if os.path.exists(tutma_ozet):
        tdf = pd.read_csv(tutma_ozet).iloc[0]
        for lbl, col in [
            ("Toplam tutulan hacim (m³)", "toplam_tutulan_m3"),
            ("Alan içi akışa göre tutma oranı (%)", "tutulan_alan_ici_orani_yuzde"),
            ("VRB havza toplamına göre tutma oranı (%)", "tutulan_vrb_havza_orani_yuzde"),
            ("Eşdeğer tutulan yağış (mm)", "esdeger_yagis_tutulan_mm"),
            ("VRB çıkışında azalma (%)", "vrb_azalma_yuzde"),
            ("Etkilenen tahmini nüfus (kişi)", "etkilenen_tahmini_nufus"),
        ]:
            if col in tdf.index:
                satirlar.append({"gosterge": lbl, "deger": float(tdf[col]), "kaynak": "tutma_ozet.csv"})

    sensor_csv = os.path.join(cikti_dizini, "sensor_yerlesimi.csv")
    if os.path.exists(sensor_csv):
        sdf = pd.read_csv(sensor_csv)
        satirlar.append({"gosterge": "Seçilen sensör sayısı", "deger": int(len(sdf)), "kaynak": "sensor_yerlesimi.csv"})

    uyari_ozet = os.path.join(cikti_dizini, "uyari_ozet.csv")
    if os.path.exists(uyari_ozet):
        udf = pd.read_csv(uyari_ozet)
        son = udf.iloc[-1]
        satirlar.append({"gosterge": "Genel nüfus uyarı kapsaması (%)", "deger": float(son["genel_kapsama_yuzde"]), "kaynak": "uyari_ozet.csv"})
        satirlar.append({"gosterge": "65+ nüfus uyarı kapsaması (%)", "deger": float(son["yas_65_arti_kapsama_yuzde"]), "kaynak": "uyari_ozet.csv"})

    ozet_df = pd.DataFrame(satirlar)
    csv_out = os.path.join(cikti_dizini, "ozet_sayilar.csv")
    png_out = os.path.join(cikti_dizini, "ozet_sayilar.png")
    ozet_df.to_csv(csv_out, index=False, encoding="utf-8")

    # Özet tablo PNG
    fig, ax = plt.subplots(figsize=(10, max(3.5, 0.45 * len(ozet_df) + 1.5)), dpi=200)
    ax.axis("off")
    if len(ozet_df) > 0:
        tbl = ax.table(cellText=ozet_df.values, colLabels=["Gösterge", "Değer", "Kaynak"], loc="center", cellLoc="left")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(9)
        tbl.scale(1, 1.4)
    ax.set_title("BUCASU – Final Sunumu Özet Sayılar Tablosu", fontsize=12, fontweight="bold", pad=12)
    plt.tight_layout()
    fig.savefig(png_out, dpi=200)
    plt.close(fig)

    log_varsayimlar(
        "Betik 6 - ozet_sayilar.py",
        [f"Toplam {len(ozet_df)} özet gösterge {os.path.basename(csv_out)} dosyasına toplandı."],
        cikti_dizini,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return ozet_df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Sunum Özet Sayılar Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml", help="Yapılandırma dosyası")
    p.add_argument("--cikti-dizini", default=None, help="Çıktı klasörü")
    return p


if __name__ == "__main__":
    run_ozet_sayilar(build_parser().parse_args())
