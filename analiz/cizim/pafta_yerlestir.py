# -*- coding: utf-8 -*-
"""Mimari A1 Pafta Yerleştirme Aracı (cizim/pafta_yerlestir.py).

KentFest 2026 01_Pafta_Bos_v2.ai (3 sayfalık A1 yatay şablon: Pafta 1/2, Pafta 2/2, SUNUM)
veya boş A1 tuval üzerine yerleşim yapar; ana çizim >= %50, boşluk <= %10 kontrolü,
bölüm başlıkları >= 28 pt, yazar/meta verisi temizlenmiş vektör PDF çıktısı üretir.
"""

from __future__ import annotations

import argparse
import io
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import pypdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ortak import load_config, resolve_path
from pafta_grafikleri_uret import _load_fonts

MM_TO_IN = 1.0 / 25.4
PT_TO_MM = 25.4 / 72.0
PW_PT, PH_PT = 2383.937, 1683.78
PW_MM, PH_MM = 841.0, 594.0

# 01_Pafta_Bos_v2.ai iç çizim alanı (L5 çerçevesi: 28.35, 102.05, 2327.24, 1457.00 pt)
INNER_X_MM = 28.35 * PT_TO_MM      # 10.0 mm
INNER_Y_MM = 102.05 * PT_TO_MM     # 36.0 mm
INNER_W_MM = 2327.24 * PT_TO_MM    # 821.0 mm
INNER_H_MM = 1457.00 * PT_TO_MM    # 514.0 mm


def _make_header_overlay_pdf(
    pafta_adi: str,
    pafta_no: str,
    olcek: str,
    rumuz: str = "BUCASU",
    kart_ana: str = "Her Alanda Farkındalık",
    kart_alt: str = "+ Dirençli Şehirler ve Binalar · Elektrifikasyon",
    kent_mah: str = "İzmir / Buca / Vali Rahmi Bey + Yaylacık",
    alan_ha: str = "118,75 ha",
    risk: str = "Ani sağanak kaynaklı kentsel sel",
) -> bytes:
    """Şablonun başlık ve alt bant alanlarını dolduran şeffaf vektör PDF üretir."""
    fig = plt.figure(figsize=(PW_PT / 72.0, PH_PT / 72.0))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, PW_PT)
    ax.set_ylim(0, PH_PT)
    ax.axis("off")
    fig.patch.set_alpha(0.0)
    ax.patch.set_alpha(0.0)

    bg_sage = (0.9529, 0.9686, 0.9490)
    dark_grn = "#1e3a26"
    mid_grn = "#277734"

    # Yer tutucu metinleri kapat ('PAFTA ADI' ve 'PAFTA 1/1')
    ax.add_patch(Rectangle((1230, 1582), 570, 34, facecolor=bg_sage, edgecolor="none", zorder=2))
    ax.add_patch(Rectangle((1810, 1582), 95, 34, facecolor=bg_sage, edgecolor="none", zorder=2))

    # ÇEKİLEN COP31 KARTI kutusu (817..1201, 1585.58..1625.78)
    ax.text(826, 1611.5, kart_ana, fontsize=13.5, fontweight="bold", color=dark_grn, va="center", ha="left", zorder=5)
    ax.text(826, 1595.0, kart_alt, fontsize=9.2, color=mid_grn, va="center", ha="left", zorder=5)

    # PAFTA ADI & PAFTA NO
    adi_fs = 19.0 if len(pafta_adi) > 38 else 22.0
    ax.text(1235.9, 1596.0, pafta_adi, fontsize=adi_fs, fontweight="bold", color=dark_grn, va="center", ha="left", zorder=5)
    ax.text(1860.0, 1596.0, pafta_no, fontsize=13.5, fontweight="bold", color=mid_grn, va="center", ha="center", zorder=5)

    # RUMUZ kutuları (6 adet: 1994.17, 2051.71, ..., +57.542 pt)
    box_xs = [1994.17, 2051.71, 2109.25, 2166.80, 2224.34, 2281.88]
    for ch, bx in zip(rumuz[:6].ljust(6), box_xs):
        ax.text(bx + 25.51, 1612.91, ch, fontsize=26.0, fontweight="bold", color=dark_grn, va="center", ha="center", zorder=5)

    # Alt bant değerleri (çizgiler y=42.53 pt)
    ax.text(45.36, 48.0, kent_mah, fontsize=11.0, fontweight="bold", color=dark_grn, va="bottom", ha="left", zorder=5)
    ax.text(470.55, 48.0, alan_ha, fontsize=11.0, fontweight="bold", color=dark_grn, va="bottom", ha="left", zorder=5)
    ax.text(668.98, 48.0, risk, fontsize=11.0, fontweight="bold", color=dark_grn, va="bottom", ha="left", zorder=5)
    ax.text(1009.13, 48.0, olcek, fontsize=11.0, fontweight="bold", color=dark_grn, va="bottom", ha="left", zorder=5)

    buf = io.BytesIO()
    fig.savefig(buf, format="pdf", transparent=True)
    plt.close(fig)
    return buf.getvalue()


def build_3page_sablon(ai_path: str, out_pdf_path: str) -> str:
    """01_Pafta_Bos_v2.ai dosyasından 3 sayfalık doldurulmuş BUCASU A1 şablonu üretir."""
    _load_fonts(ROOT)
    pages_spec = [
        ("SU NEREDEN GELİR, HERKES NASIL HABERDAR OLUR", "PAFTA 1/2", "1/5000"),
        ("LİSE: MAHALLENİN SU, ENERJİ VE HABER MERKEZİ", "PAFTA 2/2", "1/750 · kesit 1/100"),
        ("SUNUM PAFTASI: TETİKLİ MEKÂN", "SUNUM", "Ölçeksiz"),
    ]
    writer = pypdf.PdfWriter()
    for p_adi, p_no, olc in pages_spec:
        base_reader = pypdf.PdfReader(ai_path)
        pg = writer.add_page(base_reader.pages[0])
        ov_bytes = _make_header_overlay_pdf(p_adi, p_no, olc)
        ov_reader = pypdf.PdfReader(io.BytesIO(ov_bytes))
        pg.merge_page(ov_reader.pages[0])
    writer.add_metadata({"/Author": "", "/Creator": "", "/Producer": "", "/Title": "BUCASU"})
    os.makedirs(os.path.dirname(os.path.abspath(out_pdf_path)), exist_ok=True)
    with open(out_pdf_path, "wb") as f:
        writer.write(f)
    print(f"SABLON_3SAYFA_OK: {out_pdf_path}")
    return out_pdf_path


def run_pafta_yerlestir(args: argparse.Namespace) -> str:
    _load_fonts(ROOT)
    _ = load_config(resolve_path(ROOT, args.stil))
    spec = load_config(resolve_path(ROOT, args.yaml)) if args.yaml else {}
    os.makedirs(os.path.dirname(os.path.abspath(args.cikti)), exist_ok=True)

    sablon_path = resolve_path(ROOT, args.sablon) if getattr(args, "sablon", None) else None
    use_sablon = bool(sablon_path and os.path.exists(sablon_path))

    pw, ph = PW_MM, PH_MM
    if use_sablon:
        ix, iy, usable_w, usable_h = INNER_X_MM, INNER_Y_MM, INNER_W_MM, INNER_H_MM
    else:
        ix, iy, usable_w, usable_h = 12.0, 37.0, pw - 24.0, ph - 49.0
    usable_area = usable_w * usable_h
    col_w = usable_w / 12.0

    fig = plt.figure(figsize=(pw * MM_TO_IN, ph * MM_TO_IN))
    ax_bg = fig.add_axes([0, 0, 1, 1])
    ax_bg.set_xlim(0, pw)
    ax_bg.set_ylim(0, ph)
    ax_bg.axis("off")
    if use_sablon:
        fig.patch.set_alpha(0.0)
        ax_bg.patch.set_alpha(0.0)
    else:
        ax_bg.add_patch(Rectangle((ix, iy), usable_w, usable_h, fill=False, edgecolor="#111111", lw=1.2, gid="cerceve"))
        ax_bg.add_patch(Rectangle((12, 12), usable_w, 25, fill=False, edgecolor="#111111", lw=1.0, gid="baslik_bandi"))
        pafta_no = str(spec.get("pafta_no", "1/2"))
        ax_bg.text(18, 27, f"KentFest 2026 Şehircilik Ideathonu | Rumuz: BUCASU | Pafta {pafta_no}", fontsize=18, fontweight="bold", va="center", gid="baslik_bandi")
        ax_bg.text(pw - 18, 27, str(spec.get("tarih", "10 Aralık 2026")), fontsize=18, fontweight="bold", va="center", ha="right", gid="baslik_bandi")
        ax_bg.text(18, 17, str(spec.get("kaynak_satiri", "")), fontsize=12, va="center", color="#333333", gid="baslik_bandi")

    gorseller = list(spec.get("gorseller", []))
    if not gorseller and args.gorseller:
        gpaths = [p for p in args.gorseller if os.path.exists(resolve_path(ROOT, p))]
        if gpaths:
            gorseller.append({"yol": gpaths[0], "baslik": "Ana Çizim", "ana_cizim": True, "sutun_bas": 1, "sutun_bit": 7, "y_mm": iy + 5.0, "h_mm": usable_h - 18.0})
            others = gpaths[1:]
            if others:
                slot_h = (usable_h - 18.0) / len(others)
                for idx_o, op in enumerate(others):
                    gorseller.append({"yol": op, "baslik": f"Bölüm {idx_o + 2}", "sutun_bas": 8, "sutun_bit": 12, "y_mm": iy + 5.0 + (len(others) - 1 - idx_o) * slot_h, "h_mm": slot_h - 14.0})

    covered_area = 0.0
    max_img_area = 0.0

    for g in gorseller:
        gp = resolve_path(ROOT, g.get("yol", ""))
        if not os.path.exists(gp):
            print(f"[UYARI] Görsel bulunamadı: {gp}")
            continue
        if "sutun_bas" in g and "sutun_bit" in g:
            s0, s1 = int(g["sutun_bas"]), int(g["sutun_bit"])
            x = ix + (s0 - 1) * col_w + 2.0
            w = (s1 - s0 + 1) * col_w - 6.0
        else:
            x = float(g.get("x_mm", ix + 8.0))
            w = float(g.get("w_mm", 200))
        y = float(g.get("y_mm", iy + 8.0))
        h = float(g.get("h_mm", 150))
        area = w * h
        covered_area += area
        if g.get("ana_cizim", False) or area > max_img_area:
            max_img_area = area

        ax_i = fig.add_axes([x / pw, y / ph, w / pw, h / ph])
        ax_i.imshow(mpimg.imread(gp))
        ax_i.axis("off")
        if g.get("baslik"):
            ax_i.set_title(str(g["baslik"]), fontsize=28, fontweight="bold", loc="left", pad=6)

    for m in spec.get("metinler", []):
        b_pt = float(m.get("baslik_pt", 48))
        m_pt = float(m.get("metin_pt", 18))
        if m.get("baslik") and b_pt < 28.0:
            print(f"[UYARI] Bölüm başlığı 28 pt altında ({b_pt} pt): {m.get('baslik', '')}")
        if m_pt < 18.0:
            print(f"[UYARI] Metin boyutu 18 pt altında ({m_pt} pt): {m.get('baslik', '')}")
        mx = ix + (int(m["sutun_bas"]) - 1) * col_w + 4.0 if "sutun_bas" in m else float(m.get("x_mm", ix + 12.0))
        my = float(m.get("y_mm", iy + usable_h - 10.0))
        mw = float(m.get("w_mm", 220))
        mh = float(m.get("h_mm", 65))
        covered_area += mw * mh
        if m.get("baslik"):
            ax_bg.text(mx, my, str(m["baslik"]), fontsize=b_pt, fontweight="bold", va="top", gid="metinler")
        if m.get("metin"):
            ax_bg.text(mx, my - 22, str(m["metin"]), fontsize=m_pt, va="top", linespacing=1.4, gid="metinler")

    if gorseller or spec.get("metinler"):
        ana_oran = (max_img_area / usable_area) * 100.0
        bos_oran = max(0.0, 100.0 - (covered_area / usable_area) * 100.0)
        if ana_oran < 50.0:
            print(f"[UYARI] Ana çizim A1 alanının %50'sinin altında (%{ana_oran:.1f}).")
        if bos_oran > 10.0:
            print(f"[UYARI] Kullanılmayan boşluk %10'u aşıyor (%{bos_oran:.1f}).")
        print(f"PAFTA_DOLULUK: Ana çizim=%{ana_oran:.1f} | Boşluk=%{bos_oran:.1f}")

    out_base = os.path.abspath(args.cikti)
    if use_sablon:
        buf = io.BytesIO()
        fig.savefig(buf, format="pdf", transparent=True)
        fig.savefig(f"{out_base}.svg")
        plt.close(fig)
        sr = pypdf.PdfReader(sablon_path)
        s_idx = max(0, min(int(getattr(args, "sayfa", 1)) - 1, len(sr.pages) - 1))
        wr = pypdf.PdfWriter()
        base_pg = wr.add_page(sr.pages[s_idx])
        ov_pg = pypdf.PdfReader(io.BytesIO(buf.getvalue())).pages[0]
        base_pg.merge_page(ov_pg)
        wr.add_metadata({"/Author": "", "/Creator": "", "/Producer": "", "/Title": "BUCASU"})
        with open(f"{out_base}.pdf", "wb") as f:
            wr.write(f)
    else:
        fig.savefig(f"{out_base}.pdf")
        fig.savefig(f"{out_base}.svg")
        fig.savefig(f"{out_base}.png", dpi=150)
        plt.close(fig)
    print(f"PAFTA_YERLESTIR_OK: {out_base}.pdf")
    return f"{out_base}.pdf"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Mimari A1 Pafta Yerleştirme Aracı")
    p.add_argument("--yaml", default=None)
    p.add_argument("--gorseller", nargs="*", default=None)
    p.add_argument("--stil", default="cizim/stil.yaml")
    p.add_argument("--sablon", default="teslim_sablonlari/BUCASU_Pafta_Sablon_3sayfa.pdf")
    p.add_argument("--sayfa", type=int, default=1)
    p.add_argument("--sablon_uret", action="store_true", help="01_Pafta_Bos_v2.ai dosyasından 3 sayfalık şablon üret")
    p.add_argument("--cikti", required=True)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    ns = build_parser().parse_args()
    if ns.sablon_uret:
        build_3page_sablon(resolve_path(ROOT, "teslim_sablonlari/01_Pafta_Bos_v2.ai"), resolve_path(ROOT, ns.cikti))
    else:
        run_pafta_yerlestir(ns)
