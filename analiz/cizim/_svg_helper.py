# -*- coding: utf-8 -*-
"""kitaplik/*.svg sembollerini matplotlib eksenine gerçek ölçekte çizen yardımcı."""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from typing import List, Tuple

from matplotlib.patches import PathPatch
from matplotlib.path import Path
import numpy as np


def _parse_svg_path(d: str) -> Path | None:
    tokens = re.findall(r"[MLCQZmlcqz]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d)
    if not tokens:
        return None
    verts: List[Tuple[float, float]] = []
    codes: List[int] = []
    i = 0
    cmd = "M"
    cx, cy = 0.0, 0.0
    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                if verts:
                    verts.append(verts[0])
                    codes.append(Path.CLOSEPOLY)
            continue
        if cmd in ("M", "L", "m", "l"):
            x, y = float(tokens[i]), float(tokens[i + 1])
            if cmd.islower():
                x, y = cx + x, cy + y
            verts.append((x, y))
            codes.append(Path.MOVETO if cmd in ("M", "m") else Path.LINETO)
            cx, cy = x, y
            cmd = "L" if cmd == "M" else ("l" if cmd == "m" else cmd)
            i += 2
        elif cmd in ("C", "c"):
            x1, y1, x2, y2, x3, y3 = [float(tokens[i + k]) for k in range(6)]
            if cmd.islower():
                x1, y1, x2, y2, x3, y3 = cx + x1, cy + y1, cx + x2, cy + y2, cx + x3, cy + y3
            verts.extend([(x1, y1), (x2, y2), (x3, y3)])
            codes.extend([Path.CURVE4, Path.CURVE4, Path.CURVE4])
            cx, cy = x3, y3
            i += 6
        elif cmd in ("Q", "q"):
            x1, y1, x2, y2 = [float(tokens[i + k]) for k in range(4)]
            if cmd.islower():
                x1, y1, x2, y2 = cx + x1, cy + y1, cx + x2, cy + y2
            verts.extend([(x1, y1), (x2, y2)])
            codes.extend([Path.CURVE3, Path.CURVE3])
            cx, cy = x2, y2
            i += 4
        else:
            i += 1
    return Path(verts, codes) if verts else None


def draw_kitaplik_svg(
    ax,
    svg_path: str,
    x_center: float,
    y_bottom: float,
    w_units: float,
    h_units: float,
    color: str = "#111111",
    lw: float = 1.2,
    zorder: int = 12,
    gid: str = "semboller",
) -> None:
    """kitaplik/*.svg dosyasını (x_center, y_bottom) konumuna w_units x h_units ölçekle çizer."""
    if not os.path.exists(svg_path):
        return
    tree = ET.parse(svg_path)
    root = tree.getroot()
    vb = root.attrib.get("viewBox", "0 0 144 144").replace(",", " ").split()
    vb_x, vb_y, vb_w, vb_h = [float(v) for v in vb[:4]] if len(vb) >= 4 else (0.0, 0.0, 144.0, 144.0)

    all_paths: List[Path] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "path" and "d" in elem.attrib:
            style = elem.attrib.get("style", "")
            # Arka plan beyaz patch'ini atla
            if "fill: #ffffff" in style and "stroke" not in style:
                continue
            p = _parse_svg_path(elem.attrib["d"])
            if p is not None and len(p.vertices) > 1:
                all_paths.append(p)
    if not all_paths:
        return

    xs = np.concatenate([p.vertices[:, 0] for p in all_paths])
    ys = np.concatenate([p.vertices[:, 1] for p in all_paths])
    min_x, max_x = float(xs.min()), float(xs.max())
    min_y, max_y = float(ys.min()), float(ys.max())
    span_x = max(max_x - min_x, 1e-3)
    span_y = max(max_y - min_y, 1e-3)

    for p in all_paths:
        v = p.vertices.copy()
        nx = (v[:, 0] - min_x) / span_x - 0.5
        # SVG y aşağı artar, matplotlib y yukarı artar
        ny = 1.0 - (v[:, 1] - min_y) / span_y
        v_mapped = np.column_stack([x_center + nx * w_units, y_bottom + ny * h_units])
        ax.add_patch(PathPatch(Path(v_mapped, p.codes), facecolor="none", edgecolor=color, linewidth=lw, zorder=zorder, gid=gid))
