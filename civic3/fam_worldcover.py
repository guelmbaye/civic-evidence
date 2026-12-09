"""Famille « cartes catégorielles d'occupation du sol (GeoTIFF) et limites municipales » (itération 15).

Reconnue à la STRUCTURE : au moins un GeoTIFF à une bande de 8 bits dont les métadonnées GDAL portent une légende de classes
(« 10  Tree cover … ») et une FeatureCollection de limites (polygones nommés). Fichiers d'accompagnement trouvés par le
contenu : fiche de la limite (boundaryYearRepresented, buildDate), journal de dérivation (fenêtres de découpe), notes produit
(légende, InputQuality, règles de lecture), guide de lecture, attribution.

Calculs (`rastdoc`) : cellules retenues par leur centre dans la limite (règle de balayage de GDAL, all_touched=False), nodata
exclu, eau comprise sauf mention contraire ; aires géodésiques WGS84 des cellules ; comparaison cellule par cellule de deux
éditions sur la même grille ; aire vectorielle géodésique de la limite et de sa partie dans l'emprise d'un raster. Ville,
édition, classes, seuils et facteurs sont lus dans la question et le contexte. Bibliothèque standard.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

import rastdoc
from core import Fact, read_text

NAME = 'worldcover'
_CACHE: dict = {}


def dec(x, d):
    return f'{Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def km2(m2, d=1):
    return dec(m2 / 1e6, d) + ' km²'


def pct(x):
    return dec(x, 2) + '%'


def thousands(k):
    return f'{int(k):,}'


def low(s):
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


def fold(s):
    s = unicodedata.normalize('NFKD', str(s).replace('/', ' and ')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


def listing(xs):
    xs = list(xs)
    return ''.join(xs) if len(xs) <= 1 else ', '.join(xs[:-1]) + ' and ' + xs[-1]


def _json(src):
    key = ('json', str(src.path))
    if key not in _CACHE:
        try:
            _CACHE[key] = json.loads(read_text(src.path))
        except (ValueError, OSError):
            _CACHE[key] = None
    return _CACHE[key]


def _tiff(src):
    key = ('tif', str(src.path))
    if key not in _CACHE:
        try:
            t = rastdoc.Tiff(src.path)
            _CACHE[key] = t if t.meta.get('legend') else None
        except (ValueError, OSError, KeyError, IndexError):
            _CACHE[key] = None
    return _CACHE[key]


class Raster:
    def __init__(self, src, t):
        self.src, self.t = src, t
        m = t.meta
        ys = re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', ' '.join([m.get('time_start', ''), m.get('title', '')]))
        self.year = int(ys[0]) if ys else None
        self.version = m.get('product_version') or m.get('algorithm_version') or ''
        self.tile = m.get('product_tile', '')
        self.legend = {}
        for line in m.get('legend', '').split('\n'):
            mm = re.match(r'\s*(\d+)\s+(.+?)\s*$', line)
            if mm:
                self.legend[int(mm.group(1))] = mm.group(2)
        self.name = src.name

    @property
    def edition(self):
        v = re.sub(r'^V(\d+)\.(\d+)\.(\d+)$', lambda m: f'v{m.group(1)}{m.group(2)}{m.group(3)}', self.version)
        return f'{self.year} {v}'.strip()


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.ctx = q.context or ''
        self.lctx = low(self.ctx)
        self.R, self.feats, self.bsrc = [], [], None
        self.bmeta = self.deriv = self.notes = self.guide = self.attrib = None
        for s in q.sources:
            if s.ext in ('.tif', '.tiff'):
                t = _tiff(s)
                if t:
                    self.R.append(Raster(s, t))
        if not self.R:
            return                  # pas de carte catégorielle : les autres fichiers ne sont pas lus
        for s in q.sources:
            if s.ext in ('.tif', '.tiff'):
                continue
            elif s.ext in ('.json', '.geojson'):
                d = _json(s)
                if isinstance(d, dict) and d.get('type') == 'FeatureCollection':
                    fs = [f for f in d.get('features') or [] if (f.get('geometry') or {}).get('type') in ('Polygon', 'MultiPolygon')]
                    if fs:
                        self.feats, self.bsrc = fs, s
                elif isinstance(d, dict) and ('boundaryYearRepresented' in d or 'buildDate' in d):
                    self.bmeta = (s, d)
                elif isinstance(d, dict) and isinstance(d.get('derivations'), list):
                    self.deriv = (s, d)
            elif s.ext in ('.txt', '.md'):
                key = ('txt', str(s.path))
                if key not in _CACHE:
                    _CACHE[key] = read_text(s.path)
                txt = _CACHE[key]
                if re.search(r'InputQuality|legend', txt, re.I) and re.search(r'\b10\s+Tree cover', txt):
                    self.notes = (s, txt)
                elif re.search(r'all_touched|numerical convention', txt, re.I):
                    self.guide = (s, txt)
                elif re.search(r'licen[cs]e', txt, re.I):
                    self.attrib = (s, txt)
        self.legend = {}
        for r in self.R:
            for k, v in r.legend.items():
                self.legend.setdefault(k, v)

    @property
    def ok(self):
        return bool(self.R) and bool(self.feats)

    # ------------------------------------------------ choix de la ville et de l'édition
    def fname(self, f):
        p = f.get('properties') or {}
        return next((str(p[k]) for k in ('shapeName', 'name', 'NAME', 'Name', 'municipality') if p.get(k)), '')

    def _named(self, text):
        t = fold(text)
        hits = []
        for f in self.feats:
            nm = fold(re.sub(r'^(?:city|municipality) of ', '', self.fname(f), flags=re.I))
            if nm and re.search(r'(?<![a-z])' + re.escape(nm) + r'(?![a-z])', t):
                hits.append((t.index(nm), f))
        return [f for _, f in sorted(hits, key=lambda x: x[0])]

    def city(self):
        f = (self._named(self.text) or self._named(self.ctx) or [None])[0]
        if f is None and len(self.feats) == 1:
            f = self.feats[0]
        return f

    def covering(self, f):
        bx = self.bbox(f['geometry'])
        out = []
        for r in self.R:
            x0, y0, x1, y1 = r.t.bounds()
            if not (bx[2] < x0 or bx[0] > x1 or bx[3] < y0 or bx[1] > y1):
                out.append(r)
        return out

    @staticmethod
    def bbox(geom):
        pts = [p for ring in rastdoc.rings_of(geom) for p in ring]
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)

    def raster_for(self, f):
        rs = self.covering(f)
        if not rs:
            return None
        if len(rs) == 1:
            return rs[0]
        for text in (self.low, self.lctx):
            ys = [int(y) for y in re.findall(r'(?<!\d)((?:19|20)\d\d)(?= (?:map|edition|classification|raster|v\d|land))', text)]
            ys += [r.year for r in rs if r.version and re.search(r'(?<![\w])' + re.escape(r.edition.split()[-1].lower()) + r'(?![\w])', text)]
            pick = [r for r in rs if r.year in ys]
            if len(pick) == 1:
                return pick[0]
        return max(rs, key=lambda r: r.year or 0)

    def pair_for(self, f):
        rs = [r for r in self.covering(f) if r.year]
        rs.sort(key=lambda r: r.year)
        if len(rs) < 2 or rs[0].t.gt != rs[-1].t.gt or (rs[0].t.width, rs[0].t.height) != (rs[-1].t.width, rs[-1].t.height):
            return None
        return rs[0], rs[-1]

    # ------------------------------------------------ calculs mis en cache
    def spans(self, f, r):
        key = ('spans', self.fname(f), str(r.src.path))
        if key not in _CACHE:
            _CACHE[key] = rastdoc.spans(f['geometry'], r.t.gt, r.t.width, r.t.height)
        return _CACHE[key]

    def stats(self, f, r):
        key = ('stats', self.fname(f), str(r.src.path))
        if key not in _CACHE:
            _CACHE[key] = rastdoc.class_stats(r.t, self.spans(f, r))
        return _CACHE[key]

    def rect_stats(self, r):
        key = ('rect', str(r.src.path))
        if key not in _CACHE:
            _CACHE[key] = rastdoc.class_stats(r.t, {y: [(0, r.t.width)] for y in range(r.t.height)})
        return _CACHE[key]

    def pairs(self, f, r0, r1):
        key = ('pairs', self.fname(f), str(r0.src.path), str(r1.src.path))
        if key not in _CACHE:
            _CACHE[key] = rastdoc.pair_stats(r0.t, r1.t, self.spans(f, r1))
        return _CACHE[key]

    def valid(self, st, r, water=True):
        nod = r.t.nodata
        wcodes = self.water_codes()
        keep = [v for v in st if v != nod and (water or v not in wcodes)]
        return sum(st[v][0] for v in keep), sum(st[v][1] for v in keep)

    def water_codes(self):
        return {k for k, v in self.legend.items() if re.search(r'water', v, re.I)}

    def code(self, pat):
        return next((k for k, v in sorted(self.legend.items()) if re.search(pat, v, re.I)), None)

    def target(self):
        """Classe visée : la première classe de légende citée, sinon le premier mot-clé de classe (tree, built…) de la question."""
        ks = self.classes_named()
        if ks:
            return ks[0]
        t = ' ' + fold(self.text) + ' '
        hits = []
        for k, v in self.legend.items():
            w = fold(v).split()[0]
            w = {'permanent': 'water', 'bare': 'bare'}.get(w, w)
            m = re.search(r'(?<![a-z])' + re.escape(w[:5]), t)
            if m:
                hits.append((m.start(), k))
        return min(hits)[1] if hits else None

    def classes_named(self, text=None):
        """Codes de légende cités dans le texte, dans l'ordre du texte."""
        t = ' ' + fold(text or self.text) + ' '
        hits = []
        for k, v in self.legend.items():
            nm = fold(v)
            m = re.search(r'(?<![a-z])' + re.escape(nm) + r'(?![a-z])', t)
            if m:
                hits.append((m.start(), k))
        return [k for _, k in sorted(hits)]

    # ------------------------------------------------ emplacements et notes
    def rloc(self, r, what):
        return f'{r.name}, {what}'

    def note(self, pat, src=None):
        """(source, section, phrase) de la première phrase des notes (ou du guide) qui satisfait le motif."""
        for s, txt in ([src] if src else [x for x in (self.notes, self.guide, self.attrib) if x]):
            sec = ''
            for para in re.split(r'\n\s*\n', txt):
                h = re.match(r'\s*(\d+)\.\s+[A-Z]', para)
                if h:
                    sec = h.group(1)
                flat = ' '.join(para.split())
                for sent in re.split(r'(?<=[.;])\s+(?=[A-Z])', flat):
                    if re.search(pat, sent, re.I):
                        return s, (f'section {sec}' if sec else 'text'), sent.strip()
        return None

    def note_fact(self, text, pat, keep=True):
        n = self.note(pat)
        return Fact(text, n[0].sid, f'{n[0].name}, {n[1]}', claim=n[2], keep=keep) if n else None


def applies(q) -> bool:
    return Ctx(q).ok


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _cls(c, k):
    return c.legend.get(k, str(k))


def _area_share(c, f, r, codes, water=True):
    st = c.stats(f, r)
    n_, a_ = sum(st.get(k, [0, 0.0])[0] for k in codes), sum(st.get(k, [0, 0.0])[1] for k in codes)
    vn, va = c.valid(st, r, water)
    return n_, a_, vn, va


def _city_label(c, f):
    return c.fname(f)


# ================================================================= métadonnées et limites d'interprétation
@skill
def tiff_date(c: Ctx):
    if not (_has(c.low, r'\btiff?\b', r'\bfile\b') and _has(c.low, r'created', r'creation')):
        return []
    m = re.search(r'(january|february|march|april|may|june|july|august|september|october|november|december)\s+((?:19|20)\d\d)', c.low)
    months = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
    rs = [r for r in c.R if r.t.meta.get('creation_time')]
    if m:
        ym = f'{m.group(2)}-{months.index(m.group(1)) + 1:02d}'
        rs = [r for r in rs if r.t.meta['creation_time'].startswith(ym)]
    if not rs:
        return []
    r = rs[0]
    mt = r.t.meta
    names = listing([x.name for x in rs])
    out = [Fact(f'No: {names} {"record" if len(rs) > 1 else "records"} creation_time {mt["creation_time"][:19]}, which dates file production. '
                f'{"Their" if len(rs) > 1 else "Its"} reference period is '
                f'time_start {mt.get("time_start", "")[:10]} to time_end {mt.get("time_end", "")[:10]} ("{mt.get("title", "")}", product version {r.version}), '
                f'so the slide should say {r.year}.', r.src.sid, c.rloc(r, 'tags creation_time; time_start; time_end'), must=[str(r.year)], keep=True)]
    g = c.note_fact("The source notes state that a TIFF's creation timestamp records file production rather than changing its reference year.", r'creation timestamp')
    if g:
        out.append(g)
    return out


@skill
def boundary_year(c: Ctx):
    if not (c.bmeta and _has(c.low, r'boundar') and _has(c.low, r'build date', r'built', r'\b(?:19|20)\d\d\b')):
        return []
    s, d = c.bmeta
    yr = d.get('boundaryYearRepresented', '')
    return [Fact(f'No: the boundary metadata gives boundaryYearRepresented = {yr}, so these are {yr} {d.get("boundaryType", "")} '
                 f'({d.get("boundaryCanonical", "")}) boundaries.', s.sid, f'{s.name}, boundaryYearRepresented', keep=True),
            Fact(f'buildDate "{d.get("buildDate", "")}" is when the geoBoundaries release was built, and sourceDataUpdateDate "{d.get("sourceDataUpdateDate", "")}" '
                 f'is when the source data were updated; neither changes the year the boundaries represent.', s.sid, f'{s.name}, buildDate; sourceDataUpdateDate', keep=True)]


@skill
def value_code(c: Ctx):
    m = re.search(r'value (\d+)', c.low)
    if not (m and _has(c.low, r'chance', r'probab', r'%', r'percent', r'likel')):
        return []
    v = int(m.group(1))
    if v not in c.legend:
        return []
    r = c.R[0]
    out = [Fact(f'No: {v} is the class code for {c.legend[v]} in the native legend of the Map rasters, not a probability or percentage.', r.src.sid,
                c.rloc(r, 'tag legend'), keep=True)]
    g = c.note_fact('The source notes state that codes identify classes and are not probabilities or individual-object counts.', r'not probabilities')
    if g:
        out.append(g)
    return out


@skill
def confidence(c: Ctx):
    if not _has(c.low, r'confidence', r'inputquality', r'probabilit'):
        return []
    out = [Fact(f'No: the supplied rasters are categorical Map files whose cell values are class codes ({listing([f"{k} {v}" for k, v in sorted(c.legend.items())][:3])}, …), '
                f'with no per-cell confidence value to filter on.', c.R[0].src.sid, c.rloc(c.R[0], 'tag legend'), keep=True)]
    g = c.note_fact('InputQuality is a separate product reporting counts of Sentinel-1 and Sentinel-2 observations and the percentage of invalid Sentinel-2 observations '
                    'discarded; it describes input observations, not per-cell class probabilities.', r'InputQuality product reports')
    if g:
        out.append(g)
    if not any(re.search(r'inputquality', s.name, re.I) for s in c.q.sources):
        g2 = c.note_fact('No InputQuality files are supplied in this package, so even that observation-count filter cannot be applied here.', r'No InputQuality files')
        if g2:
            out.append(g2)
    return out


@skill
def road_length(c: Ctx):
    if not (_has(c.low, r'\broad') and _has(c.low, r'length', r'network')):
        return []
    b = c.code(r'built')
    out = [Fact(f'No: {_cls(c, b)} (code {b}) is an area class of grid cells; the package has no road centrelines or network geometry, so a road length cannot be '
                f'derived from those cells.', c.R[0].src.sid, c.rloc(c.R[0], 'tag legend'), keep=True)]
    g = c.note_fact('The source notes describe Built-up as buildings, roads and other constructed surfaces together, so roads are not even separated from buildings.',
                    r'Built-up includes')
    if g:
        out.append(g)
    return out


@skill
def per_resident(c: Ctx):
    if not _has(c.low, r'per resident', r'per capita', r'per person'):
        return []
    f = c.city()
    out = [Fact('No: none of the supplied files gives a population or resident count, so no per-resident figure can be computed from this case alone.', c.bsrc.sid,
                f'{c.bsrc.name}, feature properties', keep=True)]
    if f:
        r = c.raster_for(f)
        t = c.code(r'tree')
        if r and t:
            n_, a_, vn, va = _area_share(c, f, r, [t])
            out.append(Fact(f'The supplied data give only the mapped {_cls(c, t)} area within the {c.fname(f)} boundary: {km2(a_)} in the {r.edition} map.', r.src.sid,
                            c.rloc(r, f'class {t}, boundary mask'), must=[km2(a_)], keep=True))
    return out


@skill
def walk_to_park(c: Ctx):
    if not (_has(c.low, r'resident', r'population') and _has(c.low, r'walk', r'\bpark')):
        return []
    out = [Fact('No: the files are land-cover rasters, municipal boundaries and metadata; they contain no resident or population counts, no park locations and '
                'no walking network or travel times, so a ten-minute walking share cannot be computed.', c.bsrc.sid, f'{c.bsrc.name}, feature properties', keep=True)]
    g = c.note_fact('The source notes also state that urban parks and sports grounds are not part of the Built-up class, and no class identifies parks.',
                    r'parks and sports grounds')
    if g:
        out.append(g)
    return out


# ================================================================= couverture et emprises
def _clip_area(f, rect):
    polys = [f['geometry']['coordinates']] if f['geometry']['type'] == 'Polygon' else f['geometry']['coordinates']
    a = 0.0
    for poly in polys:
        rings = [rastdoc.clip_ring(rg, *rect) for rg in poly]
        if len(rings[0]) >= 3:
            a += abs(rastdoc.ring_area(rings[0])) - sum(abs(rastdoc.ring_area(h)) for h in rings[1:] if len(h) >= 3)
    return a


def coverage(c, f, r):
    """(aire géodésique de la limite, aire de sa partie dans l'emprise du raster), en m²."""
    key = ('cov', c.fname(f), str(r.src.path))
    if key not in _CACHE:
        _CACHE[key] = (rastdoc.geom_area(f['geometry']), _clip_area(f, r.t.bounds()))
    return _CACHE[key]


@skill
def vector_coverage(c: Ctx):
    if not (_has(c.low, r'vector area') or (_has(c.low, r'covered by', r'coverage') and _has(c.low, r'percentage', r'share'))):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    if not r:
        return []
    whole, inside = coverage(c, f, r)
    share = 100 * inside / whole
    return [Fact(f'The supplied {c.fname(f)} boundary has a geodesic vector area of {km2(whole)}; the part inside the {r.name} extent is {km2(inside)}, i.e. '
                 f'{pct(share)} of the boundary.', c.bsrc.sid, f'{c.bsrc.name}, {c.fname(f)} geometry; {r.name} bounds', must=[km2(whole), km2(inside), pct(share)], keep=True),
            Fact(f'The remaining {km2(whole - inside)} ({pct(100 - share)}) lies outside the tile window, so a figure from this tile is not a figure for the whole of '
                 f'{c.fname(f)}.', c.bsrc.sid, f'{c.bsrc.name}, {c.fname(f)} geometry', must=[km2(whole - inside)], keep=True)]


@skill
def missing_tile(c: Ctx):
    if not (_has(c.low, r'\btile') and _has(c.low, r'missing', r'\bgap\b', r'south', r'west', r'additional')):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    if not r:
        return []
    x0, y0, x1, y1 = r.t.bounds()
    bx = c.bbox(f['geometry'])
    pieces = []
    for nm, rect in (('south', (bx[0] - 1, bx[1] - 1, bx[2] + 1, y0)), ('north', (bx[0] - 1, y1, bx[2] + 1, bx[3] + 1)),
                     ('west', (bx[0] - 1, y0, x0, y1)), ('east', (x1, y0, bx[2] + 1, y1))):
        pieces.append((nm, _clip_area(f, rect), rect))
    out_ = [(nm, a, rect) for nm, a, rect in pieces if a > 1.0]
    if not out_:
        return []

    def tile_of(lon, lat):
        lo, la = int(math.floor(lon / 3) * 3), int(math.floor(lat / 3) * 3)
        return f'{"S" if la < 0 else "N"}{abs(la):02d}{"W" if lo < 0 else "E"}{abs(lo):03d}'

    facts = []
    for nm, a, rect in out_:
        cx = (max(rect[0], bx[0]) + min(rect[2], bx[2])) / 2
        cy = (max(rect[1], bx[1]) + min(rect[3], bx[3])) / 2
        same = tile_of(cx, cy) == r.tile
        edge = {'south': y0, 'north': y1, 'west': x0, 'east': x1}[nm]
        hemi = ('S' if edge < 0 else 'N') if nm in ('south', 'north') else ('W' if edge < 0 else 'E')
        facts.append(Fact(f'The missing piece is to the {nm}: {km2(a)} of the {c.fname(f)} boundary lies {nm} of the window edge at {abs(edge):.4f}°{hemi}, '
                          + (f'still inside tile {r.tile} (the crop is narrower than the tile).' if same else f'in the 3-by-3-degree tile {tile_of(cx, cy)}.'),
                          c.bsrc.sid, f'{c.bsrc.name}, {c.fname(f)} geometry; {r.name} bounds', must=[km2(a)], keep=True))
    others = [nm for nm, a, _ in pieces if a <= 1.0]
    tiles = sorted({tile_of((max(rect[0], bx[0]) + min(rect[2], bx[2])) / 2, (max(rect[1], bx[1]) + min(rect[3], bx[3])) / 2) for nm, a, rect in out_} - {r.tile})
    lead = Fact(f'The supplied window is tile {r.tile}; to cover the rest of {c.fname(f)} on the same grid, the additional {r.year} tile needed is {listing(tiles)}.'
                if tiles else f'The rest of {c.fname(f)} lies in the same tile {r.tile}, outside the supplied crop.', r.src.sid, c.rloc(r, 'tag product_tile; bounds'), keep=True)
    tail = Fact(f'No part of the boundary lies {", ".join(others[:-1]) + " or " + others[-1] if len(others) > 1 else others[0]} of the window.', c.bsrc.sid, f'{c.bsrc.name}, {c.fname(f)} geometry', keep=True) if others else None
    return [lead] + facts + ([tail] if tail else [])


@skill
def rectangle_total(c: Ctx):
    if not _has(c.low, r'rectangle', r'every cell'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    if not r:
        return []
    rs = c.rect_stats(r)
    st = c.stats(f, r)
    rn, ra = c.valid(rs, r)
    vn, va = c.valid(st, r)
    return [Fact(f'No: the {r.name} rectangle holds {thousands(rn)} valid cells ({km2(ra)}), but only {thousands(vn)} cell centres ({km2(va)}) fall inside the '
                 f'{c.fname(f)} boundary.', r.src.sid, c.rloc(r, 'all cells; boundary mask'), must=[thousands(rn), km2(ra), thousands(vn), km2(va)], keep=True),
            Fact(f'Counting the whole rectangle would overstate the municipal total by {km2(ra - va)}; the crop is a rectangular window with no municipal mask applied.',
                 r.src.sid, c.rloc(r, 'tag DERIVATION'), must=[km2(ra - va)], keep=True)]


# ================================================================= aires d'une ville
@skill
def naive_area(c: Ctx):
    m = re.search(r'(\d+(?:\.\d+)?)\s*m²', c.text)
    g = re.search(r'([\d,]+(?:\.\d+)?)\s*km²', c.text)
    if not (m and _has(c.low, r'multipl') and g):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = c.target()
    if not (r and k is not None):
        return []
    per = float(m.group(1))
    n_, a_, vn, va = _area_share(c, f, r, [k])
    naive = n_ * per
    return [Fact(f'{thousands(n_)} cells inside the {c.fname(f)} boundary are labelled {_cls(c, k)} in the {r.edition} map; × {m.group(1)} m² gives {km2(naive)}, '
                 f'but the summed WGS84 geodesic cell areas give {km2(a_)}.', r.src.sid, c.rloc(r, f'class {k}, boundary mask'), must=[thousands(n_), km2(naive), km2(a_)],
                 keep=True),
            Fact(f'A cell here covers about {dec(a_ / n_, 1)} m², not {m.group(1)} m², so the first script overstates the area by {km2(naive - a_)} '
                 f'({pct(100 * (naive - a_) / a_)}).', r.src.sid, c.rloc(r, 'geotransform; geodesic cell areas'), must=[dec(a_ / n_, 1), km2(naive - a_)], keep=True)]


@skill
def tree_cells(c: Ctx):
    if not _has(c.low, r'how many .*cells', r'number of trees'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = c.target()
    if not (r and k is not None):
        return []
    n_, a_, vn, va = _area_share(c, f, r, [k])
    return [Fact(f'{thousands(n_)} cells with centres inside the {c.fname(f)} boundary are labelled {_cls(c, k)} in the {r.edition} map, covering {km2(a_)}.', r.src.sid,
                 c.rloc(r, f'class {k}, boundary mask'), must=[thousands(n_), km2(a_)], keep=True),
            Fact(f'That is a count of 1/12000-degree map cells (about {dec(a_ / n_, 1)} m² each here), not a number of trees: a cell is labelled {_cls(c, k)} when trees '
                 f'dominate it, whatever their number.', r.src.sid, c.rloc(r, 'geotransform'), must=[dec(a_ / n_, 1)], keep=True)]


@skill
def canopy_label(c: Ctx):
    if not _has(c.low, r'canopy'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = c.code(r'tree')
    if not (r and k is not None):
        return []
    n_, a_, vn, va = _area_share(c, f, r, [k])
    out = [Fact(f'No: {km2(a_)} is the summed area of map cells labelled {_cls(c, k)} in the {r.edition} map within the {c.fname(f)} boundary, not a measurement of '
                f'canopy.', r.src.sid, c.rloc(r, f'class {k}, boundary mask'), must=[km2(a_)], keep=True)]
    g = c.note_fact('The source notes define Tree cover as areas dominated by trees with cover of at least 10%, with other surfaces possibly beneath the canopy.',
                    r'Tree cover includes')
    if g:
        out.append(g)
    out.append(Fact(f'A defensible label is "mapped {_cls(c, k)} class area (ESA WorldCover {r.edition}, 10 m)".', r.src.sid, c.rloc(r, 'tags title; product_version'),
                    keep=True))
    return out


@skill
def historical_label(c: Ctx):
    if not (_has(c.low, r'\blabel') and _has(c.low, r'historical', r'briefing', r'not a current')):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = (c.classes_named() or [c.code(r'tree')])[0]
    if not (r and k is not None):
        return []
    n_, a_, vn, va = _area_share(c, f, r, [k])
    by = c.bmeta[1].get('boundaryYearRepresented', '') if c.bmeta else ''
    return [Fact(f'Yes, as a historical map-based figure: the {r.edition} map labels {km2(a_)} as {_cls(c, k)} within the {c.fname(f)} boundary, '
                 f'{pct(100 * a_ / va)} of the {km2(va)} valid mapped area.', r.src.sid, c.rloc(r, f'class {k}, boundary mask'), must=[km2(a_), pct(100 * a_ / va)], keep=True),
            Fact(f'A defensible label is "Mapped {_cls(c, k)} class area, ESA WorldCover {r.year} ({r.version}) within the {by + " " if by else ""}{c.fname(f)} boundary: '
                 f'{km2(a_)}", a {r.year} map classification, not a current tree survey or canopy measurement.', r.src.sid, c.rloc(r, 'tags time_start; time_end'), keep=True)]


@skill
def builtup_roof(c: Ctx):
    if not _has(c.low, r'\broof'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = c.code(r'built')
    if not (r and k is not None):
        return []
    n_, a_, vn, va = _area_share(c, f, r, [k])
    out = [Fact(f'The {r.edition} map labels {km2(a_)} as {_cls(c, k)} within the {c.fname(f)} boundary ({pct(100 * a_ / va)} of the valid mapped area).', r.src.sid,
                c.rloc(r, f'class {k}, boundary mask'), must=[km2(a_), pct(100 * a_ / va)], keep=True)]
    g = c.note_fact('No: Built-up includes buildings, roads and other constructed surfaces, so this is not roof area; the package has no building footprints or roof '
                    'geometry, and the figure can only be an upper bound before any roof analysis.', r'Built-up includes')
    if g:
        out.append(g)
    return out


@skill
def water_in_out(c: Ctx):
    if not (_has(c.low, r'water') and _has(c.low, r'including', r'excluding', r'two versions')):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    k = (c.classes_named() or [c.code(r'tree')])[0]
    if not (r and k is not None) or k in c.water_codes():
        return []
    n_, a_, vn, va = _area_share(c, f, r, [k])
    _, _, wn, wa = _area_share(c, f, r, [k], water=False)
    return [Fact(f'Including mapped water, {_cls(c, k)} is {km2(a_)} of {km2(va)}, i.e. {pct(100 * a_ / va)}; excluding the {km2(va - wa)} of water, it is {km2(a_)} '
                 f'of {km2(wa)}, i.e. {pct(100 * a_ / wa)}.', r.src.sid, c.rloc(r, f'classes {k} and {"/".join(str(w) for w in sorted(c.water_codes()))}, boundary mask'),
                 must=[pct(100 * a_ / va), pct(100 * a_ / wa)], keep=True),
            Fact(f'Yes, they differ, by {dec(100 * a_ / wa - 100 * a_ / va, 2)} percentage points.', r.src.sid, c.rloc(r, 'boundary mask'), keep=True)]


@skill
def class_group(c: Ctx):
    if not _has(c.low, r'to mean', r'defined as', r'meaning'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    ks = c.classes_named()
    if not (r and len(ks) >= 2):
        return []
    n_, a_, vn, va = _area_share(c, f, r, ks)
    m = re.search(r'use "([^"]+)"', c.text)
    nm = m.group(1) if m else 'that group'
    parts = listing([f'{_cls(c, k)} {km2(c.stats(f, r).get(k, [0, 0.0])[1])}' for k in ks])
    return [Fact(f'"{nm}" ({parts}) covers {km2(a_)}, i.e. {pct(100 * a_ / va)} of the {km2(va)} valid mapped area within the {c.fname(f)} boundary ({r.edition} map, '
                 f'water included in the total).', r.src.sid, c.rloc(r, 'classes ' + ', '.join(str(k) for k in ks) + ', boundary mask'), must=[km2(a_), pct(100 * a_ / va)],
                 keep=True)]


@skill
def how_green(c: Ctx):
    if not (_has(c.low, r'\bgreen\b') and _has(c.low, r'how much', r'farm', r'crop')):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    if not r:
        return []
    veg = [k for k, v in c.legend.items() if re.search(r'tree|shrub|grass|wetland|mangrove|moss', v, re.I)]
    crop = c.code(r'crop')
    n_, a_, vn, va = _area_share(c, f, r, veg)
    cn, ca, _, _ = _area_share(c, f, r, [crop])
    return [Fact(f'In the {r.edition} map, non-crop vegetation ({listing([_cls(c, k) for k in sorted(veg)])}) covers {km2(a_)}, i.e. {pct(100 * a_ / va)} of the '
                 f'{km2(va)} valid mapped area within the {c.fname(f)} boundary.', r.src.sid, c.rloc(r, 'vegetation classes, boundary mask'), must=[km2(a_), pct(100 * a_ / va)],
                 keep=True),
            Fact(f'{_cls(c, crop)} (farms) is a separate class: {km2(ca)} ({pct(100 * ca / va)}); counting it as green gives {km2(a_ + ca)} ({pct(100 * (a_ + ca) / va)}), '
                 f'so the definition must be stated with the figure.', r.src.sid, c.rloc(r, f'class {crop}, boundary mask'), must=[km2(ca), km2(a_ + ca)], keep=True)]


@skill
def class_present(c: Ctx):
    if not _has(c.low, r'contain any', r'put zero', r'any .*cells'):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    ks = c.classes_named()
    if not (r and ks):
        return []
    k = ks[0]
    d = 2 if _has(c.low, r'two decimal') else 1
    n_, a_, vn, va = _area_share(c, f, r, [k])
    return [Fact((f'Yes: {thousands(n_)} cells inside the {c.fname(f)} boundary are labelled {_cls(c, k)} (code {k}) in the {r.edition} window, covering {km2(a_, d)}, '
                  f'so the column should not be zero.') if n_ else
                 f'No: no cell inside the {c.fname(f)} boundary is labelled {_cls(c, k)} (code {k}) in the {r.edition} window, so zero is correct for the mapped part.',
                 r.src.sid, c.rloc(r, f'class {k}, boundary mask'), must=[thousands(n_), km2(a_, d)] if n_ else [], keep=True)]


@skill
def two_shares(c: Ctx):
    if not (_has(c.low, r'side by side', r'two .*shares') and _has(c.low, r'greener', r'prove')):
        return []
    feats = c._named(c.text) or c._named(c.ctx)
    if len(feats) < 2:
        feats = c.feats
    k = c.code(r'tree')
    rows, notes = [], []
    for f in feats:
        r = c.raster_for(f)
        if not r:
            continue
        n_, a_, vn, va = _area_share(c, f, r, [k])
        whole, inside = coverage(c, f, r)
        rows.append((f, r, a_, va, 100 * a_ / va, 100 * inside / whole))
    if len(rows) < 2:
        return []
    txt = '; '.join(f'{c.fname(f)}: {pct(s)} ({km2(a_)} of {km2(va)}, {r.edition} {r.tile})' for f, r, a_, va, s, cov in rows)
    part = [f'{c.fname(f)} ({pct(cov)} of its boundary area)' for f, r, a_, va, s, cov in rows if cov < 99.5]
    out = [Fact(f'Mapped {_cls(c, k)} shares of the valid mapped area: {txt}.', rows[0][1].src.sid, c.rloc(rows[0][1], f'class {k}, boundary mask') + '; ' +
                c.rloc(rows[1][1], f'class {k}, boundary mask'), must=[pct(x[4]) for x in rows], keep=True)]
    out.append(Fact('No: this does not prove which whole city is greener. '
                    + (f'The mapped cells cover only part of the boundary for {listing(part)}, ' if part else '')
                    + f'{_cls(c, k)} is one map class rather than all vegetation, and both are map labels, not a field survey.', c.bsrc.sid, f'{c.bsrc.name}, geometries', keep=True))
    return out


@skill
def class_area_share(c: Ctx):
    if not (_has(c.low, r'what area', r'what percentage', r'what share', r'how much area') and c.classes_named()):
        return []
    f = c.city()
    r = c.raster_for(f) if f else None
    if not r:
        return []
    k = c.classes_named()[0]
    n_, a_, vn, va = _area_share(c, f, r, [k])
    return [Fact(f'In the {r.edition} window, {km2(a_)} inside the {c.fname(f)} boundary is labelled {_cls(c, k)} ({thousands(n_)} cells), i.e. {pct(100 * a_ / va)} of '
                 f'the {km2(va)} valid mapped area, with water included in the total.', r.src.sid, c.rloc(r, f'class {k}, boundary mask'),
                 must=[km2(a_), pct(100 * a_ / va), km2(va)], keep=True)]


# ================================================================= deux éditions
def _pair_ctx(c):
    f = c.city()
    if not f:
        return None
    pr = c.pair_for(f)
    return (f, *pr) if pr else None


@skill
def alignment(c: Ctx):
    if not _has(c.low, r'resampl', r'be aligned', r'align them'):
        return []
    p = _pair_ctx(c)
    if not p:
        return []
    f, r0, r1 = p
    win = ''
    if c.deriv:
        ws = {d.get('key', ''): d.get('window') for d in c.deriv[1]['derivations']}
        w0 = next((w for k, w in ws.items() if k and k in r0.name), None)
        w1 = next((w for k, w in ws.items() if k and k in r1.name), None)
        if w0 and w0 == w1:
            win = f' The derivation record gives both crops the same source window (col_off {w0["col_off"]}, row_off {w0["row_off"]}, {w0["width"]} × {w0["height"]} cells).'
    out = [Fact(f'No resampling is needed: {r0.name} and {r1.name} have the same {r0.t.width} × {r0.t.height} grid, the same origin '
                f'({r0.t.gt[0]:.6f}, {r0.t.gt[3]:.6f}) and the same 1/{round(1 / r0.t.gt[1])}-degree cell size, so they align cell for cell.' + win,
                r0.src.sid, c.rloc(r0, 'geotransform') + '; ' + c.rloc(r1, 'geotransform'), keep=True)]
    g = c.note_fact(f'The change of algorithm ({r0.version} to {r1.version}) does not prevent alignment; it means a label change can reflect the method as well as the '
                    'landscape.', r'Different classification algorithms')
    if g:
        out.append(g)
    return out


@skill
def fair_gain(c: Ctx):
    if not _has(c.low, r'fair to say', r'actual tree cover', r'really gain'):
        return []
    p = _pair_ctx(c)
    if not p:
        return []
    f, r0, r1 = p
    k = c.code(r'tree')
    a0 = c.stats(f, r0).get(k, [0, 0.0])[1]
    a1 = c.stats(f, r1).get(k, [0, 0.0])[1]
    out = [Fact(f'No: mapped {_cls(c, k)} rises from {km2(a0)} in the {r0.edition} map to {km2(a1)} in the {r1.edition} map ({"+" if a1 >= a0 else "-"}{km2(abs(a1 - a0))}), '
                f'but the two editions come from different classification algorithms ({r0.version} and {r1.version}).', r1.src.sid,
                c.rloc(r0, f'class {k}') + '; ' + c.rloc(r1, f'class {k}'), must=[km2(a0), km2(a1), km2(abs(a1 - a0))], keep=True)]
    g = c.note_fact('The source notes state that a change in map labels between these editions can reflect either the landscape or the method, so the difference is '
                    'not evidence of actual tree growth in one year.', r'reflect either')
    if g:
        out.append(g)
    return out


@skill
def gains_losses(c: Ctx):
    if not (_has(c.low, r'newly') and _has(c.low, r'stopped', r'lost', r'no longer')):
        return []
    p = _pair_ctx(c)
    if not p:
        return []
    f, r0, r1 = p
    k = c.code(r'tree')
    ps = c.pairs(f, r0, r1)
    nod = {r0.t.nodata, r1.t.nodata} - {None}
    gn = sum(v[0] for (a, b), v in ps.items() if a != k and b == k and a not in nod)
    ga = sum(v[1] for (a, b), v in ps.items() if a != k and b == k and a not in nod)
    ln = sum(v[0] for (a, b), v in ps.items() if a == k and b != k and b not in nod)
    la = sum(v[1] for (a, b), v in ps.items() if a == k and b != k and b not in nod)
    n0 = c.stats(f, r0).get(k, [0, 0.0])[0]
    n1 = c.stats(f, r1).get(k, [0, 0.0])[0]
    match = gn - ln == n1 - n0
    return [Fact(f'On jointly valid cells, {thousands(gn)} cells are newly labelled {_cls(c, k)} in the {r1.edition} map ({km2(ga)}) and {thousands(ln)} cells stopped '
                 f'being {_cls(c, k)} ({km2(la)}).', r1.src.sid, c.rloc(r0, 'cell-by-cell') + '; ' + c.rloc(r1, 'cell-by-cell'), must=[thousands(gn), thousands(ln)], keep=True),
            Fact(f'Their balance, {thousands(gn)} − {thousands(ln)} = {"+" if gn >= ln else "-"}{thousands(abs(gn - ln))}, '
                 + (f'matches the net change in {_cls(c, k)} cells ({thousands(n1)} − {thousands(n0)}), because no cell is nodata in either map.' if match else
                    f'differs from the net change in {_cls(c, k)} cells ({thousands(n1)} − {thousands(n0)} = {thousands(n1 - n0)}) because of nodata cells.'),
                 r1.src.sid, c.rloc(r1, f'class {k}, boundary mask'), must=[thousands(abs(gn - ln)), thousands(n1), thousands(n0)], keep=True)]


@skill
def transition(c: Ctx):
    ks = c.classes_named()
    if not (len(ks) >= 2 and _has(c.low, r'move from', r'from .* to ', r'turn')):
        return []
    p = _pair_ctx(c)
    if not p:
        return []
    f, r0, r1 = p
    a, b = ks[0], ks[1]
    n_, ar = c.pairs(f, r0, r1).get((a, b), [0, 0.0])
    return [Fact(f'On the aligned maps, {thousands(n_)} cells inside the {c.fname(f)} boundary change from {_cls(c, a)} in the {r0.edition} map to {_cls(c, b)} in the '
                 f'{r1.edition} map, an area of {km2(ar)}.', r1.src.sid, c.rloc(r0, f'class {a}') + '; ' + c.rloc(r1, f'class {b}'), must=[thousands(n_), km2(ar)], keep=True),
            Fact('This is a change of map label between two editions made with different algorithms, not observed tree removal or new construction.', r1.src.sid,
                 c.rloc(r1, 'tag algorithm_version'), keep=True)]


@skill
def different_share(c: Ctx):
    if not _has(c.low, r'different label', r'changed label', r'label changes'):
        return []
    p = _pair_ctx(c)
    if not p:
        return []
    f, r0, r1 = p
    ps = c.pairs(f, r0, r1)
    nod = {r0.t.nodata, r1.t.nodata} - {None}
    jn = sum(v[0] for (a, b), v in ps.items() if a not in nod and b not in nod)
    dn = sum(v[0] for (a, b), v in ps.items() if a not in nod and b not in nod and a != b)
    ja = sum(v[1] for (a, b), v in ps.items() if a not in nod and b not in nod)
    da = sum(v[1] for (a, b), v in ps.items() if a not in nod and b not in nod and a != b)
    return [Fact(f'{thousands(dn)} of the {thousands(jn)} jointly valid cells inside the {c.fname(f)} boundary have a different label in the {r1.edition} map, i.e. '
                 f'{pct(100 * dn / jn)} of the cells ({km2(da)} of {km2(ja)}, {pct(100 * da / ja)} by area).', r1.src.sid,
                 c.rloc(r0, 'cell-by-cell') + '; ' + c.rloc(r1, 'cell-by-cell'), must=[thousands(dn), thousands(jn), pct(100 * dn / jn)], keep=True)]


@skill
def edition_change(c: Ctx):
    if not (_has(c.low, r'edition', r'older') and _has(c.low, r'larger', r'smaller', r'change', r'difference')):
        return []
    p = _pair_ctx(c)
    k = (c.classes_named() or [c.code(r'tree')])[0]
    if not p or k is None:
        return []
    f, r0, r1 = p
    a0 = c.stats(f, r0).get(k, [0, 0.0])[1]
    a1 = c.stats(f, r1).get(k, [0, 0.0])[1]
    return [Fact(f'Mapped {_cls(c, k)} within the {c.fname(f)} boundary is {km2(a1)} in the {r1.edition} edition against {km2(a0)} in the {r0.edition} edition: '
                 f'{"larger" if a1 >= a0 else "smaller"} by {km2(abs(a1 - a0))}, i.e. {pct(100 * abs(a1 - a0) / a0)} of the older figure.', r1.src.sid,
                 c.rloc(r0, f'class {k}, boundary mask') + '; ' + c.rloc(r1, f'class {k}, boundary mask'), must=[km2(a1), km2(a0), km2(abs(a1 - a0)), pct(100 * abs(a1 - a0) / a0)],
                 keep=True)]


# ordre d'essai : documents, puis deux éditions, puis emprises, puis une ville et une édition
_ORDER = ['tiff_date', 'boundary_year', 'value_code', 'confidence', 'road_length', 'per_resident', 'walk_to_park',
          'transition', 'alignment', 'fair_gain', 'gains_losses', 'different_share', 'edition_change',
          'vector_coverage', 'missing_tile', 'two_shares', 'rectangle_total',
          'naive_area', 'tree_cells', 'canopy_label', 'historical_label', 'builtup_roof', 'water_in_out', 'class_group', 'how_green', 'class_present',
          'class_area_share']
SKILLS.sort(key=lambda fn: _ORDER.index(fn.__name__))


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
            f.must = [re.sub(r'[^\d.,-]', '', str(m)) for m in f.must if re.search(r'\d', str(m))]
        if got:
            used.append(fn.__name__)
            for f in got:
                if f.text and f.sid and all(f.text != g.text for g in facts):
                    facts.append(f)
            break
    return facts, used
