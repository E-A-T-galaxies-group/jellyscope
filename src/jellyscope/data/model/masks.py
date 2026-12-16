"""Read detection-grid GeoJSON polygons without changing their outlines."""

import json
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd


def read_pixel_polygons(
    path: Path, shape: tuple[int, int]
) -> tuple[pd.DataFrame, dict[int, list[tuple[float, float]]]]:
    """Rasterize pixel centres, retaining the supplied (possibly concave) boundary."""
    collection = json.loads(path.read_text())
    rows: list[pd.DataFrame] = []
    boundaries: dict[int, list[tuple[float, float]]] = {}
    ny, nx = shape
    for feature in collection["features"]:
        cid = int(feature["properties"]["clump_id"])
        geometry = feature["geometry"]
        if geometry["type"] != "Polygon" or len(geometry["coordinates"]) != 1:
            raise ValueError(f"Clump {cid}: expected a single polygon without holes")
        if cid in boundaries:
            raise ValueError(f"Duplicate clump polygon: {cid}")
        ring = np.asarray(geometry["coordinates"][0], dtype=float)
        if len(ring) < 4 or not np.isfinite(ring).all() or not np.array_equal(ring[0], ring[-1]):
            raise ValueError(f"Clump {cid}: invalid or unclosed polygon")
        boundaries[cid] = [(float(x), float(y)) for x, y in ring]
        xmin = max(0, int(np.ceil(ring[:, 0].min())))
        xmax = min(nx - 1, int(np.floor(ring[:, 0].max())))
        ymin = max(0, int(np.ceil(ring[:, 1].min())))
        ymax = min(ny - 1, int(np.floor(ring[:, 1].max())))
        xs, ys = np.meshgrid(np.arange(xmin, xmax + 1), np.arange(ymin, ymax + 1))
        inside = np.zeros(xs.shape, dtype=bool)
        # Even-odd ray casting at integer pixel centres; marching-squares
        # contours lie between these centres on the detection grid.
        for (x1, y1), (x2, y2) in pairwise(ring):
            if y1 != y2:
                crosses = (y1 > ys) != (y2 > ys)
                inside ^= crosses & (xs < (x2 - x1) * (ys - y1) / (y2 - y1) + x1)
        rows.append(pd.DataFrame({"clump_id": cid, "x": xs[inside], "y": ys[inside]}))
    pixels = (
        pd.concat(rows, ignore_index=True)
        if rows
        else pd.DataFrame(columns=["clump_id", "x", "y"])
    )
    return pixels, boundaries
