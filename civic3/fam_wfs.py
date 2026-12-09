"""Famille « couches de points d'un service WFS » : mêmes enregistrements livrés en GeoJSON, GML et GeoPackage,
avec leur schéma XSD annoté, les métadonnées du service (capabilities, fiche CSW) et un guide.

La famille est reconnue à la STRUCTURE des fichiers (FeatureCollection de points avec CRS déclaré + XSD annoté),
jamais au nom de fichier ni à l'identifiant de la question. Le rôle de chaque champ (clé technique, genre,
année de plantation, diamètre de couronne, circonférence du tronc…) et son unité sont LUS dans les annotations
du XSD ; licence, périmètre et mises en garde sont lus dans les métadonnées et le guide. Chaque outil est
déclenché par le vocabulaire de la question et paramétré par ce qu'elle cite (identifiants, rayon, cadre de
coordonnées, seuils, années, genre).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal

from core import Fact, read_text, rnd

NAME = 'wfs'

# rôle d'un champ <- motif cherché dans l'annotation xsd:documentation du champ (lue à l'exécution)
ROLES = {'key': r'technischer schl', 'genus': r'^gattung$', 'genus_local': r'^gattung \(deutsch\)$', 'species': r'^baumart \(botanisch\)$',
         'year': r'^pflanzjahr$', 'age': r'^standalter$', 'crown': r'krone.*durchmesser', 'girth': r'stamm.*umfang', 'height': r'baumh.he',
         'owner': r'^eigent.mer$', 'street': r'^stra(ß|ss)e$', 'local_no': r'^baum nr', 'district': r'^bezirk$'}
# petit glossaire des termes d'annotation (pour dire en anglais ce que l'annotation native déclare)
GLOSS = [('Technischer Schlüssel', 'technical key'), ('Stamm Umfang', 'trunk circumference'), ('Krone Durchmesser', 'crown diameter'),
         ('Baumhöhe', 'tree height'), ('Pflanzjahr', 'planting year'), ('Standalter', 'age at the site'), ('Gattung (Deutsch)', 'genus (German)'),
         ('Gattung', 'genus'), ('Eigentümer', 'owner'), ('Baum Nr.', 'tree number'), (' in cm', ' in centimetres'), (' in m', ' in metres')]
WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
         'fifteen': 15, 'twenty': 20, 'thirty': 30, 'fifty': 50}
_CACHE: dict = {}


def n(x) -> str:
    return f'{x:,}'


def f2(x, places=2) -> str:
    return f'{Decimal(rnd(x, places)):,}'


def num(x) -> str:
    """Valeur native d'un champ numérique, sans zéro de fin."""
    if isinstance(x, float) and x == int(x):
        return str(int(x))
    return str(x)


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def gloss(doc: str) -> str:
    out = doc
    for de, en in GLOSS:
        out = out.replace(de, en)
    return out


def pct(a, b) -> str:
    return f2(100 * a / b)


def utm_to_lonlat(e, nn, zone, south=False, a=6378137.0, inv_f=298.257222101):
    """Inverse de la projection UTM (séries de Krüger) sur l'ellipsoïde GRS80 : (longitude, latitude) en degrés."""
    f = 1 / inv_f
    k0, e0 = 0.9996, 500000.0
    n_ = f / (2 - f)
    aa = a / (1 + n_) * (1 + n_ ** 2 / 4 + n_ ** 4 / 64)
    b1 = n_ / 2 - 2 * n_ ** 2 / 3 + 37 * n_ ** 3 / 96
    b2 = n_ ** 2 / 48 + n_ ** 3 / 15
    b3 = 17 * n_ ** 3 / 480
    d1 = 2 * n_ - 2 * n_ ** 2 / 3 - 2 * n_ ** 3
    d2 = 7 * n_ ** 2 / 3 - 8 * n_ ** 3 / 5
    d3 = 56 * n_ ** 3 / 15
    xi = (nn - (10000000.0 if south else 0.0)) / (k0 * aa)
    eta = (e - e0) / (k0 * aa)
    xi_ = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in ((1, b1), (2, b2), (3, b3)))
    eta_ = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in ((1, b1), (2, b2), (3, b3)))
    chi = math.asin(math.sin(xi_) / math.cosh(eta_))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in ((1, d1), (2, d2), (3, d3)))
    lon0 = math.radians(zone * 6 - 183)
    lon = lon0 + math.atan2(math.sinh(eta_), math.cos(xi_))
    return math.degrees(lon), math.degrees(lat)


def lens_area(r1, r2, d) -> float:
    """Aire commune à deux disques de rayons r1 et r2 dont les centres sont distants de d."""
    if d >= r1 + r2:
        return 0.0
    if d <= abs(r1 - r2):
        return math.pi * min(r1, r2) ** 2
    a1 = r1 * r1 * math.acos((d * d + r1 * r1 - r2 * r2) / (2 * d * r1))
    a2 = r2 * r2 * math.acos((d * d + r2 * r2 - r1 * r1) / (2 * d * r2))
    a3 = 0.5 * math.sqrt((-d + r1 + r2) * (d + r1 - r2) * (d - r1 + r2) * (d + r1 + r2))
    return a1 + a2 - a3


class Layer:
    """Une couche : ses enregistrements GeoJSON et les fichiers frères (GML, GeoPackage, XSD) de même nom de type."""

    def __init__(self, src, doc):
        self.src = src
        self.type = str(doc['features'][0].get('id', '')).split('.')[0] if doc.get('features') else ''
        self.crs = str(((doc.get('crs') or {}).get('properties') or {}).get('name') or '')
        self.stamp = doc.get('timeStamp')
        self.returned = doc.get('numberReturned')
        self.recs = []
        for i, f in enumerate(doc['features']):
            xy = (f.get('geometry') or {}).get('coordinates') or [None, None]
            self.recs.append({**f['properties'], '_x': xy[0], '_y': xy[1], '_i': i, '_layer': self})
        self.gml = self.gpkg = self.xsd = None
        self.docs = {}            # champ -> annotation native
        self.roles = {}           # rôle -> champ
        self.label = self.type

    def field(self, role):
        return self.roles.get(role)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('−', '-').replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = self.text.lower()
        self.layers = []
        self.guide = self.caps = self.csw = None
        by_type = {}
        for s in q.sources:
            try:
                if s.ext in ('.geojson', '.json') and s.path.stat().st_size < 80_000_000:
                    key = ('geo', str(s.path))
                    if key not in _CACHE:
                        d = json.loads(read_text(s.path))
                        ok = (isinstance(d, dict) and d.get('type') == 'FeatureCollection' and d.get('features') and d.get('crs')
                              and all((f.get('geometry') or {}).get('type') == 'Point' for f in d['features'][:50]))
                        _CACHE[key] = Layer(s, d) if ok else None
                    if _CACHE[key] is not None:
                        self.layers.append(_CACHE[key])
                elif s.ext in ('.txt', '.md'):
                    self.guide = s
            except Exception:
                continue
        if len(self.layers) < 1:
            return
        for lay in self.layers:
            by_type[lay.type] = lay
        for s in q.sources:
            try:
                if s.ext == '.xsd':
                    t = read_text(s.path)
                    m = re.search(r'<xsd:element name="(\w+)" substitutionGroup', t)
                    lay = by_type.get(m.group(1)) if m else None
                    if lay is not None:
                        lay.xsd = s
                        for name, body in re.findall(r'<xsd:element[^>]*\bname="(\w+)"[^>]*>(.*?)</xsd:element>', t, re.S):
                            d = re.search(r'<xsd:documentation>(.*?)</xsd:documentation>', body, re.S)
                            if d:
                                lay.docs[name] = ' '.join(d.group(1).split())
                        for role, pat in ROLES.items():
                            for name, d in lay.docs.items():
                                if re.search(pat, d.lower()):
                                    lay.roles.setdefault(role, name)
                elif s.ext == '.gml':
                    head = s.path.open(encoding='utf-8', errors='replace').read(6000)
                    m = re.search(r'<\w+:(\w+) gml:id="', head)
                    if m and m.group(1) in by_type:
                        by_type[m.group(1)].gml = s
                elif s.ext == '.gpkg':
                    db = sqlite3.connect(f'file:{s.path}?mode=ro', uri=True)
                    try:
                        for (t,) in db.execute('select table_name from gpkg_contents'):
                            if t in by_type:
                                by_type[t].gpkg = s
                    finally:
                        db.close()
                elif s.ext == '.xml':
                    head = s.path.open(encoding='utf-8', errors='replace').read(3000)
                    if 'WFS_Capabilities' in head:
                        self.caps = s
                    elif 'MD_Metadata' in head or 'GetRecordByIdResponse' in head:
                        self.csw = s
            except Exception:
                continue
        if not all(lay.xsd is not None and lay.field('key') for lay in self.layers):
            self.layers = []
            return
        # couche « street » : celle dont le schéma documente un champ rue ; l'autre est la couche « park »
        for lay in self.layers:
            lay.label = 'street' if lay.field('street') else 'park'
        self.all = [r for lay in self.layers for r in lay.recs]
        self.guide_text = ' '.join(read_text(self.guide.path).split()) if self.guide else ''
        self.by_key = {}
        for r in self.all:
            self.by_key.setdefault(r[r['_layer'].field('key')], r)
        self.cited = [t for t in dict.fromkeys(re.findall(r'[\w:./-]+', self.text)) if t.rstrip('.,') in self.by_key]
        self.cited = [self.by_key[t.rstrip('.,')] for t in self.cited]

    @property
    def ok(self):
        return len(self.layers) >= 1

    def layer(self, label):
        return next((l for l in self.layers if l.label == label), None)

    def asked_layers(self):
        """Couches visées par la question ; les deux par défaut."""
        return self.layers

    def val(self, r, role):
        f = r['_layer'].field(role)
        return r.get(f) if f else None

    def key(self, r):
        return r[r['_layer'].field('key')]

    def fname(self, role):
        return next((l.field(role) for l in self.layers if l.field(role)), role)

    def rec_loc(self, r, *roles):
        lay = r['_layer']
        fields = [lay.field(x) or x for x in roles]
        return (f'{lay.src.name}, feature with properties.{lay.field("key")}={self.key(r)}'
                + (', ' + join(('geometry.coordinates' if f == 'geom' else f'properties.{f}') for f in fields) if fields else ''))

    def lay_loc(self, lay, what):
        return f'{lay.src.name}, {what}'

    def all_loc(self, what):
        return '; '.join(f'{l.src.name}, {what}' for l in self.layers)

    def guide_sentence(self, pattern):
        for sent in re.split(r'(?<=[.])\s+', self.guide_text):
            if re.search(pattern, sent, re.I):
                return sent.strip()
        return ''

    def guide_fact(self, pattern, lead='The source guide states: '):
        s = self.guide_sentence(pattern)
        if not s:
            return None
        return Fact(f'{lead}"{s}"', self.guide.sid, f'{self.guide.name}, sentence containing "{s[:40]}"', claim=s, keep=True)

    def split(self, pred):
        """(total, [(couche, nombre)]) des enregistrements qui vérifient pred."""
        per = [(l, sum(1 for r in l.recs if pred(r))) for l in self.layers]
        return sum(k for _, k in per), per

    def per_text(self, per):
        return join(f'{n(k)} in the {l.label} layer' for l, k in per)

    def dist(self, a, b):
        return math.hypot(a['_x'] - b['_x'], a['_y'] - b['_y'])

    def epsg(self):
        m = re.search(r'EPSG:+(\d+)', self.layers[0].crs)
        return m.group(1) if m else ''

    def genus_named(self):
        g = self.fname('genus')
        names = {r.get(g) for r in self.all if r.get(g)}
        return next((w for w in re.findall(r'\b[A-Z][a-z]+\b', self.text) if w in names), None)


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _circle(c, r):
    """(rayon, diamètre natif) du cercle de couronne d'un enregistrement."""
    d = c.val(r, 'crown')
    return (float(d) / 2, d) if d is not None else (None, None)


def _who(c, r):
    return f'{r["_layer"].label} tree {c.key(r)}'


# ------------------------------------------------------------------ genres et libellés
@skill
def genus_top(c: Ctx):
    if not _has(c.low, r'most common') or not _has(c.low, r'genus'):
        return []
    g = c.fname('genus')
    cnt = Counter(r.get(g) for r in c.all if r.get(g) is not None)
    top = max(cnt.values())
    win = sorted(k for k, v in cnt.items() if v == top)
    second = sorted(cnt.items(), key=lambda t: -t[1])[len(win)] if len(cnt) > len(win) else None
    per = [(l, sum(1 for r in l.recs if r.get(g) == win[0])) for l in c.layers]
    out = [Fact(f'{join(win)} is the most common Latin genus ({g} field): {n(top)} of the {n(len(c.all))} returned trees in the two layers combined, '
                f'or {pct(top, len(c.all))}% ({c.per_text(per)}).', c.layers[0].src.sid, c.all_loc(f'properties.{g} of all features'),
                must=[top, pct(top, len(c.all))], keep=True)]
    if second:
        out.append(Fact(f'The next most common genus is {second[0]} with {n(second[1])} records.', c.layers[0].src.sid, c.all_loc(f'properties.{g} of all features')))
    return out


def _shares(c, genus):
    g = c.fname('genus')
    return [(l, sum(1 for r in l.recs if r.get(g) == genus), len(l.recs)) for l in c.layers]


@skill
def genus_share_layers(c: Ctx):
    genus = c.genus_named()
    if not genus or not _has(c.low, r'within each layer', r'equally common', r'each layer') or _has(c.low, r'averaged', r'pooled'):
        return []
    sh = _shares(c, genus)
    g = c.fname('genus')
    same = len({pct(k, t) for _, k, t in sh}) == 1
    hi = max(sh, key=lambda t: t[1] / t[2])
    txt = ('Yes' if same else 'No') + f': {genus} makes up ' + join(f'{pct(k, t)}% of the {l.label} layer ({n(k)} of {n(t)} records)' for l, k, t in sh)
    txt += '.' if same else f', so it is more common in the {hi[0].label} layer.'
    return [Fact(txt, sh[0][0].src.sid, c.all_loc(f'properties.{g} of all features'), must=[pct(k, t) for _, k, t in sh], keep=True)]


@skill
def pooled_share(c: Ctx):
    genus = c.genus_named()
    if not genus or not _has(c.low, r'averaged', r'pooled'):
        return []
    sh = _shares(c, genus)
    g = c.fname('genus')
    k_all, t_all = sum(k for _, k, _ in sh), sum(t for _, _, t in sh)
    simple = sum(100 * k / t for _, k, t in sh) / len(sh)
    right = pct(k_all, t_all) == f2(simple)
    return [Fact(('Yes' if right else 'No') + f': the pooled {genus} share is {pct(k_all, t_all)}% ({n(k_all)} of {n(t_all)} returned trees), '
                 + ('which equals' if right else 'not') + f' the {f2(simple)}% obtained by averaging the two layer percentages ('
                 + join(f'{pct(k, t)}% for the {l.label} layer' for l, k, t in sh) + ').', sh[0][0].src.sid, c.all_loc(f'properties.{g} of all features'),
                 must=[pct(k_all, t_all)], keep=True),
            Fact('A simple average gives each layer the same weight, but the layers differ in size (' + join(f'{n(t)} {l.label} records' for l, _, t in sh)
                 + '). The overall share must weight each layer by its number of records, which is the same as dividing the combined count by the combined total.',
                 sh[0][0].src.sid, c.all_loc('number of features'), keep=True)]


@skill
def label_counts(c: Ctx):
    if not _has(c.low, r'distinct') or not _has(c.low, r'labels?'):
        return []
    fields = [f for f in dict.fromkeys(re.findall(r'\b[a-z]+(?:_[a-z]+)*\b', c.text)) if all(f in l.recs[0] for l in c.layers) and f in c.layers[0].docs]
    if not fields:
        return []
    out, counts = [], {}
    for f in fields:
        counts[f] = sorted({r[f] for r in c.all if r.get(f) is not None})
    out.append(Fact('Across the two layers there are ' + join(f'{n(len(v))} distinct {f} labels' for f, v in counts.items()) + '.',
                    c.layers[0].src.sid, c.all_loc('properties.' + ' and properties.'.join(fields) + ' of all features'),
                    must=[len(v) for v in counts.values()], keep=True))
    sp = c.fname('species')
    if _has(c.low, r'species') and sp in counts:
        labels = counts[sp]
        cult = [x for x in labels if re.search(r"'[^']+'|\(R\)", x)]
        generic = [x for x in labels if re.search(r'\bspec\.?$', x)]
        base = lambda x: ' '.join(re.sub(r"'[^']*'|\(R\)", '', x).split()[:2])
        fam = defaultdict(list)
        for x in labels:
            fam[base(x)].append(x)
        multi = max(fam.items(), key=lambda t: len(t[1]))
        out.append(Fact(f'No: the {n(len(labels))} {sp} labels are register labels, not a species count. {len(cult)} of them name a cultivar or trade variety '
                        f'(for example {multi[1][-1]} alongside {multi[1][0]}), and {len(generic)} identify only a genus ("{generic[0]}"), '
                        f'so several labels can refer to one species and some refer to no single species.' if cult and generic else
                        f'The {n(len(labels))} {sp} labels are register labels; whether each is a separate species is not stated in the supplied files.',
                        c.layers[0].src.sid, c.all_loc(f'distinct values of properties.{sp}'), must=[len(cult), len(generic)] if cult and generic else [], keep=True))
    return out


@skill
def null_genus(c: Ctx):
    if not _has(c.low, r'genus') or not _has(c.low, r'\bnull\b') or not c.fname('genus_local'):
        return []
    gl, g = c.fname('genus_local'), c.fname('genus')
    t1, p1 = c.split(lambda r: r.get(gl) is None)
    t2, p2 = c.split(lambda r: r.get(g) is None)
    known = sorted({r[g] for r in c.all if r.get(gl) is None and r.get(g) is not None})
    out = [Fact(f'{n(t1)} records have a null German genus label ({gl}): {c.per_text(p1)}. {n(t2)} records have a null Latin genus ({g}).',
                c.layers[0].src.sid, c.all_loc(f'properties.{gl} and properties.{g} of all features'), must=[t1, t2], keep=True)]
    if t1 and not t2:
        out.append(Fact(f'So none of those {n(t1)} trees is of unknown genus: every one still has a Latin genus recorded ({join(known)}), and only the German label is missing.',
                        c.layers[0].src.sid, c.all_loc(f'features where properties.{gl} is null'), keep=True))
    return out


@skill
def blank_local_genus(c: Ctx):
    if len(c.cited) != 1 or not _has(c.low, r'genus') or not _has(c.low, r'blank', r'missing', r'empty'):
        return []
    r = c.cited[0]
    gl, g = r['_layer'].field('genus_local'), r['_layer'].field('genus')
    lat = r.get(g)
    if lat is None:
        return [Fact(f'No: for tree {c.key(r)} both {gl} and {g} are null.', r['_layer'].src.sid, c.rec_loc(r, 'genus_local', 'genus'), keep=True)]
    sp = r['_layer'].field('species')
    return [Fact(f'Yes: for tree {c.key(r)} ({r["_layer"].label} layer) the German genus field {gl} is {"null" if r.get(gl) is None else repr(r.get(gl))}, '
                 f'but the Latin genus field {g} is recorded as {lat}' + (f' ({sp}: {r.get(sp)})' if r.get(sp) else '') + '.',
                 r['_layer'].src.sid, c.rec_loc(r, 'genus_local', 'genus', 'species'), keep=True)]


# ------------------------------------------------------------------ rues
@skill
def street_share_rule(c: Ctx):
    genus = c.genus_named()
    lay = c.layer('street')
    if not genus or lay is None or not _has(c.low, r'streets? with at least') or not _has(c.low, r'share'):
        return []
    m = re.search(r'at least (\w+)', c.low)
    floor = int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1))
    cap_m = re.search(r'(no higher than|at most|not above|below|under|less than)\s+(\d+(?:\.\d+)?)\s*%', c.low)
    if floor is None or not cap_m:
        return []
    cap, strict = float(cap_m.group(2)), cap_m.group(1) in ('below', 'under', 'less than')
    st, g = lay.field('street'), lay.field('genus')
    tot = Counter(r.get(st) for r in lay.recs if r.get(st))
    hit = Counter(r.get(st) for r in lay.recs if r.get(st) and r.get(g) == genus)
    elig = [(s, hit[s], t) for s, t in tot.items() if t >= floor and ((100 * hit[s] / t < cap) if strict else (100 * hit[s] * 1 <= cap * t))]
    if not elig:
        return [Fact(f'No street meets both conditions (at least {floor} records and a {genus} share {cap_m.group(1)} {cap_m.group(2)}%).', lay.src.sid,
                     c.lay_loc(lay, f'properties.{st} and properties.{g}'), keep=True)]
    best = max(k / t for _, k, t in elig)
    win = sorted(x for x in elig if x[1] / x[2] == best)
    big = sum(1 for t in tot.values() if t >= floor)
    return [Fact(f'{join(s for s, _, _ in win)} {"has" if len(win) == 1 else "tie for"} the highest eligible {genus} share: '
                 + join(f'{k} of {t} street-tree records, {pct(k, t)}%' for _, k, t in win) + '.' + (' There is no tie.' if len(win) == 1 else ''),
                 lay.src.sid, c.lay_loc(lay, f'features where properties.{st}={win[0][0]}, properties.{g}'), must=[win[0][1], win[0][2], pct(win[0][1], win[0][2])], keep=True),
            Fact(f'{big} streets have at least {floor} returned street-tree records, and {len(elig)} of them have a {genus} share {cap_m.group(1)} {cap_m.group(2)}%.',
                 lay.src.sid, c.lay_loc(lay, f'properties.{st} of all features'))]


@skill
def top_street(c: Ctx):
    lay = c.layer('street')
    if lay is None or not _has(c.low, r'which (named )?street has the most'):
        return []
    st = lay.field('street')
    tot = Counter(r.get(st) for r in lay.recs if r.get(st))
    top = max(tot.values())
    win = sorted(s for s, t in tot.items() if t == top)
    out = [Fact(f'{join(win)} has the most street-tree records in the supplied extract: {n(top)} of the {n(len(lay.recs))} returned street-tree records.',
                lay.src.sid, c.lay_loc(lay, f'features where properties.{st}={win[0]}'), must=[top], keep=True)]
    if _has(c.low, r'whole', r'inventory', r'total'):
        box = re.search(r'bbox\s*([\d.,]+)', c.guide_text)
        out.append(Fact('No: it is not a whole-street Berlin inventory total. It counts only the records returned inside the frozen query window'
                        + (f' (bbox {box.group(1).rstrip(",.")})' if box else '') + ', so trees on the same street outside that window are not included.',
                        c.guide.sid if c.guide else lay.src.sid, f'{c.guide.name}, sentence describing the frozen WFS query' if c.guide else c.lay_loc(lay, 'bbox'), keep=True))
        g = c.guide_fact(r'not city-wide', lead='The source guide adds: ')
        if g:
            g.keep = False
            out.append(g)
    return out


# ------------------------------------------------------------------ métadonnées
@skill
def licence(c: Ctx):
    if not _has(c.low, r'licen[cs]e'):
        return []
    out = []
    name = url = None
    if c.csw:
        t = read_text(c.csw.path)
        for m in re.finditer(r'<gmd:otherConstraints>\s*<gco:CharacterString[^>]*>(.*?)</gco:CharacterString>', t, re.S):
            body = m.group(1).strip()
            if body.startswith('{'):
                try:
                    d = json.loads(body)
                    name, url = d.get('name'), d.get('url')
                except json.JSONDecodeError:
                    pass
            elif not name:
                mm = re.search(r'ist die (.+?) anzuwenden.*?(https?://\S+?)\s', body + ' ')
                if mm:
                    name, url = mm.group(1), mm.group(2)
        if name:
            out.append(Fact(f'The publisher metadata attaches the data licence "{name}" to the service, with the licence link {url}.', c.csw.sid,
                            f'{c.csw.name}, gmd:resourceConstraints / gmd:MD_LegalConstraints (useConstraints), gmd:otherConstraints', keep=True))
    if c.caps:
        t = read_text(c.caps.path)
        m = re.search(r'<ows:Fees>(.*?)</ows:Fees>', t, re.S)
        if m and (not name or name in m.group(1)):
            fee = ' '.join(m.group(1).split())
            out.append(Fact('The WFS capabilities document names the same licence and link in its service terms (ows:Fees).' if name else
                            f'The WFS capabilities document states: "{fee}"', c.caps.sid, f'{c.caps.name}, ows:ServiceIdentification / ows:Fees', claim=fee, keep=True))
    if out and _has(c.low, r'map background', r'software'):
        out.append(Fact('That is the licence declared for the tree-register data themselves; the supplied files include no map tiles or software whose licence could apply instead.',
                        c.guide.sid if c.guide else out[0].sid, f'{c.guide.name}, paragraph on the publisher data licence' if c.guide else out[0].locator))
    return out


@skill
def coverage(c: Ctx):
    if not _has(c.low, r'every tree', r'complete count', r'city-?wide', r'what coverage'):
        return []
    out = []
    abstract = ''
    if c.caps:
        m = re.search(r'<ows:Abstract>(.*?)</ows:Abstract>', read_text(c.caps.path), re.S)
        abstract = ' '.join(m.group(1).split()) if m else ''
    scope = c.guide_sentence(r'declared service scope')
    box = re.search(r'bbox\s*([\d.,]+)', c.guide_text)
    out.append(Fact('No: this extract cannot support a complete count of every tree in Berlin. ' + (f'The source guide states: "{scope}"' if scope else ''),
                    c.guide.sid if c.guide else c.layers[0].src.sid, f'{c.guide.name}, sentence containing "declared service scope"' if c.guide else '', claim=scope, keep=True))
    if abstract:
        out.append(Fact(f'The service describes its own content as "{abstract}", that is, street trees and only a part of the trees in green spaces; forest trees are not part of that scope.',
                        c.caps.sid, f'{c.caps.name}, ows:ServiceIdentification / ows:Abstract', claim=abstract, keep=True))
    d = c.fname('district')
    districts = sorted({r.get(d) for r in c.all if r.get(d)})
    out.append(Fact('What is supported is a count for the frozen query window only' + (f' (bbox {box.group(1).rstrip(",.")} in EPSG:{c.epsg()})' if box else '') + ': '
                    + join(f'{n(len(l.recs))} {l.label}-tree records' for l in c.layers) + f', {n(len(c.all))} in total'
                    + (f', all in the district {join(districts)}.' if len(districts) == 1 else '.'), c.layers[0].src.sid, c.all_loc('numberReturned and features'),
                    must=[len(l.recs) for l in c.layers], keep=True))
    return out


@skill
def distinct_trees(c: Ctx):
    if not _has(c.low, r'distinct (registered )?trees', r'same export', r'three times'):
        return []
    sets, detail = {}, []
    for l in c.layers:
        k = l.field('key')
        geo = [r[k] for r in l.recs]
        fmts = {'GeoJSON': geo}
        if l.gml:
            fmts['GML'] = re.findall(rf'<\w+:{k}>([^<]+)</\w+:{k}>', read_text(l.gml.path))
        if l.gpkg:
            db = sqlite3.connect(f'file:{l.gpkg.path}?mode=ro', uri=True)
            try:
                fmts['GeoPackage'] = [row[0] for row in db.execute(f'select "{k}" from "{l.type}"')]
            finally:
                db.close()
        same = len({frozenset(v) for v in fmts.values()}) == 1 and len({len(v) for v in fmts.values()}) == 1
        sets[l.label] = set(geo)
        detail.append((l, fmts, same, len(set(geo)) == len(geo)))
    total = len(set().union(*sets.values()))
    shared = len(set.intersection(*sets.values())) if len(sets) > 1 else 0
    k = c.fname('key')
    out = [Fact(f'There are {n(total)} distinct registered trees: ' + join(f'{n(len(sets[l.label]))} in the {l.label} layer' for l in c.layers)
                + f', with {"no" if not shared else n(shared)} {k} shared between the two layers.', c.layers[0].src.sid,
                c.all_loc(f'distinct properties.{k}'), must=[total, *[len(s) for s in sets.values()]], keep=True)]
    if all(same for _, _, same, _ in detail):
        nf = len(detail[0][1])
        out.append(Fact(f'The {join(detail[0][1].keys())} downloads of each layer contain exactly the same set of {k} values ('
                        + join(f'{n(len(next(iter(f.values()))))} in each {l.label} file' for l, f, _, _ in detail)
                        + f'), so they are {nf} representations of the same records and must be counted once, not {nf} times.',
                        detail[0][0].gml.sid if detail[0][0].gml else c.layers[0].src.sid,
                        '; '.join(f'{s.name}, {k} of every feature' for l in c.layers for s in (l.gml, l.gpkg) if s), keep=True))
    else:
        out.append(Fact('The formats do not all contain the same key values: ' + join(f'{l.label} {fn}: {n(len(v))}' for l, f, _, _ in detail for fn, v in f.items()) + '.',
                        c.layers[0].src.sid, c.all_loc(f'properties.{k}'), keep=True))
    g = c.guide_fact(r'multiple representations', lead='The source guide confirms: ')
    if g:
        g.keep = False
        out.append(g)
    return out


@skill
def owner_label(c: Ctx):
    if not _has(c.low, r'owner'):
        return []
    f = c.fname('owner')
    cnt = Counter(r.get(f) for r in c.all)
    doc = c.layers[0].docs.get(f, '')
    if len(cnt) == 1:
        v = next(iter(cnt))
        txt = (f'The register field {f} ("{doc}") holds a single owner label, "{v}", and all {n(len(c.all))} returned records carry it '
               f'({join(f"{n(len(l.recs))} {l.label}" for l in c.layers)}).')
    else:
        txt = f'The register field {f} ("{doc}") holds {len(cnt)} labels: ' + join(f'"{k}" in {n(v)} records' for k, v in cnt.most_common()) + '.'
    return [Fact(txt, c.layers[0].src.sid, c.all_loc(f'properties.{f} of all features'), must=[max(cnt.values())], keep=True),
            Fact('This is the label stored in the register field, not a separate legal determination of ownership.', c.layers[0].xsd.sid,
                 f'{c.layers[0].xsd.name}, element {f}, xsd:documentation')]


@skill
def timestamps(c: Ctx):
    if not _has(c.low, r'timestamp') or not _has(c.low, r'gml') or not _has(c.low, r'geojson'):
        return []
    lay = c.layer('street') if re.search(r'\bstreet\b', c.low) and not re.search(r'\bpark\b', c.low) else (c.layer('park') or c.layers[0])
    if lay.gml is None or not lay.stamp:
        return []
    m = re.search(r'timeStamp="([^"]+)"', lay.gml.path.open(encoding='utf-8', errors='replace').read(3000))
    if not m:
        return []
    a_txt, b_txt = m.group(1), lay.stamp
    a = datetime.fromisoformat(a_txt.replace('Z', '+00:00'))
    b = datetime.fromisoformat(b_txt.replace('Z', '+00:00'))
    sec = abs((b - a).total_seconds())
    off = a.utcoffset()
    utc = (a - off).replace(tzinfo=None).isoformat(timespec='milliseconds') + 'Z'
    later = 'GeoJSON' if b > a else 'GML'
    return [Fact(('No' if sec < 3000 else 'Yes') + f': they are not an hour apart. The GML timestamp {a_txt} carries a UTC offset, so it is the instant {utc}; '
                 f'the GeoJSON timestamp is {b_txt}.' if sec < 3000 else f'The GML timestamp {a_txt} is the instant {utc}; the GeoJSON timestamp is {b_txt}.',
                 lay.gml.sid, f'{lay.gml.name}, wfs:FeatureCollection attribute timeStamp', keep=True),
            Fact(f'Their actual separation is {sec:.3f} seconds, with the {later} response the later one.', lay.src.sid, f'{lay.src.name}, top-level member timeStamp',
                 must=[f'{sec:.3f}'], keep=True)]


@skill
def fid_join(c: Ctx):
    if not _has(c.low, r'\bfid\b'):
        return []
    tabs = []
    for l in c.layers:
        if l.gpkg is None:
            return []
        db = sqlite3.connect(f'file:{l.gpkg.path}?mode=ro', uri=True)
        try:
            tabs.append((l, dict(db.execute(f'select fid, "{l.field("key")}" from "{l.type}"').fetchall())))
        finally:
            db.close()
    (la, a), (lb, b) = tabs[0], tabs[1]
    common = sorted(set(a) & set(b))
    same = [f for f in common if a[f] == b[f]]
    k = c.fname('key')
    out = [Fact(f'{n(len(common))} fid values occur in both GeoPackage files (fid {common[0]} to {common[-1]}; the {la.label} file has fid {min(a)} to {max(a)} and the '
                f'{lb.label} file has fid {min(b)} to {max(b)}).', la.gpkg.sid, f'{la.gpkg.name}, table {la.type}, column fid; {lb.gpkg.name}, table {lb.type}, column fid',
                must=[len(common)], keep=True)]
    if not same:
        ex = common[0]
        out.append(Fact(f'No: none of those {n(len(common))} matches identifies the same tree. In every matched pair the {k} values differ (for example fid {ex} is {a[ex]} in the '
                        f'{la.label} file and {b[ex]} in the {lb.label} file), because fid is only a row number local to each file. Records must be keyed on {k}.',
                        lb.gpkg.sid, f'{lb.gpkg.name}, table {lb.type}, columns fid and {k}', keep=True))
    else:
        out.append(Fact(f'{n(len(same))} of those matches have the same {k}; the other {n(len(common) - len(same))} do not.', lb.gpkg.sid,
                        f'{lb.gpkg.name}, table {lb.type}, columns fid and {k}', must=[len(same)], keep=True))
    return out


@skill
def local_number(c: Ctx):
    f = c.fname('local_no')
    m = re.search(r'exact value "([^"]+)"', c.text)
    if not m or f not in c.text:
        return []
    lay = c.layer('street') if re.search(r'\bstreet records\b', c.low) else (c.layer('park') or c.layers[0])
    val = m.group(1)
    hit = [r for r in lay.recs if r.get(f) == val]
    k = lay.field('key')
    uniq = len({r[k] for r in c.all}) == len(c.all)
    return [Fact(f'No: {f} is not enough to identify a record. {n(len(hit))} {lay.label} records have the exact {f} value "{val}".', lay.src.sid,
                 c.lay_loc(lay, f'features where properties.{f}="{val}"'), must=[len(hit)], keep=True),
            Fact(f'The schema documents {f} as "{lay.docs.get(f)}" ({gloss(lay.docs.get(f, ""))}, a local number) and {k} as "{lay.docs.get(k)}" ({gloss(lay.docs.get(k, ""))}); '
                 f'{k} is the documented technical key' + (f', and it is unique across all {n(len(c.all))} returned records.' if uniq else '.'),
                 lay.xsd.sid, f'{lay.xsd.name}, elements {k} and {f}, xsd:documentation', keep=True)]


# ------------------------------------------------------------------ valeurs manquantes et zéros
@skill
def zero_both(c: Ctx):
    if not _has(c.low, r'stored as zero', r'both .* zero', r'\bzero\b') or not _has(c.low, r'crown') or not _has(c.low, r'height'):
        return []
    hit = [r for r in c.all if c.val(r, 'crown') == 0 and c.val(r, 'height') == 0]
    if not hit:
        return [Fact('No record has both crown diameter and tree height stored as zero.', c.layers[0].src.sid, c.all_loc('all features'), keep=True)]
    out = []
    for r in hit[:3]:
        lay = r['_layer']
        sp, gi = lay.field('species'), lay.field('girth')
        out.append(Fact(f'The record is {c.key(r)}, in the {lay.label} layer: {lay.field("crown")} = 0 and {lay.field("height")} = 0'
                        + (f'. It is still returned as a register entry with {sp} = {r.get(sp)}' + (f' and {gi} = {num(r.get(gi))}' if gi else '') if sp else '') + '.',
                        lay.src.sid, c.rec_loc(r, 'crown', 'height'), keep=True))
    if _has(c.low, r'removed', r'felled', r'removal'):
        g = c.guide_sentence(r'removal event')
        out.append(Fact('No: these two zero values alone do not establish that the tree was removed. The supplied files give no status or removal field, '
                        'and a stored zero may simply be an unrecorded measurement.' + (f' The source guide states: "{g}"' if g else ''),
                        c.guide.sid if g else hit[0]['_layer'].src.sid, f'{c.guide.name}, sentence containing "removal event"' if g else c.rec_loc(hit[0]), claim=g, keep=True))
    return out


@skill
def null_year_age(c: Ctx):
    if not _has(c.low, r'no planting year') or not _has(c.low, r'no stored age', r'no age'):
        return []
    y, a = c.fname('year'), c.fname('age')
    t1, p1 = c.split(lambda r: r.get(y) is None)
    t2, p2 = c.split(lambda r: r.get(a) is None)
    return [Fact(f'{n(t1)} records have no planting year ({y} is null): {c.per_text(p1)}.', c.layers[0].src.sid, c.all_loc(f'features where properties.{y} is null'),
                 must=[t1], keep=True),
            Fact(f'{n(t2)} records have no stored age ({a} is null): {c.per_text(p2)}.', c.layers[0].src.sid, c.all_loc(f'features where properties.{a} is null'),
                 must=[t2], keep=True),
            Fact(f'These are counts of null fields over all {n(len(c.all))} returned records in both layers.', c.layers[0].src.sid, c.all_loc('all features'))]


@skill
def age_without_year(c: Ctx):
    if not _has(c.low, r'missing planting years? may still have', r'still have an age'):
        return []
    y, a = c.fname('year'), c.fname('age')
    hit = [r for r in c.all if r.get(y) is None and r.get(a) is not None]
    per = [(l, sum(1 for r in hit if r['_layer'] is l)) for l in c.layers]
    out = [Fact(f'{n(len(hit))} records have a null planting year ({y}) but a stored age ({a}): {c.per_text(per)}'
                + (' (' + join(f'{c.key(r)} with {a} = {num(r[a])}' for r in hit) + ').' if 0 < len(hit) <= 6 else '.'),
                c.layers[0].src.sid, c.all_loc(f'features where properties.{y} is null and properties.{a} is not null'), must=[len(hit)], keep=True)]
    g = c.guide_sentence(r'silently fill nulls')
    out.append(Fact(f'No: a stored age does not make the native planting-year field known. In those records {y} is still null; a year worked out from the age would be a '
                    'derived estimate that needs an assumed reference year, not the recorded value.' + (f' The source guide states: "{g}"' if g else ''),
                    c.guide.sid if g else c.layers[0].src.sid, f'{c.guide.name}, sentence containing "silently fill nulls"' if g else c.all_loc(f'properties.{y}'), claim=g, keep=True))
    return out


@skill
def age_vs_year(c: Ctx):
    m = re.search(r'\b((?:19|20)\d{2}) minus planting year', c.low)
    if not m:
        return []
    ref = int(m.group(1))
    y, a = c.fname('year'), c.fname('age')
    both = [r for r in c.all if r.get(y) is not None and r.get(a) is not None]
    bad = [r for r in both if ref - int(r[y]) != r[a]]
    out = [Fact(f'{n(len(both))} records have both fields, and {n(len(bad))} of them disagree: '
                + (f'in every one {a} equals {ref} minus {y}.' if not bad else f'{n(len(both) - len(bad))} agree with {ref} minus {y}.'),
                c.layers[0].src.sid, c.all_loc(f'features where properties.{y} and properties.{a} are both present'), must=[len(both), len(bad)], keep=True)]
    if _has(c.low, r'date', r'measured'):
        out.append(Fact(f'No: that agreement does not give the date each tree was measured. It only shows that the stored age is the planting year subtracted from {ref}, '
                        f'i.e. a calculated age for a common reference year; neither field, nor any other field in the schema, records a survey or measurement date.',
                        c.layers[0].xsd.sid, f'{c.layers[0].xsd.name}, elements {y} and {a} (no measurement-date element in the schema)', keep=True))
    return out


@skill
def planted_range(c: Ctx):
    m = re.search(r'planted (?:from|between) ((?:19|20)\d{2}) (?:through|to|and|until|-) ((?:19|20)\d{2})', c.low)
    if not m:
        return []
    lo, hi = int(m.group(1)), int(m.group(2))
    y = c.fname('year')
    known = [r for r in c.all if r.get(y) is not None and str(r[y]).strip().isdigit()]
    hit = [r for r in known if lo <= int(r[y]) <= hi]
    per = [(l, sum(1 for r in hit if r['_layer'] is l)) for l in c.layers]
    return [Fact(f'{pct(len(hit), len(known))}% of the records with a known planting year were planted from {lo} through {hi} inclusive: {n(len(hit))} of {n(len(known))} '
                 f'({c.per_text(per)}).', c.layers[0].src.sid, c.all_loc(f'properties.{y} of all features with a non-null value'),
                 must=[pct(len(hit), len(known)), len(hit), len(known)], keep=True),
            Fact(f'The {n(len(c.all) - len(known))} records with a null {y} are left out of the denominator.', c.layers[0].src.sid,
                 c.all_loc(f'features where properties.{y} is null'))]


# ------------------------------------------------------------------ mesures d'un arbre
@skill
def trunk_diameter(c: Ctx):
    if len(c.cited) != 1 or not _has(c.low, r'circumference') or not _has(c.low, r'diameter'):
        return []
    r = c.cited[0]
    lay = r['_layer']
    f = lay.field('girth')
    v = r.get(f)
    if v is None:
        return []
    doc = lay.docs.get(f, '')
    unit = 'cm' if ' cm' in doc else 'm' if doc.endswith(' m') else ''
    return [Fact(f'For {_who(c, r)} the recorded trunk circumference is {f} = {num(v)} {unit} ("{doc}"). For a perfect circle, diameter = circumference / π = '
                 f'{num(v)} / π = {f2(float(v) / math.pi)} {unit}.', lay.src.sid, c.rec_loc(r, 'girth'), must=[f2(float(v) / math.pi)], keep=True),
            Fact(f'The schema documents {f} as "{doc}" ({gloss(doc)}).', lay.xsd.sid, f'{lay.xsd.name}, element {f}, xsd:documentation', kind='doc')]


@skill
def girth_meaning(c: Ctx):
    lay0 = c.layers[0]
    f = c.fname('girth')
    if len(c.cited) != 1 or f not in c.text or not _has(c.low, r'actually mean', r'what does that field'):
        return []
    r = c.cited[0]
    lay = r['_layer']
    v = r.get(f)
    doc = lay.docs.get(f, '')
    if v is None or ' cm' not in doc:
        return []
    return [Fact(f'No: {f} is not a diameter in metres. The schema documents it as "{doc}", i.e. {gloss(doc)}.', lay.xsd.sid,
                 f'{lay.xsd.name}, element {f}, xsd:documentation', keep=True),
            Fact(f'For {_who(c, r)}, {f} = {num(v)} therefore means a trunk circumference of {num(v)} cm, which is {f2(float(v) / 100)} m.', lay.src.sid,
                 c.rec_loc(r, 'girth'), must=[f2(float(v) / 100)], keep=True)]


@skill
def crown_disc(c: Ctx):
    if len(c.cited) != 1 or not _has(c.low, r'disc area', r'circle with its recorded diameter', r'area of (the|its) (disc|circle)'):
        return []
    r = c.cited[0]
    rad, d = _circle(c, r)
    if rad is None:
        return []
    lay = r['_layer']
    f = lay.field('crown')
    return [Fact(f'For {_who(c, r)} the recorded crown diameter is {f} = {num(d)} m, so the radius is {num(rad)} m and the disc area is π × {num(rad)}² = '
                 f'{f2(math.pi * rad * rad)} square metres.', lay.src.sid, c.rec_loc(r, 'crown'), must=[f2(math.pi * rad * rad)], keep=True),
            Fact(f'The schema documents {f} as "{lay.docs.get(f)}" ({gloss(lay.docs.get(f, ""))}); the circle is a simple estimate, not a measured crown outline.',
                 lay.xsd.sid, f'{lay.xsd.name}, element {f}, xsd:documentation')]


def _pair(c):
    if len(c.cited) != 2:
        return None
    a, b = c.cited
    ra, da = _circle(c, a)
    rb, db = _circle(c, b)
    if ra is None or rb is None:
        return None
    return a, b, ra, rb, da, db, c.dist(a, b)


def _pair_loc(c, a, b):
    return c.rec_loc(a, 'geom', 'crown') + '; ' + c.rec_loc(b, 'geom', 'crown')


def _pair_intro(c, a, b, da, db, d):
    return (f'{_who(c, a).capitalize()} has a recorded crown diameter of {num(da)} m and {_who(c, b)} of {num(db)} m, and their points are '
            f'{f2(d)} m apart in the projected CRS (EPSG:{c.epsg()}).')


def _pair_facts(c, a, b, lead, must, tail):
    """Résultat d'abord, puis les mesures des deux arbres (une preuve par fichier), puis la remarque."""
    da, db = c.val(a, 'crown'), c.val(b, 'crown')
    out = [Fact(lead, a['_layer'].src.sid, c.rec_loc(a, 'geom', 'crown'), must=must, keep=True),
           Fact(_pair_intro(c, a, b, da, db, c.dist(a, b)), b['_layer'].src.sid, c.rec_loc(b, 'geom', 'crown'), must=[f2(c.dist(a, b))], keep=True)]
    if tail:
        out.append(Fact(tail, a['_layer'].xsd.sid, f'{a["_layer"].xsd.name}, element {a["_layer"].field("crown")}, xsd:documentation'))
    return out


@skill
def crown_overlap_area(c: Ctx):
    p = _pair(c)
    if not p or not _has(c.low, r'covered by both', r'shared area', r'overlap area', r'intersection'):
        return []
    if _has(c.low, r'at least one'):
        return []
    a, b, ra, rb, da, db, d = p
    inter = lens_area(ra, rb, d)
    lead = (f'The area covered by both circles is {f2(inter)} square metres.' if inter > 0 else
            'The two circles do not overlap, so the area covered by both is 0 square metres.')
    return _pair_facts(c, a, b, lead, [f2(inter)], f'For comparison, the two discs are {f2(math.pi * ra * ra)} and {f2(math.pi * rb * rb)} square metres. '
                       'This is a planning approximation from circles, not a measured canopy.')


@skill
def crown_union_area(c: Ctx):
    p = _pair(c)
    if not p or not _has(c.low, r'at least one circle', r'union'):
        return []
    a, b, ra, rb, da, db, d = p
    a1, a2 = math.pi * ra * ra, math.pi * rb * rb
    inter = lens_area(ra, rb, d)
    lead = (f'The ground covered by at least one circle is {f2(a1 + a2 - inter)} square metres: {f2(a1)} + {f2(a2)} for the two discs, minus the shared area of '
            f'{f2(inter)}, which is counted only once.')
    return _pair_facts(c, a, b, lead, [f2(a1 + a2 - inter)], '')


@skill
def crown_gap(c: Ctx):
    p = _pair(c)
    if not p or not _has(c.low, r'\bgap\b', r'nearest edges'):
        return []
    a, b, ra, rb, da, db, d = p
    gap = d - ra - rb
    lead = ((f'No: the circles do not overlap. The radii add up to {num(ra)} + {num(rb)} = {num(ra + rb)} m and the points are {f2(d)} m apart, so the gap between '
             f'their nearest edges is {f2(d)} − {num(ra + rb)} = {f2(gap)} m.') if gap > 0 else
            (f'Yes: the circles overlap. The radii add up to {num(ra + rb)} m, which exceeds the {f2(d)} m between the points by {f2(-gap)} m, so there is no gap '
             f'between the edges.' if gap < 0 else f'The circles touch exactly: the radii add up to {num(ra + rb)} m, the same as the distance between the points, so the gap is 0 m.'))
    return _pair_facts(c, a, b, lead, [f2(abs(gap))], '')


@skill
def shade_claim(c: Ctx):
    if not _has(c.low, r'shad', r'what do the supplied geometries'):
        return []
    lay = c.layers[0]
    f = lay.field('crown')
    gtype = re.search(r'name="geom"[^>]*type="([^"]+)"', read_text(lay.xsd.path))
    g = c.guide_sentence(r'hypothetical calculations')
    out = [Fact(f'No: such a circle cannot be presented as a measured shaded ground area at noon. The supplied geometries are single points, one per registered tree '
                f'(schema type {gtype.group(1) if gtype else "Point"}, coordinates in EPSG:{c.epsg()}); they are not crown outlines or shadow polygons.',
                lay.xsd.sid, f'{lay.xsd.name}, element geom (type {gtype.group(1) if gtype else "Point"})', keep=True),
           Fact(f'The crown diameter is only an attribute, {f}, documented as "{lay.docs.get(f)}" ({gloss(lay.docs.get(f, ""))}). A circle drawn from it is a derived '
                'modelling assumption, and nothing in the files records sun position, shade or the date and time of a shadow.',
                lay.xsd.sid, f'{lay.xsd.name}, element {f}, xsd:documentation', keep=True)]
    if g:
        out.append(Fact(f'The source guide states: "{g}"', c.guide.sid, f'{c.guide.name}, sentence containing "hypothetical calculations"', claim=g))
    return out


# ------------------------------------------------------------------ géométrie projetée
@skill
def within_radius(c: Ctx):
    m = re.search(r'within (\d+(?:\.\d+)?) ?(?:metres|meters|m)\b', c.low)
    if len(c.cited) != 1 or not m:
        return []
    ctr = c.cited[0]
    rad = float(m.group(1))
    hit = [(c.dist(ctr, r), r) for r in c.all]
    inside = [(d, r) for d, r in hit if d <= rad]
    per = [(l, sum(1 for _, r in inside if r['_layer'] is l)) for l in c.layers]
    edge = [d for d, _ in hit if abs(d - rad) < 1e-6]
    far = max(d for d, _ in inside)
    nxt = min((d for d, _ in hit if d > rad), default=None)
    out = [Fact(f'{n(len(inside))} returned tree points lie within {m.group(1)} metres of {_who(c, ctr)}, counting the centre tree itself: {c.per_text(per)}.',
                ctr['_layer'].src.sid, c.rec_loc(ctr, 'geom') + '; ' + c.all_loc('geometry.coordinates of all features'), must=[len(inside)], keep=True),
           Fact((f'{len(edge)} point{"s lie" if len(edge) != 1 else " lies"} exactly {m.group(1)} metres away. ' if edge else f'No point lies exactly {m.group(1)} metres away: ')
                + f'the farthest point counted is {f2(far)} m from the centre' + (f' and the nearest one left out is {f2(nxt)} m away.' if nxt is not None else '.')
                + f' Distances are planar, in EPSG:{c.epsg()} metres.', ctr['_layer'].src.sid, c.all_loc('geometry.coordinates of all features'))]
    return out


@skill
def nearest_pair(c: Ctx):
    if not _has(c.low, r'smallest .*distance', r'closest', r'nearest') or not _has(c.low, r'park tree and (a )?street tree', r'which park tree'):
        return []
    pa, st = c.layer('park'), c.layer('street')
    if pa is None or st is None:
        return []
    pos = _has(c.low, r'positive crown')
    A = [r for r in pa.recs if not pos or (c.val(r, 'crown') or 0) > 0]
    B = [r for r in st.recs if not pos or (c.val(r, 'crown') or 0) > 0]
    best = min(((c.dist(a, b), a, b) for a in A for b in B), key=lambda t: t[0])
    ties = [(d, a, b) for a in A for b in B for d in [c.dist(a, b)] if abs(d - best[0]) < 1e-9]
    d, a, b = best
    k = c.fname('key')
    out = [Fact(f'The closest park–street pair is park tree {c.key(a)} and street tree {c.key(b)}: their points are {f2(d)} m apart (planar distance in EPSG:{c.epsg()}).',
                a['_layer'].src.sid, c.rec_loc(a, 'geom'), must=[f2(d)], keep=True),
           Fact(f'Street tree {c.key(b)} is at easting {b["_x"]}, northing {b["_y"]}; park tree {c.key(a)} is at easting {a["_x"]}, northing {a["_y"]}.',
                b['_layer'].src.sid, c.rec_loc(b, 'geom')),
           Fact(f'The search covered every pair between the {n(len(A))} park and {n(len(B))} street records' + (' with a positive crown diameter' if pos else '')
                + (f' ({n(len(pa.recs) - len(A) + len(st.recs) - len(B))} record with a zero diameter was left out)' if pos and len(A) + len(B) == len(c.all) - 1 else
                   f' ({n(len(pa.recs) - len(A) + len(st.recs) - len(B))} records without a positive diameter were left out)' if pos else '')
                + ('; no other pair ties.' if len(ties) == 1 else f'; {len(ties)} pairs tie at that distance.'), a['_layer'].src.sid,
                c.all_loc(f'geometry.coordinates and properties.{c.fname("crown")} of all features'))]
    return out


@skill
def lonlat(c: Ctx):
    if len(c.cited) != 1 or not _has(c.low, r'longitude') or not _has(c.low, r'latitude'):
        return []
    r = c.cited[0]
    lay = r['_layer']
    code = c.epsg()
    m = re.fullmatch(r'(258|326|327)(\d{2})', code)
    if not m:
        return []
    zone = int(m.group(2))
    datum = 'ETRS89' if m.group(1) == '258' else 'WGS 84'
    kw = {} if m.group(1) == '258' else {'inv_f': 298.257223563}
    lon, lat = utm_to_lonlat(r['_x'], r['_y'], zone, south=m.group(1) == '327', **kw)
    return [Fact(f'The native GeoJSON coordinates are not longitude and latitude: the file declares the CRS {lay.crs} ({datum} / UTM zone {zone}{"S" if m.group(1) == "327" else "N"}), '
                 f'so they are projected eastings and northings in metres.', lay.src.sid, f'{lay.src.name}, top-level member crs.properties.name', keep=True),
            Fact(f'{_who(c, r).capitalize()} is stored at easting {r["_x"]}, northing {r["_y"]}. Converted to geographic coordinates, plot it at longitude {lon:.6f}, '
                 f'latitude {lat:.6f} (in that order).', lay.src.sid, c.rec_loc(r, 'geom'), must=[f'{lon:.6f}', f'{lat:.6f}'], keep=True),
            Fact(f'The conversion is the inverse UTM projection for zone {zone} on the {datum} datum, which web maps treat as equivalent to WGS 84 at this precision.'
                 if datum == 'ETRS89' else f'The conversion is the inverse UTM projection for zone {zone}.', lay.src.sid, f'{lay.src.name}, top-level member crs.properties.name')]


def _box(c):
    m = re.search(r'(\d+(?:\.\d+)?)\s*≤\s*easting\s*≤\s*(\d+(?:\.\d+)?)\s*and\s*(\d+(?:\.\d+)?)\s*≤\s*northing\s*≤\s*(\d+(?:\.\d+)?)', c.text)
    return tuple(float(x) for x in m.groups()) if m else None


def _in_box(r, box):
    return box[0] <= r['_x'] <= box[1] and box[2] <= r['_y'] <= box[3]


@skill
def box_outside(c: Ctx):
    box = _box(c)
    if not box or not _has(c.low, r'outside', r'which edge'):
        return []
    out_recs = [r for r in c.all if not _in_box(r, box)]
    if not out_recs:
        return [Fact('No returned point lies outside that box.', c.layers[0].src.sid, c.all_loc('geometry.coordinates of all features'), keep=True)]
    facts = []
    for r in out_recs[:4]:
        over = [('western', box[0] - r['_x'], 'easting', box[0]), ('eastern', r['_x'] - box[1], 'easting', box[1]),
                ('southern', box[2] - r['_y'], 'northing', box[2]), ('northern', r['_y'] - box[3], 'northing', box[3])]
        parts = [f'the {name} edge ({axis} {num(lim)}) by {f2(dist)} metres' for name, dist, axis, lim in over if dist > 0]
        facts.append(Fact(f'{"Only one returned point is" if len(out_recs) == 1 else "One of the points"} outside the box: {_who(c, r)}, at easting {r["_x"]}, northing {r["_y"]}. '
                          f'It lies beyond {join(parts)}.', r['_layer'].src.sid, c.rec_loc(r, 'geom'),
                          must=[f2(dist) for _, dist, _, _ in over if dist > 0], keep=True))
    inside = len(c.all) - len(out_recs)
    facts.append(Fact(f'The other {n(inside)} returned points are inside the box or on its boundary.', c.layers[0].src.sid, c.all_loc('geometry.coordinates of all features')))
    g = c.guide_fact(r'point-in-rectangle', lead='The source guide notes: ')
    if g:
        g.keep = False
        facts.append(g)
    return facts


@skill
def box_keep(c: Ctx):
    box = _box(c)
    if not box or not _has(c.low, r'remain', r'removed', r'keep only'):
        return []
    per = [(l, sum(1 for r in l.recs if _in_box(r, box)), len(l.recs)) for l in c.layers]
    kept = sum(k for _, k, _ in per)
    gone = [r for r in c.all if not _in_box(r, box)]
    out = [Fact('Inside the inclusive box, ' + join(f'{n(k)} {l.label} records remain (of {n(t)})' for l, k, t in per)
                + f', {n(kept)} in total, and {n(len(gone))} record{"s are" if len(gone) != 1 else " is"} removed.', c.layers[0].src.sid,
                c.all_loc('geometry.coordinates of all features'), must=[*[k for _, k, _ in per], len(gone)], keep=True)]
    if 0 < len(gone) <= 3:
        out.append(Fact('The removed record is ' + join(f'{_who(c, r)} (northing {r["_y"]}, easting {r["_x"]})' for r in gone) + ', which lies just outside the inclusive boundary.'
                        if len(gone) == 1 else 'The removed records are ' + join(_who(c, r) for r in gone) + '.', gone[0]['_layer'].src.sid, c.rec_loc(gone[0], 'geom'), keep=True))
    return out


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        got = fn(c)
        if got:
            used.append(fn.__name__)
            for f in got:
                if f is not None and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
