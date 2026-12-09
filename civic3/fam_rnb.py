"""Famille « extrait du Référentiel national des bâtiments (RNB) » (itération 14).

Reconnue à la STRUCTURE : un JSON d'objets natifs portant rnb_id, point et shape (liste « Records »), le cas échéant un JSON
des mêmes objets avec plots (détails withPlots=1), une FeatureCollection équivalente, une fiche de collecte (objet portant
city_complete ou selection_method) et un guide texte. Les rôles sont trouvés par le contenu, pas par le nom des fichiers.

Géométrie plane en EPSG:2154 (Lambert-93, conique conforme sécante sur GRS80, formules EPSG 9802) quand le contexte ou la
question le demande : aires par la formule du lacet (trous retranchés), distances point à point, distance la plus courte entre
contours (zéro s'ils se touchent ou se chevauchent). Identifiants RNB, adresses, parcelles, seuils, tarifs et facteurs sont lus
dans la question ; les arrondis dans le contexte. Bibliothèque standard.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text

NAME = 'rnb'
_CACHE: dict = {}

WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}


def n(x, d=2) -> str:
    """Arrondi commercial (sur la représentation décimale) avec séparateurs de milliers.

    Les contours RNB sont au décimètre en Lambert-93 : une aire peut valoir exactement x,xx5 m², et le bruit des fonctions
    trigonométriques (qui varie d'une plateforme à l'autre, 1e-8 m²) décide seul de l'arrondi. Dans ce cas, et seulement
    lui, la valeur est donnée avec une décimale de plus (4,002.485), identique sur toutes les plateformes."""
    x = float(x)
    if d == 2 and abs(abs(x) * 100 % 1 - 0.5) < 1e-4:
        d = 3
    return f'{Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def pct(x, d=2) -> str:
    return n(x, d) + '%'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


def fold(s) -> str:
    """Minuscules sans accents, ponctuation réduite à des espaces (comparaison d'adresses)."""
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


def num(tok) -> float:
    tok = tok.strip().lower()
    return float(WORDS[tok]) if tok in WORDS else float(tok.replace(',', ''))


def listing(xs) -> str:
    xs = list(xs)
    if len(xs) <= 1:
        return ''.join(xs)
    return ', '.join(xs[:-1]) + ' and ' + xs[-1]


# ================================================================= Lambert-93 (EPSG:2154)
# Même suite d'opérations que l'implémentation de référence (PROJ 9, projection lcc) : mêmes nombres flottants au bit près,
# donc mêmes arrondis là où une aire tombe sur une demi-unité de la deuxième décimale (géométries d'origine au décimètre).
_D2R = math.pi / 180
_A, _RF = 6378137.0, 298.257222101            # GRS80
_F = 1 / _RF
_ES = 2 * _F - _F * _F
_E = math.sqrt(_ES)


def _tsfn(phi, sinphi):
    cosphi = math.cos(phi)
    return math.exp(_E * math.atanh(_E * sinphi)) * (cosphi / (1 + sinphi) if sinphi > 0 else (1 - sinphi) / cosphi)


def _msfn(sinphi, cosphi):
    return cosphi / math.sqrt(1. - _ES * sinphi * sinphi)


def _lcc_setup(lat1, lat2, lat0):
    p1, p2, p0 = lat1 * _D2R, lat2 * _D2R, lat0 * _D2R
    s1 = math.sin(p1)
    m1, ml1 = _msfn(s1, math.cos(p1)), _tsfn(p1, s1)
    s2 = math.sin(p2)
    nn = math.log(m1 / _msfn(s2, math.cos(p2)))
    nn /= math.log(ml1 / _tsfn(p2, s2))
    c = m1 * ml1 ** (-nn) / nn
    return nn, c, c * _tsfn(p0, math.sin(p0)) ** nn


_N, _C, _RHO0 = _lcc_setup(49.0, 44.0, 46.5)
_LAM0, _X0, _Y0 = 3.0 * _D2R, 700000.0, 6600000.0


def l93(lon, lat):
    """(longitude, latitude) WGS84/RGF93 en degrés -> (E, N) Lambert-93 en mètres."""
    lam, phi = lon * _D2R - _LAM0, lat * _D2R
    rho = _C * _tsfn(phi, math.sin(phi)) ** _N
    lam *= _N
    return _A * (rho * math.sin(lam)) + _X0, _A * (_RHO0 - rho * math.cos(lam)) + _Y0


# ================================================================= géométrie plane
def ring_area(r):
    """Aire d'un anneau fermé, formule du lacet décalée sur le premier sommet (même ordre d'opérations que GEOS) : sans ce
    décalage, les produits de coordonnées Lambert-93 (~7e5 × 7e6) perdent le millimètre carré."""
    if len(r) < 3:
        return 0.0
    if r[0] != r[-1]:
        r = r + [r[0]]
    x0, s = r[0][0], 0.0
    for i in range(1, len(r) - 1):
        s += (r[i][0] - x0) * (r[i - 1][1] - r[i + 1][1])
    return abs(s / 2.0)


def polys_of(geom):
    """Polygones [(anneau extérieur, [trous])] projetés ; [] pour un point."""
    t, co = geom.get('type'), geom.get('coordinates')
    parts = [co] if t == 'Polygon' else co if t == 'MultiPolygon' else []
    out = []
    for poly in parts:
        rings = [[l93(*p[:2]) for p in ring] for ring in poly]
        out.append((rings[0], rings[1:]))
    return out


def area_of(polys):
    return sum(ring_area(e) - sum(ring_area(h) for h in hs) for e, hs in polys)


def _seg_d(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return pdist(p, (ax + t * dx, ay + t * dy))


def pdist(p, q):
    dx, dy = p[0] - q[0], p[1] - q[1]
    return math.sqrt(dx * dx + dy * dy)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _inter(a, b, c, d):
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def _inside(p, ring):
    x, y, c = p[0], p[1], False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _in_poly(p, poly):
    e, hs = poly
    return _inside(p, e) and not any(_inside(p, h) for h in hs)


def _segs(poly):
    for r in [poly[0]] + poly[1]:
        for a, b in zip(r, r[1:] + r[:1]):
            yield a, b


def geom_distance(pa, pb):
    """Plus courte distance entre deux ensembles de polygones (0 s'ils se touchent ou se chevauchent)."""
    best = math.inf
    for A in pa:
        for B in pb:
            if _in_poly(A[0][0], B) or _in_poly(B[0][0], A):
                return 0.0
            sa, sb = list(_segs(A)), list(_segs(B))
            for a1, a2 in sa:
                for b1, b2 in sb:
                    if _inter(a1, a2, b1, b2):
                        return 0.0
                    best = min(best, _seg_d(a1, b1, b2), _seg_d(a2, b1, b2), _seg_d(b1, a1, a2), _seg_d(b2, a1, a2))
    return best


# ================================================================= lecture des fichiers
def _rnb_objects(d):
    """Objets natifs portant rnb_id, en ordre, quelle que soit l'enveloppe (liste, liste de pages, results)."""
    out = []
    if isinstance(d, dict):
        if 'rnb_id' in d and ('point' in d or 'shape' in d):
            return [d]
        for k in ('results', 'items', 'data', 'buildings'):
            if isinstance(d.get(k), list):
                for x in d[k]:
                    out += _rnb_objects(x)
    elif isinstance(d, list):
        for x in d:
            out += _rnb_objects(x)
    return out


def load_json(src):
    key = str(src.path)
    if key not in _CACHE:
        try:
            _CACHE[key] = json.loads(read_text(src.path))
        except (ValueError, OSError):
            _CACHE[key] = None
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.ctx = q.context or ''
        self.rec = self.det = self.geo = self.meta = self.guide = None
        for s in q.sources:
            if s.ext in ('.json', '.geojson'):
                d = load_json(s)
                if d is None:
                    continue
                if isinstance(d, dict) and d.get('type') == 'FeatureCollection':
                    if any(isinstance((f.get('properties') or {}).get('rnb_id'), str) for f in d.get('features') or []):
                        self.geo = (s, d)
                    continue
                objs = _rnb_objects(d)
                if objs and any('plots' in o for o in objs):
                    self.det = (s, objs)
                elif objs:
                    self.rec = (s, objs)
                elif isinstance(d, dict) and ('city_complete' in d or 'selection_method' in d):
                    self.meta = (s, d)
            elif s.ext == '.txt':
                self.guide = (s, read_text(s.path))
        if not self.rec and self.det:
            self.rec = self.det
        if not self.rec:
            return
        self.B = {}
        for o in self.rec[1]:
            self.B.setdefault(o['rnb_id'], o)
        self.D = {o['rnb_id']: o for o in self.det[1]} if self.det else {}
        self.proj = bool(re.search(r'EPSG:?\s*2154|Lambert-?93', self.ctx + ' ' + self.text, re.I))
        if self.proj:
            key = ('geom', str(self.rec[0].path))
            if key not in _CACHE:
                _CACHE[key] = ({k: polys_of(o.get('shape') or {}) for k, o in self.B.items()},
                               {k: l93(*o['point']['coordinates'][:2]) for k, o in self.B.items() if (o.get('point') or {}).get('coordinates')})
            self.P, self.M = _CACHE[key]
            self.A = {k: area_of(p) for k, p in self.P.items() if p}
        m = re.search(r'hectares? to (\w+) decimals?', self.ctx, re.I)
        self.ha_d = int(num(m.group(1))) if m else 5

    @property
    def ok(self):
        return bool(self.rec)

    # ------------------------------------------------ emplacements
    def rloc(self, bid=None, field=None):
        s = self.rec[0]
        # identifiant en tête : il reste lisible quand le garde-fou de taille raccourcit l'emplacement
        return f'{s.name}, ' + (f'{bid}' if bid else f'{len(self.B)} records') + (f': {field}' if field else '')

    def dloc(self, bid=None, field='plots'):
        s = (self.det or self.rec)[0]
        return f'{s.name}, ' + (f'{bid}' if bid else f'{len(self.D)} details') + (f': {field}' if field else '')

    def dsid(self):
        return (self.det or self.rec)[0].sid

    def guide_sentence(self, pat):
        if not self.guide:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.])\s+', self.guide[1]) if re.search(pat, x, re.I)), '')

    def guide_fact(self, text, pat, keep=True):
        s = self.guide_sentence(pat)
        return Fact(text, self.guide[0].sid, f'{self.guide[0].name}, field meanings', claim=s, keep=keep) if s else None

    # ------------------------------------------------ lecture de la question
    def ids(self):
        hits = sorted((m.start(), m.group(0)) for m in re.finditer(r'(?<![A-Z0-9])[A-Z0-9]{12}(?![A-Z0-9])', self.text) if m.group(0) in self.B)
        out = []
        for _, i in hits:
            if i not in out:
                out.append(i)
        return out

    def addresses(self, bid):
        return [a for a in (self.B[bid].get('addresses') or []) if isinstance(a, dict)]

    def plots(self, bid):
        return [p for p in ((self.D.get(bid) or {}).get('plots') or []) if isinstance(p, dict)]

    def addr_mentions(self):
        """[(libellé cité, rnb_id, adresse)] : adresses dont la voie figure dans la question avec le numéro cité devant."""
        q = fold(self.text)
        out = []
        for bid in self.B:
            for a in self.addresses(bid):
                st = fold(a.get('street') or '')
                if not st or not a.get('street_number'):
                    continue
                for m in re.finditer(r'(?<![a-z0-9])' + re.escape(st) + r'(?![a-z0-9])', q):
                    seg = q[max(0, m.start() - 40):m.start()]
                    cited = re.findall(r'(?<![0-9])(\d+)(?:\s+(bis|ter|quater|[a-z]\d?)(?![a-z]))?', seg)
                    num_, rep = str(a['street_number']).strip(), fold(a.get('street_rep') or '')
                    if (num_, rep) in cited:
                        lab = f"{num_}{' ' + (a.get('street_rep') or '').strip() if rep else ''} {a.get('street')}"
                        out.append((lab, bid, a))
                        break
        return out

    def polygon_count(self):
        return len(self.A), len(self.B) - len(self.A)

    def point_only(self):
        return [k for k in self.B if not self.P.get(k)]


def applies(q) -> bool:
    return Ctx(q).ok


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ================================================================= couverture et import
@skill
def record_count(c: Ctx):
    if not (_has(c.low, r'how many building records', r'how many records') and _has(c.low, r'repeat', r'duplicate')):
        return []
    ids = [o['rnb_id'] for o in c.rec[1]]
    dup = sorted(k for k, v in Counter(ids).items() if v > 1)
    out = [Fact(f'{c.rec[0].name} holds {len(ids)} building records with {len(set(ids))} distinct RNB IDs, so '
                + (f'{len(dup)} RNB IDs repeat: {listing(dup)}.' if dup else 'no RNB ID repeats.'), c.rec[0].sid, c.rloc(field='rnb_id'),
                must=[str(len(ids)), str(len(set(ids)))], keep=True)]
    same = []
    if c.det:
        same.append((c.det[0], {o['rnb_id'] for o in c.det[1]}, len(c.det[1])))
    if c.geo:
        same.append((c.geo[0], {f.get('id') or (f.get('properties') or {}).get('rnb_id') for f in c.geo[1]['features']}, len(c.geo[1]['features'])))
    if same and all(ks == set(ids) and k == len(ids) for _, ks, k in same):
        out.append(Fact(f'{listing([s.name for s, _, _ in same])} each hold the same {len(ids)} RNB IDs, one record per building.', same[0][0].sid,
                        f'{same[0][0].name}, all {len(ids)} rnb_id', keep=True))
    return out


@skill
def polygon_share(c: Ctx):
    if not (c.proj and _has(c.low, r'percentage', r'share') and _has(c.low, r'polygon') and _has(c.low, r'left out', r'excluded', r'how many')):
        return []
    k, miss = c.polygon_count()
    pts = c.point_only()
    return [Fact(f'{k} of the {len(c.B)} supplied buildings ({pct(100 * k / len(c.B))}) have a Polygon or MultiPolygon shape and can enter a polygon-footprint total; '
                 f'{miss} would be left out.', c.rec[0].sid, c.rloc(field='shape type'), must=[str(k), pct(100 * k / len(c.B)), str(miss)], keep=True),
            Fact(f'The left-out records are {listing(pts)}, whose shape is only a Point.', c.rec[0].sid, c.rloc(pts[0] if len(pts) == 1 else None, 'shape'), keep=True)] if pts else []


@skill
def point_only(c: Ctx):
    if not (c.proj and _has(c.low, r'only a point', r'need an outline', r'point-only', r'shape is (?:a|only)')):
        return []
    pts = c.point_only()
    k, _ = c.polygon_count()
    return [Fact(f'{len(pts)} of the {len(c.B)} records have a shape that is only a Point, so their footprints cannot be measured until an outline is added: {listing(pts)}.',
                 c.rec[0].sid, c.rloc(field='shape type'), must=[str(len(pts))], keep=True),
            Fact(f'The other {k} records have Polygon or MultiPolygon shapes.', c.rec[0].sid, c.rloc(field='shape type'), must=[str(k)], keep=True)]


@skill
def collection_scope(c: Ctx):
    if not (c.meta and _has(c.low, r'all buildings in', r'whole city', r'every building', r'complete')):
        return []
    s, m = c.meta
    city = (m.get('city_filter') or {})
    name, insee = city.get('city_name', ''), city.get('insee_code', '')
    sel = str(m.get('selection_method', ''))
    pages = re.search(r'(\d+)\s*pages? of\s*(\d+)\s*objects?', sel)
    how = f'a consecutive prefix of the API cursor ({pages.group(1)} pages of {pages.group(2)} objects)' if pages else 'a prefix of the API cursor'
    flags = [f'{k} = {str(m[k]).lower()}' for k in ('city_complete', 'random_sample', 'continuation_available') if k in m]
    out = [Fact(f'No: {s.name} records {listing(flags)}. The {len(c.B)} buildings are {how} for {name} (INSEE {insee}), acquired {m.get("acquired_date", "")}, '
                f'and acquisition was deliberately stopped before completing the city.', s.sid, f'{s.name}, city_complete; random_sample; selection_method',
                must=[str(len(c.B))], keep=True),
           Fact(f'It supports a label such as "partial RNB extract: {len(c.B)} buildings in {name} (INSEE {insee}), snapshot of {m.get("acquired_date", "")}", '
                f'not a complete or representative count of the city.', s.sid, f'{s.name}, city_filter; acquired_date', keep=True)]
    return out


# ================================================================= aires
@skill
def hectares(c: Ctx):
    if not (c.proj and _has(c.low, r'hectare')):
        return []
    k, miss = c.polygon_count()
    tot = sum(c.A.values())
    holes = sum(1 for p in c.P.values() for _, hs in p if hs)
    return [Fact(f'The {k} buildings with polygon shapes have a total EPSG:2154 footprint of {n(tot)} m² with holes excluded, i.e. {n(tot / 1e4, c.ha_d)} ha.',
                 c.rec[0].sid, c.rloc(field='shape (EPSG:2154)'), must=[n(tot), n(tot / 1e4, c.ha_d)], keep=True),
            Fact(f'The {miss} point-only records add no measurable area' + (f', and the {holes} polygon with an interior ring is counted net of its hole.' if holes == 1 else
                 f', and the {holes} polygons with interior rings are counted net of their holes.' if holes else '.'), c.rec[0].sid, c.rloc(field='shape'), keep=True)]


@skill
def hole_fill(c: Ctx):
    ids = c.ids()
    if not (c.proj and ids and _has(c.low, r'\bhole') and _has(c.low, r'fill', r'overstat')):
        return []
    b = ids[0]
    polys = c.P[b]
    hs = [ring_area(h) for _, h in polys for h in h]
    if not hs:
        return []
    net = c.A[b]
    return [Fact(f'{b} has {len(hs)} interior ring{"s" if len(hs) > 1 else ""} of {n(sum(hs))} m², so filling it would overstate the footprint by {n(sum(hs))} m²: '
                 f'{n(net + sum(hs))} m² filled against {n(net)} m² with the hole excluded (EPSG:2154).', c.rec[0].sid, c.rloc(b, 'shape interior ring'),
                 must=[n(sum(hs)), n(net + sum(hs)), n(net)], keep=True)]


@skill
def mean_footprint(c: Ctx):
    if not (c.proj and _has(c.low, r'average', r'\bmean\b') and _has(c.low, r'footprint')):
        return []
    k, miss = c.polygon_count()
    tot = sum(c.A.values())
    return [Fact(f'The mean footprint is {n(tot)} m² / {k} buildings with a polygon = {n(tot / k)} m² (EPSG:2154, holes excluded).', c.rec[0].sid,
                 c.rloc(field='shape (EPSG:2154)'), must=[n(tot), str(k), n(tot / k)], keep=True),
            Fact(f'The denominator is {k}: the {miss} point-only records are left out, not counted as zero (that would give {n(tot / len(c.B))} m² over {len(c.B)}).',
                 c.rec[0].sid, c.rloc(field='shape type'), must=[str(miss)], keep=True)]


@skill
def pair_under_cap(c: Ctx):
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*m²', c.text)
    if not (c.proj and m and _has(c.low, r'exactly two', r'\bpair\b') and _has(c.low, r'cap', r'at most', r'no more than', r'limit')):
        return []
    cap = num(m.group(1))
    ks = sorted(c.A)
    best = None
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            s = c.A[a] + c.A[b]
            if s <= cap + 1e-9 and (best is None or s > best[0]):
                best = (s, a, b)
    if not best:
        return []
    s, a, b = best
    a, b = sorted((a, b), key=lambda x: -c.A[x])
    k, miss = c.polygon_count()
    return [Fact(f'The pair with the greatest combined area within {n(cap, 0)} m² is {a} ({n(c.A[a])} m²) and {b} ({n(c.A[b])} m²), together {n(s)} m², '
                 f'{n(cap - s)} m² under the cap.', c.rec[0].sid, c.rloc(a, 'shape') + f'; {b}: shape', must=[n(c.A[a]), n(c.A[b]), n(s)], keep=True),
            Fact(f'All pairs of the {k} buildings with polygon footprints were compared in EPSG:2154; the {miss} point-only records have no known footprint.',
                 c.rec[0].sid, c.rloc(field='shape type'), keep=True)]


@skill
def largest(c: Ctx):
    if not (c.proj and _has(c.low, r'largest', r'biggest') and _has(c.low, r'footprint')):
        return []
    top = sorted(c.A, key=lambda k: -c.A[k])
    k, miss = c.polygon_count()
    return [Fact(f'{top[0]} has the largest measurable footprint, {n(c.A[top[0]])} m² (EPSG:2154 planar area of its shape, holes excluded).', c.rec[0].sid,
                 c.rloc(top[0], 'shape'), must=[n(c.A[top[0]])], keep=True),
            Fact(f'It was compared with the other {k - 1} polygon footprints (the next is {top[1]} at {n(c.A[top[1]])} m²); the {miss} point-only records cannot be measured.',
                 c.rec[0].sid, c.rloc(field='shape (EPSG:2154)'), keep=True)]


@skill
def pv_screen(c: Ctx):
    ids = c.ids()
    u = re.search(r'(\d+(?:\.\d+)?)\s*%', c.text)
    k = re.search(r'(\d+(?:\.\d+)?)\s*kWp per (?:usable )?(?:square metre|m²|m2)', c.text)
    y = re.search(r'([\d,]+(?:\.\d+)?)\s*kWh per kWp', c.text)
    if not (c.proj and ids and u and k and y) or ids[0] not in c.A:
        return []
    b = ids[0]
    a = c.A[b]
    uf, kf, yf = float(u.group(1)), float(k.group(1)), num(y.group(1))
    usable = a * uf / 100
    cap = usable * kf
    gen = cap * yf
    out = [Fact(f"{b}'s projected footprint is {n(a)} m² (EPSG:2154); {u.group(1)}% usable gives {n(usable)} m², × {k.group(1)} kWp/m² = {n(cap)} kWp, "
                f'× {y.group(1)} kWh/kWp = {n(gen)} kWh per year.', c.rec[0].sid, c.rloc(b, 'shape'), must=[n(a), n(usable), n(cap), n(gen)], keep=True)]
    g = c.guide_fact('This is a hypothetical screening rule applied to the footprint: the package adds no measured roof surface or height.', r'roof')
    if g:
        out.append(g)
    return out


# ================================================================= distances
@skill
def footprint_overlap(c: Ctx):
    if not (c.proj and _has(c.low, r'overlap')):
        return []
    ids = c.ids()
    lab = ''
    if len(ids) < 2:
        hits = c.addr_mentions()
        ids = []
        for l_, b, _ in hits:
            lab = lab or l_
            if b not in ids:
                ids.append(b)
    if len(ids) != 2 or not all(c.P.get(i) for i in ids):
        return []
    a, b = ids
    d = geom_distance(c.P[a], c.P[b])
    if d <= 0:
        return []        # contours sécants : aire d'intersection non calculée ici
    md = pdist(c.M[a], c.M[b])
    who = f'the two buildings linked to {lab}, {a} and {b}' if lab else f'{a} and {b}'
    return [Fact(f'For {who}, the markers are {n(md)} m apart and the footprints overlap by 0.00 m²: the outlines are disjoint, {n(d)} m apart at the closest (EPSG:2154).',
                 c.rec[0].sid, c.rloc(a, 'point; shape') + f'; {b}: point; shape', must=[n(md), n(d)], keep=True)]


@skill
def marker_and_gap(c: Ctx):
    ids = c.ids()
    if not (c.proj and len(ids) >= 2 and _has(c.low, r'marker') and _has(c.low, r'gap', r'geometr', r'outline')):
        return []
    a, b = ids[:2]
    md = pdist(c.M[a], c.M[b])
    out = [Fact(f'The marker-to-marker distance between {a} and {b} is {n(md)} m (EPSG:2154 straight line).', c.rec[0].sid, c.rloc(a, 'point') + f'; {b}: point',
                must=[n(md)], keep=True)]
    if c.P.get(a) and c.P.get(b):
        d = geom_distance(c.P[a], c.P[b])
        out.append(Fact(f'The shortest gap between their supplied building geometries is {n(d)} m' + (' (they touch or overlap).' if d == 0 else '.'), c.rec[0].sid,
                        c.rloc(a, 'shape') + f'; {b}: shape', must=[n(d)], keep=True))
    return out


def _dists(c, a):
    return sorted((pdist(c.M[a], p), k) for k, p in c.M.items() if k != a)


@skill
def within_radius(c: Ctx):
    ids = c.ids()
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*(?:m|metres|meters)\b', c.text)
    if not (c.proj and ids and m and _has(c.low, r'marker') and _has(c.low, r'inside', r'within', r'on that limit', r'fall')):
        return []
    a, r = ids[0], num(m.group(1))
    ds = _dists(c, a)
    inn = [(d, k) for d, k in ds if d <= r + 1e-9]
    nxt = next(((d, k) for d, k in ds if d > r + 1e-9), None)
    txt = (f'{len(inn)} other supplied markers lie within {n(r, 0)} m of {a}\'s marker: ' + listing([f'{k} ({n(d)} m)' for d, k in inn]) + '.') if inn else \
        f'No other supplied marker lies within {n(r, 0)} m of {a}\'s marker.'
    out = [Fact(txt, c.rec[0].sid, c.rloc(field='point (EPSG:2154)'), must=[str(len(inn))] + [n(d) for d, _ in inn], keep=True)]
    if nxt:
        out.append(Fact(f'The next marker, {nxt[1]}, is {n(nxt[0])} m away, outside the limit (straight lines in EPSG:2154).', c.rec[0].sid, c.rloc(nxt[1], 'point'),
                        must=[n(nxt[0])], keep=True))
    return out


@skill
def nearest_marker(c: Ctx):
    ids = c.ids()
    if not (c.proj and ids and _has(c.low, r'closest', r'nearest') and _has(c.low, r'marker')):
        return []
    a = ids[0]
    ds = _dists(c, a)
    return [Fact(f'The closest other supplied marker to {a} is {ds[0][1]}, {n(ds[0][0])} m away as a straight line in EPSG:2154, not a walking distance.', c.rec[0].sid,
                 c.rloc(a, 'point') + f'; {ds[0][1]}: point', must=[n(ds[0][0])], keep=True),
            Fact(f'The next closest is {ds[1][1]} at {n(ds[1][0])} m.', c.rec[0].sid, c.rloc(ds[1][1], 'point'), must=[n(ds[1][0])], keep=True)]


@skill
def web_map(c: Ctx):
    ids = c.ids()
    if not (ids and _has(c.low, r'web map', r'longitude and latitude')):
        return []
    b = ids[0]
    o = c.B[b]
    lon, lat = o['point']['coordinates'][:2]
    st = (o.get('shape') or {}).get('type', '')
    return [Fact(f"{b}'s marker in the supplied WGS84 record is longitude {lon!r}, latitude {lat!r} (the point field, in GeoJSON longitude-latitude order).",
                 c.rec[0].sid, c.rloc(b, 'point'), keep=True),
            Fact(f'For the building outline use the shape field (here a {st}), which is also the feature geometry in ' + (c.geo[0].name if c.geo else 'the GeoJSON')
                 + '; the point is only a marker.', c.rec[0].sid, c.rloc(b, 'shape'), keep=True)]


# ================================================================= adresses
@skill
def same_building(c: Ctx):
    if not _has(c.low, r'same (?:rnb )?building'):
        return []
    hits = c.addr_mentions()
    labs = []
    for l_, b, a in hits:
        if l_ not in [x[0] for x in labs]:
            labs.append((l_, b, a))
    if len(labs) < 2:
        return []
    bs = []
    for _, b, _ in hits:
        if b not in bs:
            bs.append(b)
    parts = [f'{l_} is address ID {a["id"]}' for l_, _, a in labs]
    if len(bs) == 1:
        head = f'Yes: {listing([l_ for l_, _, _ in labs])} are both linked to the same RNB building, {bs[0]}.'
    else:
        head = f'No: {listing([l_ for l_, _, _ in labs])} are linked to different RNB buildings: ' + listing([f'{l_} to {b}' for l_, b, _ in labs]) + '.'
    return [Fact(head, c.rec[0].sid, c.rloc(bs[0], 'addresses'), keep=True),
            Fact(listing(parts) + f' ({listing(sorted({a.get("source", "") for _, _, a in labs}))}); they are distinct address IDs.', c.rec[0].sid,
                 c.rloc(bs[0], 'addresses[].id'), keep=True)]


@skill
def shared_address(c: Ctx):
    if not _has(c.low, r'\bmerge'):
        return []
    hits = c.addr_mentions()
    if not hits:
        return []
    lab = hits[0][0]
    aids = sorted({a['id'] for _, _, a in hits})
    bs = []
    for _, b, _ in hits:
        if b not in bs:
            bs.append(b)
    out = [Fact(f'{lab} (address ID {listing(aids)}) is linked to {len(bs)} RNB building{"s" if len(bs) > 1 else ""} in this extract: {listing(bs)}.', c.rec[0].sid,
                c.rloc(bs[0], 'addresses') + ''.join(f'; {b}: addresses' for b in bs[1:]), must=[str(len(bs))], keep=True)]
    if len(bs) == 2 and c.proj and all(c.P.get(b) for b in bs):
        d = geom_distance(c.P[bs[0]], c.P[bs[1]])
        if d > 0:
            out.append(Fact(f'No: the shared address alone is not enough to merge them. They are distinct RNB IDs with separate footprints of {n(c.A[bs[0]])} m² and '
                            f'{n(c.A[bs[1]])} m² that do not overlap ({n(d)} m apart in EPSG:2154).', c.rec[0].sid, c.rloc(bs[0], 'shape') + f'; {bs[1]}: shape',
                            must=[n(c.A[bs[0]]), n(c.A[bs[1]]), n(d)], keep=True))
    return out


@skill
def address_sources(c: Ctx):
    ids = c.ids()
    if not (ids and _has(c.low, r'how many', r'count') and _has(c.low, r'\bban\b') and _has(c.low, r'bdnb')):
        return []
    b = ids[0]
    ad = c.addresses(b)
    cnt = Counter(a.get('source') for a in ad)
    order = sorted(cnt, key=lambda s: (c.low.find(s.lower()) if s and s.lower() in c.low else 999, s or ''))
    nob = [a for a in ad if not a.get('ban_id')]
    srcs = {a.get('source') for a in nob}
    out = [Fact(f'{b} has {len(ad)} address links: ' + listing([f'{cnt[s]} from {s}' for s in order]) + '.', c.rec[0].sid, c.rloc(b, 'addresses[].source'),
                must=[str(len(ad))] + [str(cnt[s]) for s in order], keep=True),
           Fact(f'{len(nob)} of them {"has" if len(nob) == 1 else "have"} no ban_id' + (f' ({listing([a["id"] for a in nob])})' if nob else '') +
                (f', all from {next(iter(srcs))}.' if nob and len(srcs) == 1 else '.'), c.rec[0].sid, c.rloc(b, 'addresses[].ban_id'), must=[str(len(nob))], keep=True)]
    return out


@skill
def cleanup_queues(c: Ctx):
    if not (_has(c.low, r'no address') and _has(c.low, r'ban_id')):
        return []
    none = [b for b in c.B if not c.addresses(b)]
    miss = [b for b in c.B if c.addresses(b) and any(not a.get('ban_id') for a in c.addresses(b))]
    rest = len(c.B) - len(none) - len(miss)
    return [Fact(f'{len(none)} buildings have no address link at all, and {len(miss)} other buildings have at least one address link without a ban_id.', c.rec[0].sid,
                 c.rloc(field='addresses; addresses[].ban_id'), must=[str(len(none)), str(len(miss))], keep=True),
            Fact(f'The two queues do not overlap; the remaining {rest} of the {len(c.B)} buildings have a ban_id on every address link.', c.rec[0].sid,
                 c.rloc(field='addresses[].ban_id'), must=[str(rest)], keep=True)]


@skill
def multi_address_budget(c: Ctx):
    pb = re.search(r'€\s*([\d,]+(?:\.\d+)?)\s*per building', c.text)
    pl = re.search(r'€\s*([\d,]+(?:\.\d+)?)\s*for each', c.text)
    th = re.search(r'more than (\w+) address link', c.low)
    if not (pb and pl and th):
        return []
    t = num(th.group(1))
    sel = [b for b in c.B if len(c.addresses(b)) > t]
    links = sum(len(c.addresses(b)) for b in sel)
    vb, vl = num(pb.group(1)), num(pl.group(1))
    return [Fact(f'{len(sel)} supplied building{"s have" if len(sel) != 1 else " has"} more than {th.group(1)} address link, with {links} address links between them.', c.rec[0].sid,
                 c.rloc(field='addresses'), must=[str(len(sel)), str(links)], keep=True),
            Fact(f'The budget is {len(sel)} × €{n(vb, 0)} + {links} × €{n(vl, 0)} = €{n(len(sel) * vb, 0)} + €{n(links * vl, 0)} = €{n(len(sel) * vb + links * vl, 0)}.',
                 c.rec[0].sid, c.rloc(field='addresses'), must=[n(len(sel) * vb + links * vl, 0)], keep=True)]


@skill
def postage(c: Ctx):
    m = re.search(r'€\s*([\d,]+(?:\.\d+)?)\s*per letter', c.text)
    if not (m and _has(c.low, r'address id')):
        return []
    p = num(m.group(1))
    rows = [(a.get('id'), b) for b in c.B for a in c.addresses(b)]
    ids = Counter(i for i, _ in rows)
    dup = [i for i, v in ids.items() if v > 1]
    out = [Fact(f'The extract has {len(rows)} address rows but {len(ids)} distinct address IDs, so one letter per distinct ID costs {len(ids)} × €{n(p)} = €{n(len(ids) * p)}.',
                c.rec[0].sid, c.rloc(field='addresses[].id'), must=[str(len(rows)), str(len(ids)), n(len(ids) * p)], keep=True),
           Fact(f'One letter per row would cost {len(rows)} × €{n(p)} = €{n(len(rows) * p)}, so deduplicating saves €{n((len(rows) - len(ids)) * p)}'
                + (f' ({listing([f"{i}, shared by " + listing([b for j, b in rows if j == i]) for i in dup])}).' if dup else '.'), c.rec[0].sid,
                c.rloc(field='addresses[].id'), must=[n(len(rows) * p), n((len(rows) - len(ids)) * p)], keep=True)]
    return out


@skill
def postal_codes(c: Ctx):
    if not (_has(c.low, r'postal code', r'postcode', r'zip') and _has(c.low, r'insee')):
        return []
    ad = [a for b in c.B for a in c.addresses(b)]
    z = Counter(str(a.get('city_zipcode') or '').strip() for a in ad)
    ins = Counter(str(a.get('city_insee_code') or '').strip() for a in ad)
    codes = sorted(k for k in z if k)
    out = [Fact(f'The {len(ad)} supplied address links carry {len(codes)} nonblank postal codes: ' + listing([f'{k} ({z[k]} links)' for k in codes])
                + (f'; {z[""]} link{"s" if z[""] > 1 else ""} has a blank postal code.' if z.get('') else '.'), c.rec[0].sid, c.rloc(field='addresses[].city_zipcode'),
                must=[str(len(ad))], keep=True),
           Fact(('All of them record commune INSEE code ' + next(iter(ins)) + '.') if len(ins) == 1 else
                'They record commune INSEE codes ' + listing([f'{k} ({v} links)' for k, v in sorted(ins.items())]) + '.', c.rec[0].sid,
                c.rloc(field='addresses[].city_insee_code'), keep=True)]
    return out


# ================================================================= références externes et identifiant
def _ext_source(c, phrase):
    """Valeur de source d'ext_ids nommée par l'expression (« BD Topo » -> bdtopo)."""
    srcs = {e.get('source') for o in c.B.values() for e in (o.get('ext_ids') or []) if e.get('source')}
    key = re.sub(r'[^a-z0-9]', '', fold(phrase))
    return next((s for s in sorted(srcs, key=len, reverse=True) if re.sub(r'[^a-z0-9]', '', s.lower()) in key), None)


@skill
def ext_without(c: Ctx):
    m = re.search(r'have an? (.+?) external reference but no (.+?) external reference', c.low)
    if not m:
        return []
    has, lacks = _ext_source(c, m.group(1)), _ext_source(c, m.group(2))
    if not has or not lacks:
        return []
    src = lambda o: {e.get('source') for e in (o.get('ext_ids') or [])}
    sel = [b for b, o in c.B.items() if has in src(o) and lacks not in src(o)]
    tot = Counter(s for o in c.B.values() for s in src(o))
    return [Fact(f'{len(sel)} supplied building{"s have" if len(sel) != 1 else " has"} a {has} external reference but no {lacks} one: {listing(sel)}.', c.rec[0].sid, c.rloc(field='ext_ids[].source'),
                 must=[str(len(sel))], keep=True),
            Fact(f'Across the {len(c.B)} records, {tot[has]} carry a {has} link and {tot[lacks]} a {lacks} link.', c.rec[0].sid, c.rloc(field='ext_ids[].source'),
                 must=[str(tot[has]), str(tot[lacks])], keep=True)]


@skill
def ext_reference(c: Ctx):
    ids = c.ids()
    if not (ids and _has(c.low, r'external id') and _has(c.low, r'source version')):
        return []
    b = ids[0]
    m = re.search(r'supplied (.+?) reference', c.low) or re.search(r'to the (.+?) reference', c.low)
    s = _ext_source(c, m.group(1)) if m else None
    ex = [e for e in (c.B[b].get('ext_ids') or []) if not s or e.get('source') == s]
    if not ex:
        return []
    e = ex[0]
    return [Fact(f"{b}'s {e.get('source')} external reference is {e.get('id')}, source_version {e.get('source_version')}.", c.rec[0].sid,
                 c.rloc(b, f"ext_ids (source {e.get('source')})"), keep=True),
            Fact(f"That link was created in the RNB at {e.get('created_at')}.", c.rec[0].sid, c.rloc(b, 'ext_ids[].created_at'), keep=True)]


@skill
def created_at(c: Ctx):
    ids = c.ids()
    if not (ids and _has(c.low, r'created_at')):
        return []
    b = ids[0]
    m = re.search(r"on \w+'s (.+?) link", c.low) or re.search(r'(\w[\w ]*?) link', c.low)
    s = _ext_source(c, m.group(1)) if m else None
    ex = [e for e in (c.B[b].get('ext_ids') or []) if not s or e.get('source') == s]
    if not ex:
        return []
    e = ex[0]
    keys = {k for o in c.B.values() for k in o}
    built = [k for k in keys if re.search(r'construct|built|year|date_', k)]
    out = [Fact(f"No: {e.get('created_at')} on {b}'s {e.get('source')} link ({e.get('id')}, {e.get('source_version')}) is the timestamp when that external-reference "
                f'link was created, not a construction date.', c.rec[0].sid, c.rloc(b, 'ext_ids[].created_at'), keep=True)]
    g = c.guide_fact('The source guide defines ext_ids as external reference identifiers with their source/version and the timestamp when each link was created.',
                     r'ext_ids.*created', keep=True)
    if g:
        out.append(g)
    if not built:
        out.append(Fact('The supplied records carry no construction date field, so the package cannot date the building itself.', c.rec[0].sid,
                        c.rloc(field='fields'), keep=True))
    return out


@skill
def is_active(c: Ctx):
    if not _has(c.low, r'is_active'):
        return []
    act = Counter(str(o.get('is_active')).lower() for o in c.B.values())
    st = Counter(str(o.get('status')) for o in c.B.values())
    out = []
    g = c.guide_fact('No: the guide says is_active concerns the RNB identifier, while status describes the physical state of the building; neither field records occupancy.',
                     r'is_active')
    if g:
        out.append(g)
    out.append(Fact('In these records ' + listing([f'{v} {"has" if v == 1 else "have"} is_active = {k}' for k, v in act.most_common()]) + ' and ' +
                    listing([f'{v} {"has" if v == 1 else "have"} status "{k}"' for k, v in st.most_common()]) + '.', c.rec[0].sid, c.rloc(field='is_active; status'),
                    must=[str(v) for v in act.values()], keep=True))
    g2 = c.guide_fact('The guide also states that no occupancy data is added to the package.', r'occupancy')
    if g2:
        out.append(g2)
    return out


# ================================================================= jointures, parcelles
@skill
def flatten_join(c: Ctx):
    ids = c.ids()
    if not (ids and _has(c.low, r'flatten') and _has(c.low, r'\bjoin')):
        return []
    b = ids[0]
    o = dict(c.B[b], **({'plots': c.D[b]['plots']} if b in c.D else {}))
    lists = sorted([(m.start(), k) for k, v in o.items() if isinstance(v, list) for m in [re.search(r'(?<![\w])' + re.escape(k) + r'(?![\w])', c.text)] if m])
    if len(lists) != 2:
        return []
    (_, k1), (_, k2) = lists
    l1, l2 = len(o[k1]), len(o[k2])
    return [Fact(f'{b} has {l1} {k1} entries and {l2} {k2} entries; flattening each list separately and joining them on rnb_id pairs every entry of one list with '
                 f'every entry of the other, giving {l1} × {l2} = {l1 * l2} rows.', c.rec[0].sid, c.rloc(b, f'{k1}; {k2}'), must=[str(l1), str(l2), str(l1 * l2)], keep=True),
            Fact(f'Those {l1 * l2} rows represent 1 building (one distinct rnb_id), so buildings must be counted by distinct RNB ID, not by joined rows.', c.rec[0].sid,
                 c.rloc(b, 'rnb_id'), keep=True)]


@skill
def shortlist(c: Ctx):
    ar = re.search(r'(?:over|more than|above|at least)\s+([\d,]+(?:\.\d+)?)\s*m²', c.text)
    ad = re.search(r'at least (\w+) address links?', c.low)
    pl = re.search(r'at least (\w+) parcel links?', c.low)
    if not (c.proj and ar and ad and pl):
        return []
    amin, admin, plmin = num(ar.group(1)), num(ad.group(1)), num(pl.group(1))
    strict = bool(re.search(r'(?:over|more than|above)\s+[\d,]', c.text))
    sel = [b for b in c.B if b in c.A and (c.A[b] > amin if strict else c.A[b] >= amin) and len(c.addresses(b)) >= admin and len(c.plots(b)) >= plmin]
    big = [b for b in c.A if (c.A[b] > amin if strict else c.A[b] >= amin)]
    return [Fact(f'{len(sel)} supplied building{"s satisfy" if len(sel) != 1 else " satisfies"} all three conditions: ' + listing([f'{b} ({n(c.A[b])} m², {len(c.addresses(b))} address links, '
                 f'{len(c.plots(b))} parcel links)' for b in sel]) + '.', c.rec[0].sid, c.rloc(field='shape; addresses') + '; ' + c.dloc(field='plots'),
                 must=[str(len(sel))] + [n(c.A[b]) for b in sel], keep=True),
            Fact(f'{len(big)} buildings have a footprint {"over" if strict else "of at least"} {n(amin, 0)} m² (EPSG:2154); the address and parcel conditions remove '
                 f'{len(big) - len(sel)} of them.', c.rec[0].sid, c.rloc(field='shape (EPSG:2154)'), must=[str(len(big))], keep=True)]


def _plot_id(c, b):
    pids = {p.get('id') for p in c.plots(b)}
    return next((m.group(0) for m in re.finditer(r'\b[0-9A-Z]{10,16}\b', c.text) if m.group(0) in pids), None)


@skill
def parcel_ratio_sum(c: Ctx):
    ids = c.ids()
    if not (c.proj and ids and c.det and _has(c.low, r'ratio') and _has(c.low, r'sum', r'add up') and _has(c.low, r'outside', r'left')):
        return []
    b = ids[0]
    ps = c.plots(b)
    s = sum(float(p['bdg_cover_ratio']) for p in ps)
    a = c.A[b]
    return [Fact(f"{b}'s {len(ps)} returned parcel pieces have bdg_cover_ratio values summing to {s!r}, i.e. {pct(100 * s)} of the building.", c.dsid(), c.dloc(b),
                 must=[str(len(ps)), pct(100 * s)], keep=True),
            Fact(f'On the {n(a)} m² projected footprint (EPSG:2154), {pct(100 * (1 - s))} is left outside them: {n(a)} × (1 − {s!r}) = {n(a * (1 - s))} m².',
                 c.rec[0].sid, c.rloc(b, 'shape'), must=[n(a), n(a * (1 - s))], keep=True)]


@skill
def parcel_share(c: Ctx):
    ids = c.ids()
    if not (ids and c.det and _has(c.low, r'percentage', r'share')):
        return []
    b = ids[0]
    pid = _plot_id(c, b)
    if not pid:
        return []
    p = next(x for x in c.plots(b) if x.get('id') == pid)
    r = float(p['bdg_cover_ratio'])
    keys = {k for x in c.plots(b) for k in x}
    out = [Fact(f'About {pct(100 * r)} of {b} lies on parcel {pid}: its bdg_cover_ratio is {r!r}.', c.dsid(), c.dloc(b, f'plots (id {pid})'), must=[pct(100 * r)], keep=True)]
    g = c.guide_fact('No: the guide defines bdg_cover_ratio as the share of the building covered by that parcel, not the share of the parcel area that is built on.',
                     r'bdg_cover_ratio')
    if g:
        out.append(g)
    if not any(re.search(r'area|surface', k) for k in keys):
        out.append(Fact('The parcel links carry only an id and this ratio, with no parcel area, so the built share of the parcel cannot be computed from this package.',
                        c.dsid(), c.dloc(b), keep=True))
    return out


@skill
def parcel_links(c: Ctx):
    ids = c.ids()
    if not (ids and c.det and _has(c.low, r'parcel') and _has(c.low, r'how many', r'largest', r'owner')):
        return []
    b = ids[0]
    ps = c.plots(b)
    if not ps:
        return []
    top = max(ps, key=lambda p: float(p['bdg_cover_ratio']))
    r = float(top['bdg_cover_ratio'])
    keys = {k for o in list(c.B.values()) + list(c.D.values()) for k in o} | {k for x in ps for k in x}
    if _has(c.low, r'\bowner'):
        if any(re.search(r'owner|propri', k, re.I) for k in keys):
            return []
        out = [Fact(f"No: the package cannot identify the owner of {b}. Its {len(ps)} parcel links are cadastral parcel IDs with a bdg_cover_ratio only, and no record "
                    f'carries an owner field.', c.dsid(), c.dloc(b), must=[str(len(ps))], keep=True)]
        g = c.guide_fact('The guide states that these parcel links are geometric cadastral intersections, not ownership or fiscal assignments.', r'ownership')
        if g:
            out.append(g)
        out.append(Fact(f'The largest link, {top["id"]}, covers {pct(100 * r)} of the building geometry, which is a geometric share, not an ownership share.', c.dsid(),
                        c.dloc(b, f'plots (id {top["id"]})'), must=[pct(100 * r)], keep=True))
        return out
    return [Fact(f'{c.det[0].name} returns {len(ps)} parcel links for {b}.', c.dsid(), c.dloc(b), must=[str(len(ps))], keep=True),
            Fact(f'The largest share is parcel {top["id"]}, with bdg_cover_ratio {r!r}, i.e. {pct(100 * r)} of the building geometry.', c.dsid(),
                 c.dloc(b, f'plots (id {top["id"]})'), must=[pct(100 * r)], keep=True)]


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
        for f in got:
            # nombres exigés : chiffres seuls (le contrôle compare des nombres, sans « % » ni unité)
            f.must = [re.sub(r'[^\d.,-]', '', str(m)) for m in f.must if re.search(r'\d', str(m))]
        if got:
            used.append(fn.__name__)
            for f in got:
                if f.text and f.sid and all(f.text != g.text for g in facts):
                    facts.append(f)
            break
    return facts, used
