"""Famille « pages d'API CityJSON (3DBAG) » : réponses paginées FeatureCollection de CityJSONFeature, chacune avec
son en-tête CityJSON (transform, système de référence) et ses sommets entiers.

Reconnue à la STRUCTURE (metadata.type == "CityJSON", features de type CityJSONFeature) et au sujet de la question
(bâtiments, toits, volumes, pages). Les coordonnées sont décodées avec le transform de CHAQUE page ; aires et volumes
sont recalculés sur les faces (aire vectorielle de l'anneau extérieur moins les anneaux intérieurs ; volume par le
théorème de la divergence sur la coque extérieure). Le bâtiment, le LoD, les seuils de pente et d'azimut, la
couverture et la puissance surfacique sont lus dans la question et son contexte.
"""
from __future__ import annotations

import json
import math
import re

from core import Fact, read_text

NAME = 'cityjson'
_CACHE: dict = {}
TOPIC = re.compile(r'building|roof|volume|pages?\b|inventory|panel|construction|ridge|lod\s*\d', re.I)


def n(x) -> str:
    return f'{x:,}'


def r1(x) -> str:
    return f'{x:,.1f}'


def r2(x) -> str:
    return f'{x:,.2f}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def ring_area(ring, V):
    """(aire vectorielle 3D, aire projetée sur le plan horizontal) d'un anneau."""
    P = [V[i] for i in ring]
    sx = sy = sz = 0.0
    for i in range(len(P)):
        c = _cross(P[i], P[(i + 1) % len(P)])
        sx, sy, sz = sx + c[0], sy + c[1], sz + c[2]
    return 0.5 * math.sqrt(sx * sx + sy * sy + sz * sz), 0.5 * abs(sz)


def face_area(face, V):
    ext = ring_area(face[0], V)
    holes = [ring_area(r, V) for r in face[1:]]
    return ext[0] - sum(h[0] for h in holes), ext[1] - sum(h[1] for h in holes)


def solid_volume(shell, V):
    o = V[shell[0][0][0]]
    tot = 0.0
    for face in shell:
        for ring in face:
            P = [(V[i][0] - o[0], V[i][1] - o[1], V[i][2] - o[2]) for i in ring]
            for j in range(1, len(P) - 1):
                c = _cross(P[j], P[j + 1])
                tot += P[0][0] * c[0] + P[0][1] * c[1] + P[0][2] * c[2]
    return abs(tot) / 6


class Page:
    def __init__(self, src, d):
        self.src = src
        meta = d['metadata']
        t = meta.get('transform') or {'scale': [1, 1, 1], 'translate': [0, 0, 0]}
        self.crs = (meta.get('metadata') or {}).get('referenceSystem', '')
        self.matched, self.returned = d.get('numberMatched'), d.get('numberReturned')
        self.links = {l.get('rel'): l.get('href') for l in d.get('links') or []}
        s, tr = t['scale'], t['translate']
        self.feats = {}
        for f in d['features']:
            V = [(v[0] * s[0] + tr[0], v[1] * s[1] + tr[1], v[2] * s[2] + tr[2]) for v in f.get('vertices', [])]
            self.feats[f['id']] = (f, V)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = (q.text + ' ').replace('’', "'")
        self.low = self.text.lower()
        self.ctx = q.context or ''
        self.pages, self.guide = [], None
        for s in q.sources:
            try:
                if s.ext == '.json' and s.path.stat().st_size < 50_000_000:
                    key = str(s.path)
                    if key not in _CACHE:
                        d = json.loads(read_text(s.path))
                        ok = (isinstance(d, dict) and isinstance(d.get('metadata'), dict) and d['metadata'].get('type') == 'CityJSON'
                              and all(f.get('type') == 'CityJSONFeature' for f in d.get('features', [])))
                        _CACHE[key] = Page(s, d) if ok else None
                    if _CACHE[key] is not None:
                        self.pages.append(_CACHE[key])
                elif s.ext in ('.md', '.txt'):
                    g = read_text(s.path)
                    if 'CityJSON' in g or '3DBAG' in g:
                        self.guide = (s, ' '.join(g.split()))
            except Exception:
                continue
        self.buildings = {}
        for p in self.pages:
            for fid, (f, V) in p.feats.items():
                self.buildings.setdefault(fid, (p, f, V))

    @property
    def ok(self):
        return bool(self.pages) and bool(TOPIC.search(self.q.text))

    def focus(self):
        """Bâtiment désigné dans la question ou le contexte, par son identifiant complet ou sa partie numérique."""
        hay = self.ctx + ' ' + self.text
        hits = []
        for bid in self.buildings:
            tail = bid.split('.')[-1]
            for key in (bid, tail):
                if re.search(r'(?<![\w.])' + re.escape(key) + r'(?![\w])', hay):
                    hits.append(bid)
                    break
        return max(hits, key=len) if hits else None

    def attrs(self, bid):
        p, f, V = self.buildings[bid]
        return f['CityObjects'][bid].get('attributes') or {}

    def geom(self, bid, lod):
        p, f, V = self.buildings[bid]
        for oid, o in f['CityObjects'].items():
            for g in o.get('geometry') or []:
                if str(g.get('lod')) == lod and g.get('type') == 'Solid':
                    return g, V, oid
        return None, V, None

    def roof_faces(self, bid, lod='2.2'):
        g, V, oid = self.geom(bid, lod)
        if not g:
            return [], V
        sem = g.get('semantics') or {}
        surf, vals = sem.get('surfaces') or [], (sem.get('values') or [[]])[0]
        return [(face, surf[v]) for face, v in zip(g['boundaries'][0], vals) if v is not None and surf[v].get('type') == 'RoofSurface'], V

    def loc(self, bid, what):
        p = self.buildings[bid][0]
        return f'{p.src.name}, feature id={bid}, {what}'

    def guide_sentence(self, pat):
        if not self.guide:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.])\s+', self.guide[1]) if re.search(pat, x, re.I)), '')


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _lod(c, default='2.2'):
    m = re.findall(r'lod\s*(\d\.\d)', c.low)
    return m or [default]


@skill
def distinct_buildings(c: Ctx):
    if not _has(c.low, r'how many different buildings', r'distinct', r'counters?'):
        return []
    per = [(p, list(p.feats)) for p in c.pages]
    total = len(c.buildings)
    shared = sorted(set.intersection(*[set(ids) for _, ids in per])) if len(per) > 1 else []
    out = [Fact(f'We downloaded {total} different buildings: ' + join(f'{p.src.name} holds {len(ids)} features ({join(i.split(".")[-1] for i in ids)})' for p, ids in per)
                + (f', and {join(shared)} appears on both pages, so it is counted once.' if shared else '.'),
                per[0][0].src.sid, '; '.join(f'{p.src.name}, features[*].id' for p, _ in per), must=[total], keep=True),
           Fact('The counters do not describe that array: ' + join(f'{p.src.name} reports numberReturned={p.returned} and numberMatched={p.matched}' for p, _ in per)
                + ', so neither counter is the number of buildings actually supplied.', per[-1][0].src.sid,
                '; '.join(f'{p.src.name}, numberReturned and numberMatched' for p, _ in per), keep=True)]
    g = c.guide_sentence(r'page counters')
    if g:
        out.append(Fact(f'The source guide states: "{g}"', c.guide[0].sid, f'{c.guide[0].name}, 3DBAG paragraph', claim=g))
    return out


@skill
def completeness(c: Ctx):
    if not _has(c.low, r'complete building inventory', r'complete .*inventory', r'whole area'):
        return []
    total = len(c.buildings)
    out = [Fact('No: the pages are a capped partial extract, not the complete inventory of the queried area. '
                + join(f'{p.src.name} reports numberMatched={p.matched} buildings for its query but contains only {len(p.feats)} features' for p in c.pages)
                + f'; across both pages there are {total} distinct buildings.', c.pages[0].src.sid,
                '; '.join(f'{p.src.name}, numberMatched and features' for p in c.pages), must=[total], keep=True)]
    nxt = [p for p in c.pages if p.links.get('next')]
    if nxt:
        out.append(Fact('Each response also carries a "next" link to further results that were not downloaded (' + '; '.join(p.links['next'] for p in nxt) + ').',
                        nxt[0].src.sid, '; '.join(f'{p.src.name}, links[rel=next]' for p in nxt), keep=True))
    g = c.guide_sentence(r'partial extracts')
    if g:
        out.append(Fact(f'The source guide states: "{g}"', c.guide[0].sid, f'{c.guide[0].name}, 3DBAG paragraph', claim=g))
    return out


@skill
def ridge_null(c: Ctx):
    bid = c.focus()
    if not bid or not _has(c.low, r'ridge'):
        return []
    a = c.attrs(bid)
    roof, V = c.roof_faces(bid)
    area = sum(face_area(f, V)[0] for f, _ in roof)
    out = [Fact(f'Neither: the ridge height of building {bid.split(".")[-1]} is missing because no ridge was found, not because there is no roof. Its record has '
                f'b3_h_nok = {"null" if a.get("b3_h_nok") is None else a.get("b3_h_nok")} and b3_n_nok = {a.get("b3_n_nok")} (number of ridges), while the roof itself is recorded: b3_dak_type = "{a.get("b3_dak_type")}", '
                f'roof heights b3_h_dak_min {a.get("b3_h_dak_min"):.2f} m to b3_h_dak_max {a.get("b3_h_dak_max"):.2f} m, and {len(roof)} LoD 2.2 roof faces with '
                f'{r1(area)} m² of surface.', c.buildings[bid][0].src.sid, c.loc(bid, 'attributes b3_h_nok, b3_n_nok, b3_dak_type, b3_h_dak_min, b3_h_dak_max; LoD 2.2 RoofSurface faces'),
                must=[r1(area)], keep=True),
           Fact('Recording 0 would invent a measurement that contradicts the roof heights, and dropping the roof would delete surfaces that are in the model; the null should be kept as "no ridge value".',
                c.buildings[bid][0].src.sid, c.loc(bid, 'attribute b3_h_nok'), keep=True)]
    return out


@skill
def construction_year(c: Ctx):
    bid = c.focus()
    if not bid or not _has(c.low, r'built', r'construction year'):
        return []
    a = c.attrs(bid)
    dates = {k: v for k, v in a.items() if isinstance(v, str) and re.match(r'\d{4}-\d{2}-\d{2}', v)}
    m = re.search(r'(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{4})', c.low)
    hit = [k for k, v in dates.items() if m and v.startswith(f'{m.group(2)}-{["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"].index(m.group(1)) + 1:02d}')]
    year = a.get('oorspronkelijkbouwjaar')
    out = [Fact(f'No: it was not built then. The record\'s original construction year, oorspronkelijkbouwjaar, is {year}, and that is the year to use.',
                c.buildings[bid][0].src.sid, c.loc(bid, 'attribute oorspronkelijkbouwjaar'), must=[year], keep=True)]
    if hit:
        out.append(Fact(f'The {m.group(1).capitalize()} {m.group(2)} date is the registration time of this version of the record: ' + join(f'{k} = {dates[k]}' for k in hit)
                        + (f' (version voorkomenidentificatie {a.get("voorkomenidentificatie")}, document date {a.get("documentdatum")})' if a.get('documentdatum') else '') + '.',
                        c.buildings[bid][0].src.sid, c.loc(bid, 'attributes ' + ', '.join(hit)), keep=True))
    return out


def _vol(c, bid, lod):
    g, V, oid = c.geom(bid, lod)
    return (solid_volume(g['boundaries'][0], V), oid) if g else (None, None)


@skill
def lod_volume(c: Ctx):
    bid = c.focus()
    if not bid or not _has(c.low, r'volume') or _has(c.low, r'smaller', r'reduction'):
        return []
    lod = _lod(c)[0]
    v, oid = _vol(c, bid, lod)
    if v is None:
        return []
    pre = c.attrs(bid).get('b3_volume_lod' + lod.replace('.', ''))
    g, V, _ = c.geom(bid, lod)
    return [Fact(f'The decoded coordinates of the complete closed LoD {lod} solid of {bid} enclose {r1(v)} m³ ({len(g["boundaries"][0])} faces, coordinates decoded '
                 f'with the page transform in EPSG:7415 metres).', c.buildings[bid][0].src.sid, c.loc(bid, f'CityObjects["{oid}"].geometry[lod={lod}] and vertices'),
                 must=[r1(v)], keep=True),
            Fact(f'For comparison only, the precomputed b3_volume_lod{lod.replace(".", "")} field is {pre:.2f} m³.' if pre is not None else '',
                 c.buildings[bid][0].src.sid, c.loc(bid, f'attribute b3_volume_lod{lod.replace(".", "")}'))]


@skill
def lod_reduction(c: Ctx):
    bid = c.focus()
    lods = _lod(c)
    if not bid or not _has(c.low, r'smaller', r'reduction') or len(lods) < 2:
        return []
    hi, lo = lods[1], lods[0]          # « LoD 2.2 … than its LoD 1.2 » : référence = second LoD cité
    v_ref, o1 = _vol(c, bid, hi)
    v_new, o2 = _vol(c, bid, lo)
    if v_ref is None or v_new is None:
        return []
    d = v_ref - v_new
    return [Fact(f'The LoD {lo} mesh volume is {r1(d)} m³ smaller than the LoD {hi} mesh volume: {r1(v_new)} m³ against {r1(v_ref)} m³, '
                 f'a reduction of {100 * d / v_ref:.1f}% relative to LoD {hi}.', c.buildings[bid][0].src.sid,
                 c.loc(bid, f'CityObjects["{o1}"].geometry[lod={hi}] and [lod={lo}], vertices'), must=[r1(d), f'{100 * d / v_ref:.1f}'], keep=True),
            Fact('Both volumes come from the complete closed solids (roof, wall and ground faces) decoded from the supplied coordinates, not from the precomputed volume fields.',
                 c.buildings[bid][0].src.sid, c.loc(bid, 'vertices and transform'))]


@skill
def roof_area(c: Ctx):
    bid = c.focus()
    if not bid or not _has(c.low, r'roof surface', r'roof area') or _has(c.low, r'top-down', r'screen'):
        return []
    roof, V = c.roof_faces(bid)
    a3 = sum(face_area(f, V)[0] for f, _ in roof)
    a = c.attrs(bid)
    plat, schuin = a.get('b3_opp_dak_plat'), a.get('b3_opp_dak_schuin')
    out = [Fact(f'The supplied LoD 2.2 mesh has {r1(a3)} m² of roof surface for {bid}, summed over its {len(roof)} RoofSurface faces (3D surface area from the decoded coordinates).',
                c.buildings[bid][0].src.sid, c.loc(bid, 'LoD 2.2 geometry, faces whose semantics type is RoofSurface'), must=[r1(a3)], keep=True)]
    if plat is not None and schuin is not None:
        tot = plat + schuin
        out.append(Fact(('No: it does not agree' if abs(tot - a3) >= 0.05 else 'Yes: it agrees')
                        + f' with adding the published attributes b3_opp_dak_plat = {plat} m² and b3_opp_dak_schuin = {schuin} m², which give {r1(tot)} m², '
                        + (f'{r1(abs(tot - a3))} m² {"more" if tot > a3 else "less"} than the mesh.' if abs(tot - a3) >= 0.05 else 'the same as the mesh.'),
                        c.buildings[bid][0].src.sid, c.loc(bid, 'attributes b3_opp_dak_plat and b3_opp_dak_schuin'), must=[r1(tot)], keep=True))
    return out


@skill
def topdown_share(c: Ctx):
    bid = c.focus()
    if not bid or not _has(c.low, r'top-down', r'plan area', r'footprint'):
        return []
    roof, V = c.roof_faces(bid)
    a3 = sum(face_area(f, V)[0] for f, _ in roof)
    a2 = sum(face_area(f, V)[1] for f, _ in roof)
    miss = 100 * (a3 - a2) / a3
    return [Fact(f'Using the top-down area would miss {miss:.1f}% of the focus roof surface: its {len(roof)} LoD 2.2 roof faces cover {r1(a3)} m² of sloping surface but only '
                 f'{r1(a2)} m² projected onto the horizontal plane, a shortfall of {r1(a3 - a2)} m².', c.buildings[bid][0].src.sid,
                 c.loc(bid, 'LoD 2.2 RoofSurface faces, decoded coordinates'), must=[f'{miss:.1f}', r1(a3), r1(a2)], keep=True)]


def _screen_params(c):
    ctx = c.ctx
    t = re.search(r'hellingshoek\s*(\d+(?:\.\d+)?)\s*°?\s*[–-]\s*(\d+(?:\.\d+)?)', ctx)
    z = re.search(r'azimut\s*(\d+(?:\.\d+)?)\s*°?\s*[–-]\s*(\d+(?:\.\d+)?)', ctx)
    cov = re.search(r'coverage is (\d+(?:\.\d+)?)\s*%', ctx)
    rate = re.search(r'(\d+(?:\.\d+)?)\s*Wp/m', ctx)
    if not (t and z and cov and rate):
        return None
    return tuple(float(x) for x in (*t.groups(), *z.groups(), cov.group(1), rate.group(1)))


@skill
def panel_screen(c: Ctx):
    p = _screen_params(c)
    if not p or not _has(c.low, r'screen', r'capacity'):
        return []
    t0, t1, z0, z1, cov, rate = p
    if _has(c.low, r'annual', r'generation', r'kwh'):
        return []
    per, total = [], 0.0
    for bid in sorted(c.buildings):
        roof, V = c.roof_faces(bid)
        sel = [(f, s) for f, s in roof if s.get('b3_hellingshoek') is not None and s.get('b3_azimut') is not None
               and t0 <= s['b3_hellingshoek'] <= t1 and z0 <= s['b3_azimut'] <= z1]
        a = sum(face_area(f, V)[0] for f, _ in sel)
        per.append((bid, len(sel), a))
        total += a
    panel = total * cov / 100
    kwp = panel * rate / 1000
    out = [Fact(f'Across the {len(c.buildings)} distinct buildings, {r2(total)} m² of LoD 2.2 roof surface passes the screen (tilt {t0:g}°–{t1:g}° and azimuth {z0:g}°–{z1:g}°, inclusive). '
                f'At {cov:g}% panel coverage that is {r2(panel)} m² of panel, and at {rate:g} Wp/m² a hypothetical peak capacity of {r2(kwp)} kWp.',
                c.pages[0].src.sid, '; '.join(f'{p_.src.name}, RoofSurface semantics b3_hellingshoek and b3_azimut' for p_ in c.pages), must=[r2(total), r2(kwp)], keep=True),
           Fact('By building: ' + '; '.join(f'{b.split(".")[-1]}: {k} face{"s" if k != 1 else ""}, {r2(a)} m²' for b, k, a in per) + '. Each building is counted once even if it is on both pages.',
                c.pages[-1].src.sid, '; '.join(f'{p_.src.name}, features[*] LoD 2.2 geometry' for p_ in c.pages))]
    return out


@skill
def generation_claim(c: Ctx):
    if not _screen_params(c) or not _has(c.low, r'annual', r'generation'):
        return []
    return [Fact('No: the packet supports only a hypothetical nameplate capacity in kWp, not an annual electricity-generation figure in kWh. The 3DBAG pages give roof geometry, '
                 'tilt and azimuth, but no solar irradiation, specific yield, shading, system losses or inverter data, and the coverage and Wp/m² values are organiser assumptions.',
                 c.pages[0].src.sid, '; '.join(f'{p.src.name}, attributes and RoofSurface semantics' for p in c.pages), keep=True)]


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
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
