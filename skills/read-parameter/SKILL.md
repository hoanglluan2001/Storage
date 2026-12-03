---
name: read-parameter
description: "ReadParameter - Read the values of any parameter(s) from elements of any category (Structural Framing, Structural Columns, Walls, Floors, Pipes, ...) in the current/active Revit view via the Revit MCP server. Use whenever the user asks to read, get, list or check parameter values of elements in the current view, e.g. 'đọc parameter', 'đọc giá trị parameter', 'lấy giá trị tham số', 'read parameter Mark of all columns in this view'."
---

# ReadParameter

Reads one or more parameters from every element of one or more categories in the **active Revit view** and reports them as a table. The skill only reads data, so the model is never changed.

## Tools

Use the `revit` MCP server. If it is not available, use `pyrevit`, which provides the same tools. Search for the deferred tools first: `list_revit_instances`, `get_context`, `run_query`, and optionally `capture_view`.

## Steps

1. **Connect**
   - Call `list_revit_instances`. If more than one Revit is running, ask the user which one to use and pass its `revit` value in later calls.
   - Call `get_context`. Note the active document title, which is passed as `document` to `run_query`, and the active view name and type.

2. **Work out the inputs from the user's request**
   - `categories`: the Revit category names the user asked for. Use the English UI names, for example `"Structural Framing"`, `"Structural Columns"`, `"Walls"` or `"Floors"`. `OST_...` names also work. If the user writes "dầm", use `Structural Framing`. If they write "cột", use `Structural Columns`.
   - `parameters`: the parameter names, exactly as the user typed them. The script resolves case and spacing differences and suggests similar names when a parameter is not found.
   - `on_screen_only`: defaults to `false`, which reads every element visible in the active view regardless of zoom. Set it to `true` only when the user explicitly limits the request to what is currently on screen, for example "đang hiện trên màn hình", "trong khung nhìn" or "on screen".

3. **Run the script**
   - Call `run_query` with the following arguments:
     - `script`: the full contents of `read_parameter.py` located beside this SKILL.md.
     - `inputs`: `{"categories": [...], "parameters": [...], "on_screen_only": false}`
     - `document`: the active document title
     - `title`: `"ReadParameter"`
   - The script runs on IronPython 2.7 or CPython. It collects elements with `FilteredElementCollector(doc, activeView.Id).OfCategoryId(...)`, so hidden, filtered-out and category-off elements are excluded automatically. Only when `on_screen_only` is `true` does it also keep just the elements whose location curve, location point or view bounding box falls inside `UIView.GetZoomCorners()`, after projecting onto the view's Right and Up directions. Finally it reads each parameter from the instance and falls back to the type.

4. **Handle the result**
   - If `categories.unresolved` is not empty, tell the user and offer the `suggestions`. Re-run with the corrected names.
   - If `parameters[name].found_as` is `null`, the parameter does not exist. If there are `suggestions`, such as `1a_GSAMemID` → `1a_GSAMembID`, tell the user about the closest name, re-run with it automatically, and clearly say that you did so.
   - If `truncated` is `true`, raise `max_rows` or summarise the data.

5. **Report back** in the user's language:
   - The view name, whether the count covers what is on screen or the whole view, and the element count per category and per type.
   - For each parameter: the counts in `stats` (filled, empty and missing), plus any duplicated values when the parameter is ID-like.
   - A table of `ElementId | Type | <parameter values>`. Compress long lists, for example by grouping values by type as ranges, and offer the full table.
   - If `on_screen_only` was used, note that "on screen" means inside the zoom window. Elements hidden behind other geometry are still counted.

## Notes

- The script's `p2` projection uses the view's Origin, RightDirection and UpDirection, so it works for 3D (orthographic), plan, section and elevation views. For perspective views, do not use `on_screen_only: true`; read the whole view and say so in the report.
- To check what the user sees, call `capture_view` with `mode: "viewport"`.
