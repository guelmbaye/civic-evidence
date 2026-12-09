"""Famille « tuile LiDAR (LAS/LAZ), grilles pédagogiques et métadonnées » (itération 17).

Reconnue à la STRUCTURE : un fichier dont l'en-tête commence par « LASF ». Seul l'en-tête public et les VLR sont lus
(bibliothèque standard ; la compression LAZ des points n'est pas décodée) : version, format, nombre d'enregistrements,
comptes par numéro de retour, échelles, extrêmes X/Y/Z, WKT du système de coordonnées. Les grilles pédagogiques sont des
GeoTIFF flottants (lus par `rastdoc`) ; la grille « minimum » est reconnue à la structure (cellules valides incluses dans
celles de l'autre grille, valeurs inférieures ou égales). Métadonnées XML (rngdates, altdatum), fiche catalogue
(publicationDate) et guide de lecture complètent. Facteur du pied d'arpentage lu dans le contexte. Bibliothèque standard.
"""
from __future__ import annotations

import json
import re
import struct
from decimal import Decimal, ROUND_HALF_UP

import lazdoc
import rastdoc
from core import Fact, read_text

NAME = 'lidar'
_CACHE: dict = {}


def dec(x, d=2):
    return f'{Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def th(k):
    return f'{int(k):,}'


def low(s):
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


class Las:
    def __init__(self, src):
        self.src = src
        with open(src.path, 'rb') as f:
            h = f.read(375)
            if h[:4] != b'LASF':
                raise ValueError('pas un LAS')
            self.version = (h[24], h[25])
            hsize, off, nvlr = struct.unpack('<HIIx', h[94:105])[0], struct.unpack('<I', h[96:100])[0], struct.unpack('<I', h[100:104])[0]
            fmt = h[104]
            self.fmt, self.compressed = fmt & 0x3F, bool(fmt & 0x80)
            self.scale = struct.unpack('<3d', h[131:155])
            mx, nx, my, ny, mz, nz = struct.unpack('<6d', h[179:227])
            self.min, self.max = (nx, ny, nz), (mx, my, mz)
            legacy_n = struct.unpack('<I', h[107:111])[0]
            legacy_ret = struct.unpack('<5I', h[111:131])
            if self.version >= (1, 4) and len(h) >= 375:
                self.n = struct.unpack('<Q', h[247:255])[0] or legacy_n
                self.by_return = struct.unpack('<15Q', h[255:375])
            else:
                self.n, self.by_return = legacy_n, legacy_ret
            f.seek(hsize)
            self.wkt = ''
            self.vlrs = []
            for _ in range(nvlr):
                vh = f.read(54)
                if len(vh) < 54:
                    break
                uid, rid, ln = vh[2:18].rstrip(b'\0').decode('latin-1'), struct.unpack('<H', vh[18:20])[0], struct.unpack('<H', vh[20:22])[0]
                body = f.read(ln)
                self.vlrs.append((uid, rid))
                if uid == 'LASF_Projection' and rid == 2112:
                    self.wkt = body.rstrip(b'\0').decode('latin-1')
        del off

    def crs_parts(self):
        """(nom horizontal, code EPSG, unité), (nom vertical, code EPSG, unité) lus dans le WKT."""
        w = self.wkt

        def part(tag):
            m = re.search(tag + r'\["([^"]+)"', w)
            if not m:
                return None
            i, depth = m.start(), 0
            for j in range(i, len(w)):
                if w[j] == '[':
                    depth += 1
                elif w[j] == ']':
                    depth -= 1
                    if depth == 0:
                        seg = w[i:j + 1]
                        break
            else:
                seg = w[i:]
            auth = re.findall(r'AUTHORITY\["EPSG","(\d+)"\]', seg)
            unit = re.findall(r'UNIT\["([^"]+)"', seg)
            u = unit[-1] if unit else ''
            return m.group(1), (auth[-1] if auth else ''), {'US survey foot': 'US survey feet', 'foot': 'feet', 'metre': 'metres'}.get(u, u)
        return part('PROJCS'), part('VERT_CS')


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.ctx = q.context or ''
        self.las = None
        for s in q.sources:
            if s.ext in ('.las', '.laz'):
                key = ('las', str(s.path))
                if key not in _CACHE:
                    try:
                        _CACHE[key] = Las(s)
                    except (ValueError, OSError, struct.error):
                        _CACHE[key] = None
                self.las = _CACHE[key] or self.las
        if not self.las:
            return
        self.grids, self.xml, self.cat, self.guide = [], None, None, None
        for s in q.sources:
            if s.ext in ('.tif', '.tiff'):
                key = ('tif', str(s.path))
                if key not in _CACHE:
                    try:
                        t = rastdoc.Tiff(s.path)
                        _CACHE[key] = t if t.sfmt == 3 else None
                    except (ValueError, OSError, KeyError):
                        _CACHE[key] = None
                if _CACHE[key]:
                    self.grids.append((s, _CACHE[key]))
            elif s.ext == '.xml':
                self.xml = (s, read_text(s.path))
            elif s.ext == '.json':
                try:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and ('publicationDate' in d or 'title' in d):
                        self.cat = (s, d)
                except ValueError:
                    pass
            elif s.ext in ('.md', '.txt') and re.search(r'teaching|classification', read_text(s.path), re.I):
                if s.ext == '.md' or not self.guide:
                    self.guide = (s, read_text(s.path))
        m = re.search(r'(\d+)/(\d+) met', self.ctx)
        self.ft = int(m.group(1)) / int(m.group(2)) if m else 1200 / 3937

    @property
    def ok(self):
        # unités lues dans le WKT de l'en-tête : sans WKT, rien n'est affirmé sur les unités ni les conversions
        return self.las is not None and bool(self.las.wkt)

    # ------------------------------------------------ points LAS 1.4 décodés (itération 24)
    def pts(self):
        """(X, Y, Z, classe, drapeaux, retour | nombre << 4) des points, ou None si le schéma LAZ n'est pas pris en charge."""
        key = ('pts14', str(self.las.src.path))
        if key not in _CACHE:
            try:
                z = lazdoc.Laz(self.las.src.path)
                _CACHE[key] = (z, z.points14()) if z.supported14() else None
            except (ValueError, OSError, struct.error, NotImplementedError, IndexError):
                _CACHE[key] = None
        return _CACHE[key]

    def class_name(self, code):
        """Nom d'une classe dans la métadonnée XML (clascode / clasitem), sinon dans le guide (« 1 processed but unclassified; »)."""
        if self.xml:
            for m in re.finditer(r'<clascode>\s*(\d+)\s*</clascode>\s*<clasitem>\s*([^<]+?)\s*</clasitem>', self.xml[1]):
                if int(m.group(1)) == code:
                    return m.group(2), self.xml[0], 'lasclass'
        if self.guide:
            m = re.search(rf'(?:^|[;:])\s*{code}\s+([a-z][a-z ]+?)\s*(?=;|\.|$)', self.guide[1], re.I | re.M)
            if m:
                return m.group(1), self.guide[0], 'classification definitions'
        return None

    def hloc(self, what):
        return f'{self.las.src.name}, header {what}'

    def guide_sentence(self, pat):
        if not self.guide:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.])\s+', ' '.join(self.guide[1].split())) if re.search(pat, x, re.I)), '')

    def xml_tag(self, tag):
        if not self.xml:
            return ''
        m = re.search(rf'<{tag}>\s*([^<]+?)\s*</{tag}>', self.xml[1])
        return m.group(1) if m else ''

    # ------------------------------------------------ grilles pédagogiques
    def grid_stats(self):
        if len(self.grids) != 2:
            return None
        key = ('gstats',) + tuple(str(s.path) for s, _ in self.grids)
        if key in _CACHE:
            return _CACHE[key]
        (sa, ta), (sb, tb) = self.grids
        if ta.gt != tb.gt or (ta.width, ta.height) != (tb.width, tb.height):
            _CACHE[key] = None
            return None
        va = vb = both = only_b = only_a = 0
        a_le_b = True
        pairs = []
        mins_a, mins_b = [], []
        for (r0, ra), (_, rb) in zip(ta.bands(), tb.bands()):
            for x, y in zip(ra, rb):
                for p, q_ in zip(ta.values(x), tb.values(y)):
                    pa, pb = p == p, q_ == q_
                    va += pa
                    vb += pb
                    if pa and pb:
                        both += 1
                        pairs.append((p, q_))
                        a_le_b &= p <= q_
                    elif pa:
                        only_a += 1
                    elif pb:
                        only_b += 1
                    if pa:
                        mins_a.append(p)
                    if pb:
                        mins_b.append(q_)
        # la grille « minimum » est celle dont les cellules valides sont incluses dans l'autre, à valeurs inférieures ou égales
        if only_a == 0 and a_le_b:
            mn, mx, pr, lo, hi = (sa, ta), (sb, tb), pairs, mins_a, mins_b
        elif only_b == 0 and all(q_ <= p for p, q_ in pairs):
            mn, mx, pr, lo, hi = (sb, tb), (sa, ta), [(q_, p) for p, q_ in pairs], mins_b, mins_a
        else:
            _CACHE[key] = None
            return None
        out = {'min': mn, 'max': mx, 'pairs': pr, 'n_min': len(lo), 'n_max': len(hi), 'both': both, 'max_only': len(hi) - both,
               'min_lo': min(lo) if lo else None, 'max_hi': max(hi) if hi else None, 'max_lo': min(hi) if hi else None}
        _CACHE[key] = out
        return out


def applies(q) -> bool:
    # la famille ne couvre que les questions qu'un outil sait traiter : les autres gardent la baseline
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ================================================================= en-tête de la tuile
@skill
def record_count(c: Ctx):
    if not _has(c.low, r'how many point records', r'number of buildings', r'how many records are in'):
        return []
    L = c.las
    return [Fact(f'The tile header records {th(L.n)} point records (LAS {L.version[0]}.{L.version[1]}, point format {L.fmt}'
                 + (', LAZ-compressed).' if L.compressed else ').'), L.src.sid, c.hloc('number of point records'), must=[th(L.n)], keep=True),
            Fact('No: these are laser return records, not buildings; one building or tree produces many returns, so the count is not a number of buildings.',
                 L.src.sid, c.hloc('point data format'), keep=True)]


@skill
def first_returns(c: Ctx):
    if not (_has(c.low, r'first returns') and _has(c.low, r'share', r'count') and not _has(c.low, r'last return')):
        return []
    L = c.las
    k = L.by_return[0]
    return [Fact(f'{th(k)} of the {th(L.n)} records have return number 1 (first returns), i.e. {dec(100 * k / L.n)}% of all records in the tile.', L.src.sid,
                 c.hloc('number of points by return'), must=[th(k), dec(100 * k / L.n)], keep=True),
            Fact('This is a record statistic from the header counts, not a count of objects on the ground.', L.src.sid, c.hloc('number of points by return'),
                 keep=True)]


@skill
def density(c: Ctx):
    if not (_has(c.low, r'density') and _has(c.low, r'rectangle', r'extrema')):
        return []
    L = c.las
    dx, dy = L.max[0] - L.min[0], L.max[1] - L.min[1]
    m2 = dx * dy * c.ft * c.ft
    return [Fact(f'The recorded x/y extrema span {dec(dx)} × {dec(dy)} US survey feet (x {dec(L.min[0])} to {dec(L.max[0])}, y {dec(L.min[1])} to {dec(L.max[1])}), '
                 f'i.e. {dec(m2)} m²; {th(L.n)} records / {dec(m2)} m² = {dec(L.n / m2)} records per m².', L.src.sid, c.hloc('min/max X, Y; number of point records'),
                 must=[dec(m2), dec(L.n / m2)], keep=True),
            Fact('That is a mean over the bounding rectangle: records are returns, not pulses, and they are not spread uniformly across the area.', L.src.sid,
                 c.hloc('min/max X, Y'), keep=True)]


@skill
def highest_z(c: Ctx):
    if not _has(c.low, r'highest z', r'tallest'):
        return []
    L = c.las
    z = L.max[2]
    if 'survey feet' not in (c.las.crs_parts()[1] or ('', '', ''))[2].lower():
        return []
    out = [Fact(f'The header maximum Z is {dec(z)} US survey feet × {round(c.ft * 3937)}/3937 = {dec(z * c.ft)} m.', L.src.sid, c.hloc('max Z'), must=[dec(z * c.ft)],
                keep=True)]
    g = c.grid_stats()
    vert = c.las.crs_parts()[1]
    txt = (f'No: it is an elevation above {vert[0]}, not a height above ground' if vert else 'No: it is an elevation, not a height above ground')
    if g and g['max_hi'] is not None and g['max_hi'] < z:
        txt += (f', and no eligible record reaches it: the teaching maximum grid, which excludes withheld and class 7/18 records, peaks at {dec(g["max_hi"])} ft, '
                f'so the {dec(z)} ft record is withheld or noise.')
        out.append(Fact(txt, g['max'][0].sid, f'{g["max"][0].name}, maximum cell value', must=[dec(g['max_hi'])], keep=True))
    else:
        out.append(Fact(txt + '.', L.src.sid, c.hloc('WKT'), keep=True))
    return out


@skill
def lowest_z(c: Ctx):
    if not (_has(c.low, r'minimum elevation') and _has(c.low, r'negative', r'underground')):
        return []
    L = c.las
    z = L.min[2]
    if 'survey feet' not in (L.crs_parts()[1] or ('', '', ''))[2].lower():
        return []
    out = [Fact(f'The header minimum Z is {dec(z)} US survey feet ({dec(z * c.ft)} m).', L.src.sid, c.hloc('min Z'), must=[dec(z), dec(z * c.ft)], keep=True)]
    g = c.grid_stats()
    if g and g['min_lo'] is not None:
        out.append(Fact(f'It is not an eligible bare-earth return: the lowest class-2 value in the teaching minimum grid is {dec(g["min_lo"])} ft. The header does not '
                        'record which class holds the minimum, so check the point records before mapping it; classes 7 and 18 are the noise classes.', g['min'][0].sid,
                        f'{g["min"][0].name}, minimum cell value', must=[dec(g['min_lo'])], keep=True))
    out.append(Fact('No: a single extreme low return is not evidence of an underground structure.', L.src.sid, c.hloc('min Z'), keep=True))
    return out


@skill
def units(c: Ctx):
    if not (_has(c.low, r'\bunits?\b') and _has(c.low, r'longitude', r'latitude')):
        return []
    L = c.las
    h, v = L.crs_parts()
    if not h:
        return []
    return [Fact(f'The header WKT gives x and y in {h[2]} on {h[0]} (EPSG:{h[1]}), a projected system, and z in {v[2] if v else h[2]}'
                 + (f' ({v[0]}, EPSG:{v[1]}).' if v else '.'), L.src.sid, c.hloc('WKT VLR'), keep=True),
            Fact(f'No: raw x values of {dec(L.min[0])} to {dec(L.max[0])} and y values of {dec(L.min[1])} to {dec(L.max[1])} are projected coordinates, not degrees; they must '
                 'be transformed before use on a longitude/latitude map.', L.src.sid, c.hloc('min/max X, Y'), keep=True)]


@skill
def crs(c: Ctx):
    if not _has(c.low, r'coordinate system', r'vertical reference', r'epsg'):
        return []
    L = c.las
    h, v = L.crs_parts()
    if not (h and v):
        return []
    out = [Fact(f'Horizontal: {h[0]}, EPSG:{h[1]}, in {h[2]}. Vertical: {v[0]}, EPSG:{v[1]}, in {v[2]}.', L.src.sid, c.hloc('WKT VLR'), keep=True),
           Fact('The file stores them as one compound WKT (COMPD_CS), so record the two references separately rather than as a single EPSG code.', L.src.sid,
                c.hloc('WKT VLR'), keep=True)]
    if c.xml and c.xml_tag('altdatum'):
        out.append(Fact(f'The project metadata agrees: {c.xml_tag("horizdn")}, {c.xml_tag("altdatum")}, in {c.xml_tag("altunits")}.', c.xml[0].sid,
                        f'{c.xml[0].name}, horizdn; altdatum', keep=True))
    return out


@skill
def acquisition(c: Ctx):
    if not (_has(c.low, r'acquisition', r'survey') and _has(c.low, r'publish', r'catalogue')):
        return []
    b, e = c.xml_tag('begdate'), c.xml_tag('enddate')
    if not (b and e):
        return []
    fmt = lambda s: f'{s[:4]}-{s[4:6]}-{s[6:8]}'
    out = []
    if c.cat and c.cat[1].get('publicationDate'):
        out.append(Fact(f'No: {c.cat[1]["publicationDate"]} is the catalogue publication date, not the survey date.', c.cat[0].sid, f'{c.cat[0].name}, publicationDate',
                        keep=True))
    out.append(Fact(f'The project metadata gives the acquisition window as {fmt(b)} to {fmt(e)}.', c.xml[0].sid, f'{c.xml[0].name}, timeperd/rngdates', keep=True))
    return out


# ================================================================= grilles pédagogiques
def _cell_m2(c, g):
    t = g['max'][1]
    return abs(t.gt[1] * t.gt[5]) * c.ft * c.ft, abs(t.gt[1])


@skill
def grid_missing(c: Ctx):
    if not (_has(c.low, r'hectare') and _has(c.low, r'class-2', r'class 2')):
        return []
    g = c.grid_stats()
    if not g:
        return []
    cm2, side = _cell_m2(c, g)
    ha = g['max_only'] * cm2 / 1e4
    return [Fact(f'{th(g["max_only"])} cells have a maximum-grid value but no class-2 value; at {side:g} × {side:g} US survey feet = {dec(cm2, 4)} m² per cell, that is '
                 f'{dec(ha)} ha.', g['max'][0].sid, f'{g["max"][0].name}; {g["min"][0].name}, valid cells', must=[th(g['max_only']), dec(ha)], keep=True),
            Fact('No: a blank class-2 cell is NaN, meaning no eligible bare-earth return fell in it; it is missing, not a ground elevation of zero.', g['min'][0].sid,
                 f'{g["min"][0].name}, nodata NaN', keep=True)]


@skill
def grid_threshold(c: Ctx):
    m = re.search(r'at least (\d+(?:\.\d+)?) (?:us survey )?f', c.low)
    if not (m and _has(c.low, r'both')):
        return []
    g = c.grid_stats()
    if not g:
        return []
    thr = Decimal(m.group(1))
    n = sum(1 for lo, hi in g['pairs'] if Decimal(repr(hi)).quantize(Decimal('0.01')) - Decimal(repr(lo)).quantize(Decimal('0.01')) >= thr)
    return [Fact(f'{th(g["both"])} cells have both teaching-grid values; in {th(n)} of them maximum eligible Z minus minimum class-2 Z is at least {m.group(1)} US survey '
                 f'feet (values at 0.01-ft precision, missing ground not filled).', g['max'][0].sid, f'{g["max"][0].name}; {g["min"][0].name}, jointly valid cells',
                 must=[th(g['both']), th(n)], keep=True)]


@skill
def grid_label(c: Ctx):
    if not (_has(c.low, r'official') and _has(c.low, r'tree', r'inventory', r'terrain')):
        return []
    g = c.grid_stats()
    if not g:
        return []
    t = g['max'][1]
    out = [Fact(f'No: both grids are tagged "{t.meta.get("derivative", "")}" with interpolation "{t.meta.get("interpolation", "")}".', g['max'][0].sid,
                f'{g["max"][0].name}, GDAL metadata', keep=True)]
    s = c.guide_sentence(r'not official')
    m = re.search(r'(not (?:an )?official .+?)\.?$', s) if s else None
    if m:
        out.append(Fact(f'The reading guide states that they are {m.group(1)}; their difference is a per-cell range of eligible returns, not an individual-tree '
                        'height inventory.', c.guide[0].sid, f'{c.guide[0].name}, teaching grids', claim=s, keep=True))
    return out


@skill
def cell_area(c: Ctx):
    if not (_has(c.low, r'cell size') and _has(c.low, r'square met')):
        return []
    g = c.grid_stats()
    if not g:
        return []
    cm2, side = _cell_m2(c, g)
    return [Fact(f'The cell is {side:g} × {side:g} US survey feet (the grids keep the source units); with 1 ft = {round(c.ft * 3937)}/3937 m, that is {dec(side * c.ft, 4)} m '
                 f'per side and {dec(cm2)} m² per cell, not {dec(side * side, 0)} m².', g['max'][0].sid, f'{g["max"][0].name}, geotransform', must=[dec(cm2)], keep=True)]


# ================================================================= points décodés (itération 24)
def _class_mentions(t):
    return [int(v) for v in re.findall(r'class(?:ification)?[- ]?(\d{1,3})\b', t)]


@skill
def pt_screen(c: Ctx):
    codes = _class_mentions(c.low) + [int(v) for v in re.findall(r'\bor (\d{1,3})\b', c.low)]
    if not (_has(c.low, r'withheld') and codes and _has(c.low, r'removed', r'remain')):
        return []
    P = c.pts()
    if not P:
        return []
    z, (_, _, _, C, F, _) = P
    codes = sorted(set(codes))
    rem = w = noise = both = 0
    for cl, f in zip(C, F):
        a = f & 4
        b = cl in codes
        w += bool(a)
        noise += b
        if a or b:
            rem += 1
            both += bool(a and b)
    n = len(C)
    lab = '/'.join(str(k) for k in codes)
    out = [Fact(f'Dropping withheld or class {lab} records removes {th(rem)} of {th(n)} and leaves {th(n - rem)}.', c.las.src.sid,
                'point flags and classes', must=[th(rem), th(n - rem)], keep=True)]
    if both:
        tail = ' (every class ' + lab + ' record is also withheld)' if both == noise else ''
        out.append(Fact(f'No: withheld {th(w)} + class {lab} {th(noise)} = {th(w + noise)} counts the {th(both)} records that are both twice{tail}.',
                        c.las.src.sid, 'withheld bit and class', must=[th(w), th(noise), th(both)], keep=True))
    else:
        out.append(Fact(f'Yes: no record is both withheld and class {lab}, so withheld {th(w)} + class {lab} {th(noise)} = {th(rem)}.', c.las.src.sid,
                        'withheld bit and class', must=[th(w), th(noise)], keep=True))
    return out


@skill
def pt_class_z(c: Ctx):
    codes = _class_mentions(c.low)
    if not (codes and _has(c.low, r'minimum') and _has(c.low, r'maximum') and _has(c.low, r'elevation')):
        return []
    v = c.las.crs_parts()[1]
    if not (v and 'survey feet' in v[2].lower()):
        return []
    P = c.pts()
    if not P:
        return []
    z, (_, _, Z, C, _, _) = P
    code = codes[0]
    zs = [Z[i] for i in range(len(C)) if C[i] == code]
    if not zs:
        return []
    sz, oz = z.scale[2], z.off[2]
    lo, hi = min(zs) * sz + oz, max(zs) * sz + oz
    return [Fact(f'{th(len(zs))} class-{code} records; Z from {dec(lo)} to {dec(hi)} US survey feet, i.e. {dec(lo * c.ft)} to {dec(hi * c.ft)} m '
                 f'(1 ft = {round(c.ft * 3937)}/3937 m).', c.las.src.sid, f'class {code} points, Z', must=[th(len(zs)), dec(lo * c.ft), dec(hi * c.ft)], keep=True),
            Fact(f'Elevations are on {v[0]}, not heights above ground.', c.las.src.sid, c.hloc('WKT'), keep=True)]


@skill
def pt_first_last(c: Ctx):
    if not (_has(c.low, r'first and last returns?') and _has(c.low, r'once', r'adding', r'twice', r'double')):
        return []
    P = c.pts()
    if not P:
        return []
    RN = P[1][5]
    first = last = single = 0
    for v in RN:
        r, n = v & 15, v >> 4
        f = r == 1
        l_ = r == n
        first += f
        last += l_
        single += f and l_
    union = first + last - single
    return [Fact(f'First returns (return 1): {th(first)}; last returns (return = number of returns): {th(last)}; {th(single)} single returns are both.',
                 c.las.src.sid, 'return number, number of returns', must=[th(first), th(last), th(single)], keep=True),
            Fact(f'Each record once: {th(union)} records survive.', c.las.src.sid, 'return number, number of returns', must=[th(union)], keep=True),
            Fact(f'Adding the totals gives {th(first + last)}, counting the {th(single)} single returns twice.', c.las.src.sid, 'single returns',
                 must=[th(first + last)], keep=True)]


@skill
def pt_class_label(c: Ctx):
    codes = _class_mentions(c.low)
    if not (codes and _has(c.low, r'\btrees?\b', r'vegetation') and _has(c.low, r'how many', r'records')):
        return []
    P = c.pts()
    if not P:
        return []
    code = codes[0]
    k = P[1][3].count(code)
    out = [Fact(f'{th(k)} records have class {code}.', c.las.src.sid, f'class {code} points', must=[th(k)], keep=True)]
    nm = c.class_name(code)
    if nm and not re.search(r'veget|tree|canopy', nm[0], re.I):
        out.append(Fact(f'No: class {code} is "{nm[0]}" in the survey definitions, not a vegetation class, so it does not support calling them trees.',
                        nm[1].sid, f'{nm[1].name}, {nm[2]}', keep=True))
    return out


_ORDER = ['record_count', 'first_returns', 'density', 'highest_z', 'lowest_z', 'units', 'crs', 'acquisition', 'grid_missing', 'grid_threshold', 'grid_label',
          'cell_area', 'pt_screen', 'pt_class_z', 'pt_first_last', 'pt_class_label']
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
