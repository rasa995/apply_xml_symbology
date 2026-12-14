"""
Processing script: apply categorized symbology from a QGIS Style Manager XML
to vector layers of the current project.

For each layer, a categorized renderer is built on the chosen field (one
category per unique value). Each category is then matched to a symbol in the
XML whose NAME equals the category value (QgsCategorizedSymbolRenderer.matchToSymbols).

Install: Processing Toolbox > Scripts (Python icon) > Add Script to Toolbox...
"""

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import (
    NULL,
    Qgis,
    QgsProject,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterFile,
    QgsProcessingParameterString,
    QgsProcessingParameterBoolean,
    QgsProcessingOutputNumber,
    QgsStyle,
    QgsSymbol,
    QgsRendererCategory,
    QgsCategorizedSymbolRenderer,
    QgsVectorLayer,
    QgsMapLayer,
)

# Enum names changed in QGIS 3.36; support both old and new versions.
try:
    VECTOR_ANY = Qgis.ProcessingSourceType.VectorAnyGeometry
except AttributeError:
    VECTOR_ANY = QgsProcessing.TypeVectorAnyGeometry


class ApplyXmlSymbology(QgsProcessingAlgorithm):
    LAYERS = "LAYERS"
    XML = "XML"
    FIELD = "FIELD"
    CASE_SENSITIVE = "CASE_SENSITIVE"
    TOLERANT = "TOLERANT"
    DROP_UNMATCHED = "DROP_UNMATCHED"
    SKIP_NO_MATCH = "SKIP_NO_MATCH"
    SAVE_DB = "SAVE_DB"

    OUT_STYLED = "STYLED_LAYERS"
    OUT_MATCHED = "MATCHED_CATEGORIES"

    # ------------------------------------------------------------------ meta
    def tr(self, s):
        return QCoreApplication.translate("ApplyXmlSymbology", s)

    def createInstance(self):
        return ApplyXmlSymbology()

    def name(self):
        return "apply_xml_symbology"

    def displayName(self):
        return self.tr("Apply symbology from style XML")

    def group(self):
        return self.tr("Symbology")

    def groupId(self):
        return "symbology"

    def shortHelpString(self):
        return self.tr(
            "Builds a categorized renderer on the chosen field for each selected "
            "vector layer of the current project and matches every category to "
            "a symbol in a Style Manager XML export (symbol name = field value).\n\n"
            "Layers: leave empty to process all vector layers of the project. "
            "Layers without the field are skipped. The field name is matched "
            "case-insensitively.\n\n"
            "Remove unmatched categories: otherwise values without a symbol in "
            "the XML keep a default symbol so they stay visible.\n\n"
            "Save as default style in data source: writes the style into the "
            "GeoPackage/PostGIS layer_styles table (not possible for shapefiles "
            "or memory layers)."
        )

    def flags(self):
        # Changes renderers of live project layers -> must run on the main thread.
        try:
            return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading
        except AttributeError:
            return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    # ------------------------------------------------------------ parameters
    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers(
            self.LAYERS, self.tr("Layers (empty = all vector layers in project)"),
            VECTOR_ANY, optional=True))
        self.addParameter(QgsProcessingParameterFile(
            self.XML, self.tr("Style XML (Style Manager export)"), extension="xml"))
        self.addParameter(QgsProcessingParameterString(
            self.FIELD, self.tr("Category field"), defaultValue="legeinheit"))
        self.addParameter(QgsProcessingParameterBoolean(
            self.CASE_SENSITIVE, self.tr("Case-sensitive symbol name matching"),
            defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.TOLERANT, self.tr("Tolerant matching (ignore spaces, '_', '-')"),
            defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.DROP_UNMATCHED, self.tr("Remove categories without a matching symbol"),
            defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SKIP_NO_MATCH, self.tr("Leave layer unchanged if nothing matched"),
            defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SAVE_DB, self.tr("Save as default style in data source (GPKG/PostGIS)"),
            defaultValue=False))

        self.addOutput(QgsProcessingOutputNumber(self.OUT_STYLED, self.tr("Styled layers")))
        self.addOutput(QgsProcessingOutputNumber(self.OUT_MATCHED, self.tr("Matched categories")))

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _save_style(lyr):
        """Save style as default in the data source. Returns (ok, message)."""
        if hasattr(lyr, "saveStyleToDatabaseV2"):  # QGIS 4.0+
            res, err = lyr.saveStyleToDatabaseV2("default", "Applied from XML", True, "")
            # Result is a plain enum in PyQGIS 4 (no '&'), so compare the int values.
            v = lambda x: x.value if hasattr(x, "value") else int(x)
            R = QgsMapLayer.SaveStyleResult
            failed = bool(v(res) & (v(R.DatabaseWriteFailed) | v(R.QmlGenerationFailed)))
            if not failed and v(res) & v(R.SldGenerationFailed):
                return True, "QML saved, SLD could not be generated"
            return (not failed), err
        err = lyr.saveStyleToDatabase("default", "Applied from XML", True, "")  # QGIS 3
        return (not err), err

    # ------------------------------------------------------------- algorithm
    def processAlgorithm(self, parameters, context, feedback):
        xml = self.parameterAsFile(parameters, self.XML, context)
        want = self.parameterAsString(parameters, self.FIELD, context).strip().lower()
        case = self.parameterAsBoolean(parameters, self.CASE_SENSITIVE, context)
        tolerant = self.parameterAsBoolean(parameters, self.TOLERANT, context)
        drop = self.parameterAsBoolean(parameters, self.DROP_UNMATCHED, context)
        skip_none = self.parameterAsBoolean(parameters, self.SKIP_NO_MATCH, context)
        save_db = self.parameterAsBoolean(parameters, self.SAVE_DB, context)

        if not want:
            raise QgsProcessingException(self.tr("No category field given."))

        style = QgsStyle()
        style.createMemoryDatabase()
        if not style.importXml(xml):
            raise QgsProcessingException(
                self.tr("Could not import '{}' - is it a Style Manager XML export?").format(xml))
        feedback.pushInfo(self.tr("Style loaded: {} symbols").format(style.symbolCount()))

        # Resolve to the actual layer objects in the open project.
        project = context.project() or QgsProject.instance()
        chosen = self.parameterAsLayerList(parameters, self.LAYERS, context)
        if chosen:
            layers = [project.mapLayer(l.id()) or l for l in chosen]
        else:
            layers = list(project.mapLayers().values())
        layers = [l for l in layers if isinstance(l, QgsVectorLayer) and l.isSpatial()]

        if not layers:
            raise QgsProcessingException(self.tr("No vector layers to process."))

        try:
            from qgis.utils import iface
        except ImportError:
            iface = None

        styled = matched_total = 0
        total = len(layers)

        for i, lyr in enumerate(layers):
            if feedback.isCanceled():
                break
            feedback.setProgress(100.0 * i / total)

            fld = next((f.name() for f in lyr.fields() if f.name().lower() == want), None)
            if not lyr.isValid() or not fld:
                feedback.pushInfo(f"{lyr.name()}: skipped (invalid or no '{want}')")
                continue

            gt = lyr.geometryType()
            idx = lyr.fields().indexOf(fld)
            vals = sorted((v for v in lyr.uniqueValues(idx)
                           if v is not None and v != NULL), key=str)
            if not vals:
                feedback.pushInfo(f"{lyr.name()}: skipped (no values in '{fld}')")
                continue

            r = QgsCategorizedSymbolRenderer(
                fld, [QgsRendererCategory(v, QgsSymbol.defaultSymbol(gt), str(v)) for v in vals])
            n, missing, _ = r.matchToSymbols(
                style, QgsSymbol.symbolTypeForGeometryType(gt), case, tolerant)

            if not n and skip_none:
                feedback.reportError(
                    f"{lyr.name()}: 0/{len(vals)} matched - layer left unchanged", False)
                continue

            # 'missing' holds the unmatched category VALUES (not category objects).
            miss = {str(v) for v in missing}
            if drop and miss:
                for k in reversed(range(len(r.categories()))):
                    if str(r.categories()[k].value()) in miss:
                        r.deleteCategory(k)

            lyr.setRenderer(r)
            lyr.triggerRepaint()
            lyr.emitStyleChanged()
            if iface:
                iface.layerTreeView().refreshLayerSymbology(lyr.id())

            styled += 1
            matched_total += n
            msg = f"{lyr.name()}: {n}/{len(vals)} matched"

            if save_db:
                ok, err = self._save_style(lyr)
                msg += " - saved to data source" if ok else f" - not saved: {err}"

            feedback.pushInfo(msg)
            if missing:
                names = [n if n.strip() else "<empty>" for n in sorted(miss)]
                more = f" (+{len(names) - 10} more)" if len(names) > 10 else ""
                feedback.pushInfo(f"    no symbol for: {', '.join(names[:10])}{more}")

        feedback.setProgress(100)
        feedback.pushInfo(self.tr("Done: {} layer(s) styled, {} categories matched")
                          .format(styled, matched_total))
        return {self.OUT_STYLED: styled, self.OUT_MATCHED: matched_total}
