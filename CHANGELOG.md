# Changelog

## 2.0.2
- Migrated all 58 reported legacy enum and event-loop references to modern scoped QGIS/Qt APIs.
- Uses QMetaType.Type for new field types and QtGui QAction through the QGIS compatibility shim.
- Preserves 2.0.1 security changes and all eight export formats.
- Tested on QGIS 3.40.6; QGIS 4 compatibility metadata remains conservative pending real QGIS 4 tests.

## 2.0.1
- Replaced XML tree construction and dynamic XML imports with Qt XML streaming.
- Escapes description fields as literal text for HTML-capable KML viewers.
- Replaced SHA-1 category filename suffixes with 12-character SHA-256 suffixes.
- Updated KML tests to inspect Qt XML tokens and reject DTD/entity references.
- Added regression tests for XML tag injection, folder grouping and batch hashes.
- No new dependencies; all eight existing export formats and prior workflows remain supported.

## 2.0.0
- Renamed Categorized GIS Exporter to GeoExport Studio; author MD.Rafiul islam.
- Universal point, line and polygon support; multiple layers and category fields.
- Attribute expressions, selected features, map extent, validity policies.
- Optional dissolve, per-field aggregation, line merge and singlepart output.
- Stable category colors, palettes, fixed color and matching existing color reuse.
- Preserved geodesic source line totals; geometry statistics and output CRS control.
- KML/KMZ folders, GPKG styles, GeoJSON, XLSX and DXF in addition to legacy formats.
- Category-wise batch export, background tasks, cancellation, preview, presets and safe output publication.
- English documentation, GPL license, smoke tests, example dataset and icon.

## Legacy 1.4
Line-only categorization, mode dissolve, length calculation and KML/GPKG/SHP/CSV export. The supplied archive's internal metadata reported 1.3.0.
