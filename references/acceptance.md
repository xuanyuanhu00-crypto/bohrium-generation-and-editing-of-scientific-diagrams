# Evidence-to-artifact acceptance

Keep the source files and pending requirements intact. Write `/app/work/obligations.json` before drawing. Use one small assertion per required entity, claim, endpoint, visible label or data mapping. A long evidence note can support several different assertions. Include an unresolved assertion if a required item has no usable evidence. Use stable SVG IDs and put the matching evidence IDs in the graphic object's `data-evidence` attribute. An ID can refer to an ordinary group, path, shape or text. Bind assertions to actual editable objects and check the content at its real location.

## Minimal synthetic checklist

`note.txt`, line 1 reads `The intake feeds the chamber.` This example uses one editable arrow with id `transfer` and two nodes with ids `intake` and `chamber`.

```json
{
  "evidence": {
    "e1": {"source": "note.txt", "locator": "line 1", "quote": "The intake feeds the chamber."}
  },
  "assertions": [
    {"id": "direction", "object_id": "transfer", "evidence": ["e1"], "endpoint": "arrow", "source_id": "intake", "target_id": "chamber"}
  ]
}
```

- Start with the actual case geometry and stable IDs. Add `label` for an exact worked evidence-backed SVG label, and `pdf_label` when the brief calls for extractable text in the rendered PDF. Set `endpoint` to `arrow`, `bar` or `none` only when it is the expected endpoint shape. Compare the original graphic directly for unusual mark types. Use native `<text>` to keep names editable.
- For plain text, cite a one-based `line N` or `lines N-M` and a matching quote. For PDF, use the actual page number and text when available. Inspect original PDF panels, formulas or tables directly when the facts are visual or unavailable in extracted text. For CSV, supply a `csv` record with `key_column`, `key`, `column`, and the original `value` string. For XLSX, the optional `xlsx` record takes `sheet`, `cell` and the original `value` and can use available openpyxl. Include units and transformations in your scientific review. The machine check of a quote, cell or identifier establishes the match of the cited content. Scientific interpretation still needs source review.
- When a real source requires visual or table review, retain the actual locator and add `inspection` with `method` (`model_visual`, `human_visual`, `model_table`, or `human_table`), a precise `observed` statement and `decision` (`supports`, `uncertain`, or `contradicts`). Use these fields after opening the actual evidence. The audit records supported inspections as reviewed separately from exact mechanical matches.
- Use `separate_paths: [["forward", "feedback"]]` if two semantic relationships need separate visible routes. For an existing SVG, pass `--original-svg` and include `edit`, for example `{"modified":["feedback"], "added":[], "removed":[], "reparented":[], "allow_unaddressed":false}`. Inspect any authorized shared element changes and compare real before/after renders at identical settings. A structural diff alone cannot establish that unaffected objects look identical.

## Run on the actual final files

Use the supplied source and contract paths; the following filenames and 300 DPI are examples. Source paths in the checklist resolve from its parent or may be absolute. Run all three commands after a repair changes the editable source or the settings.

```sh
SKILL=/skills/weekly-skill
WORK=/app/work
OUT=/app/output
python3 "$SKILL/scripts/figure_io.py" export "$OUT/figure.svg" --png "$OUT/figure.png" --pdf "$OUT/figure.pdf" --dpi 300 --audit "$WORK/export-audit.json"
python3 "$SKILL/scripts/obligations.py" --contract "$WORK/obligations.json" --svg "$OUT/figure.svg" --pdf "$OUT/figure.pdf" --png "$OUT/figure.png" --out "$WORK/obligations-audit.json"
python3 "$SKILL/scripts/case_gate.py" --case /input/case.json --result "$OUT/result.json" --export-audit "$WORK/export-audit.json" --obligations-audit "$WORK/obligations-audit.json" --output-dir "$OUT" --report "$WORK/case-gate.json" --expected-svg figure.svg --expected-png figure.png --expected-pdf figure.pdf --dpi 300
```

The last command reads your assembled `result.json`. Use exactly the input's required fields, types, status vocabulary and result paths. Add `--width-mm`, `--height-mm` and `--embedded-fonts` when relevant to the work order. Keep provenance, method notes and manual reviews in case-appropriate fields or in companion files permitted by the contract. Compare physical size, raster dimensions, actual visibility and font/output requirements. `pypdf` or Poppler can provide PDF checks when available. Packaging dependencies and rendering tools are listed in [the workbench](workbench.md).

Exit 0 indicates that the stated mechanical checks passed. An incomplete report should identify the actual missing fact, invalid object, outdated file or impossible check. Repair it if possible and rerun. If the constraint cannot be met, preserve the usable deliverable and carry the exact limitation into the case result. Record unresolved scientific meaning and visual judgments separately from the machine observations.
