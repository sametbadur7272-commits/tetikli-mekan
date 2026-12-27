# -*- coding: utf-8 -*-
"""Alan dışı (Ankara çevresi) sahte test verisi üretici — final öncesi test_verisi/ silinecek."""
import os
import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Polygon, box

OUT = os.path.dirname(os.path.abspath(__file__))

# Alan dışı merkez: 39.92, 32.85 (Ankara) -> H3 res10 merkez + 6 komşu = 7 hücre
center = h3.latlng_to_cell(39.92, 32.85, 10)
cells = sorted(list(h3.grid_disk(center, 1)))

rows = []
for idx, hid in enumerate(cells):
    b = h3.cell_to_boundary(hid)  # (lat, lon)
    poly = Polygon([(lon, lat) for lat, lon in b])
    rows.append({"h3_id": hid, "mahalle": "Test_Mahalle" if idx < 5 else "Vali Rahmi Bey", "bos_bayrak": 1 if idx == 0 else 0, "geometry": poly})

gdf_4326 = gpd.GeoDataFrame(rows, crs="EPSG:4326")
gdf = gdf_4326.to_crs("EPSG:5253")
gdf["alan_ha"] = np.round(gdf.geometry.area / 10000.0, 4)
gdf.to_file(os.path.join(OUT, "test_hucreler.gpkg"), layer="aday_test", driver="GPKG")

# Sahte binalar (her hücre merkezine küçük kutu)
b_rows = []
for i, r in gdf.iterrows():
    cx, cy = r.geometry.centroid.x, r.geometry.centroid.y
    sz = 12.0 + i * 2.0
    b_rows.append({"osm_id": f"b_{i}", "geometry": box(cx - sz, cy - sz, cx + sz, cy + sz)})
gpd.GeoDataFrame(b_rows, crs="EPSG:5253").to_file(os.path.join(OUT, "test_binalar.gpkg"), layer="binalar", driver="GPKG")

# Sahte yollar
minx, miny, maxx, maxy = gdf.total_bounds
y_rows = [
    {"osm_id": "y_1", "highway": "residential", "geometry": LineString([(minx, (miny + maxy) / 2), (maxx, (miny + maxy) / 2)])},
    {"osm_id": "y_2", "highway": "secondary", "geometry": LineString([((minx + maxx) / 2, miny), ((minx + maxx) / 2, maxy)])},
]
gpd.GeoDataFrame(y_rows, crs="EPSG:5253").to_file(os.path.join(OUT, "test_yollar.gpkg"), layer="yollar", driver="GPKG")

# Sahte yeşil alan CSV
pd.DataFrame({
    "h3_id": gdf["h3_id"],
    "genis_yesil_oran": np.linspace(0.05, 0.30, len(gdf)),
}).to_csv(os.path.join(OUT, "test_yesil.csv"), index=False)

# Sahte DEM (kuzeyden güneye eğimli) ve akış birikimi rasterı
pad = 100.0
res = 10.0
x0, y1 = minx - pad, maxy + pad
cols = int(np.ceil((maxx + pad - x0) / res))
rows_r = int(np.ceil((y1 - (miny - pad)) / res))
yy, xx = np.mgrid[0:rows_r, 0:cols]
dem_arr = (120.0 - yy * 0.5 + np.abs(xx - cols / 2.0) * 0.2).astype(np.float32)
akis_arr = (10.0 + yy * 5.0).astype(np.float32)
transform = from_origin(x0, y1, res, res)

for fn, arr in [("test_dem.tif", dem_arr), ("test_akis.tif", akis_arr)]:
    with rasterio.open(os.path.join(OUT, fn), "w", driver="GTiff", height=rows_r, width=cols, count=1, dtype="float32", crs="EPSG:5253", transform=transform) as dst:
        dst.write(arr, 1)

print("SAHTE_TEST_VERISI_HAZIR:", len(gdf), "hucre")
