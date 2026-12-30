# Validation record — 2.0.1

Environment: QGIS 3.40.6-Bratislava, Linux, actual PyQGIS and GDAL drivers, Qt offscreen.

## Runtime regression tests

- Python source compilation / AST validation: passed.
- 11 unittest cases: passed, including subtests for all 8 export formats and Point/Polygon KMZ and GPKG.
- GPKG embedded categorized style reloaded successfully; QML sidecar present.
- Legacy sum-before-dissolve length verified against duplicate segments.
- Multiple layers, selection and expression filters, NULL handling, nested batch output, GeoJSON CRS, cancellation and no-overwrite verified.
- QGIS task manager: actual worker thread completed an export.
- Qt dialog: constructed and shown in offscreen mode; configuration and layer snapshots exercised.
- New security regressions: XML tag injection and literal text escaping; nested folder grouping; DTD/entity rejection by the test-only reader; hashed batch output naming.

## Security findings addressed

The repository reported seven findings in 2.0.0:
- Engine XML import and dynamic XML serialization: replaced by Qt's QXmlStreamWriter. The plugin generates XML and does not parse incoming XML. XML attributes and text use writer-provided escaping; HTML-capable KML descriptions are additionally escaped as literal text.
- Two weak SHA-1 filename hashes: replaced by SHA-256 digests (12 hexadecimal characters for practical file names).
- Three test-file XML import/parse findings: replaced by QXmlStreamReader on generated test fixtures, rejecting DTD and entity-reference tokens.

Targeted AST scan across all four Python files found no remaining reported XML imports, SHA-1 calls or dynamic imports. No suppression directives or external dependencies were introduced. The full external Bandit/QGIS repository scanner was not available in the local test environment; official scan must be run by uploading 2.0.1. This record does not certify the absence of all possible vulnerabilities.

GDAL emitted expected Shapefile field-width/name truncation warnings. QGIS 3.40 emitted deprecation warnings for the legacy-compatible QgsField constructor. These did not fail tests.

Not verified: Windows and macOS installation, QGIS 4, very large/remote production layers, external viewer rendering, and the official QGIS repository scan/approval of 2.0.1.
