# Final paper data

The bundled sample comes from
[jelly-clumps](https://github.com/E-A-T-galaxies-group/jelly-clumps/tree/9168f7e88c90ffb0158a0faf6037d3e01326e6bc),
commit `9168f7e88c90ffb0158a0faf6037d3e01326e6bc`. It contains 867 clumps in
15 galaxies. `data/source.json` records the source revision, counts, galaxy
mapping and SHA-256 hashes of all imported inputs. The original catalogs are
retained in `data/clumps.csv` and `data/galaxies.csv`.

| Paper name | Internal name | Cluster |
| --- | --- | --- |
| J1 | A2744-J1 | A2744 |
| J2 | A2744-J2 | A2744 |
| J3 | A2744-J3 | A2744 |
| J4 | A2744-J5 | A2744 |
| J5 | A2744-J8 | A2744 |
| J6 | A2744-J9 | A2744 |
| J7 | A2744-J10 | A2744 |
| J8 | A2744-J11 | A2744 |
| J9 | A370-J1 | A370 |
| J10 | A370-J6 | A370 |
| J11 | A370-J7 | A370 |
| J12 | MACS0416-J1 | MACS0416 |
| J13 | MACS0416-J2 | MACS0416 |
| J14 | AS1063-J1 | AS1063 |
| J15 | AS1063-J2 | AS1063 |

Each galaxy has the new native and F200W PSF-matched short-wavelength cubes
on the same 0.02 arcsec/pixel detection grid. A2744 has nine channels; the other
clusters have four. FITS flux values and BUNIT are preserved: A2744 and AS1063
use 10 nJy, while A370 and MACS0416 use nJy. The default remains the native cube.

`clumps_pixels.geojson` retains the original polygon vertices, including
concave outlines. Pixel selection uses polygon containment at integer pixel
centres, and the resulting area must match `area_pix`. The importer joins
features to catalog rows by the full ID, checks galaxy/cluster/component
identities, and checks that native and matched cubes have matching filters,
dimensions and celestial WCS grids. Sky polygons are retained as
`clumps_sky.geojson`; tests verify their projection against both cubes.
Only final-sample masks are included, preserving the central-region exclusion
in J2. Overlapping pixels continue to report ambiguous selection.

| Source column | Panel field | Unit |
| --- | --- | --- |
| ID | ID | Galaxy + clump number |
| Galaxy | Galaxy | Paper name |
| Cluster | Cluster | Cluster name |
| clump_id | Clump ID | Integer within galaxy |
| RA, Dec | RA, Dec | Degrees, J2000 |
| Component | Component | disk or tail |
| logM_50 | log M★ | log10(M/M☉) |
| Age_50 | Age | Myr |
| Z_50 | Z | Z☉ |
| Av_50 | A_V | Magnitudes |
| logSFR_50 | log SFR | log10(M☉/yr) |
| logsSFR_50 | log sSFR | log10(yr⁻¹) |

The column capitalization above follows the actual catalog. SFR and sSFR are
averaged over the last 100 Myr. The limit flags `l_logSFR` and `l_logsSFR` are
preserved and rendered with `<`. No conversion to the older SED schema is
applied. Legacy CSV datasets retain their previous display units.

Catalog RA/Dec are displayed as supplied, with their original rounding.
Angular separations use full-precision WCS projections of mask centroids so
that catalog rounding cannot collapse distinct positions.

To regenerate data from a checkout at that revision, use an empty output folder:

```bash
uv run python -m scripts.import_jelly_clumps \
  --source /path/to/jelly-clumps \
  --revision 9168f7e88c90ffb0158a0faf6037d3e01326e6bc \
  --out /path/to/empty-output
```

The generated folder is suitable for `jellyscope --data-dir` and
`scripts.prebake`. Deployments that download the Hugging Face dataset at startup
must also receive the updated dataset before the new sample is visible there.
