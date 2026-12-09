"""Famille « statistiques de gaz d'un distributeur : séries mensuelles corrigées du climat et tableau annuel par région
et secteur » (itération 21 : GRDF).

Reconnue à la STRUCTURE de deux tables (CSV à point-virgule) :
- série mensuelle : une colonne de mois (« AAAA-MM-01 ») et, pour un même périmètre, un triplet de colonnes
  consommation_brute_<p>, consommation_corrigee_<p>, correction_climatique_<p> (unités lues dans la fiche catalogue, GWh) ;
- tableau annuel : année, libellé de région, libellé de secteur, nombre de points de livraison et consommation annuelle
  (unité dans le nom de colonne, MWh).
Les exports JSON sont les mêmes données (guide) : seul le CSV est lu. La fiche catalogue de la série mensuelle fournit
le changement de référence climatique. Le PDF de définitions est une image : la question qui en dépend n'est pas couverte.
Calculs en décimal exact, arrondis HALF_UP à la fin. Bibliothèque standard seule.
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text

NAME = 'grdf'
_CACHE: dict = {}
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
FR_MONTHS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']


def q(x, d=2):
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def g(x, d=0):
    v = q(x, d)
    return f'{v:,}'


def sg(x, d=0):
    v = q(x, d)
    return f'{v:+,}'


def plain(s) -> str:
    s = unicodedata.normalize('NFKD', str(s))
    return ' '.join(''.join(ch for ch in s if not unicodedata.combining(ch)).lower().replace('-', ' ').replace('’', "'").split())


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").split())


def read_semicolon(src):
    if src.path.stat().st_size > 5_000_000:
        return [], []
    txt = read_text(src.path)
    first = txt.split('\n', 1)[0]
    if first.count(';') < 3:
        return [], []
    rd = csv.DictReader(io.StringIO(txt.lstrip('﻿')), delimiter=';')
    rows = list(rd)
    return list(rd.fieldnames or []), rows


class Monthly:
    def __init__(self, src, cols, rows):
        self.src, self.name = src, src.name
        self.mcol = next((c for c in cols if rows and re.fullmatch(r'\d{4}-\d{2}-01', rows[0].get(c, ''))), None)
        scopes = [c[len('consommation_brute_'):] for c in cols if c.startswith('consommation_brute_')]
        self.scopes = [s for s in scopes if f'consommation_corrigee_{s}' in cols and f'correction_climatique_{s}' in cols]
        self.vcol = next((c for c in cols if c.lower() == 'version'), None)
        self.by = {r[self.mcol][:7]: (k, r) for k, r in enumerate(rows, 2)} if self.mcol else {}
        self.ok = bool(self.mcol and self.scopes and self.by)
        self.unit = 'GWh'

    def v(self, ym, kind, scope):
        return Decimal(self.by[ym][1][f'{kind}_{scope}'])

    def loc(self, ym):
        return f'{self.name}, row {self.by[ym][0]} ({ym})'


class Annual:
    def __init__(self, src, cols, rows):
        self.src, self.name = src, src.name
        pick = lambda *ws: next((c for c in cols if all(w in c.lower() for w in ws)), None)
        self.year, self.region = pick('annee'), pick('libelle', 'region')
        self.sector, self.points = pick('secteur'), pick('points_de_livraison')
        self.cons = pick('consommation_annuelle')
        self.unit = 'MWh' if self.cons and self.cons.lower().endswith('mwh') else 'kWh' if self.cons and self.cons.lower().endswith('kwh') else ''
        self.rows = rows
        self.ok = all((self.year, self.region, self.sector, self.points, self.cons, self.unit))

    def find(self, year, region, sector):
        hits = [(k, r) for k, r in enumerate(self.rows, 2) if r[self.year] == year and plain(r[self.region]) == region and plain(r[self.sector])[:5] == sector[:5]]
        return hits

    def total(self, year, region, sector):
        hits = self.find(year, region, sector)
        if not hits:
            return None
        n = sum(Decimal(r[self.points]) for _, r in hits)
        e = sum(Decimal(r[self.cons]) for _, r in hits)
        lab = hits[0][1][self.region]
        return n, e, lab, f'{self.name}, row {hits[0][0]} ({year}, {lab}, {hits[0][1][self.sector]})' + (f' +{len(hits) - 1}' if len(hits) > 1 else '')


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'")
        self.low = low(self.text)
        self.m = self.a = self.meta = None
        for s in q.sources:
            if s.ext != '.csv':
                continue
            key = ('grdf', str(s.path))
            if key not in _CACHE:
                try:
                    cols, rows = read_semicolon(s)
                    obj = None
                    if any(c.startswith('consommation_brute_') for c in cols):
                        obj = Monthly(s, cols, rows)
                    elif any('points_de_livraison' in c for c in cols):
                        obj = Annual(s, cols, rows)
                    _CACHE[key] = obj if obj is not None and obj.ok else None
                except (OSError, ValueError, KeyError, csv.Error):
                    _CACHE[key] = None
            obj = _CACHE[key]
            if isinstance(obj, Monthly):
                self.m = obj
            elif isinstance(obj, Annual):
                self.a = obj
        if not (self.m or self.a):
            return
        for s in q.sources:
            if s.ext == '.json' and s.path.stat().st_size < 200_000:
                try:
                    d = json.loads(read_text(s.path))
                except ValueError:
                    continue
                if isinstance(d, dict) and self.m and re.search(r'correction', str(d.get('dataset_id', '')), re.I):
                    self.meta = (s, d)

    @property
    def ok(self):
        return bool(self.m or self.a)

    def scope(self):
        sc = self.m.scopes
        return next((s for s in sc if s in self.low), sc[0])

    def months(self):
        """(AAAA-MM, nom) cités : « January 2024 », « July 2026 »."""
        out = []
        for m in re.finditer(r'\b(' + '|'.join(MONTHS) + r')\s+((?:19|20)\d\d)\b', self.text):
            out.append((f'{m.group(2)}-{MONTHS.index(m.group(1)) + 1:02d}', f'{m.group(1)} {m.group(2)}'))
        return out

    def years(self):
        return list(dict.fromkeys(re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', self.text)))

    def regions(self):
        if not self.a:
            return []
        names = {plain(r[self.a.region]) for r in self.a.rows}
        pq = plain(self.text)
        return [n for _, n in sorted((pq.find(n), n) for n in names if pq.find(n) >= 0)]

    def sector(self):
        for w in ('residenti', 'tertia', 'industr', 'agricult'):
            if w in plain(self.text):
                return w
        return 'residenti'


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ================================================================= série mensuelle
@skill
def reference_climate(c: Ctx):
    if not (c.m and c.meta and _has(c.low, r'reference climate', r'climate reference')):
        return []
    d = c.meta[1]
    desc = html.unescape(re.sub(r'<[^>]+>', ' ', str(d.get('metas', {}).get('default', {}).get('description', ''))))
    desc = ' '.join(desc.split())
    m = re.search(r'A partir de\s+([a-zéû]+)\s+(\d{4})\s*,\s*le calcul de la correction climatique s.appuie sur la nouvelle référence climatique, mise à jour par '
                  r'(.+?) pour la période (\d{4})-(\d{4})', desc)
    if not m:
        return []
    mon = MONTHS[FR_MONTHS.index(m.group(1))] if m.group(1) in FR_MONTHS else m.group(1)
    return [Fact(f'Yes: from {mon} {m.group(2)}, GRDF calculates the climate correction against the new reference climate updated by {m.group(3)} for '
                 f'{m.group(4)}-{m.group(5)} (catalogue description).', c.meta[0].sid, f'{c.meta[0].name}, metas.default.description', must=[m.group(2), m.group(4)],
                 keep=True),
            Fact(f'Corrected figures before and after {mon} {m.group(2)} are measured against different reference climates, so a before-and-after comparison '
                 'should say so.', c.meta[0].sid, f'{c.meta[0].name}, metas.default.description', keep=True)]


@skill
def reconcile(c: Ctx):
    ms = c.months()
    if not (c.m and ms and _has(c.low, r'reconcile', r'subtract')):
        return []
    ym, lab = ms[0]
    s, M = c.scope(), c.m
    if ym not in M.by:
        return []
    raw, cor, pub = M.v(ym, 'consommation_brute', s), M.v(ym, 'consommation_corrigee', s), M.v(ym, 'correction_climatique', s)
    gap = (cor - raw) - pub
    return [Fact(f'{lab} ({s.upper()}): corrected {g(cor)} - raw {g(raw)} = {g(cor - raw)} GWh; the published correction is {g(pub)} GWh.', M.src.sid,
                 M.loc(ym), must=[g(cor), g(raw), g(cor - raw), g(pub)], keep=True),
            Fact(('They match.' if gap == 0 else f'Mismatch: {g(abs(gap))} GWh between the two figures; the files do not say why.'), M.src.sid, M.loc(ym),
                 keep=True)]


@skill
def month_values(c: Ctx):
    ms = c.months()
    if not (c.m and ms and _has(c.low, r'\braw\b') and _has(c.low, r'corrected') and _has(c.low, r'percentage', r'how large')):
        return []
    ym, lab = ms[0]
    s, M = c.scope(), c.m
    if ym not in M.by:
        return []
    raw, cor, pub = M.v(ym, 'consommation_brute', s), M.v(ym, 'consommation_corrigee', s), M.v(ym, 'correction_climatique', s)
    ver = M.by[ym][1].get(M.vcol, '') if M.vcol else ''
    return [Fact(f'{lab}' + (f' (version "{ver}")' if ver else '') + f': raw {g(raw)} GWh and climate-corrected {g(cor)} GWh on the {s.upper()} network.', M.src.sid,
                 M.loc(ym), must=[g(raw), g(cor)], keep=True),
            Fact(f'The published correction is {sg(pub)} GWh, {q(pub / raw * 100)}% of raw' + (f' (corrected minus raw is {g(cor - raw)} GWh).' if cor - raw != pub
                                                                                         else '.'), M.src.sid, M.loc(ym), must=[q(pub / raw * 100)], keep=True)]


def _year_rows(c, y):
    M = c.m
    yms = [ym for ym in M.by if ym.startswith(f'{y}-')]
    return sorted(yms)


@skill
def year_ratio(c: Ctx):
    ys = c.years()
    if not (c.m and ys and _has(c.low, r'percentage of raw', r'as a percentage') and _has(c.low, r'annual totals?', r'as a whole')):
        return []
    s, M, y = c.scope(), c.m, ys[0]
    yms = _year_rows(c, y)
    if len(yms) != 12:
        return []
    raw = sum(M.v(ym, 'consommation_brute', s) for ym in yms)
    cor = sum(M.v(ym, 'consommation_corrigee', s) for ym in yms)
    return [Fact(f'{y} totals (12 months, {s.upper()}): corrected {g(cor)} GWh / raw {g(raw)} GWh = {q(cor / raw * 100)}%.', M.src.sid,
                 f'{M.name}, the 12 rows of {y}', must=[g(cor), g(raw), q(cor / raw * 100)], keep=True)]


@skill
def year_rollup(c: Ctx):
    ys = c.years()
    if not (c.m and ys and _has(c.low, r'roll up', r'twelve months', r'all 12 months') and _has(c.low, r'twh')):
        return []
    s, M, y = c.scope(), c.m, ys[0]
    yms = _year_rows(c, y)
    if len(yms) != 12:
        return []
    raw = sum(M.v(ym, 'consommation_brute', s) for ym in yms)
    cor = sum(M.v(ym, 'consommation_corrigee', s) for ym in yms)
    pub = sum(M.v(ym, 'correction_climatique', s) for ym in yms)
    return [Fact(f'{y}, 12 months ({s.upper()}): raw {q(raw / 1000)} TWh ({g(raw)} GWh), climate-corrected {q(cor / 1000)} TWh ({g(cor)} GWh); corrected minus raw '
                 f'= {sg(cor - raw)} GWh.', M.src.sid, f'{M.name}, the 12 rows of {y}', must=[q(raw / 1000), q(cor / 1000), g(cor - raw)], keep=True),
            Fact(f'The twelve published monthly corrections add up to {sg(pub)} GWh.', M.src.sid, f'{M.name}, correction_climatique_{s}, {y}', must=[g(pub)],
                 keep=True) if pub != cor - raw else None]


@skill
def biggest_correction(c: Ctx):
    ys = c.years()
    if not (c.m and ys and _has(c.low, r'biggest', r'largest') and _has(c.low, r'correction')):
        return []
    s, M, y = c.scope(), c.m, ys[0]
    yms = _year_rows(c, y)
    if not yms:
        return []
    best = max(yms, key=lambda ym: abs(M.v(ym, 'correction_climatique', s)))
    v = M.v(best, 'correction_climatique', s)
    return [Fact(f'{MONTHS[int(best[5:]) - 1]} {y}: {sg(v)} GWh, the largest {y} climate correction in magnitude ({s.upper()}); it is ' +
                 ('upward: corrected above raw.' if v > 0 else 'downward: corrected below raw.'), M.src.sid, M.loc(best), must=[g(v)], keep=True)]


# ================================================================= tableau annuel
def _pp(A, n, e):
    """Consommation par point en MWh (unité du tableau convertie)."""
    return e / n if A.unit == 'MWh' else e / n / 1000


@skill
def region_compare(c: Ctx):
    rs, ys = c.regions(), c.years()
    if not (c.a and len(rs) >= 2 and ys and _has(c.low, r'per (?:delivery )?point')):
        return []
    A, sec, y = c.a, c.sector(), ys[0]
    base = next((r for r in rs if re.search(rf'{re.escape(r)} as (?:the )?baseline', plain(c.text))), rs[-1])
    other = next(r for r in rs if r != base)
    t1, t0 = A.total(y, other, sec), A.total(y, base, sec)
    if not (t1 and t0):
        return []
    p1, p0 = _pp(A, t1[0], t1[1]), _pp(A, t0[0], t0[1])
    return [Fact(f'{y} {sec[:5] == "resid" and "residential" or sec} gas: {t1[2]} {t1[1]:,} MWh / {g(t1[0])} points = {q(p1)} MWh per point; {t0[2]} '
                 f'{t0[1]:,} MWh / {g(t0[0])} = {q(p0)} MWh per point.', A.src.sid, t1[3], must=[q(p1), q(p0)], keep=True),
            Fact(f'{t1[2]} is {q(abs(p1 - p0) / p0 * 100)}% ' + ('higher' if p1 > p0 else 'lower') + f' than {t0[2]} (baseline).', A.src.sid, t0[3],
                 must=[q(abs(p1 - p0) / p0 * 100)], keep=True)]


@skill
def point_change(c: Ctx):
    rs, ys = c.regions(), c.years()
    if not (c.a and rs and len(ys) >= 2 and _has(c.low, r'per (?:delivery )?point') and _has(c.low, r'rate', r'change')):
        return []
    A, sec = c.a, c.sector()
    y0, y1 = sorted(ys[:2])
    t0, t1 = A.total(y0, rs[0], sec), A.total(y1, rs[0], sec)
    if not (t0 and t1):
        return []
    p0, p1 = _pp(A, t0[0], t0[1]), _pp(A, t1[0], t1[1])
    cp, ce, cn = (p1 - p0) / p0 * 100, (t1[1] - t0[1]) / t0[1] * 100, (t1[0] - t0[0]) / t0[0] * 100
    return [Fact(f'{t1[2]}, residential, {y0} to {y1} (base {y0}): per delivery point {g(p0 * 1000, 1)} to {g(p1 * 1000, 1)} kWh, {sg(cp, 2)}%; total consumption '
                 f'{t0[1]:,} to {t1[1]:,} MWh, {sg(ce, 2)}%.', A.src.sid, t1[3], must=[q(cp), q(ce)], keep=True),
            Fact(('No: ' if q(cp) != q(ce) else 'Yes: ') + f'the delivery points also changed ({g(t0[0])} to {g(t1[0])}, {sg(cn, 2)}%), so per-point use and the total '
                 'move at different rates.' if q(cp) != q(ce) else 'Yes: ' + 'they move at the same rate.', A.src.sid, t0[3], keep=True)]


@skill
def per_point(c: Ctx):
    rs, ys = c.regions(), c.years()
    if not (c.a and rs and ys and _has(c.low, r'per (?:delivery )?point')):
        return []
    A, sec, y = c.a, c.sector(), ys[0]
    t = A.total(y, rs[0], sec)
    if not t:
        return []
    n, e, lab, loc = t
    kwh = e * 1000 / n if A.unit == 'MWh' else e / n
    return [Fact(f'{lab} {y}, residential: {e:,} MWh / {g(n)} delivery points = {q(kwh, 1):,} kWh per delivery point.', A.src.sid, loc,
                 must=[g(n), f'{q(kwh, 1):,}'], keep=True),
            Fact('It is gas use per delivery point (meter), not per resident; one point can serve one or several people.', A.src.sid, loc, keep=True)]


_ORDER = ['reference_climate', 'reconcile', 'month_values', 'year_ratio', 'year_rollup', 'biggest_correction', 'region_compare', 'point_change', 'per_point']
SKILLS.sort(key=lambda fn: _ORDER.index(fn.__name__))


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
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
    return facts, used
