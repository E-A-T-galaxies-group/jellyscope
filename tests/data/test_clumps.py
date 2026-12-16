"""Tests for clump catalog."""

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from astropy.io import fits
from astropy.wcs import WCS

from jellyscope.data.data_store import DataStore
from jellyscope.data.model.clumps import ClumpProperties


@pytest.mark.usefixtures("store")
class TestClumps:
    @pytest.fixture(autouse=True)
    def setup(self, store: DataStore):
        self.store: DataStore = store
        self.clumps = store.get_dataset("J1").clumps

    def test_clump_count(self):
        assert len(self.clumps.list_clumps()) == 90

    def test_clump_properties(self):
        cid: int = 5
        c: ClumpProperties = self.clumps.get_clump_by_id(cid)
        assert c.clump_id == cid
        assert c.area_pix == 27
        assert c.component == "tail"
        # New IC schema — the ``inside`` field isn't provided.
        assert c.inside is None

    def test_pixel_mask(self):
        cid: int = 5
        c: ClumpProperties = self.clumps.get_clump_by_id(cid)
        mask: np.ndarray = self.clumps.get_pixel_mask(cid)
        assert mask.shape == (293, 386)
        assert mask.dtype == bool
        assert mask.sum() == c.area_pix

    def test_clump_at_pixel(self):
        # Clump 5 centroid is near (329.2, 151.4); pixel (329, 151) is inside its mask.
        cid: int = self.clumps.get_clump_id_at_pixel(329, 151)
        assert cid == 5

    def test_no_clump_at_empty_pixel(self):
        cid: int = self.clumps.get_clump_id_at_pixel(0, 0)
        assert cid is None
        assert not self.clumps.is_ambiguous_pixel(0, 0)

    def test_ambiguous_pixel_is_not_assigned(self):
        assert self.clumps.get_clump_id_at_pixel(82, 267) is None
        assert self.clumps.is_ambiguous_pixel(82, 267)

    def test_boundary_coords(self):
        boundary: list[tuple[float, float]] = self.clumps.get_boundary_coords(5)
        assert len(boundary) >= 3
        # start == end
        assert boundary[0] == boundary[-1]

    def test_filter_by_component(self):
        disk: list[ClumpProperties] = self.clumps.filter_clumps(component="disk")
        outside: list[ClumpProperties] = self.clumps.filter_clumps(component="tail")
        for c in disk:
            logging.info(c.component)
        assert all(c.component == "disk" for c in disk)
        assert all(c.component == "tail" for c in outside)
        # Every clump in this dataset is either disk or tail.
        assert len(disk) + len(outside) == 90

    def test_filter_by_inside_excludes_none(self):
        # New IC schema has no ``inside`` column → every clump is None →
        # both filter polarities must return an empty list.
        assert self.clumps.filter_clumps(inside=True) == []
        assert self.clumps.filter_clumps(inside=False) == []

    def test_pixel_out_of_bounds(self):
        assert self.clumps.get_clump_id_at_pixel(-1, -1) is None
        assert self.clumps.get_clump_id_at_pixel(9999, 9999) is None

    def test_boundary_cache_hit(self):
        b1 = self.clumps.get_boundary_coords(5)
        b2 = self.clumps.get_boundary_coords(5)
        assert b1 is b2

    def test_get_all_boundaries(self):
        boundaries = self.clumps.get_all_boundaries()
        assert len(boundaries.keys()) == 90

    def test_small_clump_boundary(self, tmp_path):
        import pandas as pd

        from jellyscope.data.model.clumps import ClumpCatalog

        props_df = pd.DataFrame(
            [
                {
                    "clump_id": 99,
                    "area_pix": 2,
                    "area_arcsec2": 0.1,
                    "r_eff_arcsec": 0.05,
                    "x0": 5.0,
                    "y0": 5.0,
                    "area_kpc2": 0.01,
                    "r_eff_kpc": 0.005,
                    "inside": True,
                    "component": "disk",
                }
            ]
        )

        pixels_df = pixels_df = pd.DataFrame(
            [{"clump_id": 99, "x": 5, "y": 5}, {"clump_id": 99, "x": 6, "y": 5}]
        )
        props_df.to_csv(tmp_path / "props.csv", index=False)
        pixels_df.to_csv(tmp_path / "pixels.csv", index=False)

        catalog = ClumpCatalog(tmp_path / "props.csv", tmp_path / "pixels.csv", (10, 10))
        boundary = catalog.get_boundary_coords(99)
        assert len(boundary) >= 2
        assert boundary[0] == boundary[-1]

    def test_qhull_error_fallback(self):
        from copy import copy
        from unittest.mock import patch

        from scipy.spatial import QhullError

        # Exercise the legacy fallback on an isolated catalog cache.
        catalog = copy(self.clumps)
        catalog._boundaries = {}
        with patch("jellyscope.data.model.clumps.ConvexHull", side_effect=QhullError("mock")):
            boundary = catalog.get_boundary_coords(5)
            assert len(boundary) >= 2
            assert boundary[0] == boundary[-1]

    def test_skycoords_attached(self):
        # DataStore attaches RA/Dec on load when WCS is celestial.
        coords = self.clumps.centroid_skycoords()
        assert coords is not None
        assert len(coords) == 90

        for c in self.clumps.list_clumps():
            assert c.ra_deg is not None
            assert c.dec_deg is not None
            assert -90.0 <= c.dec_deg <= 90.0
            assert 0.0 <= c.ra_deg <= 360.0


def test_new_schema_loads(tmp_path):
    """New IC schema (mass/sfr_avg/...) lacks r_eff_arcsec, r_eff_kpc, inside.

    Loader must accept the reduced column set and leave the missing fields
    as ``None`` on the resulting ClumpProperties.
    """
    import pandas as pd

    from jellyscope.data.model.clumps import ClumpCatalog

    props_df = pd.DataFrame(
        [
            {
                "clump_id": 1,
                "mass": 8.5,
                "logzsol": -0.3,
                "dust2": 0.1,
                "tage": 0.4,
                "gas_logu": -2.5,
                "area_kpc2": 0.02,
                "component": "disk",
                "sfr_avg": 0.005,
                "ssfr_avg": 1.6e-10,
                "area_pix": 5,
                "area_arcsec2": 0.2,
                "x0": 3.0,
                "y0": 3.0,
                "ra0": 3.6,
                "dec0": -30.4,
            }
        ]
    )
    pixels_df = pd.DataFrame([{"clump_id": 1, "x": 3, "y": 3}, {"clump_id": 1, "x": 4, "y": 3}])
    props_df.to_csv(tmp_path / "props.csv", index=False)
    pixels_df.to_csv(tmp_path / "pixels.csv", index=False)

    catalog = ClumpCatalog(tmp_path / "props.csv", tmp_path / "pixels.csv", (10, 10))
    c = catalog.get_clump_by_id(1)

    # Legacy-only fields absent → None.
    assert c.r_eff_arcsec is None
    assert c.r_eff_kpc is None
    assert c.inside is None
    # New schema fields populated.
    assert c.mass == pytest.approx(8.5)
    assert c.sfr_avg == pytest.approx(0.005)
    assert c.ssfr_avg == pytest.approx(1.6e-10)
    assert c.logzsol == pytest.approx(-0.3)

    # ``inside`` filter must exclude None-valued clumps under either polarity.
    assert catalog.filter_clumps(inside=True) == []
    assert catalog.filter_clumps(inside=False) == []


def test_catalog_sky_columns_match_zero_based_wcs():
    # The original catalog rounds sky coordinates to six significant digits.
    for root in sorted(Path("data").iterdir()):
        props_path = root / "clumps_properties.csv"
        fits_path = root / "cut_datacube_nircam.fits"
        if not (root.is_dir() and props_path.exists() and fits_path.exists()):
            continue
        props = pd.read_csv(props_path)
        with fits.open(fits_path) as hdul:
            sky = WCS(hdul[0].header, naxis=2).pixel_to_world(
                props["x0"].to_numpy(), props["y0"].to_numpy()
            )
        assert np.allclose(sky.ra.deg, props["ra_deg"].to_numpy(), rtol=0, atol=0.0005)
        assert np.allclose(sky.dec.deg, props["dec_deg"].to_numpy(), rtol=0, atol=0.00005)
