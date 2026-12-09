"""Famille « locations journalières et horaires » (schéma dteday / hr / casual / registered / cnt).

La famille est reconnue au SCHÉMA des tables fournies, jamais au nom de fichier ni à
l'identifiant de la question. Chaque outil est déclenché par le vocabulaire de la question
et paramétré par ce qu'elle cite (dates, heure, code, taux). Les conventions d'unités sont
lues dans les documents fournis à l'exécution.
"""
from __future__ import annotations

import datetime
import re
from collections import Counter, defaultdict

from core import (Fact, csv_header, doc_units, group_thousands, nice_date, parse_dates, parse_years, read_csv, rnd, retrieve_notes, MONTHS)

NAME = 'bikeshare'
HOURLY_COLS = {'dteday', 'hr', 'casual', 'registered', 'cnt'}
DAILY_COLS = {'dteday', 'casual', 'registered', 'cnt'}


class Ctx:
    def __init__(self, q):
        self.q = q
        self.low = q.text.lower()
        self.day_src = self.hour_src = None
        self.guides = []
        for s in q.sources:
            if s.ext == '.csv':
                cols = csv_header(s.path)
                if HOURLY_COLS <= set(cols):
                    self.hour_src = s
                elif DAILY_COLS <= set(cols):
                    self.day_src = s
            else:
                self.guides.append(s)
        if self.day_src:
            self.day_cols, self.day = read_csv(self.day_src.path)
        if self.hour_src:
            self.hour_cols, self.hour = read_csv(self.hour_src.path)
            self.by_date = defaultdict(list)
            for r in self.hour:
                self.by_date[r['dteday']].append(r)
        self.places = 6 if re.search(r'\bsix\b|\b6\s+decimals', self.low) else 2

    @property
    def ok(self):
        return self.day_src is not None and self.hour_src is not None

    def day_row(self, iso):
        for r in self.day:
            if r['dteday'] == iso:
                return r
        return None

    def absent(self, iso):
        return sorted(set(range(24)) - {int(r['hr']) for r in self.by_date.get(iso, [])})


def applies(q) -> bool:
    return Ctx(q).ok


def _labels(hours):
    """Liste d'étiquettes d'heure, plages contractées : [1..23] -> '1 to 23'."""
    if not hours:
        return 'none'
    runs, start, prev = [], hours[0], hours[0]
    for h in hours[1:]:
        if h != prev + 1:
            runs.append((start, prev))
            start = h
        prev = h
    runs.append((start, prev))
    return ', '.join(str(a) if a == b else (f'{a} and {b}' if b == a + 1 else f'{a} to {b}') for a, b in runs)


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ------------------------------------------------------------------ couverture d'une date
@skill
def date_coverage(c: Ctx):
    dates = parse_dates(c.q.text)
    if not dates or not _has(c.low, r'\bhour', r'\brows?\b', r'coverage', r'label'):
        return []
    if _has(c.low, r'per casual', r'working day', r'workingday', r'\bmean\b', r'\baverage\b'):
        return []
    asks_dropped = _has(c.low, r'\bdrop', r'\bomit', r'left out', r'\bremoved?\b', r'missing altogether', r'\bskip')
    out = []
    for iso in dates:
        rows = c.by_date.get(iso, [])
        loc = f'{c.hour_src.name}, rows where dteday={iso}, column hr'
        if not rows:
            out.append(Fact(f'{c.hour_src.name} has no rows at all for {nice_date(iso)}.', c.hour_src.sid, loc, keep=True))
            continue
        hrs = sorted(int(r['hr']) for r in rows)
        ab = c.absent(iso)
        if asks_dropped:
            out.append(Fact(f'{nice_date(iso)} was not dropped from {c.hour_src.name}: the date is present.', c.hour_src.sid, loc, keep=True))
        txt = f'{c.hour_src.name} has {len(rows)} hourly rows for {nice_date(iso)}, from hour label {hrs[0]} to hour label {hrs[-1]}. '
        if not ab:
            txt += 'All 24 hour labels (0 to 23) are present.'
        elif len(ab) == 1:
            txt += f'Hour label {ab[0]} is the only one absent.'
        else:
            txt += f'Hour labels {_labels(ab)} are absent ({len(ab)} labels), and nothing is filled in for them.'
        must = [len(rows)] + ([ab[0]] if len(ab) == 1 else [hrs[0], hrs[-1]])
        out.append(Fact(txt, c.hour_src.sid, loc, must=must))
    return out + dated_notes(c, dates)


# ------------------------------------------------------------------ drapeaux d'une date
@skill
def date_flags(c: Ctx):
    dates = parse_dates(c.q.text)
    if not dates or not _has(c.low, r'working ?day', r'holiday', r'\bflags?\b', r'weekday'):
        return []
    out = []
    for iso in dates:
        d = c.day_row(iso)
        if not d:
            continue
        hr = c.by_date.get(iso, [])
        same = all(r['workingday'] == d['workingday'] and r['holiday'] == d['holiday'] for r in hr)
        y, m, dd = map(int, iso.split('-'))
        dayname = datetime.date(y, m, dd).strftime('%A')
        loc = f'{c.day_src.name}, row dteday={iso}, columns holiday, weekday, workingday'
        if _has(c.low, r'working ?day'):
            is_wd = d['workingday'] == '1'
            out.append(Fact(f'{nice_date(iso)} is {"" if is_wd else "not "}flagged as a working day in this dataset (workingday={d["workingday"]}).',
                            c.day_src.sid, loc, keep=True))
        out.append(Fact(
            f'In {c.day_src.name} the row for {nice_date(iso)}, a {dayname}, has weekday={d["weekday"]}, holiday={d["holiday"]} and '
            f'workingday={d["workingday"]}; the {len(hr)} rows for that date in {c.hour_src.name} '
            f'{"carry the same holiday and workingday flags" if same else "do not all carry the same flags"}.',
            c.day_src.sid, loc))
    for f in field_notes(c, ['workingday'])[:1]:
        f.kind = 'data'
        out.append(f)
    out += field_notes(c, ['holiday'])
    return out


def field_notes(c: Ctx, fields, per_field=1):
    """Définition documentée d'un champ, dans chaque guide fourni."""
    out = []
    for fld in fields:
        for g in c.guides:
            n = 0
            for loc, text in doc_units(g):
                t = text.lstrip('-+ \t')
                if (f'name={fld}]' in loc or re.match(rf'{re.escape(fld)}\s*:', t)) and n < per_field:
                    short = text if len(text) < 300 else text[:300] + ' …'
                    if g.ext == '.json':
                        m = re.search(r'description: (.*?)(?: ; \w+: |$)', text)
                        u = re.search(r'units: (.*?)(?: ; |$)', text)
                        short = f'{fld}: {m.group(1) if m else text}' + (f' (units: {u.group(1)})' if u else ' (units: not stated)')
                    out.append(Fact(f'{g.name} ({loc}) states: "{short.strip()}"', g.sid, f'{g.name}, {loc}', short.strip(), kind='doc'))
                    n += 1
    return out


# ------------------------------------------------------------------ jour extrême
@skill
def extreme_day(c: Ctx):
    lo = _has(c.low, r'\blowest\b', r'\bfewest\b', r'\bminimum\b', r'\bleast\b')
    hi = _has(c.low, r'\bhighest\b', r'\bmost\b', r'\bmaximum\b', r'\bbusiest\b', r'\bpeak\b')
    if not (lo or hi) or not _has(c.low, r'\bdate\b', r'\bday\b') or _has(c.low, r'hour label', r'\bmonth\b', r'working'):
        return []
    out = []
    for want, fn in (('lowest', min), ('highest', max)):
        if (want == 'lowest') != lo and (want == 'highest') != hi:
            continue
        if (want == 'lowest' and not lo) or (want == 'highest' and not hi):
            continue
        d = fn(c.day, key=lambda r: int(r['cnt']))
        ties = [r['dteday'] for r in c.day if r['cnt'] == d['cnt']]
        iso = d['dteday']
        share = 100 * int(d['casual']) / int(d['cnt']) if int(d['cnt']) else 0
        out.append(Fact(
            f'The {want} daily cnt in {c.day_src.name} is {d["cnt"]} rentals on {nice_date(iso)}'
            f'{"" if len(ties) == 1 else f" (tied across {len(ties)} dates)"}: {d["casual"]} casual and {d["registered"]} registered'
            + (f', so casual rentals are {rnd(share, c.places)}% of that day\'s total.' if _has(c.low, r'share', r'percent', r'casual') else '.'),
            c.day_src.sid, f'{c.day_src.name}, row dteday={iso}, columns casual, registered, cnt',
            must=[d['cnt']] + ([rnd(share, c.places)] if _has(c.low, r'share', r'percent', r'casual') else [])))
        rows = c.by_date.get(iso, [])
        ab = c.absent(iso)
        if _has(c.low, r'hour'):
            out.append(Fact(
                f'{c.hour_src.name} has {len(rows)} hourly row{"s" if len(rows) != 1 else ""} for {nice_date(iso)} '
                f'(hour label{"s" if len(rows) != 1 else ""} {_labels(sorted(int(r["hr"]) for r in rows))}); '
                f'{len(ab)} hour labels are absent ({_labels(ab)}).',
                c.hour_src.sid, f'{c.hour_src.name}, rows where dteday={iso}, column hr', must=[len(rows)]))
    if out:
        out += schema_limits(c) + dated_notes(c, [r['dteday'] for r in c.day if r['cnt'] in {f.must[0] for f in out if f.must}][:2])
    return out


# ------------------------------------------------------------------ complétude
@skill
def completeness(c: Ctx):
    if not _has(c.low, r'missing values', r'every date', r'all 24', r'absent date', r'blank (hourly )?cells?', r'date.hour pairs'):
        return []
    aff = {d: c.absent(d) for d in c.by_date}
    aff = {d: a for d, a in aff.items() if a}
    pairs = sum(len(a) for a in aff.values())
    blank_h = sum(1 for r in c.hour for v in r.values() if v is None or not str(v).strip())
    blank_d = sum(1 for r in c.day for v in r.values() if v is None or not str(v).strip())
    loc = f'{c.hour_src.name}, columns dteday and hr, all {len(c.hour)} rows'
    claims = doc_claims(c, r'missing')
    out = [Fact('Not every date has all 24 hour labels.' if aff else 'Every date has all 24 hour labels.', c.hour_src.sid, loc, keep=True),
           Fact(f'{c.hour_src.name} covers {len(c.by_date)} dates: {len(c.by_date) - len(aff)} have all 24 hour labels and '
                f'{len(aff)} dates lack at least one, which makes {pairs} absent date–hour pairs.',
                c.hour_src.sid, loc, must=[pairs, len(aff)]),
           Fact(f'No cell is blank in the rows that exist ({blank_h} blank cells in {c.hour_src.name}, {blank_d} in {c.day_src.name})'
                + (', so a "no missing values" statement holds for cells but says nothing about hours that have no row.' if aff and not blank_h else '.'),
                c.hour_src.sid, f'{c.hour_src.name}, all columns, all rows')]
    return out + claims


def doc_claims(c: Ctx, pattern, k=2):
    out = []
    for g in c.guides:
        n = 0
        for loc, text in doc_units(g):
            if re.search(pattern, loc + ' ' + text, re.I) and len(text) < 200 and '[' not in loc and n < k:
                out.append(Fact(f'{g.name} ({loc}) states: "{text}"', g.sid, f'{g.name}, {loc}', text, kind='doc'))
                n += 1
    return out


# ------------------------------------------------------------------ volumes et période
@skill
def record_counts(c: Ctx):
    if not _has(c.low, r'how many (are|records|rows)', r'number of (daily|hourly) records', r'\bperiod\b', r'yr codes?',
                r'hourly records', r'daily records'):
        return []
    if _has(c.low, r'weather', r'working') or parse_dates(c.q.text):
        return []
    out = []
    if _has(c.low, r'\bperiod\b', r'\byr\b', r'daily records'):
        ymap = Counter((r['yr'], r['dteday'][:4]) for r in c.day)
        parts = ', '.join(f'yr={k[0]} is {k[1]} ({v} daily rows)' for k, v in sorted(ymap.items()))
        out.append(Fact(
            f'{c.day_src.name} has {len(c.day)} daily records running from {nice_date(c.day[0]["dteday"])} to '
            f'{nice_date(c.day[-1]["dteday"])}; {parts}.',
            c.day_src.sid, f'{c.day_src.name}, columns dteday and yr, all rows', must=[len(c.day)]))
    if _has(c.low, r'hour'):
        out.append(Fact(f'{c.hour_src.name} contains {len(c.hour)} data rows (header excluded).', c.hour_src.sid,
                        f'{c.hour_src.name}, row count', must=[len(c.hour)]))
        for g in c.guides:
            for loc, text in doc_units(g):
                for m in re.finditer(r'(?:Records:\s*|num_instances\D{0,4})(\d{3,})', loc + ' ' + text):
                    n = int(m.group(1))
                    if abs(n - len(c.hour)) > len(c.hour) // 2:
                        continue
                    diff = n - len(c.hour)
                    rel = 'the same as' if diff == 0 else f'{abs(diff)} {"more" if diff > 0 else "fewer"} than'
                    out.append(Fact(
                        f'{g.name} ({loc}) gives {n} hourly records, which is {rel} the {len(c.hour)} rows in the supplied {c.hour_src.name}.',
                        g.sid, f'{g.name}, {loc}', must=[abs(diff)] if diff else [], kind='data'))
    return out


# ------------------------------------------------------------------ clé « instant »
@skill
def instant_lookup(c: Ctx):
    if 'instant' not in c.low:
        return []
    nums = re.findall(r'instant\s+(\d+)', c.low) or ['1']
    hd = {r['instant']: r['dteday'] for r in c.hour}
    same = sum(1 for r in c.day if hd.get(r['instant']) == r['dteday'])
    loc = f'{c.hour_src.name} and {c.day_src.name}, columns instant and dteday'
    out = []
    if _has(c.low, r'\bjoin', r'\bmerge', r'\bkey\b', r'\blink'):
        safe = same == len(c.day)
        out.append(Fact(f'instant is {"" if safe else "not "}a valid key for joining {c.day_src.name} to {c.hour_src.name}.', c.hour_src.sid, loc, keep=True))
    for n in nums[:2]:
        d = next((r for r in c.day if r['instant'] == n), None)
        h = next((r for r in c.hour if r['instant'] == n), None)
        if d and h:
            out.append(Fact(
                f'instant {n} is the daily record for {nice_date(d["dteday"])} (cnt {d["cnt"]}) in {c.day_src.name}, but the hourly '
                f'record for {nice_date(h["dteday"])} at hour label {h["hr"]} (cnt {h["cnt"]}) in {c.hour_src.name}.',
                c.day_src.sid, f'{c.day_src.name}, row instant={n}; {c.hour_src.name}, row instant={n}', must=[d['cnt'], h['cnt']]))
    out.append(Fact(
        f'instant is a separate record index in each file ({c.day_src.name} runs from 1 to {len(c.day)}, {c.hour_src.name} from 1 to {len(c.hour)}): '
        f'of the {len(c.day)} instant values found in both files, only {same} refer{"s" if same == 1 else ""} to the same date. '
        f'The column the two files share is dteday; {c.hour_src.name} adds hr.',
        c.hour_src.sid, loc))
    return out + field_notes(c, ['instant'])


# ------------------------------------------------------------------ totaux annuels
@skill
def annual_totals(c: Ctx):
    if not _has(c.low, r'annual', r'\byear', r'from \d{4} to \d{4}') or not _has(c.low, r'total', r'grow', r'change', r'increase'):
        return []
    if _has(c.low, r'\bmonth\b', r'yr codes'):
        return []
    tot = Counter()
    for r in c.day:
        tot[r['dteday'][:4]] += int(r['cnt'])
    years = [y for y in parse_years(c.q.text) if y in tot] or sorted(tot)
    out = [Fact('Recorded rentals (sum of cnt in ' + c.day_src.name + ') were ' +
                ' and '.join(f'{tot[y]} in {y}' for y in years) + '.',
                c.day_src.sid, f'{c.day_src.name}, column cnt summed by calendar year of dteday', must=[tot[y] for y in years])]
    if len(years) >= 2:
        a, b = years[0], years[1]
        pct = 100 * (tot[b] - tot[a]) / tot[a]
        out.append(Fact(f'From {a} to {b} that is a change of {tot[b] - tot[a]} rentals, or {rnd(pct, c.places)}% relative to {a}.',
                        c.day_src.sid, f'{c.day_src.name}, column cnt, years {a} and {b}', must=[rnd(pct, c.places)]))
    return out


# ------------------------------------------------------------------ rapprochement jour / heure
@skill
def reconcile(c: Ctx):
    if not _has(c.low, r'reconcil', r'disagree') or not _has(c.low, r'total', r'cnt'):
        return []
    if _has(c.low, r'\bjoin\b', r'missing values', r'casual plus'):
        return []
    td = sum(int(r['cnt']) for r in c.day)
    th = sum(int(r['cnt']) for r in c.hour)
    bad = sum(1 for r in c.day if int(r['cnt']) != sum(int(x['cnt']) for x in c.by_date.get(r['dteday'], [])))
    return [Fact(f'The daily and hourly rental totals {"reconcile exactly" if td == th and not bad else "do not reconcile"}.',
                 c.day_src.sid, f'{c.day_src.name} and {c.hour_src.name}, column cnt', keep=True),
            Fact(f'Total rentals are {td} in {c.day_src.name} and {th} in {c.hour_src.name}'
                 f'{"" if td == th else f", a difference of {abs(td - th)}"}.',
                 c.day_src.sid, f'{c.day_src.name}, column cnt, all rows; {c.hour_src.name}, column cnt, all rows', must=[td]),
            Fact(f'Summing the hourly cnt by date and comparing it with the daily cnt gives {bad} dates out of {len(c.day)} where the two disagree.',
                 c.hour_src.sid, f'{c.hour_src.name}, cnt summed by dteday, against {c.day_src.name} cnt', must=[bad])]


# ------------------------------------------------------------------ identité cnt = casual + registered
@skill
def identity(c: Ctx):
    if not (_has(c.low, r'casual') and _has(c.low, r'registered') and _has(c.low, r'equal', r'always', r'\bsum\b', r'add up')):
        return []
    res = []
    for src, rows in ((c.day_src, c.day), (c.hour_src, c.hour)):
        bad = sum(1 for r in rows if int(r['casual']) + int(r['registered']) != int(r['cnt']))
        res.append((src, rows, bad))
    allok = all(b == 0 for _, _, b in res)
    out = [Fact(f'cnt {"equals casual plus registered in every row of both files" if allok else "does not always equal casual plus registered"}.',
                c.day_src.sid, f'{c.day_src.name} and {c.hour_src.name}, columns casual, registered, cnt', keep=True)]
    for src, rows, bad in res:
        out.append(Fact(f'In {src.name} the identity holds in {len(rows) - bad} of {len(rows)} rows ({bad} exceptions).',
                        src.sid, f'{src.name}, columns casual, registered, cnt, all {len(rows)} rows', must=[len(rows)]))
    return out


# ------------------------------------------------------------------ mois le plus fort
@skill
def monthly(c: Ctx):
    if not _has(c.low, r'\bmonth\b'):
        return []
    years = parse_years(c.q.text)
    tot = Counter()
    for r in c.day:
        if not years or r['dteday'][:4] in years:
            tot[r['dteday'][:7]] += int(r['cnt'])
    if not tot:
        return []
    lo = _has(c.low, r'\blowest\b', r'\bfewest\b', r'\bleast\b')
    rank = sorted(tot.items(), key=lambda kv: kv[1], reverse=not lo)
    (m1, v1), (m2, v2) = rank[0], rank[1]
    name = lambda ym: f'{MONTHS[int(ym[5:]) - 1]} {ym[:4]}'
    return [Fact(f'The calendar month with the {"fewest" if lo else "most"} recorded rentals{" in " + years[0] if years else ""} is '
                 f'{name(m1)} with {v1} rentals (sum of daily cnt); next is {name(m2)} with {v2}.',
                 c.day_src.sid, f'{c.day_src.name}, column cnt summed by month of dteday', must=[v1])]


# ------------------------------------------------------------------ catégorie météo
@skill
def weather_category(c: Ctx):
    m = re.search(r'(?:weather(?:sit)?(?: category| code| situation)?|category)\s*(?:=|of)?\s*(\d)\b', c.low)
    if not m:
        return []
    code = m.group(1)
    rows = [r for r in c.hour if r['weathersit'] == code]
    days = [r for r in c.day if r['weathersit'] == code]
    loc = f'{c.hour_src.name}, rows where weathersit={code}, column cnt'
    if not rows:
        return [Fact(f'No row of {c.hour_src.name} has weathersit={code}.', c.hour_src.sid, loc, keep=True)]
    vals = [int(r['cnt']) for r in rows]
    zeros = sum(1 for v in vals if v == 0)
    out = []
    if _has(c.low, r'no rentals', r'zero rentals', r'nobody', r'no one'):
        out.append(Fact(f'weathersit={code} does not mean there were no rentals: '
                        + (f'all {len(rows)} recorded hourly rows with that code have rentals.' if not zeros
                           else f'{len(rows) - zeros} of the {len(rows)} recorded hourly rows with that code have rentals.'),
                        c.hour_src.sid, loc, keep=True) if zeros < len(rows) else
                   Fact(f'All {len(rows)} recorded hourly rows with weathersit={code} have a cnt of zero.', c.hour_src.sid, loc, keep=True))
    listing = '; '.join(f'{nice_date(r["dteday"])} at hour label {r["hr"]}, cnt {r["cnt"]}' for r in rows[:6])
    out.append(Fact(f'{c.hour_src.name} has {len(rows)} hourly rows with weathersit={code}'
                    f'{" (" + listing + ")" if len(rows) <= 6 else ""}; their mean cnt is {rnd(sum(vals) / len(vals), c.places)}.',
                    c.hour_src.sid, loc, must=[len(rows), rnd(sum(vals) / len(vals), c.places)]))
    out.append(Fact(f'The evidence is limited to those {len(rows)} hourly rows out of {len(c.hour)}; {c.day_src.name} has {len(days)} daily rows with this code.',
                    c.day_src.sid, f'{c.day_src.name}, column weathersit', keep=len(rows) < 30))
    for g in c.guides:
        for loc2, text in doc_units(g):
            if re.match(rf'\W*{code}\s*:', text) and re.search(r'rain|snow|clear|mist', text, re.I):
                out.append(Fact(f'{g.name} ({loc2}) describes weathersit {code} as: "{text.lstrip("-+ ")}"', g.sid, f'{g.name}, {loc2}', text, kind='doc'))
                break
    return out


# ------------------------------------------------------------------ limites du schéma
CONCEPTS = [
    ('a station or dock identifier', r'station|dock|terminal', r'station|dock|terminal'),
    ('coordinates or an address', r'nearest|where|map|locat|coordinate|address', r'lat|lon|coord|address|^x$|^y$'),
    ('bicycle availability or stock', r'availab|in stock|free bike', r'avail|stock|bikes?_|capacity'),
    ('service status, opening hours or closures', r'closed|closure|open|out of service|service was', r'status|open|clos|outage'),
    ('a customer or user identifier', r'unique|distinct (customers|users|visitors)|customers|visitors', r'user_?id|member|customer|rider'),
    ('the reason a row is absent', r'missing hourly rows|absent rows|proof', r'reason|flag_missing|note'),
]


def schema_limits(c: Ctx, force=False):
    hits = []
    cols = list(dict.fromkeys(c.day_cols + c.hour_cols))
    for label, qpat, colpat in CONCEPTS:
        if re.search(qpat, c.low) and not any(re.search(colpat, col.lower()) for col in cols):
            hits.append(label)
    if not hits:
        return []
    loc = f'{c.hour_src.name}, header row; {c.day_src.name}, header row'
    claim = f'Columns of {c.hour_src.name}: {", ".join(c.hour_cols)}; {c.day_src.name} has the same columns without hr.'
    other = [h for h in hits if 'identifier' not in h or 'station' in h]
    out = []
    if other:
        tail = ' An absent hourly row shows only that no record was supplied for that hour.' if any('absent' in h for h in other) else ''
        out.append(Fact(f'The supplied files cannot confirm that: no column in {c.hour_src.name} or {c.day_src.name} records {_join(other)}.' + tail,
                        c.hour_src.sid, loc, claim, kind='schema', keep=True))
    if any('customer' in h for h in hits):
        out.append(Fact(f'No column identifies individual customers: cnt, casual and registered count rentals aggregated over the whole system, '
                        f'not unique people.', c.hour_src.sid, loc, claim, kind='schema', keep=True))
    return out


def dated_notes(c: Ctx, isos):
    """Lignes des guides qui citent une des dates concernées."""
    out = []
    for iso in isos:
        out += doc_claims(c, re.escape(iso) + '|' + re.escape(nice_date(iso)), k=1)
    return out


def _join(items):
    return items[0] if len(items) == 1 else '; '.join(items[:-1]) + '; or ' + items[-1]


@skill
def schema_question(c: Ctx):
    if not _has(c.low, r'station', r'nearest', r'availab'):
        return []
    out = schema_limits(c)
    if not out:
        return []
    hits = [label for label, qpat, colpat in CONCEPTS if re.search(qpat, c.low)
            and not any(re.search(colpat, col.lower()) for col in c.day_cols + c.hour_cols) and 'customer' not in label]
    out.append(Fact(f'To answer the request we would still need {_join(hits).replace("; or ", "; and ")}, none of which is in these files; each row is a system-wide '
                    f'count for a date ({c.day_src.name}) or a date and hour ({c.hour_src.name}).',
                    c.hour_src.sid, f'{c.hour_src.name}, columns dteday, hr, casual, registered, cnt', kind='schema'))
    return out + field_notes(c, ['cnt'])


# ------------------------------------------------------------------ budget linéaire défini par la question
@skill
def linear_budget(c: Ctx):
    cas = re.search(r'(\d+(?:\.\d+)?)\s*(?:credits?|€|eur|euros?|dollars?|\$)?\s*per casual', c.low)
    reg = re.search(r'(\d+(?:\.\d+)?)\s*(?:credits?|€|eur|euros?|dollars?|\$)?\s*per registered', c.low)
    if not (cas and reg):
        return []
    fee = re.search(r'(\d+(?:\.\d+)?)\s*(?:credits?|€|eur|euros?|dollars?|\$)?\s*for each (?:of those )?(?:dates?|days?)', c.low)
    dates = parse_dates(c.q.text)
    rows = [r for r in (c.day_row(d) for d in dates) if r]
    if not rows:
        return []
    rc, rr, rf = float(cas.group(1)), float(reg.group(1)), float(fee.group(1)) if fee else 0.0
    sc, sr = sum(int(r['casual']) for r in rows), sum(int(r['registered']) for r in rows)
    active = sum(1 for r in rows if int(r['cnt']) > 0)
    total = rc * sc + rr * sr + rf * active
    detail = '; '.join(f'{nice_date(r["dteday"])}: {r["casual"]} casual, {r["registered"]} registered' for r in rows)
    out = [Fact(f'{c.day_src.name} records {detail} — {sc} casual and {sr} registered rentals over the {len(rows)} dates, '
                f'{active} of which have at least one recorded rental.',
                c.day_src.sid, f'{c.day_src.name}, rows dteday in {", ".join(dates)}, columns casual, registered, cnt', must=[sc, sr]),
           Fact(f'Under the question\'s hypothetical rates the total is {rnd(total, c.places)} credits: casual {rnd(rc * sc, 2)} + '
                f'registered {rnd(rr * sr, 2)}' + (f' + date allowance {rnd(rf * active, 2)}' if fee else '') +
                '. These are counts of rental events, not of distinct customers.',
                c.day_src.sid, f'{c.day_src.name}, same rows, question-defined rates', must=[rnd(total, c.places)])]
    return out


# ------------------------------------------------------------------ profils par jour ouvré
@skill
def hour_profile(c: Ctx):
    if not (_has(c.low, r'hour label', r'which hour') and _has(c.low, r'mean', r'average') and _has(c.low, r'working')):
        return []
    if re.search(r'\bhour\s+\d{1,2}\b', c.low):
        return []
    out = []
    for wd, label in (('1', 'working days (workingday=1)'), ('0', 'other days (workingday=0)')):
        g = defaultdict(list)
        for r in c.hour:
            if r['workingday'] == wd:
                g[int(r['hr'])].append(int(r['cnt']))
        best = max(g, key=lambda h: sum(g[h]) / len(g[h]))
        out.append(Fact(f'On {label}, hour label {best} has the highest mean cnt: {rnd(sum(g[best]) / len(g[best]), c.places)} '
                        f'rentals per recorded hourly row ({len(g[best])} rows).',
                        c.hour_src.sid, f'{c.hour_src.name}, rows where workingday={wd}, cnt averaged by hr',
                        must=[best, rnd(sum(g[best]) / len(g[best]), c.places)]))
    return out


@skill
def daily_mean_by_workingday(c: Ctx):
    if not (_has(c.low, r'average daily', r'daily cnt', r'mean daily', r'per date') and _has(c.low, r'working')):
        return []
    out = []
    for wd, label in (('1', 'working days (workingday=1)'), ('0', 'other days (workingday=0)')):
        v = [int(r['cnt']) for r in c.day if r['workingday'] == wd]
        out.append(Fact(f'Average daily cnt on {label}: {rnd(sum(v) / len(v), c.places)} rentals over {len(v)} dates.',
                        c.day_src.sid, f'{c.day_src.name}, rows where workingday={wd}, column cnt, one row per date',
                        must=[rnd(sum(v) / len(v), c.places)]))
    return out


@skill
def hour_denominators(c: Ctx):
    m = re.search(r'\bhour\s+(\d{1,2})\b', c.low)
    if not (m and _has(c.low, r'working') and _has(c.low, r'denominator', r'recorded rows', r'every working', r'as zero')):
        return []
    h = int(m.group(1))
    wd = '0' if _has(c.low, r'non-working', r'other days') else '1'
    rows = [r for r in c.hour if r['workingday'] == wd and r['hr'] == str(h)]
    dates = [r['dteday'] for r in c.day if r['workingday'] == wd]
    s = sum(int(r['cnt']) for r in rows)
    lack = sorted(set(dates) - {r['dteday'] for r in rows})
    return [Fact(f'At hour label {h} on workingday={wd} dates, {c.hour_src.name} has {len(rows)} recorded rows with a total cnt of {s}, '
                 f'so the mean over recorded rows is {rnd(s / len(rows), c.places)}.',
                 c.hour_src.sid, f'{c.hour_src.name}, rows where workingday={wd} and hr={h}, column cnt',
                 must=[len(rows), rnd(s / len(rows), c.places)]),
            Fact(f'{c.day_src.name} lists {len(dates)} dates with workingday={wd}; dividing the same total by {len(dates)} treats the absent hour as zero '
                 f'and gives {rnd(s / len(dates), c.places)}.',
                 c.day_src.sid, f'{c.day_src.name}, rows where workingday={wd}; {c.hour_src.name}, hr={h}',
                 must=[len(dates), rnd(s / len(dates), c.places)]),
            Fact(f'The two results differ only because {len(lack)} such date{"s have" if len(lack) != 1 else " has"} no hour-{h} row'
                 f'{" (" + ", ".join(nice_date(d) for d in lack[:3]) + ")" if lack else ""}: the first averages the hours that were recorded, '
                 f'the second assumes zero rentals in an hour that was not recorded.',
                 c.hour_src.sid, f'{c.hour_src.name}, rows where workingday={wd} and hr={h}, column dteday', keep=True)]


# ------------------------------------------------------------------ moyenne d'un champ avec heure absente
@skill
def field_mean_with_gap(c: Ctx):
    dates = parse_dates(c.q.text)
    fld = next((f for f in ('atemp', 'temp', 'hum', 'windspeed') if re.search(rf'\b{f}\b', c.low)), None)
    if not (dates and fld and _has(c.low, r'\bmean\b', r'\baverage\b')):
        return []
    out = []
    for iso in dates[:2]:
        rows = c.by_date.get(iso, [])
        d = c.day_row(iso)
        if not rows or not d:
            continue
        ab = c.absent(iso)
        vals = [float(r[fld]) for r in rows]
        m_rec, m_all = sum(vals) / len(vals), sum(vals) / 24
        p = c.places
        match = [n for n, v in (('recorded-hours mean', m_rec), ('zero-filled mean over 24', m_all)) if rnd(v, p) == rnd(float(d[fld]), p)]
        out.append(Fact(f'{c.hour_src.name} has {len(rows)} rows for {nice_date(iso)}; hour label{"s" if len(ab) != 1 else ""} {_labels(ab)} '
                        f'{"are" if len(ab) != 1 else "is"} absent.',
                        c.hour_src.sid, f'{c.hour_src.name}, rows where dteday={iso}, column hr', must=[ab[0]] if len(ab) == 1 else []))
        out.append(Fact(f'Mean {fld} over the {len(rows)} recorded hours is {rnd(m_rec, p)}; inserting zero for the absent hour and dividing '
                        f'by 24 gives {rnd(m_all, p)}. The daily {fld} in {c.day_src.name} is {rnd(float(d[fld]), p)}, which matches '
                        f'{"the " + match[0] if len(match) == 1 else ("both" if match else "neither")} to {p} decimals.',
                        c.hour_src.sid, f'{c.hour_src.name}, rows where dteday={iso}, column {fld}; {c.day_src.name}, row dteday={iso}, column {fld}',
                        must=[rnd(m_rec, p), rnd(m_all, p)]))
    return out


# ------------------------------------------------------------------ dénormalisation selon les documents
def conventions(c: Ctx, fld):
    """Conventions documentées pour un champ : [(source, emplacement, description, fonction)]."""
    out = []
    for g in c.guides:
        for loc, text in doc_units(g):
            t = text.lstrip('-+ \t')
            if not (f'name={fld}]' in loc or re.match(rf'{re.escape(fld)}\s*:', t)):
                continue
            mm = re.search(r't_min\s*=\s*([+-]?\d+(?:\.\d+)?)\D+t_max\s*=\s*([+-]?\d+(?:\.\d+)?)', text)
            dv = re.search(r'divided (?:to|by) (\d+(?:\.\d+)?)', text)
            unit = re.search(r'units: ([^;]+)', text)
            unit = unit.group(1).strip() if unit else None
            if any(o[0] is g for o in out):
                continue
            if mm:
                a, b = float(mm.group(1)), float(mm.group(2))
                out.append((g, loc, f'(t - t_min)/(t_max - t_min) with t_min={mm.group(1)}, t_max={mm.group(2)}', lambda v, a=a, b=b: v * (b - a) + a, unit))
            elif dv:
                k = float(dv.group(1))
                out.append((g, loc, f'value divided by {dv.group(1)}', lambda v, k=k: v * k, unit))
    return out


UNIT_WORDS = r'metres? per second|meters? per second|\bm/s\b|km/h|kilomet\w+ per hour|\bmph\b|miles per hour|\bknots?\b|beaufort'


@skill
def denormalise(c: Ctx):
    fld = next((f for f in ('atemp', 'windspeed', 'hum', 'temp') if re.search(rf'\b{f}\b', c.low)), None)
    if fld is None:
        fld = next((f for w, f in (('humidity', 'hum'), ('wind', 'windspeed'), ('celsius', 'temp'), ('temperature', 'temp')) if w in c.low), None)
    if not fld or _has(c.low, r'\bmean\b', r'\baverage\b'):
        return []
    which = 'last' if _has(c.low, r'\blast\b', r'\bfinal\b') else ('first' if _has(c.low, r'\bfirst\b') else None)
    table = (c.day_src, c.day) if (_has(c.low, r'\bdaily\b') and not _has(c.low, r'hourly')) else (c.hour_src, c.hour)
    if which is None:
        return []
    src, rows = table
    r = rows[0] if which == 'first' else rows[-1]
    v = float(r[fld])
    where = f'dteday={r["dteday"]}' + (f', hr={r["hr"]}' if 'hr' in r else '')
    out = [Fact(f'The {which} row of {src.name} (instant {r["instant"]}, {where}) stores {fld}={r[fld]}.',
                src.sid, f'{src.name}, row instant={r["instant"]}, column {fld}')]
    res, stated_units, groups = [], [], {}
    for g, loc, desc, fn, unit in conventions(c, fld):
        val = rnd(fn(v), c.places)
        res.append(val)
        if unit:
            stated_units.append(unit)
        groups.setdefault((desc, val), []).append((g, loc, fn))
    unit_txt = {'temp': ' °C', 'atemp': ' °C', 'hum': '%'}.get(fld, '')
    for (desc, val), members in groups.items():
        g, loc, fn = members[0]
        exact = rnd(fn(v), 6).rstrip('0').rstrip('.')
        whole = val.rstrip('0').rstrip('.') if float(val) == int(float(val)) and unit_txt == '%' else val
        shown = whole if float(exact) == float(val) else f'{exact}, which is {val} to {c.places} decimals'
        names = ' and '.join(m[0].name for m in members)
        out.append(Fact(f'{names} {"documents" if len(members) == 1 else "both document"} {fld} as {desc}; undoing that convention turns {r[fld]} into {shown}{unit_txt}.',
                        g.sid, f'{g.name}, {loc}', must=[val]))
    if len(groups) > 1:
        nums = sorted(float(x) for x in set(res))
        out.append(Fact(f'The two documented conventions therefore disagree by {rnd(nums[-1] - nums[0], c.places)}{unit_txt} for this same stored value.',
                        src.sid, f'{src.name}, row instant={r["instant"]}, column {fld}', keep=True))
    asked = re.search(UNIT_WORDS, c.low)
    if asked:
        defs = ' '.join(t for g in c.guides for l, t in doc_units(g) if f'name={fld}]' in l or re.match(rf'\W*{fld}\s*:', t))
        found = re.search(UNIT_WORDS, defs.lower())
        gnames = ' nor '.join(g.name for g in c.guides)
        if found or stated_units:
            out.append(Fact(f'The supplied documentation states a unit for {fld}: {found.group(0) if found else stated_units[0]}.',
                            c.guides[0].sid, f'{c.guides[0].name}, definition of {fld}', keep=True))
        else:
            out.append(Fact(f'The supplied documents do not establish that the unit is {asked.group(0)}: neither {gnames} states any physical unit for {fld}.',
                            c.guides[0].sid, f'{c.guides[0].name}, definition of {fld}', keep=True))
    return out


# ------------------------------------------------------------------ légendes contradictoires
@skill
def legend(c: Ctx):
    fld = next((f for f in ('season', 'weathersit', 'weekday', 'yr') if re.search(rf'\b{f}\b', c.low)), None)
    if not fld or not _has(c.low, r'legend', r'documents?', r'what do', r'call'):
        return []
    notes = field_notes(c, [fld])
    for f in notes:
        f.kind = 'data'
        lst = re.search(r'\d\s*:\s*[A-Za-z]+(?:\s*,\s*\d\s*:\s*[A-Za-z]+)+', f.claim)
        if lst:
            f.text = f'{f.locator.split(",")[0]} gives the {fld} legend as "{lst.group(0)}".'
    legends = {re.sub(r'[^a-z0-9:,]', '', f.claim.lower().split(':', 1)[-1]) for f in notes}
    out = []
    if len(notes) > 1:
        out.append(Fact(f'The supplied documents give {"different legends" if len(legends) > 1 else "the same legend"} for {fld}.',
                        notes[0].sid, notes[0].locator, keep=True))
    out += notes
    cited = re.search(rf'{fld}\s*(?:=|code)?\s*(\d+)', c.low)
    if cited and 'mnth' in c.day_cols:
        months = sorted({int(r['mnth']) for r in c.day if r[fld] == cited.group(1)})
        if months:
            out.append(Fact(f'In {c.day_src.name}, the rows with {fld}={cited.group(1)} fall in the calendar months '
                            f'{", ".join(MONTHS[m - 1] for m in months)}.', c.day_src.sid,
                            f'{c.day_src.name}, rows where {fld}={cited.group(1)}, column mnth'))
    if len(legends) > 1:
        out.append(Fact(f'Neither document refers to the other legend, so the files themselves do not say why the two differ.',
                        notes[0].sid, notes[0].locator) if not any(
            re.search(r'legend|previously|corrected|erratum|formerly', t, re.I) for g in c.guides for _, t in doc_units(g)) else
            Fact('The documentation mentions a correction; see the quoted lines.', notes[0].sid, notes[0].locator))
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
                if f.kind not in ('doc', 'note'):
                    f.text = group_thousands(f.text)
                if all(f.text != g.text for g in facts):
                    facts.append(f)
    if facts:
        for n in retrieve_notes(q, c.guides, k=2):
            dup = any((f.sid, f.locator) == (n.sid, n.locator) or n.claim.lstrip('-+ ')[:40] in f.text for f in facts)
            if not dup and sum(1 for f in facts if f.kind in ('doc', 'note')) < 3:
                n.kind = 'note'          # montré au modèle, pas cité comme preuve
                facts.append(n)
    return facts, used
