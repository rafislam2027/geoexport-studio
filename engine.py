# SPDX-License-Identifier: GPL-2.0-or-later
"""Export engine. Only task-owned layers and copied feature sources are used."""
import csv
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import zipfile
from collections import Counter, OrderedDict
from pathlib import Path
from html import escape as escape_html

from qgis.PyQt.QtCore import QByteArray, QXmlStreamWriter, QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    NULL, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsDistanceArea, QgsFeature, QgsFeatureRequest,
    QgsField, QgsGeometry, QgsRendererCategory, QgsSymbol, QgsVectorFileWriter,
    QgsVectorLayer, QgsWkbTypes, QgsTask, QgsVariantUtils,
)

FORMATS = {
    'KML': ('.kml', None), 'KMZ': ('.kmz', None),
    'GeoPackage (GPKG)': ('.gpkg', 'GPKG'),
    'Shapefile (SHP)': ('.shp', 'ESRI Shapefile'),
    'CSV': ('.csv', None), 'GeoJSON': ('.geojson', 'GeoJSON'),
    'Excel (XLSX)': ('.xlsx', 'XLSX'), 'DXF': ('.dxf', 'DXF'),
}
METHODS = ['Mode', 'First', 'Sum', 'Mean', 'Min', 'Max', 'Count', 'Unique values', 'Exclude']
PALETTES = {
    'Balanced': ['#1768ac','#e07a1f','#2a9d68','#9b59b6','#d1495b','#148f9d','#a17c21','#5365b2'],
    'Cool': ['#1b4965','#2788a4','#3a86ba','#5e60ce','#38a3a5','#5390d9'],
    'Warm': ['#c44e36','#e38b2c','#a95776','#b6a036','#d65d27','#873c55'],
}
def missing(value):
    return QgsVariantUtils.isNull(value) or (isinstance(value, str) and not value.strip())

def plain(value):
    return None if QgsVariantUtils.isNull(value) else value

def key_value(value):
    value = plain(value)
    return (type(value).__name__, str(value)) if value is not None else ('null', '')

def group_key(feature, fields):
    return tuple(key_value(feature[name]) for name in fields)

def key_label(key):
    return ' / '.join('(NULL)' if t == 'null' else v for t, v in key) or 'All features'

def key_id(key):
    return json.dumps(key, ensure_ascii=False, separators=(',', ':'))

def color_for(key, cfg, existing):
    if cfg['style'] == 'Existing categorized colors' and key in existing:
        return QColor(existing[key])
    if cfg['style'] == 'Fixed color':
        return QColor(cfg['color'])
    digest = int(hashlib.sha256(key_id(key).encode()).hexdigest()[:12],16)
    if cfg['style'] == 'Stable unique colors':
        return QColor.fromHsv(digest % 360, 155 + (digest >> 10) % 75, 180 + (digest >> 18) % 65)
    palette = PALETTES[cfg['palette']]
    return QColor(palette[digest % len(palette)])

def aggregate(values, method):
    values = [v for v in values if not missing(v)]
    if method == 'Count':
        return len(values)
    if not values:
        return None
    if method == 'First':
        return values[0]
    if method == 'Mode':
        counts = Counter(key_value(v) for v in values)
        return max(values, key=lambda v: counts[key_value(v)])
    if method == 'Unique values':
        return ', '.join(dict.fromkeys(str(v) for v in values))
    if method in ('Sum','Mean'):
        numbers = [float(v) for v in values]
        if not all(math.isfinite(v) for v in numbers):
            raise ValueError('Non-finite value in numeric aggregation.')
        return sum(numbers) if method == 'Sum' else sum(numbers) / len(numbers)
    if method == 'Min':
        return min(values)
    if method == 'Max':
        return max(values)
    raise ValueError('Unknown aggregation: ' + method)

def safe_name(name):
    base = re.sub(r'[^\w.-]+', '_', str(name), flags=re.UNICODE).strip(' ._')[:65] or 'export'
    if base.upper().split('.')[0] in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
        base = '_' + base
    return base

def unique_field(name, used):
    candidate, i = name, 2
    while candidate.casefold() in used:
        candidate = f'{name}_{i}'
        i += 1
    used.add(candidate.casefold())
    return candidate

def make_symbol(geom_type, color, cfg):
    symbol = QgsSymbol.defaultSymbol(geom_type)
    symbol.setColor(color)
    if geom_type == QgsWkbTypes.LineGeometry:
        symbol.setWidth(cfg['width'] * 0.264583)
    elif geom_type == QgsWkbTypes.PointGeometry:
        symbol.setSize(cfg['size'])
    elif geom_type == QgsWkbTypes.PolygonGeometry:
        symbol.setOpacity(cfg['opacity'] / 100)
    return symbol

def measurement(crs, context, cfg):
    da = QgsDistanceArea()
    da.setSourceCrs(crs, context)
    calc_crs = crs
    transform = None
    if cfg['measure'] == 'Geodesic (WGS 84)':
        da.setEllipsoid('WGS84')
    else:
        calc_crs = QgsCoordinateReferenceSystem(cfg['measure_crs'])
        if not calc_crs.isValid() or calc_crs.isGeographic():
            raise ValueError('Planar measurement requires a projected CRS.')
        transform = QgsCoordinateTransform(crs, calc_crs, context)
        da.setSourceCrs(calc_crs, context)
        da.setEllipsoid('NONE')
    return da, transform

def measure_geom(g, geom_type, da, transform):
    from qgis.core import QgsUnitTypes
    gg = QgsGeometry(g)
    if transform:
        gg.transform(transform)
    if geom_type == QgsWkbTypes.LineGeometry:
        return da.convertLengthMeasurement(da.measureLength(gg), QgsUnitTypes.DistanceMeters)
    if geom_type == QgsWkbTypes.PolygonGeometry:
        return da.convertAreaMeasurement(da.measureArea(gg), QgsUnitTypes.AreaSquareMeters)
    return 0.0

def geometry_stats(g, geom_type, crs, context, da, trans, source_total, count):
    from qgis.core import QgsUnitTypes
    result = {'source_count': count}
    if geom_type == QgsWkbTypes.LineGeometry:
        length = measure_geom(g, geom_type, da, trans)
        result.update(length_km=round(source_total/1000, 6), dissolved_length_km=round(length/1000,6),
                      overlap_length_km=round(max(0,source_total-length)/1000,6), vertex_count=sum(1 for _ in g.vertices()))
    elif geom_type == QgsWkbTypes.PolygonGeometry:
        area = measure_geom(g, geom_type, da, trans)
        gg = QgsGeometry(g)
        if trans: gg.transform(trans)
        peri = da.convertLengthMeasurement(da.measurePerimeter(gg), QgsUnitTypes.DistanceMeters)
        result.update(area_m2=round(area,3), area_ha=round(area/10000,6), area_km2=round(area/1e6,9),
                      source_area_m2=round(source_total,3), perimeter_m=round(peri,3))
    elif geom_type == QgsWkbTypes.PointGeometry:
        p = g.centroid().asPoint()
        transform = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem('EPSG:4326'), context)
        ll = transform.transform(p)
        result.update(x=p.x(), y=p.y(), latitude=round(ll.y(),6), longitude=round(ll.x(),6),
                      point_count=sum(1 for _ in g.vertices()))
    return result

def xml_text(value):
    if value is None or QgsVariantUtils.isNull(value):
        return ''
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '', str(value))

def kml_color(c, opacity=100):
    return f'{round(c.alpha()*opacity/100):02x}{c.blue():02x}{c.green():02x}{c.red():02x}'

def coord(p):
    return ','.join(f'{x:.8f}' for x in p[:3])

def kml_geometry(writer, geometry):
    """Write geometry using Qt's XML stream API; never parse XML input."""
    typ, coords = geometry['type'], geometry.get('coordinates')
    if typ == 'Point':
        writer.writeStartElement('Point')
        writer.writeTextElement('coordinates', coord(coords))
    elif typ == 'LineString':
        writer.writeStartElement('LineString')
        writer.writeTextElement('tessellate', '1')
        writer.writeTextElement('coordinates', ' '.join(map(coord, coords)))
    elif typ == 'Polygon':
        writer.writeStartElement('Polygon')
        writer.writeTextElement('tessellate', '1')
        for i, ring in enumerate(coords):
            writer.writeStartElement('outerBoundaryIs' if i == 0 else 'innerBoundaryIs')
            writer.writeStartElement('LinearRing')
            writer.writeTextElement('coordinates', ' '.join(map(coord, ring)))
            writer.writeEndElement()
            writer.writeEndElement()
    elif typ.startswith('Multi'):
        writer.writeStartElement('MultiGeometry')
        for c in coords:
            kml_geometry(writer, {'type': typ[5:], 'coordinates': c})
    elif typ == 'GeometryCollection':
        writer.writeStartElement('MultiGeometry')
        for sub in geometry['geometries']:
            kml_geometry(writer, sub)
    else:
        raise ValueError('Unsupported KML geometry: ' + typ)
    writer.writeEndElement()


def write_kml(path, title, records, cfg, existing, crs, context, cancel, folders=True):
    """Generate KML without using XML parsers, dynamic imports, or raw XML interpolation."""
    payload = QByteArray()
    writer = QXmlStreamWriter(payload)
    writer.writeStartDocument()
    writer.writeStartElement('kml')
    writer.writeDefaultNamespace('http://www.opengis.net/kml/2.2')
    writer.writeStartElement('Document')
    writer.writeTextElement('name', xml_text(title))
    styles = {}
    tr = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem('EPSG:4326'), context)
    for key in dict.fromkeys(rec['key'] for rec in records):
        cancel()
        c = color_for(key, cfg, existing)
        sid = 'style_' + str(len(styles))
        writer.writeStartElement('Style')
        writer.writeAttribute('id', sid)
        writer.writeStartElement('IconStyle')
        writer.writeTextElement('color', kml_color(c))
        writer.writeTextElement('scale', str(cfg['size'] / 3))
        writer.writeEndElement()
        writer.writeStartElement('LineStyle')
        writer.writeTextElement('color', kml_color(c))
        writer.writeTextElement('width', str(cfg['width']))
        writer.writeEndElement()
        writer.writeStartElement('PolyStyle')
        writer.writeTextElement('color', kml_color(c, cfg['opacity']))
        writer.writeEndElement()
        writer.writeEndElement()
        styles[key] = sid

    def placemark(rec):
        cancel()
        writer.writeStartElement('Placemark')
        writer.writeTextElement('name', xml_text(rec['name']))
        if rec['description'] is not None:
            # KML viewers may interpret description as HTML. Treat attributes as
            # literal text, not user-supplied markup or executable HTML.
            writer.writeTextElement('description', escape_html(xml_text(rec['description'])))
        writer.writeTextElement('styleUrl', '#' + styles[rec['key']])
        writer.writeStartElement('ExtendedData')
        for name, value in rec['attrs'].items():
            writer.writeStartElement('Data')
            writer.writeAttribute('name', xml_text(name))
            writer.writeTextElement('value', xml_text(value))
            writer.writeEndElement()
        writer.writeEndElement()
        gg = QgsGeometry(rec['geom'])
        gg.transform(tr)
        kml_geometry(writer, json.loads(gg.asJson(8)))
        writer.writeEndElement()

    # Build a category tree so a folder is emitted exactly once, even when
    # different source groups with the same prefix are non-contiguous.
    if folders:
        tree = {'children': {}, 'records': []}
        for rec in records:
            cancel()
            node = tree
            for item in rec['key']:
                node = node['children'].setdefault(item, {'children': {}, 'records': []})
            node['records'].append(rec)

        def emit_node(node, depth):
            for rec in node['records']:
                placemark(rec)
            for item, child in node['children'].items():
                cancel()
                writer.writeStartElement('Folder')
                writer.writeTextElement('name', xml_text(cfg['categories'][depth] + ': ' + key_label((item,))))
                emit_node(child, depth + 1)
                writer.writeEndElement()

        emit_node(tree, 0)
    else:
        for rec in records:
            placemark(rec)
    writer.writeEndElement()  # Document
    writer.writeEndElement()  # kml
    writer.writeEndDocument()
    if writer.hasError():
        raise RuntimeError('Could not generate valid KML.')
    data = bytes(payload)
    if path.suffix.lower() == '.kmz':
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('doc.kml', data)
    else:
        path.write_bytes(data)


class Cancelled(Exception):
    pass

class ExportTask(QgsTask):
    def __init__(self, snapshots, cfg, context, output, preview=False):
        super().__init__('GeoExport Studio: '+('Preview' if preview else 'Export'), QgsTask.CanCancel)
        self.snapshots=snapshots
        self.cfg=cfg
        self.context=context
        self.output=Path(output) if output else None
        self.preview=preview
        self.result=[]
        self.error=''
        self.created=[]
        self.layer_index=0
    def check(self):
        if self.isCanceled():
            raise Cancelled()
    def run(self):
        staging=None
        try:
            if not self.preview:
                parent=self.output.parent
                parent.mkdir(parents=True,exist_ok=True)
                staging=Path(tempfile.mkdtemp(prefix='.geoexport-',dir=str(parent)))
            for i,snap in enumerate(self.snapshots):
                self.check()
                self.layer_index=i
                records, fields, summary, wkb=self.records(snap)
                self.result.append(summary)
                if not self.preview and records:
                    self.write(snap,records,fields,wkb,staging)
                self.setProgress((i+1)/len(self.snapshots)*95)
            self.check()
            if not self.preview:
                if not any(s['output'] for s in self.result):
                    raise ValueError('No non-empty geometries matched the selection.')
                if self.cfg['batch'] or len(self.snapshots)>1:
                    (staging/'export_report.json').write_text(json.dumps(self.result,indent=2),encoding='utf-8')
                    if self.output.exists():
                        raise FileExistsError('Output folder already exists: '+str(self.output))
                    staging.rename(self.output)
                    staging=None
                    self.created=[str(self.output)]
                else:
                    files=list(staging.iterdir())
                    destinations=[self.output.parent/f.name for f in files]
                    if any(p.exists() for p in destinations):
                        raise FileExistsError('An output or sidecar already exists. Choose a new file name.')
                    moved=[]
                    try:
                        for f,p in zip(files,destinations):
                            f.rename(p)
                            moved.append(p)
                    except Exception:
                        for p in moved:
                            p.unlink(missing_ok=True)
                        raise
                    self.created=[str(p) for p in moved]
            self.setProgress(100)
            return True
        except Cancelled:
            self.error='Cancelled. No completed export was published.'
            return False
        except Exception as e:
            self.error=str(e)
            return False
        finally:
            if staging is not None:
                shutil.rmtree(staging,ignore_errors=True)
    def records(self,snap):
        cfg=self.cfg
        src=snap['source']
        crs=snap['crs']
        geom_type=QgsWkbTypes.geometryType(snap['wkb'])
        # Linearize curved geometries and preserve multipart output. Z/M are intentionally flattened.
        flat_wkb={QgsWkbTypes.PointGeometry:QgsWkbTypes.MultiPoint,
                  QgsWkbTypes.LineGeometry:QgsWkbTypes.MultiLineString,
                  QgsWkbTypes.PolygonGeometry:QgsWkbTypes.MultiPolygon}[geom_type]
        da,trans=measurement(crs,self.context,cfg)
        groups=OrderedDict()
        skipped=invalid=read=0
        source_total=0.0
        total=max(1,snap.get('count',1))
        for idx,f in enumerate(src.getFeatures(snap['request'])):
            self.check()
            if idx%250==0:
                self.setProgress((self.layer_index+min(0.65,(idx+1)/total*0.65))/len(self.snapshots)*95)
            if snap.get("selected") is not None and f.id() not in snap["selected"]:
                continue
            read+=1
            if not f.hasGeometry() or f.geometry().isEmpty():
                skipped+=1
                continue
            g=QgsGeometry(f.geometry())
            if not g.isGeosValid():
                invalid+=1
                if cfg['invalid']=='Skip invalid':
                    skipped+=1
                    continue
                if cfg['invalid']=='Repair invalid':
                    g=g.makeValid()
                    if g.isEmpty() or QgsWkbTypes.geometryType(g.wkbType())!=geom_type:
                        skipped+=1
                        continue
                else:
                    raise ValueError(f'Invalid geometry in {snap["name"]}, feature {f.id()}.')
            # Drop dimensions and normalize to a multi geometry of the original family.
            if QgsWkbTypes.isCurvedType(g.wkbType()):
                g.convertToStraightSegment()
            if QgsWkbTypes.hasZ(g.wkbType()): g.get().dropZValue()
            if QgsWkbTypes.hasM(g.wkbType()): g.get().dropMValue()
            g.convertToMultiType()
            k=group_key(f,cfg['categories'])
            if not cfg['include_null'] and any(t=='null' for t,v in k):
                skipped+=1
                continue
            value=measure_geom(g,geom_type,da,trans)
            source_total+=value
            groups.setdefault(k,[]).append((f,g,value))
        used=set()
        fields=OrderedDict()
        for name in dict.fromkeys(cfg['categories']+cfg['attrs']):
            method=cfg['aggregation'].get(name,'Mode') if cfg['dissolve'] and name not in cfg['categories'] else 'First'
            if method=='Exclude': continue
            sf=snap['fields'].field(name)
            field=QgsField(sf)
            if method in ('Mean','Sum'):
                field=QgsField(name,QVariant.Double)
            elif method=='Count':
                field=QgsField(name,QVariant.LongLong)
            elif method=='Unique values':
                field=QgsField(name,QVariant.String)
            fields[name]=field
            used.add(name.casefold())
        style_field=unique_field('geo_category',used)
        fields[style_field]=QgsField(style_field,QVariant.String)
        stats_names={}
        records=[]
        for k, items in groups.items():
            self.check()
            partitions=[items] if cfg['dissolve'] else [[item] for item in items]
            for part in partitions:
                self.check()
                fs=[item[0] for item in part]
                g=QgsGeometry.unaryUnion([item[1] for item in part]) if cfg['dissolve'] and len(part)>1 else QgsGeometry(part[0][1])
                if g.isEmpty() or QgsWkbTypes.geometryType(g.wkbType())!=geom_type:
                    raise ValueError('Dissolve produced an empty or incompatible geometry: '+key_label(k))
                if cfg['merge_lines'] and geom_type==QgsWkbTypes.LineGeometry and cfg['dissolve']:
                    g=g.mergeLines()
                g.convertToMultiType()
                attrs=OrderedDict()
                for name in dict.fromkeys(cfg['categories']+cfg['attrs']):
                    if name not in fields: continue
                    method=cfg['aggregation'].get(name,'Mode') if cfg['dissolve'] and name not in cfg['categories'] else 'First'
                    attrs[name]=plain(fs[0][name]) if method=='First' else aggregate([f[name] for f in fs],method)
                attrs[style_field]=key_id(k)
                if cfg['stats']:
                    stats=geometry_stats(g,geom_type,crs,self.context,da,trans,sum(x[2] for x in part),len(part))
                    for name,value in stats.items():
                        if name not in stats_names:
                            actual=unique_field(name,used)
                            stats_names[name]=actual
                            fields[actual]=QgsField(actual,QVariant.LongLong if isinstance(value,int) else QVariant.Double)
                        attrs[stats_names[name]]=value
                for geom in (g.asGeometryCollection() if cfg['singlepart'] and g.isMultipart() else [g]):
                    # Source counts and source length describe the dissolved group; do not duplicate on split parts.
                    if cfg['singlepart'] and g.isMultipart():
                        part_attrs=attrs.copy()
                        if cfg['stats']:
                            stat=geometry_stats(geom,geom_type,crs,self.context,da,trans,measure_geom(geom,geom_type,da,trans),1)
                            for name,value in stat.items(): part_attrs[stats_names[name]]=value
                    else:
                        part_attrs=attrs
                    nf,df=cfg['name'],cfg['description']
                    name=aggregate([f[nf] for f in fs],'Mode') if nf else key_label(k)
                    desc=aggregate([f[df] for f in fs],'Mode') if df else None
                    records.append({'key':k,'geom':geom,'attrs':part_attrs,'name':name,'description':desc})
        summary={'layer':snap['name'],'matched':read,'categories':len(groups),'output':len(records),'skipped':skipped,'invalid':invalid,
                 'source_measure':round(source_total,3),'measure_unit':'m' if geom_type==QgsWkbTypes.LineGeometry else ('m²' if geom_type==QgsWkbTypes.PolygonGeometry else 'n/a')}
        snap['style_field']=style_field
        return records,fields,summary,QgsWkbTypes.singleType(flat_wkb) if cfg['singlepart'] else flat_wkb
    def write(self,snap,records,fields,wkb,staging):
        cfg=self.cfg
        ext,driver=FORMATS[cfg['format']]
        batch=cfg['batch'] or len(self.snapshots)>1
        if cfg['batch']:
            grouped=OrderedDict()
            for r in records: grouped.setdefault(r['key'],[]).append(r)
        else:
            grouped={():records}
        for k,rows in grouped.items():
            self.check()
            if batch:
                layername=safe_name(snap['name'])+'_'+snap['id'][-8:]
                if cfg['batch'] and cfg['hierarchy']:
                    folder=staging/layername
                    for item in k: folder=folder/(safe_name(key_label((item,)))+'_'+hashlib.sha256(key_id((item,)).encode()).hexdigest()[:12])
                    folder.mkdir(parents=True,exist_ok=True)
                    path=folder/('export'+ext)
                else:
                    name=layername+('_'+safe_name(key_label(k))+'_'+hashlib.sha256(key_id(k).encode()).hexdigest()[:12] if cfg['batch'] else '')
                    path=staging/(name+ext)
            else:
                path=staging/self.output.name
            if cfg['format'] in ('KML','KMZ'):
                write_kml(path,snap['name'],rows,cfg,snap['colors'],snap['crs'],self.context,self.check,cfg['folders'])
            elif cfg['format']=='CSV':
                with path.open('w',encoding='utf-8-sig',newline='') as fp:
                    writer=csv.writer(fp)
                    wkt_name=unique_field('WKT',{n.casefold() for n in fields})
                    writer.writerow(list(fields)+[wkt_name])
                    for r in rows:
                        self.check()
                        g=self.output_geom(r['geom'],snap)
                        writer.writerow([r['attrs'].get(n) for n in fields]+[g.asWkt()])
            else:
                self.write_vector(path,rows,fields,wkb,snap,driver)
    def output_geom(self,g,snap):
        copy=QgsGeometry(g)
        target='EPSG:4326' if self.cfg['format']=='GeoJSON' else self.cfg['target_crs']
        if target:
            dst=QgsCoordinateReferenceSystem(target)
            copy.transform(QgsCoordinateTransform(snap['crs'],dst,self.context))
        return copy
    def write_vector(self,path,rows,fields,wkb,snap,driver):
        target='EPSG:4326' if driver=='GeoJSON' else self.cfg['target_crs']
        crs=QgsCoordinateReferenceSystem(target) if target else snap['crs']
        layer=QgsVectorLayer(QgsWkbTypes.displayString(wkb),'export','memory')
        layer.setCrs(crs)
        pr=layer.dataProvider()
        # DXF is geometry-only in GDAL; use category as CAD layer name.
        dxf=driver=='DXF'
        if dxf:
            pr.addAttributes([QgsField('Layer',QVariant.String)])
        else:
            pr.addAttributes(list(fields.values()))
        layer.updateFields()
        for start in range(0,len(rows),500):
            self.check()
            fs=[]
            for row in rows[start:start+500]:
                f=QgsFeature(layer.fields())
                f.setGeometry(self.output_geom(row['geom'],snap))
                f.setAttributes([key_label(row['key'])] if dxf else [row['attrs'].get(n) for n in fields])
                fs.append(f)
            if not pr.addFeatures(fs)[0]:
                raise RuntimeError('Failed to populate output layer.')
        layer.updateExtents()
        if not dxf:
            keys=dict.fromkeys(r['key'] for r in rows)
            cats=[QgsRendererCategory(key_id(k),make_symbol(layer.geometryType(),color_for(k,self.cfg,snap['colors']),self.cfg),key_label(k)) for k in keys]
            layer.setRenderer(QgsCategorizedSymbolRenderer(snap['style_field'],cats))
        opts=QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName=driver
        opts.fileEncoding='UTF-8'
        if driver=='GPKG':
            used={n.casefold() for n in fields}
            opts.layerOptions=['FID='+unique_field('geo_fid',used),'GEOMETRY_NAME='+unique_field('geo_geom',used)]
        if driver=='GeoJSON':
            opts.layerOptions=['RFC7946=YES']
        if driver=='XLSX':
            opts.overrideGeometryType=QgsWkbTypes.NoGeometry
        result=QgsVectorFileWriter.writeAsVectorFormatV3(layer,str(path),self.context,opts)
        if result[0]!=QgsVectorFileWriter.NoError:
            raise RuntimeError('Writer failed: '+str(result))
        if self.cfg['preserve_style'] and driver in ('GPKG','GeoJSON'):
            msg,ok=layer.saveNamedStyle(str(path.with_suffix('.qml')))
            if not ok: raise RuntimeError('Style save failed: '+msg)
            if driver=='GPKG':
                saved=QgsVectorLayer(str(path),'export','ogr')
                if not saved.isValid(): raise RuntimeError('Could not reopen GeoPackage to save style.')
                saved.setRenderer(layer.renderer().clone())
                err=saved.saveStyleToDatabase('GeoExport Studio','Categorized output',True,'')
                if err: raise RuntimeError('GeoPackage style save failed: '+str(err))
