"""
Clump Catalog Module
--------------------
Handles the representation, spatial mapping, and geometric boundaries
of detected clumps (e.g., star-forming regions in a galaxy).
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
from astropy.wcs import WCS
from pydantic import BaseModel
from scipy.spatial import ConvexHull, QhullError

from jellyscope.data.model.coordinates import pixel_to_skycoord
from jellyscope.data.model.masks import read_pixel_polygons

logger = logging.getLogger(__name__)


class ClumpProperties(BaseModel):
    """Physical and geometric metadata of a single clump."""

    clump_id: int
    area_pix: int
    area_arcsec2: float
    x0: float
    y0: float
    area_kpc2: float
    component: str
    r_eff_arcsec: float | None = None
    r_eff_kpc: float | None = None
    inside: bool | None = None
    mass: float | None = None
    logzsol: float | None = None
    dust2: float | None = None
    tage: float | None = None
    gas_logu: float | None = None
    sfr_avg: float | None = None
    ssfr_avg: float | None = None
    ra_deg: float | None = None
    dec_deg: float | None = None
    id: str | None = None
    galaxy: str | None = None
    cluster: str | None = None
    log_mass: float | None = None
    age_myr: float | None = None
    metallicity_solar: float | None = None
    av_mag: float | None = None
    log_sfr: float | None = None
    log_ssfr: float | None = None
    sfr_upper_limit: bool | None = None
    ssfr_upper_limit: bool | None = None


class ClumpCatalog:
    """Manages the clump catalog: properties, pixel masks and boundaries."""

    def __init__(
        self,
        properties_path: Path | str,
        pixels_path: Path | str,
        spatial_shape: tuple[int, int],
    ) -> None:
        """Initializes the catalog by loading CSV data and pre-computing spatial maps.

        Args:
            properties_path: Path to CSV containing ClumpProperties data.
            pixels_path: Pixel assignments CSV or detection-grid polygons GeoJSON.
            spatial_shape: The (height, width) of the original observation/datacube.
        """
        self.shape: tuple[int, int] = spatial_shape
        self.ny, self.nx = spatial_shape

        # 1. Load summary properties
        props_df = pd.read_csv(properties_path)
        self.clumps: dict[int, ClumpProperties] = {}

        def _opt_float(row: pd.Series, key: str) -> float | None:
            if key not in row.index:
                return None
            v = row[key]
            return None if pd.isna(v) else float(v)

        def _opt_bool(row: pd.Series, key: str) -> bool | None:
            if key not in row.index:
                return None
            v = row[key]
            return None if pd.isna(v) else bool(v)

        for _, row in props_df.iterrows():
            cid = int(row["clump_id"])
            self.clumps[cid] = ClumpProperties(
                clump_id=cid,
                area_pix=int(row["area_pix"]),
                area_arcsec2=float(row["area_arcsec2"]),
                x0=float(row["x0"]),
                y0=float(row["y0"]),
                area_kpc2=float(row["area_kpc2"]),
                component=str(row["component"]),
                r_eff_arcsec=_opt_float(row, "r_eff_arcsec"),
                r_eff_kpc=_opt_float(row, "r_eff_kpc"),
                inside=_opt_bool(row, "inside"),
                mass=_opt_float(row, "mass"),
                logzsol=_opt_float(row, "logzsol"),
                dust2=_opt_float(row, "dust2"),
                tage=_opt_float(row, "tage"),
                gas_logu=_opt_float(row, "gas_logu"),
                sfr_avg=_opt_float(row, "sfr_avg"),
                ssfr_avg=_opt_float(row, "ssfr_avg"),
                ra_deg=_opt_float(row, "ra_deg"),
                dec_deg=_opt_float(row, "dec_deg"),
                id=str(row["id"]) if "id" in row.index else None,
                galaxy=str(row["galaxy"]) if "galaxy" in row.index else None,
                cluster=str(row["cluster"]) if "cluster" in row.index else None,
                log_mass=_opt_float(row, "log_mass"),
                age_myr=_opt_float(row, "age_myr"),
                metallicity_solar=_opt_float(row, "metallicity_solar"),
                av_mag=_opt_float(row, "av_mag"),
                log_sfr=_opt_float(row, "log_sfr"),
                log_ssfr=_opt_float(row, "log_ssfr"),
                sfr_upper_limit=_opt_bool(row, "sfr_upper_limit"),
                ssfr_upper_limit=_opt_bool(row, "ssfr_upper_limit"),
            )

        # 2. Load and map pixel-level data
        # Source polygons are cached unchanged; legacy CSV boundaries are computed lazily.
        self._boundaries: dict[int, list[tuple[float, float]]] = {}
        if Path(pixels_path).suffix == ".geojson":
            pixels_df, self._boundaries = read_pixel_polygons(Path(pixels_path), spatial_shape)
            if set(self._boundaries) != set(self.clumps):
                raise ValueError("Catalog and GeoJSON clump IDs do not match")
        else:
            pixels_df = pd.read_csv(pixels_path)
        self._pixels_masks: dict[int, np.ndarray] = {}
        # _clump_map is a 2D grid where each cell contains the ID of the clump occupying it.
        self._clump_map = np.full(spatial_shape, -1, dtype=np.int32)
        self._ambiguous_pixels: set[tuple[int, int]] = set()

        all_xs = pixels_df["x"].to_numpy(dtype=np.int64)
        all_ys = pixels_df["y"].to_numpy(dtype=np.int64)
        all_cids = pixels_df["clump_id"].to_numpy(dtype=np.int64)
        in_bounds = (all_xs >= 0) & (all_xs < self.nx) & (all_ys >= 0) & (all_ys < self.ny)

        for cid in self.clumps:
            sel = in_bounds & (all_cids == cid)
            xs_cid = all_xs[sel]
            ys_cid = all_ys[sel]
            mask = np.zeros(spatial_shape, dtype=bool)
            mask[ys_cid, xs_cid] = True
            for x, y in zip(xs_cid, ys_cid, strict=True):
                current = self._clump_map[y, x]
                if current == -1:
                    self._clump_map[y, x] = cid
                elif current >= 0 and current != cid:
                    self._ambiguous_pixels.add((int(x), int(y)))
                    self._clump_map[y, x] = -2
            self._pixels_masks[cid] = mask
            if self._boundaries and int(mask.sum()) != self.clumps[cid].area_pix:
                raise ValueError(f"Clump {cid}: polygon pixel count differs from catalog area")

        # Populated by ``attach_skycoords`` when a celestial WCS is available.
        self._centroid_skycoords: SkyCoord | None = None

    def get_clump_by_id(self, clump_id: int) -> ClumpProperties:
        """Fetch the ClumpProperties model for a specific ID."""
        return self.clumps[clump_id]

    def get_pixel_mask(self, clump_id: int) -> np.ndarray:
        """Get a 2D boolean array where True represents the clump area."""
        return self._pixels_masks[clump_id]

    def get_clump_id_at_pixel(self, x: int, y: int) -> int | None:
        """Return clump id at the given pixel, or None if no clump is set there."""
        if 0 <= x < self.nx and 0 <= y < self.ny:
            val = self._clump_map[y, x]
            return int(val) if val >= 0 else None
        return None

    def is_ambiguous_pixel(self, x: int, y: int) -> bool:
        """Return whether more than one clump claims a pixel."""
        return (x, y) in self._ambiguous_pixels

    def get_boundary_coords(self, clump_id: int) -> list[tuple[float, float]]:
        """Calculates the outer boundary of a clump for plotting or region selection.

        Uses ConvexHull for clean polygon outlines.
        Returns pixel coords as tuple(x, y) forming a closed polygon.
        """
        # Return cached boundary if already computed
        if clump_id in self._boundaries:
            return self._boundaries[clump_id]

        mask = self._pixels_masks[clump_id]
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            self._boundaries[clump_id] = []
            return []

        # Handle edge case: small clumps cannot form a hull
        if len(xs) < 3:
            coords = list(zip(xs.astype(float), ys.astype(float), strict=True))
            coords.append(coords[0])  # Close the loop in the graph, making it cyclic.
            self._boundaries[clump_id] = coords
            return coords

        points = np.column_stack([xs, ys])
        try:
            hull = ConvexHull(points)  # smallest convex polygon that encloses all of the points.
            verts = hull.vertices

            # verts contains indices of points on the outer edge.
            # Interior points are excluded. Look up each index in the points
            # array to get the actual (x, y) coordinates for the boundary polygon.
            coords = [(float(points[v, 0]), float(points[v, 1])) for v in verts]
            coords.append(coords[0])
        except QhullError:
            # If points are colinear or hull generation fails.
            coords = list(zip(xs.astype(float), ys.astype(float), strict=True))
            coords.append(coords[0])

        self._boundaries[clump_id] = coords
        return coords

    def get_all_boundaries(self) -> dict[int, list[tuple[float, float]]]:
        """Pre-calculates or retrieves boundaries for every clump in the catalog."""
        return {cid: self.get_boundary_coords(cid) for cid in self.clumps}

    def list_clumps(self) -> list[ClumpProperties]:
        """Returns all clump objects as a flat list."""
        return list(self.clumps.values())

    def filter_clumps(
        self,
        component: str | None = None,
        inside: bool | None = None,
    ) -> list[ClumpProperties]:
        """
        Search the catalog based on specific metadata attributes.

        Example: catalog.filter_clumps(component='disk', inside=True)
        """
        filtered_clump_list = self.list_clumps()
        if component is not None:
            filtered_clump_list = [c for c in filtered_clump_list if c.component == component]
        if inside is not None:
            filtered_clump_list = [c for c in filtered_clump_list if c.inside == inside]
        return filtered_clump_list

    def attach_skycoords(self, wcs: WCS) -> None:
        """Compute and cache RA/Dec for every clump centroid using ``wcs``.

        Uses ``pixel_to_skycoord`` for the projection so all sky-coordinate
        logic stays in one module. The resulting SkyCoord vector is cached on
        ``self._centroid_skycoords`` for the pairwise-separations endpoint.
        """
        clump_list = self.list_clumps()
        if not clump_list:
            self._centroid_skycoords = None
            return

        xs = np.array([c.x0 for c in clump_list], dtype=np.float64)
        ys = np.array([c.y0 for c in clump_list], dtype=np.float64)
        try:
            coords: SkyCoord = pixel_to_skycoord(xs, ys, wcs)
        except Exception:  # pragma: no cover - astropy edge case
            logger.exception("attach_skycoords: pixel_to_world failed")
            self._centroid_skycoords = None
            return

        ra_arr = np.asarray(coords.ra.deg, dtype=np.float64)
        dec_arr = np.asarray(coords.dec.deg, dtype=np.float64)
        for c, ra, dec in zip(clump_list, ra_arr, dec_arr, strict=True):
            if c.ra_deg is None:
                c.ra_deg = float(ra) if np.isfinite(ra) else None
            if c.dec_deg is None:
                c.dec_deg = float(dec) if np.isfinite(dec) else None

        # Catalog coordinates may be rounded. Use full-precision WCS positions
        # for separations while preserving the supplied values in the panel.
        self._centroid_skycoords = coords

    def centroid_skycoords(self) -> SkyCoord | None:
        """Return cached centroid SkyCoord vector, or None if WCS unavailable."""
        return self._centroid_skycoords
