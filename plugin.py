# SPDX-License-Identifier: GPL-2.0-or-later
import json
import os
from pathlib import Path

from qgis.PyQt.QtCore import Qt, QSettings
from qgis.PyQt.QtGui import QAction, QColor, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QFrame, QCheckBox, QColorDialog, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsExpression, QgsFeatureRequest, QgsProject,
    QgsRendererCategory, QgsVectorLayer, QgsVectorLayerFeatureSource, QgsWkbTypes,
)
from qgis.gui import QgsProjectionSelectionWidget
from .engine import FORMATS, METHODS, PALETTES, ExportTask, color_for, key_value, make_symbol

ROOT=Path(__file__).parent

def combo(items):
    box=QComboBox()
    box.addItems(items)
    return box

def check(label, checked=False):
    box=QCheckBox(label)
    box.setChecked(checked)
    return box

def spin(lo,hi,value,suffix=''):
    x=QSpinBox()
    x.setRange(lo,hi); x.setValue(value); x.setSuffix(suffix)
    return x

def checked(widget):
    return [widget.item(i).text() for i in range(widget.count()) if widget.item(i).checkState()==Qt.CheckState.Checked]

def set_checks(widget, names):
    for i in range(widget.count()):
        it=widget.item(i); it.setCheckState(Qt.CheckState.Checked if it.text() in names else Qt.CheckState.Unchecked)

def fill_checks(widget,names,selected):
    widget.clear()
    for name in names:
        it=QListWidgetItem(name); it.setFlags(it.flags()|Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if name in selected else Qt.CheckState.Unchecked)
        widget.addItem(it)
def note(text):
    l=QLabel(text); l.setWordWrap(True); l.setStyleSheet('color: palette(mid);'); return l

class ExportDialog(QDialog):
    def __init__(self,iface):
        super().__init__(iface.mainWindow())
        self.iface=iface
        self.task=None
        self.color='#1768ac'
        self.setWindowTitle('GeoExport Studio 2.0.2')
        self.setWindowIcon(QIcon(str(ROOT/'icon.svg')))
        self.resize(740,670)
        self.setMinimumSize(620,550)
        root=QVBoxLayout(self)
        title=QLabel('GeoExport Studio')
        title.setStyleSheet('font-size: 21px; font-weight: 600;')
        root.addWidget(title)
        root.addWidget(note('Categorize, dissolve, style and export vector data.'))
        self.tabs=QTabWidget(); root.addWidget(self.tabs,1)
        input_form=self.tab('Input')
        self.layers=QListWidget(); self.layers.setMinimumHeight(125)
        self.layers.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        input_form.addRow('Vector layers',self.layers)
        self.scope=combo(['All features','Selected features only','Current map extent'])
        input_form.addRow('Feature scope',self.scope)
        self.expression=QPlainTextEdit(); self.expression.setPlaceholderText('Optional QGIS expression, e.g. "status" = \'active\''); self.expression.setMaximumHeight(75)
        input_form.addRow('Attribute filter',self.expression)
        self.invalid=combo(['Fail on invalid','Skip invalid','Repair invalid'])
        input_form.addRow('Invalid geometry',self.invalid)
        input_form.addRow(note('Select one or more point, line or polygon layers. With multiple layers, only shared fields of matching type are offered.'))
        cat_form=self.tab('Categorize')
        self.categories=QListWidget(); self.categories.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        cat_form.addRow('Category fields',self.categories)
        moves=QHBoxLayout()
        for label,delta in [('Move up',-1),('Move down',1)]:
            b=QPushButton(label); b.clicked.connect(lambda _,d=delta:self.move_category(d)); moves.addWidget(b)
        cat_form.addRow('',moves)
        self.include_null=check('Include NULL categories',True)
        cat_form.addRow(self.include_null)
        cat_form.addRow(note('Check one or more fields. Field order determines grouping and KML folder hierarchy. Leave unchecked for uncategorized export.'))
        dissolve_form=self.tab('Dissolve & fields')
        self.dissolve=check('Dissolve features by category')
        self.merge_lines=check('Merge connected lines after dissolve')
        self.singlepart=check('Split multipart output into singleparts')
        dissolve_form.addRow(self.dissolve); dissolve_form.addRow(self.merge_lines); dissolve_form.addRow(self.singlepart)
        self.attrs=QTableWidget(0,2); self.attrs.setHorizontalHeaderLabels(['Export attribute','Dissolve aggregation'])
        self.attrs.horizontalHeader().setStretchLastSection(True)
        self.attrs.setColumnWidth(0,220)
        dissolve_form.addRow(self.attrs)
        buttons=QHBoxLayout()
        for label,state in [('Select all',Qt.CheckState.Checked),('Clear all',Qt.CheckState.Unchecked)]:
            b=QPushButton(label); b.clicked.connect(lambda _,s=state:self.set_attrs(s)); buttons.addWidget(b)
        dissolve_form.addRow(buttons)
        dissolve_form.addRow(note('Category fields are always retained. Mode preserves the most frequent non-empty value. Aggregation is only applied when dissolve is enabled.'))
        style_form=self.tab('Style')
        self.style=combo(['Existing categorized colors','Stable unique colors','Color palette','Fixed color'])
        self.palette=combo(list(PALETTES))
        self.color_btn=QPushButton(); self.refresh_color(); self.color_btn.clicked.connect(self.choose_color)
        self.width=spin(1,20,3,' px'); self.size=spin(1,15,3,' mm'); self.opacity=spin(5,100,45,' %')
        self.preserve_style=check('Save QGIS style (.qml) for GeoPackage and GeoJSON',True)
        style_form.addRow('Color method',self.style); style_form.addRow('Palette / fallback',self.palette); style_form.addRow('Fixed color',self.color_btn)
        style_form.addRow('Line width',self.width); style_form.addRow('Point size',self.size); style_form.addRow('Polygon opacity',self.opacity); style_form.addRow(self.preserve_style)
        self.apply_style=QPushButton('Apply categorized symbology to source layers'); self.apply_style.clicked.connect(self.apply_source_style)
        style_form.addRow(self.apply_style)
        style_form.addRow(note('Existing colors are reused when a source renderer matches a single category field. Missing categories receive deterministic fallback colors; no features are omitted.'))
        export_form=self.tab('Export')
        self.format=combo(list(FORMATS)); export_form.addRow('Format',self.format)
        self.batch=check('Separate file for each category'); self.hierarchy=check('Nested category directories'); self.folders=check('KML/KMZ category folders',True)
        export_form.addRow(self.batch); export_form.addRow(self.hierarchy); export_form.addRow(self.folders)
        self.name=combo(['(Category)']); self.description=combo(['(None)'])
        export_form.addRow('KML name field',self.name); export_form.addRow('KML description field',self.description)
        self.stats=check('Add geometry statistics and source count',True); export_form.addRow(self.stats)
        self.measure=combo(['Geodesic (WGS 84)','Planar (projected CRS)']); self.measure_crs=QgsProjectionSelectionWidget(); self.measure_crs.setCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        export_form.addRow('Measurement method',self.measure); export_form.addRow('Measurement CRS',self.measure_crs)
        self.change_crs=check('Reproject output'); self.target_crs=QgsProjectionSelectionWidget(); self.target_crs.setCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
        export_form.addRow(self.change_crs); export_form.addRow('Output CRS',self.target_crs)
        self.output=QLineEdit(); self.output.setPlaceholderText('Choose a new output file or folder')
        browse=QPushButton('Browse…'); browse.clicked.connect(self.browse)
        r=QHBoxLayout(); r.addWidget(self.output,1); r.addWidget(browse)
        export_form.addRow('Output path',r)
        self.load_output=check('Load exported spatial files into QGIS'); export_form.addRow(self.load_output)
        self.export_note=note('KML/KMZ and GeoJSON use WGS 84. CSV includes WKT. XLSX is tabular; DXF is geometry-only. Existing outputs are not overwritten.')
        export_form.addRow(self.export_note)
        preset_row=QHBoxLayout()
        save=QPushButton('Save preset'); load=QPushButton('Load preset')
        save.clicked.connect(self.save_preset); load.clicked.connect(self.load_preset)
        preset_row.addWidget(save); preset_row.addWidget(load); preset_row.addStretch()
        root.addLayout(preset_row)
        self.status=QLabel('Ready'); self.status.setWordWrap(True); root.addWidget(self.status)
        self.progress=QProgressBar(); self.progress.setRange(0,100); self.progress.hide(); root.addWidget(self.progress)
        row=QHBoxLayout()
        self.preview=QPushButton('Preview'); self.export=QPushButton('Export'); self.export.setDefault(True)
        self.cancel=QPushButton('Cancel task'); self.cancel.setEnabled(False); self.close_btn=QPushButton('Close')
        self.preview.clicked.connect(lambda:self.start(True)); self.export.clicked.connect(lambda:self.start(False)); self.cancel.clicked.connect(self.cancel_task); self.close_btn.clicked.connect(self.reject)
        for b in [self.preview,self.export,self.cancel,self.close_btn]: row.addWidget(b)
        root.addLayout(row)
        self.layers.itemChanged.connect(self.refresh_fields)
        self.dissolve.toggled.connect(self.refresh_controls); self.batch.toggled.connect(self.refresh_controls)
        self.format.currentTextChanged.connect(self.refresh_controls); self.measure.currentTextChanged.connect(self.refresh_controls)
        self.change_crs.toggled.connect(self.refresh_controls)
        self.fill_layers()
        self.refresh_controls()
    def tab(self,label):
        from qgis.PyQt.QtWidgets import QScrollArea
        page=QWidget(); form=QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setContentsMargins(12,12,12,12)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(page)
        self.tabs.addTab(scroll,label)
        return form
    def fill_layers(self):
        active=self.iface.activeLayer()
        self.layers.blockSignals(True)
        self.layers.clear()
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer,QgsVectorLayer) and layer.isValid() and layer.geometryType() in (Qgis.GeometryType.Point,Qgis.GeometryType.Line,Qgis.GeometryType.Polygon):
                it=QListWidgetItem(layer.name()); it.setData(Qt.ItemDataRole.UserRole,layer.id()); it.setFlags(it.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if active and layer.id()==active.id() else Qt.CheckState.Unchecked); self.layers.addItem(it)
        if self.layers.count() and not self.selected_layers(): self.layers.item(0).setCheckState(Qt.CheckState.Checked)
        self.layers.blockSignals(False); self.refresh_fields()
    def selected_layers(self):
        return [l for i in range(self.layers.count()) if self.layers.item(i).checkState()==Qt.CheckState.Checked
                for l in [QgsProject.instance().mapLayer(self.layers.item(i).data(Qt.ItemDataRole.UserRole))] if l is not None]
    def refresh_fields(self):
        layers=self.selected_layers()
        old_cat=checked(self.categories); old_attrs=self.attribute_settings(); old_name=self.name.currentText(); old_desc=self.description.currentText()
        names=[]
        if layers:
            names=[f.name() for f in layers[0].fields() if all(l.fields().indexOf(f.name())>=0 and l.fields().field(f.name()).type()==f.type() for l in layers)]
        order=[n for n in old_cat if n in names]+[n for n in names if n not in old_cat]
        fill_checks(self.categories,order,old_cat)
        self.attrs.setRowCount(0)
        for n in names:
            i=self.attrs.rowCount(); self.attrs.insertRow(i)
            it=QTableWidgetItem(n); it.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsUserCheckable|Qt.ItemFlag.ItemIsSelectable)
            it.setCheckState(Qt.CheckState.Checked if not old_attrs or n in old_attrs and old_attrs[n][0] else Qt.CheckState.Unchecked)
            self.attrs.setItem(i,0,it)
            methods=[m for m in METHODS if m not in ('Sum','Mean') or layers[0].fields().field(n).isNumeric()]
            box=combo(methods); box.setCurrentText(old_attrs.get(n,(True,'Mode'))[1]); self.attrs.setCellWidget(i,1,box)
        for widget,initial,old in [(self.name,'(Category)',old_name),(self.description,'(None)',old_desc)]:
            widget.clear(); widget.addItems([initial]+names); widget.setCurrentText(old)
        self.refresh_controls()
    def move_category(self,delta):
        i=self.categories.currentRow()
        if 0<=i+delta<self.categories.count() and i>=0:
            item=self.categories.takeItem(i); self.categories.insertItem(i+delta,item); self.categories.setCurrentRow(i+delta)
    def set_attrs(self,state):
        for i in range(self.attrs.rowCount()): self.attrs.item(i,0).setCheckState(state)
    def attribute_settings(self):
        return {self.attrs.item(i,0).text():(self.attrs.item(i,0).checkState()==Qt.CheckState.Checked,self.attrs.cellWidget(i,1).currentText()) for i in range(self.attrs.rowCount())}
    def refresh_controls(self,*args):
        self.hierarchy.setEnabled(self.batch.isChecked()); self.merge_lines.setEnabled(self.dissolve.isChecked())
        self.measure_crs.setEnabled(self.measure.currentIndex()==1)
        wgs=self.format.currentText() in ('KML','KMZ','GeoJSON')
        self.change_crs.setEnabled(not wgs); self.target_crs.setEnabled(not wgs and self.change_crs.isChecked())
        self.folders.setEnabled(self.format.currentText() in ('KML','KMZ'))
        self.name.setEnabled(self.folders.isEnabled()); self.description.setEnabled(self.folders.isEnabled())
        for i in range(self.attrs.rowCount()): self.attrs.cellWidget(i,1).setEnabled(self.dissolve.isChecked())
    def choose_color(self):
        color=QColorDialog.getColor(QColor(self.color),self)
        if color.isValid(): self.color=color.name(); self.refresh_color()
    def refresh_color(self):
        self.color_btn.setText(self.color); self.color_btn.setStyleSheet('border: 2px solid '+self.color+'; padding: 4px;')
    def browse(self):
        fmt=self.format.currentText(); ext=FORMATS[fmt][0]
        if self.batch.isChecked() or len(self.selected_layers())>1:
            parent=QFileDialog.getExistingDirectory(self,'Select parent directory',self.output.text() or os.path.expanduser('~'))
            if parent:
                base=Path(parent)/'geoexport'; i=2; path=base
                while path.exists(): path=base.with_name(base.name+f'_{i}'); i+=1
                self.output.setText(str(path))
        else:
            path,_=QFileDialog.getSaveFileName(self,'Export to',self.output.text(),fmt+' (*'+ext+')')
            if path: self.output.setText(path if path.lower().endswith(ext) else path+ext)
    def config(self):
        attrs=self.attribute_settings()
        fmt=self.format.currentText()
        target='EPSG:4326' if fmt=='GeoJSON' else (self.target_crs.crs().authid() or self.target_crs.crs().toWkt()) if self.change_crs.isChecked() and fmt not in ('KML','KMZ') else ''
        return dict(categories=checked(self.categories),attrs=[n for n,(on,m) in attrs.items() if on],aggregation={n:m for n,(on,m) in attrs.items()},
                    dissolve=self.dissolve.isChecked(),merge_lines=self.merge_lines.isChecked(),singlepart=self.singlepart.isChecked(),
                    include_null=self.include_null.isChecked(),invalid=self.invalid.currentText(),style=self.style.currentText(),palette=self.palette.currentText(),color=self.color,
                    width=self.width.value(),size=self.size.value(),opacity=self.opacity.value(),preserve_style=self.preserve_style.isChecked(),
                    format=fmt,batch=self.batch.isChecked(),hierarchy=self.hierarchy.isChecked(),folders=self.folders.isChecked(),
                    name='' if self.name.currentIndex()==0 else self.name.currentText(),description='' if self.description.currentIndex()==0 else self.description.currentText(),
                    stats=self.stats.isChecked(),measure=self.measure.currentText(),measure_crs=self.measure_crs.crs().authid() or self.measure_crs.crs().toWkt(),target_crs=target,
                    scope=self.scope.currentText(),expression=self.expression.toPlainText().strip(),load_output=self.load_output.isChecked())
    def save_preset(self):
        path,_=QFileDialog.getSaveFileName(self,'Save reusable export preset','','JSON (*.json)')
        if path:
            try: Path(path if path.endswith('.json') else path+'.json').write_text(json.dumps(self.config(),indent=2),encoding='utf-8')
            except Exception as e: QMessageBox.warning(self,'Preset',str(e))
    def load_preset(self):
        path,_=QFileDialog.getOpenFileName(self,'Load export preset','','JSON (*.json)')
        if not path: return
        try:
            c=json.loads(Path(path).read_text(encoding='utf-8'))
            for k,w in [('dissolve',self.dissolve),('merge_lines',self.merge_lines),('singlepart',self.singlepart),('include_null',self.include_null),('preserve_style',self.preserve_style),('batch',self.batch),('hierarchy',self.hierarchy),('folders',self.folders),('stats',self.stats),('load_output',self.load_output)]:
                if k in c: w.setChecked(bool(c[k]))
            for k,w in [('scope',self.scope),('invalid',self.invalid),('style',self.style),('palette',self.palette),('format',self.format),('measure',self.measure),('name',self.name),('description',self.description)]:
                if k in c: w.setCurrentText(c[k])
            for k,w in [('width',self.width),('size',self.size),('opacity',self.opacity)]:
                if k in c: w.setValue(int(c[k]))
            names=[self.categories.item(i).text() for i in range(self.categories.count())]
            cats=[n for n in c.get('categories',[]) if n in names]; fill_checks(self.categories,cats+[n for n in names if n not in cats],cats)
            for i in range(self.attrs.rowCount()):
                n=self.attrs.item(i,0).text(); self.attrs.item(i,0).setCheckState(Qt.CheckState.Checked if n in c.get('attrs',[]) else Qt.CheckState.Unchecked)
                self.attrs.cellWidget(i,1).setCurrentText(c.get('aggregation',{}).get(n,'Mode'))
            self.expression.setPlainText(c.get('expression',''))
            self.color=c.get('color',self.color); self.refresh_color()
            self.measure_crs.setCrs(QgsCoordinateReferenceSystem(c.get('measure_crs','EPSG:3857')))
            self.change_crs.setChecked(bool(c.get('target_crs')))
            if c.get('target_crs'): self.target_crs.setCrs(QgsCoordinateReferenceSystem(c['target_crs']))
            self.refresh_controls()
        except Exception as e: QMessageBox.warning(self,'Preset',str(e))
    def existing_colors(self,layer,cfg):
        renderer=layer.renderer()
        if len(cfg['categories'])==1 and isinstance(renderer,QgsCategorizedSymbolRenderer) and renderer.classAttribute()==cfg['categories'][0]:
            return {(key_value(cat.value()),):cat.symbol().color().name(QColor.NameFormat.HexArgb) for cat in renderer.categories() if cat.symbol()}
        return {}
    def apply_source_style(self):
        cfg=self.config()
        if len(cfg['categories'])!=1:
            QMessageBox.information(self,'Source symbology','Select exactly one category field to apply a renderer to the source. Multi-field styling is available in exported data.')
            return
        for layer in self.selected_layers():
            field=cfg['categories'][0]; values=layer.uniqueValues(layer.fields().indexOf(field)); existing=self.existing_colors(layer,cfg)
            cats=[QgsRendererCategory(v,make_symbol(layer.geometryType(),color_for((key_value(v),),cfg,existing),cfg),str(v)) for v in sorted(values,key=str)]
            layer.setRenderer(QgsCategorizedSymbolRenderer(field,cats)); layer.triggerRepaint(); self.iface.layerTreeView().refreshLayerSymbology(layer.id())
        self.status.setText('Source layer symbology updated.')
    def snapshots(self,cfg):
        layers=self.selected_layers()
        if not layers: raise ValueError('Select at least one vector layer.')
        expression=QgsExpression(cfg['expression'])
        if cfg['expression'] and expression.hasParserError(): raise ValueError(expression.parserErrorString())
        result=[]
        context=QgsProject.instance().transformContext()
        for layer in layers:
            if not layer.crs().isValid(): raise ValueError('Invalid source CRS: '+layer.name())
            missing=set(expression.referencedColumns())-set(layer.fields().names()) if cfg['expression'] else set()
            if missing and QgsFeatureRequest.ALL_ATTRIBUTES not in missing: raise ValueError('Filter references missing fields in '+layer.name()+': '+', '.join(sorted(missing)))
            req=QgsFeatureRequest()
            if cfg['expression']: req.setFilterExpression(cfg['expression'])
            selected=None
            if cfg['scope']=='Selected features only': selected=set(layer.selectedFeatureIds())
            if cfg['scope']=='Current map extent':
                canvas=self.iface.mapCanvas()
                tr=QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),layer.crs(),context)
                req.setFilterRect(tr.transformBoundingBox(canvas.extent()))
                req.setFlags(Qgis.FeatureRequestFlag.ExactIntersect)
            result.append(dict(id=layer.id(),name=layer.name(),source=QgsVectorLayerFeatureSource(layer),fields=layer.fields(),crs=layer.crs(),
                               wkb=layer.wkbType(),request=req,selected=selected,count=max(1,layer.featureCount()),colors=self.existing_colors(layer,cfg)))
        return result,context
    def start(self,preview):
        if self.task: return
        try:
            cfg=self.config()
            # Splitting changes source aggregate semantics; avoid ambiguous combinations.
            if cfg['singlepart'] and cfg['dissolve'] and cfg['stats']:
                raise ValueError('Disable source statistics or singlepart splitting when dissolving; source totals cannot be allocated reliably across parts.')
            snaps,context=self.snapshots(cfg)
            output=self.output.text().strip()
            if not preview:
                if not output: raise ValueError('Choose a new output file or folder.')
                output=str(Path(output).expanduser().absolute())
                if not cfg['batch'] and len(snaps)==1:
                    ext=FORMATS[cfg['format']][0]
                    if not output.lower().endswith(ext): output+=ext
                if Path(output).exists(): raise ValueError('Output already exists. Choose a new path.')
            self.task=ExportTask(snaps,cfg,context,output,preview)
            self.task.progressChanged.connect(lambda p:self.progress.setValue(int(p)))
            self.task.taskCompleted.connect(lambda:self.finished_task(True))
            self.task.taskTerminated.connect(lambda:self.finished_task(False))
            self.tabs.setEnabled(False); self.preview.setEnabled(False); self.export.setEnabled(False); self.cancel.setEnabled(True)
            self.progress.setValue(0); self.progress.show(); self.status.setText('Processing vector data…')
            QgsApplication.taskManager().addTask(self.task)
        except Exception as e: QMessageBox.warning(self,'GeoExport Studio',str(e))
    def cancel_task(self):
        if self.task: self.task.cancel(); self.status.setText('Cancelling…')
    def finished_task(self,ok):
        task=self.task
        if not task: return
        self.task=None
        self.tabs.setEnabled(True); self.preview.setEnabled(True); self.export.setEnabled(True); self.cancel.setEnabled(False)
        self.progress.hide()
        if not ok:
            self.status.setText(task.error or 'Task cancelled.')
            QMessageBox.warning(self,'GeoExport Studio',task.error or 'Task cancelled.')
            return
        report='\n'.join(f"{s['layer']}: {s['matched']} matched; {s['categories']} categories; {s['output']} output; {s['skipped']} skipped; source measure {s['source_measure']:,.3f} {s['measure_unit']}" for s in task.result)
        if task.created: report+='\n\nSaved: '+', '.join(task.created)
        self.status.setText('Preview complete.' if task.preview else 'Export complete.')
        if task.cfg['load_output'] and not task.preview:
            paths=[]
            for p in map(Path,task.created):
                paths.extend(p.rglob('*') if p.is_dir() else [p])
            for p in paths:
                if p.suffix.lower() in ('.gpkg','.shp','.geojson'):
                    self.iface.addVectorLayer(str(p),p.stem,'ogr')
        QMessageBox.information(self,'Export preview' if task.preview else 'Export complete',report)
    def reject(self):
        if self.task:
            QMessageBox.information(self,'Task running','Cancel the task or wait for it to finish before closing.')
            return
        super().reject()
    def closeEvent(self,event):
        if self.task: event.ignore()
        else: super().closeEvent(event)

class GeoExportStudio:
    def __init__(self,iface): self.iface=iface; self.action=None; self.dialog=None
    def initGui(self):
        self.action=QAction(QIcon(str(ROOT/'icon.svg')),'GeoExport Studio',self.iface.mainWindow())
        self.action.triggered.connect(self.run); self.iface.addPluginToVectorMenu('&GeoExport Studio',self.action); self.iface.addToolBarIcon(self.action)
    def unload(self):
        if self.dialog and self.dialog.task: self.dialog.task.cancel()
        if self.dialog: self.dialog.hide()
        if self.action:
            self.iface.removePluginVectorMenu('&GeoExport Studio',self.action); self.iface.removeToolBarIcon(self.action)
    def run(self):
        if self.dialog and self.dialog.isVisible(): self.dialog.raise_(); self.dialog.activateWindow(); return
        self.dialog=ExportDialog(self.iface)
        self.dialog.show()
