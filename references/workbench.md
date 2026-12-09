# Figure workbench

## Dependencies and paths

The Python helpers require Python 3.9 or newer. SVG composition and edit comparison use only the standard library. For SVG export, discover the available `inkscape` (CLI 1.x), `rsvg-convert` (2.x with PDF support), or Python `CairoSVG` (2.7–2.8, needs system Cairo). `pdffonts`, `pdftotext` and `pdfinfo` from Poppler add PDF checks. Use `fontTools` (4.x) or `fc-match`/`fc-list` to resolve local fonts when needed. Matplotlib 3.7+ with Python's `csv` or the environment's pandas can author editable data panels. Use the declared runtime tools first. Outside Harbor, see `python3 -m pip install CairoSVG matplotlib` or the system package manager for `inkscape`, `librsvg2-bin` and `poppler-utils`. Use a case-supplied or installed font permitted for the output, and record the resolved family. For PDF labels with unsupported glyphs, locate a font containing those glyphs before exporting.

In Harbor substitute `/skills/weekly-skill` for `$SKILL` below. Select the paths required by each case. Place editable source, final previews and contract JSON in the output directory. Preserve the source specification as a companion when it is needed to reproduce future changes.

## Editable schematic interface

```sh
python3 "$SKILL/scripts/schematic.py" "$WORK/figure-spec.json" --svg "$OUT/figure.svg" --audit "$WORK/figure-audit.json"
python3 "$SKILL/scripts/figure_io.py" export "$OUT/figure.svg" --png "$OUT/figure.png" --pdf "$OUT/figure.pdf" --dpi 300 --audit "$WORK/export-audit.json"
```

`figure-spec.json` describes a diagram in SVG user units. It can specify `width` and `height` (default 960 × 540), `width_mm` (default 180, height follows the canvas ratio), `title`, `font`, optional `nodes`, `groups`, `edges`, an `evidence` object and optional `legend: true`. Node and group rectangles use `x,y,w,h` with a top-left origin. A label can be a string or a list of lines. Nodes can name a `group`. Edge IDs are unique, and each edge gives `source`, `target`, `kind`, optional `label`, optional `source_port`/`target_port` (`left`, `right`, `top`, `bottom`) and optional `via` waypoint pairs. Use `label_at: [x,y]` for deliberate label placement. Use `via: []` for an intentionally straight link. Without `via`, candidate routes prefer open lanes. For tight branches add waypoints or increase spacing if the audit flags a route. Edge kinds are `activation`, `inhibition`, `flow`, `association`, `indirect`, and `uncertain`. A confirmed indirect inhibition can use `kind: inhibition` with `dashed: true` and an evidence-backed label. Explicit `stroke` and `fill` accept six-digit RGB hex values. Node `font_size` controls editable text in user units. Physical text size in points is `font_size × width_mm / width × 72 / 25.4`.

Each scientific object uses `evidence: ["item-id"]`. The named evidence has `source`, `locator`, `statement`, and optionally `version` or `sha256`. Source paths can be absolute or relative to the spec. Local hashes are computed when omitted. The audit maps IDs to evidence, checks duplicate IDs, endpoint validity, compartment containment and potential node or route conflicts, and records edge semantics and source hashes. Verify that the cited passage or row actually supports the statement and group membership. The helper addresses modest node-link figures. Source-specific geometry, uncertainty grammar, dense panels and fitted layout may need direct SVG authoring.

Use `--audit` for diagnostics. Missing entity evidence, a missing cited local source, or positive-length overlap between distinct relationships blocks default composition. An isolated shared endpoint is allowed. Inspect `edge_overlap_pairs` for the relationship IDs. Use different ports or waypoints for reciprocal connections. A structural issue returns exit code 2 and saves the audit if requested. Pass `--allow-partial` for review to get an explicitly marked SVG preview and `partial` audit. Copy the same status and issues into the case's results. Group label overflow is estimated and recorded as a layout warning. Review actual text fit in the target renderer before delivery.

### Minimal synthetic example

The following invented equipment note is an interface example, not an official case. Save it as `demo-note.txt` next to `demo.json`.

```text
A sample moves from the intake to the chamber.
```

```json
{
  "title": "Sample transfer",
  "width": 640, "height": 260, "width_mm": 140,
  "evidence": {"s1": {"source":"demo-note.txt", "locator":"line 1", "statement":"A sample moves from the intake to the chamber."}},
  "nodes": [
    {"id":"intake", "label":"Intake", "x":50, "y":92, "w":160, "h":62, "evidence":["s1"]},
    {"id":"chamber", "label":"Chamber", "x":430, "y":92, "w":160, "h":62, "evidence":["s1"]}
  ],
  "edges": [{"id":"transfer", "source":"intake", "target":"chamber", "kind":"flow", "label":"Sample", "evidence":["s1"]}],
  "legend": true
}
```

Use `demo.json` as the input in the commands above. Example output consists of SVG layers containing the labels `Intake` and `Chamber`, an arrow pointing at `Chamber`, rendered PNG/PDF, and an audit with `transfer` linked to `demo-note.txt`, line 1.

## Data panels

Read the requested source table with its original header. Record source row keys and units for each series. Identify replicate versus summary rows and keep their treatment consistent with the work order. Preserve significant digits and nulls in the plotted data. Missing groups or values need an explicit rendering choice and denominator. Check valid ranges, duplicate row keys, missing groups and unit conversions before generating labels. For a line chart, sort within each group by the real x key and leave gaps at missing observations when appropriate. For bars, place category order and the baseline deliberately. Preserve log scales and axis transforms only where required and label them. Use color plus a secondary cue when series overlap or need grayscale readability.

Use a common ordered mapping such as `{category: (color, marker, series_id)}` for drawing and legend construction. Compare the actual plotted keys, legend keys, and expected keys for equality in the intended order. Check the artist count for each expected series and compare several vertices/error spans against the source rows, including first, last, and extrema. Set `matplotlib.rcParams['svg.fonttype'] = 'none'` before SVG export, use stable artist GIDs for panel, series, axis and legend groups, and keep `pdf.fonttype = 42` when using Matplotlib PDF. Verify the output physical size and editable text. Embed or package all required linked resources. Use explicitly labeled tables and vector annotations for supplemental case material.

## Source-preserving edits

```sh
python3 "$SKILL/scripts/figure_io.py" diff "$INPUT/original.svg" "$OUT/revised.svg" --audit "$WORK/edit-audit.json"
```

Object-ID comparison checks modified, added, removed and moved objects, plus a separate fingerprint for SVG structure without addressable IDs. Include the requested object IDs, intentional effects, and old/new values or positions in the change record. Review `modified` for unintended changes. Render and inspect before and after on the same canvas because CSS, shared definitions, and fonts can affect unchanged objects. Keep the original pristine. For relative linked images, preserve the asset and its path or intentionally embed it without rescaling.

## Export review

Render at the requested display size and at an enlarged inspection size. PDF page size and PNG pixel size must match the target and stated DPI within rounding. Inspect font glyphs and editability in the SVG and actual font embedding in the PDF. Check the orientation and destination of every arrow, text placement, symbol meanings, panel order, crop, alignment, contrasts and units. In a journal workflow confirm the profile via an actual ICC profile or a tool that reads the PDF output intent. The helper reports PNG pHYs resolution and color/profile metadata when present, and does not assign an unverified color profile. Choose PDF/PNG as previews even when a TIFF or EPS deliverable is needed. Use a proper conversion tool for that target and reopen it to confirm dimensions, resolution, profile and appearance. Keep failed checks and their cause in the result.
