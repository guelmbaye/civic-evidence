"""Famille « grilles de surface et de terrain (DSM/DTM) d'une tuile LiDAR, zones d'étude et en-tête du nuage de points »
(itération 22).

Reconnue à la STRUCTURE :
- deux GeoTIFF flottants à une bande sur la même grille (même géotransformation, même taille), lus en entier
  (LZW, DEFLATE ou sans compression ; bibliothèque `rastdoc`) ; la grille de surface est celle qui dépasse l'autre
  dans la majorité des paires valides ; nodata (tag 42113) et NaN exclus ; différence calculée en float64 ;
- une note d'analyse (.md) qui fixe la plage admissible « a <= DSM-DTM <= b » ;
- facultatifs : contours d'étude GeoJSON dans le même EPSG que la grille (membre crs), fichier de coûts (identifiant,
  nom, coût), en-tête LAS/LAZ (`fam_lidar.Las`, les points compressés ne sont pas décodés), fiche catalogue CKAN.
Sélection des pixels par leur centre, bord compris, intérieur des trous exclu, en arithmétique exacte (fractions) ;
aire du support = nombre de pixels valides x largeur x hauteur du pixel. Percentiles par interpolation linéaire
(méthode « linear » de NumPy). Seuils inclusifs. Bibliothèque standard seule.
"""
from __future__ import annotations

import array
import csv
import io
import json
import math
import re
import struct
import sys
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction as Fr

import lazdoc
import rastdoc
from core import Fact, read_text
from fam_lidar import Las

NAME = 'dsm'
_CACHE: dict = {}
MAX_GRID = 40_000_000            # pixels par grille (au-delà, la question garde la baseline)


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').replace('≥', '>=').split())


def q(x, d=2) -> str:
    v = x if isinstance(x, Decimal) else (Decimal(x.numerator) / Decimal(x.denominator) if isinstance(x, Fr) else Decimal(repr(float(x))))
    return f'{v.quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def exact(x: Fr) -> str:
    """Valeur exacte d'une aire (dénominateur puissance de 2 ou 5) : toutes les décimales utiles."""
    v = Decimal(x.numerator) / Decimal(x.denominator)
    s = f'{v:,f}'
    return s.rstrip('0').rstrip('.') if '.' in s else s


def th(k) -> str:
    return f'{int(k):,}'


# ---------------------------------------------------------------- grilles
class Pair:
    """Deux grilles flottantes alignées, lues en entier ; S = surface, T = terrain."""

    def __init__(self, sa, ta, sb, tb):
        if ta.gt != tb.gt or (ta.width, ta.height) != (tb.width, tb.height) or ta.width * ta.height > MAX_GRID:
            raise ValueError('grilles non alignées')
        self.W, self.H, self.gt = ta.width, ta.height, ta.gt
        if self.gt[2] or self.gt[4]:
            raise ValueError('grille tournée')
        A, B = self._read(ta), self._read(tb)
        na, nb = ta.nodata_f, tb.nodata_f
        va = vb = both = a_gt = b_gt = 0
        for x, y in zip(A, B):
            pa = x == x and x != na
            pb = y == y and y != nb
            va += pa
            vb += pb
            if pa and pb:
                both += 1
                if x > y:
                    a_gt += 1
                elif y > x:
                    b_gt += 1
        if a_gt == b_gt:
            raise ValueError('surface indéterminée')
        if a_gt > b_gt:
            self.S, self.T, self.s, self.t, self.ns, self.nt, self.vs, self.vt = A, B, sa, sb, na, nb, va, vb
        else:
            self.S, self.T, self.s, self.t, self.ns, self.nt, self.vs, self.vt = B, A, sb, sa, nb, na, vb, va
        self.ts, self.tt = (ta, tb) if a_gt > b_gt else (tb, ta)
        self.both = both
        # paires où la surface est sous le terrain (DSM-DTM < 0) et paires égales
        self.neg, self.zero = min(a_gt, b_gt), both - a_gt - b_gt
        self.px = Fr(abs(self.gt[1])) * Fr(abs(self.gt[5]))

    @staticmethod
    def _read(t):
        W, H = t.width, t.height
        full = array.array(t.code, bytes(W * H * t.bpp))
        across = -(-W // t.tw)
        down = -(-H // t.th)
        swap = (t.bo == '>') != (sys.byteorder == 'big')
        for br in range(down):
            for bc in range(across):
                blk = array.array(t.code)
                raw = t._block(br * across + bc)
                blk.frombytes(raw[:len(raw) - len(raw) % t.bpp])
                if swap:
                    blk.byteswap()
                w = min(t.tw, W - bc * t.tw)
                rows = min(t.th, H - br * t.th)
                for r in range(rows):
                    o = (br * t.th + r) * W + bc * t.tw
                    full[o:o + w] = blk[r * t.tw:r * t.tw + w]
        return full

    def diffs(self, spans):
        """Différences valides (float64) des pixels sélectionnés, avec leur index ; nombre de pixels sélectionnés."""
        S, T, ns, nt, W = self.S, self.T, self.ns, self.nt, self.W
        out, idx, nsel = array.array('d'), array.array('q'), 0
        for r, cols in spans.items():
            for c0, c1 in cols:
                nsel += c1 - c0 + 1
                base = r * W
                for k in range(base + c0, base + c1 + 1):
                    x, y = S[k], T[k]
                    if x == x and y == y and x != ns and y != nt:
                        out.append(x - y)
                        idx.append(k)
        return out, idx, nsel


def percentile(sorted_v, p):
    """Méthode « linear » de NumPy (indice virtuel (n-1)q, interpolation a + (b-a)t, ou b - (b-a)(1-t) si t >= 0,5)."""
    n = len(sorted_v)
    vi = (p / 100) * (n - 1)
    lo = math.floor(vi)
    hi = min(lo + 1, n - 1)
    t = vi - lo
    a, b = sorted_v[lo], sorted_v[hi]
    d = b - a
    return b - d * (1 - t) if t >= 0.5 else a + d * t


# ---------------------------------------------------------------- sélection exacte par le centre des pixels
def _ring_line(pts, y):
    xs, bnd = [], []
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if y1 == y2:
            if y1 == y:
                bnd.append((min(x1, x2), max(x1, x2)))
            continue
        lo, hi = (y1, y2) if y1 < y2 else (y2, y1)
        if lo <= y <= hi:
            x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            bnd.append((x, x))
            if y < hi:
                xs.append(x)
    xs.sort()
    return [(xs[k], xs[k + 1]) for k in range(0, len(xs) - 1, 2)], bnd


def _merge(iv):
    out = []
    for a, b in sorted(i for i in iv if i[0] <= i[1]):
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _minus(A, B):
    out = []
    for a, b in A:
        cur = a
        for c, d in B:
            if d < cur or c > b:
                continue
            if c > cur:
                out.append((cur, c - 1))
            cur = max(cur, d + 1)
            if cur > b:
                break
        if cur <= b:
            out.append((cur, b))
    return out


def _rings(geom):
    t, co = geom.get('type'), geom.get('coordinates')
    polys = [co] if t == 'Polygon' else co if t == 'MultiPolygon' else []
    out = []
    for poly in polys:
        rs = []
        for ring in poly:
            pts = [(Fr(float(p[0])), Fr(float(p[1]))) for p in ring]
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts = pts[:-1]
            rs.append(pts)
        if rs:
            out.append(rs)
    return out


def _rings_f(geom):
    """Anneaux en flottants (sans répétition du premier sommet) ; un seul polygone par entité."""
    co = geom.get('coordinates') if geom.get('type') == 'Polygon' else None
    if not co:
        return []
    out = []
    for ring in co:
        pts = [(float(p[0]), float(p[1])) for p in ring]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        out.append(pts)
    return out


def ring_area(pts) -> Fr:
    return abs(sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))) / 2


def select(polys, gt, W, H, holes=True):
    """{ligne: [(col_début, col_fin incluse)]} des pixels dont le centre est dans le polygone fermé, hors intérieur des trous."""
    X0, DX, Y0, DY = Fr(gt[0]), Fr(gt[1]), Fr(gt[3]), Fr(gt[5])
    half = Fr(1, 2)

    def closed(a, b):
        return (math.ceil((a - X0) / DX - half), math.floor((b - X0) / DX - half))

    def opened(a, b):
        return (math.floor((a - X0) / DX - half) + 1, math.ceil((b - X0) / DX - half) - 1)

    ys = [p[1] for rs in polys for p in rs[0]]
    r_a = math.floor((max(ys) - Y0) / DY - half) - 1
    r_b = math.ceil((min(ys) - Y0) / DY - half) + 1
    out = {}
    for r in range(max(0, r_a), min(H - 1, r_b) + 1):
        y = Y0 + (r + half) * DY
        row = []
        for rs in polys:
            ivs, bnd = _ring_line(rs[0], y)
            ext = _merge([closed(a, b) for a, b in ivs + bnd])
            if not ext:
                continue
            if holes:
                cut = []
                for h in rs[1:]:
                    hiv, hb = _ring_line(h, y)
                    cut += _minus(_merge([opened(a, b) for a, b in hiv]), _merge([closed(a, b) for a, b in hb]))
                ext = _minus(ext, _merge(cut))
            row += ext
        row = [(max(0, a), min(W - 1, b)) for a, b in _merge(row) if b >= 0 and a <= W - 1]
        if row:
            out[r] = row
    return out


# ---------------------------------------------------------------- contexte
class Ctx:
    def __init__(self, q_):
        self.q = q_
        self.text = q_.text
        self.low = low(q_.text)
        self.ctx = q_.context or ''
        self.pair = self.analysis = self.areas = self.costs = self.las = self.cat = self.lz = None
        self.ok = self.zone_grid = self.zone_pts = False
        self.pt_epsg = self.grid_epsg = ''
        flt = []
        for s in q_.sources:
            if s.ext in ('.tif', '.tiff'):
                key = ('tif', str(s.path))
                if key not in _CACHE:
                    try:
                        t = rastdoc.Tiff(s.path)
                        _CACHE[key] = t if t.sfmt == 3 and t.spp == 1 else None
                    except (ValueError, OSError, KeyError, IndexError, struct.error):
                        _CACHE[key] = None
                if _CACHE[key]:
                    flt.append((s, _CACHE[key]))
            elif s.ext == '.md' and s.path.stat().st_size < 100_000:
                txt = read_text(s.path)
                m = re.search(r'(-?\d+(?:\.\d+)?)\s*<=\s*DSM\s*-\s*DTM\s*<=\s*(\d+(?:\.\d+)?)\s*(?:m\b|metres|meters)', txt)
                if m:
                    self.analysis = (s, txt, float(m.group(1)), float(m.group(2)))
        if not self.analysis:
            return
        if len(flt) == 2:
            key = ('pair',) + tuple(sorted(str(s.path) for s, _ in flt))
            if key not in _CACHE:
                try:
                    _CACHE[key] = Pair(flt[0][0], flt[0][1], flt[1][0], flt[1][1])
                except (ValueError, OSError, KeyError, IndexError, struct.error, MemoryError):
                    _CACHE[key] = None
            self.pair = _CACHE[key]
        self.grid_epsg = self._epsg(self.pair.ts) if self.pair else ''
        # EPSG attribué aux XY des points par la note d'analyse (en-tête LAZ sans CRS) ; itération 23
        m = re.search(r'point XY to EPSG:?\s*(\d{4,5})', self.analysis[1])
        self.pt_epsg = m.group(1) if m else ''
        for s in q_.sources:
            if s.ext in ('.geojson', '.json') and s.path.stat().st_size < 5_000_000:
                try:
                    d = json.loads(read_text(s.path))
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get('type') == 'FeatureCollection':
                    crs = json.dumps(d.get('crs') or {})
                    m = re.search(r'EPSG:+(\d+)', crs)
                    if m and m.group(1) in (self.grid_epsg, self.pt_epsg):
                        feats = [f for f in d.get('features') or [] if (f.get('properties') or {}).get('name') and _rings(f.get('geometry') or {})]
                        if feats:
                            self.areas = (s, feats, m.group(1))
                elif isinstance(d, dict) and isinstance(d.get('result'), dict) and 'notes' in d['result']:
                    self.cat = (s, d['result'])
            elif s.ext in ('.las', '.laz'):
                k2 = ('las', str(s.path))
                if k2 not in _CACHE:
                    try:
                        _CACHE[k2] = Las(s)
                        with open(s.path, 'rb') as fh:
                            h = fh.read(94)
                        _CACHE[k2].created = struct.unpack('<HH', h[90:94])
                    except (ValueError, OSError, struct.error):
                        _CACHE[k2] = None
                self.las = _CACHE[k2]
                k3 = ('laz', str(s.path))
                if k3 not in _CACHE:
                    try:
                        z = lazdoc.Laz(s.path)
                        _CACHE[k3] = z if z.supported() else None
                    except (ValueError, OSError, struct.error):
                        _CACHE[k3] = None
                if _CACHE[k3]:
                    self.lz = (s, _CACHE[k3])
            elif s.ext == '.csv' and s.path.stat().st_size < 100_000:
                rows = list(csv.DictReader(io.StringIO(read_text(s.path))))
                if rows:
                    cost = next((k for k in rows[0] if 'cost' in k.lower()), None)
                    name = next((k for k in rows[0] if 'name' in k.lower()), None)
                    fid = next((k for k in rows[0] if k.lower() in ('feature_id', 'id', 'uuid')), None)
                    if cost and name:
                        self.costs = (s, {r[name].strip(): (Decimal(r[cost]), r.get(fid, '') if fid else '', i + 2) for i, r in enumerate(rows)}, cost)
        self.zone_grid = bool(self.pair and self.areas and self.areas[2] == self.grid_epsg)
        self.zone_pts = bool(self.lz and self.areas and self.areas[2] == self.pt_epsg)
        self.ok = bool(self.pair or self.lz)

    @staticmethod
    def _epsg(t):
        gk = t.tags.get(34735)
        if not gk:
            return ''
        for i in range(4, len(gk) - 3, 4):
            if gk[i] in (3072, 2048) and gk[i + 1] == 0:
                return str(gk[i + 3])
        return ''

    # ------------------------------------------------------------ zones
    def names(self, kind='grid'):
        """Zones citées dans la question, dans l'ordre d'apparition (nom sans le mot « study »), utilisables sur la grille
        (kind='grid') ou sur les points (kind='pts')."""
        if not (self.zone_grid if kind == 'grid' else self.zone_pts):
            return []
        hits = []
        t = re.sub(r'[-‐–]', ' ', self.low)
        for f in self.areas[1]:
            nm = f['properties']['name']
            short = re.sub(r'\s+study$', '', nm.strip(), flags=re.I)
            pat = re.sub(r'[-‐–]', ' ', short.lower())
            m = re.search(r'\b' + re.escape(pat) + r'\b', t)
            if m:
                hits.append((m.start(), nm))
        return [n for _, n in sorted(hits)]

    def feat(self, name):
        return next(f for f in self.areas[1] if f['properties']['name'] == name)

    def stats(self, name, holes=True):
        key = ('stats', str(self.areas[0].path), name, holes, id(self.pair))
        if key not in _CACHE:
            f = self.feat(name)
            sp = select(_rings(f['geometry']), self.pair.gt, self.pair.W, self.pair.H, holes)
            d, idx, nsel = self.pair.diffs(sp)
            _CACHE[key] = {'d': d, 'idx': idx, 'nsel': nsel, 'n': len(d)}
        return _CACHE[key]

    def points(self):
        """(X, Y, Z, classification) décodés du LAZ, une seule fois par passage."""
        key = ('pts', str(self.lz[0].path))
        if key not in _CACHE:
            _CACHE[key] = self.lz[1].points()
        return _CACHE[key]

    def pt_sel(self, name):
        """Index des points dont XY est dans la zone (bord compris, intérieur des trous exclu) ; toutes les zones en un passage."""
        key = ('ptsel', str(self.lz[0].path), str(self.areas[0].path))
        if key not in _CACHE:
            X, Y, _, _ = self.points()
            feats = self.areas[1]
            polys = [[[(float(a), float(b)) for a, b in r] for r in rs] for f in feats for rs in [_rings_f(f['geometry'])]]
            sel = lazdoc.select_points(polys, X, Y, self.lz[1].scale, self.lz[1].off)
            _CACHE[key] = {f['properties']['name']: s_ for f, s_ in zip(feats, sel)}
        return _CACHE[key][name]

    def codes(self):
        return [int(m) for m in re.findall(r'(?:code|class(?:ification)?(?: code)?|labell?ed)[- ]?(\d{1,3})\b', self.low)]

    def thr(self):
        m = re.search(r'(?:>=|at or above|at least|or more)\s*(\d+(?:\.\d+)?)\s*m\b', self.low) or re.search(r'(\d+(?:\.\d+)?)\s*m\s*(?:or more|and above)', self.low)
        return float(m.group(1)) if m else None

    def qual(self, name, th_, holes=True):
        st = self.stats(name, holes)
        key = ('qual', id(st), th_)
        if key not in _CACHE:
            _CACHE[key] = {k for v, k in zip(st['d'], st['idx']) if v >= th_}
        return _CACHE[key]

    def adm(self, name):
        st = self.stats(name)
        if 'adm' not in st:
            lo, hi = self.analysis[2], self.analysis[3]
            st['adm'] = array.array('d', sorted(v for v in st['d'] if lo <= v <= hi))
        return st['adm']

    def loc(self, name, what='DSM-DTM'):
        return f'"{name}" pixels, {what}, {self.pair.s.name} - {self.pair.t.name}'

    def area_loc(self, name):
        f = self.feat(name)
        return f'{self.areas[0].name}, feature "{name}"' + (f' (id {f["id"]})' if f.get('id') else '')

    def px_txt(self):
        return f'{exact(Fr(abs(self.pair.gt[1])))} x {exact(Fr(abs(self.pair.gt[5])))} m'

    def lim(self):
        lo, hi = self.analysis[2], self.analysis[3]
        return f'{lo:g}-{hi:g} m'


def _ctx(q_):
    key = ('ctx', q_.qid)
    if key not in _CACHE:
        _CACHE[key] = Ctx(q_)
    return _CACHE[key]


def applies(q_) -> bool:
    c = _ctx(q_)
    return c.ok and bool(facts_for(q_)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _area(c, name, th_, holes=True):
    st = c.stats(name, holes)
    k = len(c.qual(name, th_, holes))
    return k, st['n'], c.pair.px * k, c.pair.px * st['n']


# ================================================================= points du LAZ (itération 23)
def _pct_codes(c):
    m = re.search(r'percent(?:age)?[^?]*', c.low)
    return [int(v) for v in re.findall(r'(?:code|class(?:ification)?(?: code)?)[- ]?(\d{1,3})\b', m.group(0))] if m else []


@skill
def pt_class_label(c: Ctx):
    m = re.search(r'labell?ed (\d{1,3})\b', c.low)
    if not (c.lz and m and _has(c.low, r'rename', r'call (?:it|that|them)', r'label (?:it|that|them)')):
        return []
    code = int(m.group(1))
    _, _, _, C = c.points()
    k = C.count(code)
    out = [Fact(f'{th(k)} of the {th(len(C))} point records have classification {code}.', c.lz[0].sid, f'classification {code}, all points',
                must=[th(k)], keep=True)]
    texts = [c.analysis[1]] + ([json.dumps(c.cat[1])] if c.cat else [])
    if not any(re.search(rf'\b(?:class(?:ification)?|code)\s*{code}\b', t, re.I) for t in texts):
        lab = re.search(r'[“"]([^”"]+)[”"]', c.text)
        out.append(Fact(f'No: nothing in this packet defines classification {code}' + (f', so it cannot be renamed "{lab.group(1)}".' if lab else '.'),
                        c.analysis[0].sid, 'unexplained classification code', keep=True))
    return out


@skill
def pt_class_totals(c: Ctx):
    codes = c.codes()
    if not (c.lz and codes and _has(c.low, r'complete point file', r'all point records', r'whole (?:point )?file', r'entire (?:point )?file')):
        return []
    _, _, _, C = c.points()
    n = len(C)
    cnt = {k: C.count(k) for k in dict.fromkeys(codes)}
    out = [Fact(' and '.join(f'code {k}: {th(v)}' for k, v in cnt.items()).capitalize() + f' of {th(n)} point records.', c.lz[0].sid,
                'classification, all points', must=[th(v) for v in cnt.values()] + [th(n)], keep=True)]
    pc = [k for k in _pct_codes(c) if k in cnt]
    if pc:
        out.append(Fact('; '.join(f'code {k} is {q(Fr(cnt[k] * 100, n))}% of all point records' for k in pc).capitalize() + '.', c.lz[0].sid,
                        'classification, all points', must=[q(Fr(cnt[k] * 100, n)) for k in pc], keep=True))
    out.append(Fact('Counts are point records, not ground locations.', c.analysis[0].sid, 'count actual point records', keep=True))
    return out


@skill
def pt_zone_compare(c: Ctx):
    ns, codes = c.names('pts'), c.codes()
    if not (len(ns) >= 2 and codes and _has(c.low, r'point records') and _has(c.low, r'which', r'more')):
        return []
    a, b = ns[:2]
    code = codes[0]
    _, _, _, C = c.points()
    ka = sum(1 for i in c.pt_sel(a) if C[i] == code)
    kb = sum(1 for i in c.pt_sel(b) if C[i] == code)
    if ka == kb:
        txt = f'"{a}" and "{b}" select the same number of code-{code} point records: {th(ka)}.'
    else:
        hi, lo, kh, kl = (a, b, ka, kb) if ka > kb else (b, a, kb, ka)
        txt = f'"{hi}" selects more code-{code} point records: {th(kh)}, against {th(kl)} for "{lo}".'
    return [Fact(txt, c.lz[0].sid, f'"{a}" and "{b}" points', must=[th(ka), th(kb)], keep=True),
            Fact('These are record counts, not areas; boundaries included.', c.analysis[0].sid, 'point selections', keep=True)]


@skill
def pt_zone_share(c: Ctx):
    ns, codes = c.names('pts'), c.codes()
    if not (ns and codes and _has(c.low, r'point records') and _has(c.low, r'share', r'percent', r'proportion')):
        return []
    a, code = ns[0], codes[0]
    _, _, _, C = c.points()
    sel = c.pt_sel(a)
    k = sum(1 for i in sel if C[i] == code)
    if not sel:
        return []
    return [Fact(f'"{a}": {th(len(sel))} point records selected; {th(k)} have code {code}: {q(Fr(k * 100, len(sel)))}%.', c.lz[0].sid, f'"{a}" points',
                 must=[th(len(sel)), th(k), q(Fr(k * 100, len(sel)))], keep=True),
            Fact('Polygon boundary included, hole interiors excluded.', c.areas[0].sid, f'"{a}" polygon', keep=True)]


# ================================================================= tuile entière
@skill
def negative_pairs(c: Ctx):
    if not c.pair or not _has(c.low, r'negative') or not _has(c.low, r'valid'):
        return []
    P = c.pair
    share = Fr(P.neg, P.both) * 100
    return [Fact(f'{th(P.neg)} of the {th(P.both)} valid pixel pairs ({q(share)}%) have DSM-DTM < 0.', P.s.sid,
                 f'whole grid, valid pairs, {P.s.name} - {P.t.name}', must=[th(P.neg), th(P.both), q(share)], keep=True),
            Fact('They stay negative, not zero.', c.analysis[0].sid, 'raw height differences', keep=True)]


@skill
def pixel_area(c: Ctx):
    if not (c.pair and _has(c.low, r'one pixel', r'per pixel', r'each pixel') and _has(c.low, r'area')):
        return []
    P = c.pair
    return [Fact(f'One pixel is {c.px_txt()} = {exact(P.px)} m² on both grids.', P.s.sid, 'ModelPixelScale tag 33550', must=[exact(P.px)], keep=True)]


@skill
def header_count(c: Ctx):
    if not (c.las and _has(c.low, r'header') and _has(c.low, r'point records', r'how many') and _has(c.low, r'coordinate reference', r'\bcrs\b')):
        return []
    L = c.las
    geo = any(rid in (34735, 2112) for _, rid in L.vlrs) or L.wkt
    out = [Fact(f'The LAZ header declares {th(L.n)} point records.', L.src.sid, 'header point count', must=[th(L.n)], keep=True)]
    if not geo:
        out.append(Fact('No: its VLRs hold no GeoKey or WKT record (only ' + ', '.join(f'"{u}"' for u, _ in L.vlrs) + '), so no CRS is embedded.',
                        c.analysis[0].sid, 'LAZ header CRS', keep=True))
    return out


@skill
def header_max_z(c: Ctx):
    if not (c.las and _has(c.low, r'maximum z', r'max z') and _has(c.low, r'tallest', r'height of')):
        return []
    L = c.las
    return [Fact(f'Recorded maximum Z: {L.max[2]:.3f} m.', L.src.sid, 'header max Z', must=[f'{L.max[2]:.3f}'], keep=True),
            Fact('No: it is the elevation of one point record, not a building height above ground; it may be noise.', c.analysis[0].sid,
                 'point Z vs surface-minus-terrain', keep=True)]


@skill
def flight_date(c: Ctx):
    if not (c.las and c.cat and _has(c.low, r'flown', r'flight date') and getattr(c.las, 'created', None)):
        return []
    L, (s, r) = c.las, c.cat
    day, year = L.created
    a, b = (r.get('temporal_coverage-from') or [''])[0], (r.get('temporal_coverage-to') or [''])[0]
    if not (a and b and year):
        return []
    import datetime
    dt = datetime.date(year, 1, 1) + datetime.timedelta(days=day - 1)
    return [Fact(f'No: header day {day} of {year} ({dt.day} {dt:%B %Y}) is the file creation date.', L.src.sid, 'header creation day/year',
                 must=[str(day), str(year)], keep=True),
            Fact(f'The publisher gives the survey period as {a} to {b}.', s.sid, 'temporal_coverage-from/to', must=[a[:4]], keep=True)]


@skill
def density(c: Ctx):
    if not (c.las and c.pair and _has(c.low, r'density') and _has(c.low, r'tile')):
        return []
    L, P = c.las, c.pair
    tile = Fr(P.W) * Fr(abs(P.gt[1])) * Fr(P.H) * Fr(abs(P.gt[5]))
    d = Fr(L.n) / tile
    out = [Fact(f'{th(L.n)} records / {exact(tile)} m² = {q(d)} per m².', L.src.sid, 'header point count', must=[th(L.n), q(d)], keep=True)]
    m = re.search(r'(\d+) points per square metre', c.cat[1].get('notes', '')) if c.cat else None
    if m:
        out.append(Fact(f'No: one tile above the nominal {m.group(1)} ppm does not prove it wrong (all returns, overlapping flight lines).',
                        c.cat[0].sid, 'result.notes', must=[m.group(1)], keep=True))
    return out


# ================================================================= zones d'étude
@skill
def hole_fill(c: Ctx):
    ns, th_ = c.names(), c.thr()
    if not (ns and th_ is not None and _has(c.low, r'\bhole\b') and _has(c.low, r'fill')):
        return []
    f = c.feat(ns[0])
    rs = _rings(f['geometry'])
    holes = [h for p in rs for h in p[1:]]
    if not holes:
        return []
    ha = sum(ring_area(h) for h in holes)
    k1 = len(c.qual(ns[0], th_))
    k2 = len(c.qual(ns[0], th_, holes=False))
    over = c.pair.px * (k2 - k1)
    return [Fact(f'The excluded hole has a geometric area of {q(ha)} m².', c.areas[0].sid, f'"{ns[0]}" interior ring', must=[q(ha)], keep=True),
            Fact(f'Filling it raises the >={th_:g} m area from {exact(c.pair.px * k1)} to {exact(c.pair.px * k2)} m²: overstatement {exact(over)} m².',
                 c.pair.s.sid, c.loc(ns[0]), must=[exact(over)], keep=True)]


def _budget(c):
    m = re.search(r'budget:?\s*([\d,]+(?:\.\d+)?)', c.ctx, re.I)
    return Decimal(m.group(1).replace(',', '')) if m else None


@skill
def budget_pair(c: Ctx):
    if not (c.costs and c.zone_grid and _has(c.low, r'which pair', r'pair should')):
        return []
    bud, th_ = _budget(c), c.thr() or _ctx_thr(c)
    if bud is None or th_ is None:
        return []
    names = [f['properties']['name'] for f in c.areas[1] if f['properties']['name'] in c.costs[1]]
    best = None
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            cost = c.costs[1][names[i]][0] + c.costs[1][names[j]][0]
            if cost > bud:
                continue
            k = len(c.qual(names[i], th_) | c.qual(names[j], th_))
            if best is None or k > best[0]:
                best = (k, names[i], names[j], cost)
    if not best:
        return [Fact(f'No pair of study areas fits the {th(bud)} budget.', c.costs[0].sid, 'all rows', keep=True)]
    k, a, b, cost = best
    return [Fact(f'Choose "{a}" and "{b}": cost {q(cost)} (budget {th(bud)}); distinct >={th_:g} m area {exact(c.pair.px * k)} m², overlap counted once.',
                 c.costs[0].sid, f'rows {c.costs[1][a][2]} and {c.costs[1][b][2]}', must=[q(cost), exact(c.pair.px * k)], keep=True),
            Fact('Other in-budget pairs cover less.', c.pair.s.sid, f'"{a}" and "{b}" pixels, DSM-DTM', keep=True)]


def _ctx_thr(c):
    m = re.search(r'(?:>=|≥)\s*(\d+(?:\.\d+)?)\s*m\b', c.ctx)
    return float(m.group(1)) if m else None


@skill
def pair_cost(c: Ctx):
    ns = c.names()
    if not (c.costs and len(ns) >= 2 and _has(c.low, r'budget') and _has(c.low, r'under or over', r'fit')):
        return []
    bud = _budget(c)
    if bud is None or not all(n in c.costs[1] for n in ns[:2]):
        return []
    a, b = ns[:2]
    ca, cb = c.costs[1][a][0], c.costs[1][b][0]
    tot = ca + cb
    loc = f'rows {c.costs[1][a][2]} and {c.costs[1][b][2]}'
    out = [Fact(f'"{a}" {q(ca)} + "{b}" {q(cb)} = {q(tot)}.', c.costs[0].sid, loc, must=[q(ca), q(cb), q(tot)], keep=True)]
    if tot > bud:
        out.append(Fact(f'No: {q(tot - bud)} over the {th(bud)} budget.', c.costs[0].sid, loc, must=[q(tot - bud)], keep=True))
    else:
        out.append(Fact(f'Yes: {q(bud - tot)} under the {th(bud)} budget.', c.costs[0].sid, loc, must=[q(bud - tot)], keep=True))
    return out


@skill
def union_two(c: Ctx):
    ns, th_ = c.names(), c.thr()
    if not (len(ns) >= 2 and th_ is not None and _has(c.low, r'\bunion\b') and _has(c.low, r'double', r'naive')):
        return []
    a, b = ns[:2]
    qa, qb = c.qual(a, th_), c.qual(b, th_)
    u = len(qa | qb)
    px = c.pair.px
    naive = px * (len(qa) + len(qb))
    dbl = naive - px * u
    return [Fact(f'>={th_:g} m area: "{a}" {exact(px * len(qa))} + "{b}" {exact(px * len(qb))} = naive {exact(naive)} m²; union {exact(px * u)} m²; '
                 f'double counting {exact(dbl)} m².', c.pair.s.sid, f'"{a}" and "{b}" pixels, DSM-DTM', must=[exact(naive), exact(px * u), exact(dbl)], keep=True),
            Fact(('No: the overlap would be counted twice.' if dbl else 'Yes: the two selections do not overlap.'), c.analysis[0].sid,
                 'union the selection before counting', keep=True)]


@skill
def rank_share(c: Ctx):
    th_ = c.thr()
    if not (c.zone_grid and th_ is not None and _has(c.low, r'highest share', r'rank shares')):
        return []
    rows = []
    for f in c.areas[1]:
        nm = f['properties']['name']
        k, n, a, sup = _area(c, nm, th_)
        if n:
            rows.append((Fr(k, n), nm, a, k, n))
    rows.sort(key=lambda r: -r[0])
    s, nm, a, k, n = rows[0]
    txt = f'"{nm}" has the highest >={th_:g} m share: {q(s * 100)}% ({exact(a)} of {exact(c.pair.px * n)} m²)'
    must = [q(s * 100), exact(a)]
    if len(rows) > 1:
        s2, nm2, a2 = rows[1][0], rows[1][1], rows[1][2]
        big = max(rows, key=lambda r: r[2])
        txt += f'; next "{nm2}" {q(s2 * 100)}%'
        must.append(q(s2 * 100))
        if big[1] != nm:
            txt += (', the largest area' if big[1] == nm2 else f'; largest area "{big[1]}"') + f' ({exact(big[2])} m²)'
    return [Fact(txt + '.', c.pair.s.sid, 'six study areas, DSM-DTM', must=must, keep=True),
            Fact('Shares use each area\'s valid selected pixels.', c.areas[0].sid, 'all features', keep=True)]


@skill
def p95_area_compare(c: Ctx):
    ns, th_ = c.names(), c.thr()
    if not (len(ns) >= 2 and th_ is not None and _has(c.low, r'p95', r'95th') and _has(c.low, r'admissible') and _has(c.low, r'area')):
        return []
    a, b = ns[:2]
    pa, pb = percentile(c.adm(a), 95), percentile(c.adm(b), 95)
    ka, kb = len(c.qual(a, th_)), len(c.qual(b, th_))
    px = c.pair.px
    return [Fact(f'Admissible p95: "{a}" {q(pa, 4)} m' + (' (higher)' if pa > pb else '') + f', "{b}" {q(pb, 4)} m' + (' (higher)' if pb > pa else '') +
                 (' (equal)' if pa == pb else '') + '.',
                 c.pair.s.sid, f'"{a}" and "{b}" pixels, {c.lim()}', must=[q(pa, 4), q(pb, 4)], keep=True),
            Fact(f'Raw >={th_:g} m area: "{a}" {exact(px * ka)} m²' + (' (larger)' if ka > kb else '') + f', "{b}" {exact(px * kb)} m²' +
                 (' (larger)' if kb > ka else ' (equal)' if ka == kb else '') + '.', c.analysis[0].sid, 'raw vs admissible statistic', must=[exact(px * ka), exact(px * kb)], keep=True)]


@skill
def point_p95(c: Ctx):
    ns = c.names()
    if not (ns and _has(c.low, r'95th', r'p95') and _has(c.low, r'code[- ]2', r'point z') and _has(c.low, r'admissible')):
        return []
    a = ns[0]
    p = percentile(c.adm(a), 95)
    code = (c.codes() or [None])[0]
    out = []
    if c.zone_pts and code is not None and a in c.names('pts'):
        _, _, Z, C = c.points()
        sz, oz = c.lz[1].scale[2], c.lz[1].off[2]
        zs = sorted(Z[i] * sz + oz for i in c.pt_sel(a) if C[i] == code)
        if zs:
            pz = percentile(zs, 95)
            out.append(Fact(f'"{a}": p95 of code-{code} point Z {q(pz, 4)} m ({th(len(zs))} points); admissible raster p95 {q(p, 4)} m.', c.lz[0].sid,
                            f'"{a}" points, code {code} Z', must=[q(pz, 4), q(p, 4)], keep=True))
    if not out:
        out.append(Fact(f'Admissible raster p95 for "{a}": {q(p, 4)} m.', c.pair.s.sid, c.loc(a, c.lim()), must=[q(p, 4)], keep=True))
        if c.las:
            out.append(Fact('The code-2 point Z p95 needs the LAZ points, not decoded here.', c.las.src.sid, 'LASzip point data', keep=True))
    out.append(Fact('No: point Z is an elevation above the datum; only DSM-DTM is a height above the terrain.', c.analysis[0].sid,
                    'point Z vs surface-minus-terrain', keep=True))
    return out


@skill
def max_fail(c: Ctx):
    ns = c.names()
    if not (ns and _has(c.low, r'maximum', r'\bmax\b') and _has(c.low, r'fail') and _has(c.low, r'p95', r'95th')):
        return []
    a = ns[0]
    d = c.stats(a)['d']
    lo, hi = c.analysis[2], c.analysis[3]
    fail = sum(1 for v in d if not lo <= v <= hi)
    p = percentile(c.adm(a), 95)
    return [Fact(f'"{a}": raw maximum {q(max(d), 4)} m; {th(fail)} of {th(len(d))} valid pixels fail {c.lim()}; admissible p95 {q(p, 4)} m.', c.pair.s.sid,
                 c.loc(a), must=[q(max(d), 4), th(fail), q(p, 4)], keep=True),
            Fact('Failing pixels are left out, not clipped.', c.analysis[0].sid, 'admissible statistic', keep=True)]


@skill
def means(c: Ctx):
    ns = c.names()
    if not (ns and _has(c.low, r'\bmean\b') and _has(c.low, r'admissib')):
        return []
    a = ns[0]
    d = c.stats(a)['d']
    adm = c.adm(a)
    m1, m2 = Fr(math.fsum(d)) / len(d), Fr(math.fsum(adm)) / len(adm)
    return [Fact(f'"{a}": mean raw DSM-DTM {q(m1, 4)} m; admissible ({c.lim()}) mean {q(m2, 4)} m; difference {q(m1 - m2, 4)} m.', c.pair.s.sid,
                 c.loc(a), must=[q(m1, 4), q(m2, 4), q(m1 - m2, 4)], keep=True),
            Fact(f'Raw keeps all {th(len(d))} valid pixels; admissible keeps {th(len(adm))}.', c.analysis[0].sid, 'admissible statistic',
                 must=[th(len(adm))], keep=True)]


@skill
def area_gap(c: Ctx):
    ns = c.names()
    if not (ns and _has(c.low, r'polygon area') and _has(c.low, r'selected[- ]pixel area', r'pixel area')):
        return []
    a = ns[0]
    rs = _rings(c.feat(a)['geometry'])
    geo = sum(ring_area(p[0]) - sum(ring_area(h) for h in p[1:]) for p in rs)
    st = c.stats(a)
    sel = c.pair.px * st['nsel']
    # écart calculé sur l'aire affichée (deux décimales) : pas de faux arrondi à la demi-unité
    gap = abs(Fr(Decimal(q(geo).replace(',', ''))) - sel)
    return [Fact(f'"{a}": polygon {q(geo)} m², selected pixels {exact(sel)} m² ({th(st["nsel"])} x {exact(c.pair.px)}), difference {exact(gap)} m².',
                 c.areas[0].sid, f'"{a}" geometry', must=[q(geo), exact(sel), exact(gap)], keep=True),
            Fact('No: centre-based pixel selection follows the edge differently; both use the same projected CRS.', c.analysis[0].sid,
                 'geometric vs raster support area', keep=True)]


@skill
def share_ge(c: Ctx):
    ns, th_ = c.names(), c.thr()
    if not (ns and th_ is not None and _has(c.low, r'how much', r'what percentage', r'what share', r'area')):
        return []
    a = ns[0]
    k, n, qa, sup = _area(c, a, th_)
    out = [Fact(f'"{a}": {exact(qa)} m² of {exact(sup)} m² valid support ({q(Fr(k, n) * 100)}%) has DSM-DTM >= {th_:g} m.', c.pair.s.sid, c.loc(a),
                must=[exact(qa), q(Fr(k, n) * 100)], keep=True)]
    if _has(c.low, r'\bhole\b'):
        out.append(Fact('Hole-interior pixels are excluded.', c.areas[0].sid, f'"{a}" interior ring', keep=True))
    if _has(c.low, r'canopy', r'\btree'):
        out.append(Fact('No: a raw DSM-DTM threshold also counts buildings and structures; nothing here identifies trees.', c.analysis[0].sid,
                        'raw height differences', keep=True))
    if _has(c.low, r'obstruct', r'\bbus\b', r'clearance'):
        out.append(Fact('No: tall surface inside a hypothetical polygon does not measure clearance or blockage on a route.', c.areas[0].sid,
                        f'"{a}" scope', keep=True))
    if len(out) == 1:
        out.append(Fact('Support = valid selected pixels x pixel area.', c.analysis[0].sid, 'raster support area', keep=True))
    return out


def facts_for(q_):
    c = _ctx(q_)
    if not c.ok:
        return [], []
    key = ('facts', q_.qid)
    if key in _CACHE:
        return _CACHE[key]
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError, TypeError, IndexError, StopIteration, AttributeError, ArithmeticError):
            got = []
        got = [f for f in got if f is not None]
        for f in got:
            f.must = [re.sub(r'[^\d.,-]', '', str(m)) for m in f.must if re.search(r'\d', str(m))]
        if got:
            used.append(fn.__name__)
            for f in got:
                if f.text and f.sid and all(f.text != g_.text for g_ in facts):
                    facts.append(f)
            break
    _CACHE[key] = (facts, used)
    return facts, used
