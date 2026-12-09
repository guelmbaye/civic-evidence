"""Famille « programme de plantation : flux annuels et stock cumulé » (itération 19 : plan 100 000 arbres de Toulouse).

Reconnue à la STRUCTURE, sans lire les noms de colonnes : une table (CSV à point-virgule ou JSON de lignes) avec une
colonne d'années et quatre colonnes entières liées par deux identités vérifiées sur toutes les lignes :
plantations + abattages (signés négativement) = solde annuel, et solde cumulé = cumul précédent + solde annuel.
Les libellés affichés viennent de la fiche catalogue quand elle les donne. Le guide fourni précise que les flux annuels
et le stock cumulé ne s'additionnent pas de la même façon ; les outils calculent les deux. Bibliothèque standard seule.
"""
from __future__ import annotations

import csv
import io
import itertools
import json
import re
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text

NAME = 'plan'
_CACHE: dict = {}


def th(n):
    return f'{int(n):,}'


def q2(x, d=2):
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").split())


def _num(v):
    try:
        return int(str(v).replace('\xa0', '').replace(' ', ''))
    except ValueError:
        return None


class Series:
    def __init__(self, src):
        self.src, self.name = src, src.name
        self.rows, self.ok = [], False
        if src.path.stat().st_size > 200_000:                  # une série annuelle tient en quelques kilo-octets
            return
        txt = read_text(src.path)
        if src.ext == '.json':
            d = json.loads(txt)
            if isinstance(d, list) and all(isinstance(r, dict) for r in d):
                self.rows = [{k: v for k, v in r.items()} for r in d]
        elif src.ext == '.csv':
            dl = ';' if txt.split('\n', 1)[0].count(';') > txt.split('\n', 1)[0].count(',') else ','
            self.rows = list(csv.DictReader(io.StringIO(txt.lstrip('﻿')), delimiter=dl))
        self.ok = False
        if len(self.rows) < 3:
            return
        cols = list(self.rows[0])
        self.ycol = next((k for k in cols if all(re.fullmatch(r'(19|20)\d\d', str(r.get(k, ''))) for r in self.rows)), None)
        ints = [k for k in cols if k != self.ycol and all(_num(r.get(k)) is not None for r in self.rows)]
        if not self.ycol:
            return
        self.rows.sort(key=lambda r: str(r[self.ycol]))
        v = lambda k: [_num(r[k]) for r in self.rows]
        for net, plant, rem in itertools.permutations(ints, 3):
            if all(p + r == n for p, r, n in zip(v(plant), v(rem), v(net))) and all(x <= 0 for x in v(rem)):
                for cum in ints:
                    if cum in (net, plant, rem):
                        continue
                    cv, nv = v(cum), v(net)
                    if cv[0] == nv[0] and all(cv[i] == cv[i - 1] + nv[i] for i in range(1, len(cv))):
                        self.net, self.plant, self.rem, self.cum = net, plant, rem, cum
                        self.ok = True
                        return

    def val(self, year, k):
        r = next((r for r in self.rows if str(r[self.ycol]) == year), None)
        return _num(r[k]) if r else None

    def years(self):
        return [str(r[self.ycol]) for r in self.rows]

    def loc(self, year, *ks):
        return f'{self.name}, {self.ycol}={year}' + (': ' + ', '.join(ks) if ks else '') if year else f'{self.name}, ' + ', '.join(ks)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'")
        self.low = low(self.text)
        self.ss, self.meta, self.guide = [], None, None
        for s in q.sources:
            if s.ext in ('.csv', '.json'):
                key = ('plan', str(s.path))
                if key not in _CACHE:
                    try:
                        x = Series(s)
                        _CACHE[key] = x if x.ok else None
                    except (OSError, ValueError, KeyError, TypeError):
                        _CACHE[key] = None
                if _CACHE[key]:
                    self.ss.append(_CACHE[key])
        if not self.ss:
            return
        self.ss.sort(key=lambda x: x.src.ext != '.csv')        # le CSV d'abord, le JSON en second (même jeu, deux encodages)
        self.s = self.ss[0]
        for s in q.sources:
            if s.ext == '.json' and not any(x.src is s for x in self.ss):
                try:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('dataset_item'), dict):
                        self.meta = (s, d['dataset_item'])
                except ValueError:
                    pass
            elif s.ext in ('.txt', '.md'):
                t = read_text(s.path)
                if re.search(r'flows?', t) and re.search(r'stock', t):
                    self.guide = (s, t)

    @property
    def ok(self):
        return bool(self.ss)

    def years(self):
        return [y for y in dict.fromkeys(re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', self.text)) if y in self.s.years()]

    def nums(self):
        """Nombres de la question (12,000 ; 350 ; 125,000), années exclues."""
        return [int(x.replace(',', '')) for x in re.findall(r'(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(?![\d.%])', self.text)
                if not re.fullmatch(r'(19|20)\d\d', x)]

    def label(self, k):
        if self.meta:
            for f in self.meta[1].get('fields', []):
                if f.get('name') == k and f.get('label'):
                    return f'{f["label"]} ({k})'
        return k

    def gq(self, pat):
        if not self.guide:
            return ''
        flat = ' '.join(self.guide[1].split())
        m = re.search(pat, flat)
        return m.group(0) if m else ''


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


@skill
def hypothetical(c: Ctx):
    if not (_has(c.low, r'hypothetical') and _has(c.low, r'plantings?') and _has(c.low, r'removals?')):
        return []
    n = c.nums()
    ys = c.years()
    if len(n) < 3 or not ys:
        return []
    s, y = c.s, ys[0]
    base = s.val(y, s.cum)
    add, rem, bench = n[0], n[1], n[2]
    new = base + add - rem
    return [Fact(f'{th(base)} (published {y} cumulative net) + {th(add)} - {th(rem)} = {th(new)} trees.', s.src.sid, s.loc(y, s.cum),
                 must=[th(base), th(new)], keep=True),
            Fact(('Yes' if new >= bench else 'No') + f': that would be {th(abs(new - bench))} ' + ('above' if new >= bench else 'below') +
                 f' the {th(bench)} benchmark; a hypothetical, not an observation.', s.src.sid, s.loc(y, s.cum), must=[th(abs(new - bench))], keep=True)]


@skill
def totals(c: Ctx):
    if not (_has(c.low, r'total plantings', r'total removals') and _has(c.low, r'net')):
        return []
    s = c.s
    P = sum(s.val(y, s.plant) for y in s.years())
    R = sum(s.val(y, s.rem) for y in s.years())
    last = s.years()[-1]
    return [Fact(f'Across the {len(s.rows)} entries {s.years()[0]}-{last}: {th(P)} planted (gross) and {th(-R)} removed, a net addition of {th(P + R)}.',
                 s.src.sid, s.loc('', s.plant, s.rem), must=[th(P), th(-R), th(P + R)], keep=True),
            Fact(f'The net matches the published {last} cumulative entry ({th(s.val(last, s.cum))}); gross planting overstates the net gain by {th(-R)}.', s.src.sid,
                 s.loc(last, s.cum), must=[th(s.val(last, s.cum))], keep=True)]


@skill
def cumulative_sum(c: Ctx):
    if not (_has(c.low, r'cumulative') and _has(c.low, r'added every', r'adding every', r'summed', r'add(?:ed)? up')):
        return []
    s = c.s
    last = s.years()[-1]
    wrong = sum(s.val(y, s.cum) for y in s.years())
    g = c.gq(r'the cumulative net column is a stock accumulated since \d{4}')
    return [Fact(f'Use the latest cumulative entry, {th(s.val(last, s.cum))} for {last}, not the sum of the column ({th(wrong)}).', s.src.sid, s.loc(last, s.cum),
                 must=[th(s.val(last, s.cum)), th(wrong)], keep=True),
            Fact('Each cumulative value is already a running total (' + (g[0].lower() + g[1:] if g else 'a stock') + '), so adding the entries counts early '
                 'years several times.', c.guide[0].sid if (g and c.guide) else s.src.sid, f'{c.guide[0].name}, flows and stock' if (g and c.guide) else
                 s.loc('', s.cum), keep=True)]


@skill
def reconcile(c: Ctx):
    ys = c.years()
    if not (len(ys) >= 2 and _has(c.low, r'reconcile', r'intervening')):
        return []
    s = c.s
    a, b = ys[0], ys[-1]
    d = s.val(b, s.cum) - s.val(a, s.cum)
    mid = [y for y in s.years() if a < y <= b]
    an = [(y, s.val(y, s.net)) for y in mid]
    return [Fact(f'The cumulative net rose from {th(s.val(a, s.cum))} ({a}) to {th(s.val(b, s.cum))} ({b}), up {th(d)}.', s.src.sid, s.loc(b, s.cum),
                 must=[th(d)], keep=True),
            Fact(' + '.join(f'{th(v)} ({y})' for y, v in an) + f' = {th(sum(v for _, v in an))} annual net, ' +
                 ('which reconciles exactly.' if sum(v for _, v in an) == d else f'a gap of {th(d - sum(v for _, v in an))}.'), s.src.sid,
                 s.loc(mid[0], s.net), must=[th(sum(v for _, v in an))], keep=True)]


@skill
def benchmark(c: Ctx):
    n = c.nums()
    ys = c.years()
    if not (n and ys and _has(c.low, r'benchmark') and _has(c.low, r'percentage', r'above or below')):
        return []
    s, y, bench = c.s, ys[0], n[0]
    v = s.val(y, s.cum)
    return [Fact(f'The published {y} cumulative net entry is {th(v)}: {q2(Decimal(v) / bench * 100)}% of {th(bench)}, ' +
                 (f'{th(v - bench)} above it.' if v >= bench else f'{th(bench - v)} below it.'), s.src.sid, s.loc(y, s.cum),
                 must=[th(v), q2(Decimal(v) / bench * 100), th(abs(v - bench))], keep=True)]


@skill
def one_year(c: Ctx):
    ys = c.years()
    if not (len(ys) == 1 and _has(c.low, r'planted') and _has(c.low, r'removed', r'removals')):
        return []
    s, y = c.s, ys[0]
    p, r, n = s.val(y, s.plant), s.val(y, s.rem), s.val(y, s.net)
    return [Fact(f'{y}: {th(p)} planted and {th(-r)} removed (stored as {r} in the table), a net addition of {th(n)}.', s.src.sid, s.loc(y, s.plant, s.rem, s.net),
                 must=[th(p), th(-r), th(n)], keep=True)]


_ORDER = ['hypothetical', 'totals', 'cumulative_sum', 'reconcile', 'benchmark', 'one_year']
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
