"""Scientific parity with the final paper catalog and detection masks."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from jellyscope.data.model.clumps import ClumpCatalog, ClumpProperties
from jellyscope.data.model.masks import read_pixel_polygons
from jellyscope.visualization.properties_panel import format_clump_properties
from scripts.import_jelly_clumps import PROPERTIES


def test_final_sample_and_catalog_values(store):
    catalog = pd.read_csv("data/clumps.csv", keep_default_na=False).set_index("ID")
    assert store.list_datasets() == [f"J{i}" for i in range(1, 16)]
    assert len(catalog) == 867
    imported = []
    for name in store.list_datasets():
        ds = store.get_dataset(name)
        assert ds.list_datacubes() == ["nircam", "nircam_matched"]
        for clump in ds.clumps.list_clumps():
            imported.append(clump.id)
            row = catalog.loc[clump.id]
            for column, attr in PROPERTIES.items():
                value = getattr(clump, attr)
                if column in {"ID", "Galaxy", "Cluster"}:
                    assert value == (clump.id if column == "ID" else row[column])
                else:
                    assert value == pytest.approx(float(row[column]))
            assert clump.component == row["Component"]
            assert clump.sfr_upper_limit == (row["l_logSFR"] == "<")
            assert clump.ssfr_upper_limit == (row["l_logsSFR"] == "<")
            assert int(ds.clumps.get_pixel_mask(clump.clump_id).sum()) == clump.area_pix
    assert set(imported) == set(catalog.index)
    assert len(imported) == len(catalog)


def test_original_boundaries_and_sky_projection(store):
    for name in store.list_datasets():
        root = Path("data") / name
        pixels = json.loads((root / "clumps_pixels.geojson").read_text())["features"]
        sky = {
            feature["properties"]["ID"]: feature
            for feature in json.loads((root / "clumps_sky.geojson").read_text())["features"]
        }
        ds = store.get_dataset(name)
        for feature in pixels:
            cid = feature["properties"]["clump_id"]
            ring = feature["geometry"]["coordinates"][0]
            assert ds.clumps.get_boundary_coords(cid) == [tuple(point) for point in ring]
            points = np.asarray(ring)
            expected = np.asarray(sky[feature["properties"]["ID"]]["geometry"]["coordinates"][0])
            for cube in ds.datacubes.values():
                ra, dec = cube.wcs.pixel_to_world_values(points[:, 0], points[:, 1])
                np.testing.assert_allclose(
                    np.column_stack([ra, dec]), expected, rtol=0, atol=1e-10
                )


def test_sfr_upper_limits_are_displayed(store):
    clumps = [c for ds in store.datasets.values() for c in ds.clumps.list_clumps()]
    limited = [c for c in clumps if c.sfr_upper_limit]
    assert limited
    for clump in limited:
        values = {e.label: e.value for e in format_clump_properties(clump).entries}
        assert values["log SFR (M☉/yr)"].startswith("< ")
        assert values["log sSFR (yr⁻¹)"].startswith("< ")


def _write_polygons(path, features):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


def _feature(ring):
    return {
        "properties": {"clump_id": 7},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


def test_concave_mask_does_not_fill_in_missing_pixels(tmp_path):
    ring = [[0.5, 0.5], [3.5, 0.5], [3.5, 1.5], [1.5, 1.5], [1.5, 3.5], [0.5, 3.5], [0.5, 0.5]]
    path = tmp_path / "pixels.geojson"
    _write_polygons(path, [_feature(ring)])
    pixels, boundaries = read_pixel_polygons(path, (5, 5))
    assert set(zip(pixels.x, pixels.y, strict=True)) == {(1, 1), (2, 1), (3, 1), (1, 2), (1, 3)}
    assert boundaries[7] == [tuple(point) for point in ring]


@pytest.mark.parametrize("invalid", ["open", "nonfinite", "holes", "multipolygon", "duplicate"])
def test_invalid_polygons_rejected(tmp_path, invalid):
    feature = _feature([[0.5, 0.5], [1.5, 0.5], [1.5, 1.5], [0.5, 0.5]])
    if invalid == "open":
        feature["geometry"]["coordinates"][0].pop()
    elif invalid == "nonfinite":
        feature["geometry"]["coordinates"][0][1][0] = float("nan")
    elif invalid == "holes":
        feature["geometry"]["coordinates"].append(feature["geometry"]["coordinates"][0])
    elif invalid == "multipolygon":
        feature["geometry"]["type"] = "MultiPolygon"
    path = tmp_path / "invalid.geojson"
    _write_polygons(path, [feature, feature] if invalid == "duplicate" else [feature])
    with pytest.raises(ValueError, match=r"polygon|Polygon"):
        read_pixel_polygons(path, (3, 3))


def test_empty_legacy_mask_boundary(tmp_path):
    props = ClumpProperties(
        clump_id=1, area_pix=0, area_arcsec2=0, area_kpc2=0, x0=1, y0=1, component="disk"
    )
    pd.DataFrame([props.model_dump()]).to_csv(tmp_path / "props.csv", index=False)
    pd.DataFrame(columns=["clump_id", "x", "y"]).to_csv(tmp_path / "pixels.csv", index=False)
    catalog = ClumpCatalog(tmp_path / "props.csv", tmp_path / "pixels.csv", (3, 3))
    assert catalog.get_boundary_coords(1) == []


@pytest.mark.parametrize("mismatch", ["identifiers", "area"])
def test_catalog_mask_mismatch_rejected(tmp_path, mismatch):
    props = pd.read_csv("data/J1/clumps_properties.csv")
    if mismatch == "identifiers":
        props.loc[0, "clump_id"] = 999
    else:
        props.loc[0, "area_pix"] += 1
    props.to_csv(tmp_path / "props.csv", index=False)
    with pytest.raises(ValueError, match=r"IDs do not match|pixel count differs"):
        ClumpCatalog(tmp_path / "props.csv", "data/J1/clumps_pixels.geojson", (293, 386))


def test_legacy_sed_properties_keep_their_units():
    clump = ClumpProperties(
        clump_id=1,
        area_pix=1,
        area_arcsec2=0.1,
        area_kpc2=0.1,
        x0=0,
        y0=0,
        component="disk",
        inside=True,
        mass=1e6,
        sfr_avg=0.1,
        ssfr_avg=1e-7,
        logzsol=-0.3,
        dust2=0.2,
        tage=0.4,
        gas_logu=-2.5,
    )
    values = {e.label: e.value for e in format_clump_properties(clump).entries}
    assert values["log M★ (M☉)"] == "6.000"
    assert values["Age (Gyr)"] == "0.400"
    assert values["SFR (M☉/yr)"] == "0.1000"
    assert values["Inside disk"] == "Yes"
    clump.inside = False
    assert (
        next(e.value for e in format_clump_properties(clump).entries if e.label == "Inside disk")
        == "No"
    )
