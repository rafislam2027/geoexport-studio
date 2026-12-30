# Validation record — 2.0.2

Environment: QGIS 3.40.6-Bratislava, Linux, real PyQGIS/GDAL, Qt offscreen.

## Qt6 compatibility report remediation

All 58 listed legacy enum and event-loop references were migrated:
- engine.py: 23
- plugin.py: 32
- tests/test_export.py: 3

Uses modern Qgis.GeometryType, Qgis.WkbType, Qgis.DistanceUnit, Qgis.AreaUnit and Qgis.FeatureRequestFlag; scoped Qt, Qt widget and QGIS task/writer enums; QXmlStreamReader.TokenType and QEventLoop.exec(). QMetaType.Type and QtGui QAction are used through the QGIS PyQt compatibility shim. The exact 58 old reference occurrences were counted before migration and verified absent afterwards.

No QGIS 4 runtime is available locally. The minimum and maximum QGIS metadata stay 3.40 and 3.99. The official Qt6 checker must be rerun by submitting the package if desired; this is not a certification of QGIS 4 compatibility.

## Runtime regression tests

- Python source AST validation: passed.
- All 11 unittest cases: passed, including all 8 export formats plus Point/Polygon KMZ and GPKG.
- GPKG embedded categorized style reloaded successfully; QML sidecar present.
- Legacy sum-before-dissolve length verified with duplicate segments.
- Multiple layers, selection and expression filters, NULL handling, nested batch output, GeoJSON CRS, cancellation and no-overwrite verified.
- QGIS task manager: actual worker thread completed an export.
- Qt dialog: constructed and shown in offscreen mode; configuration and layer snapshots exercised.
- Security regressions: XML tag injection and literal text escaping; nested folder grouping; DTD/entity rejection by test-only reader; SHA-256 batch output naming.

## Security

The seven 2.0.0 Bandit findings were remediated in 2.0.1. That version subsequently reported zero Bandit findings, zero warnings and zero critical issues in the user's official repository scan. The same safe Qt XML writer/reader and SHA-256 filename suffix implementation is retained in 2.0.2. Targeted AST inspection confirms no reported unsafe XML imports, SHA-1 calls, dynamic imports or legacy exec_ calls. No suppression directives or external dependencies were introduced.

The external Bandit and official QGIS Qt6 checker were not run locally. A new official scan is needed to confirm the external validation result for 2.0.2. GDAL emits expected Shapefile field name/width truncation warnings.

Not verified: Windows and macOS installation, QGIS 4, very large/remote production layers, external viewer rendering, or official scan/approval of 2.0.2.
