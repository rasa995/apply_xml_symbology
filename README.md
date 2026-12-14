# Apply XML Symbology (QGIS Processing script)

A QGIS Processing script that applies categorized symbology from a
**Style Manager XML export** to the vector layers of the current project.

For each layer it builds a categorized renderer on a chosen field (one category
per unique value) and matches every category to the symbol in the XML whose
**name equals the field value**.

## Requirements

- QGIS 3.x (including the renamed enums of 3.36+) or QGIS 4.x
- A style XML exported from *Settings > Style Manager > Share > Export Item(s)*,
  with symbol names that match the values of your category field

## Installation

1. Download [`apply_xml_symbology.py`](apply_xml_symbology.py).
2. In QGIS open the **Processing Toolbox**.
3. Click the Python icon > **Add Script to Toolbox...** and select the file.
4. The tool appears under **Scripts > Symbology > Apply symbology from style XML**.

## Parameters

| Parameter | Description | Default |
|---|---|---|
| Layers | Vector layers to style. Leave empty to process all vector layers in the project. | all |
| Style XML | The Style Manager XML export. | – |
| Category field | Field used for the categories (matched case-insensitively). Layers without it are skipped. | `legeinheit` |
| Case-sensitive symbol name matching | Match symbol names case-sensitively. | off |
| Tolerant matching | Ignore spaces, `_` and `-` when matching. | off |
| Remove categories without a matching symbol | Otherwise unmatched values keep a default symbol so they stay visible. | off |
| Leave layer unchanged if nothing matched | Skip layers where no category found a symbol. | on |
| Save as default style in data source | Write the style to the `layer_styles` table (GeoPackage/PostGIS only). | off |

## Outputs

- **Styled layers** – number of layers that received a new renderer
- **Matched categories** – total number of categories matched to a symbol

The log lists, per layer, how many categories matched and which values had no
symbol.

## Notes

- The script changes renderers of layers in the open project, so it runs on the
  main thread (no background processing).
- Saving to the data source does not work for shapefiles or memory layers.

## License

[MIT](LICENSE)
