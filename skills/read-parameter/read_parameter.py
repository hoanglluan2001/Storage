# ReadParameter - read-only pyRevit/Revit MCP script (IronPython 2.7 + CPython 3 compatible).
# Pass this file's content as `script` to revit-run_query, with `inputs`:
#   categories     : list of category names, e.g. ["Structural Framing"] or ["OST_StructuralColumns"]
#   parameters     : list of parameter names, e.g. ["1a_GSAMembID", "Mark"]
#   on_screen_only : bool (default False) - if True, keep only elements inside the current zoom window;
#                    otherwise read every element visible in the active view
#   max_rows       : int (default 2000) - cap on returned rows
from Autodesk.Revit.DB import (FilteredElementCollector, BuiltInCategory, BuiltInParameter,
                               StorageType, LocationCurve, LocationPoint, XYZ, ElementId)
import difflib

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
view = doc.ActiveView

cat_inputs = list(inputs.get('categories') or [])
param_inputs = list(inputs.get('parameters') or [])
on_screen_only = bool(inputs.get('on_screen_only', False))
max_rows = int(inputs.get('max_rows', 2000))


def norm(s):
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


# ---- resolve categories -------------------------------------------------
all_cats = {}
for c in doc.Settings.Categories:
    all_cats[c.Name] = c

resolved_cats, unresolved_cats = [], []
for name in cat_inputs:
    cat = None
    if name in all_cats:
        cat = all_cats[name]
    else:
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
screen = None
if on_screen_only:
    uiviews = [u for u in uidoc.GetOpenUIViews() if u.ViewId == view.Id]
    if uiviews:
        corners = uiviews[0].GetZoomCorners()
        O, R, U = view.Origin, view.RightDirection, view.UpDirection

        def p2(p):
            d = p - O
            return (d.DotProduct(R), d.DotProduct(U))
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
def read_param(p):
    if p is None:
        return None
    st = p.StorageType
    if st == StorageType.String:
        v = p.AsString()
    elif st == StorageType.Integer:
        v = p.AsValueString() or p.AsInteger()
    elif st == StorageType.Double:
        v = p.AsValueString()
    elif st == StorageType.ElementId:
        v = p.AsValueString() or p.AsElementId().Value
    else:
        v = p.AsValueString()
    return None if v in (None, '') else v


def find_param(el, name):
    p = el.LookupParameter(name)
    if p is not None:
        return p
    n = norm(name)
    for q in el.Parameters:
        if norm(q.Definition.Name) == n:
            return q
    return None


def type_name(e):
    t = doc.GetElement(e.GetTypeId())
    if t is None:
        return None
    fp = t.get_Parameter(BuiltInParameter.ALL_MODEL_FAMILY_NAME)
    fam = fp.AsString() if fp else ''
    tn = t.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
    return '%s : %s' % (fam, tn.AsString() if tn else '')


# ---- collect ------------------------------------------------------------
elements = []
counts_in_view = {}
for cat in resolved_cats:
    col = (FilteredElementCollector(doc, view.Id).OfCategoryId(cat.Id)
           .WhereElementIsNotElementType().ToElements())
    counts_in_view[cat.Name] = len(col)
    for e in col:
        if on_screen(e):
            elements.append((cat.Name, e))

# resolve parameter names against a sample per category, suggest close names if missing
param_info = {}
for pname in param_inputs:
    info = {'found_as': None, 'binding': None, 'suggestions': []}
    names_seen = set()
    for cname, e in elements:
        p = find_param(e, pname)
        if p is not None:
            info['found_as'] = p.Definition.Name
            info['binding'] = 'instance'
            break
        t = doc.GetElement(e.GetTypeId())
        if t is not None and find_param(t, pname) is not None:
            info['found_as'] = find_param(t, pname).Definition.Name
            info['binding'] = 'type'
            break
    if info['found_as'] is None:
        for cname, e in elements[:20]:
            for q in e.Parameters:
                names_seen.add(q.Definition.Name)
            t = doc.GetElement(e.GetTypeId())
            if t is not None:
                for q in t.Parameters:
                    names_seen.add(q.Definition.Name)
        lower = dict((x.lower(), x) for x in names_seen)
        info['suggestions'] = [lower[m] for m in difflib.get_close_matches(pname.lower(), list(lower.keys()), 5, 0.6)]
    param_info[pname] = info

rows = []
stats = dict((p, {'filled': 0, 'empty': 0, 'missing': 0}) for p in param_inputs)
values_seen = dict((p, {}) for p in param_inputs)
for cname, e in elements:
    row = {'id': e.Id.Value, 'category': cname, 'type': type_name(e)}
    t = doc.GetElement(e.GetTypeId())
    for pname in param_inputs:
        lookup = param_info[pname]['found_as'] or pname
        p = find_param(e, lookup)
        if p is None and t is not None:
            p = find_param(t, lookup)
        if p is None:
            stats[pname]['missing'] += 1
            row[pname] = None
            continue
        v = read_param(p)
        row[pname] = v
        if v is None:
            stats[pname]['empty'] += 1
        else:
            stats[pname]['filled'] += 1
            key = str(v)
            values_seen[pname][key] = values_seen[pname].get(key, 0) + 1
    rows.append(row)

rows.sort(key=lambda r: (r['category'], r['type'] or '', r['id']))
for pname in param_inputs:
    stats[pname]['distinct_values'] = len(values_seen[pname])
    stats[pname]['duplicated_values'] = sorted([k for k, n in values_seen[pname].items() if n > 1])[:50]

result = {
    'view': {'name': view.Name, 'type': str(view.ViewType), 'on_screen_filter': screen is not None},
    'categories': {'resolved': [c.Name for c in resolved_cats], 'unresolved': unresolved_cats,
                   'visible_in_view': counts_in_view},
    'element_count': len(rows),
    'parameters': param_info,
    'stats': stats,
    'truncated': len(rows) > max_rows,
    'rows': rows[:max_rows],
}
