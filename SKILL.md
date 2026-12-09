---
name: generation-and-editing-of-scientific-diagrams
description: Generate or locally revise an editable scientific schematic, mechanism, workflow, or data-backed figure from supplied materials, and verify required scientific content against the actual SVG and rendered exports.
---

# Generation and Editing of Scientific Diagrams

Use the actual work order, attachments, tables and figures. At the start, distinguish generation from an edit to supplied artwork. Read `/input/case.json`, `task.md`, the original `output_contract`, and every referenced input needed for the requested figure. Preserve `case_id`, the contract fields and types, and the specified output paths. Use `/app/work` for intermediates and `/app/output` for final deliverables. Save a usable evidence-backed editable draft early and complete the checks with the remaining budget.

## 1. Freeze the required content before drawing

- Before you draw, list the essential entities, relationships, numerical values, labels, panels and required edits in a case-specific checklist. Give each check a stable ID, the intended figure object and the source file and exact locator. Follow [evidence-to-artifact validation](references/acceptance.md) to make the checklist directly executable. Include every mandatory item, including any missing item, so later checking detects omissions.
- Read the local source at the cited locator and distinguish observation, model, background and limitations. Text quotations must match the material. For PDF evidence inspect the actual page and figure or table, including parts a text extractor may miss. For data use exact row keys, columns, original values and units. Check sign, endpoints, direction, condition, time and membership as applicable. Use labels or the legend to make qualification visible. Summarize safety-sensitive material descriptively and avoid operational details.

## 2. Generate or revise the editable source

- For a relationship schematic use live SVG `<text>`, layers and stable object IDs. Match the endpoint glyph and direction to the evidence. Arrange the main chain first and place feedback and reciprocal links on distinct lanes. Use `scripts/schematic.py` or directly author the editable SVG for case-specific geometry. The [workbench](references/workbench.md) documents the actual input, diagnostic audit and exporter.
- For a data-backed panel use the supplied data and requested plot type. Check exact values and units, legend keys, axes, missing values, visible range and intervals. Use a shared series mapping for marks and legend. Record row-to-artist bindings, and retain a runnable configuration where the contract allows. Compare the actual SVG and rendering against the expected values and bounds.
- For an edit, inventory and render the supplied artwork before changing it. Use a working copy. Freeze the requested IDs and the explicit dependent changes before editing. Keep unrelated objects, geometry, labels, shared definitions and linked resources. Use the SVG comparison and inspect actual before/after exports at the same dimensions. If the input is flattened, report what remains editable and where you had to reconstruct.

## 3. Run acceptance on the final files

- Export actual SVG, PNG and PDF using the work order's settings. Use `figure_io.py export` on the final editable SVG. Inspect the rendered images and PDF for legibility, collisions, clipping, missing glyphs and publication requirements. Verify scientific claims requiring human interpretation against the input itself.
- Run `obligations.py` on the frozen checklist and actual exported files. It checks source references, required SVG objects and applicable SVG/PDF features. For edits, supply the original SVG and allowed changes. Fix the reported failure at its source, then regenerate all affected exports together. When the requested SVG syntax or renderer cannot be inspected automatically, record the direct observation and remaining limitation distinctly.
- Assemble `/app/output/result.json` in the exact case contract. Run `case_gate.py` with the case, result, geometry and obligations audits, as described in [evidence-to-artifact validation](references/acceptance.md). The gate checks the case contract and that both inspections refer to the same actual files. If something remains unresolved, deliver the supported artifacts and report the exact limitation through the case's status and explanation fields. `--allow-partial` is available for review previews and must be reflected in the result. Keep the evidence file, edit record and any requested conditions with the delivered figure.
