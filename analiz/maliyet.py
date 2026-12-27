# -*- coding: utf-8 -*-
"""Müdahale Maliyet Hesabı (Birim Maliyetler config.yaml'dan, Kaynak Alanı Zorunlu)."""

from __future__ import annotations

import argparse
import os

import matplotlib.pyplot as plt
import pandas as pd

from ortak import load_config, log_varsayimlar, resolve_path

# Font ortak.py üzerinden fontlar/ klasöründen yüklenir


def run_maliyet(args: argparse.Namespace) -> pd.DataFrame:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(resolve_path(base_dir, args.config))
    mcfg = cfg.get("maliyet", {})
    genel = cfg.get("genel", {})

    cikti = resolve_path(base_dir, args.cikti_dizini or genel.get("cikti_dizini", "cikti"))
    os.makedirs(cikti, exist_ok=True)

    detay_csv = os.path.join(cikti, "tutma_mudahale_detay.csv")
    if not os.path.exists(detay_csv):
        raise FileNotFoundError(f"HATA: tutma_mudahale_detay.csv bulunamadı: {detay_csv}")

    ddf = pd.read_csv(detay_csv)
    birim_tab = mcfg.get("birim_maliyetler", {})
    para = str(mcfg.get("para_birimi", "TL"))

    rows = []
    for _, r in ddf.iterrows():
        tur = str(r["tur"]).lower()
        m_info = birim_tab.get(tur, {})
        kaynak = str(m_info.get("kaynak", "") or "").strip()
        if not kaynak:
            raise ValueError(f"HATA: '{tur}' türü için maliyet kaynağını (kaynak: ...) belirtmek zorunludur.")

        birim = str(m_info.get("birim", "TL/m2"))
        deger = m_info.get("deger", None)
        tutulan_m3 = float(r["toplam_kapasite_m3"])
        alan_m2 = float(r["alan_m2"])

        if deger is None:
            maliyet = None
            m3_maliyet = None
        else:
            dval = float(deger)
            if birim.endswith("/m3"):
                maliyet = round((float(r["yuzey_m3"]) + float(r["alt_katman_m3"])) * dval, 2)
            else:
                maliyet = round(alan_m2 * dval, 2)
            m3_maliyet = round(maliyet / tutulan_m3, 2) if tutulan_m3 > 0 else None

        rows.append({
            "ad": r["ad"],
            "tur": tur,
            "alan_m2": alan_m2,
            "tutulan_m3": tutulan_m3,
            "birim": birim,
            "birim_maliyet": deger if deger is not None else "[GİRİLECEK]",
            f"toplam_maliyet_{para}": maliyet if maliyet is not None else "[GİRİLECEK]",
            f"m3_basina_maliyet_{para}": m3_maliyet if m3_maliyet is not None else "[GİRİLECEK]",
            "kaynak": kaynak,
        })

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(cikti, "maliyet.csv"), index=False, encoding="utf-8")

    valid_costs = [r[f"toplam_maliyet_{para}"] for r in rows if isinstance(r[f"toplam_maliyet_{para}"], (int, float))]
    tot_cost = sum(valid_costs) if len(valid_costs) == len(rows) and len(rows) > 0 else None
    tot_m3 = float(ddf["toplam_kapasite_m3"].sum())
    ozet = {
        "toplam_tutulan_m3": round(tot_m3, 1),
        f"toplam_maliyet_{para}": round(tot_cost, 2) if tot_cost is not None else "[BİRİM FİYAT GİRİLECEK]",
        f"ortalama_m3_maliyet_{para}": round(tot_cost / tot_m3, 2) if (tot_cost is not None and tot_m3 > 0) else "[BİRİM FİYAT GİRİLECEK]",
    }
    pd.DataFrame([ozet]).to_csv(os.path.join(cikti, "maliyet_ozet.csv"), index=False, encoding="utf-8")

    fig, ax = plt.subplots(figsize=(10.5, max(3.5, 0.5 * len(df) + 1.5)), dpi=180)
    ax.axis("off")
    cols_p = ["ad", "tur", "tutulan_m3", "birim_maliyet", f"toplam_maliyet_{para}", "kaynak"]
    tbl = ax.table(cellText=df[cols_p].values, colLabels=["Ad", "Tür", "Tutulan (m³)", "Birim Fiyat", f"Toplam ({para})", "Kaynak"], loc="center", cellLoc="left")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8)
    tbl.scale(1, 1.4)
    ax.set_title("BUCASU – Müdahale Maliyet Özeti", fontsize=12, fontweight="bold")
    plt.tight_layout()
    fig.savefig(os.path.join(cikti, "maliyet.png"), dpi=180)
    plt.close(fig)

    log_varsayimlar(
        "maliyet.py",
        [f"Birim maliyetler config.yaml'dan okundu (kaynak alanı zorunlu). Toplam tutulan = {tot_m3:,.1f} m³ | Toplam maliyet = {ozet[f'toplam_maliyet_{para}']}."],
        cikti,
        genel.get("varsayimlar_dosyasi", "varsayimlar.txt"),
    )
    return df


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Müdahale Maliyet Hesap Aracı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_maliyet(build_parser().parse_args())
