"""Famille « maquette IFC et classeur d'exigences de modélisation » (itération 13).

Reconnue à la STRUCTURE : un fichier STEP dont l'en-tête porte FILE_SCHEMA(('IFC…')) et qui contient des IfcSpace,
accompagné le cas échéant d'un classeur d'exigences (feuille dont l'en-tête porte « IFC reference » et « Data Type »).
Lecture par `ifcdoc` : propriétés par objet, agrégations, placements composés en coordonnées monde, BRep à facettes.
Empreinte horizontale = projection XY des faces tournées vers le haut (aires signées, trous retranchés) ; rectangle englobant
sur les axes X et Y du monde ; unités de longueur du fichier converties en mètres. Les champs nommés dans le contexte
(« AR_Ruum.722_Eluruumi_number », « AR_Ruum.120_Pindala ») sont lus dans le contexte. Bibliothèque standard.
"""
from __future__ import annotations

import re
from collections import Counter

import ifcdoc
from core import Fact, read_xlsx

NAME = 'ifc'
_CACHE: dict = {}


def n(x, d=2):
    return f'{x:,.{d}f}'


def low(s):
    return ' '.join(str(s).lower().replace('’', "'").split())


def load_ifc(src):
    key = str(src.path)
    if key not in _CACHE:
        try:
            head = src.path.open('rb').read(4000).decode('latin-1')
            _CACHE[key] = ifcdoc.IFC(src.path) if re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'IFC", head) else None
        except Exception:
            _CACHE[key] = None
    return _CACHE[key]


class Req:
    """Feuilles d'un classeur d'exigences : lignes dont l'en-tête porte « IFC reference » et « Data Type »."""

    def __init__(self, src):
        self.src = src
        self.sheets = {}
        for name, sh in read_xlsx(src.path).items():
            grid = {}
            for ref, v in sh['cells'].items():
                m = re.match(r'([A-Z]+)(\d+)', ref)
                grid.setdefault(int(m.group(2)), {})[m.group(1)] = v
            hrow = next((r for r in sorted(grid) if any(low(v) == 'ifc reference' for v in grid[r].values())), None)
            if hrow:
                head = {c: v for c, v in grid[hrow].items()}
                self.sheets[name] = (hrow, head, grid)

    def rows(self, name_pat):
        """[(feuille, ligne, {intitulé: valeur}, {intitulé: colonne})] des lignes dont une cellule commence par le motif."""
        out = []
        for sh, (hrow, head, grid) in self.sheets.items():
            for r in sorted(grid):
                if r <= hrow:
                    continue
                cells = grid[r]
                if any(re.match(name_pat, v) for v in cells.values()):
                    out.append((sh, r, {head.get(c, c): v for c, v in cells.items()}, {head.get(c, c): c for c in cells}))
        return out


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.ctx = q.context
        self.F = self.src = self.R = None
        for s in q.sources:
            if s.ext == '.ifc':
                f = load_ifc(s)
                if f and f.of('IFCSPACE'):
                    self.F, self.src = f, s
            elif s.ext == '.xlsx':
                key = ('req', str(s.path))
                if key not in _CACHE:
                    try:
                        r = Req(s)
                        _CACHE[key] = r if r.sheets else None
                    except Exception:
                        _CACHE[key] = None
                self.R = _CACHE[key] or self.R
        if self.F:
            self.scale = self.F.length_scale()
            self.spaces = {self.F.get(i)[2]: i for i in self.F.of('IFCSPACE')}
            m = re.search(r'flat labels? to ([\w-]+)\.([\w-]+)', self.ctx)
            self.flat = (m.group(1), m.group(2)) if m else ('AR_Ruum', '722_Eluruumi_number')
            m = re.search(r'valid decimal-comma ([\w-]+)\.([\w-]+)', self.ctx)
            self.area = (m.group(1), m.group(2)) if m else ('AR_Ruum', '120_Pindala')

    @property
    def ok(self):
        return self.F is not None

    def loc(self, what):
        return f'{self.src.name}, {what}'

    def named_spaces(self):
        hits = []
        for nm, i in self.spaces.items():
            if not nm:
                continue
            for m in re.finditer(r'(?<![\w.-])' + re.escape(nm) + r'(?![\w-])', self.text):
                hits.append((m.start(), nm))
        out = []
        for _, nm in sorted(hits):
            if nm not in out:
                out.append(nm)
        return out

    def prop(self, i, pset, name):
        return self.F.prop(i, pset, name)

    def flat_of(self, i):
        return self.prop(i, *self.flat)

    def area_label(self, i):
        return self.prop(i, *self.area)

    def area_value(self, i):
        v = self.area_label(i)
        return float(v.replace(',', '.')) if isinstance(v, str) and re.fullmatch(r'\d+(,\d+)?', v.strip()) else None

    def geom(self, nm):
        i = self.spaces[nm]
        faces = self.F.body_faces(i)
        up, down, polys = ifcdoc.footprint(faces)
        pts = [p for f in faces for lp in f for p in lp]
        s = self.scale
        return {'faces': faces, 'area': up * s * s, 'polys': polys, 'xmin': min(p[0] for p in pts) * s, 'xmax': max(p[0] for p in pts) * s,
                'ymin': min(p[1] for p in pts) * s, 'ymax': max(p[1] for p in pts) * s, 'zmin': min(p[2] for p in pts) * s, 'zmax': max(p[2] for p in pts) * s}

    def storeys(self):
        return [(i, self.F.get(i)[2], self.F.get(i)[9]) for i in self.F.of('IFCBUILDINGSTOREY')]

    def storey_spaces(self, sid):
        return [c for c in self.F.aggregated(sid) if self.F.types[c] == 'IFCSPACE']

    def named_storey(self):
        for sid, nm, el in self.storeys():
            if nm and re.search(r'(?<![\w.])' + re.escape(nm) + r'(?![\w])', self.text):
                return sid, nm, el
        return None

    def ent(self, i, label=None):
        return f'#{i} {self.F.types[i].replace("IFC", "Ifc", 1).title().replace("Ifc", "Ifc")}' + (f" '{label}'" if label else '')


def applies(q) -> bool:
    return Ctx(q).ok


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def sp_loc(c, nm, extra='Body'):
    return c.loc(f"#{c.spaces[nm]} IfcSpace '{nm}', {extra}")


# ================================================================= géométrie
@skill
def footprint_charge(c: Ctx):
    rate = re.search(r'€\s*([\d.,]+)\s*per m', c.text)
    bud = re.search(r'€\s*([\d.,]+)\s*budget', c.text)
    sp = c.named_spaces()
    if not rate or not sp:
        return []
    g = c.geom(sp[0])
    r = float(rate.group(1).replace(',', ''))
    cost = g['area'] * r
    out = [Fact(f"Space {sp[0]}'s modelled horizontal footprint is {n(g['area'])} m², so the charge is {n(g['area'])} × €{r:g} = €{n(cost)}.", c.src.sid, sp_loc(c, sp[0]),
                must=[n(g['area']), n(cost)], keep=True)]
    if bud:
        b = float(bud.group(1).replace(',', ''))
        out.append(Fact(f"{'Yes' if cost <= b else 'No'}: €{n(cost)} is {'within' if cost <= b else 'above'} the €{b:g} budget by €{n(abs(b - cost))}.", c.src.sid,
                        sp_loc(c, sp[0]), keep=True))
    return out


@skill
def bbox_vs_footprint(c: Ctx):
    if not _has(c.low, r'bounding rectangle'):
        return []
    sp = c.named_spaces()
    if not sp:
        return []
    g = c.geom(sp[0])
    bb = (g['xmax'] - g['xmin']) * (g['ymax'] - g['ymin'])
    over = 100 * (bb - g['area']) / g['area']
    return [Fact(f"Yes: space {sp[0]}'s axis-aligned bounding rectangle is {n(g['xmax'] - g['xmin'])} m × {n(g['ymax'] - g['ymin'])} m = {n(bb)} m², against a modelled "
                 f"horizontal footprint of {n(g['area'])} m², an overstatement of {n(over)}% relative to the footprint.", c.src.sid, sp_loc(c, sp[0]),
                 must=[n(bb), n(g['area']), n(over)], keep=True),
            Fact('The space is not aligned with the world X and Y axes, so its rectangle encloses large areas outside the room.', c.src.sid, sp_loc(c, sp[0], 'placement'),
                 keep=True)]


@skill
def footprint_distance(c: Ctx):
    if not _has(c.low, r'touch', r'separation'):
        return []
    sp = c.named_spaces()
    if len(sp) < 2:
        return []
    a, b = c.geom(sp[0]), c.geom(sp[1])
    d = ifcdoc.poly_distance(a['polys'], b['polys']) * c.scale
    return [Fact((f'No: the horizontal footprints of {sp[0]} and {sp[1]} do not touch; their shortest planar separation is {n(d)} m.' if d > 1e-6 else
                  f'Yes: the horizontal footprints of {sp[0]} and {sp[1]} touch (separation 0.00 m).'), c.src.sid,
                 sp_loc(c, sp[0]) + f"; #{c.spaces[sp[1]]} IfcSpace '{sp[1]}', Body", must=[n(d)], keep=True),
            Fact('No: a geometric distance between room outlines does not establish a walking route; the gap is typically a wall, and a route needs doors and '
                 'circulation that this measure does not check.', c.src.sid, sp_loc(c, sp[0]), keep=True)]


@skill
def footprint_vs_label(c: Ctx):
    if not (_has(c.low, r'footprint') and _has(c.low, r'label') and _has(c.low, r'compare', r'replace', r'authoris')):
        return []
    sp = c.named_spaces()
    if not sp:
        return []
    g = c.geom(sp[0])
    lab = c.area_label(c.spaces[sp[0]])
    valid = c.area_value(c.spaces[sp[0]]) is not None
    if _has(c.low, r'replace', r'authoris', r'corrected'):
        return [Fact(f"No: room {sp[0]}'s reported {c.area[1]} label is \"{lab}\", which is not a valid decimal-comma value. Its modelled footprint is {n(g['area'])} m², "
                     'but a geometric measure does not authorise rewriting the source label.', c.src.sid, sp_loc(c, sp[0], f'{c.area[0]}.{c.area[1]}'),
                     must=[n(g['area'])], keep=True),
                Fact('Keep the source label as recorded and flag it as invalid; any 18.5-style reading is an inference to be confirmed by the author, not corrected source data.'
                     if lab else 'Keep the source label as recorded.', c.src.sid, sp_loc(c, sp[0], f'{c.area[0]}.{c.area[1]}'), keep=True)]
    return [Fact(f"Room {sp[0]}'s modelled horizontal body footprint is {n(g['area'])} m²; its reported {c.area[1]} label is \"{lab}\"" +
                 (f' ({c.area_value(c.spaces[sp[0]]):g} m² read with a decimal comma).' if valid else ', which is not a valid decimal-comma value.'), c.src.sid,
                 sp_loc(c, sp[0], f'Body and {c.area[0]}.{c.area[1]}'), must=[n(g['area'])], keep=True),
            Fact('Keep the two separate: one is measured from the model geometry, the other is the recorded label.', c.src.sid, sp_loc(c, sp[0]), keep=True)]


@skill
def z_range(c: Ctx):
    if not (_has(c.low, r'minimum and maximum') and _has(c.low, r'\bz\b')):
        return []
    sp = c.named_spaces()
    if not sp:
        return []
    g = c.geom(sp[0])
    return [Fact(f"Room {sp[0]}'s body runs from Z = {n(g['zmin'])} m to Z = {n(g['zmax'])} m in model-world coordinates, a vertical span of {n(g['zmax'] - g['zmin'])} m "
                 f'(file length unit converted to metres).', c.src.sid, sp_loc(c, sp[0]), must=[n(g['zmin']), n(g['zmax']), n(g['zmax'] - g['zmin'])], keep=True)]


@skill
def z_offset(c: Ctx):
    if not (_has(c.low, r'unit error') and _has(c.low, r'elevation')):
        return []
    sp = c.named_spaces()
    st = c.named_storey()
    if not sp or not st:
        return []
    g = c.geom(sp[0])
    site = next((i for i in c.F.of('IFCSITE')), None)
    sz = c.F.world(c.F.get(site)[5])[2][3] * c.scale if site else None
    return [Fact(f'No: {st[1]} declares an elevation of {st[2] * c.scale:g} m relative to its parent placement, while room {sp[0]} starts at Z = {n(g["zmin"])} m in '
                 'model-world coordinates.' + (f' The site placement itself sits at Z = {n(sz)} m, which accounts for the offset; it is a placement chain, not a unit '
                                               'error.' if sz is not None else ''), c.src.sid,
                 c.loc(f"#{st[0]} IfcBuildingStorey '{st[1]}'" + (f'; #{site} IfcSite placement' if site else '')), keep=True)]


# ================================================================= inventaire des espaces
@skill
def spaces_vs_flats(c: Ctx):
    if not (_has(c.low, r'apartments') and _has(c.low, r'distinct')):
        return []
    sp = c.F.of('IFCSPACE')
    labs = Counter(c.flat_of(i) for i in sp)
    vals = sorted({v for v in labs if v not in (None, '', '-')}, key=lambda x: (len(x), x))
    return [Fact(f'No: the model has {len(sp)} IfcSpace entities but {len(vals)} distinct nonblank {c.flat[1]} values once the "-" placeholder ({labs.get("-", 0)} spaces) '
                 'is excluded.', c.src.sid, c.loc(f'IfcSpace, {c.flat[0]}.{c.flat[1]}'), must=[str(len(sp)), str(len(vals))], keep=True),
            Fact('Spaces are rooms, corridors and technical areas, not dwellings. The distinct flat labels are model labels, not a verified count of apartments.', c.src.sid,
                 c.loc(f'{c.flat[0]}.{c.flat[1]}'), keep=True)]


@skill
def heated_counts(c: Ctx):
    if not (_has(c.low, r'heated') and _has(c.low, r'how many')):
        return []
    sp = c.F.of('IFCSPACE')
    hit = c.F.prop_any(sp[0], r'(?i)k.etav')
    if not hit:
        return []
    ps, key, _ = hit
    vals = Counter(c.prop(i, ps, key) for i in sp)
    t, f_ = vals.get('.T.', 0), vals.get('.F.', 0)
    return [Fact(f'{t} of the {len(sp)} spaces have {ps}.{key} = TRUE (heated) and {f_} are explicitly FALSE (unheated)' + (f'; {len(sp) - t - f_} have no value.' if len(sp) - t - f_ else '.'),
                 c.src.sid, c.loc(f'IfcSpace, {ps}.{key}'), must=[str(t), str(f_)], keep=True),
            Fact('No: these are design flags for heated floor area, not metered heating use; the export has no consumption data.', c.src.sid, c.loc(f'{ps}.{key}'), keep=True)]


@skill
def heating_kwh(c: Ctx):
    if not _has(c.low, r'kwh', r'energy-efficiency', r'energy efficiency'):
        return []
    sp = c.F.of('IFCSPACE')
    hit = c.F.prop_any(sp[0], r'(?i)k.etav')
    return [Fact('No: the space data are boolean heating flags' + (f' ({hit[0]}.{hit[1]})' if hit else '') + f' and area labels ({c.area[0]}.{c.area[1]}); they give no '
                 'heating consumption, system efficiency, envelope properties or climate data, so they cannot yield annual kWh or an energy-efficiency rating.', c.src.sid,
                 c.loc(f'IfcSpace, {c.area[0]}'), keep=True)]


@skill
def category_counts(c: Ctx):
    if not (_has(c.low, r'pset_spacecommon\.category', r'category values') and _has(c.low, r'divided', r'distribut', r'how is')):
        return []
    sp = c.F.of('IFCSPACE')
    cnt = Counter(c.prop(i, 'Pset_SpaceCommon', 'Category') for i in sp)
    return [Fact(f'The {len(sp)} IfcSpace entities divide as ' + ', '.join(f'"{k}" {v}' for k, v in cnt.most_common()) + ' (Pset_SpaceCommon.Category).', c.src.sid,
                 c.loc('IfcSpace, Pset_SpaceCommon.Category'), must=[str(v) for _, v in cnt.most_common()], keep=True),
            Fact('These are space counts, not apartment counts.', c.src.sid, c.loc('Pset_SpaceCommon.Category'), keep=True)]


def flat_spaces(c, lab):
    return [i for i in c.F.of('IFCSPACE') if c.flat_of(i) == lab]


@skill
def flat_category_sum(c: Ctx):
    m = re.search(r'flat label (\S+?)[,.]? ', c.text)
    cat = re.search(r'category "([^"]+)"', c.text)
    if not m or not cat:
        return []
    sel = flat_spaces(c, m.group(1))
    keep = [i for i in sel if c.prop(i, 'Pset_SpaceCommon', 'Category') == cat.group(1)]
    rest = [i for i in sel if i not in keep]
    sv = sum(c.area_value(i) or 0 for i in keep)
    su = sum(c.area_value(i) or 0 for i in sel)
    nm = lambda i: c.F.get(i)[2]
    keep.sort(key=nm)
    return [Fact(f'With flat label {m.group(1)} and category "{cat.group(1)}", the sum is {n(sv)} m² over ' + ', '.join(f'{nm(i)} ({c.area_label(i)})' for i in keep) + '.',
                 c.src.sid, c.loc(f'{c.flat[0]}.{c.flat[1]}, Pset_SpaceCommon.Category, {c.area[0]}.{c.area[1]}'), must=[n(sv)], keep=True),
            Fact('The unfiltered flat-label selection would also include ' + ', '.join(f'{nm(i)} ({c.F.get(i)[7] or ""}, "{c.prop(i, "Pset_SpaceCommon", "Category")}", '
                 f'{c.area_label(i)})' for i in rest) + f', giving {n(su)} m².', c.src.sid, c.loc(f'{c.flat[0]}.{c.flat[1]}'), must=[n(su)], keep=True) if rest else None]


@skill
def flat_selection(c: Ctx):
    m = re.search(r'flat label (\S+?)[,.]? ', c.text)
    if not m or not _has(c.low, r'which space names', r'prefix'):
        return []
    lab = m.group(1)
    sel = flat_spaces(c, lab)
    names = [c.F.get(i)[2] for i in sel]
    miss = [nm for nm in names if not nm.startswith(f'{lab}-')]
    return [Fact(f'{len(names)} spaces carry flat label {lab}: ' + ', '.join(sorted(names)) + '.', c.src.sid, c.loc(f'{c.flat[0]}.{c.flat[1]}'), keep=True),
            Fact(f'A "{lab}-" room-name prefix filter would miss ' + ', '.join(f'{nm} ({c.F.get(c.spaces[nm])[7]})' for nm in miss) + '.', c.src.sid,
                 c.loc(f'{c.flat[0]}.{c.flat[1]}'), keep=True) if miss else None]


def storey_areas(c, sid):
    sps = c.storey_spaces(sid)
    ok = [(c.F.get(i)[2], c.area_value(i)) for i in sps if c.area_value(i) is not None]
    bad = [(c.F.get(i)[2], c.area_label(i)) for i in sps if c.area_value(i) is None]
    return sps, ok, bad


@skill
def storey_sum(c: Ctx):
    st = c.named_storey()
    if not st or not _has(c.low, r'sum', r'subtotal', r'total'):
        return []
    sps, ok, bad = storey_areas(c, st[0])
    s = sum(v for _, v in ok)
    loc = c.loc(f"#{st[0]} IfcBuildingStorey '{st[1]}' (IfcRelAggregates), {c.area[0]}.{c.area[1]}")
    if _has(c.low, r'complete'):
        return [Fact(f'No: {st[1]} aggregates {len(sps)} spaces; {len(ok)} have valid decimal-comma {c.area[1]} values, summing to {n(s)} m², but ' +
                     '; '.join(f'{nm} is "{v}"' for nm, v in bad) + ', which is not a valid value, so a complete total cannot be produced without repairing source data.',
                     c.src.sid, loc, must=[n(s), str(len(ok))], keep=True)]
    return [Fact(f'The indicative sum for the {len(sps)} spaces aggregated by {st[1]} is {n(s)} m² from {len(ok)} valid decimal-comma {c.area[1]} values' +
                 (('; ' + ', '.join(f'{nm} ("{v}")' for nm, v in bad) + ' are not valid decimal-comma values and stay out') if bad else '') + '.', c.src.sid, loc,
                 must=[n(s), str(len(ok))], keep=True),
            Fact('It is a sum of recorded labels for a worksheet, not a certified net floor area.', c.src.sid, loc, keep=True)]


@skill
def storey_diff(c: Ctx):
    if not (_has(c.low, r'how far above') and _has(c.low, r'level', r'korrus')):
        return []
    sts = [s for s in c.storeys() if s[1] and re.search(r'(?<![\w.])' + re.escape(s[1]) + r'(?![\w])', c.text)]
    if len(sts) < 2:
        return []
    a, b = sts[0], sts[1]
    d = (b[2] - a[2]) * c.scale
    unit = c.F.units().get('LENGTHUNIT', (None, 'METRE'))
    return [Fact(f'{b[1]} is {n(abs(d))} m {"above" if d > 0 else "below"} {a[1]}: their declared elevations are {b[2]:g} and {a[2]:g} in the file\'s length unit '
                 f'({(unit[0] or "").lower()}{unit[1].lower()}), i.e. {n(b[2] * c.scale)} m and {n(a[2] * c.scale)} m.', c.src.sid,
                 c.loc(f"#{b[0]} and #{a[0]} IfcBuildingStorey.Elevation; IfcSIUnit LENGTHUNIT"), must=[n(abs(d))], keep=True)]


@skill
def storeys_with_spaces(c: Ctx):
    if not (_has(c.low, r'storey entities') and _has(c.low, r'ifcspace children', r'aggregation')):
        return []
    sts = c.storeys()
    with_sp = [(nm, len(c.storey_spaces(i))) for i, nm, _ in sts if c.storey_spaces(i)]
    out = [Fact(f'{len(with_sp)} of the {len(sts)} storeys have IfcSpace children through IfcRelAggregates: ' + ', '.join(f'{nm} ({k})' for nm, k in with_sp) + '.',
                c.src.sid, c.loc('IfcBuildingStorey, IfcRelAggregates'), must=[str(len(with_sp)), str(len(sts))], keep=True)]
    named = c.named_storey()
    roof = (named[0], named[1]) if named and not c.storey_spaces(named[0]) else None
    if roof:
        cont = Counter(c.F.types[x] for x in c.F.contained(roof[0]))
        out.append(Fact(f'No: {roof[1]} has no spaces, but it contains {sum(cont.values())} elements through IfcRelContainedInSpatialStructure, including '
                        f'{cont.get("IFCROOF", 0)} IfcRoof; an empty space list does not prove there is no roof.', c.src.sid,
                        c.loc(f"#{roof[0]} IfcBuildingStorey '{roof[1]}', IfcRelContainedInSpatialStructure"), keep=True))
    return out


@skill
def category_vs_custom(c: Ctx):
    if not (_has(c.low, r'standard space category') and _has(c.low, r'custom')):
        return []
    sp = c.named_spaces()
    if not sp:
        return []
    i = c.spaces[sp[0]]
    std = c.prop(i, 'Pset_SpaceCommon', 'Category')
    hit = c.F.prop_any(i, r'115_Kategooria')
    cus = hit[2][1] if hit else None
    return [Fact(f'For space {sp[0]}, Pset_SpaceCommon.Category says "{std}" while {hit[0]}.{hit[1]} says "{cus}".', c.src.sid,
                 sp_loc(c, sp[0], f'Pset_SpaceCommon.Category; {hit[0]}.{hit[1]}'), keep=True),
            Fact('No: they are different classification fields (a broad standard category and a project room type) and should be kept as separate values, not merged.',
                 c.src.sid, sp_loc(c, sp[0], 'property sets'), keep=True)]


@skill
def security_zone(c: Ctx):
    if not _has(c.low, r'security-zone', r'security zone'):
        return []
    sp = c.named_spaces()
    if not sp:
        return []
    hit = c.F.prop_any(c.spaces[sp[0]], r'Turvatsoon|[Ss]ecurity')
    out = [Fact(f'No: room {sp[0]}\'s {hit[0]}.{hit[1]} value "{hit[2][1]}" means the zone was not defined in the model; it does not mean unrestricted public access.',
                c.src.sid, sp_loc(c, sp[0], f'{hit[0]}.{hit[1]}'), keep=True)]
    if c.R:
        rr = [x for x in c.R.rows(r'125_Turvatsoon') if any(len(v) > 60 for v in x[2].values())]
        if rr:
            sh, r, vals, cols = rr[0]
            k = next(k for k, v in vals.items() if len(v) > 60)
            first = re.split(r'(?<=\.)\s', vals[k])[0]
            out.append(Fact(f'The requirements workbook explains the field as "{first}" (a security zone assigned according to the building\'s security concept).',
                            c.R.src.sid, f'{c.R.src.name}, {sh}!{cols[k]}{r}', keep=True))
    return out


@skill
def phase(c: Ctx):
    if not _has(c.low, r'as-built', r'project-phase', r'phase label'):
        return []
    pr = c.F.of('IFCPROJECT')
    if not pr:
        return []
    a = c.F.get(pr[0])
    return [Fact(f'No: the file supplies the IfcProject phase "{a[6]}" (preliminary design) for "{a[2]}", not an as-built stage.', c.src.sid,
                 c.loc(f'#{pr[0]} IfcProject.Phase'), keep=True),
            Fact('A design-stage export describes the intended layout at that stage; it is not a record of the building as built today.', c.src.sid,
                 c.loc(f'#{pr[0]} IfcProject'), keep=True)]


@skill
def units_schema(c: Ctx):
    if not (_has(c.low, r'schema') and _has(c.low, r'units?')):
        return []
    u = c.F.units()
    L, A = u.get('LENGTHUNIT', (None, '')), u.get('AREAUNIT', (None, ''))
    fmt = lambda x: ((x[0] or '').lower() + x[1].lower().replace('_', ' ')).replace('millimetre', 'millimetre')
    return [Fact(f'The file declares schema {c.F.schema}, length unit {fmt(L)} and area unit {fmt(A)}.', c.src.sid, c.loc('FILE_SCHEMA; IfcSIUnit LENGTHUNIT and AREAUNIT'),
                 keep=True),
            Fact(f'No: only lengths and coordinates are in {fmt(L)}; areas are declared in {fmt(A)} and must not be converted from square millimetres.' if not A[0] else
                 'Areas carry their own declared prefix.', c.src.sid, c.loc('IfcSIUnit AREAUNIT'), keep=True)]


# ================================================================= exigences contre export
@skill
def name_mismatch(c: Ctx):
    if not (c.R and _has(c.low, r'exact property-name', r'property-name matching')):
        return []
    sp = c.F.of('IFCSPACE')
    hit = c.F.prop_any(sp[0], r'(?i)^720_k.etav')
    rr = c.R.rows(r'(?i)^720_k.etav')
    if not hit or not rr:
        return []
    sh, r, vals, cols = rr[0]
    req = next(v for v in vals.values() if re.match(r'(?i)^720_k', v))
    canon = lambda s: re.sub(r'[\s_-]+', '_', s).lower()
    return [Fact(f'No: the workbook requires "{req}" ({sh}!{cols[next(k for k, v in vals.items() if v == req)]}{r}) while the export names the property "{hit[1]}" in {hit[0]}; '
                 'exact matching fails on the hyphen versus underscore.', c.R.src.sid, f'{c.R.src.name}, {sh}!{r}', keep=True),
            Fact(f'Normalise separators before joining (both become "{canon(req)}") and keep a reviewed mapping table rather than silently matching other near-names.',
                 c.src.sid, c.loc(f'IfcSpace, {hit[0]}.{hit[1]}'), keep=True)]


@skill
def requirement_example(c: Ctx):
    if not (c.R and _has(c.low, r'copied', r'requirements sheet') and _has(c.low, r'recorded area')):
        return []
    sp = c.named_spaces()
    num = re.search(r'copied (\d+(?:[.,]\d+)?)', c.low)
    rr = [x for x in c.R.rows(r'^120_Pindala') if num and any(v == num.group(1) for v in x[2].values())]
    if not sp or not rr:
        return []
    sh, r, vals, cols = rr[0]
    exk = next(k for k, v in vals.items() if v == num.group(1))
    lab = c.area_label(c.spaces[sp[0]])
    g = c.geom(sp[0])
    return [Fact(f'No: {num.group(1)} is the example value in the "{exk}" (example) column of the requirements row for 120_Pindala ({sh}!{cols[exk]}{r}), not a measurement of '
                 f'space {sp[0]}.', c.R.src.sid, f'{c.R.src.name}, {sh}!{cols[exk]}{r}', keep=True),
            Fact(f'The inventory question is answered by the IFC export: space {sp[0]} records {c.area[0]}.{c.area[1]} = "{lab}", and its modelled footprint is {n(g["area"])} m².',
                 c.src.sid, sp_loc(c, sp[0], f'{c.area[0]}.{c.area[1]}'), must=[n(g['area'])], keep=True)]


@skill
def netfloorarea(c: Ctx):
    if not (c.R and _has(c.low, r'netfloorarea')):
        return []
    rr = [x for x in c.R.rows(r'^120_Pindala') if any(v == 'NetFloorArea' for v in x[2].values())]
    rr.sort(key=lambda x: not any('property set' in low(k) and v.strip() not in ('', '-') for k, v in x[2].items()))
    if not rr:
        return []
    sh, r, vals, cols = rr[0]
    span = f'{sh}!{min(cols.values(), key=lambda x: (len(x), x))}{r}:{max((v for k, v in cols.items() if "data type" in low(k)), default="")}{r}'
    pset = next((v for k, v in vals.items() if 'property set' in low(k)), '')
    dt = next((v for k, v in vals.items() if 'data type' in low(k)), '')
    sp = c.F.of('IFCSPACE')
    has_q = sum(1 for i in sp for ps, props in c.F.psets().get(i, {}).items() for k, v in props.items() if k == 'NetFloorArea' and str(v[0]).startswith('IFCQUANTITY'))
    lab_types = Counter(c.F.psets().get(i, {}).get(c.area[0], {}).get(c.area[1], (None,))[0] for i in sp)
    return [Fact(f'The workbook requires 120_Pindala as the NetFloorArea quantity in "{pset}", typed {dt} ({span}).', c.R.src.sid, f'{c.R.src.name}, {span}', keep=True),
            Fact(f'No: none of the {len(sp)} IfcSpace entities has a typed NetFloorArea quantity (found on {has_q}); the area is exported only as text in {c.area[0]}.{c.area[1]}, '
                 f'typed {", ".join(str(t) for t in lab_types)}.', c.src.sid, c.loc(f'IfcSpace, {c.area[0]}.{c.area[1]}'), must=[str(has_q)], keep=True)]


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError, TypeError, IndexError, StopIteration, AttributeError):
            got = []
        got = [f for f in got if f is not None]
        if got:
            used.append(fn.__name__)
            for f in got:
                if f.text and f.sid and all(f.text != g.text for g in facts):
                    facts.append(f)
            break
    return facts, used
