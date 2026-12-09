"""Famille « registre et inventaire d'arbres en points GeoJSON, avec vues de dessin, vue 3D, réponse de comptage WFS et
fiches de catalogue CKAN » (Zürich).

Reconnue à la STRUCTURE : couches de points dont les propriétés portent un numéro d'arbre (baumnummer) avec, pour l'une,
x / y / uuid_tlm3d (inventaire dérivé) et, pour l'autre, quartier / strasse / kategorie (registre) ; vues en polygones
(couronnes, symboles de position, parties 3D) ; réponse WFS numberOfFeatures ; fiches CKAN (result.notes). Mesures planes
en EPSG:2056 : longitude/latitude natives transformées par Helmert à 3 paramètres vers CH1903+ (Bessel) puis projection
cylindrique conforme suisse (formules rigoureuses swisstopo), distances euclidiennes, rayon inclus. Les numéros d'arbre,
rues, rayons, années et libellés sont lus dans la question et son contexte ; les citations viennent des fiches fournies.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

from core import Fact, read_text

NAME = 'zurich'
_CACHE: dict = {}


def n(x) -> str:
    return f'{x:,}'


def r2(x) -> str:
    return f'{x:,.2f}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


# ---------------------------------------------------------------- EPSG:4326 -> EPSG:2056
_A, _F = 6378137.0, 1 / 298.257223563
_AB, _FB = 6377397.155, 1 / 299.1528128
_SHIFT = (674.374, 15.056, 405.346)          # CH1903+ -> WGS 84 (1), translation géocentrique
_EB2 = _FB * (2 - _FB)
_E = math.sqrt(_EB2)
_P0, _L0 = math.radians(46 + 57 / 60 + 8.66 / 3600), math.radians(7 + 26 / 60 + 22.50 / 3600)
_R = _AB * math.sqrt(1 - _EB2) / (1 - _EB2 * math.sin(_P0) ** 2)
_AL = math.sqrt(1 + _EB2 / (1 - _EB2) * math.cos(_P0) ** 4)
_B0 = math.asin(math.sin(_P0) / _AL)
_K = (math.log(math.tan(math.pi / 4 + _B0 / 2)) - _AL * math.log(math.tan(math.pi / 4 + _P0 / 2))
      + _AL * _E / 2 * math.log((1 + _E * math.sin(_P0)) / (1 - _E * math.sin(_P0))))


def lv95(lon, lat):
    """(E, N) en EPSG:2056 d'un point WGS84 (hauteur nulle)."""
    e2 = _F * (2 - _F)
    p, l = math.radians(lat), math.radians(lon)
    N = _A / math.sqrt(1 - e2 * math.sin(p) ** 2)
    X, Y, Z = N * math.cos(p) * math.cos(l) - _SHIFT[0], N * math.cos(p) * math.sin(l) - _SHIFT[1], N * (1 - e2) * math.sin(p) - _SHIFT[2]
    lb = math.atan2(Y, X)
    pp = math.hypot(X, Y)
    phi = math.atan2(Z, pp * (1 - _EB2))
    for _ in range(10):
        Nb = _AB / math.sqrt(1 - _EB2 * math.sin(phi) ** 2)
        phi = math.atan2(Z, pp * (1 - _EB2 * Nb / (Nb + pp / math.cos(phi) - Nb)))
    S = _AL * math.log(math.tan(math.pi / 4 + phi / 2)) - _AL * _E / 2 * math.log((1 + _E * math.sin(phi)) / (1 - _E * math.sin(phi))) + _K
    b = 2 * (math.atan(math.exp(S)) - math.pi / 4)
    lr = _AL * (lb - _L0)
    lbar = math.atan(math.sin(lr) / (math.sin(_B0) * math.tan(b) + math.cos(_B0) * math.cos(lr)))
    bbar = math.asin(math.cos(_B0) * math.sin(b) - math.sin(_B0) * math.cos(b) * math.cos(lr))
    return 2_600_000 + _R * lbar, 1_200_000 + _R / 2 * math.log((1 + math.sin(bbar)) / (1 - math.sin(bbar)))


def ring_area(pts):
    o = pts[0]
    s = 0.0
    for i in range(len(pts) - 1):
        (x1, y1), (x2, y2) = (pts[i][0] - o[0], pts[i][1] - o[1]), (pts[i + 1][0] - o[0], pts[i + 1][1] - o[1])
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def _orient(a, b, c, tol=1e-12):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > tol) - (v < -tol)


def _on(a, b, c, tol=1e-9):
    return min(a[0], b[0]) - tol <= c[0] <= max(a[0], b[0]) + tol and min(a[1], b[1]) - tol <= c[1] <= max(a[1], b[1]) + tol


def ring_defects(pts):
    """Défauts d'un anneau après retrait des points répétés consécutifs : trop peu de sommets, retour en arrière, croisement
    ou contact entre côtés non adjacents."""
    o = pts[0]
    d = [(pts[0][0] - o[0], pts[0][1] - o[1])]
    for p in pts[1:]:
        q = (p[0] - o[0], p[1] - o[1])
        if q != d[-1]:
            d.append(q)
    if d[0] != d[-1]:
        return ['is not closed']
    m = len(d) - 1
    if m < 3:
        return ['has fewer than three distinct vertices']
    out = []
    for i in range(m):
        a, b, c = d[i - 1], d[i], d[(i + 1) % m]
        if _orient(a, b, c) == 0 and (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < 0:
            out.append(f'doubles back on itself at vertex {i}, so the boundary touches itself')
    for i in range(m):
        for j in range(i + 2, m):
            if i == 0 and j == m - 1:
                continue
            a1, a2, b1, b2 = d[i], d[i + 1], d[j], d[j + 1]
            o1, o2, o3, o4 = _orient(a1, a2, b1), _orient(a1, a2, b2), _orient(b1, b2, a1), _orient(b1, b2, a2)
            if (o1 * o2 < 0 and o3 * o4 < 0) or (o1 == 0 and _on(a1, a2, b1)) or (o2 == 0 and _on(a1, a2, b2)) \
                    or (o3 == 0 and _on(b1, b2, a1)) or (o4 == 0 and _on(b1, b2, a2)):
                out.append(f'has edges {i} and {j} touching or crossing')
    return out


# ---------------------------------------------------------------- sources
class Layer:
    def __init__(self, src, d):
        self.src = src
        self.bbox = d.get('bbox')
        self.feats = d.get('features') or []
        self.props = [f.get('properties') or {} for f in self.feats]
        self.keys = set().union(*[set(p) for p in self.props[:50]]) if self.props else set()
        gt = Counter((f.get('geometry') or {}).get('type') for f in self.feats[:50])
        self.gtype = gt.most_common(1)[0][0] if gt else None
        self.three_d = False
        if self.gtype in ('MultiPolygon', 'Polygon') and self.feats:
            c = self.feats[0]['geometry']['coordinates']
            while isinstance(c, list) and c and isinstance(c[0], list):
                c = c[0]
            self.three_d = isinstance(c, list) and len(c) >= 3
        self._xy = None

    @property
    def role(self):
        if self.gtype == 'Point' and 'baumnummer' in self.keys:
            if {'uuid_tlm3d', 'x', 'y'} <= self.keys:
                return 'inventory'
            if {'strasse', 'quartier'} & self.keys:
                return 'register'
        if self.gtype in ('MultiPolygon', 'Polygon'):
            if self.three_d and 'baumteil' in self.keys:
                return 'parts3d'
            if 'baumnummer' in self.keys:
                return 'crowns'
            if 'objid' in self.keys:
                return 'symbols'
        return None

    def xy(self):
        if self._xy is None:
            self._xy = [lv95(*f['geometry']['coordinates'][:2]) if f.get('geometry') else None for f in self.feats]
        return self._xy


def load(src):
    key = str(src.path)
    if key not in _CACHE:
        val = None
        try:
            if src.ext in ('.geojson', '.json'):
                with src.path.open(encoding='utf-8') as f:
                    head = f.read(400)
                if '"FeatureCollection"' in head or '"features"' in head:
                    d = json.loads(read_text(src.path))
                    lay = Layer(src, d)
                    val = lay if lay.role else None
                else:
                    d = json.loads(read_text(src.path))
                    if isinstance(d, dict) and isinstance(d.get('result'), dict) and 'notes' in d['result']:
                        val = ('meta', d['result'])
            elif src.ext == '.xml':
                t = read_text(src.path)
                m = re.search(r'numberOfFeatures="(\d+)"', t)
                ts = re.search(r'timeStamp="([^"]+)"', t)
                tn = re.search(r'TYPENAME=([\w]+)', t)
                if m:
                    val = ('hits', int(m.group(1)), ts.group(1) if ts else '', tn.group(1) if tn else '')
            elif src.ext in ('.txt', '.md'):
                t = ' '.join(read_text(src.path).split())
                if re.search(r'register|inventory|frozen', t, re.I):
                    val = ('guide', t)
        except Exception:
            val = None
        _CACHE[key] = val
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = (q.text + ' ').replace('’', "'").replace('−', '-')
        self.low = self.text.lower()
        self.ctx = (q.context or '').replace('’', "'").replace('−', '-')
        self.L, self.meta, self.hits, self.guide = {}, {}, None, None
        if not any(s.ext in ('.geojson', '.json') and s.path.stat().st_size > 1_000_000 for s in q.sources):
            return
        for s in q.sources:
            v = load(s)
            if isinstance(v, Layer):
                self.L[v.role] = v
            elif isinstance(v, tuple) and v[0] == 'meta':
                txt = json.dumps(v[1], ensure_ascii=False)
                self.meta['inventory' if 'TLM3D' in txt else 'register'] = (s, v[1])
            elif isinstance(v, tuple) and v[0] == 'hits':
                self.hits = (s,) + v[1:]
            elif isinstance(v, tuple) and v[0] == 'guide':
                self.guide = (s, v[1])

    @property
    def ok(self):
        return 'register' in self.L and 'inventory' in self.L

    def lay(self, role):
        return self.L.get(role)

    def loc(self, role, what):
        return f'{self.L[role].src.name}, {what}'

    def sid(self, role):
        return self.L[role].src.sid

    def guide_fact(self, pat):
        if not self.guide:
            return None
        s = next((x.strip() for x in re.split(r'(?<=[.])\s+', self.guide[1]) if re.search(pat, x, re.I)), '')
        return Fact(f'The reading guide states: "{s}"', self.guide[0].sid, f'{self.guide[0].name}, guide text', claim=s, kind='doc') if s else None

    def meta_sentence(self, which, pat, field=None):
        if which not in self.meta:
            return ''
        r = self.meta[which][1]
        texts = [str(r.get(field, ''))] if field else [str(r.get('notes', '')), str(r.get('sszBemerkungen', ''))]
        for t in texts:
            t = t.replace('&quot;', '"')
            for line in re.split(r'\n+', t):
                for s in re.split(r'(?<=[.])\s+', line.strip(' -*\t')):
                    if re.search(pat, s):
                        return s.strip(' *')
        return ''

    def meta_fact(self, which, pat, gloss, field=None):
        s = self.meta_sentence(which, pat, field)
        if not s:
            return None
        src = self.meta[which][0]
        return Fact(f'The {which} metadata says: "{s}"' + (f' ({gloss})' if gloss else '') + '.', src.sid, f'{src.name}, result.{field or "notes"}',
                    claim=s, keep=True)

    def tree_ids(self):
        return re.findall(r'\b((?:BK_|TLM3D_)?[A-Za-z]{2}-\d+)\b', self.ctx + ' ' + self.text)

    def find(self, role, bn):
        lay = self.L[role]
        return [i for i, p in enumerate(lay.props) if p.get('baumnummer') == bn]


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def pct(a, b):
    return f'{100 * a / b:.2f}' if b else '0.00'


# ================================================================= couverture et dates
@skill
def totals(c: Ctx):
    if not _has(c.low, r'two point files', r'different totals'):
        return []
    R, I = c.lay('register'), c.lay('inventory')
    ns = Counter(p['baumnummer'].split('_')[0] for p in I.props if '_' in str(p.get('baumnummer')))
    ru = (c.meta.get('register') or (None, {}))[1].get('dateLastUpdated')
    iu = (c.meta.get('inventory') or (None, {}))[1].get('dateLastUpdated')
    out = [Fact(f'The register point file has {n(len(R.feats))} records and the inventory point file {n(len(I.feats))}, a difference of '
                f'{n(len(I.feats) - len(R.feats))}.', c.sid('register'), c.loc('register', 'features') + '; ' + c.loc('inventory', 'features'),
                must=[n(len(R.feats)), n(len(I.feats))], keep=True),
           Fact('No: the difference cannot be described as trees planted since the older dataset. The inventory is a derived product that combines '
                f'register-based records ({n(ns.get("BK", 0))} BK_ IDs) with {n(ns.get("TLM3D", 0))} TLM3D_ points from the swisstopo landscape model; '
                + (f'it is also the older file (last updated {iu}, against {ru} for the register).' if iu and ru else 'the two files have different scopes.'),
                c.sid('inventory'), c.loc('inventory', 'baumnummer prefixes'), keep=True),
           c.meta_fact('inventory', r'Baumkataster von GSZ und dem Landschaftsmodell', 'a city-wide inventory based on the GSZ register and the swisstopo landscape model TLM3D'),
           c.guide_fact(r'Count records')]
    return out


@skill
def register_scope(c: Ctx):
    if not _has(c.low, r'cover every tree', r'private gardens', r'woodland'):
        return []
    return [Fact('No: the register is not meant to cover every tree in Zürich.', c.sid('register'), c.loc('register', 'scope'), keep=True),
            c.meta_fact('register', r'^Im Baumkataster werden alle', 'all city trees in street space managed or maintained by Grün Stadt Zürich'),
            c.meta_fact('register', r'^Ergänzt wird', 'supplemented by the fruit-tree inventory and trees of selected public green spaces and private trees'),
            c.meta_fact('inventory', r'Zu Baumstandorten auf Privatgrund', 'there has so far been no information on tree locations on private land'),
            Fact('So private gardens are covered only for selected private trees, and woodland is outside even the derived inventory, which is described as covering '
                 'the city area excluding forest ("excl. Wald").' if 'excl. Wald' in json.dumps((c.meta.get('inventory') or (None, {}))[1], ensure_ascii=False)
                 else 'Private gardens and woodland are therefore not fully covered.', c.meta['inventory'][0].sid if 'inventory' in c.meta else c.sid('register'),
                 f'{c.meta["inventory"][0].name}, result.notes' if 'inventory' in c.meta else c.loc('register', 'scope'), keep=True)]


def _input_years(c):
    s = c.meta_sentence('inventory', r'Datenstand', 'sszBemerkungen') if 'inventory' in c.meta else ''
    txt = str((c.meta.get('inventory') or (None, {}))[1].get('sszBemerkungen', ''))
    items = re.findall(r'-\s*([^\n;]*?);?\s*Datenstand (\d{4})', txt)
    return [(re.sub(r'\s*\(.*?\)', '', a).strip(' :'), y) for a, y in items], s


@skill
def input_years(c: Ctx):
    if not _has(c.low, r'downloaded these today', r'input years'):
        return []
    I = c.lay('inventory')
    ds = sorted({str(p.get('datenstand'))[:8] for p in I.props if p.get('datenstand')})
    items, _ = _input_years(c)
    nice = lambda d: f'{d[6:8]}.{d[4:6]}.{d[:4]}'
    span = f'from {nice(ds[0])} to {nice(ds[-1])}' if len(ds) > 1 else f'of {nice(ds[0])}' if ds else ''
    return [Fact(f'No: downloading the file today does not make its positions and heights observations from 2026. The inventory records carry datenstand values '
                 f'{span}, and the inventory metadata gives dateLastUpdated {(c.meta.get("inventory") or (None, {}))[1].get("dateLastUpdated")}.',
                 c.sid('inventory'), c.loc('inventory', 'properties.datenstand'), keep=True),
            Fact('The input years to mention are: ' + join(f'{a} (Datenstand {y})' for a, y in items) + '.' if items else '', c.meta['inventory'][0].sid
                 if 'inventory' in c.meta else c.sid('inventory'), f'{c.meta["inventory"][0].name}, result.sszBemerkungen (Datengrundlage)' if 'inventory' in c.meta else '',
                 keep=True),
            c.guide_fact(r'Hypothetical computations do not certify')]


@skill
def recent_planting_source(c: Ctx):
    if not _has(c.low, r'recent planting', r'newer source'):
        return []
    ru = (c.meta.get('register') or (None, {}))[1]
    iu = (c.meta.get('inventory') or (None, {}))[1]
    return [Fact(f'Start with the current register: its metadata gives dateLastUpdated {ru.get("dateLastUpdated")} with updateInterval '
                 f'{join(ru.get("updateInterval") or [])}, while the inventory was last updated {iu.get("dateLastUpdated")} '
                 f'({join(iu.get("updateInterval") or [])}) and is built from 2021 inputs.', c.meta['register'][0].sid, f'{c.meta["register"][0].name}, result.dateLastUpdated',
                 keep=True),
            Fact(f'The inventory is bigger ({n(len(c.lay("inventory").feats))} against {n(len(c.lay("register").feats))} records) because it adds TLM3D points, '
                 'not because it is newer.', c.sid('inventory'), c.loc('inventory', 'baumnummer prefixes'), keep=True)]


# ================================================================= recoupements
def _ns(c):
    I = c.lay('inventory')
    return Counter(str(p.get('baumnummer')).split('_')[0] for p in I.props)


@skill
def namespaces(c: Ctx):
    if not _has(c.low, r'namespaces', r'interchangeable'):
        return []
    I = c.lay('inventory')
    ns = _ns(c)
    g = {k: Counter(p.get('genauigkeit') for p in I.props if str(p.get('baumnummer')).startswith(k + '_')) for k in ns}
    u = {k: sum(1 for p in I.props if str(p.get('baumnummer')).startswith(k + '_') and p.get('uuid_tlm3d')) for k in ns}
    return [Fact('The inventory has ' + join(f'{n(v)} {k}_ IDs' for k, v in ns.most_common()) + f', {n(len(I.feats))} in total.', c.sid('inventory'),
                 c.loc('inventory', 'properties.baumnummer prefix'), must=[n(v) for v in ns.values()], keep=True),
            Fact('No: they are not interchangeable labels. ' + ' '.join(
                f'The {k}_ rows carry genauigkeit values ' + join(f'"{x}" ({n(v)})' for x, v in g[k].most_common(3)) + f' and {n(u[k])} have a uuid_tlm3d.'
                for k in ns) + ' BK_ marks records taken from the GSZ tree register and TLM3D_ marks points from the swisstopo landscape model.',
                 c.sid('inventory'), c.loc('inventory', 'properties.genauigkeit and uuid_tlm3d'), keep=True)]


def _key_sets(c):
    I, R = c.lay('inventory'), c.lay('register')
    bk = {p['baumnummer'][3:] for p in I.props if str(p.get('baumnummer')).startswith('BK_')}
    reg = {p.get('baumnummer') for p in R.props if p.get('baumnummer')}
    return bk, reg


@skill
def keys_both(c: Ctx):
    if not _has(c.low, r'strip only the leading bk_', r'remove exactly the leading bk_', r'leading bk_'):
        return []
    bk, reg = _key_sets(c)
    both = bk & reg
    out = [Fact(f'After removing only the leading "BK_", {n(len(bk))} inventory keys remain; {n(len(both))} of them also occur as register baumnummer values '
                f'(out of {n(len(reg))} register values).', c.sid('inventory'), c.loc('inventory', 'baumnummer') + '; ' + c.loc('register', 'baumnummer'),
                must=[n(len(both))], keep=True)]
    if _has(c.low, r'only in'):
        out.append(Fact(f'{n(len(reg - bk))} keys occur only in the register and {n(len(bk - reg))} only in the inventory BK_ group.', c.sid('register'),
                        c.loc('register', 'baumnummer not in the BK_ keys'), must=[n(len(reg - bk)), n(len(bk - reg))], keep=True))
        iu = (c.meta.get('inventory') or (None, {}))[1].get('dateLastUpdated')
        ru = (c.meta.get('register') or (None, {}))[1].get('dateLastUpdated')
        out.append(Fact('No: they cannot be labelled planted and felled trees. This is a string comparison of identifiers between two products with different dates '
                        f'(inventory updated {iu} from 2021 register data, register updated {ru}) and scopes; an unmatched key can also come from a renumbered, moved or '
                        'out-of-scope record, and the files record no planting or felling events.', c.sid('register'), c.loc('register', 'baumnummer'), keep=True))
        out.append(c.guide_fact(r'Count records, not inferred'))
    return out


@skill
def objectid_join(c: Ctx):
    m = re.search(r'objectid (\d+)', c.low)
    if not m or 'crowns' not in c.L:
        return []
    oid = int(m.group(1))
    C, R = c.lay('crowns'), c.lay('register')
    cp = next((p for p in C.props if p.get('objectid') == oid), None)
    rp = next((p for p in R.props if p.get('objectid') == oid), None)
    if not cp or not rp:
        return []
    real = next((p for p in R.props if p.get('baumnummer') == cp.get('baumnummer')), None)
    return [Fact(f'No: objectid {oid} is not a valid match. In the crown drawing it is baumnummer {cp.get("baumnummer")} (objid {cp.get("objid")}); in the register it '
                 f'is baumnummer {rp.get("baumnummer")} ({rp.get("baumnamedeu")}). objectid is a row number local to each layer.', c.sid('crowns'),
                 c.loc('crowns', f'objectid {oid}') + '; ' + c.loc('register', f'objectid {oid}'), keep=True),
            Fact(f'Inspect baumnummer instead: {cp.get("baumnummer")} is register objectid {real.get("objectid")}' + (f', with kronendurchmesser {real.get("kronendurchmesser")}'
                 if real.get('kronendurchmesser') is not None else '') + '.' if real else 'Inspect baumnummer instead.', c.sid('register'),
                 c.loc('register', f'baumnummer {cp.get("baumnummer")}'), keep=True)]


# ================================================================= dessins et 3D
def _crown_geoms(c):
    C = c.lay('crowns')
    out = {}
    for f, p in zip(C.feats, C.props):
        g = f.get('geometry') or {}
        polys = g.get('coordinates') if g.get('type') == 'MultiPolygon' else [g.get('coordinates')]
        area, defects = 0.0, []
        for poly in polys:
            rings = [[lv95(x, y) for x, y, *_ in ring] for ring in poly]
            for k, r in enumerate(rings):
                for d in ring_defects(r):
                    defects.append(('its exterior ring ' if k == 0 else f'its interior ring {k} ') + d)
            area += ring_area(rings[0]) - sum(ring_area(h) for h in rings[1:])
        out[p.get('baumnummer')] = (area, defects, p)
    return out


@skill
def crown_validity(c: Ctx):
    if 'crowns' not in c.L or not _has(c.low, r'validate', r'geometry fails'):
        return []
    G = _crown_geoms(c)
    bad = [(k, v) for k, v in G.items() if v[1]]
    if not bad:
        return []
    k, (a, d, p) = bad[0]
    return [Fact(f'{"Only one geometry fails" if len(bad) == 1 else f"{len(bad)} geometries fail"}: the crown polygon of tree {k} (objectid {p.get("objectid")}, objid '
                 f'{p.get("objid")}) is invalid after transformation to EPSG:2056: {d[0]}'
                 + f'; the other {len(G) - len(bad)} of the {len(G)} drawn polygons pass.', c.sid('crowns'), c.loc('crowns', f'baumnummer {k}, geometry'), keep=True),
            Fact('No: the row should not be dropped quietly. Report the invalid geometry with any area result, or exclude it explicitly and say so; the reading guide '
                 'rules out repairing or silently dropping it.', c.sid('crowns'), c.loc('crowns', 'geometry'), keep=True),
            c.guide_fact(r'Do not repair invalid')]


@skill
def crown_areas(c: Ctx):
    ids = [i for i in c.tree_ids() if not i.startswith(('BK_', 'TLM3D_'))]
    if 'crowns' not in c.L or len(ids) < 2 or not _has(c.low, r'crown footprint', r'crown footprints'):
        return []
    G = _crown_geoms(c)
    got = [(i, G[i][0]) for i in ids if i in G]
    if len(got) < 2:
        return []
    out = []
    if _has(c.low, r'larger than', r'how many square metres'):
        (a, x), (b, y) = got[0], got[1]
        big, small = (a, x), (b, y)
        if x < y:
            big, small = (b, y), (a, x)
        out.append(Fact(f'{big[0]}\'s supplied crown footprint is {r2(big[1] - small[1])} square metres larger than {small[0]}\'s: {r2(big[1])} m² against {r2(small[1])} m² '
                        '(planar areas in EPSG:2056, from the unrounded geometry, rounded only at the end).', c.sid('crowns'),
                        c.loc('crowns', f'geometry of {a} and {b}'), must=[r2(big[1] - small[1])], keep=True))
    else:
        top = max(got, key=lambda t: t[1])
        out.append(Fact(f'{top[0]} has the largest supplied crown footprint, {r2(top[1])} square metres. The planar areas in EPSG:2056 are '
                        + join(f'{i} {r2(a)} m²' for i, a in got) + '.', c.sid('crowns'), c.loc('crowns', 'geometry of ' + ', '.join(i for i, _ in got)),
                        must=[r2(top[1])], keep=True))
    bad = [i for i, _ in got if G[i][1]]
    if bad:
        out.append(Fact(f'The drawn polygon{"s" if len(bad) > 1 else ""} of {join(bad)} {"are" if len(bad) > 1 else "is"} used as supplied.', c.sid('crowns'),
                        c.loc('crowns', 'geometry'), keep=False))
    out.append(c.meta_fact('register', r'Kronendurchmesser im Baumkataster sind unvollständig', 'the crown diameters are incomplete, irregularly updated and only estimated'))
    return out


@skill
def crown_subset(c: Ctx):
    if 'crowns' not in c.L or not _has(c.low, r'city-wide', r'canopy cover'):
        return []
    C = c.lay('crowns')
    G = _crown_geoms(c)
    tot = sum(v[0] for v in G.values())
    return [Fact(f'No: the {n(len(C.feats))} features are a bounded subset of the crown drawing, not the whole city, even though the collection bbox '
                 f'({", ".join(str(x) for x in C.bbox)}) spans the service extent. Their summed planar area ({r2(tot)} m² in EPSG:2056) is only the area of these drawn '
                 'circles, not the city\'s total canopy cover.', c.sid('crowns'), c.loc('crowns', 'bbox and features'), keep=True),
            c.meta_fact('register', r'Kronendurchmesser im Baumkataster sind unvollständig', 'the crown diameters are incomplete, irregularly updated and only estimated'),
            c.guide_fact(r'service-wide bbox')]


@skill
def symbol_radius(c: Ctx):
    if 'symbols' not in c.L or not _has(c.low, r'little circles', r'radius do they represent', r'trunk radius'):
        return []
    S = c.lay('symbols')
    rad = []
    for f in S.feats:
        g = f['geometry']
        ring = (g['coordinates'][0][0] if g['type'] == 'MultiPolygon' else g['coordinates'][0])
        rad.append(math.sqrt(ring_area([lv95(x, y) for x, y, *_ in ring]) / math.pi))
    return [Fact('They represent a nominal 10 cm radius: the register metadata describes this layer as the tree location drawn as a circle with a 10 cm radius for '
                 f'CAD export. Measured in EPSG:2056, the {len(rad)} supplied circles have area-equivalent radii of {min(rad):.2f} to {max(rad):.2f} m, because their '
                 'vertices are stored with rounded coordinates.', c.sid('symbols'), c.loc('symbols', 'geometry'), keep=True),
            c.meta_fact('register', r'Kreis \(10cm Radius\)', 'the tree location shown as a circle (10 cm radius) for CAD export'),
            Fact('No: it is a drawing symbol of fixed size, not a measured trunk radius.', c.sid('symbols'), c.loc('symbols', 'geometry'), keep=True)]


@skill
def default_crown(c: Ctx):
    if not _has(c.low, r'eight-metre crown', r'8 m crown', r'8-metre crown'):
        return []
    R = c.lay('register')
    k8 = sum(1 for p in R.props if p.get('kronendurchmesser') == 8)
    return [Fact('No: an 8 m crown diameter cannot safely be read as a measurement.', c.sid('register'), c.loc('register', 'kronendurchmesser'), keep=True),
            c.meta_fact('register', r'kein Kronendurchmesser vorhanden', 'where a tree has no crown diameter, a diameter of 8 m is used'),
            c.meta_fact('register', r'Kronendurchmesser im Baumkataster sind unvollständig', 'the crown diameters are incomplete, irregularly updated and only estimated'),
            Fact(f'In the register, {n(k8)} of the {n(len(R.feats))} records have kronendurchmesser = 8; the file does not say which of them are defaults.',
                 c.sid('register'), c.loc('register', 'kronendurchmesser = 8'), must=[n(k8)], keep=True)]


@skill
def gdo_null(c: Ctx):
    if not _has(c.low, r'geometrie_gdo'):
        return []
    R = c.lay('register')
    nul = sum(1 for p in R.props if p.get('geometrie_gdo') in (None, ''))
    pts = sum(1 for f in R.feats if (f.get('geometry') or {}).get('type') == 'Point' and (f['geometry'].get('coordinates') or []))
    return [Fact(f'No: the locations are not lost. geometrie_gdo is null in {n(nul)} of the {n(len(R.feats))} register records, but every record keeps its location in the '
                 f'GeoJSON geometry: {n(pts)} records have a Point with longitude/latitude coordinates.', c.sid('register'),
                 c.loc('register', 'properties.geometrie_gdo and geometry'), must=[n(pts)], keep=True),
            c.guide_fact(r'Use native nulls')]


@skill
def unknown_quality(c: Ctx):
    if not _has(c.low, r'unbekannte qualit'):
        return []
    R = c.lay('register')
    k = sum(1 for p in R.props if p.get('genauigkeit') == 'Unbekannte Qualität')
    return [Fact(f'{n(k)} register locations are marked genauigkeit = "Unbekannte Qualität" (unknown quality).', c.sid('register'),
                 c.loc('register', 'genauigkeit'), must=[n(k)], keep=True),
            Fact('No: the label says their positional quality is unknown, so it does not justify treating them as accurately surveyed points.', c.sid('register'),
                 c.loc('register', 'genauigkeit'), keep=True),
            c.meta_fact('register', r'Standortgenauigkeit', 'trunk-centre position accuracy of under 1 cm to 30 cm, for tachymetrically surveyed locations only'),
            c.meta_fact('register', r'^Private Bäume und Bäume in Grünanlagen', 'private trees and trees in green spaces are mostly recorded to 0.5 to 2 m')]


@skill
def xy_vs_lonlat(c: Ctx):
    if not _has(c.low, r'x and y values', r'in the millions'):
        return []
    I = c.lay('inventory')
    p, f = I.props[0], I.feats[0]
    lon, lat = f['geometry']['coordinates'][:2]
    e, nn = lv95(lon, lat)
    return [Fact('No: they cannot be mixed. The inventory x and y attributes are Swiss LV95 (EPSG:2056) eastings and northings in metres, while the GeoJSON coordinates are '
                 'WGS84 longitude and latitude in degrees (EPSG:4326). For the 75 m calculation, transform the longitude/latitude to EPSG:2056 (x/y order) first and '
                 'measure in metres.', c.sid('inventory'), c.loc('inventory', 'properties.x, properties.y and geometry.coordinates'), keep=True),
            Fact(f'Example: {p.get("baumnummer")} is stored at longitude {lon}, latitude {lat}, which transforms to E {e:.2f}, N {nn:.2f}; its x/y attributes read '
                 f'{p.get("x")}, {p.get("y")}.', c.sid('inventory'), c.loc('inventory', f'objectid {p.get("objectid")}'), keep=True),
            c.guide_fact(r'transform native GeoJSON')]


def _circle(c):
    ids = [i for i in c.tree_ids() if not i.startswith(('BK_', 'TLM3D_'))]
    m = re.search(r'(\d+(?:\.\d+)?)\s*m\b', c.low + ' ' + c.ctx.lower())
    if not ids or not m:
        return None
    R = c.lay('register')
    hit = c.find('register', ids[0])
    if not hit:
        return None
    xy = R.xy()
    a = xy[hit[0]]
    D = [(math.hypot(p[0] - a[0], p[1] - a[1]), i) for i, p in enumerate(xy) if p]
    return ids[0], hit[0], float(m.group(1)), D


@skill
def radius_count(c: Ctx):
    if not _has(c.low, r'within \d+ ?m\b', r'in that \d+ ?m circle'):
        return []
    got = _circle(c)
    if not got:
        return []
    bn, ai, rr, D = got
    R = c.lay('register')
    inr = [i for d, i in D if d <= rr]
    if _has(c.low, r'planting year'):
        yr = re.search(r'(\d{4}) or later', c.low)
        y0 = int(yr.group(1)) if yr else 2000
        k = sum(1 for i in inr if (R.props[i].get('pflanzjahr') or 0) >= y0 and R.props[i].get('pflanzjahr') is not None)
        nul = sum(1 for i in inr if R.props[i].get('pflanzjahr') is None)
        return [Fact(f'{k} of the {len(inr)} register entries in the {rr:g} m circle around {bn} have a planting year of {y0} or later, which is {pct(k, len(inr))}% of all '
                     f'selected entries' + (f' ({nul} have no planting year and stay in the denominator).' if nul else ' (none of them lacks a planting year).'),
                     c.sid('register'), c.loc('register', 'pflanzjahr of the selected entries'), must=[k, pct(k, len(inr))], keep=True)]
    far = max(d for d, i in D if d <= rr)
    nxt = min(d for d, i in D if d > rr)
    return [Fact(f'{len(inr)} register records lie within {rr:g} m of {bn}, including the anchor itself (Euclidean distance in EPSG:2056 after transforming the native '
                 f'longitude/latitude, boundary included).', c.sid('register'), c.loc('register', 'geometry, transformed to EPSG:2056'), must=[len(inr)], keep=True),
            Fact(f'The farthest selected record is {far:.2f} m away and the nearest one left out is {nxt:.2f} m away, so no record sits on the boundary.',
                 c.sid('register'), c.loc('register', 'distances'), keep=True)]


@skill
def nearest_entry(c: Ctx):
    if not _has(c.low, r'nearest'):
        return []
    got = _circle(c) if re.search(r'\d+ ?m\b', c.ctx.lower() + c.low) else None
    if not got:
        ids = [i for i in c.tree_ids() if not i.startswith(('BK_', 'TLM3D_'))]
        if not ids or not c.find('register', ids[0]):
            return []
        R = c.lay('register')
        ai = c.find('register', ids[0])[0]
        a = R.xy()[ai]
        D = [(math.hypot(p[0] - a[0], p[1] - a[1]), i) for i, p in enumerate(R.xy()) if p]
        bn = ids[0]
    else:
        bn, ai, _, D = got
    R = c.lay('register')
    d, i = min((d, i) for d, i in D if i != ai)
    p = R.props[i]
    return [Fact(f'The nearest other register entry to {bn} is {p.get("baumnummer")} ({p.get("baumnamedeu")}), {d:.2f} m away (Euclidean distance in EPSG:2056 after '
                 'transforming the native longitude/latitude).', c.sid('register'), c.loc('register', f'baumnummer {p.get("baumnummer")}, geometry'),
                 must=[f'{d:.2f}'], keep=True)]


# ================================================================= Irchel et champs natifs
def _street(c):
    """Rue citée dans la question : la plus longue valeur de strasse du registre qui y figure telle quelle."""
    R = c.lay('register')
    vals = {p.get('strasse') for p in R.props if p.get('strasse')}
    hits = [v for v in vals if len(v) >= 6 and re.search(r'(?<![\w])' + re.escape(v) + r'(?![\w])', c.text)]
    if not hits:
        return None, []
    s = max(hits, key=len)
    return s, [i for i, p in enumerate(R.props) if p.get('strasse') == s]


@skill
def street_genus(c: Ctx):
    if not _has(c.low, r'most common'):
        return []
    s, rows = _street(c)
    if not rows:
        return []
    R = c.lay('register')
    g = Counter(R.props[i].get('baumgattunglat') for i in rows)
    (g1, k1), (g2, k2) = g.most_common(2)
    return [Fact(f'Among the {n(len(rows))} register entries whose strasse is exactly "{s}", the most common native genus (baumgattunglat) is {g1}, with {n(k1)} entries; '
                 f'next is {g2} with {n(k2)}.', c.sid('register'), c.loc('register', f'strasse = "{s}", baumgattunglat'), must=[n(k1)], keep=True)]


@skill
def street_share(c: Ctx):
    if not _has(c.low, r'share were planted', r'what share'):
        return []
    s, rows = _street(c)
    if not rows:
        return []
    R = c.lay('register')
    yr = re.search(r'(\d{4}) or later', c.low)
    y0 = int(yr.group(1)) if yr else 2000
    known = [i for i in rows if R.props[i].get('pflanzjahr') is not None]
    k = sum(1 for i in known if R.props[i]['pflanzjahr'] >= y0)
    return [Fact(f'{pct(k, len(known))}% of the register entries at "{s}" with a known planting year were planted in {y0} or later: {n(k)} of {n(len(known))}. '
                 f'The {len(rows) - len(known)} entries without a planting year are left out of the denominator.', c.sid('register'),
                 c.loc('register', f'strasse = "{s}", pflanzjahr'), must=[n(k), n(len(known)), pct(k, len(known))], keep=True)]


@skill
def street_counts(c: Ctx):
    if not _has(c.low, r'how many register records', r'no planting year') or _has(c.low, r'inventory entries'):
        return []
    s, rows = _street(c)
    if not rows:
        return []
    R = c.lay('register')
    nul = sum(1 for i in rows if R.props[i].get('pflanzjahr') is None)
    return [Fact(f'There are {n(len(rows))} register records whose strasse is "{s}", and {n(nul)} of them have no planting year (pflanzjahr is null).', c.sid('register'),
                 c.loc('register', f'strasse = "{s}"'), must=[n(len(rows)), n(nul)], keep=True)]


@skill
def planting_year_age(c: Ctx):
    if not _has(c.low, r'biological age', r'fill the missing years with zero'):
        return []
    R = c.lay('register')
    s, rows = _street(c)
    if not rows:
        words = [w for w in re.findall(r'\b([A-Z][a-zäöü]{3,})\b', c.text) if w.lower() not in ('could', 'irchel tree') ]
        cand = Counter(p.get('strasse') for p in R.props if p.get('strasse') and any(w.lower() in p['strasse'].lower().split(',')[0].split() for w in words))
        if cand:
            s = cand.most_common(1)[0][0]
            rows = [i for i, p in enumerate(R.props) if p.get('strasse') == s]
    nul = sum(1 for i in rows if R.props[i].get('pflanzjahr') is None)
    return [Fact('No: pflanzjahr records the planting year in the register, not the year the tree began to grow; a tree is usually planted as a nursery specimen that is '
                 'already some years old, so 2026 minus pflanzjahr is at best a time since planting, not a biological age.', c.sid('register'),
                 c.loc('register', 'pflanzjahr'), keep=True),
            Fact(f'Missing years must stay null, not be filled with zero' + (f': {n(nul)} of the {n(len(rows))} records at "{s}" have no planting year, and a zero would turn '
                 'them into trees about 2,026 years old.' if rows else '.'), c.sid('register'), c.loc('register', 'pflanzjahr null'), keep=True),
            c.guide_fact(r'Use native nulls')]


@skill
def empty_uuid(c: Ctx):
    if not _has(c.low, r'uuid_tlm3d'):
        return []
    I = c.lay('inventory')
    emp = [p for p in I.props if not p.get('uuid_tlm3d')]
    ns = Counter(str(p.get('baumnummer')).split('_')[0] for p in emp)
    tot = _ns(c)
    return [Fact(f'No: they are not invalid trees. {n(len(emp))} inventory rows have an empty uuid_tlm3d, and ' + join(f'{n(v)} of them are {k}_ rows' for k, v in ns.items())
                 + (f' (all {n(tot.get("BK", 0))} BK_ rows), while every TLM3D_ row has one.' if ns.get('BK') == tot.get('BK') and len(ns) == 1 else '.'),
                 c.sid('inventory'), c.loc('inventory', 'uuid_tlm3d by baumnummer prefix'), must=[n(len(emp))], keep=True),
            Fact('The uuid_tlm3d field identifies a point from the swisstopo TLM3D model, so it is expected to be empty for records taken from the GSZ register; removing '
                 'them would delete the register-based part of the inventory.', c.sid('inventory'), c.loc('inventory', 'uuid_tlm3d'), keep=True),
            c.guide_fact(r'Use native nulls')]


@skill
def outside_city(c: Ctx):
    m = re.search(r'labelled ([a-zäöü ]+?)(?:,|\?| how)', c.low)
    if not m or not _has(c.low, r'exclude'):
        return []
    R = c.lay('register')
    field, lab = next(((k, str(p.get(k))) for k in ('quartier', 'kategorie', 'status') for p in R.props if str(p.get(k, '')).lower() == m.group(1).strip()), (None, None))
    if not field:
        return []
    ex = sum(1 for p in R.props if str(p.get(field, '')) == lab)
    sr = (c.meta.get('register') or (None, {}))[1].get('spatialRelationship')
    return [Fact(f'Excluding the {n(ex)} records whose {field} is "{lab}" leaves {n(len(R.feats) - ex)} of the {n(len(R.feats))} register records.', c.sid('register'),
                 c.loc('register', f'properties.{field}'), must=[n(len(R.feats) - ex), n(ex)], keep=True),
            Fact('No: this is a label filter, not a boundary overlay. It relies on the quartier label stored with each record; no city-boundary polygon is supplied to test the '
                 'points against' + (f', and the register metadata gives its spatial scope as "{sr}"' if sr else '') + '.', c.sid('register'),
                 c.loc('register', f'properties.{field}'), keep=True)]


@skill
def street_tree_fields(c: Ctx):
    if not _has(c.low, r'kategorie and status', r'street-tree count'):
        return []
    R = c.lay('register')
    k = sum(1 for p in R.props if p.get('kategorie') == 'Strassenbaum')
    s = sum(1 for p in R.props if p.get('status') == 'Strassenbaum')
    extra = Counter(p.get('status') for p in R.props if p.get('kategorie') == 'Strassenbaum' and p.get('status') != 'Strassenbaum')
    rev = Counter(p.get('kategorie') for p in R.props if p.get('status') == 'Strassenbaum' and p.get('kategorie') != 'Strassenbaum')
    return [Fact(f'kategorie = "Strassenbaum" gives {n(k)} register records and status = "Strassenbaum" gives {n(s)}.', c.sid('register'),
                 c.loc('register', 'kategorie and status'), must=[n(k), n(s)], keep=True),
            Fact(f'The difference of {n(k - s)} comes from rows with kategorie "Strassenbaum" but a different status: ' + join(f'{n(v)} with status "{x}"' for x, v in extra.items())
                 + ('; no row has status "Strassenbaum" with another kategorie' if not rev else '') + '. The two fields are separate classifications, so an exact match on '
                 'status misses the variant label.', c.sid('register'), c.loc('register', 'kategorie = Strassenbaum by status'), keep=True)]


@skill
def inventory_no_year(c: Ctx):
    if not _has(c.low, r'inventory entries have no planting year', r'unknown planting year'):
        return []
    I = c.lay('inventory')
    nul = [p for p in I.props if p.get('pflanzjahr') is None]
    ns = Counter(str(p.get('baumnummer')).split('_')[0] for p in nul)
    return [Fact(f'{n(len(nul))} of the {n(len(I.feats))} inventory entries have no planting year (pflanzjahr is null): ' + join(f'{n(v)} {k}_ entries' for k, v in ns.most_common())
                 + '.', c.sid('inventory'), c.loc('inventory', 'pflanzjahr null by baumnummer prefix'), must=[n(len(nul))], keep=True),
            Fact('No: an unknown planting year does not mean newly planted. Most of these rows are TLM3D_ points derived from laser and aerial data, which carry no planting '
                 'year at all; a null records missing information, not a recent date.', c.sid('inventory'), c.loc('inventory', 'pflanzjahr'), keep=True),
            c.guide_fact(r'Use native nulls')]


# ================================================================= 3D
@skill
def parts_3d(c: Ctx):
    if 'parts3d' not in c.L or not _has(c.low, r'only stamm', r'3d file'):
        return []
    T = c.lay('parts3d')
    k = Counter(p.get('baumteil') for p in T.props)
    out = [Fact(f'All {n(len(T.feats))} features of the supplied 3D file have baumteil = ' + join(f'"{x}" ({n(v)})' for x, v in k.items()) + '.', c.sid('parts3d'),
                c.loc('parts3d', 'properties.baumteil'), must=[n(len(T.feats))], keep=True),
           Fact('No: that does not show that the full service has no crown models. The file is a bounded subset of the 3D service, and the inventory metadata says each 3D '
                'tree is split into a trunk (Stamm) and a crown (Krone).', c.sid('parts3d'), c.loc('parts3d', 'features'), keep=True)]
    if c.hits:
        out.append(Fact(f'The publisher hits response reports numberOfFeatures = {n(c.hits[1])} for the whole 3D service, far more than the {n(len(T.feats))} supplied.',
                        c.hits[0].sid, f'{c.hits[0].name}, wfs:FeatureCollection@numberOfFeatures', keep=True))
    out.append(c.guide_fact(r'Do not extrapolate'))
    return out


@skill
def width_measured(c: Ctx):
    if not _has(c.low, r'width of a 3d crown', r'measured canopy width'):
        return []
    if 'inventory' not in c.meta:
        return []
    ms, mn = c.meta['inventory'][0].sid, f'{c.meta["inventory"][0].name}, result.sszBemerkungen'
    return [Fact('No: the width of a 3D crown model is not a measured canopy width.', ms, mn, keep=True),
            c.meta_fact('inventory', r'Beide Baumteile haben die Standardwerte', 'both tree parts start from standard values of 1 m height and width'),
            c.meta_fact('inventory', r'passende Breite, welche aber nicht durch Messungen', 'the 3D object matches the height attribute and has a suitable width, which however does not come from measurements'),
            Fact('A clearance decision should rely on a field measurement, not on this scaled model width.', ms, mn, keep=True)]


@skill
def stamm_extent(c: Ctx):
    if 'parts3d' not in c.L or not _has(c.low, r'vertical extent'):
        return []
    ids = [i for i in c.tree_ids() if i.startswith(('BK_', 'TLM3D_'))]
    if not ids:
        return []
    T = c.lay('parts3d')
    rows = [(f, p) for f, p in zip(T.feats, T.props) if p.get('baumnummer') == ids[0] and p.get('baumteil') == 'Stamm']
    if not rows:
        return []
    f, p = rows[0]
    zs = []

    def walk(x):
        if isinstance(x, list) and x and isinstance(x[0], (int, float)):
            zs.append(x[2])
        elif isinstance(x, list):
            for y in x:
                walk(y)
    walk(f['geometry']['coordinates'])
    ext = max(zs) - min(zs)
    h = p.get('hoehe_baum_total')
    return [Fact(f'The supplied Stamm geometry of {ids[0]} spans {ext:.2f} m vertically (max(Z) {max(zs):.4f} minus min(Z) {min(zs):.4f}).', c.sid('parts3d'),
                 c.loc('parts3d', f'baumnummer {ids[0]}, baumteil Stamm, Z coordinates'), must=[f'{ext:.2f}'], keep=True),
            Fact(f'That is only the trunk part: the record\'s whole-tree height attribute hoehe_baum_total is {h} m, {float(h) - ext:.2f} m more, so the trunk extent must not '
                 'be reported as the tree height.' if h is not None else '', c.sid('parts3d'), c.loc('parts3d', 'hoehe_baum_total'), keep=True),
            c.guide_fact(r'Height extents')]


@skill
def twice_3d(c: Ctx):
    if not _has(c.low, r'twice as many', r'3d features'):
        return []
    I = c.lay('inventory')
    nums = [int(x.replace(',', '')) for x in re.findall(r'\d[\d,]{4,}', c.text)]
    hits = c.hits[1] if c.hits else (max(nums) if nums else None)
    if not hits:
        return []
    ratio = hits / len(I.feats)
    rt = f'exactly {ratio:g}' if ratio == int(ratio) else f'{ratio:.2f}'
    return [Fact(f'No: {n(hits)} 3D features against {n(len(I.feats))} inventory points is {rt} features per point, which matches the 3D model\'s two parts per tree '
                 '(a Stamm and a Krone), not twice as many trees. The hits count is a feature count from the publisher, not a tree census.',
                 (c.hits[0].sid if c.hits else c.sid('inventory')), (f'{c.hits[0].name}, numberOfFeatures' if c.hits else c.loc('inventory', 'features')), keep=True),
            c.meta_fact('inventory', r'Diese Geometrie wird in den Stamm und die Krone aufgeteilt', 'the geometry is split into the trunk and the crown'),
            c.guide_fact(r'not a computed tree census')]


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
        if got:
            used.append(fn.__name__)
            for f in got:
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
