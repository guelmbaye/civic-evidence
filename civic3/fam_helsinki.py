"""Famille « projection SQLite d'un graphe de ville » (CityGML + OpenStreetMap, export Neo4j) : tables
nodes(node_id, original_id, labels_json, properties_json), edges(edge_id, start_node_id, end_node_id,
relationship_type, properties_json) et projection_metadata.

Reconnue à la STRUCTURE (ces trois tables), jamais au nom de fichier. Les étiquettes sont comparées EXACTEMENT
(Building n'est ni OsmBuilding ni OsmFeature), les objets sont comptés par extrémités distinctes des liens, les
propriétés absentes restent absentes (jamais zéro). Les bâtiments, relations OSM, adresses, pourcentages,
puissances surfaciques, effectifs et valeurs de tag sont lus dans la question et son contexte. Les aires de toit
viennent des anneaux 3D (aire vectorielle, trous retirés), la pente de la normale du plan ; la conversion vers
WGS84 utilise la projection déclarée (EPSG:3873 à 3885 = ETRS-GK19 à GK31, EPSG:3067 = ETRS-TM35FIN).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from core import Fact, read_text

NAME = 'helsinki'
_CACHE: dict = {}
LABEL_WORDS = ('OsmRoad', 'OsmVegetation', 'OsmPOI', 'OsmBuilding', 'OsmFeature', 'Building')
# vocabulaire des attributs municipaux finnois de la source (libellés, pas des réponses)
FI_WORDS = {'eläintarha': 'zoo', 'kerroksia': 'number of storeys', 'valmistunut': 'completion date',
            'hoitoluokitus_viheralue': 'green-area maintenance class'}
PROTECTION_KEYS = ('protect_class', 'protection_title', 'protected', 'designation', 'protected_area')


def n(x) -> str:
    return f'{x:,}'


def r1(x) -> str:
    return f'{x:,.1f}'


def r2(x) -> str:
    return f'{x:,.2f}'


def c3(x) -> str:
    return f'{x:.3f}'.rstrip('0').rstrip('.')


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


NUM_WORDS = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split()


def word(x) -> str:
    return NUM_WORDS[int(x)] if x is not None and float(x).is_integer() and 0 <= x <= 20 else f'{x:g}'


def num(v):
    try:
        return None if v is None or v == '' else float(v)
    except (TypeError, ValueError):
        return None


def tags_of(p) -> dict:
    """Tags OSM d'un enregistrement : champs osm_* plus le document JSON other_tags (chaîne)."""
    t = {}
    try:
        t.update(json.loads(p.get('other_tags') or '{}'))
    except (TypeError, ValueError):
        pass
    for k, v in p.items():
        if k.startswith('osm_') and k not in ('osm_id', 'osm_type', 'osm_kind') and v not in (None, ''):
            t.setdefault(k[4:], v)
    return t


# ---------------------------------------------------------------- géodésie
def tm_to_lonlat(e, nn, lon0, k0, fe, fn=0.0, a=6378137.0, inv_f=298.257222101):
    """Inverse de la projection transverse de Mercator (séries de Krüger, GRS80) : (longitude, latitude) en degrés."""
    f = 1 / inv_f
    n_ = f / (2 - f)
    aa = a / (1 + n_) * (1 + n_ ** 2 / 4 + n_ ** 4 / 64)
    b1 = n_ / 2 - 2 * n_ ** 2 / 3 + 37 * n_ ** 3 / 96
    b2 = n_ ** 2 / 48 + n_ ** 3 / 15
    b3 = 17 * n_ ** 3 / 480
    d1 = 2 * n_ - 2 * n_ ** 2 / 3 - 2 * n_ ** 3
    d2 = 7 * n_ ** 2 / 3 - 8 * n_ ** 3 / 5
    d3 = 56 * n_ ** 3 / 15
    xi = (nn - fn) / (k0 * aa)
    eta = (e - fe) / (k0 * aa)
    xi_ = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in ((1, b1), (2, b2), (3, b3)))
    eta_ = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in ((1, b1), (2, b2), (3, b3)))
    chi = math.asin(math.sin(xi_) / math.cosh(eta_))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in ((1, d1), (2, d2), (3, d3)))
    lon = math.radians(lon0) + math.atan2(math.sinh(eta_), math.cos(xi_))
    return math.degrees(lon), math.degrees(lat)


def epsg_params(code: int):
    """(nom, méridien central, facteur d'échelle, faux est) des projections finlandaises ETRS89."""
    if 3873 <= code <= 3885:
        z = code - 3854
        return f'ETRS89 / GK{z}FIN', float(z), 1.0, z * 1_000_000 + 500_000.0
    if code == 3067:
        return 'ETRS89 / TM35FIN', 27.0, 0.9996, 500_000.0
    return None


# ---------------------------------------------------------------- géométrie
def ring_vec(P):
    sx = sy = sz = 0.0
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        sx += a[1] * b[2] - a[2] * b[1]
        sy += a[2] * b[0] - a[0] * b[2]
        sz += a[0] * b[1] - a[1] * b[0]
    return 0.5 * sx, 0.5 * sy, 0.5 * sz


def parse_pos(pos: str, dim=3):
    v = [float(x) for x in pos.split()]
    P = [tuple(v[i:i + dim]) for i in range(0, len(v) - dim + 1, dim)]
    if len(P) > 1 and P[0] == P[-1]:
        P = P[:-1]
    if P:     # translation vers le premier sommet : précision numérique avec des coordonnées à 25 000 000 m
        o = P[0]
        P = [(p[0] - o[0], p[1] - o[1], p[2] - o[2]) for p in P]
    return P


# ---------------------------------------------------------------- graphe
class Graph:
    def __init__(self, src):
        self.src = src
        db = connect_ro(src.path)
        try:
            self.nodes = {}
            self.by_orig = defaultdict(list)
            for nid, orig, lab, props in db.execute('SELECT node_id, original_id, labels_json, properties_json FROM nodes'):
                self.nodes[nid] = (orig, tuple(json.loads(lab)), json.loads(props))
                self.by_orig[orig].append(nid)
            self.out = defaultdict(list)
            self.inn = defaultdict(list)
            for eid, s, e, t, props in db.execute('SELECT edge_id, start_node_id, end_node_id, relationship_type, properties_json FROM edges'):
                p = json.loads(props) if props else {}
                self.out[s].append((e, t, p))
                self.inn[e].append((s, t, p))
            self.meta = {k: json.loads(v) for k, v in db.execute('SELECT key, value_json FROM projection_metadata')}
        finally:
            db.close()
        self._label, self._exact = defaultdict(list), defaultdict(list)
        for nid, (_, lab, _) in self.nodes.items():
            self._exact[lab].append(nid)
            for x in lab:
                self._label[x].append(nid)

    def with_label(self, label):
        """Noeuds portant cette étiquette (appartenance exacte à la liste, jamais une sous-chaîne)."""
        return self._label.get(label, [])

    def exact(self, labels):
        return self._exact.get(tuple(labels), [])

    def find(self, orig, label=None):
        for nid in self.by_orig.get(orig, []):
            if label is None or label in self.nodes[nid][1]:
                return nid
        return None

    def props(self, nid):
        return self.nodes[nid][2]


def connect_ro(path):
    """Ouverture en lecture seule par URI file:///… (chemin absolu encodé : espaces, # et ? sans danger, Windows compris)."""
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)


def is_graph_db(path) -> bool:
    try:
        with open(path, 'rb') as f:
            if f.read(16) != b'SQLite format 3\x00':
                return False
        db = connect_ro(path)
        try:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'nodes', 'edges', 'projection_metadata'} <= names:
                return False
            cols = {r[1] for r in db.execute('PRAGMA table_info(nodes)')}
            return {'node_id', 'original_id', 'labels_json', 'properties_json'} <= cols
        finally:
            db.close()
    except Exception:
        return False


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = (q.text + ' ').replace('’', "'")
        self.low = self.text.lower()
        self.ctx = (q.context or '').replace('’', "'")
        self.cl = self.ctx.lower()
        self.g, self.guide, self.attrib, self.proj = None, None, None, None
        for s in q.sources:
            if s.ext in ('.sqlite', '.db', '.sqlite3', '.gpkg'):
                key = str(s.path)
                try:
                    if key not in _CACHE:
                        _CACHE[key] = Graph(s) if is_graph_db(s.path) else None
                except Exception:
                    _CACHE[key] = None
                if _CACHE[key] is not None:
                    self.g = _CACHE[key]
        if self.g is None:          # pas de base graphe : inutile de lire les autres sources
            return
        for s in q.sources:
            try:
                if s.ext in ('.md', '.txt'):
                    t = ' '.join(read_text(s.path).split())
                    if 'nodes(' in t or 'labels_json' in t:
                        self.guide = (s, t)
                    elif re.search(r'licen[cs]e|attribution', t, re.I):
                        self.attrib = (s, t)
                elif s.ext == '.json' and s.path.stat().st_size < 5_000_000:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('coverage'), dict):
                        self.proj = (s, d)
            except Exception:
                continue

    @property
    def ok(self):
        return self.g is not None

    # ---- repères
    @property
    def db(self):
        return self.g.src

    def loc(self, what):
        return f'{self.db.name}, {what}'

    def guide_sentence(self, pat):
        if not self.guide:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.])\s+', self.guide[1]) if re.search(pat, x, re.I)), '')

    def guide_fact(self, pat, para='guide text'):
        s = self.guide_sentence(pat)
        return Fact(f'The source guide states: "{s}"', self.guide[0].sid, f'{self.guide[0].name}, {para}', claim=s, kind='doc') if s else None

    def attrib_sentence(self, pat):
        if not self.attrib:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.])\s+', self.attrib[1]) if re.search(pat, x, re.I)), '')

    def buildings(self):
        return self.g.exact(('Entity', 'Building'))

    def focus_building(self):
        """Bâtiment désigné par son identifiant (contexte ou question), sinon par une adresse citée."""
        if not hasattr(self, '_focus'):
            self._focus = self._find_focus()
        return self._focus

    def _find_focus(self):
        hay = self.ctx + ' ' + self.text
        for m in re.finditer(r'\b[A-Z]{2,5}_[0-9a-f]{8}-[0-9a-f-]{27,}\b', hay):
            nid = self.g.find(m.group(0), 'Building')
            if nid:
                return nid
        for nid in self.buildings():
            p = self.g.props(nid)
            for k, v in p.items():
                if isinstance(v, str) and 6 <= len(v) <= 60 and v in hay and re.search(r'\d', v) and re.search(r'[^\W\d_]{4}', v) \
                        and re.search(r'(?<![\w])' + re.escape(v) + r'(?![\w])', hay) and not k.startswith(('bbox', 'description')):
                    return nid
        return None

    def osm_object(self, kind='relation', idx=0):
        hay = self.ctx + ' ' + self.text
        ids = []
        for m in re.finditer(r'osm:(node|way|relation)/(\d+)|\b(node|way|relation)s?\s+(\d{3,})(?:\s+and\s+(\d{3,}))?', hay, re.I):
            if m.group(1):
                ids.append(f'osm:{m.group(1).lower()}/{m.group(2)}')
            else:
                ids += [f'osm:{m.group(3).lower()}/{x}' for x in (m.group(4), m.group(5)) if x]
        out = []
        for i in ids:
            if i not in out and self.g.find(i, 'OsmFeature'):
                out.append(i)
        return out

    def epsg(self):
        m = re.search(r'EPSG:+(\d{4,5})', self.ctx + ' ' + self.text) or re.search(r'EPSG:+(\d{4,5})', json.dumps(self.g.meta))
        return int(m.group(1)) if m else None


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def short(bid):
    return bid


# ================================================================= OsmRoad
def _label_in_ctx(c, label):
    return re.search(r'\b' + label + r'\b', c.ctx + ' ' + c.text) is not None


@skill
def road_split(c: Ctx):
    if not _label_in_ctx(c, 'OsmRoad') or not _has(c.low, r'break .*down', r'nodes,? ways', r'split'):
        return []
    roads = c.g.with_label('OsmRoad')
    k = Counter(c.g.props(r).get('osm_type') for r in roads)
    out = [Fact(f'The {n(len(roads))} OsmRoad records split into {n(k["node"])} OSM nodes, {n(k["way"])} OSM ways and {n(k["relation"])} OSM relations.',
                c.db.sid, c.loc('nodes whose labels_json contains the exact label OsmRoad, properties_json.osm_type'),
                must=[n(k['node']), n(k['way']), n(k['relation'])], keep=True),
           Fact('These are record counts by OSM element type, kept separate; they are not counts of distinct streets.', c.db.sid,
                c.loc('OsmRoad records, properties_json.osm_type and id')),
           c.guide_fact(r'Exact label membership')]
    return out


@skill
def road_counterexample(c: Ctx):
    if not _label_in_ctx(c, 'OsmRoad') or not _has(c.low, r'counterexample', r'separate roads', r'number of roads'):
        return []
    roads = c.g.with_label('OsmRoad')
    ways = [r for r in roads if c.g.props(r).get('osm_type') == 'way']
    names = Counter(c.g.props(r).get('name') for r in ways if c.g.props(r).get('name'))
    if not names:
        return []
    top, cnt = names.most_common(1)[0]
    ex = sorted((c.g.nodes[r][0] for r in ways if c.g.props(r).get('name') == top), key=lambda s: int(s.rsplit('/', 1)[-1]))[:2]
    k = Counter(c.g.props(r).get('osm_type') for r in roads)
    hw = Counter(c.g.props(r).get('osm_highway') for r in roads if c.g.props(r).get('osm_type') == 'node' and c.g.props(r).get('osm_highway'))
    rail = sum(1 for r in ways if c.g.props(r).get('osm_railway'))
    tram = sum(1 for r in ways if c.g.props(r).get('osm_railway') == 'tram')
    (h1, n1), (h2, n2) = hw.most_common(2)
    out = [Fact(f'No: an OsmRoad record is not a separate road. Counterexample: the street {top} is stored as {n(cnt)} separate OsmRoad way records '
                f'(for example {join(ex)}), so this one road would be counted {n(cnt)} times.', c.db.sid,
                c.loc(f'OsmRoad records with osm_type = way and name = "{top}"'), must=[n(cnt)], keep=True),
           Fact(f'The {n(len(roads))} OsmRoad records also include {n(k["node"])} point records, such as {n(n1)} {h1} and {n(n2)} {h2} nodes, '
                f'{n(k["relation"])} relations, and {n(rail)} way records tagged as railways ({n(tram)} of them tram tracks).', c.db.sid,
                c.loc('OsmRoad records, properties_json.osm_type, osm_highway and osm_railway'), must=[n(len(roads))], keep=True),
           c.guide_fact(r'use distinct endpoints when counting objects')]
    return out


@skill
def road_tag_count(c: Ctx):
    if not _label_in_ctx(c, 'OsmRoad') or not _has(c.low, r'tagged', r'how many .*node records'):
        return []
    want = [w for w in re.findall(r'\b([a-z]+(?:_[a-z]+)+)\b', c.low)]
    roads = [r for r in c.g.with_label('OsmRoad') if c.g.props(r).get('osm_type') == 'node']
    for w in want:
        hits = defaultdict(int)
        for r in roads:
            for k, v in c.g.props(r).items():
                if k.startswith('osm_') and v == w:
                    hits[k] += 1
        if hits:
            key, cnt = max(hits.items(), key=lambda kv: kv[1])
            srcs = Counter(c.g.props(r).get('source') for r in roads if c.g.props(r).get(key) == w)
            src = srcs.most_common(1)[0][0] if srcs else ''
            when = c.attrib_sentence(r'extract')
            d = re.search(r'(\d{1,2} [A-Z][a-z]+ \d{4})', when)
            return [Fact(f'{n(cnt)} OsmRoad node records are tagged {key[4:]}={w} (stored as {key} = {w}) in this extract.', c.db.sid,
                         c.loc(f'OsmRoad records with osm_type = node and {key} = "{w}"'), must=[n(cnt)], keep=True),
                    Fact(f'That is a snapshot count of mapped OpenStreetMap points from {src.replace("osm:", "")}'
                         + (f' ({d.group(1)})' if d else '') + ', not a count of every working streetlight in the city.',
                         c.db.sid, c.loc(f'same records, properties_json.source = "{src}"'), keep=True),
                    Fact(f'The attribution notice states: "{when}"', c.attrib[0].sid, f'{c.attrib[0].name}, upstream sources', claim=when, kind='doc') if when else None]
    return []


# ================================================================= Building inventory
def _inventory_ctx(c):
    return re.search(r'building inventory|Building-labelled', c.ctx, re.I) is not None


def _enrich(c):
    B = set(c.buildings())
    links = [(s, e, p) for s in B for e, t, p in c.g.out.get(s, []) if t == 'ENRICHED_BY']
    return B, links


@skill
def building_count(c: Ctx):
    if not _inventory_ctx(c) or not _has(c.low, r'headline count', r'how many building records', r'original citygml ids'):
        return []
    B = c.buildings()
    ids = Counter((c.g.props(b).get('source_gml_id') or c.g.props(b).get('id')) for b in B)
    with_src = sum(1 for b in B if c.g.props(b).get('source_gml_id'))
    dup = [i for i, k in ids.items() if k > 1]
    osmb = len(c.g.with_label('OsmBuilding'))
    out = [Fact(f'There are {n(len(B))} Building records (nodes whose labels are exactly Entity and Building), and they represent {n(len(ids))} '
                f'original CityGML IDs under the rule source_gml_id when present, otherwise id.', c.db.sid,
                c.loc('nodes with labels_json = ["Entity", "Building"], properties_json.source_gml_id and id'), must=[n(len(B)), n(len(ids))], keep=True),
           Fact(f'The difference comes from the {n(with_src)} records that carry a source_gml_id: their original ID is also the id of another record, '
                f'so {n(len(dup))} original IDs occur on {n(max(ids.values()))} records each.', c.db.sid,
                c.loc('Building records with source_gml_id'), must=[n(with_src)], keep=True),
           Fact(f'The {n(osmb)} OsmBuilding records are a different label and are not part of this count.', c.db.sid, c.loc('nodes with the label OsmBuilding')),
           c.guide_fact(r'Do not use a substring match')]
    return out


@skill
def enrichment_share(c: Ctx):
    if not _inventory_ctx(c) or not _has(c.low, r'at least one osm enrichment', r'percentage') or _has(c.low, r'3,?011 rows'):
        return []
    B, links = _enrich(c)
    linked = {s for s, _, _ in links}
    multi = sum(1 for k in Counter(s for s, _, _ in links).values() if k > 1)
    p = 100 * len(linked) / len(B)
    return [Fact(f'{n(len(linked))} of the {n(len(B))} CityGML Building records have at least one OSM enrichment link (ENRICHED_BY), which is {p:.2f}%.',
                 c.db.sid, c.loc('distinct start nodes of ENRICHED_BY edges from Building records'), must=[n(len(linked)), f'{p:.2f}'], keep=True),
            Fact(f'This counts buildings, not links: there are {n(len(links))} links because {n(multi)} buildings have more than one.', c.db.sid,
                 c.loc('edges with relationship_type = ENRICHED_BY'), must=[n(len(links))], keep=True),
            c.guide_fact(r'distinct endpoints')]


@skill
def enrichment_join(c: Ctx):
    if not _inventory_ctx(c) or not _has(c.low, r'rows', r'join') or not _has(c.low, r'osm objects'):
        return []
    B, links = _enrich(c)
    s_cnt = Counter(s for s, _, _ in links)
    e_cnt = Counter(e for _, e, _ in links)
    labs = Counter(next(x for x in c.g.nodes[e][1] if x.startswith('Osm') and x != 'OsmFeature') for e in e_cnt)
    return [Fact(f'The join has {n(len(links))} links (ENRICHED_BY edges). They come from {n(len(s_cnt))} distinct CityGML Building records and reach '
                 f'{n(len(e_cnt))} distinct OSM objects.', c.db.sid, c.loc('ENRICHED_BY edges: distinct start_node_id and end_node_id'),
                 must=[n(len(links)), n(len(s_cnt)), n(len(e_cnt))], keep=True),
            Fact(f'The three counts differ because the join is not one-to-one: {n(sum(1 for k in s_cnt.values() if k > 1))} buildings have more than one link and '
                 f'{n(sum(1 for k in e_cnt.values() if k > 1))} OSM objects are linked from more than one building. The OSM objects are '
                 + join(f'{n(v)} {k} records' for k, v in labs.most_common()) + '.', c.db.sid, c.loc('ENRICHED_BY edges and end-node labels')),
            c.guide_fact(r'not make every join one-to-one')]


@skill
def mean_height(c: Ctx):
    if not _inventory_ctx(c) or not _has(c.low, r'average .*height', r'mean .*height'):
        return []
    B = c.buildings()
    vals = [num(c.g.props(b).get('measured_height')) for b in B]
    have = [v for v in vals if v is not None]
    miss = len(vals) - len(have)
    m = sum(have) / len(have)
    return [Fact(f'The average recorded building height (measured_height) is {m:.2f} m, over the {n(len(have))} Building records that have a value.',
                 c.db.sid, c.loc('Building records, properties_json.measured_height'), must=[f'{m:.2f}', n(len(have))], keep=True),
            Fact(f'{n(miss)} Building records have no measured_height; they are left out of the average, not counted as zero.', c.db.sid,
                 c.loc('Building records without measured_height'), must=[n(miss)], keep=True),
            c.guide_fact(r'Missing properties are not zero')]


def _box(p):
    v = [num(p.get(k)) for k in ('bbox_min_x', 'bbox_min_y', 'bbox_max_x', 'bbox_max_y')]
    return v if all(x is not None for x in v) else None


@skill
def dataset_bbox(c: Ctx):
    if not _has(c.low, r'dataset node', r'bounding box') or not _has(c.low, r'building'):
        return []
    ds = [nid for nid in c.g.exact(('Dataset',))]
    if not ds:
        return []
    D = _box(c.g.props(ds[0]))
    boxes = {b: _box(c.g.props(b)) for b in c.buildings()}
    boxes = {b: v for b, v in boxes.items() if v}
    inside = [b for b, v in boxes.items() if v[0] >= D[0] and v[1] >= D[1] and v[2] <= D[2] and v[3] <= D[3]]
    same = [c.g.nodes[b][0] for b, v in boxes.items() if all(abs(a - d) < 1e-6 for a, d in zip(v, D))]
    U = [min(v[0] for v in boxes.values()), min(v[1] for v in boxes.values()), max(v[2] for v in boxes.values()), max(v[3] for v in boxes.values())]
    out = [Fact(f'No: the Dataset node\'s bounding box covers only x {c3(D[0])} to {c3(D[2])} and y {c3(D[1])} to {c3(D[3])} '
                f'(about {r1(D[2] - D[0])} m by {r1(D[3] - D[1])} m)' + (f', exactly the envelope of one building record, {join(same)}' if same else '') + '.',
                c.db.sid, c.loc('Dataset node, properties_json.bbox_min_x/min_y/max_x/max_y'), keep=True),
           Fact(f'Checked against the {n(len(boxes))} Building envelopes, only {n(len(inside))} fits inside it. The Building records actually span '
                f'x {c3(U[0])} to {c3(U[2])} and y {c3(U[1])} to {c3(U[3])} in EPSG:3879 metres (about {r2((U[2] - U[0]) / 1000)} km by {r2((U[3] - U[1]) / 1000)} km); '
                f'use that combined envelope to fit every Building record.', c.db.sid, c.loc('Building records, bbox_min_x/min_y/max_x/max_y'),
                must=[n(len(inside))], keep=True),
           c.guide_fact(r'envelope coordinates')]
    return out


# ================================================================= one building
def _bld(c):
    nid = c.focus_building()
    return (nid, c.g.props(nid)) if nid else (None, None)


def _osm_links(c, nid):
    return [(e, p) for e, t, p in c.g.out.get(nid, []) if t == 'ENRICHED_BY']


@skill
def height_vs_elevation(c: Ctx):
    nid, p = _bld(c)
    if not nid or not _has(c.low, r'height', r'above ground'):
        return []
    if _has(c.low, r'average', r'storey', r'roof surface'):
        return []
    asked = [x for x in re.findall(r'\d+\.\d+', c.text)]
    if not asked:
        return []
    val = float(asked[0])
    same = [k for k, v in p.items() if num(v) is not None and abs(num(v) - val) < 1e-9 and not k.startswith('bbox')]
    ground = next((k for k in ('groundlevel', 'ground_z') if num(p.get(k)) is not None), None)
    mh = num(p.get('measured_height'))
    if not same or mh is None or not ground:
        return []
    g = num(p[ground])
    return [Fact(f'No: {asked[0]} is not a height above ground. It is the roof\'s elevation level, stored as {join(f"{k} = {asked[0]}" for k in same)}, '
                 f'while the ground level of the same record is {ground} = {g:g}.', c.db.sid, c.loc(f'Building {c.g.nodes[nid][0]}, properties ' + ', '.join(same + [ground])),
                 keep=True),
            Fact(f'Use measured_height = {mh:g} m as the building\'s recorded height ({asked[0]} − {g:g} = {val - g:.2f}).', c.db.sid,
                 c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.measured_height'), must=[f'{mh:g}'], keep=True),
            c.guide_fact(r'reported heights')]


@skill
def centre_lonlat(c: Ctx):
    nid, p = _bld(c)
    if not nid or not _has(c.low, r'longitude', r'latitude', r'\bpin\b'):
        return []
    loc = p.get('location') if isinstance(p.get('location'), dict) else None
    x, y = (loc['coordinates'][:2] if loc else (num(p.get('center_x')), num(p.get('center_y'))))
    code = c.epsg()
    par = epsg_params(code) if code else None
    if not par or x is None:
        return []
    name, lon0, k0, fe = par
    lon, lat = tm_to_lonlat(float(x), float(y), lon0, k0, fe)
    crs = (loc or {}).get('crs') or {}
    out = [Fact(f'The stored centre is location = ({c3(x)}, {c3(y)})' + (f', the same as center_x and center_y' if num(p.get('center_x')) == float(x) else '')
                + f'. These are EPSG:{code} ({name}) easting and northing in metres'
                + (f'; srid {crs.get("srid")} with the name "{crs.get("name")}" is only the database\'s generic planar point code, not a geographic coordinate system.' if crs else '.'),
                c.db.sid, c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.location and center_x/center_y'), keep=True),
           Fact(f'Converted to WGS84 longitude, latitude, the pin is {lon:.6f}, {lat:.6f} ({lat:.6f}° N, {lon:.6f}° E).', c.db.sid,
                c.loc(f'Building {c.g.nodes[nid][0]}, location converted from EPSG:{code} (inverse transverse Mercator, GRS80)'),
                must=[f'{lon:.6f}', f'{lat:.6f}'], keep=True),
           c.guide_fact(r'Projected coordinates use')]
    return out


@skill
def shared_osm(c: Ctx):
    nid, p = _bld(c)
    if not nid or not _has(c.low, r'exclusive', r'shared', r'point to it'):
        return []
    links = _osm_links(c, nid)
    if not links:
        return []
    out = []
    for e, ep in links:
        o = c.g.nodes[e]
        back = sorted({c.g.nodes[s][0] for s, t, _ in c.g.inn.get(e, []) if t == 'ENRICHED_BY' and c.g.nodes[s][1] == ('Entity', 'Building')})
        nm = o[2].get('name')
        lab = next((x for x in o[1] if x.startswith('Osm') and x != 'OsmFeature'), 'OSM')
        excl = len(back) == 1
        out.append(Fact(f'{"It is exclusive" if excl else "It is shared, not exclusive"}: the record\'s ENRICHED_BY link goes to {lab} object {o[0]}'
                        + (f' ("{nm}")' if nm else '') + f', with is_primary = {str(ep.get("is_primary")).lower()}, match_type = {ep.get("match_type")} and Jaccard overlap '
                        f'{num(ep.get("jaccard")):.4f}' + (f'; the building record itself has osm_shared = {p.get("osm_shared")}' if 'osm_shared' in p else '') + '.',
                        c.db.sid, c.loc(f'ENRICHED_BY edge from {c.g.nodes[nid][0]} to {o[0]}, properties_json'), keep=True))
        out.append(Fact(f'{n(len(back))} CityGML Building record{"s" if len(back) != 1 else ""} point to {o[0]}: {join(back)}.', c.db.sid,
                        c.loc(f'distinct Building start nodes of ENRICHED_BY edges ending at {o[0]}'), must=[n(len(back))], keep=True))
    out.append(c.guide_fact(r'not make every join one-to-one'))
    return out


@skill
def completion_date(c: Ctx):
    nid, p = _bld(c)
    if not nid or not _has(c.low, r'completed', r'completion'):
        return []
    years = re.findall(r'\b(1[89]\d\d|20\d\d)\b', c.text)
    dates = {k: v for k, v in p.items() if isinstance(v, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', v)}
    comp = next((k for k in dates if k in ('valmistunut', 'completion_date', 'year_of_construction')), None)
    if not comp:
        return []
    other = [k for k, v in dates.items() if k != comp and years and v.startswith(years[0])]
    yr = years[0] if years else ''
    out = [Fact(('No. ' if yr and not dates[comp].startswith(yr) else '') + f'The recorded completion date is {comp} = {dates[comp]}'
                + (f' ({FI_WORDS[comp]})' if comp in FI_WORDS else '') + '.', c.db.sid, c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.{comp}'),
                must=[dates[comp][:4]], keep=True)]
    if other:
        out.append(Fact(f'The {yr} dates are record-processing dates, not construction: ' + join(f'{k} = {dates[k]}' for k in other) + '.', c.db.sid,
                        c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.' + ', '.join(other)), keep=True))
    out.append(c.guide_fact(r'construction/processing dates'))
    return out


@skill
def storeys(c: Ctx):
    nid, p = _bld(c)
    if not nid or not _has(c.low, r'storey', r'floors', r'levels'):
        return []
    city = num(p.get('kerroksia'))
    osm = num(p.get('osm_building_levels'))
    if city is None or osm is None:
        return []
    links = _osm_links(c, nid)
    e = links[0][0] if links else None
    ep = links[0][1] if links else {}
    back = len({s for s, t, _ in c.g.inn.get(e, []) if t == 'ENRICHED_BY' and c.g.nodes[s][1] == ('Entity', 'Building')}) if e else 0
    nm = c.g.props(e).get('name') if e else None
    return [Fact(f'Describe it as {word(city)}-storey, from the city\'s CityGML record: kerroksia ({FI_WORDS["kerroksia"]}) = {p.get("kerroksia")}.', c.db.sid,
                 c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.kerroksia'), must=[f'{city:g}'], keep=True),
            Fact(f'The {osm:g} is a different source: osm_building_levels = {osm:g} comes from the OpenStreetMap enrichment'
                 + (f', copied from {c.g.nodes[e][0]}' + (f' ("{nm}")' if nm else '') + f', a {ep.get("match_type")} match with is_primary = {str(ep.get("is_primary")).lower()} '
                    f'that {n(back)} Building records share' if e else '') + ', so it may describe the larger OSM building rather than this record.',
                 c.db.sid, c.loc(f'Building {c.g.nodes[nid][0]}, properties_json.osm_building_levels; ENRICHED_BY edge'), keep=True),
            Fact(f'Keep both stored values; if {word(osm)} storeys is quoted, attribute it to OpenStreetMap.', c.db.sid,
                 c.loc(f'Building {c.g.nodes[nid][0]}, kerroksia and osm_building_levels'), keep=True),
            c.guide_fact(r'Source identity, match metadata')]


# ================================================================= roof geometry
def roof_faces(c, nid, lod='2'):
    """[(surface original_id, props, aire 3D, aire plan, pente en degrés)] des RoofSurface du LoD demandé, polygones distincts."""
    faces, seen = [], set()
    for b, t, _ in c.g.out.get(nid, []):
        if t != 'HAS_BOUNDARY':
            continue
        bp = c.g.props(b)
        if bp.get('surface_type') != 'RoofSurface' or str(bp.get('lod', lod)) != lod:
            continue
        a3 = a2 = 0.0
        tilt = None
        for pg, t2, _ in c.g.out.get(b, []):
            if t2 != 'HAS_POLYGON' or pg in seen:
                continue
            seen.add(pg)
            for rg, t3, _ in c.g.out.get(pg, []):
                if t3 not in ('HAS_EXTERIOR_RING', 'HAS_INTERIOR_RING'):
                    continue
                rp = c.g.props(rg)
                P = parse_pos(rp.get('pos_list', ''), int(num(rp.get('srs_dimension')) or 3))
                if len(P) < 3:
                    continue
                v = ring_vec(P)
                area3, area2 = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2), abs(v[2])
                if t3 == 'HAS_EXTERIOR_RING':
                    a3, a2 = a3 + area3, a2 + area2
                    tilt = math.degrees(math.acos(min(1.0, abs(v[2]) / area3))) if area3 else None
                else:
                    a3, a2 = a3 - area3, a2 - area2
        faces.append((c.g.nodes[b][0], bp, a3, a2, tilt))
    return faces


def _roof(c):
    nid, p = _bld(c)
    if not nid:
        return None, []
    lod = (re.findall(r'lod\s*(\d)', c.cl) or ['2'])[0]
    return nid, roof_faces(c, nid, lod)


def _fid(face_id, bid):
    tail = face_id[len(bid):].strip('_') if face_id.startswith(bid) else face_id
    return tail.split('-')[0] if tail else face_id


@skill
def roof_surface(c: Ctx):
    if not _has(c.low, r'roof surface', r'how much roof') or _has(c.low, r'from above', r'kwp', r'peak capacity'):
        return []
    nid, faces = _roof(c)
    if not faces:
        return []
    bid = c.g.nodes[nid][0]
    a3 = sum(f[2] for f in faces)
    stored = [num(f[1].get('area')) for f in faces]
    out = [Fact(f'Calculated from the 3D ring coordinates, the {len(faces)} LoD2 RoofSurface planes of building {bid} have {r1(a3)} m² of sloping surface '
                f'({join(f"{r2(f[2])} m²" for f in faces)} before rounding, interior holes excluded).', c.db.sid,
                c.loc(f'{bid}: HAS_BOUNDARY RoofSurface → HAS_POLYGON → ring pos_list'), must=[r1(a3)], keep=True)]
    if all(s is not None for s in stored):
        out.append(Fact(f'For comparison only, the stored area fields are {join(f"{s:g} m²" for s in stored)}, which add to {r1(sum(stored))} m²; they are kept '
                        f'as recorded but are rounded per face, so the coordinate result ({r1(a3)} m²) is the one to use.', c.db.sid,
                        c.loc(f'{bid}: RoofSurface boundary properties_json.area'), must=[r1(sum(stored))], keep=True))
    out.append(c.guide_fact(r'Keep original stored field values'))
    return out


@skill
def roof_plan(c: Ctx):
    if not _has(c.low, r'from above', r'plan area', r'top-down') or not _has(c.low, r'roof'):
        return []
    nid, faces = _roof(c)
    if not faces:
        return []
    bid = c.g.nodes[nid][0]
    a3, a2 = sum(f[2] for f in faces), sum(f[3] for f in faces)
    d = a3 - a2
    pc = 100 * d / a3
    return [Fact(f'Measured from above (projected onto the horizontal plane), the {len(faces)} roof faces of {bid} cover {r1(a2)} m² '
                 f'({join(f"{r2(f[3])} m²" for f in faces)} before rounding), against {r1(a3)} m² of sloping surface from the 3D coordinates.', c.db.sid,
                 c.loc(f'{bid}: RoofSurface rings, x and y only versus x, y and z'), must=[r1(a2), r1(a3)], keep=True),
            Fact(f'The plan area understates the combined sloping surface by {r1(d)} m², which is {pc:.1f}% of it ({pc:.2f}% before rounding).', c.db.sid,
                 c.loc(f'{bid}: RoofSurface rings'), must=[r1(d), f'{pc:.1f}'], keep=True)]


@skill
def roof_tilt(c: Ctx):
    if not _has(c.low, r'tilt', r'roofpitch'):
        return []
    nid, faces = _roof(c)
    if not faces or any(f[4] is None for f in faces):
        return []
    bid = c.g.nodes[nid][0]
    parts = []
    for fid, bp, a3, a2, t in faces:
        o = bp.get('rooforientation')
        parts.append(f'plane {_fid(fid, bid)}' + (f' (stored rooforientation {o}°)' if num(o) is not None else '') + f' is {t:.1f}° ({t:.2f}°)')
    out = [Fact('Above horizontal, computed from the normal of each 3D roof ring: ' + '; '.join(parts) + '.', c.db.sid,
                c.loc(f'{bid}: RoofSurface ring pos_list, angle between plane normal and vertical'), must=[f'{f[4]:.1f}' for f in faces], keep=True)]
    pitches = [num(f[1].get('roofpitch')) for f in faces]
    raw = sorted({str(f[1].get('roofpitch')) for f in faces})
    if all(x is not None for x in pitches):
        comp = [90 - f[4] for f in faces]
        close = all(abs(cp - pt) < 0.5 for cp, pt in zip(comp, pitches))
        out.append(Fact(f'No: do not copy the stored roofpitch, which is {join(raw)} on '
                        f'{"both faces" if len(faces) == 2 else "the faces"}. It does not match the computed tilt'
                        + (f'; it is close to 90° minus the computed tilt ({join(sorted({f"{x:.2f}°" for x in comp}))}), so it appears to be measured from the vertical' if close else '')
                        + '. Keep roofpitch as the original stored value, but report the coordinate-derived tilt.', c.db.sid,
                        c.loc(f'{bid}: RoofSurface boundary properties_json.roofpitch'), keep=True))
    out.append(c.guide_fact(r'Keep original stored field values'))
    return out


@skill
def roof_kwp(c: Ctx):
    if not _has(c.low, r'kwp', r'peak capacity'):
        return []
    share = re.search(r'(\d+(?:\.\d+)?)\s*%', c.text)
    rate = re.search(r'(\d+(?:\.\d+)?)\s*wp\b', c.low)
    if not share or not rate:
        return []
    nid, faces = _roof(c)
    if not faces:
        return []
    bid = c.g.nodes[nid][0]
    s, w = float(share.group(1)), float(rate.group(1))
    a3 = sum(f[2] for f in faces)
    panel = a3 * s / 100
    kwp = panel * w / 1000
    return [Fact(f'Using {s:g}% of the coordinate-derived roof surface of {r2(a3)} m² ({r1(a3)} m² rounded) gives {r1(panel)} m² of panel; at {w:g} Wp per m² '
                 f'that is a hypothetical peak capacity of {kwp:.2f} kWp ({n(round(kwp * 1000))} Wp).', c.db.sid,
                 c.loc(f'{bid}: LoD2 RoofSurface ring coordinates; percentage and Wp/m² from the question'), must=[f'{kwp:.2f}'], keep=True),
            Fact('This is a nameplate screening figure only, not a generation forecast: the record holds no irradiation, shading, orientation yield or '
                 'system-loss data.', c.db.sid, c.loc(f'{bid}: properties_json'), keep=True)]


# ================================================================= vegetation
def _osm_rel(c, i=0):
    ids = c.osm_object()
    return (ids[i], c.g.props(c.g.find(ids[i], 'OsmFeature'))) if len(ids) > i else (None, None)


def _named_rel(c):
    """Relation OSM nommée dans la question elle-même (sinon la première du contexte)."""
    for m in re.finditer(r'(?:relation|osm:relation/)\s*(\d{3,})', c.text, re.I):
        oid = f'osm:relation/{m.group(1)}'
        nid = c.g.find(oid, 'OsmFeature')
        if nid:
            return oid, c.g.props(nid)
    return _osm_rel(c)


def _tagstr(t, keys):
    return join(f'{k}={t[k]}' for k in keys if k in t)


@skill
def vegetation_count(c: Ctx):
    if not _label_in_ctx(c, 'OsmVegetation') or not _has(c.low, r'how many records', r'vegetation inventory'):
        return []
    veg = c.g.with_label('OsmVegetation')
    k = Counter(c.g.props(v).get('osm_type') for v in veg)
    kinds = Counter()
    for v in veg:
        t = tags_of(c.g.props(v))
        for key in ('natural', 'landuse', 'leisure'):
            if key in t:
                kinds[f'{key}={t[key]}'] += 1
    return [Fact(f'The vegetation inventory has {n(len(veg))} records with the exact OsmVegetation label: '
                 + join(f'{n(v)} OSM {t}s' for t, v in k.most_common()) + '.', c.db.sid,
                 c.loc('nodes whose labels_json contains OsmVegetation, properties_json.osm_type'), must=[n(len(veg))], keep=True),
            Fact('They are mapped vegetation areas, not individual trees: the most common are ' + join(f'{n(v)} {t}' for t, v in kinds.most_common(4))
                 + (', and none is a point node' if not k.get('node') else '') + f', so {n(len(veg))} must not be presented as a number of trees.',
                 c.db.sid, c.loc('OsmVegetation records, osm_natural, osm_landuse and osm_leisure'), keep=True),
            c.guide_fact(r'Exact label membership')]


@skill
def vegetation_access(c: Ctx):
    if not _label_in_ctx(c, 'OsmVegetation') or not _has(c.low, r'access'):
        return []
    oid, p = _named_rel(c)
    if not oid:
        return []
    t = tags_of(p)
    prot = [k for k in t if any(x in k for x in PROTECTION_KEYS)] + [k for k, v in t.items() if str(v) in ('protected_area', 'nature_reserve')]
    extra = [k for k in t if k in FI_WORDS]
    others = [f'{k}={t[k]}' for k in ('natural', 'landuse', 'leisure') if k in t] + [f'{k}={t[k]} (a {FI_WORDS[k]})' for k in extra]
    return [Fact(f'Relation {oid.rsplit("/", 1)[-1]} is tagged access={t.get("access", "(none)")}' + (f'; its other descriptive tags are {join(others)}' if others else '') + '.', c.db.sid,
                 c.loc(f'{oid}, properties_json.other_tags and osm_* fields'), keep=True),
            Fact(('No: access=yes only records that general public access is permitted. ' if t.get('access') == 'yes' else 'No. ')
                 + ('The record has no protection tag (such as boundary=protected_area, leisure=nature_reserve or protect_class), so it does not establish that the woodland is legally protected.'
                    if not prot else f'Protection tags present: {join(prot)}; the access tag alone still does not establish legal status.'),
                 c.db.sid, c.loc(f'{oid}, properties_json.other_tags'), keep=True)]


@skill
def vegetation_park(c: Ctx):
    if not _label_in_ctx(c, 'OsmVegetation') or not _has(c.low, r'park') or not _has(c.low, r'public', r'advertise', r'unrestricted'):
        return []
    oid, p = _named_rel(c)
    if not oid:
        return []
    t = tags_of(p)
    op = t.get('operator')
    tr = next((FI_WORDS[w] for w in FI_WORDS if op and w in op.lower()), None)
    missing = [k for k in ('access', 'fee', 'opening_hours') if k not in t]
    return [Fact(f'No. Relation {oid.rsplit("/", 1)[-1]} is tagged leisure={t.get("leisure")}'
                 + (f', but it also names an operator, osm_operator = "{op}"' + (f' (a {tr})' if tr else '') if op else '')
                 + (', and it carries no ' + join(missing, 'or') + ' tag' if missing else '') + ', so the record does not show unrestricted public entry.',
                 c.db.sid, c.loc(f'{oid}, properties_json.osm_leisure, osm_operator and other_tags'), keep=True),
            Fact(f'The record is also unmatched (matched = {str(p.get("matched")).lower()}, unmatched_reason = {p.get("unmatched_reason")}); '
                 'advertising it as an unrestricted public park would need confirmation from the operator or the city.', c.db.sid,
                 c.loc(f'{oid}, properties_json.matched and unmatched_reason'), keep=True),
            c.guide_fact(r'Missing properties are not zero')]


@skill
def vegetation_bbox(c: Ctx):
    if not _has(c.low, r'bounding') or not _has(c.low, r'hectare'):
        return []
    ids = c.osm_object()
    rows = []
    for oid in ids:
        p = c.g.props(c.g.find(oid, 'OsmFeature'))
        b = _box(p) or (p.get('bbox') if isinstance(p.get('bbox'), list) else None)
        if b:
            w, h = b[2] - b[0], b[3] - b[1]
            rows.append((oid, w, h, w * h / 10_000))
    if not rows:
        return []
    return [Fact('Bounding-rectangle areas for a layout check only: ' + '; '.join(f'relation {o.rsplit("/", 1)[-1]} spans {r1(w)} m by {r1(h)} m, {a:.2f} ha'
                                                                                 for o, w, h, a in rows) + '.', c.db.sid,
                 '; '.join(c.loc(f'{o}, bbox_min_x/min_y/max_x/max_y') for o, *_ in rows), must=[f'{a:.2f}' for *_, a in rows], keep=True),
            Fact('These are rectangular envelopes in EPSG:3879 metres, not green-space areas: the mapped polygons inside them can only be smaller.',
                 c.db.sid, c.loc('same records, bbox fields'), keep=True)]


# ================================================================= one OSM object (parking)
def _poi(c):
    for oid in c.osm_object():
        p = c.g.props(c.g.find(oid, 'OsmFeature'))
        if 'OsmPOI' in c.g.nodes[c.g.find(oid, 'OsmFeature')][1] or p.get('osm_amenity'):
            return oid, p
    return None, None


def _xy(p):
    loc = p.get('location') if isinstance(p.get('location'), dict) else None
    if loc:
        return float(loc['coordinates'][0]), float(loc['coordinates'][1])
    return num(p.get('center_x')), num(p.get('center_y'))


@skill
def poi_distance(c: Ctx):
    if not _has(c.low, r'how far', r'distance'):
        return []
    oid, p = _poi(c)
    nid, b = _bld(c)
    if not oid or not nid:
        return []
    (x1, y1), (x2, y2) = _xy(p), _xy(b)
    d = math.hypot(x1 - x2, y1 - y2)
    addr = b.get('katuosoite') or ''
    return [Fact(f'The straight-line two-dimensional distance between the stored centres is {d:.1f} m: {oid} at ({c3(x1)}, {c3(y1)}) and the '
                 + (f'{addr} office, ' if addr else 'office, ') + f'{c.g.nodes[nid][0]}, at ({c3(x2)}, {c3(y2)}), in EPSG:3879 metres.', c.db.sid,
                 c.loc(f'{oid} and {c.g.nodes[nid][0]}, properties_json.location / center_x, center_y'), must=[f'{d:.1f}'], keep=True),
            Fact('No: it is not a walking distance. It ignores streets, crossings and barriers, and the snapshot holds no walking route between the two, '
                 'so a walk would be at least this long.', c.db.sid, c.loc('stored centres only'), keep=True)]


@skill
def poi_brief(c: Ctx):
    if not _has(c.low, r'brief', r'meet or fail', r'free of charge', r'covered'):
        return []
    oid, p = _poi(c)
    if not oid:
        return []
    t = tags_of(p)
    people = re.search(r'\b(\d+)\s+(?:people|cyclists|riders|visitors)', c.low)
    need = int(people.group(1)) if people else None
    cap = num(t.get('capacity'))
    parts, verdict = [], []
    if cap is not None and need is not None:
        ok = cap >= need
        parts.append(f'capacity = {cap:g}, which {"covers" if ok else "does not cover"} {need} cyclists ({"meets" if ok else "fails"})')
        verdict.append(ok)
    if 'fee' in t:
        ok = t['fee'] == 'no'
        parts.append(f'fee = {t["fee"]}, which {"meets" if ok else "fails"} "free of charge" as tagged')
        verdict.append(ok)
    if 'covered' in t:
        ok = t['covered'] == 'yes'
        parts.append(f'covered = {t["covered"]}, which {"meets" if ok else "fails"} the covered requirement')
        verdict.append(ok)
    kind = _tagstr(t, ['amenity', 'bicycle_parking'])
    out = [Fact(f'As recorded on {oid} ({kind}): ' + '; '.join(parts) + '.', c.db.sid, c.loc(f'{oid}, properties_json.other_tags and osm_amenity'), keep=True)]
    fails = [{'covered': 'the covered requirement', 'fee': 'the free-of-charge requirement', 'capacity': 'capacity'}.get(x.split(' = ')[0], x.split(' = ')[0])
             for x, ok in zip(parts, verdict) if not ok]
    out.append(Fact((f'So it fails the brief on {join(fails)}' if fails else 'So it meets every recorded part of the brief')
                    + '. The tags describe the facility, not live availability: they do not guarantee free spaces on the day.', c.db.sid,
                    c.loc(f'{oid}, other_tags'), keep=True))
    out.append(c.guide_fact(r'fee=no'))
    return out


@skill
def poi_unmatched(c: Ctx):
    if not _has(c.low, r'delete', r'nonexistent', r'matched=false'):
        return []
    oid, p = _poi(c)
    if not oid:
        return []
    t = tags_of(p)
    x, y = _xy(p)
    return [Fact(f'No, do not delete it. matched = {str(p.get("matched")).lower()} with unmatched_reason = {p.get("unmatched_reason")} only means the OSM object '
                 f'was not linked to a CityGML building that contains it' + (f'; for open-air {t.get("amenity", "")} ({_tagstr(t, ["bicycle_parking", "covered"])}) that is expected'
                                                                              if t.get('covered') == 'no' else '') + '.',
                 c.db.sid, c.loc(f'{oid}, properties_json.matched and unmatched_reason'), keep=True),
            Fact(f'The record is a mapped OpenStreetMap feature with its own tags ({_tagstr(t, ["amenity", "capacity", "fee"])}) and a stored centre at ({c3(x)}, {c3(y)}), '
                 'so it is evidence of a mapped parking location, not of a nonexistent one.', c.db.sid, c.loc(f'{oid}, properties_json'), keep=True),
            c.guide_fact(r'not evidence of absent')]


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError, TypeError, IndexError, StopIteration):
            got = []
        if got:
            used.append(fn.__name__)
            for f in got:
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
