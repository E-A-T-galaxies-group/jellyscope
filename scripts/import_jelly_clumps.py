"""Import a pinned jelly-clumps checkout into Jellyscope's dataset layout."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from jellyscope.data.model.clumps import ClumpCatalog
from jellyscope.data.model.datacube import DataCube

PROPERTIES = {
    "ID": "id",
    "Galaxy": "galaxy",
    "Cluster": "cluster",
    "RA": "ra_deg",
    "Dec": "dec_deg",
    "logM_50": "log_mass",
    "Age_50": "age_myr",
    "Z_50": "metallicity_solar",
    "Av_50": "av_mag",
    "logSFR_50": "log_sfr",
    "logsSFR_50": "log_ssfr",
}
GEOMETRY = [
    "clump_id",
    "area_pix",
    "area_arcsec2",
    "area_kpc2",
    "r_eff_arcsec",
    "r_eff_kpc",
    "x0",
    "y0",
    "component",
]


def import_data(source: Path, out: Path, revision: str) -> dict:
    """Join catalog rows and masks by full ID, validating every detection grid."""
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Output must be empty to avoid mixing releases: {out}")
    catalog = pd.read_csv(source / "catalog/clumps.csv", keep_default_na=False)
    galaxies = pd.read_csv(source / "catalog/galaxies.csv", keep_default_na=False)
    if catalog["ID"].duplicated().any() or galaxies["Galaxy"].duplicated().any():
        raise ValueError("Duplicate catalog identifiers")
    if set(catalog["Galaxy"]) != set(galaxies["Galaxy"]):
        raise ValueError("Galaxy and clump catalogs disagree")
    out.mkdir(parents=True, exist_ok=True)
    inputs: dict[str, str] = {}

    def record(path: Path) -> None:
        with path.open("rb") as stream:
            inputs[str(path.relative_to(source))] = hashlib.file_digest(
                stream, "sha256"
            ).hexdigest()

    counts: dict[str, int] = {}
    for galaxy in galaxies["Galaxy"]:
        rows = catalog[catalog["Galaxy"] == galaxy].set_index("ID")
        internal = galaxies.loc[galaxies["Galaxy"] == galaxy, "Galaxy_internal"].iloc[0]
        cluster = galaxies.loc[galaxies["Galaxy"] == galaxy, "Cluster"].iloc[0]
        root = out / galaxy
        root.mkdir()
        mask_path = source / "masks" / f"clumps_{galaxy}_pixels.geojson"
        mask = json.loads(mask_path.read_text())
        features = mask["features"]
        ids = [feature["properties"]["ID"] for feature in features]
        if len(set(ids)) != len(ids) or set(ids) != set(rows.index):
            raise ValueError(f"{galaxy}: catalog and mask identifiers disagree")
        properties = []
        for feature in features:
            metadata = feature["properties"]
            row = rows.loc[metadata["ID"]]
            if (
                metadata["Galaxy"] != galaxy
                or metadata["Galaxy_internal"] != internal
                or metadata["Cluster"] != cluster
                or row["Cluster"] != cluster
                or row["Galaxy_internal"] != internal
                or int(metadata["clump_id"]) != int(row["clump_id"])
                or metadata["component"] != row["Component"]
            ):
                raise ValueError(f"{metadata['ID']}: inconsistent identity or component")
            props = {key: metadata[key] for key in GEOMETRY}
            props.update({target: row[key] for key, target in PROPERTIES.items() if key != "ID"})
            props["id"] = metadata["ID"]
            props["sfr_upper_limit"] = row["l_logSFR"] == "<"
            props["ssfr_upper_limit"] = row["l_logsSFR"] == "<"
            properties.append(props)
        pd.DataFrame(properties).sort_values("clump_id").to_csv(
            root / "clumps_properties.csv", index=False
        )
        cubes = []
        for suffix, target in [("", "nircam"), ("_psfmatched", "nircam_matched")]:
            path = source / "datacubes" / galaxy / f"datacube_{galaxy}_jwst_nircam_sw{suffix}.fits"
            cube = DataCube(path)
            if not cube.wcs.has_celestial:
                raise ValueError(f"{galaxy}: cube has no celestial WCS")
            cubes.append(cube)
            shutil.copyfile(path, root / f"cut_datacube_{target}.fits")
            record(path)
        base, matched = cubes
        if base.data.shape != matched.data.shape or base.filter_names != matched.filter_names:
            raise ValueError(f"{galaxy}: native and matched cube dimensions or filters differ")
        xs = [0, base.nx - 1, base.nx - 1, 0]
        ys = [0, 0, base.ny - 1, base.ny - 1]
        if not np.allclose(
            base.wcs.pixel_to_world_values(xs, ys),
            matched.wcs.pixel_to_world_values(xs, ys),
            rtol=0,
            atol=1e-10,
        ):
            raise ValueError(f"{galaxy}: native and matched WCS grids differ")
        for kind in ["pixels", "sky"]:
            path = source / "masks" / f"clumps_{galaxy}_{kind}.geojson"
            sky_ids = {f["properties"]["ID"] for f in json.loads(path.read_text())["features"]}
            if sky_ids != set(ids):
                raise ValueError(f"{galaxy}: pixel and sky mask identifiers disagree")
            shutil.copyfile(path, root / f"clumps_{kind}.geojson")
            record(path)
        clumps = ClumpCatalog(
            root / "clumps_properties.csv", root / "clumps_pixels.geojson", base.spatial_shape
        )
        counts[galaxy] = len(clumps.list_clumps())
        print(f"{galaxy} ({internal}): {counts[galaxy]} clumps, {base.data.shape}")
    for name in ["clumps", "galaxies"]:
        path = source / "catalog" / f"{name}.csv"
        shutil.copyfile(path, out / f"{name}.csv")
        record(path)
    manifest = {
        "repository": "https://github.com/E-A-T-galaxies-group/jelly-clumps",
        "revision": revision,
        "clumps": sum(counts.values()),
        "datasets": counts,
        "galaxies": galaxies[["Galaxy", "Galaxy_internal", "Cluster"]].to_dict("records"),
        "sha256": inputs,
    }
    (out / "source.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--revision", required=True, help="Source commit SHA")
    args = parser.parse_args()
    manifest = import_data(args.source, args.out, args.revision)
    print(f"Imported {len(manifest['datasets'])} galaxies and {manifest['clumps']} clumps")


if __name__ == "__main__":
    main()
