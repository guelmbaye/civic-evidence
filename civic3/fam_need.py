"""Famille « tableaux de consommation par catégorie : effectifs, moyennes et médianes côte à côte » (itération 20 :
NEED 2026, consommations de gaz et d'électricité 2024, Angleterre et pays de Galles, Écosse).

Reconnue à la STRUCTURE : un classeur .xlsx dont des feuilles portent, sur une même ligne d'en-tête, plusieurs blocs
commençant par « Year », chacun titré au-dessus par « Number of dwellings », « Mean … consumption » ou « Median …
consumption ». Le titre de la feuille donne l'énergie (gas / electricity) et la ventilation (« by property type », « by floor
area ») ; la ligne « Coverage » et la feuille de garde donnent la zone (Scotland, England and Wales). Les phrases de la
feuille de garde (années de gaz et d'électricité, arrondis, plages de consommation retenues) et la feuille Notes sont citées.
Les versions .ods sont des représentations du même tableau (guide) : seule la version .xlsx est lue. Valeurs exactes en
décimal, arrondi HALF_UP à la fin (kWh à une décimale, dérivés à deux, effectifs entiers). Bibliothèque standard seule.
"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_xlsx

NAME = 'need'
_CACHE: dict = {}


def q(x, d=2):
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def kwh(x):
    return f'{q(x, 1):,}'


def f2(x):
    return f'{q(x, 2):,}'


def th(n):
    return f'{int(n):,}'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('‘', "'").split())


def norm(s) -> str:
    s = low(s).replace('-', ' ').replace('purpose built', 'purpose built')
    return re.sub(r's\b', '', ' '.join(s.split()))


def col_letter(c):
    out = ''
    c += 1
    while c:
        c, r = divmod(c - 1, 26)
        out = chr(65 + r) + out
    return out


def ref(r):
    m = re.match(r'([A-Z]+)(\d+)$', r)
    c = 0
    for ch in m.group(1):
        c = c * 26 + ord(ch) - 64
    return int(m.group(2)), c - 1


class Table:
    """Une feuille : blocs effectifs / moyenne / médiane, lignes par année."""

    def __init__(self, book, sheet, cells):
        grid = {}
        for k, v in cells.items():
            r, c = ref(k)
            grid.setdefault(r, {})[c] = v
        self.book, self.sheet = book, sheet
        self.title = grid.get(1, {}).get(0, '')
        self.coverage = next((v for r in (2, 3) for v in [grid.get(r, {}).get(0, '')] if v.startswith('Coverage')), '')
        hdr = next((r for r in sorted(grid) if grid[r].get(0) == 'Year'), None)
        self.blocks, self.ok = {}, False
        if not hdr:
            return
        starts = sorted(c for c, v in grid[hdr].items() if v == 'Year')
        for i, c0 in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else max(grid[hdr]) + 1
            cols = [(c, grid[hdr][c]) for c in range(c0 + 1, end) if grid[hdr].get(c)]
            t = grid.get(hdr - 1, {}).get(c0, '')
            kind = 'count' if re.search(r'number of dwellings', t, re.I) else 'mean' if re.search(r'\bmean\b', t, re.I) else \
                'median' if re.search(r'\bmedian\b', t, re.I) else None
            if not kind:
                continue
            rows = {}
            for r in sorted(grid):
                if r > hdr and re.fullmatch(r'(19|20)\d\d', str(grid[r].get(c0, ''))):
                    rows[grid[r][c0]] = (r, {name: (grid[r].get(c, ''), f'{col_letter(c)}{r}') for c, name in cols})
            self.blocks[kind] = (t.split(':')[0], rows)
        self.ok = {'count', 'mean', 'median'} <= set(self.blocks)
        self.fuel = 'gas' if re.search(r'\bgas\b', self.title, re.I) else 'electricity' if re.search(r'electricity', self.title, re.I) else ''
        m = re.search(r'\bby (.+?)(?:\s*\[|,|$)', self.title)
        self.by = m.group(1).strip() if m else ''

    def cats(self):
        return list(next(iter(self.blocks['count'][1].values()))[1]) if self.blocks['count'][1] else []

    def get(self, kind, year, cat):
        name, rows = self.blocks[kind]
        r, vals = rows[year]
        v, cell = vals[cat]
        return v, f'{self.book.name}, {self.sheet}!{cell} ({name}, {year}, {cat})'

    def val(self, kind, year, cat):
        v, _ = self.get(kind, year, cat)
        return Decimal(v)


class Book:
    def __init__(self, src):
        self.src, self.name = src, src.name
        sheets = read_xlsx(src.path)
        self.tables = []
        for name, sh in sheets.items():
            if not re.match(r'Table', name):
                continue
            t = Table(self, name, sh['cells'])
            if t.ok and t.fuel:
                self.tables.append(t)
        cover = next((sh for name, sh in sheets.items() if re.match(r'cover', name, re.I)), None)
        notes = next((sh for name, sh in sheets.items() if re.match(r'notes', name, re.I)), None)
        self.cover = [(k, v) for k, v in sorted(cover['cells'].items(), key=lambda kv: ref(kv[0])) if isinstance(v, str)] if cover else []
        self.notes = [(k, v) for k, v in sorted(notes['cells'].items(), key=lambda kv: ref(kv[0])) if isinstance(v, str)] if notes else []
        txt = ' '.join(v for _, v in self.cover[:3]) + ' ' + ' '.join(t.coverage for t in self.tables[:1])
        self.area = 'Scotland' if re.search(r'\bScotland\b', txt) else 'England and Wales' if re.search(r'England and Wales', txt) else ''
        self.ok = len(self.tables) >= 2 and bool(self.area)

    def table(self, fuel, by):
        return next((t for t in self.tables if t.fuel == fuel and re.search(by, t.by, re.I)), None)

    def cover_line(self, pat):
        for k, v in self.cover:
            if re.search(pat, v, re.I):
                return v.strip(), f'{self.name}, Cover sheet!{k}'
        return None, None

    def note(self, pat):
        cells = dict(self.notes)
        for k, v in self.notes:
            if re.search(pat, v, re.I):
                r, c = ref(k)
                lab = cells.get(f'{col_letter(c - 1)}{r}', '').strip() if c else ''
                return v.strip(), lab, f'{self.name}, Notes!{k}'
        return None, None, None


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('‘', "'")
        self.low = low(self.text)
        self.books = []
        for s in q.sources:
            if s.ext != '.xlsx':
                continue
            key = ('need', str(s.path))
            if key not in _CACHE:
                try:
                    b = Book(s)
                    _CACHE[key] = b if b.ok else None
                except (OSError, ValueError, KeyError, IndexError, AttributeError):
                    _CACHE[key] = None
            if _CACHE[key]:
                self.books.append(_CACHE[key])

    @property
    def ok(self):
        return bool(self.books)

    def book(self, area=None):
        if area is None:
            area = 'Scotland' if 'scotland' in self.low and 'england' not in self.low else 'England and Wales'
        return next((b for b in self.books if b.area == area), None) or self.books[0]

    def fuel(self):
        return 'electricity' if 'electricity' in self.low and 'gas' not in self.low else 'gas'

    def year(self, t):
        ys = [y for y in re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', self.text + ' ' + (self.q.context or '')) if y in t.blocks['count'][1]]
        return ys[0] if ys else max(t.blocks['count'][1])

    def cats(self, t):
        """Catégories citées par la question, dans l'ordre de la question (« purpose-built flats » -> « Purpose built flat »)."""
        nq = norm(self.text)
        hits = []
        for c in t.cats():
            i = nq.find(norm(c))
            if i >= 0 and not re.match(r'all |unknown', c, re.I):
                hits.append((i, c))
        return [c for _, c in sorted(hits)]


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ================================================================= feuille de garde et notes
@skill
def series_dates(c: Ctx):
    if not (_has(c.low, r'calendar', r'what dates', r'period') and _has(c.low, r'gas') and _has(c.low, r'electricity')):
        return []
    b = c.book()
    g, gl = b.cover_line(r'gas years? from .* mid-')
    e, el = b.cover_line(r'electricity years? used cover')
    if not (g and e):
        return []
    gm = re.search(r'gas year (\d{4}) refers to the period ([^.]+)', g)
    em = re.search(r'electricity year (\d{4}) refers to the period ([^.]+)', e)
    if not (gm and em):
        return []
    return [Fact(f'Not calendar 2024: the gas year {gm.group(1)} runs {gm.group(2).strip()} (mid-May to mid-May from 2018), and the electricity year {em.group(1)} '
                 f'runs {em.group(2).strip()}.', b.src.sid, gl, keep=True),
            Fact('Label them "gas year" and "electricity year" rather than calendar year.', b.src.sid, el, keep=True)]


@skill
def rounding_rule(c: Ctx):
    if not (_has(c.low, r'decimal', r'precision', r'rounding') and re.findall(r'\b(?:19|20)\d\d\b', c.text)):
        return []
    b = c.book()
    r, rl = b.cover_line(r'consumption values up to \d{4} are rounded')
    s, sl = b.cover_line(r'sample sizes up to \d{4}')
    if not r:
        return []
    m = re.search(r'up to (\d{4}) are rounded to the nearest (\d+) kWh and are provided unrounded from (\d{4})', r)
    if not m:
        return []
    t = b.table(c.fuel(), r'floor area|property type') or b.tables[0]
    ys = [y for y in re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', c.text) if y in t.blocks['mean'][1]]
    sn = re.search(r'nearest (\d+)', s or '')
    out = [Fact(f'No: in the {b.area} workbook, consumption values up to {m.group(1)} are rounded to the nearest {m.group(2)} kWh and are unrounded from '
                f'{m.group(3)}' + (f'; sample sizes are rounded to the nearest {sn.group(1)} up to {m.group(1)}' if sn else '') + '.', b.src.sid, rl,
                must=[m.group(1), m.group(3)], keep=True)]
    if len(ys) >= 2:
        v0, l0 = t.get('mean', ys[0], 'All dwellings')
        v1, _ = t.get('mean', ys[-1], 'All dwellings')
        out.append(Fact(f'For example the all-dwellings mean {c.fuel()} value is {th(Decimal(v0)) if Decimal(v0) == Decimal(v0).to_integral() else kwh(Decimal(v0))} kWh for {ys[0]} (already rounded) but {kwh(Decimal(v1))} kWh for '
                        f'{ys[-1]} (stored unrounded); show {ys[0]} to the nearest {m.group(2)} kWh.', b.src.sid, l0, keep=True))
    other = [x for x in c.books if x is not b]
    if other:
        r2, l2 = other[0].cover_line(r'consumption values up to \d{4} are rounded')
        m2 = re.search(r'up to (\d{4}) .* from (\d{4})', r2 or '')
        if m2 and m2.group(1) != m.group(1):
            out.append(Fact(f'The {other[0].area} workbook switches earlier: rounded up to {m2.group(1)}, unrounded from {m2.group(2)}.', other[0].src.sid, l2, keep=True))
    return out


@skill
def band_split(c: Ctx):
    m = re.search(r'(\d+) and (\d+) m', c.low)
    if not (m and _has(c.low, r'over \d+')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'floor area')
    if not t:
        return []
    y = c.year(t)
    band = next((k for k in t.cats() if re.fullmatch(rf'{m.group(1)}\s*-\s*{m.group(2)}', k)), None)
    over = next((k for k in t.cats() if re.match(r'over', k, re.I) and int(re.search(r'\d+', k).group()) < int(m.group(1))), None)
    if not (band and over):
        return []
    v, l = t.get('mean', y, band)
    ov, ol = t.get('mean', y, over)
    note, lab, nl = b.note(rf"'{re.escape(band.replace(' ', ''))}'|'{re.escape(band)}'|{m.group(1)} to {m.group(2)}")
    lo = re.search(r'\d+', over).group()
    since = re.search(r'from (\d{4})', note or '')
    return [Fact(f'No: the {y} mean for {band} m² is "{v}"; there is no separate figure.', b.src.sid, l, keep=True),
            Fact(f'"{over}" ({kwh(ov)} kWh) covers every home above {lo} m²' +
                 (f': {lab.strip()} says the {band} and higher bands have been combined from {since.group(1)} because of small samples' if since else '') +
                 f'; it does not answer the {m.group(1)}-{m.group(2)} question.', b.src.sid, nl or ol, keep=True)]


# ================================================================= un tableau, une année
@skill
def subtotals(c: Ctx):
    if not (_has(c.low, r'subtotals?', r'all houses') and _has(c.low, r'total')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'property type')
    if not t:
        return []
    y = c.year(t)
    cats = t.cats()
    val = lambda k: t.val('count', y, k)
    houses = next((k for k in cats if re.fullmatch(r'all houses', k, re.I)), None)
    flats = next((k for k in cats if re.fullmatch(r'all flats', k, re.I)), None)
    tot = next((k for k in cats if re.fullmatch(r'all dwellings', k, re.I)), None)
    if not (houses and flats and tot):
        return []
    ih, iff = cats.index(houses), cats.index(flats)
    htypes, ftypes = cats[:ih], cats[ih + 1:iff]
    num = lambda k: re.fullmatch(r'-?\d+(\.\d+)?', t.get('count', y, k)[0] or '') is not None
    hs, fs = sum(val(k) for k in htypes if num(k)), sum(val(k) for k in ftypes if num(k))
    naive = sum(val(k) for k in cats if num(k))
    unk = [k for k in cats if re.fullmatch(r'unknown', k, re.I)]
    return [Fact(f'The {y} {c.fuel()} sample total is {th(val(tot))} dwellings ("{tot}").', b.src.sid, t.get('count', y, tot)[1], must=[th(val(tot))], keep=True),
            Fact(f'"{houses}" ({th(val(houses))}) is the sum of the {len(htypes)} house types and "{flats}" ({th(val(flats))}) the sum of the {len(ftypes)} flat types'
                 + (f' ({th(hs)} and {th(fs)})' if (hs, fs) == (val(houses), val(flats)) else '') + f'; {th(val(houses))} + {th(val(flats))} = '
                 f'{th(val(houses) + val(flats))}' + (f', with "{unk[0]}" {t.get("count", y, unk[0])[0]}' if unk else '') + '.', b.src.sid,
                 t.get('count', y, houses)[1], must=[th(val(houses)), th(val(flats))], keep=True),
            Fact(f'Adding every column counts each home several times ({th(naive)}): the subtotals and "{tot}" repeat the individual types.', b.src.sid,
                 t.get('count', y, flats)[1], must=[th(naive)], keep=True)]


@skill
def mean_median(c: Ctx):
    if not (_has(c.low, r'\bmean\b') and _has(c.low, r'\bmedian\b') and _has(c.low, r'typical', r'how much higher')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'floor area|property type')
    if not t:
        return []
    y = c.year(t)
    mv, ml = t.get('mean', y, 'All dwellings')
    dv, dl = t.get('median', y, 'All dwellings')
    m, d = Decimal(mv), Decimal(dv)
    return [Fact(f'{b.area} {y} {c.fuel()} sample (all dwellings): mean {kwh(m)} kWh, median {kwh(d)} kWh; the mean is {f2((m - d) / d * 100)}% above the median.',
                 b.src.sid, ml, must=[kwh(m), kwh(d), f2((m - d) / d * 100)], keep=True),
            Fact('The median is the typical home (half use less, half more); the mean is pulled up by the highest users.', b.src.sid, dl, keep=True)]


@skill
def sample_twh(c: Ctx):
    if not _has(c.low, r'\btwh\b'):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'floor area|property type')
    if not t:
        return []
    y = c.year(t)
    n, nl = t.get('count', y, 'All dwellings')
    m, ml = t.get('mean', y, 'All dwellings')
    tot = Decimal(n) * Decimal(m)
    return [Fact(f'{th(n)} dwellings × {kwh(Decimal(m))} kWh = {f2(tot / Decimal(10) ** 9)} TWh of {c.fuel()} for the matched {y} sample.', b.src.sid, nl,
                 must=[th(n), f2(tot / Decimal(10) ** 9)], keep=True),
            Fact(f'This covers only the matched, filtered sample, not all homes in {b.area}.', b.src.sid, ml, keep=True)]


@skill
def sample_diff(c: Ctx):
    if not (_has(c.low, r'electricity sample') and _has(c.low, r'gas sample') and _has(c.low, r'how many', r'bigger', r'difference')):
        return []
    b = c.book()
    tg, te = b.table('gas', r'floor area'), b.table('electricity', r'floor area')
    if not (tg and te):
        return []
    y = c.year(tg)
    ng, lg = tg.get('count', y, 'All dwellings')
    ne, le = te.get('count', y, 'All dwellings')
    r, rl = b.cover_line(r'only properties with an annual gas consumption in the range')
    m = re.search(r'range of ([\d,]+) kWh to ([\d,]+) kWh.*?permitted range is ([\d,]+) kWh to ([\d,]+) kWh', r or '')
    return [Fact(f'{y}: electricity sample {th(ne)} dwellings, gas sample {th(ng)}; the electricity sample is {th(int(ne) - int(ng))} larger.', b.src.sid,
                 f'{lg}; {te.sheet}!{le.split("!")[1]}', must=[th(ne), th(ng), th(int(ne) - int(ng))], keep=True),
            Fact('No: both are matched and filtered samples (meters matched to properties' + (f'; gas {m.group(1)}-{m.group(2)} kWh, electricity '
                 f'{m.group(3)}-{m.group(4)} kWh; imputed values excluded' if m else '') + '), so the gap is not a count of homes without gas.', b.src.sid,
                 rl or lg, keep=True)]


# ================================================================= catégories
@skill
def median_combine(c: Ctx):
    if not (_has(c.low, r'median') and _has(c.low, r'weight', r'together', r'combin')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'property type')
    if not t:
        return []
    cs = c.cats(t)
    if len(cs) < 2:
        return []
    y = c.year(t)
    a, z = cs[0], cs[1]
    na, nz = t.val('count', y, a), t.val('count', y, z)
    ma, mz = t.val('median', y, a), t.val('median', y, z)
    w = (na * ma + nz * mz) / (na + nz)
    return [Fact(f'No: weighting the medians ({kwh(ma)} kWh for {th(na)} {a}, {kwh(mz)} kWh for {th(nz)} {z}, {y} {c.fuel()}) gives {kwh(w)} kWh, but that '
                 'is not the median of the combined group.', b.src.sid, t.get('median', y, a)[1], must=[kwh(ma), kwh(mz), kwh(w)], keep=True),
            Fact('A median depends on the whole distribution; the exact combined median needs the dwelling-level consumption data (or the combined '
                 'distribution), which the tables do not publish.', b.src.sid, t.get('median', y, z)[1], keep=True)]


@skill
def band_combine(c: Ctx):
    m = re.search(r'up to (\d+) ?m', c.low)
    if not (m and _has(c.low, r'combine', r'one mean')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'floor area')
    if not t:
        return []
    y = c.year(t)
    lim = int(m.group(1))
    bands = []
    for k in t.cats():
        ns = [int(x) for x in re.findall(r'\d+', k)]
        if ns and not re.match(r'over', k, re.I) and max(ns) <= lim:
            bands.append(k)
    if len(bands) < 2:
        return []
    n = [t.val('count', y, k) for k in bands]
    mv = [t.val('mean', y, k) for k in bands]
    tot = sum(n)
    w = sum(a * b_ for a, b_ in zip(n, mv)) / tot
    return [Fact(f'Bands ' + ' and '.join(f'"{k}" ({th(a)} homes, mean {kwh(b_)} kWh)' for k, a, b_ in zip(bands, n, mv)) + f', {y} {c.fuel()}.', b.src.sid,
                 t.get('mean', y, bands[0])[1], must=[th(a) for a in n], keep=True),
            Fact(f'Count-weighted mean for homes up to {lim} m²: {kwh(w)} kWh, representing {th(tot)} homes.', b.src.sid, t.get('count', y, bands[-1])[1],
                 must=[kwh(w), th(tot)], keep=True)]


@skill
def retrofit(c: Ctx):
    p = re.search(r'(\d+(?:\.\d+)?)%', c.text)
    price = re.search(r'£\s?(\d+(?:\.\d+)?) per kwh', c.low)
    if not (p and price and _has(c.low, r'hypothetical')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'property type')
    if not t:
        return []
    y = c.year(t)
    nq = norm(c.text)
    parts = []
    for k in c.cats(t):
        mm = re.search(rf'(\d+) {re.escape(norm(k))}', nq)
        if mm:
            parts.append((k, int(mm.group(1))))
    if len(parts) < 2:
        return []
    base = sum(n * t.val('mean', y, k) for k, n in parts)
    cut = base * Decimal(p.group(1)) / 100
    cost = cut * Decimal(price.group(1))
    return [Fact(' + '.join(f'{n} × {kwh(t.val("mean", y, k))} kWh ({k})' for k, n in parts) + f' = {kwh(base)} kWh a year ({y} {b.area} {c.fuel()} means).',
                 b.src.sid, t.get('mean', y, parts[0][0])[1], must=[kwh(base)], keep=True),
            Fact(f'A {p.group(1)}% fall saves {kwh(cut)} kWh = {f2(cut / 1000)} MWh, worth £{f2(cost)} at £{price.group(1)}/kWh (hypothetical; other charges '
                 'ignored).', b.src.sid, t.get('mean', y, parts[-1][0])[1], must=[f2(cut / 1000), f2(cost)], keep=True)]


@skill
def country_compare(c: Ctx):
    if not (_has(c.low, r'scotland') and _has(c.low, r'england')):
        return []
    s, e = c.book('Scotland'), c.book('England and Wales')
    if s is e or s.area != 'Scotland' or e.area != 'England and Wales':
        return []
    ts, te = s.table(c.fuel(), r'property type'), e.table(c.fuel(), r'property type')
    if not (ts and te):
        return []
    cs = [k for k in c.cats(te) if k in ts.cats()]
    if not cs:
        return []
    k = cs[0]
    y = c.year(te)
    vs, ve = ts.val('mean', y, k), te.val('mean', y, k)
    return [Fact(f'{y} {c.fuel()} sample means for {k} homes: Scotland {kwh(vs)} kWh, England and Wales {kwh(ve)} kWh.', s.src.sid, ts.get('mean', y, k)[1],
                 must=[kwh(vs), kwh(ve)], keep=True),
            Fact(f'Scotland is {f2(abs(vs - ve) / ve * 100)}% ' + ('higher' if vs > ve else 'lower') + ' than England and Wales.', e.src.sid, te.get('mean', y, k)[1],
                 must=[f2(abs(vs - ve) / ve * 100)], keep=True)]


@skill
def group_diff(c: Ctx):
    if not (_has(c.low, r'how much more', r'difference') and _has(c.low, r'ratio', r'divided')):
        return []
    b = c.book()
    t = b.table(c.fuel(), r'property type')
    if not t:
        return []
    cs = c.cats(t)
    if len(cs) < 2:
        return []
    y = c.year(t)
    a, z = cs[0], cs[1]
    va, vz = t.val('mean', y, a), t.val('mean', y, z)
    return [Fact(f'{y} {b.area} {c.fuel()} means: {a} {kwh(va)} kWh, {z} {kwh(vz)} kWh; difference {kwh(va - vz)} kWh.', b.src.sid, t.get('mean', y, a)[1],
                 must=[kwh(va), kwh(vz), kwh(va - vz)], keep=True),
            Fact(f'Ratio {a.lower()} / {z.lower()} = {f2(va / vz)}.', b.src.sid, t.get('mean', y, z)[1], must=[f2(va / vz)], keep=True)]


_ORDER = ['series_dates', 'rounding_rule', 'band_split', 'subtotals', 'mean_median', 'sample_twh', 'sample_diff', 'median_combine', 'band_combine', 'retrofit',
          'country_compare', 'group_diff']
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
                if f.text and f.sid and all(f.text != g.text for g in facts):
                    facts.append(f)
            break
    return facts, used
