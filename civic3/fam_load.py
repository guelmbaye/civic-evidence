"""Famille « courbes de charge quart-horaires » : table à séparateur point-virgule, une colonne d'horodatage
et une colonne par client (MT_xxx), valeurs en kW à virgule décimale.

La famille est reconnue à l'EN-TÊTE de la table, jamais au nom de fichier ni à l'identifiant de la
question. La convention puissance / énergie (diviseur) et les remarques de l'éditeur sur les zéros et
les changements d'heure sont LUES dans les métadonnées fournies. Chaque outil est déclenché par le
vocabulaire de la question et paramétré par ce qu'elle cite (clients, dates, plafond, tarifs, projets).
"""
from __future__ import annotations

import csv
import itertools
import json
import re
from collections import Counter
from decimal import Decimal

from core import MONTHS, MONTH_RE, Fact, nice_date, parse_dates, read_text, rnd

NAME = 'load'
_TABLES: dict = {}


def _head(path, size=400) -> str:
    try:
        with path.open(encoding='utf-8-sig', errors='replace') as f:
            return f.readline()[:size]
    except OSError:
        return ''


def _table(path):
    key = str(path)
    if key not in _TABLES:
        stamps, raw = [], []
        with path.open(encoding='utf-8-sig', newline='') as f:
            rd = csv.reader(f, delimiter=';')
            cols = next(rd)
            for r in rd:
                stamps.append(r[0])
                raw.append(r[1:])
        _TABLES[key] = (cols[1:], stamps, raw, {})
    return _TABLES[key]


def f2(x, places=2) -> str:
    return f'{Decimal(rnd(x, places)):,}'


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = list(items)
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.low = q.text.lower()
        self.src = self.meta_src = None
        self.meta = {}
        for s in q.sources:
            if s.ext == '.csv':
                head = _head(s.path)
                cols = head.strip().split(';')
                if len(cols) > 2 and cols[0].lower() in ('timestamp', 'datetime', 'time', '') and all(re.fullmatch(r'"?MT_\d+"?', x) for x in cols[1:]):
                    self.src = s
            elif s.ext == '.json' and s.path.stat().st_size < 1_000_000:
                try:
                    d = json.loads(read_text(s.path))
                except json.JSONDecodeError:
                    continue
                if isinstance(d, dict) and isinstance(d.get('data'), dict) and 'additional_info' in d['data']:
                    self.meta_src, self.meta = s, d['data']
        if self.src is None:
            return
        self.clients, self.stamps, self.raw, self._cols = _table(self.src.path)
        info = self.meta.get('additional_info') or {}
        self.summary = ' '.join(str(info.get('summary') or '').split())
        m = re.search(r'kWh values must be divided by (\d+(?:\.\d+)?)', self.summary)
        self.div = float(m.group(1)) if m else None
        self.asked = [x for x in dict.fromkeys(re.findall(r'MT_\d+', q.text)) if x in self.clients]
        self.dates = self._dates(q.text)

    @property
    def ok(self):
        return self.src is not None

    def _dates(self, text):
        found = [(text.find(nice_date(d)) if nice_date(d) in text else text.find(d), d) for d in parse_dates(text)]
        for m in re.finditer(rf'\b(\d{{1,2}}) ({MONTH_RE})(?! \d{{4}})', text):     # « 25 March and 28 October 2012 »
            yr = re.search(r'\b(\d{4})\b', text[m.end():])
            if yr:
                found.append((m.start(), f'{yr.group(1)}-{MONTHS.index(m.group(2)) + 1:02d}-{int(m.group(1)):02d}'))
        out = []
        for _, d in sorted(found):
            if d not in out:
                out.append(d)
        return out

    def col(self, client):
        if client not in self._cols:
            i = self.clients.index(client)
            self._cols[client] = [float(r[i].replace(',', '.')) for r in self.raw]
        return self._cols[client]

    def idx(self, date):
        return [i for i, s in enumerate(self.stamps) if s.startswith(date)]

    def day(self, client, date):
        v = self.col(client)
        return [(self.stamps[i], v[i]) for i in self.idx(date)]

    def pub(self, pattern):
        """Phrase de l'éditeur (résumé des métadonnées) qui contient le motif."""
        for sent in re.split(r'(?<=[.])\s+', self.summary):
            if re.search(pattern, sent, re.I):
                return sent.strip()
        return ''

    def loc(self, what):
        return f'{self.src.name}, {what}'

    def meta_fact(self, pattern, text=None):
        s = self.pub(pattern)
        if not s or self.meta_src is None:
            return None
        return Fact(text or s, self.meta_src.sid, f'{self.meta_src.name}, data.additional_info.summary', claim=s, kind='doc')


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


def hhmm(stamp):
    return stamp[11:16]


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def conv(c: Ctx) -> str:
    return f'each kW value is divided by {int(c.div) if c.div == int(c.div) else c.div} to give kWh, as the publisher states'


# ------------------------------------------------------------------ périmètre du fichier
@skill
def series_count(c: Ctx):
    if not _has(c.low, r'how many (client )?series', r'how many clients'):
        return []
    out = [Fact(f'The supplied CSV has {len(c.clients)} client series ({join(c.clients)}).', c.src.sid, c.loc('header row'),
                must=[len(c.clients)], keep=True)]
    m = re.search(r'(\d[\d,]*)\s*points?/clients?', str(c.meta.get('abstract') or '')) or re.search(r'(\d+)', str(c.meta.get('num_instances') or ''))
    if m and _has(c.low, r'original', r'publisher', r'describe'):
        out.append(Fact(f'The original dataset is described as covering {m.group(1)} points/clients, so the supplied file is a small selection of it.',
                        c.meta_src.sid, f'{c.meta_src.name}, data.abstract and data.num_instances', must=[m.group(1)], keep=True))
    return out


@skill
def year_rows(c: Ctx):
    m = re.search(r'carry a (\d{4}) timestamp|rows (?:are )?(?:in|for|labelled) (\d{4})\b', c.low)
    if not m or not _has(c.low, r'how many rows'):
        return []
    year = m.group(1) or m.group(2)
    rows = [s for s in c.stamps if s.startswith(year)]
    days = Counter(s[:10] for s in rows)
    dup = len(rows) - len(set(rows))
    out = [Fact(f'{n(len(rows))} rows carry a {year} timestamp.', c.src.sid, c.loc(f'rows where timestamp starts with {year}'),
                must=[len(rows)], keep=True)]
    if _has(c.low, r'duplicate', r'365'):
        per = Counter(days.values()).most_common(1)[0][0]
        leap = int(year) % 4 == 0 and (int(year) % 100 != 0 or int(year) % 400 == 0)
        if dup == 0:
            out.append(Fact(f'No: that is not evidence of duplicate readings. {year} {"is a leap year, so the file has" if leap else "has"} {len(days)} date labels '
                            f'with {per} rows each ({len(days)} x {per} = {n(len(days) * per)}), and no {year} timestamp is repeated.', c.src.sid,
                            c.loc(f'rows where timestamp starts with {year}, distinct timestamps and distinct dates'), must=[len(days)], keep=True))
        else:
            out.append(Fact(f'{n(dup)} {year} timestamps are repeated, across {len(days)} date labels.', c.src.sid,
                            c.loc(f'rows where timestamp starts with {year}, repeated timestamps'), keep=True))
    return out


@skill
def rows_per_day(c: Ctx):
    m = re.search(r'(\d+) (readings|measures|rows|values) per day', c.low)
    if not m or not _has(c.low, r'every date', r'each date', r'literally', r'endpoint'):
        return []
    want = int(m.group(1))
    days = Counter(s[:10] for s in c.stamps)
    odd = [(d, k) for d, k in days.items() if k != want]
    good = len(days) - len(odd)
    if not odd:
        return [Fact(f'Yes: all {n(len(days))} date labels in the supplied file have {want} rows.', c.src.sid, c.loc('rows grouped by date label'), keep=True)]
    out = [Fact(f'No: {n(good)} of the {n(len(days))} date labels have {want} rows, but '
                + join(f'{nice_date(d)} has {k}' for d, k in odd[:4]) + '.', c.src.sid, c.loc('rows grouped by date label'),
                must=[good] + [k for _, k in odd[:4]], keep=True)]
    first, last = c.stamps[0], c.stamps[-1]
    if odd[0][0] == first[:10] or odd[-1][0] == last[:10]:
        out.append(Fact(f'The endpoints are the exceptions: the file starts at {first} and ends at {last}.', c.src.sid, c.loc('first and last rows'), keep=True))
    f = c.meta_fact(r'all days present')
    if f:
        out.append(f)
    return out


@skill
def year_label(c: Ctx):
    m = re.search(r'\b(20\d{2}) row\b|row (?:labelled|in|for) (20\d{2})\b', c.low)
    if not m or not _has(c.low, r'first and last', r'year of', r'mislead'):
        return []
    year = m.group(1) or m.group(2)
    k = sum(1 for s in c.stamps if s.startswith(year))
    first, last = c.stamps[0], c.stamps[-1]
    full = Counter(s[:4] for s in c.stamps)
    out = [Fact((f'No: the file does not give a year of {year} consumption. ' if k < 0.9 * max(full.values()) else f'The file has {n(k)} rows labelled {year}. ')
                + f'It runs from {first} to {last}, and only {n(k)} row{"s carry" if k != 1 else " carries"} a {year} label.', c.src.sid,
                c.loc(f'first row, last row, and rows where timestamp starts with {year}'), must=[k] if k > 2 else [], keep=True)]
    if k < 0.9 * max(full.values()):
        name = str(c.meta.get('name') or '')
        span = re.search(r'(20\d{2})(20\d{2})$', name)
        out.append(Fact(f'The year label could mislead because that {"single midnight row is" if k == 1 else "handful of rows are"} just the end point of the series: '
                        f'grouping by year would create a "{year}" group holding {"one quarter-hour reading" if k == 1 else f"{k} readings"}, not a year of data'
                        + (f'; the publisher names the dataset {name}, i.e. {span.group(1)}–{span.group(2)}.' if span else '.'),
                        c.src.sid, c.loc('last row'), keep=True))
    return out


@skill
def identify_clients(c: Ctx):
    if not _has(c.low, r'municipal', r'\bwards?\b', r'which of these clients are', r'building type', r'address'):
        return []
    extra = [k for k in ('demographics', 'variables') if c.meta.get(k)]
    return [Fact(f'No: the supplied fields cannot do that. The CSV holds only a timestamp and {len(c.clients)} anonymised series codes ({join(c.clients)}), '
                 f'with no customer type, name, address, ward or coordinates.', c.src.sid, c.loc('header row'), keep=True),
            Fact('The publisher metadata describes the columns only as clients and gives no customer categories or locations'
                 + ('.' if not extra else f' beyond {join(extra)}.'), c.meta_src.sid if c.meta_src else c.src.sid,
                 f'{c.meta_src.name}, data.additional_info.summary and data.variables' if c.meta_src else c.loc('header row'),
                 claim=c.pub(r'Each column represent') or '')]


# ------------------------------------------------------------------ zéros et limites d'observation
@skill
def first_positive(c: Ctx):
    if not c.asked or not _has(c.low, r'first positive', r'first non-?zero'):
        return []
    cl = c.asked[0]
    v = c.col(cl)
    i = next((j for j, x in enumerate(v) if x > 0), None)
    years = [y for y in re.findall(r'\b(20\d{2})\b', c.q.text)]
    out = []
    if years and _has(c.low, r'all zero', r'zero in'):
        rows = [j for j, s in enumerate(c.stamps) if s[:4] in years]
        allz = all(v[j] == 0 for j in rows)
        out.append(Fact(f'{cl} is {"zero in all" if allz else "not zero in all"} {n(len(rows))} rows labelled {join(years)}.', c.src.sid,
                        c.loc(f'column {cl}, rows where timestamp starts with {" or ".join(years)}'), kind='doc'))
    if _has(c.low, r'no electricity demand', r'no demand', r'not operating', r'operating'):
        s = c.pub(r'created after')
        s2 = c.pub(r'considered zero')
        if s or s2:
            out.insert(0, Fact(f'No: those zeros do not show a customer operating with no demand. The publisher notes that some clients were created after 2011 '
                               f'and that in those cases consumption was considered zero, so the zeros may simply mean the client did not exist in the series yet.',
                               c.meta_src.sid, f'{c.meta_src.name}, data.additional_info.summary', claim=f'{s} {s2}'.strip(), keep=True))
        else:
            out.insert(0, Fact('No: a stored zero alone does not establish that the customer was operating with no demand.', c.src.sid,
                               c.loc(f'column {cl}'), keep=True))
    if i is not None:
        out.append(Fact(f'The first positive {cl} value is at {c.stamps[i]} ({f2(v[i])} kW).', c.src.sid, c.loc(f'column {cl}, first row with a value above 0'),
                        must=[f2(v[i])], keep=True))
    else:
        out.append(Fact(f'{cl} has no positive value anywhere in the file.', c.src.sid, c.loc(f'column {cl}, all rows'), keep=True))
    return out


@skill
def last_positive(c: Ctx):
    if not c.asked or not _has(c.low, r'last positive', r'last non-?zero'):
        return []
    cl = c.asked[0]
    v = c.col(cl)
    i = next((j for j in range(len(v) - 1, -1, -1) if v[j] > 0), None)
    if i is None:
        return [Fact(f'{cl} has no positive value anywhere in the file.', c.src.sid, c.loc(f'column {cl}, all rows'), keep=True)]
    tail = len(v) - 1 - i
    out = [Fact(f'The last positive {cl} value is at {c.stamps[i]} ({f2(v[i])} kW); the {n(tail)} rows after it, up to {c.stamps[-1]}, are all zero.',
                c.src.sid, c.loc(f'column {cl}, last row with a value above 0 and the rows after it'), must=[tail], keep=True)]
    if _has(c.low, r'closure', r'closed', r'shut', r'disconnect'):
        out.append(Fact('No: that cannot be called a confirmed closure date. The file records only reported values, with no status, closure or reason field, '
                        'so the trailing zeros show that zeros were reported, not why.', c.src.sid, c.loc('header row'), keep=True))
    return out


@skill
def zero_meaning(c: Ctx):
    if not _has(c.low, r'no missing values') or not _has(c.low, r'zero'):
        return []
    blanks = sum(1 for r in c.raw for x in r if not x.strip())
    a, b = c.pub(r'created after'), c.pub(r'time change day \(which has only')
    why = []
    if a:
        why.append('clients created after 2011 were given zero consumption before they existed')
    if b:
        why.append('the values between 1:00 and 2:00 on the March time-change day are set to zero for all points')
    out = [Fact('No: "no missing values" only means that no cell is blank; it does not make every zero an observed zero load.'
                + (f' The publisher itself says that {join(why)}, so some zeros are placeholders rather than measurements.' if why else ''),
                c.meta_src.sid if c.meta_src else c.src.sid, f'{c.meta_src.name}, data.additional_info.summary' if c.meta_src else c.loc('all cells'),
                claim=f'{c.pub(r"no missing values")} {a} {c.pub(r"considered zero")} {b}'.strip(), keep=True),
           Fact(f'The supplied CSV has {n(blanks)} blank cells across its {n(len(c.stamps))} rows and {len(c.clients)} client columns.', c.src.sid,
                c.loc('all client columns, blank cells'), kind='doc')]
    return out


# ------------------------------------------------------------------ une journée, un client
def kwh(c, vals):
    return sum(vals) / c.div


@skill
def tariff(c: Ctx):
    rates = re.findall(r'€\s*(\d+(?:\.\d+)?)\s*/\s*kwh', c.low)
    cut = re.search(r'before (\d{1,2}:\d{2})', c.low)
    if not c.asked or not c.dates or len(rates) < 2 or not cut or c.div is None:
        return []
    cl, d = c.asked[0], c.dates[0]
    t = cut.group(1).zfill(5)
    r1, r2 = float(rates[0]), float(rates[1])
    rows = c.day(cl, d)
    early = [v for s, v in rows if hhmm(s) < t]
    late = [v for s, v in rows if hhmm(s) >= t]
    e1, e2 = kwh(c, early), kwh(c, late)
    total = e1 * r1 + e2 * r2
    return [Fact(f'For {cl} on the rows labelled {nice_date(d)}, the total is €{f2(total)}.', c.src.sid,
                 c.loc(f'column {cl}, rows where timestamp starts with {d}'), must=[f2(total)], keep=True),
            Fact(f'The {len(early)} labels before {t} hold {f2(e1)} kWh, charged at €{rates[0]}/kWh (€{f2(e1 * r1)}); the remaining {len(late)} labels hold '
                 f'{f2(e2)} kWh, charged at €{rates[1]}/kWh (€{f2(e2 * r2)}).', c.src.sid,
                 c.loc(f'column {cl}, rows {d} 00:00:00 to before {t}; rows from {t} to 23:45:00'), must=[f2(e1), f2(e2)]),
            Fact(f'No timestamp is moved, tax and fixed charges are ignored, and {conv(c)}.', c.meta_src.sid,
                 f'{c.meta_src.name}, data.additional_info.summary', claim=c.pub(r'divided by'))]


@skill
def combined_power(c: Ctx):
    if len(c.asked) < 2 or not c.dates or not _has(c.low, r'simultaneous', r'combined'):
        return []
    d = c.dates[0]
    cols = [c.day(cl, d) for cl in c.asked]
    comb = [(sum(col[i][1] for col in cols), cols[0][i][0]) for i in range(len(cols[0]))]
    names = join(c.asked)
    where = c.loc(f'columns {", ".join(c.asked)}, rows where timestamp starts with {d}, summed per row')
    out = []
    capm = re.search(r'(\d[\d,]*(?:\.\d+)?)\s*kw\b', c.low)
    if capm and _has(c.low, r'\bcap\b'):
        cap = float(capm.group(1).replace(',', ''))
        over = [(v - cap, s) for v, s in comb if v > cap]
        if _has(c.low, r'energy', r'removed', r'kwh') and c.div:
            e = sum(x for x, _ in over) / c.div
            out.append(Fact(f'Capping the combined reported power of {names} at {n(int(cap))} kW removes {f2(e)} kWh on {nice_date(d)}.', c.src.sid, where,
                            must=[f2(e)], keep=True))
            out.append(Fact(f'The combined power is above the cap at {len(over)} of the {len(comb)} labels; each excess in kW is divided by '
                            f'{int(c.div)} (the publisher\'s quarter-hour conversion) and the results are added, with no rebound later.', c.meta_src.sid,
                            f'{c.meta_src.name}, data.additional_info.summary', claim=c.pub(r'divided by'), must=[len(over)]))
        elif over:
            ex, s = max(over)
            out.append(Fact(f'No: a {n(int(cap))} kW cap would not cover the combined reported power of {names} at every label on {nice_date(d)}. '
                            f'It is exceeded at {len(over)} label{"s" if len(over) != 1 else ""}; the largest excess is {f2(ex)} kW at {s}, '
                            f'where the combined power is {f2(ex + cap)} kW.', c.src.sid, where, must=[f2(ex)], keep=True))
        else:
            v, s = max(comb)
            out.append(Fact(f'Yes: a {n(int(cap))} kW cap covers the combined reported power of {names} at every label on {nice_date(d)}; the highest combined '
                            f'value is {f2(v)} kW at {s}.', c.src.sid, where, must=[f2(v)], keep=True))
        return out
    v, s = max(comb)
    tops = [max((x, st) for st, x in col) for col in cols]
    total = sum(x for x, _ in tops)
    out.append(Fact(f'The highest simultaneous reported total for {names} on {nice_date(d)} is {f2(v)} kW, at {s}.', c.src.sid, where, must=[f2(v)], keep=True))
    out.append(Fact(f'Adding the three separate maxima gives {f2(total)} kW ({join(f"{cl} {f2(x)} kW at {hhmm(st)}" for cl, (x, st) in zip(c.asked, tops))}), '
                    f'which is {f2(total - v)} kW higher because the individual peaks fall at different labels.'.replace('three separate', f'{len(cols)} separate' if len(cols) != 3 else 'three separate'),
                    c.src.sid, c.loc(f'columns {", ".join(c.asked)}, rows where timestamp starts with {d}, maximum of each column'),
                    must=[f2(total)], keep=True))
    return out


@skill
def shortlist(c: Ctx):
    proj = re.findall(r'(MT_\d+) can save (\d+(?:\.\d+)?)% at (?:a cost of )?€\s*([\d,]+)', c.q.text)
    bud = re.search(r'budget is €\s*([\d,]+)', c.q.text)
    if len(proj) < 2 or not bud or not c.dates or c.div is None:
        return []
    d, budget = c.dates[0], int(bud.group(1).replace(',', ''))
    base = {cl: kwh(c, [v for _, v in c.day(cl, d)]) for cl, _, _ in proj}
    save = {cl: base[cl] * float(p) / 100 for cl, p, _ in proj}
    cost = {cl: int(k.replace(',', '')) for cl, _, k in proj}
    subsets = []
    for r in range(1, len(proj) + 1):
        for sub in itertools.combinations([p[0] for p in proj], r):
            subsets.append((sum(save[x] for x in sub), -sum(cost[x] for x in sub), sub))
    ok = sorted((s for s in subsets if -s[1] <= budget), reverse=True)
    if not ok:
        return [Fact(f'No project fits within the €{n(budget)} budget.', c.src.sid, c.loc('question-defined costs'), keep=True)]
    best, negc, sub = ok[0]
    name = join(sub) + (' alone' if len(sub) == 1 else ' together')
    out = [Fact(f'The subset that maximises the stated saving within the €{n(budget)} budget is {name}: it saves {f2(best)} kWh for €{n(-negc)}.',
                c.src.sid, c.loc(f'columns {", ".join(base)}, rows where timestamp starts with {d}'), must=[f2(best)], keep=True),
           Fact(f'The {nice_date(d)} baselines are {join(f"{cl} {f2(base[cl])} kWh" for cl in base)}, so the individual savings are '
                f'{join(f"{cl} {f2(save[cl])} kWh" for cl in save)}.', c.src.sid, c.loc(f'columns {", ".join(base)}, rows where timestamp starts with {d}, kW divided by {int(c.div)}'),
                must=[f2(base[cl]) for cl in base])]
    if len(ok) > 1:
        b2, c2, s2 = ok[1]
        out.append(Fact(f'The next best affordable option, {join(s2)}, costs €{n(-c2)} and saves {f2(b2)} kWh.', c.src.sid, c.loc('same rows')))
    over = sorted((s for s in subsets if -s[1] > budget and s[0] > best), reverse=True)
    if over:
        out.append(Fact(f'{"Every" if len(over) > 1 else "The"} combination that would save more ({"; ".join(join(s[2]) for s in over)}) costs more than €{n(budget)}.',
                        c.src.sid, c.loc('same rows')))
    return out


@skill
def two_dates(c: Ctx):
    if not c.asked or len(c.dates) < 2 or c.div is None or len(c.asked) > 1 or not _has(c.low, r'energy', r'kwh') or _has(c.low, r'€'):
        return []
    cl = c.asked[0]
    ds = sorted(c.dates[:2])
    e = [kwh(c, [v for _, v in c.day(cl, d)]) for d in ds]
    ch = 100 * (e[1] - e[0]) / e[0]
    line = (f'{cl} energy on the rows labelled {nice_date(ds[0])} is {f2(e[0])} kWh and on the rows labelled {nice_date(ds[1])} it is {f2(e[1])} kWh, '
            f'{"a decrease" if ch < 0 else "an increase"} of {f2(abs(ch))}% from the {ds[0][:4]} value.')
    where = c.loc(f'column {cl}, rows where timestamp starts with {ds[0]} and with {ds[1]}, kW divided by {int(c.div)}')
    if _has(c.low, r'proof', r'prove', r'retrofit', r'because', r'caused', r'worked'):
        return [Fact('No: the two-date decline cannot be cited as proof that a retrofit worked. The file contains only timestamps and reported load, with nothing '
                     'about any retrofit, weather, occupancy or operations, and two single dates cannot separate a lasting change from ordinary day-to-day variation.',
                     c.src.sid, c.loc('header row'), keep=True),
                Fact('What the rows do show: ' + line, c.src.sid, where, must=[f2(e[0]), f2(e[1])])]
    return [Fact(line, c.src.sid, where, must=[f2(e[0]), f2(e[1]), f2(abs(ch))], keep=True)]


@skill
def zero_drop_mean(c: Ctx):
    if not c.asked or not c.dates or not _has(c.low, r'dropping every zero', r'drop(ping)? (the |all )?zeros?', r'excluding zeros?', r'non-?zero'):
        return []
    if not _has(c.low, r'mean', r'average'):
        return []
    cl, d = c.asked[0], c.dates[0]
    rows = c.day(cl, d)
    vals = [v for _, v in rows]
    nz = [v for v in vals if v != 0]
    zs = [hhmm(s) for s, v in rows if v == 0]
    out = [Fact(f'For {cl} on {nice_date(d)}, the mean of all {len(vals)} reported values is {f2(sum(vals) / len(vals))} kW; after dropping the '
                f'{len(vals) - len(nz)} zeros, the mean of the remaining {len(nz)} values is {f2(sum(nz) / len(nz))} kW.', c.src.sid,
                c.loc(f'column {cl}, rows where timestamp starts with {d}'), must=[f2(sum(vals) / len(vals)), f2(sum(nz) / len(nz))], keep=True)]
    if _has(c.low, r'same thing', r'measure', r'comparable'):
        out.append(Fact(f'No, they do not measure the same thing: the first is the average reported power over every label of that date, the second is the average '
                        f'only over labels with a nonzero value' + (f' (the zeros run from {zs[0]} to {zs[-1]})' if zs else '') + '.', c.src.sid,
                        c.loc(f'column {cl}, rows where timestamp starts with {d} and value = 0'), keep=True))
    return out


@skill
def zero_rows(c: Ctx):
    if not c.asked or not c.dates or not _has(c.low, r'how many rows are zero', r'how many zero'):
        return []
    cl, d = c.asked[0], c.dates[0]
    rows = c.day(cl, d)
    zs = [hhmm(s) for s, v in rows if v == 0]
    out = [Fact(f'{cl} has {len(zs)} zero rows on {nice_date(d)}' + (f', at labels {zs[0]} to {zs[-1]}.' if zs else '.'), c.src.sid,
                c.loc(f'column {cl}, rows where timestamp starts with {d} and value = 0'), must=[len(zs)], keep=True)]
    w = re.search(r'from (\d{1,2}:\d{2}) up to but not including (\d{1,2}:\d{2})', c.low) or re.search(r'between (\d{1,2}:\d{2}) and (\d{1,2}:\d{2})', c.low)
    if w and zs:
        a, b = w.group(1).zfill(5), w.group(2).zfill(5)
        inside = [z for z in zs if a <= z < b]
        outside = [z for z in zs if not a <= z < b]
        out.append(Fact((f'Yes: all {len(zs)} are confined to labels from {a} up to but not including {b}.' if not outside else
                         f'No: only {len(inside)} of them fall from {a} up to but not including {b}; the other {len(outside)} are at {join(outside)}.'),
                        c.src.sid, c.loc(f'same rows, time label within {a}–{b}'), must=[len(inside)] if outside else [], keep=True))
    return out


@skill
def day_basics(c: Ctx):
    """Pic, énergie et puissance moyenne d'un client pour une date citée."""
    if len(c.asked) != 1 or len(c.dates) != 1 or c.div is None:
        return []
    if _has(c.low, r'€', r'zero', r'cap\b', r'simultaneous', r'combined', r'retrofit', r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}'):
        return []
    cl, d = c.asked[0], c.dates[0]
    rows = c.day(cl, d)
    vals = [v for _, v in rows]
    where = c.loc(f'column {cl}, rows where timestamp starts with {d}')
    div = int(c.div) if c.div == int(c.div) else c.div
    out = []
    if _has(c.low, r'highest', r'peak', r'maximum'):
        v, s = max((v, s) for s, v in rows)
        out.append(Fact(f'{cl} reaches its highest reported load on {nice_date(d)} at the time label {s}: {f2(v)} kW.', c.src.sid, where, must=[f2(v)], keep=True))
    elif _has(c.low, r'\bmean\b', r'average'):
        e = kwh(c, vals)
        out.append(Fact(f'The mean of the {len(vals)} reported {cl} power values for {nice_date(d)} is {f2(sum(vals) / len(vals))} kW.', c.src.sid, where,
                        must=[f2(sum(vals) / len(vals))], keep=True))
        if _has(c.low, r'divided', r'kwh'):
            out.append(Fact(f'Dividing the daily kWh total ({f2(e)} kWh) by {len(vals)} gives {f2(e / len(vals))}, which is the average energy per quarter-hour '
                            f'in kWh, not the mean power: it is {div} times too small because the kWh total already divides each kW value by {div}.',
                            c.meta_src.sid, f'{c.meta_src.name}, data.additional_info.summary', claim=c.pub(r'divided by'), must=[f2(e / len(vals))], keep=True))
    elif _has(c.low, r'energy', r'kwh'):
        e = kwh(c, vals)
        out.append(Fact(f'The {cl} rows labelled {nice_date(d)} represent {f2(e)} kWh.', c.src.sid, where, must=[f2(e)], keep=True))
        out.append(Fact(f'The {len(vals)} power values add up to {f2(sum(vals))} kW, and {conv(c)}; the sum of the power column is not itself an energy figure.',
                        c.meta_src.sid, f'{c.meta_src.name}, data.additional_info.summary', claim=c.pub(r'divided by'), must=[f2(sum(vals))]))
    return out


@skill
def decimal_comma(c: Ctx):
    m = re.search(r'\b(\d{1,4}),(\d{6,})\b', c.q.text)
    if not m or not c.asked:
        return []
    cl = c.asked[0]
    lit = m.group(0)
    i = c.clients.index(cl)
    row = next((j for j, r in enumerate(c.raw) if r[i] == lit), None)
    if row is None:
        return []
    val = float(lit.replace(',', '.'))
    out = [Fact(f'No: it is not a six-figure load. The file uses a comma as the decimal mark (and semicolons between columns), so the value at {c.stamps[row]} '
                f'is {lit.replace(",", ".")}, about {f2(val)} kW.', c.src.sid, c.loc(f'column {cl}, row timestamp={c.stamps[row]}'), must=[f2(val)], keep=True)]
    s = c.pub(r'Values are in kW')
    v2 = ' '.join(str((c.meta.get('additional_info') or {}).get('variable_info') or '').split())
    if s:
        out.append(Fact(f'The field measures that client\'s electricity consumption as power in kW for each 15-minute interval'
                        + (f'; dividing by {int(c.div)} converts a value to kWh.' if c.div else '.'), c.meta_src.sid,
                        f'{c.meta_src.name}, data.additional_info.summary and variable_info', claim=f'{s} {c.pub(r"divided by")}', keep=True))
    return out


# ------------------------------------------------------------------ changements d'heure
@skill
def label_check(c: Ctx):
    m = re.search(r'(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})', c.q.text)
    if not m or not c.asked:
        return []
    stamp = next((s for s in c.stamps if s.startswith(f'{m.group(1)} {m.group(2)}')), None)
    if stamp is None:
        return []
    j = c.stamps.index(stamp)
    vals = [(cl, c.col(cl)[j]) for cl in c.asked]
    zero = [cl for cl, v in vals if v == 0]
    non = [(cl, v) for cl, v in vals if v != 0]
    where = c.loc(f'row timestamp={stamp}, columns {", ".join(c.asked)}')
    if not non:
        out = [Fact(f'Yes: at {stamp} {join(zero)} {"are" if len(zero) > 1 else "is"} zero, in line with that statement.', c.src.sid, where, keep=True)]
    elif not zero:
        out = [Fact(f'No: at {stamp} neither value is zero ({join(f"{cl} is {f2(v)} kW" for cl, v in non)}).', c.src.sid, where, keep=True)]
    else:
        out = [Fact(f'No, not both: at the label {stamp}, {join(zero)} is 0 kW, which agrees with the statement, but {join(f"{cl} is {f2(v)} kW" for cl, v in non)}, '
                    f'which does not.', c.src.sid, where, must=[f2(v) for _, v in non], keep=True),
               Fact('So the blanket claim that all points are zero in that hour does not hold literally in the supplied file.', c.src.sid, where)]
    f = c.meta_fact(r'time change day \(which has only')
    if f:
        out.append(f)
    return out


@skill
def clock_changes(c: Ctx):
    out = []
    oct_s = c.pub(r'October time change')
    mar_s = c.pub(r'March time change')
    msrc = c.meta_src
    mloc = f'{msrc.name}, data.additional_info.summary' if msrc else ''
    if _has(c.low, r'autumn', r'repeated hour', r'october') and _has(c.low, r'publisher', r'represented', r'duplicat') and oct_s and not c.dates:
        out.append(Fact('According to the publisher, on the October time-change day (which has 25 hours) the values between 1:00 am and 2:00 am aggregate '
                        'the consumption of two hours, and every day still presents 96 measures.', msrc.sid, mloc, claim=oct_s, keep=True))
        if _has(c.low, r'duplicat', r'recover', r'separate'):
            out.append(Fact('No: duplicating the supplied rows would only copy that aggregate twice. The file does not record how the consumption was split '
                            'between the two physical hours, so two separate observed hour profiles cannot be recovered.', msrc.sid, mloc, claim=oct_s, keep=True))
    elif len(c.dates) >= 2 and _has(c.low, r'physical hours', r'one-to-one', r'24 (physical )?hours') and (oct_s or mar_s):
        counts = [(d, len(c.idx(d))) for d in c.dates[:2]]
        same = len({k for _, k in counts}) == 1
        out.append(Fact(f'No: the row count does not prove that. {join(f"{nice_date(d)} has {k} rows" for d, k in counts)}'
                        + (', but the publisher explains that all days present 96 measures regardless of length: ' if same else '; the publisher explains: ')
                        + 'the March time-change day has only 23 hours, with the values between 1:00 am and 2:00 am set to zero, and the October time-change day '
                          'has 25 hours, with the values between 1:00 am and 2:00 am aggregating two hours.', msrc.sid, mloc, claim=f'{mar_s} {oct_s}'.strip(), keep=True))
        out.append(Fact('So on those two dates the rows are not a uniform one-to-one mapping to elapsed quarter-hours.', c.src.sid,
                        c.loc(f'rows where timestamp starts with {c.dates[0]} and with {c.dates[1]}'), kind='data'))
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
