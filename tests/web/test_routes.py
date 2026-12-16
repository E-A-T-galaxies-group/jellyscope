"""Tests for REST API routes."""

from http import HTTPStatus

import pytest

DS = "J1"
BASE = f"/api/datasets/{DS}"


def test_index_page(client):
    resp = client.get("/")
    assert resp.status_code == HTTPStatus.OK
    assert b"Jellyscope" in resp.content


def test_list_datasets(client):
    resp = client.get("/api/datasets")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert DS in data["datasets"]
    assert data["default"] == DS


def test_unknown_dataset_404(client):
    resp = client.get("/api/datasets/does_not_exist/datacubes")
    assert resp.status_code == HTTPStatus.NOT_FOUND


def test_list_datacubes(client):
    resp = client.get(f"{BASE}/datacubes")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert "nircam" in data["datacubes"]


def test_list_filters(client):
    resp = client.get(f"{BASE}/filters/nircam")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert len(data["filters"]) == 9


def test_viewer_figure(client):
    resp = client.get(f"{BASE}/viewer/nircam/7")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert "figure" in data
    assert len(data["figure"]["data"]) > 0


def test_single_viewer_accepts_requested_colorscale(client):
    resp = client.get(f"{BASE}/viewer/nircam/7?colorscale=Inferno")
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()["figure"]["data"][0]["colorscale"] == "Inferno"


def test_list_clumps(client):
    resp = client.get(f"{BASE}/clumps")
    data = resp.json()
    assert len(data["clumps"]) == 90

    resp = client.get(f"{BASE}/clumps?component=disk")
    data = resp.json()
    assert all(c["component"] == "disk" for c in data["clumps"])


def test_get_clump_detail(client):
    resp = client.get(f"{BASE}/clumps/5")
    data = resp.json()
    assert "properties" in data
    assert "boundary" in data
    assert isinstance(data["properties"]["entries"], list)
    assert len(data["properties"]["entries"]) > 0


def test_pixel_clump_lookup(client):
    # Clump 5 in J1 covers pixel (329, 151).
    resp = client.get(f"{BASE}/pixel/329/151/clump")
    data = resp.json()
    assert data["clump_id"] == 5
    assert data["ambiguous"] is False


def test_ambiguous_pixel_lookup(client):
    resp = client.get(f"{BASE}/pixel/82/267/clump")
    assert resp.status_code == HTTPStatus.OK
    assert resp.json() == {"clump_id": None, "ambiguous": True}


def test_list_clumps_with_inside_filter_returns_empty_for_new_schema(client):
    # New IC schema has no ``inside`` column → inside filter excludes all clumps.
    resp = client.get(f"{BASE}/clumps?inside=true")
    assert resp.json()["clumps"] == []
    resp = client.get(f"{BASE}/clumps?inside=false")
    assert resp.json()["clumps"] == []


def test_viewer_all_nan():
    from unittest.mock import patch

    import numpy as np

    nan_slice = np.full((146, 192), np.nan)
    with patch("jellyscope.visualization.image_viewer.DataCube") as _:
        from jellyscope.visualization.image_viewer import _normalize_stretch

        result = _normalize_stretch(nan_slice)
        assert result.shape == (146, 192)


def test_viewer_stretch_lupton_asinh(client):
    resp = client.get(f"{BASE}/viewer/nircam/7?stretch=lupton_asinh")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert "figure" in data
    assert len(data["figure"]["data"]) > 0


def test_viewer_stretch_default_is_log(client):
    resp_default = client.get(f"{BASE}/viewer/nircam/7")
    resp_log = client.get(f"{BASE}/viewer/nircam/7?stretch=log")
    assert resp_default.status_code == HTTPStatus.OK
    assert resp_log.status_code == HTTPStatus.OK
    assert resp_default.json() == resp_log.json()


def test_rgb_viewer_figure(client):
    resp = client.get(f"{BASE}/viewer/nircam/rgb?r=7&g=4&b=1")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    assert "figure" in data
    assert data["r_filter"] == "F200W"
    assert data["g_filter"] == "F150W"
    assert data["b_filter"] == "F090W"
    assert data["figure"]["data"][0]["type"] == "heatmap"
    assert "images" in data["figure"]["layout"]


def test_rgb_viewer_with_softening(client):
    resp = client.get(f"{BASE}/viewer/nircam/rgb?r=7&g=4&b=1&softening=12.0")
    assert resp.status_code == HTTPStatus.OK


def test_viewer_invalid_stretch(client):
    resp = client.get(f"{BASE}/viewer/nircam/7?stretch=invalid")
    assert resp.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_rgb_viewer_invalid_channel(client):
    resp = client.get(f"{BASE}/viewer/nircam/rgb?r=999&g=7&b=0")
    assert resp.status_code == HTTPStatus.BAD_REQUEST


def test_viewer_invalid_channel_index(client):
    resp = client.get(f"{BASE}/viewer/nircam/999")
    assert resp.status_code == HTTPStatus.BAD_REQUEST


def test_clump_separations(client):
    resp = client.get(f"{BASE}/clumps/separations")
    assert resp.status_code == HTTPStatus.OK
    data = resp.json()
    n = 90
    assert len(data["pairs"]) == n * (n - 1) // 2
    assert data["distance_mpc"] is None
    for pair in data["pairs"]:
        assert pair["clump_a"] < pair["clump_b"]
        assert pair["sep_arcsec"] > 0
        assert pair["sep_pc"] is None


def test_clump_separations_matches_skycoord(client):
    from jellyscope.data.data_store import DataStore

    clumps = DataStore.get().get_dataset(DS).clumps
    coords = clumps.centroid_skycoords()
    ids = [c.clump_id for c in clumps.list_clumps()]
    expected = coords[ids.index(5)].separation(coords[ids.index(6)]).arcsec
    resp = client.get(f"{BASE}/clumps/separations")
    pair = next(p for p in resp.json()["pairs"] if p["clump_a"] == 5 and p["clump_b"] == 6)
    assert pair["sep_arcsec"] == pytest.approx(expected, abs=1e-10)


def test_clump_detail_has_radec(client):
    resp = client.get(f"{BASE}/clumps/5")
    entries = resp.json()["properties"]["entries"]
    by_label = {e["label"]: e["value"] for e in entries}
    assert "RA (deg)" in by_label
    assert "Dec (deg)" in by_label
    assert by_label["RA (deg)"] != "—"
    assert by_label["Dec (deg)"] != "—"


def test_new_schema_dataset_returns_null_inside(client):
    """J1 uses the new IC schema (no ``inside`` column)."""
    resp = client.get("/api/datasets/J1/clumps")
    assert resp.status_code == HTTPStatus.OK
    clumps = resp.json()["clumps"]
    assert clumps  # sanity
    assert all(c["inside"] is None for c in clumps)


def test_new_schema_dataset_detail_has_sed_rows(client):
    """Final-paper clump detail preserves physical values and geometric radii."""
    resp = client.get("/api/datasets/J1/clumps")
    first_id = resp.json()["clumps"][0]["clump_id"]

    detail = client.get(f"/api/datasets/J1/clumps/{first_id}")
    assert detail.status_code == HTTPStatus.OK
    by_label = {e["label"]: e["value"] for e in detail.json()["properties"]["entries"]}
    assert by_label["Inside disk"] == "—"
    assert by_label["R_eff (arcsec)"] == "0.0586"
    assert by_label["R_eff (kpc)"] == "0.2624"
    assert "log M★ (M☉)" in by_label
    assert by_label["log M★ (M☉)"] == "5.166"
    assert by_label["ID"] == "J1-005"
    assert by_label["Galaxy"] == "J1"
    assert by_label["Cluster"] == "A2744"
    assert by_label["Age (Myr)"] == "101.094"
    assert by_label["Z (Z☉)"] == "1.053"
    assert by_label["A_V (mag)"] == "0.054"
    assert by_label["log SFR (M☉/yr)"] == "-3.015"
    assert by_label["log sSFR (yr⁻¹)"] == "-8.157"
