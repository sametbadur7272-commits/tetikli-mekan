# -*- coding: utf-8 -*-
"""Bütünleşme Tablosu: Müdahale Öğelerinin Kurumsal, Mekânsal ve Teknik Özeti."""

from __future__ import annotations

import argparse
import os

import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir

GEREKLI_SUTUNLAR = [
    "ad",
    "tur",
    "mekansal_islev",
    "doga_temelli_bilesen",
    "altyapi_bileseni",
    "sorumlu_kurum",
    "finansman_kaynagi",
]


def run_butunlesme(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    genel = cfg.get("genel", {})
    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    mud = gpd.read_file(resolve_path(base_dir, args.mudahale))
    detay_csv = os.path.join(cikti, "tutma_mudahale_detay.csv")
    detay_map = {}
    if os.path.exists(detay_csv):
        ddf = pd.read_csv(detay_csv)
        detay_map = dict(zip(ddf["ad"].astype(str), ddf["toplam_kapasite_m3"]))

    rows = []
    eksik_uyarilar = []
    for idx, r in mud.iterrows():
        rec = {}
        eksikler = []
        for col in GEREKLI_SUTUNLAR:
            val = r.get(col, None)
            sval = str(val).strip() if pd.notna(val) and str(val).strip() != "" else ""
            if not sval:
                eksikler.append(col)
                sval = "[EKSİK]"
            rec[col] = sval
        ad_key = rec["ad"] if rec["ad"] != "[EKSİK]" else f"Oge_{idx+1}"
        rec["tutulan_m3"] = round(float(detay_map.get(ad_key, 0.0)), 1)
        rec["eksik_alan_uyarisi"] = f"UYARI: Eksik alanlar: {', '.join(eksikler)}" if eksikler else "Tam"
        if eksikler:
            eksik_uyarilar.append(f"{ad_key}: {', '.join(eksikler)}")
        rows.append(rec)

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(cikti, "butunlesme_tablosu.csv"), index=False, encoding="utf-8")

    # A4 PDF tablo
    fig, ax = plt.subplots(figsize=(11.69, 8.27), dpi=160)
    ax.axis("off")
    ax.set_title("BUCASU – Müdahale Bütünleşme Tablosu", fontsize=13, fontweight="bold", pad=12)
    cols_show = ["ad", "tur", "mekansal_islev", "doga_temelli_bilesen", "altyapi_bileseni", "sorumlu_kurum", "finansman_kaynagi", "tutulan_m3"]
    if len(df) > 0:
        tbl = ax.table(cellText=df[cols_show].values, colLabels=["Ad", "Tür", "Mekânsal İşlev", "Doğa Temelli", "Altyapı", "Sorumlu Kurum", "Finansman", "Tutulan (m³)"], loc="upper center", cellLoc="left")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(7.5)
        tbl.scale(1, 1.45)
    plt.tight_layout()
    fig.savefig(os.path.join(cikti, "butunlesme_tablosu.pdf"))
    plt.close(fig)

    notlar = [f"Toplam {len(df)} müdahale öğesi için bütünleşme tablosu üretildi."]
    if eksik_uyarilar:
        notlar.append(f"UYARI: Boş alan içeren öğeler: {'; '.join(eksik_uyarilar)}")
    log_varsayimlar("butunlesme_tablosu.py", notlar, cikti, genel.get("varsayimlar_dosyasi", "varsayimlar.txt"))
    return df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Bütünleşme Tablosu Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--mudahale", required=True, help="Kullanıcının girdiği müdahale katmanı")
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_butunlesme(build_parser().parse_args())
