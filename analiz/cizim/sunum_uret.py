# -*- coding: utf-8 -*-
"""Genel 16:9 Sunum Üretici (cizim/sunum_uret.py).

sunum.yaml dosyasındaki slayt sırası, kırpım ve tek satır başlıklardan
16:9 çok sayfalı PDF sunum üretir.
"""

from __future__ import annotations

import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_pdf import PdfPages
import matplotlib.image as mpimg
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ortak import load_config, resolve_path
from pafta_grafikleri_uret import _load_fonts


def run_sunum_uret(args: argparse.Namespace) -> str:
    _load_fonts(ROOT)
    _ = load_config(resolve_path(ROOT, args.stil))
    spec = load_config(resolve_path(ROOT, args.yaml))
    os.makedirs(os.path.dirname(os.path.abspath(args.cikti)), exist_ok=True)

    out_base = os.path.abspath(args.cikti)
    pdf_path = f"{out_base}.pdf"
    slaytlar = spec.get("slaytlar", [])

    with PdfPages(pdf_path) as pdf:
        for i, sl in enumerate(slaytlar):
            fig = plt.figure(figsize=(13.333, 7.5))  # 16:9
            fig.text(0.04, 0.93, str(sl.get("baslik", f"Slayt {i + 1}")), fontsize=22, fontweight="bold", color="#111111")
            gp = resolve_path(ROOT, sl.get("gorsel", ""))
            if gp and os.path.exists(gp):
                img = mpimg.imread(gp)
                kirp = sl.get("kirp", None)
                if kirp and len(kirp) == 4:
                    h, w = img.shape[:2]
                    x0, y0, x1, y1 = [float(v) for v in kirp]
                    img = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
                ax = fig.add_axes([0.04, 0.06, 0.92, 0.82])
                ax.imshow(img)
                ax.axis("off")
            pdf.savefig(fig)
            if i == 0:
                fig.savefig(f"{out_base}_slayt1.png", dpi=150)
            plt.close(fig)

    print(f"SUNUM_OK: {pdf_path} ({len(slaytlar)} slayt)")
    return pdf_path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Genel 16:9 Sunum Üretici")
    p.add_argument("--yaml", required=True)
    p.add_argument("--stil", default="cizim/stil.yaml")
    p.add_argument("--cikti", required=True)
    p.add_argument("--cevrimdisi", action="store_true")
    return p


if __name__ == "__main__":
    run_sunum_uret(build_parser().parse_args())
