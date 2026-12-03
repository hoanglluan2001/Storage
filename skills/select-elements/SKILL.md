---
name: select-elements
description: "SelectElements - Select (highlight/pick) elements in the current/active Revit view via the Revit MCP server, filtered by category and by any parameter condition (equals, contains, greater/less than, between, empty, ...). Use whenever the user asks to select, pick, highlight, isolate or hide elements of any category in the current view, e.g. 'chọn', 'select', 'chọn các dầm có 1d_GSASecDescription = STD I 200 200 10 18', 'chọn cột có Mark bắt đầu bằng C1', 'select all beams longer than 6000'."
---

# SelectElements

Selects the elements of one or more categories in the **active Revit view** that match the parameter conditions the user describes. Selecting does not change the model. It replaces the user's current selection.

## Tools

Use the `revit` MCP server. If it is not available, use `pyrevit`, which provides the same tools. Search for the deferred tools first: `list_revit_instances`, `get_context`, `run_query` and `show_elements`.

## Steps

1. **Connect**
   - Call `list_revit_instances`. If more than one Revit is running, ask the user which one to use and pass its `revit` value in later calls.
   - Call `get_context`. Note the active document title, which is passed as `document` to `run_query`, and the active view name and type.

2. **Work out the inputs from the user's request**
   - `categories`: the Revit category names. Use the English UI names, for example `"Structural Framing"`, `"Structural Columns"`, `"Walls"` or `"Floors"`. `OST_...` names also work. If the user writes "dầm", use `Structural Framing`. If they write "cột", use `Structural Columns`.
   - `conditions`: a list of `{"parameter": ..., "operator": ..., "value": ...}`. Keep parameter names exactly as the user typed them; the script resolves case and spacing differences and suggests similar names.

     | User says | operator | value |
     |---|---|---|
     | "bằng", "=", "là" | `equals` | text or number |
     | "khác", "≠" | `not_equals` | text or number |
     | "chứa", "có chữ" | `contains` / `not_contains` | text |
     | "bắt đầu bằng" / "kết thúc bằng" | `starts_with` / `ends_with` | text |
     | "là một trong" | `in` / `not_in` | list |
     | "lớn hơn", ">", "≥", "nhỏ hơn", "<", "≤" | `gt`, `gte`, `lt`, `lte` | number |
     | "từ … đến …", "trong khoảng" | `between` | `[min, max]` |
     | "trống", "chưa có giá trị" / "có giá trị" | `empty` / `not_empty` | — |
     | pattern | `regex` | regular expression |

     Text comparisons ignore case unless `"case_sensitive": true`. Numbers are compared in the project's display units, as shown in Revit's Properties (for example mm). Leave `conditions` empty to select every element of the categories.
   - `match`: `"all"` (default) when every condition must hold ("và"), `"any"` when one is enough ("hoặc").
   - `on_screen_only`: defaults to `false`, which uses every element visible in the active view. Set it to `true` only when the user limits the request to what is currently on screen, for example "đang hiện trên màn hình" or "on screen".
   - If the condition is ambiguous, for example "dầm lớn" without a parameter, ask the user which parameter and value they mean, or first read the parameter with the `read-parameter` skill so they can choose.

3. **Find the matching elements**
   - Call `run_query` with the following arguments:
     - `script`: the full contents of `select_elements.py` located beside this SKILL.md.
     - `inputs`: `{"categories": [...], "conditions": [...], "match": "all", "on_screen_only": false}`
     - `document`: the active document title
     - `title`: `"SelectElements"`
     - `timeout_s`: `600` for views with tens of thousands of elements
   - The script collects elements with `FilteredElementCollector(doc, activeView.Id).OfCategoryId(...)`, so hidden, filtered-out and category-off elements are excluded. When `on_screen_only` is `true`, it also keeps only elements inside `UIView.GetZoomCorners()`. It reads each parameter from the instance, falls back to the type, and tests the conditions. It returns `ids`, `matched_count` and `matched_by_type` without changing anything.

4. **Check the result before selecting**
   - If `categories.unresolved` is not empty, tell the user and offer the `suggestions`, then re-run with the corrected names.
   - If `condition_errors` is not empty, fix the operator and re-run.
   - If `parameters[name].found_as` is `null`, the parameter does not exist. If there are `suggestions`, such as `1a_GSAMemID` → `1a_GSAMembID`, re-run automatically with the closest name and clearly say that you did so.
   - If `matched_count` is `0`, do not call `show_elements`, so the user's current selection stays as it is. Report that nothing matched and, if helpful, read the parameter with the `read-parameter` skill to show the actual values.
   - If `truncated` is `true`, raise `max_ids` and re-run.

5. **Select in Revit**
   - Call `show_elements` with `action: "select"` and `ids`: the `ids` list from step 3. Add `zoom: true` only when the user asks to zoom to the elements.
   - If the user asks to isolate or hide the matches instead, use `action: "isolate"` or `action: "hide"`. These are Revit's temporary hide/isolate modes. Use `action: "reset"` to end them.
   - Check the response. If `view.name` differs from the view used in step 3, the user switched views in between: re-run step 3 in the new view and select again. If `not_in_view_ids` is not empty, mention how many selected elements are not visible in the active view.

6. **Report back** in the user's language:
   - The view name, the conditions that were applied (including any corrected parameter name), and whether the search covered what is on screen or the whole view.
   - The number of selected elements, broken down by category and type using `matched_by_type`.
   - That the new selection replaced the previous one.

## Notes

- `show_elements` needs no approval prompt and does not change model elements. Never use `run_modify` for selecting.
- For perspective views, do not use `on_screen_only: true`; use the whole view and say so in the report.
