"""Famille « relevé mensuel ancien en tableau mois × années » (itération 19 : consommation mensuelle des Civic Offices de
Dublin, 2008 à 2011).

Reconnue à la STRUCTURE : un CSV dont la première colonne porte au moins dix noms de mois (orthographe approchée admise,
« Febuary ») et une ligne de totaux, et dont les autres en-têtes sont des années. Les mois sont reconnus par leurs trois
premières lettres. Les cellules vides sont des mois non renseignés (jamais des zéros). La fiche catalogue (JSON CKAN)
fournit la description de la série ; le tableau ne porte aucune unité, ce que les outils disent plutôt que de la
supposer. Bibliothèque standard seule.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text
import csv

NAME = 'monthly'
_CACHE: dict = {}
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']


def q2(x, d=2):
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def th(n):
    return f'{int(n):,}'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").split())


class Table:
    def __init__(self, src):
        self.src, self.name = src, src.name
        self.ok = False
        if src.path.stat().st_size > 200_000:                  # un tableau mois × années tient en quelques kilo-octets
            return
        with open(src.path, encoding='utf-8-sig', newline='') as f:
            rows = [r for r in csv.reader(f) if any(x.strip() for x in r)]
        if len(rows) < 12:
            return
        head = rows[0]
        self.years = [h.strip() for h in head[1:]]
        if not self.years or not all(re.fullmatch(r'(19|20)\d\d', y) for y in self.years):
            return
        self.month_row, self.total, self.labels = {}, None, {}
        for r in rows[1:]:
            lab = r[0].strip()
            m = next((i for i, mn in enumerate(MONTHS) if lab[:3].lower() == mn[:3].lower()), None)
            if m is not None and m not in self.month_row:
                self.month_row[m] = r[1:]
                self.labels[m] = lab
            elif re.match(r'total', lab, re.I):
                self.total = (lab, r[1:])
        self.ok = len(self.month_row) >= 10 and self.total is not None

    def col(self, y):
        j = self.years.index(y)
        vals = {m: (r[j].strip() if j < len(r) else '') for m, r in self.month_row.items()}
        tot = self.total[1][j].strip() if j < len(self.total[1]) else ''
        return vals, tot

    def filled(self, y):
        vals, _ = self.col(y)
        return [(m, int(v.replace(',', ''))) for m, v in sorted(vals.items()) if v]

    def loc(self, y, what=''):
        return f'{self.name}, column {y}' + (f', {what}' if what else '')


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'")
        self.low = low(self.text)
        self.t, self.meta = None, None
        for s in q.sources:
            if s.ext == '.csv':
                key = ('mt', str(s.path))
                if key not in _CACHE:
                    try:
                        t = Table(s)
                        _CACHE[key] = t if t.ok else None
                    except (OSError, ValueError, IndexError):
                        _CACHE[key] = None
                self.t = _CACHE[key] or self.t
        if not self.t:
            return
        for s in q.sources:
            if s.ext == '.json':
                try:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('result'), dict):
                        self.meta = (s, d['result'])
                except ValueError:
                    pass

    @property
    def ok(self):
        return self.t is not None

    def years(self):
        return [y for y in dict.fromkeys(re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', self.text)) if y in self.t.years]

    def mname(self, m):
        return MONTHS[m]


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


@skill
def catalogue_start(c: Ctx):
    if not (_has(c.low, r'catalogue', r'description') and _has(c.low, r'full', r'populated')):
        return []
    m = re.search(r'\b((?:19|20)\d\d) column', c.low)
    cat = set(re.findall(r'from [a-z]+ ((?:19|20)\d\d)', c.low))
    y = m.group(1) if m else next((y for y in c.years() if y not in cat), None)
    if not (y and y in c.t.years):
        return []
    t = c.t
    fil = t.filled(y)
    _, tot = t.col(y)
    s = sum(v for _, v in fil)
    out = [Fact(('Yes' if len(fil) == 12 else 'No') + f': the {y} column has {len(fil)} populated months summing to {th(s)}'
                + (f', matching its {t.total[0]} row ({th(int(tot))})' if tot and int(tot) == s else (f'; its {t.total[0]} row shows {tot}' if tot else '')) + '.',
                t.src.sid, t.loc(y, f'{len(fil)} months and {t.total[0]}'), must=[len(fil), th(s)], keep=True)]
    if c.meta:
        n = c.meta[1].get('notes', '')
        m = re.search(r'(readings are available monthly from [A-Z][a-z]+ \d{4})', n)
        if m:
            out.append(Fact(f'The catalogue notes say the {m.group(1)}; the files do not explain the difference.', c.meta[0].sid, f'{c.meta[0].name}, result.notes',
                            keep=True))
    return out


@skill
def total_check(c: Ctx):
    if not (_has(c.low, r'total') and _has(c.low, r'adding the months', r'recompute', r'sum of the months', r'agree')):
        return []
    ys = c.years()
    if not ys:
        return []
    y, t = ys[0], c.t
    fil = t.filled(y)
    _, tot = t.col(y)
    s = sum(v for _, v in fil)
    if not tot:
        return []
    ok = int(tot.replace(',', '')) == s
    return [Fact(f'The {len(fil)} monthly entries for {y} add up to {th(s)}; the {t.total[0]} row shows {th(int(tot))}, so they '
                 + ('agree exactly.' if ok else f'differ by {th(abs(s - int(tot)))}.'), t.src.sid, t.loc(y, f'{len(fil)} months and {t.total[0]}'),
                 must=[th(s), th(int(tot))], keep=True)]


@skill
def peak_month(c: Ctx):
    if not (_has(c.low, r'highest monthly', r'peak') and len(c.years()) >= 2):
        return []
    t = c.t
    res = []
    for y in c.years()[:2]:
        fil = t.filled(y)
        m, v = max(fil, key=lambda x: x[1])
        res.append((y, m, v))
    same = res[0][1] == res[1][1]
    return [Fact('; '.join(f'{y} peak: {c.mname(m)} ({th(v)})' for y, m, v in res) + '.', t.src.sid, '; '.join(t.loc(y, c.mname(m)) for y, m, _ in res),
                 must=[th(v) for *_, v in res], keep=True),
            Fact('Yes: the peak stayed in the same month.' if same else 'No: the peak moved to a different month.', t.src.sid, t.loc(res[1][0], c.mname(res[1][1])),
                 keep=True)]


@skill
def co2(c: Ctx):
    if not _has(c.low, r'co2', r'carbon', r'emission'):
        return []
    ys = c.years()
    t = c.t
    y = ys[0] if ys else t.years[-1]
    _, tot = t.col(y)
    out = [Fact(f'No: the table gives the {y} total ({th(int(tot)) if tot else "blank"}) with no unit and no statement of which fuel it measures, so it cannot be '
                'converted to tonnes of CO2 as it stands.', t.src.sid, t.loc(y, t.total[0]), keep=True)]
    n = c.meta[1].get('notes', '') if c.meta else ''
    if re.search(r'gas and electricity', n, re.I):
        out.append(Fact('The catalogue describes gas and electricity readings, so first we need the unit (e.g. kWh), the gas/electricity split of the figures, and '
                        f'an emission factor for each fuel for {y}.', c.meta[0].sid, f'{c.meta[0].name}, result.notes', keep=True))
    else:
        out.append(Fact(f'We would need the unit, the fuel measured and an emission factor for {y}.', t.src.sid, t.loc(y), keep=True))
    return out


@skill
def partial_year(c: Ctx):
    if not (_has(c.low, r'how many months', r'populated') and _has(c.low, r'blank', r'missing', r'reduction')):
        return []
    ys = c.years()
    if not ys:
        return []
    t, y = c.t, ys[0]
    fil = t.filled(y)
    gone = [c.mname(m) for m in sorted(t.month_row) if m not in dict(fil)]
    s = sum(v for _, v in fil)
    rng = lambda ms: f'{ms[0]} to {ms[-1]}' if len(ms) > 2 else ' and '.join(ms)
    ref = [x for x in ys[1:] if x in t.years]
    return [Fact(f'{y}: {len(fil)} months populated ({rng([c.mname(m) for m, _ in fil])}, sum {th(s)}); {len(gone)} blank ({rng(gone)}).', t.src.sid,
                 t.loc(y, f'{len(fil)} filled cells'), must=[len(fil), len(gone), th(s)], keep=True),
            Fact(f'No: a {len(fil)}-month sum cannot be reported as a full-year reduction against ' + (ref[0] if ref else 'a full year') +
                 '; compare the same months instead.', t.src.sid, t.loc(y, 'blank cells'), keep=True)]


@skill
def same_months(c: Ctx):
    ys = c.years()
    m = re.search(r'(january|february|march|april|may|june|july|august|september|october|november|december) (?:through|to|-) '
                  r'(january|february|march|april|may|june|july|august|september|october|november|december)', c.low)
    if not (m and len(ys) >= 2):
        return []
    t = c.t
    a, b = [MONTHS.index(x.capitalize()) for x in m.groups()]
    span = list(range(a, b + 1))
    y0, y1 = ys[0], ys[1]
    v0, v1 = dict(t.filled(y0)), dict(t.filled(y1))
    if not all(k in v0 and k in v1 for k in span):
        return []
    s0, s1 = sum(v0[k] for k in span), sum(v1[k] for k in span)
    ch = q2(Decimal(s1 - s0) / s0 * 100)
    return [Fact(f'{MONTHS[a]} to {MONTHS[b]}: {th(s0)} in {y0} and {th(s1)} in {y1}, a change of {ch:+}% relative to {y0}.', t.src.sid,
                 f'{t.name}, columns {y0} and {y1}, {MONTHS[a][:3]}-{MONTHS[b][:3]}', must=[th(s0), th(s1), ch], keep=True)]


_ORDER = ['catalogue_start', 'total_check', 'peak_month', 'co2', 'partial_year', 'same_months']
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
