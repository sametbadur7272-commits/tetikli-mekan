# -*- coding: utf-8 -*-
"""BUCASU Final Günü Analiz Araç Seti - Ortak Yardımcılar (çevrimdışı)."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, Iterable, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
from matplotlib.patches import FancyArrowPatch


def load_offline_fonts(base_dir: str | None = None) -> str:
    """fontlar/ klasöründeki TTF/OTF fontları yükler; yoksa uyarı verip DejaVu Sans'a döner."""
    root = base_dir or os.path.dirname(os.path.abspath(__file__))
    font_dir = os.path.join(root, "fontlar")
    loaded: List[str] = []
    if os.path.isdir(font_dir):
        for fn in sorted(os.listdir(font_dir)):
            if fn.lower().endswith((".ttf", ".otf")):
                fp = os.path.join(font_dir, fn)
                try:
                    font_manager.fontManager.addfont(fp)
                    prop = font_manager.FontProperties(fname=fp)
                    loaded.append(prop.get_name())
                except Exception as exc:
                    print(f"UYARI: Font yüklenemedi ({fn}): {exc}")
    if loaded:
        # Noto Sans öncelikli, ≈ gibi matematik glifleri için Noto Sans Math / DejaVu Sans yedek
        chain = list(dict.fromkeys(loaded + ["DejaVu Sans"]))
        plt.rcParams["font.family"] = chain
        plt.rcParams["font.sans-serif"] = chain
        return loaded[0]
    print("UYARI: fontlar/ klasöründe .ttf/.otf font bulunamadı; DejaVu Sans ile devam ediliyor.")
    plt.rcParams["font.family"] = "DejaVu Sans"
    return "DejaVu Sans"


# Tüm görsel betiklerin ortak.py içe aktarımında fontlar/ klasörünü kullanması için:
AKTIF_FONT = load_offline_fonts()


def _parse_scalar(val: str) -> Any:
    v = val.strip()
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    if v.lower() in ("true", "evet"):
        return True
    if v.lower() in ("false", "hayir", "hayır"):
        return False
    if v.lower() in ("null", "none", "~"):
        return None
    try:
        if "." in v or "e" in v.lower():
            return float(v)
        return int(v)
    except ValueError:
        return v


def _strip_comment(line: str) -> str:
    in_s = False
    in_d = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d:
            return line[:i]
    return line


def load_config(config_path: str) -> Dict[str, Any]:
    """YAML yapılandırma dosyasını çevrimdışı olarak yükler."""
    try:
        import yaml  # type: ignore

        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except ImportError:
        pass

    lines_raw: List[tuple[int, str]] = []
    with open(config_path, "r", encoding="utf-8") as f:
        for raw in f:
            clean = _strip_comment(raw).rstrip()
            if not clean.strip():
                continue
            indent = len(clean) - len(clean.lstrip(" "))
            lines_raw.append((indent, clean.strip()))

    def _parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(lines_raw):
            return {}, idx
        if lines_raw[idx][1].startswith("- ") or lines_raw[idx][1] == "-":
            lst: List[Any] = []
            list_indent = lines_raw[idx][0]
            while idx < len(lines_raw) and lines_raw[idx][0] == list_indent and (lines_raw[idx][1].startswith("- ") or lines_raw[idx][1] == "-"):
                item_str = lines_raw[idx][1][1:].strip()
                idx += 1
                if not item_str:
                    sub, idx = _parse_block(idx, list_indent + 1)
                    lst.append(sub)
                elif ":" in item_str:
                    k, v = item_str.split(":", 1)
                    d_item: Dict[str, Any] = {k.strip(): _parse_scalar(v.strip()) if v.strip() else {}}
                    if v.strip() == "" and idx < len(lines_raw) and lines_raw[idx][0] > list_indent:
                        sub, idx = _parse_block(idx, list_indent + 1)
                        d_item[k.strip()] = sub
                    while idx < len(lines_raw) and lines_raw[idx][0] > list_indent and not lines_raw[idx][1].startswith("- "):
                        sub_k, sub_v = lines_raw[idx][1].split(":", 1)
                        idx += 1
                        if sub_v.strip() == "" and idx < len(lines_raw) and lines_raw[idx][0] > lines_raw[idx - 1][0]:
                            sub, idx = _parse_block(idx, lines_raw[idx - 1][0] + 1)
                            d_item[sub_k.strip()] = sub
                        else:
                            d_item[sub_k.strip()] = _parse_scalar(sub_v.strip())
                    lst.append(d_item)
                else:
                    lst.append(_parse_scalar(item_str))
            return lst, idx
        dct: Dict[str, Any] = {}
        while idx < len(lines_raw) and lines_raw[idx][0] >= min_indent and not lines_raw[idx][1].startswith("- "):
            cur_ind, stripped = lines_raw[idx]
            if ":" not in stripped:
                idx += 1
                continue
            k, rest = stripped.split(":", 1)
            k = k.strip()
            rest = rest.strip()
            idx += 1
            if rest == "":
                if idx < len(lines_raw) and lines_raw[idx][0] > cur_ind:
                    sub, idx = _parse_block(idx, cur_ind + 1)
                    dct[k] = sub
                else:
                    dct[k] = {}
            elif rest.startswith("[") and rest.endswith("]"):
                dct[k] = [_parse_scalar(x) for x in rest[1:-1].split(",") if x.strip()]
            else:
                dct[k] = _parse_scalar(rest)
        return dct, idx

    parsed, _ = _parse_block(0, 0)
    return parsed if isinstance(parsed, dict) else {}


def resolve_path(base_dir: str, rel_or_abs: str) -> str:
    if os.path.isabs(rel_or_abs):
        return rel_or_abs
    return os.path.normpath(os.path.join(base_dir, rel_or_abs))


def log_varsayimlar(betik_adi: str, satirlar: Iterable[str], cikti_dizini: str, dosya_adi: str = "varsayimlar.txt") -> str:
    """Varsayımları ekrana yazar ve cikti/varsayimlar.txt dosyasına ekler."""
    os.makedirs(cikti_dizini, exist_ok=True)
    yol = os.path.join(cikti_dizini, dosya_adi)
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    blok = [f"=== {betik_adi} ({zaman}) ==="] + [f"- {s}" for s in satirlar] + [""]
    metin = "\n".join(blok)
    print(metin)
    with open(yol, "a", encoding="utf-8") as f:
        f.write(metin + "\n")
    return yol


def add_scale_and_north(ax: plt.Axes, bounds: tuple[float, float, float, float]) -> None:
    """Haritaya ölçek çubuğu (m) ve kuzey oku ekler."""
    minx, miny, maxx, maxy = bounds
    w = max(maxx - minx, 1.0)
    h = max(maxy - miny, 1.0)

    # Ölçek çubuğu (sağ alt)
    target = w * 0.2
    step = 100.0
    for cand in (50.0, 100.0, 200.0, 250.0, 500.0, 1000.0):
        if abs(cand - target) < abs(step - target):
            step = cand
    x0 = maxx - w * 0.06 - step
    y0 = miny + h * 0.05
    ax.plot([x0, x0 + step], [y0, y0], color="black", linewidth=2.5, zorder=20)
    ax.plot([x0, x0], [y0 - h * 0.01, y0 + h * 0.01], color="black", linewidth=1.5, zorder=20)
    ax.plot([x0 + step, x0 + step], [y0 - h * 0.01, y0 + h * 0.01], color="black", linewidth=1.5, zorder=20)
    ax.text(x0 + step / 2.0, y0 + h * 0.018, f"{int(step)} m", ha="center", va="bottom", fontsize=8, fontweight="bold", zorder=20)

    # Kuzey oku (sağ üst)
    nx = maxx - w * 0.06
    ny = maxy - h * 0.11
    arr = FancyArrowPatch((nx, ny), (nx, ny + h * 0.06), arrowstyle="-|>", mutation_scale=12, linewidth=1.8, color="black", zorder=20)
    ax.add_patch(arr)
    ax.text(nx, ny + h * 0.068, "K", ha="center", va="bottom", fontsize=9, fontweight="bold", zorder=20)
