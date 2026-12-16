"""Legacy CSV catalogs retain selection, outlines and optional WCS behavior."""

import numpy as np
import pandas as pd
import pytest
from astropy.io import fits
from astropy.wcs import WCS

from jellyscope.config import JellyscopeConfig
from jellyscope.data.data_store import DEFAULT_DATASET, DataStore
from jellyscope.data.model.clumps import ClumpProperties


@pytest.mark.parametrize("celestial", [True, False])
def test_legacy_csv_selection_and_outlines(tmp_path, celestial):
    header = fits.Header()
    if celestial:
        wcs = WCS(naxis=2)
        wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
        wcs.wcs.crval = [3.6, -30.4]
        wcs.wcs.crpix = [3, 3]
        wcs.wcs.cdelt = [-0.02 / 3600, 0.02 / 3600]
        header = wcs.to_header()
    header["FILTER1"] = "F090W"
    fits.PrimaryHDU(np.ones((1, 5, 5)), header=header).writeto(
        tmp_path / "cut_datacube_nircam.fits"
    )
    props = [
        ClumpProperties(
            clump_id=cid,
            area_pix=3,
            area_arcsec2=0.1,
            area_kpc2=0.2,
            x0=1,
            y0=1,
            component="disk" if cid == 1 else "outside",
            inside=cid == 1,
        ).model_dump()
        for cid in [1, 2]
    ]
    pd.DataFrame(props).to_csv(tmp_path / "clumps_properties.csv", index=False)
    points = {1: [(1, 1), (2, 1), (1, 2)], 2: [(1, 1), (2, 2), (3, 3)]}
    pd.DataFrame(
        [{"clump_id": cid, "x": x, "y": y} for cid, coords in points.items() for x, y in coords]
    ).to_csv(tmp_path / "clumps_pixels.csv", index=False)
    store = DataStore(JellyscopeConfig(data_dir=tmp_path))
    clumps = store.get_dataset(DEFAULT_DATASET).clumps
    assert clumps.get_clump_id_at_pixel(1, 1) is None
    assert clumps.is_ambiguous_pixel(1, 1)
    assert clumps.get_clump_id_at_pixel(2, 1) == 1
    assert clumps.get_clump_id_at_pixel(2, 2) == 2
    assert [c.clump_id for c in clumps.filter_clumps(inside=True)] == [1]
    assert [c.clump_id for c in clumps.filter_clumps(component="outside")] == [2]
    for cid, coords in points.items():
        boundary = clumps.get_boundary_coords(cid)
        assert boundary[0] == boundary[-1]
        assert set(boundary) == set(coords)
    if celestial:
        assert clumps.get_clump_by_id(1).ra_deg is not None
        assert len(clumps.centroid_skycoords()) == 2
    else:
        assert clumps.get_clump_by_id(1).ra_deg is None
        assert clumps.centroid_skycoords() is None
