"""Famille « séries annuelles d'un distributeur d'électricité » (itération 12).

Reconnue à la STRUCTURE : un classeur dont la ligne d'en-tête porte « Maximum kVA », « Energy (kWh) sold » et
« Energy (kWh) purchased » (série par période « 2018/2019 »), éventuellement accompagné d'un classeur de demandes « Average
FBE claims » (périodes « 17/18 »), d'un dictionnaire PDF (lu par `pdfdoc`) et d'une fiche CKAN (result ou paquet direct à
`resources`). Les colonnes sont trouvées par leur intitulé ; les pourcentages du classeur sont des fractions (le dictionnaire :
« value x 100 = percent »). Périodes, seuils, valeurs de kWh et formules sont lus dans la question. Bibliothèque standard.
"""
from __future__ import annotations

import json
import re

import pdfdoc
from core import Fact, read_text, read_xlsx

NAME = 'utility'
_CACHE: dict = {}


def n(x, d=2) -> str:
    return f'{x:,.{d}f}'


def pct(x) -> str:
    return f'{x:.2f}%'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").split())


def col_letters(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return m.group(1), int(m.group(2))


class Sheet:
    def __init__(self, src, name, sh):
        self.src, self.name, self.dim = src, name, sh['dim']
        self.styled = sh['styled']
        grid = {}
        for ref, v in sh['cells'].items():
            c, r = col_letters(ref)
            grid.setdefault(r, {})[c] = v
        self.grid = grid
        self.head_row = min(grid) if grid else 1
        self.head = grid.get(self.head_row, {})
        self.rows = []          # [(ligne, libellé, {col: valeur})]
        for r in sorted(grid):
            if r == self.head_row:
                continue
            lab = grid[r].get('A', '')
            if re.fullmatch(r'\d{2,4}/\d{2,4}', lab.strip()):
                self.rows.append((r, lab.strip(), grid[r]))

    def col(self, *pats, after=None):
        """Lettre de la colonne dont l'intitulé satisfait tous les motifs (la première après `after` si donné)."""
        cols = sorted(self.head, key=lambda c: (len(c), c))
        if after:
            cols = cols[cols.index(after) + 1:]
        return next((c for c in cols if all(re.search(p, self.head[c], re.I) for p in pats)), None)

    def row(self, label):
        return next((r for r in self.rows if r[1] == label), None)

    def val(self, label, c):
        r = self.row(label)
        v = r[2].get(c) if r else None
        return float(v) if v not in (None, '') else None

    def ref(self, label, c):
        r = self.row(label)
        return f'{c}{r[0]}' if r else c

    def loc(self, what):
        return f'{self.src.name}, {self.name}!{what}'


def load_sheet(src):
    key = str(src.path)
    if key not in _CACHE:
        try:
            wb = read_xlsx(src.path)
            name, sh = next(iter(wb.items()))
            _CACHE[key] = Sheet(src, name, sh)
        except Exception:
            _CACHE[key] = None
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.U = self.F = self.cat = self.dic = None
        for s in q.sources:
            if s.ext == '.xlsx':
                sh = load_sheet(s)
                if not sh:
                    continue
                if sh.col(r'Maximum kVA') and sh.col(r'kWh.*sold') and sh.col(r'kWh.*purchased'):
                    self.U = sh
                elif sh.col(r'FBE|claims'):
                    self.F = sh
            elif s.ext == '.json':
                try:
                    d = json.loads(read_text(s.path))
                    d = d.get('result', d) if isinstance(d, dict) else None
                    if isinstance(d, dict) and isinstance(d.get('resources'), list):
                        self.cat = (s, d)
                except ValueError:
                    pass
            elif s.ext == '.pdf':
                self.dic = s

    @property
    def ok(self):
        return self.U is not None

    def periods(self, sheet):
        """Périodes du classeur citées dans la question, dans l'ordre de la question."""
        hits = []
        for _, lab, _ in sheet.rows:
            for m in re.finditer(r'(?<![\d/])' + re.escape(lab) + r'(?![\d/])', self.text):
                hits.append((m.start(), lab))
        return [lab for _, lab in sorted(set(hits))]

    def resource(self, *pats):
        if not self.cat:
            return None
        return next((r for r in self.cat[1]['resources'] if all(re.search(p, (r.get('name') or '') + ' ' + (r.get('description') or ''), re.I) for p in pats)), None)

    def dic_line(self, *pats):
        if not self.dic:
            return None
        key = ('dic', str(self.dic.path))
        if key not in _CACHE:
            try:
                pages = pdfdoc.read_pdf(self.dic.path.read_bytes())
                _CACHE[key] = ' '.join(s for p in pages for _, segs in p for _, s in segs)
            except Exception:
                _CACHE[key] = ''
        txt = _CACHE[key]
        return all(re.search(p, txt, re.I) for p in pats)


def applies(q) -> bool:
    return Ctx(q).ok


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def cols(U):
    kva = U.col(r'Maximum kVA')
    return {'kva': kva, 'kvag': U.col(r'growth', after=kva), 'sold': U.col(r'kWh.*sold'), 'soldg': U.col(r'energy growth'),
            'purch': U.col(r'kWh.*purchased'), 'purchg': U.col(r'growth', after=U.col(r'kWh.*purchased')), 'loss': U.col(r'loss'),
            'pf': U.col(r'Power factor'), 'lf': U.col(r'load factor'), 'cust': U.col(r'customers')}


def change(a, b):
    return 100 * (b - a) / a


# ================================================================= série du distributeur
@skill
def accounts_and_sales(c: Ctx):
    if not (_has(c.low, r'customer accounts') and _has(c.low, r'energy sold') and _has(c.low, r'percentage change')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if len(p) < 2:
        return []
    a, b = p[0], p[1]
    ca, cb, sa, sb = U.val(a, k['cust']), U.val(b, k['cust']), U.val(a, k['sold']), U.val(b, k['sold'])
    return [Fact(f'From {a} to {b}, customer accounts changed by {pct(change(ca, cb))} ({ca:,.0f} to {cb:,.0f}) while energy sold changed by {pct(change(sa, sb))} '
                 f'({n(sa)} to {n(sb)} kWh), both with {a} as the base.', U.src.sid, U.loc(f'{U.ref(a, k["cust"])}, {U.ref(b, k["cust"])}, {U.ref(a, k["sold"])}, {U.ref(b, k["sold"])}'),
                 must=[pct(change(ca, cb))[:-1], pct(change(sa, sb))[:-1]], keep=True)]


@skill
def calendar_label(c: Ctx):
    if not _has(c.low, r'calendar year'):
        return []
    U = c.U
    last = U.rows[-1]
    out = [Fact(f'No: the final record is labelled "{last[1]}", a label spanning two years; the workbook gives no start or end month for it, so the interval is not '
                f'known to be January to December 2019.', U.src.sid, U.loc(f'A{last[0]}'), keep=True)]
    tb = c.resource(r'tariff', r'valid until')
    if tb:
        m = re.search(r'valid until ([^.]+)', tb.get('description', ''))
        out.append(Fact(f'The catalogue lists a tariff booklet "valid until {m.group(1).strip()}", which points to a financial year, but no supplied file defines the '
                        'period of this record.', c.cat[0].sid, f'{c.cat[0].name}, resource "{tb.get("name")}"', keep=True))
    return out


@skill
def loss_screen(c: Ctx):
    m1 = re.search(r'loss strictly above (\d+(?:\.\d+)?)\s*%', c.low)
    m2 = re.search(r'at least ([\d,]+) customer accounts', c.low)
    if not m1 or not m2:
        return []
    U, k = c.U, cols(c.U)
    lim, mn = float(m1.group(1)), int(m2.group(1).replace(',', ''))
    keep = [(lab, U.val(lab, k['loss']) * 100, U.val(lab, k['cust'])) for _, lab, _ in U.rows
            if U.val(lab, k['loss']) is not None and U.val(lab, k['cust']) is not None and U.val(lab, k['loss']) * 100 > lim and U.val(lab, k['cust']) >= mn]
    return [Fact(f'{len(keep)} period labels qualify: ' + '; '.join(f'{lab} (loss {pct(l)}, {cu:,.0f} accounts)' for lab, l, cu in keep) + '.', U.src.sid,
                 U.loc(f'columns {k["loss"]} and {k["cust"]}'), must=[f'{l:.2f}' for _, l, _ in keep], keep=True)] if keep else \
           [Fact('No period label qualifies.', U.src.sid, U.loc(f'columns {k["loss"]} and {k["cust"]}'), keep=True)]


@skill
def kva_to_energy(c: Ctx):
    if not (_has(c.low, r'8760', r'8,760') and _has(c.low, r'load factor')):
        return []
    U, k = c.U, cols(c.U)
    lab = U.rows[-1][1]
    kva, lf, pf = U.val(lab, k['kva']), U.val(lab, k['lf']), U.val(lab, k['pf'])
    est = kva * 8760 * lf
    pu, so = U.val(lab, k['purch']), U.val(lab, k['sold'])
    out = [Fact('No: maximum kVA is apparent power, not real power in kW, so kVA × 8760 h × load factor is not energy in kWh; the conversion also needs the power '
                f'factor, and the load factor is an average of monthly ratios rather than a ratio to the annual maximum.', U.src.sid, U.loc(f'{k["kva"]}1, {k["lf"]}1'), keep=True),
           Fact(f'For {lab} the product gives {n(est / 1e6)} GWh against {n(pu / 1e6)} GWh purchased and {n(so / 1e6)} GWh sold, so it does not recover the recorded energy.',
                U.src.sid, U.loc(f'{U.ref(lab, k["kva"])}, {U.ref(lab, k["lf"])}, {U.ref(lab, k["purch"])}, {U.ref(lab, k["sold"])}'), must=[n(est / 1e6)], keep=True)]
    if c.dic_line(r'kilo vault', r'amperes'):
        out.append(Fact('The data dictionary describes Maximum kVA as the maximum power value in kilo volt-amperes, averaged over a set number of minutes in the billing '
                        'period.', c.dic.sid, f'{c.dic.name}, p. 1, Maximum kVA', kind='doc'))
    return out


@skill
def peak_power(c: Ctx):
    if not (_has(c.low, r'p\(kw\)', r'peak-power', r'peak power') and _has(c.low, r'power factor')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    kva, pf = U.val(lab, k['kva']), U.val(lab, k['pf'])
    return [Fact(f'For {lab}: P = {n(kva)} kVA × {pf:g} = {n(kva * pf)} kW (about {n(kva * pf / 1000)} MW), using the recorded power factor at system peak '
                 f'({pf * 100:g}%).', U.src.sid, U.loc(f'{U.ref(lab, k["kva"])}, {U.ref(lab, k["pf"])}'), must=[n(kva * pf)], keep=True),
            Fact('This is a hypothetical estimate of real power at the peak, not a recorded value.', U.src.sid, U.loc(U.ref(lab, k['pf'])), keep=True)]


@skill
def direction(c: Ctx):
    if not (_has(c.low, r'same direction') and _has(c.low, r'sales', r'sold')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if len(p) < 2:
        return []
    a, b = p[0], p[1]
    ds, dp = change(U.val(a, k['sold']), U.val(b, k['sold'])), change(U.val(a, k['purch']), U.val(b, k['purch']))
    la, lb = U.val(a, k['loss']) * 100, U.val(b, k['loss']) * 100
    same = (ds > 0) == (dp > 0)
    return [Fact(('Yes' if same else 'No') + f': from {a} to {b} energy sold changed by {pct(ds)} and energy purchased by {pct(dp)}' + ('.' if same else ', in opposite directions.'),
                 U.src.sid, U.loc(f'{U.ref(a, k["sold"])}, {U.ref(b, k["sold"])}, {U.ref(a, k["purch"])}, {U.ref(b, k["purch"])}'), must=[pct(ds)[:-1], pct(dp)[:-1]], keep=True),
            Fact(f'The reported loss share went from {pct(la)} to {pct(lb)}, a change of {lb - la:+.2f} percentage points.', U.src.sid,
                 U.loc(f'{U.ref(a, k["loss"])}, {U.ref(b, k["loss"])}'), must=[f'{lb - la:.2f}'.lstrip('-')], keep=True)]


@skill
def loss_check(c: Ctx):
    if not (_has(c.low, r'published loss percentage') and _has(c.low, r'purchased')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    pub = U.val(lab, k['loss']) * 100
    pu, so = U.val(lab, k['purch']), U.val(lab, k['sold'])
    calc = 100 * (pu - so) / pu
    return [Fact(f'For {lab} the published loss is {pct(pub)}, while 100 × (purchased − sold) / purchased gives {pct(calc)} ({n(pu, 0)} and {n(so, 0)} kWh).' +
                 (f' They differ; keep the source figure of {pct(pub)}.' if f'{pub:.2f}' != f'{calc:.2f}' else ''), U.src.sid,
                 U.loc(f'{U.ref(lab, k["loss"])}, {U.ref(lab, k["purch"])}, {U.ref(lab, k["sold"])}'), must=[f'{pub:.2f}', f'{calc:.2f}'], keep=True)]


@skill
def max_sold(c: Ctx):
    if not _has(c.low, r'highest energy sold'):
        return []
    U, k = c.U, cols(c.U)
    lab = max((r[1] for r in U.rows if U.val(r[1], k['sold']) is not None), key=lambda x: U.val(x, k['sold']))
    v = U.val(lab, k['sold'])
    return [Fact(f'{lab} has the highest energy sold: {n(v / 1e6)} GWh ({n(v)} kWh).', U.src.sid, U.loc(U.ref(lab, k['sold'])), must=[n(v / 1e6)], keep=True)]


@skill
def sold_growth(c: Ctx):
    if not (_has(c.low, r'energy sold grow', r'sold grow') and _has(c.low, r'relative to')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if len(p) < 2:
        return []
    b, a = p[0], p[1]
    if U.rows.index(U.row(a)) > U.rows.index(U.row(b)):
        a, b = b, a
    g = change(U.val(a, k['sold']), U.val(b, k['sold']))
    stored = U.row(b)[2].get(k['soldg'])
    return [Fact(f'Energy sold grew by {pct(g)} in {b} relative to {a}.', U.src.sid, U.loc(f'{U.ref(a, k["sold"])}, {U.ref(b, k["sold"])}'), must=[pct(g)[:-1]], keep=True),
            Fact(f'The workbook stores this growth as the fraction {float(stored):.6f} in cell {U.ref(b, k["soldg"])}; multiplied by 100 it is {pct(float(stored) * 100)}.',
                 U.src.sid, U.loc(U.ref(b, k['soldg'])), keep=True) if stored else None]


@skill
def blank_cells(c: Ctx):
    if not (_has(c.low, r'blank') and _has(c.low, r'zero')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    r = U.row(lab)
    empty = [x for x in (k['pf'], k['lf']) if x not in r[2]]
    lo = U.val(lab, k['loss'])
    return [Fact(f'No: for {lab} cells {join([f"{x}{r[0]}" for x in empty])} hold no value at all, so the power factor and load factor are not reported, not reported as zero.'
                 if empty else f'For {lab} the cells hold values.', U.src.sid, U.loc(', '.join(f'{x}{r[0]}' for x in empty)), keep=True),
            Fact(f'The loss reported for {lab} is {pct(lo * 100)} (stored as {lo:g} in {U.ref(lab, k["loss"])}).', U.src.sid, U.loc(U.ref(lab, k['loss'])), keep=True)]


def join(items, word='and'):
    items = list(items)
    return items[0] if len(items) == 1 else ', '.join(items[:-1]) + f' {word} ' + items[-1] if items else ''


@skill
def first_growth(c: Ctx):
    if not (_has(c.low, r'first period') and _has(c.low, r'growth') and _has(c.low, r'kva')):
        return []
    U, k = c.U, cols(c.U)
    first = U.rows[0]
    g = U.val(first[1], k['kvag'])
    return [Fact(f'The workbook publishes {pct(g * 100)} growth in maximum kVA for {first[1]} (cell {U.ref(first[1], k["kvag"])}).', U.src.sid, U.loc(U.ref(first[1], k['kvag'])),
                 must=[f'{g * 100:.2f}'], keep=True),
            Fact(f'No: it cannot be reconstructed, because {first[1]} is the first record; the workbook has no earlier peak value to compare with.', U.src.sid,
                 U.loc(f'A{first[0]}'), keep=True)]


@skill
def pooled_loss(c: Ctx):
    if not (_has(c.low, r'combined') and _has(c.low, r'simple average')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if len(p) < 2:
        return []
    labs = [r[1] for r in U.rows]
    i, j = labs.index(p[0]), labs.index(p[1])
    rng = labs[min(i, j):max(i, j) + 1]
    tp = sum(U.val(x, k['purch']) for x in rng)
    ts = sum(U.val(x, k['sold']) for x in rng)
    pooled = 100 * (tp - ts) / tp
    avg = sum(U.val(x, k['loss']) * 100 for x in rng) / len(rng)
    return [Fact(f'For {rng[0]} through {rng[-1]} combined, total purchases {n(tp / 1e6)} GWh and total sales {n(ts / 1e6)} GWh give a loss of {pct(pooled)}.', U.src.sid,
                 U.loc(f'{U.ref(rng[0], k["purch"])}:{U.ref(rng[-1], k["purch"])}, {U.ref(rng[0], k["sold"])}:{U.ref(rng[-1], k["sold"])}'), must=[f'{pooled:.2f}'], keep=True),
            Fact(f'The simple average of the {len(rng)} reported loss percentages is {pct(avg)}, {abs(pooled - avg):.2f} percentage points '
                 f'{"higher" if avg > pooled else "lower"} than the pooled figure, because it gives each year equal weight.', U.src.sid,
                 U.loc(f'{U.ref(rng[0], k["loss"])}:{U.ref(rng[-1], k["loss"])}'), must=[f'{avg:.2f}'], keep=True)]


@skill
def unsold_gap(c: Ctx):
    if not _has(c.low, r'not sold'):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    pu, so = U.val(lab, k['purch']), U.val(lab, k['sold'])
    return [Fact(f'In {lab}, {n((pu - so) / 1e6)} GWh of purchased energy was not sold ({n(pu / 1e6)} GWh purchased minus {n(so / 1e6)} GWh sold), {pct(100 * (pu - so) / pu)} '
                 f'of energy purchased; the workbook reports a loss of {pct(U.val(lab, k["loss"]) * 100)}.', U.src.sid,
                 U.loc(f'{U.ref(lab, k["purch"])}, {U.ref(lab, k["sold"])}, {U.ref(lab, k["loss"])}'), must=[n((pu - so) / 1e6)], keep=True)]


@skill
def zero_growth(c: Ctx):
    if not (_has(c.low, r'zero') and _has(c.low, r'peak growth', r'unchanged')):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    labs = [r[1] for r in U.rows]
    i = labs.index(lab)
    if i == 0:
        return []
    prev = labs[i - 1]
    a, b = U.val(prev, k['kva']), U.val(lab, k['kva'])
    return [Fact(f'No: maximum kVA went from {n(a, 0)} in {prev} to {n(b, 0)} in {lab}, a change of {b - a:+,.0f} kVA ({change(a, b):+.4f}%), although the growth cell '
                 f'{U.ref(lab, k["kvag"])} stores 0.', U.src.sid, U.loc(f'{U.ref(prev, k["kva"])}, {U.ref(lab, k["kva"])}, {U.ref(lab, k["kvag"])}'),
                 must=[n(a, 0), n(b, 0)], keep=True)]


@skill
def populated(c: Ctx):
    if not (_has(c.low, r'populated') and _has(c.low, r'first and last', r'period labels')) or _has(c.low, r'claims'):
        return []
    U = c.U
    return [Fact(f'{len(U.rows)} period records are populated, from {U.rows[0][1]} (row {U.rows[0][0]}) to {U.rows[-1][1]} (row {U.rows[-1][0]}).', U.src.sid,
                 U.loc(f'A{U.rows[0][0]}:A{U.rows[-1][0]}'), must=[str(len(U.rows))], keep=True),
            Fact(f'The sheet\'s declared range is {U.dim}, which includes formatted but empty cells below and beside the data.', U.src.sid, U.loc(U.dim), keep=True)]


@skill
def per_account(c: Ctx):
    if not _has(c.low, r'per (reported )?customer account'):
        return []
    U, k = c.U, cols(c.U)
    p = c.periods(U)
    if not p:
        return []
    lab = p[0]
    so, cu = U.val(lab, k['sold']), U.val(lab, k['cust'])
    out = [Fact(f'For {lab}, energy sold per reported customer account is {n(so / cu)} kWh ({n(so, 0)} kWh / {cu:,.0f} accounts).', U.src.sid,
                U.loc(f'{U.ref(lab, k["sold"])}, {U.ref(lab, k["cust"])}'), must=[n(so / cu)], keep=True),
           Fact('No: it is not average household use. The accounts cover all customer types and the energy sold includes non-residential sales.', U.src.sid,
                U.loc(f'{k["cust"]}1'), keep=True)]
    if c.cat and re.search(r'all types of users', c.cat[1].get('notes', '')):
        m = re.search(r'(to all types of users[^.\n]*)', c.cat[1]['notes'])
        out.append(Fact(f'The catalogue says the utility distributes power "{m.group(1).strip().rstrip(".")}".', c.cat[0].sid, f'{c.cat[0].name}, notes', keep=True))
    return out


@skill
def max_kva(c: Ctx):
    if not _has(c.low, r'largest recorded maximum kva', r'largest .*maximum kva'):
        return []
    U, k = c.U, cols(c.U)
    lab = max((r[1] for r in U.rows), key=lambda x: U.val(x, k['kva']))
    v = U.val(lab, k['kva'])
    return [Fact(f'The largest recorded maximum demand is {n(v, 0) if v == int(v) else n(v)} kVA, in {lab}. It is a power value (kVA), not an amount of energy sold (kWh).',
                 U.src.sid, U.loc(U.ref(lab, k['kva'])), keep=True)]


@skill
def revenue(c: Ctx):
    if not _has(c.low, r'revenue'):
        return []
    U = c.U
    out = [Fact('No: the supplied files give energy sold and customer numbers but no tariff or price per kWh, so billing revenue cannot be calculated; the missing '
                'input is the applicable tariff (price per kWh by customer category).', U.src.sid, U.loc('header row'), keep=True)]
    for pat in ((r'revenue',), (r'tariff',)):
        r = c.resource(*pat)
        if r:
            out.append(Fact(f'The catalogue lists "{r.get("name")}", but that resource is not among the supplied files.', c.cat[0].sid,
                            f'{c.cat[0].name}, resource "{r.get("name")}"', keep=True))
    return out


# ================================================================= classeur des demandes FBE
@skill
def fbe_change(c: Ctx):
    if not (c.F and _has(c.low, r'fbe') and _has(c.low, r'change', r'increase')) or _has(c.low, r'customer accounts'):
        return []
    F = c.F
    p = c.periods(F)
    vc = F.col(r'FBE|claims')
    if len(p) < 2:
        return []
    a, b = p[0], p[1]
    va, vb = F.val(a, vc), F.val(b, vc)
    d = vb - va
    dd = n(abs(d), 0) if d == int(d) else n(abs(d))
    return [Fact(f'The reported average FBE claims figure went from {n(va, 0) if va == int(va) else n(va)} in {a} to {n(vb, 0) if vb == int(vb) else n(vb)} in {b}: '
                 f'{"an increase" if d >= 0 else "a decrease"} of {dd} ({pct(change(va, vb))} relative to {a}).', F.src.sid,
                 F.loc(f'{F.ref(a, vc)}, {F.ref(b, vc)}'), must=[pct(change(va, vb))[:-1]], keep=True)]


@skill
def fbe_inventory(c: Ctx):
    if not (c.F and _has(c.low, r'how many records') and _has(c.low, r'claims workbook', r'free-basic')):
        return []
    F = c.F
    vc = F.col(r'FBE|claims')
    return [Fact(f'The claims workbook has {len(F.rows)} records, labelled {F.rows[0][1]} to {F.rows[-1][1]} (' + ', '.join(r[1] for r in F.rows) + ').', F.src.sid,
                 F.loc(f'A{F.rows[0][0]}:A{F.rows[-1][0]}'), must=[str(len(F.rows))], keep=True),
            Fact(f'Its value column is headed "{F.head[vc]}": an average number of claims per year, not a count of households.', F.src.sid, F.loc(f'{vc}{F.head_row}'), keep=True)]


@skill
def fbe_max(c: Ctx):
    if not (c.F and _has(c.low, r'largest') and _has(c.low, r'fbe')):
        return []
    F = c.F
    vc = F.col(r'FBE|claims')
    lab = max((r[1] for r in F.rows), key=lambda x: F.val(x, vc))
    v = F.val(lab, vc)
    return [Fact(f'{lab} has the largest reported average FBE claims figure: {n(v, 0) if v == int(v) else n(v)}.', F.src.sid, F.loc(F.ref(lab, vc)), keep=True)]


@skill
def fbe_fraction(c: Ctx):
    if not (c.F and _has(c.low, r'fractional')):
        return []
    F = c.F
    vc = F.col(r'FBE|claims')
    p = c.periods(F)
    if not p:
        return []
    lab = p[0]
    v = F.val(lab, vc)
    return [Fact(f'The {lab} value is {n(v)} (cell {F.ref(lab, vc)}).', F.src.sid, F.loc(F.ref(lab, vc)), must=[n(v)], keep=True),
            Fact(f'That does not make it invalid: the column is "{F.head[vc]}", an average, which need not be a whole number. It was never a count of unique households.',
                 F.src.sid, F.loc(f'{vc}{F.head_row}'), keep=True)]


@skill
def fbe_share(c: Ctx):
    if not (c.F and _has(c.low, r'customer accounts') and _has(c.low, r'fbe')):
        return []
    F, U, k = c.F, c.U, cols(c.U)
    pf, pu = c.periods(F), c.periods(U)
    if not pf or not pu:
        return []
    vc = F.col(r'FBE|claims')
    v, cu = F.val(pf[0], vc), U.val(pu[0], k['cust'])
    out = [Fact(f'{pf[0]} average FBE claims ({n(v, 0) if v == int(v) else n(v)}) divided by {pu[0]} customer accounts ({cu:,.0f}) is {pct(100 * v / cu)}.', F.src.sid,
                F.loc(F.ref(pf[0], vc)) + f'; {U.src.name}, {U.name}!{U.ref(pu[0], k["cust"])}', must=[f'{100 * v / cu:.2f}'], keep=True),
           Fact('It is not a proven coverage rate: the numerator is an average of claims, not unique households, and the denominator is all customer accounts, not the '
                'eligible indigent households.', F.src.sid, F.loc(f'{vc}{F.head_row}'), keep=True)]
    r = c.resource(r'free basic electricity')
    m = re.search(r'Only [^.]+\.', r.get('description', '')) if r else None
    if m:
        out.append(Fact(f'The catalogue limits eligibility: "{m.group(0).strip()}"', c.cat[0].sid, f'{c.cat[0].name}, resource "{r.get("name")}"', keep=True))
    return out


@skill
def fbe_rule(c: Ctx):
    kwh = [float(x) for x in re.findall(r'(\d+(?:\.\d+)?) kwh', c.low)]
    if not kwh or not _has(c.low, r'consumption test'):
        return []
    r = c.resource(r'free basic electricity', r'kWh')
    m = re.search(r'(Only [^.]*?(less than|below|up to|at most) (\d+(?:\.\d+)?) kWh[^.]*\.)', r.get('description', '') if r else '')
    if not m:
        return []
    lim = float(m.group(3))
    strict = m.group(2) in ('less than', 'below')
    res = []
    for x in kwh:
        ok = x < lim if strict else x <= lim
        res.append(f'{x:g} kWh {"meets" if ok else "does not meet"} it')
    return [Fact(f'The test is consumption {m.group(2)} {lim:g} kWh per month: ' + '; '.join(res) + (f' ({lim:g} kWh is not less than {lim:g}).' if strict and lim in kwh else '.'),
                 c.cat[0].sid, f'{c.cat[0].name}, resource "{r.get("name")}"', keep=True),
            Fact(f'The catalogue description reads: "{m.group(1).strip()}" Meeting the consumption test alone does not establish eligibility, which also requires an '
                 'indigent household.', c.cat[0].sid, f'{c.cat[0].name}, resource "{r.get("name")}"', keep=True)]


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
        if got:
            used.append(fn.__name__)
            for f in got:
                if f is not None and f.text and f.sid and all(f.text != g.text for g in facts):
                    facts.append(f)
            break
    return facts, used
