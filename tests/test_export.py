# SPDX-License-Identifier: GPL-2.0-or-later
"""Run from the plugin's parent directory in a QGIS Python environment."""
import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from qgis.core import *
from qgis.PyQt.QtCore import QByteArray, QMetaType, QXmlStreamReader
from geoexport_studio.engine import *
from geoexport_studio.plugin import ExportDialog

APP=QgsApplication([],False)
APP.initQgis()
CONTEXT=QgsProject.instance().transformContext()
def layer_for(kind):
    layer=QgsVectorLayer(kind+'?crs=EPSG:3857','sample','memory')
    p=layer.dataProvider()
    p.addAttributes([QgsField('group',QMetaType.Type.QString),QgsField('region',QMetaType.Type.QString),QgsField('value',QMetaType.Type.Int)])
    layer.updateFields()
    wkts={'LineString':['LINESTRING (0 0, 100 0)','LINESTRING (0 0, 100 0)','LINESTRING (100 0, 200 0)'],
          'Point':['POINT (0 0)','POINT (100 0)','POINT (200 0)'],
          'Polygon':['POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))','POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))','POLYGON ((100 0, 200 0, 200 100, 100 100, 100 0))']}[kind]
    fs=[]
    for i,wkt in enumerate(wkts):
        f=QgsFeature(layer.fields()); f.setGeometry(QgsGeometry.fromWkt(wkt)); f.setAttributes(['A' if i<2 else 'B','North',i+1]); fs.append(f)
    p.addFeatures(fs); layer.updateExtents(); return layer
def config(**overrides):
    c=dict(categories=['region','group'],attrs=['value'],aggregation={'value':'Sum'},dissolve=True,merge_lines=False,singlepart=False,
        include_null=True,invalid='Fail on invalid',style='Stable unique colors',palette='Balanced',color='#1768ac',width=3,size=3,opacity=45,preserve_style=True,
        format='KML',batch=False,hierarchy=False,folders=True,name='group',description='region',stats=True,measure='Geodesic (WGS 84)',measure_crs='EPSG:3857',target_crs='',load_output=False)
    c.update(overrides); return c
def snap(layer, selected=None):
    return dict(id=layer.id(),name=layer.name(),source=QgsVectorLayerFeatureSource(layer),fields=layer.fields(),crs=layer.crs(),wkb=layer.wkbType(),request=QgsFeatureRequest(),selected=selected,colors={})
def kml_elements(data):
    """Inspect test-generated KML with Qt; reject all DTD and entity tokens."""
    reader = QXmlStreamReader(QByteArray(data))
    if hasattr(reader, 'setEntityExpansionLimit'):
        reader.setEntityExpansionLimit(1024)
    names = []
    while not reader.atEnd():
        token = reader.readNext()
        if token in (QXmlStreamReader.TokenType.DTD, QXmlStreamReader.TokenType.EntityReference):
            raise ValueError('DTD and entity references are not allowed.')
        if reader.isStartElement():
            names.append(str(reader.name()))
    if reader.hasError():
        raise ValueError(reader.errorString())
    return names

class Tests(unittest.TestCase):
    def test_all_formats(self):
        for fmt in FORMATS:
            with self.subTest(fmt=fmt), tempfile.TemporaryDirectory() as d:
                l=layer_for('LineString'); path=Path(d)/('out'+FORMATS[fmt][0]); t=ExportTask([snap(l)],config(format=fmt),CONTEXT,path)
                self.assertTrue(t.run(),t.error); self.assertTrue(path.exists()); self.assertEqual(t.result[0]['output'],2)
                if fmt=='KMZ':
                    with zipfile.ZipFile(path) as z: self.assertIn('doc.kml',z.namelist()); self.assertEqual(kml_elements(z.read('doc.kml')).count('Placemark'),2)
                elif fmt=='KML':
                    self.assertEqual(kml_elements(path.read_bytes()).count('Placemark'),2)
                elif fmt=='CSV':
                    with path.open(encoding='utf-8-sig') as fp:
                        rows=list(csv.DictReader(fp)); self.assertEqual(float(rows[0]['value']),3); self.assertAlmostEqual(float(rows[0]['length_km']),0.2,places=3); self.assertAlmostEqual(float(rows[0]['dissolved_length_km']),0.1,places=3)
                elif fmt not in ('DXF','Excel (XLSX)'):
                    out=QgsVectorLayer(str(path),'result','ogr'); self.assertTrue(out.isValid()); self.assertEqual(out.featureCount(),2)
    def test_kml_safe_text_and_folders(self):
        with tempfile.TemporaryDirectory() as d:
            layer = layer_for('LineString')
            features = list(layer.getFeatures())
            layer.dataProvider().changeAttributeValues({
                features[0].id(): {0: '<script>alert(1)</script> & "text"', 1: 'North'},
                features[1].id(): {0: 'C', 1: 'South'},
                features[2].id(): {0: 'B', 1: 'North'},
            })
            path = Path(d) / 'safe.kml'
            task = ExportTask([snap(layer)], config(dissolve=False, description='group'), CONTEXT, path)
            self.assertTrue(task.run(), task.error)
            data = path.read_bytes()
            elements = kml_elements(data)
            self.assertEqual(elements.count('Placemark'), 3)
            self.assertEqual(elements.count('Folder'), 5)
            self.assertEqual(elements.count('Style'), 3)
            self.assertIn(b'&lt;script&gt;', data)
            self.assertIn(b'&amp;lt;script&amp;gt;', data)
            self.assertNotIn(b'<script>', data)
            self.assertNotIn('script', elements)

    def test_xml_dtd_rejected(self):
        with self.assertRaisesRegex(ValueError, 'DTD'):
            kml_elements(b'<!DOCTYPE kml [<!ENTITY sample "test">]><kml>&sample;</kml>')

    def test_batch_hash(self):
        with tempfile.TemporaryDirectory() as d:
            layer = layer_for('LineString')
            path = Path(d) / 'batch'
            task = ExportTask([snap(layer)], config(format='KMZ', batch=True), CONTEXT, path)
            self.assertTrue(task.run(), task.error)
            files = list(path.glob('*.kmz'))
            self.assertEqual(len(files), 2)
            for f in files:
                self.assertRegex(f.stem, r'_[0-9a-f]{12}$')

    def test_point_polygon(self):
        for typ in ('Point','Polygon'):
            for fmt in ('KMZ','GeoPackage (GPKG)'):
                with self.subTest(typ=typ,fmt=fmt), tempfile.TemporaryDirectory() as d:
                    l=layer_for(typ); task=ExportTask([snap(l)],config(format=fmt),CONTEXT,Path(d)/('out'+FORMATS[fmt][0]))
                    self.assertTrue(task.run(),task.error)
    def test_batch(self):
        with tempfile.TemporaryDirectory() as d:
            l=layer_for('LineString'); path=Path(d)/'batch'
            task=ExportTask([snap(l)],config(format='KMZ',batch=True,hierarchy=True),CONTEXT,path)
            self.assertTrue(task.run(),task.error); self.assertEqual(len(list(path.rglob('*.kmz'))),2); self.assertTrue((path/'export_report.json').exists())
    def test_selected_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            l=layer_for('LineString'); path=Path(d)/'out.csv'; selected={next(l.getFeatures()).id()}
            t=ExportTask([snap(l,selected)],config(format='CSV'),CONTEXT,path); self.assertTrue(t.run(),t.error); self.assertEqual(t.result[0]['matched'],1)
            t=ExportTask([snap(l)],config(format='CSV'),CONTEXT,path); self.assertFalse(t.run()); self.assertIn('exists',t.error)
    def test_actual_background_task(self):
        from qgis.PyQt.QtCore import QEventLoop,QTimer
        with tempfile.TemporaryDirectory() as d:
            l=layer_for('Polygon'); path=Path(d)/'out.gpkg'; t=ExportTask([snap(l)],config(format='GeoPackage (GPKG)'),CONTEXT,path)
            loop=QEventLoop(); t.taskCompleted.connect(loop.quit); t.taskTerminated.connect(loop.quit); QTimer.singleShot(15000,loop.quit)
            QgsApplication.taskManager().addTask(t); loop.exec()
            self.assertTrue(path.exists(),t.error)
    def test_null_and_style(self):
        with tempfile.TemporaryDirectory() as d:
            l=layer_for('LineString'); f=next(l.getFeatures())
            l.dataProvider().changeAttributeValues({f.id():{0:None}})
            path=Path(d)/'out.gpkg'
            task=ExportTask([snap(l)],config(format='GeoPackage (GPKG)'),CONTEXT,path)
            self.assertTrue(task.run(),task.error); self.assertEqual(task.result[0]['categories'],3)
            layer=QgsVectorLayer(str(path),'test','ogr')
            self.assertTrue(layer.isValid()); self.assertIsInstance(layer.renderer(),QgsCategorizedSymbolRenderer)
            self.assertTrue(path.with_suffix('.qml').exists())
            task=ExportTask([snap(l)],config(include_null=False),CONTEXT,None,True)
            self.assertTrue(task.run(),task.error); self.assertEqual(task.result[0]['skipped'],1)
    def test_multi_layer_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            a=layer_for('LineString'); b=layer_for('Point')
            path=Path(d)/'batch'; task=ExportTask([snap(a),snap(b)],config(format='GeoJSON'),CONTEXT,path)
            self.assertTrue(task.run(),task.error)
            self.assertEqual(len(list(path.glob('*.geojson'))),2)
            for f in path.glob('*.geojson'):
                self.assertEqual(QgsVectorLayer(str(f),'out','ogr').crs().authid(),'EPSG:4326')
            task=ExportTask([snap(a)],config(format='KMZ'),CONTEXT,Path(d)/'cancel.kmz')
            task.cancel(); self.assertFalse(task.run()); self.assertFalse((Path(d)/'cancel.kmz').exists())
    def test_dialog(self):
        from qgis.PyQt.QtWidgets import QMainWindow
        win=QMainWindow(); l=layer_for('LineString'); QgsProject.instance().addMapLayer(l)
        class IFace:
            def mainWindow(self): return win
            def activeLayer(self): return l
        dlg=ExportDialog(IFace()); self.assertEqual(len(dlg.selected_layers()),1); self.assertIn('value',dlg.config()['attrs'])
        dlg.expression.setPlainText('"value" >= 2')
        ss,ctx=dlg.snapshots(dlg.config()); task=ExportTask(ss,dlg.config(),ctx,None,True)
        self.assertTrue(task.run(),task.error); self.assertEqual(task.result[0]['matched'],2)
        dlg.show(); APP.processEvents(); dlg.reject(); QgsProject.instance().removeMapLayer(l.id())
if __name__=='__main__': unittest.main()
