# SelectElements - read-only filter script for pyRevit/Revit MCP (IronPython 2.7 + CPython 3 compatible).
# Finds elements in the active view that match parameter conditions and returns their ids.
# The ids are then passed to the `show_elements` MCP tool (action "select") to select them in Revit.
# `inputs`:
#   categories     : list of category names, e.g. ["Structural Framing"] or ["OST_StructuralColumns"]
#   conditions     : list of {"parameter": str, "operator": str, "value": any, "case_sensitive": bool}
#                    operators: equals, not_equals, contains, not_contains, starts_with, ends_with,
#                               in, not_in, gt, gte, lt, lte, between, regex, empty, not_empty
#                    (an empty list selects every element of the categories)
#   match          : "all" (default, AND) or "any" (OR)
#   on_screen_only : bool (default False) - if True, keep only elements inside the current zoom window
#   max_ids        : int (default 5000) - cap on returned ids
from Autodesk.Revit.DB import (FilteredElementCollector, BuiltInCategory, BuiltInParameter,
                               StorageType, LocationCurve, LocationPoint, XYZ)
import difflib
import re

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
view = doc.ActiveView

cat_inputs = list(inputs.get('categories') or [])
conditions = [dict(c) for c in (inputs.get('conditions') or [])]
match_mode = (inputs.get('match') or 'all').lower()
on_screen_only = bool(inputs.get('on_screen_only', False))
max_ids = int(inputs.get('max_ids', 5000))

OPERATORS = ('equals', 'not_equals', 'contains', 'not_contains', 'starts_with', 'ends_with',
             'in', 'not_in', 'gt', 'gte', 'lt', 'lte', 'between', 'regex', 'empty', 'not_empty')
OP_ALIASES = {'=': 'equals', '==': 'equals', '!=': 'not_equals', '<>': 'not_equals',
              '>': 'gt', '>=': 'gte', '<': 'lt', '<=': 'lte', 'eq': 'equals', 'ne': 'not_equals'}


def norm(s):
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


# ---- resolve categories -------------------------------------------------
all_cats = {}
for c in doc.Settings.Categories:
    all_cats[c.Name] = c

resolved_cats, unresolved_cats = [], []
for name in cat_inputs:
    cat = all_cats.get(name)
    if cat is None:
        n = norm(name)
        for cname, c in all_cats.items():
            if norm(cname) == n or norm(cname) == n + 's' or norm(cname) + 's' == n:
                cat = c
                break
    if cat is None:
        bic_name = name if name.startswith('OST_') else 'OST_' + name.replace(' ', '')
        try:
            bic = getattr(BuiltInCategory, bic_name)
            for c in all_cats.values():
                if c.Id.Value == int(bic):
                    cat = c
                    break
        except Exception:
            pass
    if cat is None:
        unresolved_cats.append({'input': name,
                                'suggestions': difflib.get_close_matches(name, list(all_cats.keys()), 5, 0.5)})
    else:
        resolved_cats.append(cat)

# ---- screen window ------------------------------------------------------
O, R, U = view.Origin, view.RightDirection, view.UpDirection


def p2(p):
    d = p - O
    return (d.DotProduct(R), d.DotProduct(U))


screen = None
if on_screen_only:
    uiviews = [u for u in uidoc.GetOpenUIViews() if u.ViewId == view.Id]
    if uiviews:
        corners = uiviews[0].GetZoomCorners()
        a, b = p2(corners[0]), p2(corners[1])
        screen = (min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]))


def seg_hits(p, q, s):
    xmin, xmax, ymin, ymax = s
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for pp, qq in ((-dx, p[0] - xmin), (dx, xmax - p[0]), (-dy, p[1] - ymin), (dy, ymax - p[1])):
        if pp == 0:
            if qq < 0:
                return False
        else:
            t = qq / pp
            if pp < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def on_screen(e):
    if screen is None:
        return True
    xmin, xmax, ymin, ymax = screen
    loc = e.Location
    if isinstance(loc, LocationCurve):
        ps = [p2(x) for x in loc.Curve.Tessellate()]
        if any(seg_hits(ps[i], ps[i + 1], screen) for i in range(len(ps) - 1)):
            return True
    elif isinstance(loc, LocationPoint):
        x, y = p2(loc.Point)
        if xmin <= x <= xmax and ymin <= y <= ymax:
            return True
    bb = e.get_BoundingBox(view)
    if bb is None:
        return False
    pts = [p2(XYZ(x, y, z)) for x in (bb.Min.X, bb.Max.X) for y in (bb.Min.Y, bb.Max.Y) for z in (bb.Min.Z, bb.Max.Z)]
    return (max(p[0] for p in pts) >= xmin and min(p[0] for p in pts) <= xmax and
            max(p[1] for p in pts) >= ymin and min(p[1] for p in pts) <= ymax)


# ---- parameter reading --------------------------------------------------
type_cache = {}


def get_type(e):
    tid = e.GetTypeId().Value
    if tid not in type_cache:
        type_cache[tid] = doc.GetElement(e.GetTypeId())
    return type_cache[tid]


def get_param(e, name):
    p = e.LookupParameter(name)
    if p is None:
        t = get_type(e)
        if t is not None:
            p = t.LookupParameter(name)
    return p


def read_param(p):
    """Return (display_text, number_or_None). Numbers come from the display text, so they use project units."""
    st = p.StorageType
    if st == StorageType.String:
        text = p.AsString()
    elif st == StorageType.Integer:
        text = p.AsValueString() or str(p.AsInteger())
    elif st == StorageType.ElementId:
        text = p.AsValueString() or str(p.AsElementId().Value)
    else:
        text = p.AsValueString()
    if text in (None, ''):
        return None, None
    number = None
    if st != StorageType.ElementId:
        m = re.match(r'\s*([-+]?\d+(?:[.,]\d+)?)\s*[^\d\s.,]*\s*$', text)
        if m:
            try:
                number = float(m.group(1).replace(',', '.'))
            except ValueError:
                number = None
    return text, number


def to_float(v):
    try:
        return float(str(v).replace(',', '.'))
    except (TypeError, ValueError):
        return None


def type_name(e):
    t = get_type(e)
    if t is None:
        return None
    fp = t.get_Parameter(BuiltInParameter.ALL_MODEL_FAMILY_NAME)
    tn = t.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
    return '%s : %s' % (fp.AsString() if fp else '', tn.AsString() if tn else '')


# ---- normalise conditions -----------------------------------------------
cond_errors = []
for c in conditions:
    op = str(c.get('operator') or 'equals').lower().strip()
    op = OP_ALIASES.get(op, op)
    if op not in OPERATORS:
        cond_errors.append({'condition': dict(c), 'error': 'unknown operator', 'valid': list(OPERATORS)})
    c['operator'] = op
    c['_cs'] = bool(c.get('case_sensitive', False))


def test(c, e):
    p = get_param(e, c['_resolved'] or c.get('parameter') or '')
    op = c['operator']
    if p is None:
        return op in ('empty', 'not_equals', 'not_contains', 'not_in')
    text, number = read_param(p)
    if op == 'empty':
        return text is None
    if op == 'not_empty':
        return text is not None
    val = c.get('value')
    cs = c['_cs']
    t = (text or '').strip()
    if not cs:
        t = t.lower()

    def s(x):
        x = ('' if x is None else str(x)).strip()
        return x if cs else x.lower()

    if op in ('gt', 'gte', 'lt', 'lte', 'between'):
        if number is None:
            return False
        if op == 'between':
            lo, hi = to_float(val[0]), to_float(val[1])
            return lo is not None and hi is not None and min(lo, hi) <= number <= max(lo, hi)
        v = to_float(val)
        if v is None:
            return False
        return {'gt': number > v, 'gte': number >= v, 'lt': number < v, 'lte': number <= v}[op]
    if op in ('equals', 'not_equals'):
        v = to_float(val)
        # "6000" matches "6000 mm" or "6000.0" when the value itself is a plain number
        eq = t == s(val) or (v is not None and number is not None and abs(number - v) < 1e-6)
        return eq if op == 'equals' else not eq
    if op == 'contains':
        return s(val) in t
    if op == 'not_contains':
        return s(val) not in t
    if op == 'starts_with':
        return t.startswith(s(val))
    if op == 'ends_with':
        return t.endswith(s(val))
    if op in ('in', 'not_in'):
        vals = [s(x) for x in (val if isinstance(val, (list, tuple)) else [val])]
        hit = t in vals
        return hit if op == 'in' else not hit
    if op == 'regex':
        return re.search(str(val), text or '', 0 if cs else re.IGNORECASE) is not None
    return False


# ---- collect ------------------------------------------------------------
elements = []
counts_in_view = {}
seen_cats = set()
for cat in resolved_cats:
    if cat.Id.Value in seen_cats:
        continue
    seen_cats.add(cat.Id.Value)
    col = (FilteredElementCollector(doc, view.Id).OfCategoryId(cat.Id)
           .WhereElementIsNotElementType().ToElements())
    counts_in_view[cat.Name] = len(col)
    for e in col:
        if on_screen(e):
            elements.append((cat.Name, e))

# Build the pool of parameter names once, from one sample element per type (instance + type params),
# so names are resolved here and filtering only does exact LookupParameter calls.
inst_names, type_names = set(), set()
sampled = set()
for cname, e in elements:
    tid = e.GetTypeId().Value
    if tid in sampled:
        continue
    sampled.add(tid)
    for q in e.Parameters:
        inst_names.add(q.Definition.Name)
    t = get_type(e)
    if t is not None:
        for q in t.Parameters:
            type_names.add(q.Definition.Name)
norm_pool = {}
for nm in list(inst_names) + list(type_names):
    norm_pool.setdefault(norm(nm), nm)

param_info = {}
for c in conditions:
    pname = c.get('parameter') or ''
    if pname not in param_info:
        info = {'found_as': None, 'binding': None, 'suggestions': []}
        found = pname if (pname in inst_names or pname in type_names) else norm_pool.get(norm(pname))
        if found is not None:
            info['found_as'] = found
            info['binding'] = 'instance' if found in inst_names else 'type'
        else:
            lower = dict((x.lower(), x) for x in norm_pool.values())
            info['suggestions'] = [lower[m] for m in
                                   difflib.get_close_matches(pname.lower(), list(lower.keys()), 5, 0.6)]
        param_info[pname] = info
    c['_resolved'] = param_info[pname]['found_as']

# ---- filter -------------------------------------------------------------
matched = []
if not cond_errors:
    for cname, e in elements:
        if conditions:
            results = [test(c, e) for c in conditions]
            ok = any(results) if match_mode == 'any' else all(results)
        else:
            ok = True
        if ok:
            matched.append((cname, e))

by_type = {}
for cname, e in matched:
    k = '%s | %s' % (cname, type_name(e))
    by_type[k] = by_type.get(k, 0) + 1

ids = [e.Id.Value for cname, e in matched]
result = {
    'view': {'name': view.Name, 'type': str(view.ViewType), 'on_screen_filter': screen is not None},
    'categories': {'resolved': [c.Name for c in resolved_cats], 'unresolved': unresolved_cats,
                   'visible_in_view': counts_in_view},
    'candidates': len(elements),
    'conditions': [dict((k, v) for k, v in c.items() if not k.startswith('_')) for c in conditions],
    'condition_errors': cond_errors,
    'match': match_mode,
    'parameters': param_info,
    'matched_count': len(ids),
    'matched_by_type': by_type,
    'truncated': len(ids) > max_ids,
    'ids': ids[:max_ids],
}
