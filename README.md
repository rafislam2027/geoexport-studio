# GeoExport Studio 2.0.2

**Categorize. Dissolve. Style. Export.**

Author: **MD.Rafiul islam**  
Contact: realrafi1998@gmail.com  
Source repository: https://github.com/rafislam2027/geoexport-studio  
Issue tracker: https://github.com/rafislam2027/geoexport-studio/issues  
License: GNU General Public License v2 or later (GPL-2.0-or-later)  
QGIS: 3.40–3.x; tested with QGIS 3.40.6 (Linux, PyQGIS/Qt offscreen). Version 2.0.2 migrates scoped QGIS/Qt enums toward Qt6 compatibility, but QGIS 4 runtime is not yet verified.  
No additional Python packages, network services, accounts, or API keys.

GeoExport Studio combines vector categorization, spatial aggregation, geometry statistics, styling and multi-format export. It is a general-purpose tool for vector data of any domain.

## Installation

1. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**.
2. Select the distribution ZIP and install it.
3. Open **Vector → GeoExport Studio** or use its toolbar icon.

This is a new plugin package ID (`geoexport_studio`), so the previous Categorized GIS Exporter plugin may coexist. Disable the legacy plugin to avoid confusion.

## Quick start

1. Load a vector layer (the sample `examples/sample_lines.geojson` is included).
2. Open the plugin. On **Input**, check the target layer(s). Select all features, selected features, or the current map extent; optionally enter a QGIS attribute expression such as `"region" = 'North'`.
3. On **Categorize**, check one or more fields (e.g. region and category). Move fields up/down for hierarchical grouping. Leave all unchecked for a single group.
4. On **Dissolve & fields**, choose whether to dissolve; select the exported attributes and configure each aggregation method. Category fields are retained regardless of attribute checkboxes. Use **Mode** to preserve the legacy most-frequent-value behavior.
5. On **Style**, pick existing categorized colors, stable unique colors, a palette or a fixed color. Set line width, point size and polygon opacity. For a single category field, **Apply categorized symbology to source layers** explicitly changes the source renderer; exporting alone does not modify the source.
6. On **Export**, select format, statistics, CRS and output path. Choose category batch export or nested directories as required. For several input layers select a **new** output directory (the Browse button selects a parent and proposes a new child directory).
7. Click **Preview** to calculate matched features, category count, output count, skipped features, invalid features and source measure. Choose **Export** to create the files. Use **Cancel task** to request cancellation. The export runs in QGIS's task manager.
8. Optionally use **Save preset** / **Load preset** to reuse a JSON configuration. Layer identities and output paths are deliberately not saved; choose them each session.

With several layers, the category and attribute controls show only fields that exist in every selected layer with matching data types. Export layers separately to retain their different schemas. The same attribute filter applies to every checked layer. Current map extent is the canvas rectangle transformed into each layer's CRS; it selects intersecting features without clipping their geometries.

## Export formats

| Format | Geometry | Attributes / styling |
|---|---|---|
| KML / KMZ | Point, line, polygon and multipart; WGS 84 | ExtendedData, name/description, category color and optional nested folders; KMZ contains doc.kml |
| GeoPackage | Spatial; source or selected CRS | Typed attributes, categorized default style embedded in GPKG and portable QML file if selected |
| Shapefile | Spatial; source or selected CRS | DBF attributes; 10-character field names and driver limitations apply |
| CSV | WKT column; source or selected CRS | UTF-8 BOM, header, original values; no embedded CRS/style |
| GeoJSON | WGS 84 (RFC 7946) | Properties and optional QML sidecar |
| XLSX | Attribute table only | Attributes and optional geometry statistics, no geometry |
| DXF | Geometry only; source or selected CRS | Category label supplied as CAD layer name; no full GIS attribute table or QGIS renderer |

KML and KMZ use the configured width, point scale and polygon opacity with category colors. Existing QGIS colors are used only for matching single-field categorized renderers; complex symbol layers, icons, labels and rule-based renderers are not reproduced. Palette colors may repeat; stable unique colors are deterministic rather than guaranteed globally distinct. KML/KMZ do not need external icon assets. Version 2.0.1 writes XML using Qt stream serialization; descriptions are displayed as literal text rather than HTML. Batch filename and directory suffixes use SHA-256 digests (12 hexadecimal characters), so the generated names may differ from 2.0.0. Appearance of point tint and placemark labels depends on the viewer. Split batches get safe hashed category paths; batch output includes a JSON report. Outputs and existing sidecar files are never intentionally overwritten.

## Dissolve and aggregation

Grouping uses typed field values and distinguishes NULL from the string "NULL". When dissolve is disabled, the original feature attributes are copied. When enabled, geometry is unioned by category and each selected non-group attribute uses its chosen method:

- **Mode**: most frequent non-empty value; ties use first encountered value.
- **First**: first source value, including NULL.
- **Sum / Mean**: numeric fields only, ignores missing values.
- **Min / Max**: comparable original field values.
- **Count**: number of non-empty values.
- **Unique values**: distinct values concatenated as text.
- **Exclude**: omit the field.

Connected lines may optionally be merged after dissolve. Multipart output can be split, but when dissolving, source statistics and singlepart splitting are mutually exclusive because source totals cannot be reliably allocated to output parts.

## Geometry statistics

Statistics use geodesic WGS 84 by default; planar measurement requires a user-chosen projected CRS. Source geometry is measured before output reprojection. Generated field names get suffixes if source names conflict.

- All families: `source_count`.
- Lines: `length_km` (sum of original source lengths **before** dissolve, retaining legacy behavior), `dissolved_length_km`, `overlap_length_km` (non-negative difference), `vertex_count`.
- Polygons: `area_m2`, `area_ha`, `area_km2`, `source_area_m2`, `perimeter_m`.
- Points: `x`, `y`, `latitude`, `longitude`, `point_count`. For multipart points coordinates refer to the centroid; x/y are source CRS coordinates, latitude/longitude are WGS 84.
- With singlepart splitting without dissolve, statistics describe each part. Counts are per part rather than a unique source total.

Empty geometries are skipped and counted. Invalid geometries default to fail for data safety; skip or repair can be selected. Repair can alter geometry and is only applied to an exported copy. Any residual incompatible geometry is rejected/skipped as appropriate. Curves are linearized; output is deliberately 2D (Z/M are dropped). This version is not a lossless export of 3D or curved representations. Very large datasets can still use significant memory because records are grouped in memory; cancellation is cooperative and cannot interrupt an individual blocking GEOS/GDAL operation. Provider-dependent field limitations and CRS transformation errors are reported. Excel/CSV consumers should treat untrusted formula-like text as data.

## Tests

From the parent directory, using a QGIS Python environment:

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=. /usr/bin/python3 -m geoexport_studio.tests.test_export
```

The tests cover all eight formats, duplicate line length preservation, point and polygon geometry, batch folders, selection and expression filters, NULL category handling, GPKG symbology, GeoJSON CRS, multiple layers, no-overwrite behavior, cancellation, an actual background task and dialog construction. See `TESTING.md`.

## Contributing and release

The plugin is distributed as readable Python source, with an SVG icon, license, metadata, example data and smoke tests. No NESCO-specific logic, proprietary datasets or hardcoded database connections are included. UI is in English.

Before publishing:
- Create a public source repository (not only a ZIP upload) containing the exact source.
- Confirm the configured public repository and issue tracker are live, and the author email is suitable for public contact.
- Verify the public URLs and check the plugin name is available / distinguishable from existing QGIS plugins.
- Run manual installation and usage testing on Windows and macOS and additional QGIS versions. Update the compatibility range only after verification.
- Upload the installable ZIP to the QGIS Plugin Repository: https://plugins.qgis.org/. Follow https://plugins.qgis.org/docs/publish and https://plugins.qgis.org/docs/approval.

Processing Toolbox algorithms, full source renderer reproduction, per-category manual color overrides and multilingual strings are future enhancements, not claimed in 2.0.2.

Copyright (c) 2026 MD.Rafiul islam. Distributed under GPL-2.0-or-later, without warranty. See LICENSE.
