# -*- coding: utf-8 -*-
"""Betik 9: Altlıklar, Boş Paftalar ve Çizim Kitaplığı Üretici (BUCASU).

Yalnızca mevcut durum ve analiz altlıkları üretir; hiçbir tasarım öğesi içermez.
"""

from __future__ import annotations

import argparse
import os
import re
import zipfile
from typing import Dict, List, Optional, Tuple

import ezdxf
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, Rectangle
import numpy as np
import pandas as pd
import rasterio
from shapely.geometry import LineString, MultiPolygon, Point, Polygon

from ortak import load_config, resolve_path

TURKISH_MAP = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
MM_TO_IN = 1.0 / 25.4


def _load_fonts(base_dir: str) -> str:
    fdir = os.path.join(base_dir, "fontlar")
    loaded = False
    if os.path.isdir(fdir):
        for fn in ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf", "NotoSansDisplay.ttf", "NotoSansMath-Regular.ttf"):
            fp = os.path.join(fdir, fn)
            if os.path.exists(fp):
                try:
                    font_manager.fontManager.addfont(fp)
                    loaded = True
                except Exception:
                    pass
    family = "Noto Sans" if loaded else "DejaVu Sans"
    plt.rcParams["font.family"] = family
    plt.rcParams["svg.fonttype"] = "path"
    plt.rcParams["pdf.fonttype"] = 42
    return family


def _slug(text: str, max_len: int = 48) -> str:
    s = str(text).translate(TURKISH_MAP).lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s[:max_len].strip("_") or "alan"


def _fmt_tr(val: float, dec: int = 1) -> str:
    s = f"{val:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _parse_hstore(raw: object, key: str) -> str:
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return ""
    m = re.search(rf'"{re.escape(key)}"\s*=>\s*"([^"]+)"', str(raw))
    return m.group(1).strip() if m else ""


def _add_dxf_geom(msp, geom, layer: str) -> None:
    if geom is None or geom.is_empty:
        return
    if geom.geom_type == "Polygon":
        pts = list(geom.exterior.coords)
        if len(pts) >= 2:
            msp.add_lwpolyline([(x, y) for x, y in pts], close=True, dxfattribs={"layer": layer})
        for interior in geom.interiors:
            ipts = list(interior.coords)
            if len(ipts) >= 2:
                msp.add_lwpolyline([(x, y) for x, y in ipts], close=True, dxfattribs={"layer": layer})
    elif geom.geom_type == "LineString":
        pts = list(geom.coords)
        if len(pts) >= 2:
            msp.add_lwpolyline([(x, y) for x, y in pts], close=False, dxfattribs={"layer": layer})
    elif geom.geom_type == "Point":
        msp.add_point((geom.x, geom.y), dxfattribs={"layer": layer})
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            _add_dxf_geom(msp, g, layer)


def _export_dxf(path: str, layers_geoms: Dict[str, List]) -> None:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    color_idx = 1
    for lyr_name, geoms in layers_geoms.items():
        if lyr_name not in doc.layers:
            doc.layers.add(lyr_name, color=color_idx)
            color_idx = (color_idx % 7) + 1
        for g in geoms:
            _add_dxf_geom(msp, g, lyr_name)
    doc.saveas(path)


def _draw_north_arrow(ax, x_frac: float = 0.96, y_frac: float = 0.93) -> None:
    ax.annotate(
        "K",
        xy=(x_frac, y_frac + 0.04),
        xytext=(x_frac, y_frac - 0.02),
        xycoords="axes fraction",
        ha="center",
        va="center",
        fontsize=9,
        fontweight="bold",
        arrowprops=dict(arrowstyle="-|>", lw=1.4, color="#111111"),
        zorder=30,
    )


def _draw_scale_bar(ax, bar_m: float, label: str, x_frac: float = 0.03, y_frac: float = 0.04) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    sx = x0 + (x1 - x0) * x_frac
    sy = y0 + (y1 - y0) * y_frac
    h = (y1 - y0) * 0.008
    ax.add_patch(Rectangle((sx, sy), bar_m / 2.0, h, facecolor="#111111", edgecolor="#111111", lw=0.6, zorder=30))
    ax.add_patch(Rectangle((sx + bar_m / 2.0, sy), bar_m / 2.0, h, facecolor="#ffffff", edgecolor="#111111", lw=0.6, zorder=30))
    ax.text(sx, sy + h * 1.6, "0", fontsize=7, ha="center", va="bottom", zorder=30)
    ax.text(sx + bar_m / 2.0, sy + h * 1.6, f"{int(bar_m / 2)} m", fontsize=7, ha="center", va="bottom", zorder=30)
    ax.text(sx + bar_m, sy + h * 1.6, label, fontsize=7, ha="center", va="bottom", zorder=30)


def _road_width_px(hw: object) -> float:
    s = str(hw or "").lower()
    if s in ("primary", "trunk", "motorway"):
        return 2.2
    if s in ("secondary",):
        return 1.7
    if s in ("tertiary",):
        return 1.3
    if s in ("residential", "living_street", "unclassified"):
        return 0.9
    return 0.5


def _write_qgz(qgz_path: str, layers_meta: List[Tuple[str, str, str, bool]]) -> None:
    """Kapatılabilir katmanlı QGIS (.qgz) proje dosyası üretir."""
    ml_xml = []
    tree_xml = []
    for idx, (lid, name, src_rel, visible) in enumerate(layers_meta):
        chk = "Qt::Checked" if visible else "Qt::Unchecked"
        tree_xml.append(
            f'<layer-tree-layer id="{lid}" name="{name}" checked="{chk}" source="{src_rel}" providerKey="ogr"/>'
        )
        ml_xml.append(
            f'<maplayer type="vector" styleCategories="AllStyleCategories">'
            f'<id>{lid}</id><layername>{name}</layername>'
            f'<datasource>{src_rel}</datasource><provider>ogr</provider>'
            f'</maplayer>'
        )
    qgs = (
        '<!DOCTYPE qgis PUBLIC "http://mrcc.com/qgis.dtd" "SYSTEM">\n'
        '<qgis projectname="BUCASU Mahalle Altligi" version="3.28.0">\n'
        '  <projectCrs><spatialrefsys><authid>EPSG:5253</authid></spatialrefsys></projectCrs>\n'
        '  <layer-tree-group>\n'
        + "\n    ".join(tree_xml)
        + "\n  </layer-tree-group>\n  <projectlayers>\n    "
        + "\n    ".join(ml_xml)
        + "\n  </projectlayers>\n</qgis>\n"
    )
    with zipfile.ZipFile(qgz_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mahalle.qgs", qgs.encode("utf-8"))


def _write_qpt(qpt_path: str, title_left: str, title_right: str) -> None:
    """QGIS A1 yatay (841x594 mm) boş düzen şablonu (.qpt)."""
    qpt = f'''<Layout name="BUCASU_A1_Yatay" worldFileMap="" units="mm">
  <PageCollection>
    <LayoutItem type="65638" positionOnPage="0,0,mm" size="841,594,mm" frame="false" background="true"/>
  </PageCollection>
  <LayoutItem type="65643" positionOnPage="12,12,mm" size="817,545,mm" frame="true" background="false"/>
  <LayoutItem type="65641" positionOnPage="12,562,mm" size="580,20,mm" labelText="{title_left}" halign="1" valign="128"/>
  <LayoutItem type="65641" positionOnPage="600,562,mm" size="229,20,mm" labelText="{title_right}" halign="2" valign="128"/>
</Layout>
'''
    with open(qpt_path, "w", encoding="utf-8") as f:
        f.write(qpt)


def _compute_d8(dem_arr: np.ndarray, dem_tf) -> Tuple[np.ndarray, np.ndarray]:
    rows_d, cols_d = dem_arr.shape
    d8_r = np.full((rows_d, cols_d), -1, dtype=np.int32)
    d8_c = np.full((rows_d, cols_d), -1, dtype=np.int32)
    max_slp = np.zeros((rows_d, cols_d), dtype=float)
    px = abs(dem_tf.a)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            dist = px * (1.41421356 if (dr != 0 and dc != 0) else 1.0)
            r0, r1 = max(0, -dr), min(rows_d, rows_d - dr)
            c0, c1 = max(0, -dc), min(cols_d, cols_d - dc)
            dz = dem_arr[r0:r1, c0:c1] - dem_arr[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
            slp = dz / dist
            better = np.isfinite(slp) & (slp > max_slp[r0:r1, c0:c1])
            rr, cc = np.where(better)
            d8_r[r0 + rr, c0 + cc] = r0 + rr + dr
            d8_c[r0 + rr, c0 + cc] = c0 + cc + dc
            max_slp[r0 + rr, c0 + cc] = slp[rr, cc]
    return d8_r, d8_c


def _draw_mahalle_sheet(
    out_base: str,
    paper_mm: Tuple[float, float],
    scale: int,
    data: Dict[str, object],
    preview_dir: Optional[str] = None,
) -> None:
    pw, ph = paper_mm
    fig = plt.figure(figsize=(pw * MM_TO_IN, ph * MM_TO_IN))
    # Tam ölçekli harita kutusu (kenarlardan 15 mm boşluk, altta 24 mm başlık bandı)
    ax_l, ax_b, ax_w, ax_h = 15.0 / pw, 26.0 / ph, (pw - 30.0) / pw, (ph - 40.0) / ph
    ax = fig.add_axes([ax_l, ax_b, ax_w, ax_h])

    cells = data["cells"]
    cx0, cy0, cx1, cy1 = cells.total_bounds
    mx, my = (cx0 + cx1) / 2.0, (cy0 + cy1) / 2.0
    span_x_m = (pw - 30.0) * (scale / 1000.0)
    span_y_m = (ph - 40.0) * (scale / 1000.0)
    ax.set_xlim(mx - span_x_m / 2.0, mx + span_x_m / 2.0)
    ax.set_ylim(my - span_y_m / 2.0, my + span_y_m / 2.0)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])

    # Katman 1: Binalar (gri)
    bins = data.get("binalar")
    if bins is not None and len(bins) > 0:
        sub = bins.cx[mx - span_x_m / 2:mx + span_x_m / 2, my - span_y_m / 2:my + span_y_m / 2]
        if len(sub) > 0:
            sub.plot(ax=ax, facecolor="#dcdcdc", edgecolor="#b5b5b5", linewidth=0.25, zorder=2, gid="binalar")

    # Katman 2: Yollar (genişliğe göre kalınlık)
    yol = data.get("yollar")
    if yol is not None and len(yol) > 0:
        suby = yol.cx[mx - span_x_m / 2:mx + span_x_m / 2, my - span_y_m / 2:my + span_y_m / 2]
        if len(suby) > 0:
            lws = [_road_width_px(hw) for hw in suby.get("highway", ["residential"] * len(suby))]
            suby.plot(ax=ax, color="#555555", linewidth=lws, zorder=4, gid="yollar")

    # Katman 3: Su yolları
    for sk in ("su_yuzeyleri", "su_hatlari"):
        sg = data.get(sk)
        if sg is not None and len(sg) > 0:
            sg.plot(ax=ax, color="#3b82f6", linewidth=1.1, zorder=5, gid="su_yollari")

    # Katman 4: Okul/park/otopark sınırları (yalnızca kontur, dolgu yok)
    for ok_lyr, col in (("parklar", "#2f6f4e"), ("okullar", "#7c4d25"), ("otoparklar", "#4b5563")):
        og = data.get(ok_lyr)
        if og is not None and len(og) > 0:
            og.boundary.plot(ax=ax, color=col, linewidth=0.9, zorder=6, gid=f"sinir_{ok_lyr}")

    # Katman 5: VRB ve Yaylacık sınırları (kalın kesikli çizgi + mahalle adları)
    mah = data.get("mahalleler")
    if mah is not None and len(mah) > 0:
        mah.boundary.plot(ax=ax, color="#111111", linewidth=2.2, linestyle="--", zorder=8, gid="mahalle_sinirlari")
        for _, mr in mah.iterrows():
            mname = str(mr.get("mahalle", "")).strip()
            if mname:
                mc = mr.geometry.representative_point()
                if (mx - span_x_m / 2 < mc.x < mx + span_x_m / 2) and (my - span_y_m / 2 < mc.y < my + span_y_m / 2):
                    ax.text(
                        mc.x, mc.y, mname, fontsize=11 if pw > 500 else 7.5, fontweight="bold",
                        ha="center", va="center", color="#111111",
                        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#111111", alpha=0.88, lw=0.7),
                        zorder=16, gid="mahalle_sinirlari",
                    )

    # Katman 6: 69 H3 hücresi (ince kesikli, kapatılabilir)
    cells.boundary.plot(ax=ax, color="#666666", linewidth=0.55, linestyle="--", zorder=9, gid="h3_69_hucreleri")

    # Analiz katmanları (ayrı, kapatılabilir katmanlar; havza sınırı ve 19 giriş noktası PDF'te görünür)
    havza = data.get("havza")
    if havza is not None and len(havza) > 0:
        havza.boundary.plot(ax=ax, color="#0f766e", linewidth=1.4, linestyle=":", zorder=10, gid="analiz_havza_siniri")
    giris = data.get("giris_19")
    if giris is not None and len(giris) > 0:
        giris.plot(ax=ax, color="#0284c7", edgecolor="#ffffff", linewidth=0.6, markersize=36 if pw > 500 else 18, zorder=15, gid="analiz_19_giris_noktasi")
    cak = cells[cells["sentez_sinif"] == "İkisi de Yüksek"] if "sentez_sinif" in cells.columns else cells.iloc[0:0]
    if len(cak) > 0:
        cak.boundary.plot(ax=ax, color="#b91c1c", linewidth=1.1, visible=False, zorder=12, gid="analiz_6_cakisma_hucresi")

    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.set_xticks([])
    ax.set_yticks([])

    _draw_north_arrow(ax)
    _draw_scale_bar(ax, 500.0, "500 m (1/5.000)" if scale == 5000 else f"500 m (1/{scale})")

    # Alt başlık bandı (A1'de en az 14 pt)
    fs_title = 14.5 if pw > 500 else 9.5
    fs_sub = 9.5 if pw > 500 else 7.0
    fig.text(15.0 / pw, 13.0 / ph, f"BUCASU | Mahalle Altlığı (VRB ve Yaylacık) | Ölçek 1/{scale} | EPSG:5253", fontsize=fs_title, fontweight="bold")
    fig.text(15.0 / pw, 5.0 / ph, "Altlık: © OpenStreetMap katkıcıları (ODbL); Copernicus GLO-30. Kesikli kalın: Mahalle sınırı | Noktalı turkuaz: Havza sınırı | Mavi nokta: 19 giriş noktası. Tasarım öğesi yoktur.", fontsize=fs_sub, color="#333333")

    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.svg")
    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        fig.savefig(os.path.join(preview_dir, os.path.basename(out_base) + ".png"), dpi=160)
    plt.close(fig)


def _draw_mekan_sheets(
    idx: int,
    row: pd.Series,
    geom,
    mekan_dir: str,
    data: Dict[str, object],
    preview_dir: Optional[str] = None,
) -> None:
    ad = str(row["ad"])
    slug = f"{idx:02d}_{_slug(ad)}"
    bx0, by0, bx1, by1 = geom.bounds
    bw, bh = bx1 - bx0, by1 - by0

    # A1 için uygun ölçek: 1/500 sığıyorsa 500, büyükse 1000
    a1_w_mm, a1_h_mm = 585.0, 515.0
    scale_a1 = 500 if (bw + 60.0 <= a1_w_mm * 0.5 and bh + 60.0 <= a1_h_mm * 0.5) else 1000
    # A3 için uygun ölçek
    a3_w_mm, a3_h_mm = 275.0, 235.0
    if bw + 60.0 <= a3_w_mm * 0.5 and bh + 60.0 <= a3_h_mm * 0.5:
        scale_a3 = 500
    elif bw + 60.0 <= a3_w_mm * 1.0 and bh + 60.0 <= a3_h_mm * 1.0:
        scale_a3 = 1000
    else:
        scale_a3 = 2000

    # DEM örnekleme (20 m aralıklı kot noktaları, en yüksek/düşük, eğim ok)
    dem_arr = data.get("dem_arr")
    dem_tf = data.get("dem_tf")
    d8_rc = data.get("d8_rc")
    kot_pts: List[Tuple[float, float, float]] = []
    slope_pct = 0.0
    slope_vec = (0.0, 0.0)
    if dem_arr is not None and dem_tf is not None:
        buf30 = geom.buffer(30.0)
        gx0, gy0, gx1, gy1 = buf30.bounds
        xs = np.arange(np.floor(gx0 / 20.0) * 20.0, np.ceil(gx1 / 20.0) * 20.0 + 1.0, 20.0)
        ys = np.arange(np.floor(gy0 / 20.0) * 20.0, np.ceil(gy1 / 20.0) * 20.0 + 1.0, 20.0)
        rows_d, cols_d = dem_arr.shape
        for xv in xs:
            for yv in ys:
                if not buf30.contains(Point(xv, yv)):
                    continue
                cf, rf = ~dem_tf * (xv, yv)
                rr, cc = int(np.floor(rf)), int(np.floor(cf))
                if 0 <= rr < rows_d and 0 <= cc < cols_d and np.isfinite(dem_arr[rr, cc]):
                    kot_pts.append((float(xv), float(yv), float(dem_arr[rr, cc])))
        if len(kot_pts) >= 3:
            arr_k = np.array(kot_pts)
            A = np.c_[arr_k[:, 0] - arr_k[:, 0].mean(), arr_k[:, 1] - arr_k[:, 1].mean(), np.ones(len(arr_k))]
            coef, _, _, _ = np.linalg.lstsq(A, arr_k[:, 2], rcond=None)
            gx, gy = -float(coef[0]), -float(coef[1])
            norm_g = float(np.hypot(gx, gy))
            slope_pct = norm_g * 100.0
            if norm_g > 1e-6:
                slope_vec = (gx / norm_g, gy / norm_g)

    # 50 m içindeki D8 yanından geçen yol akış çizgileri (kapatılabilir analiz katmanı)
    road_flow_lines: List[LineString] = []
    yol = data.get("yollar")
    ring50 = geom.buffer(50.0).difference(geom)
    if yol is not None and len(yol) > 0 and dem_arr is not None and d8_rc is not None:
        d8_r, d8_c = d8_rc
        rows_d, cols_d = dem_arr.shape
        hits = list(yol.sindex.intersection(ring50.bounds))
        for rg in yol.geometry.iloc[hits]:
            inter = rg.intersection(ring50)
            if inter.is_empty or inter.length <= 0:
                continue
            parts = list(inter.geoms) if hasattr(inter, "geoms") else [inter]
            for seg in parts:
                if seg.length <= 0:
                    continue
                pt = seg.interpolate(0.5, normalized=True)
                cf, rf = ~dem_tf * (pt.x, pt.y)
                rr, cc = int(np.floor(rf)), int(np.floor(cf))
                if not (0 <= rr < rows_d and 0 <= cc < cols_d):
                    continue
                cr, cc_cur = rr, cc
                enters = False
                for _ in range(15):
                    nr, nc = int(d8_r[cr, cc_cur]), int(d8_c[cr, cc_cur])
                    if nr < 0 or nc < 0:
                        break
                    px_x, px_y = dem_tf * (nc + 0.5, nr + 0.5)
                    if geom.contains(Point(px_x, px_y)):
                        enters = True
                        break
                    cr, cc_cur = nr, nc
                if not enters:
                    road_flow_lines.append(seg)

    cx, cy = geom.centroid.x, geom.centroid.y
    line_ew = LineString([(bx0 - 20.0, cy), (bx1 + 20.0, cy)])
    line_ns = LineString([(cx, by0 - 20.0), (cx, by1 + 20.0)])
    if line_ew.length >= line_ns.length:
        raw_axes = [("A–A Uzun Eksen (Batı–Doğu)", line_ew, "A"), ("B–B Kısa Eksen (Güney–Kuzey)", line_ns, "B")]
    else:
        raw_axes = [("A–A Uzun Eksen (Güney–Kuzey)", line_ns, "A"), ("B–B Kısa Eksen (Batı–Doğu)", line_ew, "B")]

    def _render_paper(pw: float, ph: float, scale: int, map_w_mm: float, map_h_mm: float, suffix: str) -> None:
        fig = plt.figure(figsize=(pw * MM_TO_IN, ph * MM_TO_IN))
        ax = fig.add_axes([12.0 / pw, 22.0 / ph, map_w_mm / pw, map_h_mm / ph])
        mx, my = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        sx_m = map_w_mm * (scale / 1000.0)
        sy_m = map_h_mm * (scale / 1000.0)
        ax.set_xlim(mx - sx_m / 2.0, mx + sx_m / 2.0)
        ax.set_ylim(my - sy_m / 2.0, my + sy_m / 2.0)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])

        # Alan sınırı
        gpd.GeoSeries([geom]).boundary.plot(ax=ax, color="#111111", linewidth=1.6, zorder=10, gid="alan_siniri")

        # Binalar
        bins = data.get("binalar")
        if bins is not None and len(bins) > 0:
            sub_b = bins.cx[mx - sx_m / 2:mx + sx_m / 2, my - sy_m / 2:my + sy_m / 2]
            if len(sub_b) > 0:
                sub_b.plot(ax=ax, facecolor="#d4d4d4", edgecolor="#555555", linewidth=0.5, zorder=4, gid="binalar")

        # Çevre yollar ve kaldırım çizgisi
        if yol is not None and len(yol) > 0:
            sub_y = yol.cx[mx - sx_m / 2:mx + sx_m / 2, my - sy_m / 2:my + sy_m / 2]
            if len(sub_y) > 0:
                sub_y.plot(ax=ax, color="#4b5563", linewidth=1.2, zorder=5, gid="yollar")
                sub_y.buffer(3.5).boundary.plot(ax=ax, color="#9ca3af", linewidth=0.45, linestyle=":", zorder=4, gid="kaldirim_cizgisi")

        # Ağaçlar (natural=tree)
        trees = data.get("agaclar")
        if trees is not None and len(trees) > 0:
            sub_t = trees.cx[mx - sx_m / 2:mx + sx_m / 2, my - sy_m / 2:my + sy_m / 2]
            if len(sub_t) > 0:
                sub_t.plot(ax=ax, color="#2f6f4e", markersize=14, zorder=8, gid="agaclar")

        # Kot noktaları (20 m aralık, eş yükselti eğrisi YOK, ayrı kapatılabilir katman)
        if kot_pts:
            fs_kot = 7.5 if pw > 500 else 5.0
            fs_ext = 9.0 if pw > 500 else 6.0
            for kx, ky, kz in kot_pts:
                ax.plot(kx, ky, ".", color="#374151", markersize=3.5 if pw > 500 else 2.2, zorder=12, gid="kot_noktalari")
                ax.text(kx + 1.2, ky + 1.2, f"{kz:.1f}", fontsize=fs_kot, color="#1f2937", zorder=12, gid="kot_noktalari")
            max_pt = max(kot_pts, key=lambda t: t[2])
            min_pt = min(kot_pts, key=lambda t: t[2])
            ax.plot(max_pt[0], max_pt[1], "^", color="#111111", markersize=8 if pw > 500 else 5, zorder=15, gid="kot_noktalari")
            ax.text(
                max_pt[0] + 2.5, max_pt[1] + 2.5, f"En Yüksek: {max_pt[2]:.1f} m",
                fontsize=fs_ext, fontweight="bold", zorder=15, gid="kot_noktalari",
                bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#111111", lw=0.6, alpha=0.9),
            )
            ax.plot(min_pt[0], min_pt[1], "v", color="#111111", markersize=8 if pw > 500 else 5, zorder=15, gid="kot_noktalari")
            ax.text(
                min_pt[0] + 2.5, min_pt[1] - 3.5, f"En Düşük: {min_pt[2]:.1f} m",
                fontsize=fs_ext, fontweight="bold", zorder=15, gid="kot_noktalari",
                bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#111111", lw=0.6, alpha=0.9),
            )

        # Genel eğim yönü (tek ok)
        if slope_pct > 0:
            arr_len = min(sx_m, sy_m) * 0.14
            ax.annotate(
                f"Eğim %{slope_pct:.1f}",
                xy=(mx + slope_vec[0] * arr_len, my + slope_vec[1] * arr_len),
                xytext=(mx, my),
                ha="center",
                va="center",
                fontsize=7.5,
                fontweight="bold",
                arrowprops=dict(arrowstyle="-|>", lw=1.6, color="#1f2937"),
                zorder=18,
                gid="egim_oku",
            )

        # 50 m D8 yanından geçen yol akışı (kapatılabilir analiz katmanı, ince mavi kesikli)
        if road_flow_lines:
            gpd.GeoSeries(road_flow_lines).plot(ax=ax, color="#2563eb", linewidth=1.2, linestyle="--", zorder=14, gid="analiz_50m_yol_akisi")

        # Kesit hatları (A–A uzun eksen, B–B kısa eksen)
        fs_kes = 10.5 if pw > 500 else 6.5
        for _, kline, klbl in raw_axes:
            kx, ky = kline.xy
            ax.plot(kx, ky, color="#991b1b", linewidth=1.4, linestyle="-.", zorder=16, gid="kesit_hatlari")
            for end_idx, end_txt in ((0, klbl), (-1, f"{klbl}'")):
                ax.text(
                    kx[end_idx], ky[end_idx], end_txt, fontsize=fs_kes, fontweight="bold",
                    color="#991b1b", ha="center", va="center", zorder=17, gid="kesit_hatlari",
                    bbox=dict(boxstyle="circle,pad=0.2", facecolor="white", edgecolor="#991b1b", lw=0.8),
                )

        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_xticks([])
        ax.set_yticks([])

        _draw_north_arrow(ax)
        _draw_scale_bar(ax, 50.0 if scale <= 1000 else 100.0, f"{50 if scale <= 1000 else 100} m (1/{scale})")

        # Sağda küçük bilgi kutusu: "Mevcut durum ve potansiyel" (A1'de en az 10 pt)
        info_x = (16.0 + map_w_mm) / pw
        info_w = (pw - 24.0 - map_w_mm) / pw
        ax_info = fig.add_axes([info_x, 22.0 / ph, max(info_w, 0.12), map_h_mm / ph])
        ax_info.set_xticks([])
        ax_info.set_yticks([])
        isletici = str(row["isletici"]) if pd.notna(row["isletici"]) and str(row["isletici"]).strip() else "Belirtilmemiş"
        lines = [
            "Mevcut durum ve potansiyel",
            f"Ad: {ad[:38]}",
            f"Tür: {row['tur']} | Mahalle: {row['mahalle']}",
            f"Alan: {_fmt_tr(float(row['alan_m2']))} m²",
            f"Açık alan: {_fmt_tr(float(row['acik_alan_m2']))} m²",
            f"İşletici: {isletici}",
            f"Ulaşan akış: {_fmt_tr(float(row['ulasan_akis_m3']))} m³",
            f"0,15 m potansiyel: {_fmt_tr(float(row['potansiyel_015_m3']))} m³",
            f"0,30 m potansiyel: {_fmt_tr(float(row['potansiyel_030_m3']))} m³",
            f"0,50 m potansiyel: {_fmt_tr(float(row['potansiyel_050_m3']))} m³",
            f"Ek kapasite: {_fmt_tr(float(row['ek_kapasite_m3']))} m³",
            f"Yönlendirilebilir yol akışı: {_fmt_tr(float(row['yonlendirilebilir_yol_akisi_m3']))} m³",
            f"Yerel fayda: %{_fmt_tr(float(row['yerel_fayda_yuzde']), 2)}",
            "",
            "Kotlar Copernicus GLO-30'dan",
            "(30 m çözünürlük, ±2–4 m);",
            "sahada ölçülmeli.",
            "Altlık: © OSM katkıcıları (ODbL);",
            "Copernicus GLO-30.",
            "Bu altlıkta tasarım öğesi yoktur.",
        ]
        fs_info = 10.5 if pw > 500 else 5.8
        ax_info.text(0.05, 0.96, "\n".join(lines), va="top", ha="left", fontsize=fs_info, linespacing=1.5)

        scale_note = " (1/500 A1'e sığmadığı için 1/1000)" if (pw > 500 and scale == 1000) else ""
        fs_head = 14.0 if pw > 500 else 8.5
        fig.text(12.0 / pw, 8.0 / ph, f"BUCASU | Mekân Altlığı ({idx}/16): {ad} | Ölçek 1/{scale}{scale_note}", fontsize=fs_head, fontweight="bold")
        out_p = os.path.join(mekan_dir, f"{slug}_1-{scale}_{suffix}")
        fig.savefig(f"{out_p}.pdf")
        fig.savefig(f"{out_p}.svg")
        if preview_dir and suffix == "A1":
            os.makedirs(preview_dir, exist_ok=True)
            fig.savefig(os.path.join(preview_dir, f"{slug}_1-{scale}_{suffix}.png"), dpi=150)
        plt.close(fig)
        return out_p

    out_a1 = _render_paper(841.0, 594.0, scale_a1, a1_w_mm, a1_h_mm, "A1")
    _render_paper(420.0, 297.0, scale_a3, a3_w_mm, a3_h_mm, "A3")

    # DXF (A1 ölçeği ile katmanlı vektör)
    dxf_layers = {
        "ALAN_SINIRI": [geom],
        "BINALAR": list(data["binalar"].cx[bx0 - 50:bx1 + 50, by0 - 50:by1 + 50].geometry) if data.get("binalar") is not None else [],
        "YOLLAR": list(yol.cx[bx0 - 50:bx1 + 50, by0 - 50:by1 + 50].geometry) if yol is not None else [],
        "KOT_NOKTALARI": [Point(x, y) for x, y, _ in kot_pts],
        "ANALIZ_50M_YOL_AKISI": road_flow_lines,
    }
    _export_dxf(f"{out_a1}.dxf", dxf_layers)

    # Boş kesit altlığı: DEM'den bilineer 1 m örnekleme + 15 m hareketli ortalama, gerçek 1/500 yatay / 1/100 düşey (abartı ×5)
    from scipy.ndimage import map_coordinates
    dem_clean = np.where(np.isfinite(dem_arr), dem_arr, float(np.nanmean(dem_arr))) if (dem_arr is not None and np.isfinite(dem_arr).any()) else None
    profiles = []
    for title_k, line_k, _ in raw_axes:
        L_m = float(line_k.length)
        dists = np.arange(0.0, L_m + 0.5, 1.0)
        if dem_clean is not None and dem_tf is not None:
            pts_xy = [line_k.interpolate(float(d)) for d in dists]
            c_idx, r_idx = zip(*[~dem_tf * (p.x, p.y) for p in pts_xy])
            z_raw = map_coordinates(dem_clean, [np.array(r_idx) - 0.5, np.array(c_idx) - 0.5], order=1, mode="nearest")
            pad = np.pad(z_raw, 7, mode="edge")
            z_smooth = np.convolve(pad, np.ones(15) / 15.0, mode="valid")
        else:
            z_smooth = np.zeros_like(dists)
        z_min_p = float(np.floor(np.min(z_smooth))) - 1.0
        z_max_p = float(np.ceil(np.max(z_smooth))) + 1.0
        dz_m = max(z_max_p - z_min_p, 4.0)
        profiles.append((title_k, dists, z_smooth, L_m, z_min_p, dz_m))

    max_w_mm = max((p[3] + 10.0) * 2.0 for p in profiles)
    tot_h_mm = sum((p[5] + 1.8) * 10.0 for p in profiles)
    if max_w_mm <= 370.0 and tot_h_mm <= 215.0:
        kpw, kph, kfmt = 420.0, 297.0, "A3"
    else:
        kpw, kph, kfmt = 841.0, 594.0, "A1"

    fig_k = plt.figure(figsize=(kpw * MM_TO_IN, kph * MM_TO_IN))
    y_cursor_mm = kph - 28.0
    for title_k, dists, z_smooth, L_m, z_base, dz_m in profiles:
        w_mm = (L_m + 10.0) * 2.0    # Gerçek yatay 1/500 -> 1 m = 2 mm
        h_mm = (dz_m + 1.8) * 10.0   # Gerçek düşey 1/100 -> 1 m = 10 mm
        y_cursor_mm -= (h_mm + 16.0)
        axk = fig_k.add_axes([26.0 / kpw, max(16.0, y_cursor_mm) / kph, min(w_mm, kpw - 36.0) / kpw, min(h_mm, kph - 44.0) / kph])
        axk.set_xlim(-6.0, L_m + 4.0)
        axk.set_ylim(z_base - 1.8, z_base + dz_m)
        axk.axis("off")

        # Zemin çizgisi
        axk.plot(dists, z_smooth, color="#111111", linewidth=1.8, zorder=5)
        # 0,00 referans çizgisi (alt datum)
        axk.plot([0.0, L_m], [z_base, z_base], color="#374151", linewidth=1.1, zorder=3)
        axk.text(L_m + 1.0, z_base, f"0,00 ({z_base:.1f} m)", fontsize=7.5 if kpw > 500 else 6.5, va="center", color="#374151")

        # Her 10 m'de kot etiketi
        for d10 in np.arange(0.0, L_m + 0.1, 10.0):
            z_val = float(np.interp(d10, dists, z_smooth))
            axk.plot([d10, d10], [z_base - 0.35, z_base + 0.25], color="#374151", linewidth=0.7)
            axk.plot([d10, d10], [z_base, z_val], color="#d1d5db", linewidth=0.4, linestyle=":")
            axk.text(d10, z_base - 0.65, f"{z_val:.1f}", fontsize=6.5 if kpw > 500 else 5.5, ha="center", va="top", color="#111111")
            axk.text(d10, z_base - 1.35, f"{int(d10)}m", fontsize=5.5 if kpw > 500 else 4.8, ha="center", va="top", color="#6b7280")

        # Solda kot cetveli
        axk.plot([-2.5, -2.5], [z_base, z_base + dz_m], color="#111111", linewidth=1.1)
        step_z = 2.0 if dz_m <= 16.0 else 5.0
        for zv in np.arange(np.ceil(z_base), z_base + dz_m + 0.1, step_z):
            axk.plot([-3.3, -1.7], [zv, zv], color="#111111", linewidth=0.8)
            axk.text(-3.8, zv, f"{zv:.0f} m", fontsize=6.5 if kpw > 500 else 5.5, ha="right", va="center", color="#111111")

        axk.text(0.0, z_base + dz_m + 0.3, f"{title_k} | L={L_m:.0f} m | Yatay 1/500, Düşey 1/100 (Abartı ×5)", fontsize=9.5 if kpw > 500 else 8.0, fontweight="bold")
        y_cursor_mm -= 12.0

    fig_k.text(32.0 / kpw, (kph - 12.0) / kph, f"Kesit Altlığı ({kfmt}): {ad} | Yatay 1/500, Düşey 1/100 (×5)", fontsize=12.5 if kpw > 500 else 9.5, fontweight="bold")
    fig_k.text(32.0 / kpw, 8.0 / kph, "Bilineer enterpolasyon (1 m aralık), 15 m hareketli ortalama ile yumuşatılmış; Copernicus GLO-30'dan (±2–4 m), sahada ölçülmeli.", fontsize=8.5 if kpw > 500 else 6.5, color="#333333")
    kesit_pdf = os.path.join(mekan_dir, f"{slug}_kesit_altligi.pdf")
    fig_k.savefig(kesit_pdf)
    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        fig_k.savefig(os.path.join(preview_dir, f"{slug}_kesit_altligi.png"), dpi=150)
    plt.close(fig_k)


def _generate_bos_paftalar(bos_dir: str) -> None:
    os.makedirs(bos_dir, exist_ok=True)
    pw, ph = 841.0, 594.0
    for idx in (1, 2):
        fig = plt.figure(figsize=(pw * MM_TO_IN, ph * MM_TO_IN))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, pw)
        ax.set_ylim(0, ph)
        ax.axis("off")
        # Dış çerçeve
        ax.add_patch(Rectangle((12, 37), pw - 24, ph - 49, fill=False, edgecolor="#111111", linewidth=1.2))
        # Alt başlık bandı (~25 mm)
        ax.add_patch(Rectangle((12, 12), pw - 24, 25, fill=False, edgecolor="#111111", linewidth=1.0))
        t_left = f"KentFest 2026 Şehircilik Ideathonu | Rumuz: BUCASU | Pafta {idx}/2"
        t_right = "10 Aralık 2026"
        ax.text(18, 27, t_left, fontsize=11, fontweight="bold", va="center")
        ax.text(pw - 18, 27, t_right, fontsize=11, fontweight="bold", va="center", ha="right")
        ax.text(18, 17, "Kaynak / Araç: ________________________________________________________________________________", fontsize=8.5, va="center", color="#333333")
        fig.savefig(os.path.join(bos_dir, f"A1_pafta_{idx}.pdf"))
        fig.savefig(os.path.join(bos_dir, f"A1_pafta_{idx}.svg"))
        plt.close(fig)
        _write_qpt(os.path.join(bos_dir, f"A1_pafta_{idx}.qpt"), t_left, t_right)


def _generate_kitaplik(kitap_dir: str) -> None:
    os.makedirs(kitap_dir, exist_ok=True)

    def _save_sym(name: str, draw_fn) -> None:
        fig, ax = plt.subplots(figsize=(2.0, 2.0))
        ax.set_xlim(-1, 1)
        ax.set_ylim(-1, 1)
        ax.set_aspect("equal")
        ax.axis("off")
        draw_fn(ax)
        fig.savefig(os.path.join(kitap_dir, f"{name}.svg"))
        plt.close(fig)

    _save_sym("agac_plani", lambda ax: (ax.add_patch(plt.Circle((0, 0), 0.75, fill=False, lw=1.5)), ax.plot(0, 0, "ko", ms=3)))
    _save_sym("agac_gorunusu", lambda ax: (ax.plot([0, 0], [-0.8, 0.0], "k-", lw=2), ax.add_patch(plt.Circle((0, 0.3), 0.5, fill=False, lw=1.5))))
    _save_sym("insan_yetiskin", lambda ax: (ax.add_patch(plt.Circle((0, 0.6), 0.15, fill=False, lw=1.4)), ax.plot([0, 0], [0.45, -0.2], "k-", lw=1.4), ax.plot([-0.25, 0.25], [0.25, 0.25], "k-", lw=1.4), ax.plot([0, -0.2], [-0.2, -0.8], "k-", lw=1.4), ax.plot([0, 0.2], [-0.2, -0.8], "k-", lw=1.4)))
    _save_sym("insan_cocuk", lambda ax: (ax.add_patch(plt.Circle((0, 0.35), 0.12, fill=False, lw=1.4)), ax.plot([0, 0], [0.23, -0.25], "k-", lw=1.4), ax.plot([-0.18, 0.18], [0.08, 0.08], "k-", lw=1.4), ax.plot([0, -0.15], [-0.25, -0.7], "k-", lw=1.4), ax.plot([0, 0.15], [-0.25, -0.7], "k-", lw=1.4)))
    _save_sym("insan_tekerlekli_sandalye", lambda ax: (ax.add_patch(plt.Circle((-0.1, -0.35), 0.35, fill=False, lw=1.5)), ax.add_patch(plt.Circle((0.05, 0.5), 0.12, fill=False, lw=1.4)), ax.plot([0.05, 0.05, 0.45, 0.45], [0.38, -0.1, -0.1, -0.6], "k-", lw=1.5)))
    _save_sym("insan_yasli", lambda ax: (ax.add_patch(plt.Circle((-0.05, 0.55), 0.14, fill=False, lw=1.4)), ax.plot([-0.05, -0.05], [0.41, -0.2], "k-", lw=1.4), ax.plot([-0.05, -0.2], [-0.2, -0.8], "k-", lw=1.4), ax.plot([-0.05, 0.1], [-0.2, -0.8], "k-", lw=1.4), ax.plot([0.3, 0.3], [0.1, -0.8], "k-", lw=1.2)))
    _save_sym("bisiklet", lambda ax: (ax.add_patch(plt.Circle((-0.5, -0.3), 0.28, fill=False, lw=1.4)), ax.add_patch(plt.Circle((0.5, -0.3), 0.28, fill=False, lw=1.4)), ax.plot([-0.5, -0.1, 0.35, 0.5, -0.1, -0.5], [-0.3, 0.2, 0.2, -0.3, -0.3, -0.3], "k-", lw=1.3)))
    _save_sym("arac", lambda ax: (ax.add_patch(Rectangle((-0.7, -0.35), 1.4, 0.7, fill=False, lw=1.4)), ax.add_patch(Rectangle((-0.4, -0.25), 0.8, 0.5, fill=False, lw=0.9))))
    _save_sym("bank", lambda ax: (ax.add_patch(Rectangle((-0.7, -0.2), 1.4, 0.4, fill=False, lw=1.4)), ax.plot([-0.7, 0.7], [0.0, 0.0], "k-", lw=0.8)))
    _save_sym("tarama_cakil", lambda ax: ax.add_patch(Rectangle((-0.8, -0.8), 1.6, 1.6, fill=False, hatch="oo", lw=1.0)))
    _save_sym("tarama_toprak", lambda ax: ax.add_patch(Rectangle((-0.8, -0.8), 1.6, 1.6, fill=False, hatch="..", lw=1.0)))
    _save_sym("tarama_beton", lambda ax: ax.add_patch(Rectangle((-0.8, -0.8), 1.6, 1.6, fill=False, hatch="//", lw=1.0)))
    _save_sym("tarama_su", lambda ax: ax.add_patch(Rectangle((-0.8, -0.8), 1.6, 1.6, fill=False, hatch="--", lw=1.0, edgecolor="#2563eb")))
    # Nötr altyapı sembolleri
    _save_sym("sensor", lambda ax: (ax.add_patch(plt.Circle((0, 0), 0.3, fill=False, lw=1.5)), ax.add_patch(plt.Circle((0, 0), 0.55, fill=False, lw=1.0, ls="--")), ax.add_patch(plt.Circle((0, 0), 0.8, fill=False, lw=0.8, ls=":"))))
    _save_sym("vana", lambda ax: (ax.plot([-0.7, 0.7, -0.7, 0.7, -0.7], [-0.4, 0.4, 0.4, -0.4, -0.4], "k-", lw=1.4), ax.plot([0, 0], [0, 0.5], "k-", lw=1.4), ax.plot([-0.3, 0.3], [0.5, 0.5], "k-", lw=1.8)))
    _save_sym("pompa", lambda ax: (ax.add_patch(plt.Circle((0, 0), 0.55, fill=False, lw=1.5)), ax.plot([-0.4, 0.5, -0.4, -0.4], [0.4, 0, -0.4, 0.4], "k-", lw=1.3)))
    _save_sym("bilgi_panosu", lambda ax: (ax.add_patch(Rectangle((-0.6, -0.1), 1.2, 0.7, fill=False, lw=1.4)), ax.plot([-0.4, -0.4], [-0.1, -0.8], "k-", lw=1.5), ax.plot([0.4, 0.4], [-0.1, -0.8], "k-", lw=1.5), ax.plot([-0.4, 0.4], [0.35, 0.35], "k-", lw=1.0), ax.plot([-0.4, 0.2], [0.15, 0.15], "k-", lw=1.0)))
    _save_sym("gunes_paneli", lambda ax: (ax.add_patch(Rectangle((-0.7, -0.4), 1.4, 0.8, fill=False, lw=1.4)), ax.plot([-0.23, -0.23], [-0.4, 0.4], "k-", lw=0.9), ax.plot([0.23, 0.23], [-0.4, 0.4], "k-", lw=0.9), ax.plot([-0.7, 0.7], [0, 0], "k-", lw=0.9)))
    _save_sym("batarya", lambda ax: (ax.add_patch(Rectangle((-0.6, -0.45), 1.2, 0.9, fill=False, lw=1.4)), ax.add_patch(Rectangle((-0.35, 0.45), 0.2, 0.15, fill=False, lw=1.2)), ax.add_patch(Rectangle((0.15, 0.45), 0.2, 0.15, fill=False, lw=1.2)), ax.plot([-0.35, -0.15], [0, 0], "k-", lw=1.4), ax.plot([0.15, 0.35], [0, 0], "k-", lw=1.4), ax.plot([0.25, 0.25], [-0.1, 0.1], "k-", lw=1.4)))
    _save_sym("kompost_kutusu", lambda ax: (ax.add_patch(Rectangle((-0.55, -0.6), 1.1, 1.0, fill=False, lw=1.4)), ax.plot([-0.65, 0.65], [0.4, 0.4], "k-", lw=1.8), ax.plot([-0.3, 0.3], [0.0, 0.0], "k-", lw=1.0), ax.plot([-0.3, 0.3], [-0.25, -0.25], "k-", lw=1.0)))
    _save_sym("qr_etiketi", lambda ax: (ax.add_patch(Rectangle((-0.7, -0.7), 1.4, 1.4, fill=False, lw=1.2)), ax.add_patch(Rectangle((-0.55, 0.15), 0.4, 0.4, fill=False, lw=1.4)), ax.add_patch(Rectangle((0.15, 0.15), 0.4, 0.4, fill=False, lw=1.4)), ax.add_patch(Rectangle((-0.55, -0.55), 0.4, 0.4, fill=False, lw=1.4)), ax.plot([0.15, 0.55], [-0.2, -0.55], "k-", lw=2.0)))
    _save_sym("megafon", lambda ax: (ax.plot([-0.6, 0.4, 0.4, -0.6, -0.6], [0.2, 0.6, -0.4, 0.0, 0.2], "k-", lw=1.4), ax.plot([-0.4, -0.4], [0.0, -0.5], "k-", lw=1.6), ax.plot([0.6, 0.75], [0.25, 0.35], "k-", lw=1.2), ax.plot([0.6, 0.8], [0.1, 0.1], "k-", lw=1.2)))
    _save_sym("telefon_sms", lambda ax: (ax.add_patch(Rectangle((-0.45, -0.75), 0.9, 1.5, fill=False, lw=1.4)), ax.add_patch(Rectangle((-0.32, -0.4), 0.64, 0.95, fill=False, lw=0.9)), ax.plot(0, -0.58, "ko", ms=2.5)))
    _save_sym("olcek_cubugu", lambda ax: (ax.add_patch(Rectangle((-0.8, -0.15), 0.8, 0.3, facecolor="#111111", edgecolor="#111111", lw=1.0)), ax.add_patch(Rectangle((0.0, -0.15), 0.8, 0.3, fill=False, edgecolor="#111111", lw=1.0))))
    _save_sym("su_seviyesi_isareti", lambda ax: (ax.plot([0, 0], [-0.7, 0.6], "k-", lw=1.4), ax.plot([-0.4, 0.4], [0.1, 0.1], "k-", lw=1.4), ax.plot([-0.3, 0.3], [-0.1, -0.1], "k--", lw=1.1), ax.plot([-0.2, 0.2], [-0.3, -0.3], "k:", lw=1.1)))

    with open(os.path.join(kitap_dir, "LISANS.txt"), "w", encoding="utf-8") as f:
        f.write(
            "BUCASU Çizim Kitaplığı Lisansı: CC0 1.0 Evrensel (Kamu Malı).\n"
            "Tüm semboller ve tarama desenleri altlik_uret.py tarafından sıfırdan vektör olarak çizilmiştir.\n"
        )


def run_altlik_uret(args: argparse.Namespace) -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    _load_fonts(base_dir)
    cfg = load_config(resolve_path(base_dir, args.config))
    vy = cfg.get("veri_yollari", {})
    genel = cfg.get("genel", {})

    root_out = resolve_path(base_dir, args.cikti_dizini) if args.cikti_dizini else base_dir
    altlik_dir = os.path.join(root_out, "altlik")
    mekan_dir = os.path.join(altlik_dir, "mekan")
    bos_dir = os.path.join(root_out, "bos_pafta")
    kitap_dir = os.path.join(root_out, "kitaplik")
    preview_dir = os.path.join(altlik_dir, "onizleme")
    os.makedirs(mekan_dir, exist_ok=True)

    analiz_dir = resolve_path(base_dir, args.analiz_dizini or os.path.join(genel.get("cikti_dizini", "cikti"), "analiz"))
    akis_gpkg = resolve_path(base_dir, args.akis_gpkg or os.path.join(analiz_dir, "akis_hacmi.gpkg"))
    cells = gpd.read_file(akis_gpkg, layer="akis_hacmi").copy()
    nuf_path = resolve_path(base_dir, vy.get("nufus_csv", ""))
    if nuf_path and os.path.exists(nuf_path) and "h3_id" in cells.columns and "sentez_sinif" not in cells.columns:
        ndf = pd.read_csv(nuf_path)
        if "sentez_sinif" in ndf.columns:
            cells = cells.merge(ndf[["h3_id", "sentez_sinif"]], on="h3_id", how="left")

    def _read_opt(path_val: str, layer: Optional[str] = None) -> Optional[gpd.GeoDataFrame]:
        p = resolve_path(base_dir, path_val) if path_val else ""
        if not p or not os.path.exists(p):
            return None
        try:
            g = gpd.read_file(p, layer=layer) if layer else gpd.read_file(p)
            if len(g) > 0 and g.crs != cells.crs:
                g = g.to_crs(cells.crs)
            return g
        except Exception:
            return None

    osm_erisim = args.osm_erisim or vy.get("yollar_gpkg", "")
    bin_path = args.binalar or vy.get("binalar_gpkg", "")
    binalar = _read_opt(bin_path, vy.get("binalar_katman", "binalar"))
    yollar = _read_opt(osm_erisim, vy.get("yollar_katman", "yollar"))
    mahalleler = _read_opt(vy.get("mahalleler_gpkg", ""), vy.get("mahalleler_katman", "mahalleler"))
    parklar = _read_opt(osm_erisim, "parklar")
    okullar = _read_opt(osm_erisim, "okullar")
    otoparklar = _read_opt(osm_erisim, "otoparklar")
    su_hatlari = _read_opt(bin_path, "su_hatlari")
    su_yuzeyleri = _read_opt(bin_path, "su_yuzeyleri")
    havza = _read_opt(os.path.join(analiz_dir, "vrb_memba_havzasi.gpkg"))
    giris_19 = _read_opt(os.path.join(analiz_dir, "havza_giris_noktalari.gpkg"))

    # Ağaçlar (natural=tree varsa)
    agaclar = None
    ulasim_n = _read_opt(bin_path, "ulasim_nokta")
    if ulasim_n is not None and "other_tags" in ulasim_n.columns:
        tmask = ulasim_n["other_tags"].astype(str).str.contains("tree", case=False, na=False)
        if tmask.any():
            agaclar = ulasim_n[tmask]

    dem_path = resolve_path(base_dir, args.dem or vy.get("dem_tif", ""))
    dem_arr, dem_tf, d8_rc = None, None, None
    if dem_path and os.path.exists(dem_path):
        with rasterio.open(dem_path) as ds:
            dem_arr = ds.read(1).astype(float)
            dem_tf = ds.transform
            if ds.nodata is not None:
                dem_arr[dem_arr == ds.nodata] = np.nan
        d8_rc = _compute_d8(dem_arr, dem_tf)

    data = {
        "cells": cells, "binalar": binalar, "yollar": yollar, "mahalleler": mahalleler,
        "parklar": parklar, "okullar": okullar, "otoparklar": otoparklar,
        "su_hatlari": su_hatlari, "su_yuzeyleri": su_yuzeyleri,
        "havza": havza, "giris_19": giris_19, "agaclar": agaclar,
        "dem_arr": dem_arr, "dem_tf": dem_tf, "d8_rc": d8_rc,
    }

    # A) Mahalle Altlığı (1/5000 A1 + A3 + DXF + QGZ)
    _draw_mahalle_sheet(os.path.join(altlik_dir, "mahalle_1-5000_A1"), (841.0, 594.0), 5000, data, preview_dir=preview_dir)
    _draw_mahalle_sheet(os.path.join(altlik_dir, "mahalle_1-5000_A3"), (420.0, 297.0), 5000, data)
    _export_dxf(
        os.path.join(altlik_dir, "mahalle_1-5000_A1.dxf"),
        {
            "BINALAR": list(binalar.geometry) if binalar is not None else [],
            "YOLLAR": list(yollar.geometry) if yollar is not None else [],
            "PARKLAR": list(parklar.geometry) if parklar is not None else [],
            "OKULLAR": list(okullar.geometry) if okullar is not None else [],
            "MAHALLE_SINIRLARI": list(mahalleler.geometry) if mahalleler is not None else [],
            "H3_69_HUCRELERI": list(cells.geometry),
            "ANALIZ_HAVZA_SINIRI": list(havza.geometry) if havza is not None else [],
            "ANALIZ_19_GIRIS": list(giris_19.geometry) if giris_19 is not None else [],
        },
    )
    _write_qgz(
        os.path.join(altlik_dir, "mahalle.qgz"),
        [
            ("binalar", "OSM Binalar", os.path.relpath(resolve_path(base_dir, bin_path), altlik_dir) + "|layername=binalar", True),
            ("yollar", "OSM Yollar", os.path.relpath(resolve_path(base_dir, osm_erisim), altlik_dir) + "|layername=yollar", True),
            ("parklar", "Park Sınırları", os.path.relpath(resolve_path(base_dir, osm_erisim), altlik_dir) + "|layername=parklar", True),
            ("okullar", "Okul Sınırları", os.path.relpath(resolve_path(base_dir, osm_erisim), altlik_dir) + "|layername=okullar", True),
            ("h3_69", "69 H3 Hücresi (Analiz)", os.path.relpath(akis_gpkg, altlik_dir) + "|layername=akis_hacmi", False),
            ("havza", "Memba Havza Sınırı (Analiz)", os.path.relpath(os.path.join(analiz_dir, "vrb_memba_havzasi.gpkg"), altlik_dir), False),
            ("giris_19", "19 Giriş Noktası (Analiz)", os.path.relpath(os.path.join(analiz_dir, "havza_giris_noktalari.gpkg"), altlik_dir), False),
        ],
    )

    # B) Mekân Altlıkları (acik_alan_potansiyeli.csv'deki tüm adaylar, alfabetik sırayla)
    acik_csv = resolve_path(base_dir, args.acik_csv or os.path.join(analiz_dir, "acik_alan_potansiyeli.csv"))
    acik_df = pd.read_csv(acik_csv).sort_values("ad", kind="mergesort").reset_index(drop=True)
    u69 = cells.geometry.union_all()
    all_cands: Dict[str, Tuple[str, object]] = {}
    for lyr_name, lgdf in (("parklar", parklar), ("okullar", okullar), ("otoparklar", otoparklar)):
        if lgdf is None:
            continue
        for _, gr in lgdf[lgdf.geometry.intersects(u69)].iterrows():
            inter_g = gr.geometry.intersection(u69)
            if inter_g.area < 200.0:
                continue
            oid = str(gr.get("osm_way_id") or gr.get("osm_id") or "")
            key = f"{lyr_name}:{oid}:{round(inter_g.area, 1)}"
            all_cands[key] = (lyr_name, inter_g)
            nm = str(gr.get("name") or "").strip()
            if nm:
                all_cands[f"{lyr_name}:{nm}"] = (lyr_name, inter_g)

    for idx, row in acik_df.iterrows():
        ad = str(row["ad"])
        tur = str(row["tur"])
        geom = None
        if f"{tur}:{ad}" in all_cands:
            geom = all_cands[f"{tur}:{ad}"][1]
        else:
            m_oid = re.search(r"OSM\s+(\d+)", ad)
            if m_oid:
                oid_q = m_oid.group(1)
                for k, (lt, gg) in all_cands.items():
                    if lt == tur and f":{oid_q}:" in k:
                        geom = gg
                        break
            if geom is None:
                # Alan büyüklüğüne göre en yakın geometriyi eşle
                target_a = float(row["alan_m2"])
                best_diff = 1e12
                for k, (lt, gg) in all_cands.items():
                    if lt == tur and abs(gg.area - target_a) < best_diff:
                        best_diff = abs(gg.area - target_a)
                        geom = gg
        if geom is None:
            continue
        _draw_mekan_sheets(idx + 1, row, geom, mekan_dir, data, preview_dir=preview_dir)

    # C) Boş A1 Paftalar
    _generate_bos_paftalar(bos_dir)

    # D) Çizim Kitaplığı
    _generate_kitaplik(kitap_dir)

    # E) README.txt
    with open(os.path.join(altlik_dir, "README.txt"), "w", encoding="utf-8") as f:
        f.write(
            "BUCASU ALTLIK VE BOŞ PAFTA PAKETİ\n"
            "=================================\n"
            "Bu klasörde tasarım öğesi yoktur.\n\n"
            "Klasör İçeriği:\n"
            "- altlik/mahalle_1-5000_A1.pdf, .svg, .dxf, mahalle_1-5000_A3.pdf/.svg, mahalle.qgz: 1/5000 mahalle altlığı.\n"
            "- altlik/mekan/<sira>_<ad>_*: acik_alan_potansiyeli.csv'deki tüm adayların alfabetik mekân ve kesit altlıkları.\n"
            "- bos_pafta/A1_pafta_1..2.pdf, .svg, .qpt: Yalnızca çerçeve ve başlık bandı içeren boş A1 yatay paftalar.\n"
            "- kitaplik/*.svg, LISANS.txt: CC0 1.0 lisanslı, betikle çizilmiş vektör sembol ve taramalar.\n\n"
            "Veri Kaynakları ve Lisanslar:\n"
            "- OpenStreetMap katkıcıları (ODbL)\n"
            "- Copernicus GLO-30 DEM\n"
            "- Noto Sans / Noto Sans Display fontları (SIL OFL 1.1, fontlar/)\n"
        )
    print(f"BETIK9_TAMAMLANDI: {altlik_dir}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Betik 9: Altlıklar, Boş Paftalar ve Çizim Kitaplığı (BUCASU)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--cevrimdisi", action="store_true", help="Tamamen yerel dosyalarla çalışır")
    p.add_argument("--akis-gpkg", default=None)
    p.add_argument("--acik-csv", default=None)
    p.add_argument("--analiz-dizini", default=None)
    p.add_argument("--osm-erisim", default=None)
    p.add_argument("--binalar", default=None)
    p.add_argument("--dem", default=None)
    p.add_argument("--cikti-dizini", default=None)
    return p


if __name__ == "__main__":
    run_altlik_uret(build_parser().parse_args())
