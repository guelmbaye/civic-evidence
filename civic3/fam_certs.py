"""Famille « instantanés de certificats énergétiques de bâtiments publics » (itération 19 : Display Energy Certificates
de Dublin City Council, 2022, 2023 et 2025).

Reconnue à la STRUCTURE : au moins deux CSV au même en-tête, avec une colonne de noms de bâtiments, une colonne de
surface (« m² » sans « kWh ») et au moins deux colonnes d'intensité (« kWh/m² »). Chaque fichier est un instantané ;
son libellé est l'année portée par son nom d'origine (« certificates-2025.csv »), comme le demandent les conventions
(« use the named frozen snapshots »). Les rôles des colonnes sont trouvés par leur nom (chauffage, électricité, note
actuelle, note précédente, « Valid Until », indicateur CO2). La cohorte commune est l'ensemble des noms présents dans tous
les instantanés ; la clé est le nom exact du bâtiment. Les conventions (origine des dates de tableur, proxy annualisé =
surface × intensité, pourcentage rapporté à la période la plus ancienne) sont lues dans le guide fourni. Calculs en
décimal exact, arrondis HALF_UP à la fin. Bibliothèque standard seule.
"""
from __future__ import annotations

import datetime
import json
import re
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from core import Fact, csv_header, read_csv, read_text

NAME = 'certs'
_CACHE: dict = {}


def D(s) -> Decimal:
    return Decimal(str(s).replace('\xa0', '').replace(',', '').strip())


def q2(x, d=2) -> Decimal:
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def f2(x, d=2) -> str:
    return f'{q2(x, d):,}'


def pc(new, old) -> str:
    v = q2((new - old) / old * 100)
    return f'{v:+}'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


def _role(cols, *need, avoid=()):
    for c in cols:
        lc = c.lower()
        if all(n in lc for n in need) and not any(a in lc for a in avoid):
            return c
    return None


class Snap:
    def __init__(self, src):
        self.src, self.name = src, src.name
        self.ok = False
        h = [x.lower() for x in csv_header(src.path)]
        if not (any('kwh' in x and 'heat' in x for x in h) and any('kwh' in x and 'electric' in x for x in h) and src.path.stat().st_size < 5_000_000):
            return                                              # en-tête lu seul : les autres CSV ne sont pas chargés
        self.cols, self.rows = read_csv(src.path)
        c = self.cols
        self.area = _role(c, 'm²', avoid=('kwh',)) or _role(c, 'm2', avoid=('kwh',))
        self.heat = _role(c, 'heat', 'kwh')
        self.elec = _role(c, 'electric', 'kwh')
        self.bname = _role(c, 'building') or _role(c, 'name')
        self.cur = _role(c, 'current', 'rating')
        self.prev = _role(c, 'previous', 'rating')
        self.valid = _role(c, 'valid')
        self.co2 = _role(c, 'co2')
        self.id = next((x for x in c if x.strip().lower() == 'id'), None)
        y = re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', src.name)
        self.year = y[-1] if y else ''
        self.ok = bool(self.area and self.heat and self.elec and self.bname and self.year and self.rows)
        if self.ok:
            names = [r[self.bname] for r in self.rows]
            self.ok = len(set(names)) == len(names)
        self.by = {r[self.bname]: (k, r) for k, r in enumerate(self.rows, 2)} if self.ok else {}

    def loc(self, building, *cols):
        return f'{self.name}, {building}: ' + ', '.join(cols) if building else f'{self.name}, ' + ', '.join(cols)

    def proxy(self, r, cols):
        return D(r[self.area]) * sum(D(r[c]) for c in cols)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.snaps, self.guide, self.meta = [], None, None
        for s in q.sources:
            if s.ext != '.csv':
                continue
            key = ('snap', str(s.path))
            if key not in _CACHE:
                try:
                    sn = Snap(s)
                    _CACHE[key] = sn if sn.ok else None
                except (OSError, ValueError, KeyError, InvalidOperation):
                    _CACHE[key] = None
            if _CACHE[key]:
                self.snaps.append(_CACHE[key])
        heads = {tuple(s.cols) for s in self.snaps}
        if len(self.snaps) < 2 or len(heads) != 1 or len({s.year for s in self.snaps}) != len(self.snaps):
            self.snaps = []
            return
        self.snaps.sort(key=lambda s: s.year)
        for s in q.sources:
            if s.ext in ('.md', '.txt'):
                t = read_text(s.path)
                if re.search(r'annuali[sz]ed', t, re.I):
                    self.guide = (s, t)
            elif s.ext == '.json':
                try:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('result'), dict) and d['result'].get('resources'):
                        self.meta = (s, d['result'])
                except ValueError:
                    pass
        self.year = {s.year: s for s in self.snaps}
        self.common = set.intersection(*(set(s.by) for s in self.snaps))

    @property
    def ok(self):
        return bool(self.snaps)

    def named(self):
        """Bâtiments cités par la question, dans l'ordre de la question."""
        allnames = set().union(*(s.by for s in self.snaps))
        hits = []
        for n in allnames:
            i = self.text.find(n.replace('’', "'"))
            if i >= 0:
                hits.append((i, -len(n), n))
        out = []
        for i, _, n in sorted(hits):
            if not any(n != m and n in m for m in (h[2] for h in hits)):
                out.append(n)
        return out

    def years(self):
        ys = [y for y in re.findall(r'(?<!\d)((?:19|20)\d\d)(?!\d)', self.text) if y in self.year]
        return list(dict.fromkeys(ys))

    def gloc(self):
        return f'{self.guide[0].name}, Calculation conventions' if self.guide else ''

    def gsid(self):
        return self.guide[0].sid if self.guide else self.snaps[0].src.sid


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _cols(c: Ctx, s: Snap):
    """Colonnes d'intensité demandées par la question pour le proxy annualisé."""
    t = c.low
    h = bool(re.search(r'heating', t))
    e = bool(re.search(r'electricity', t))
    if re.search(r'heating[- ]plus[- ]electricity|heating and electricity|heating \+ electricity', t) or (h and e and 'proxy' in t and not re.search(r'heating proxy', t)):
        return [s.heat, s.elec], 'heating-plus-electricity'
    if re.search(r'heating proxy', t) or (h and not e):
        return [s.heat], 'heating'
    if e:
        return [s.elec], 'electricity'
    return None, ''


# ================================================================= clés et couverture
@skill
def id_join(c: Ctx):
    if not (_has(c.low, r'\bids?\b') and _has(c.low, r'join')):
        return []
    b = c.named()
    if not b:
        return []
    b = b[0]
    ids = [(s, s.by[b][1][s.id]) for s in c.snaps if b in s.by and s.id]
    if len(ids) < 2:
        return []
    odd = [(s, v) for s, v in ids if v != ids[0][1]] or [(s, v) for s, v in ids if v != ids[-1][1]]
    first = odd[0][0] if odd else ids[0][0]
    out = [Fact(f'{b} has ID ' + ', '.join(f'{v} in {s.year}' for s, v in ids) + '.', first.src.sid, first.loc(b, 'ID'), must=[v for _, v in ids], keep=True)]
    why, where = [], None
    for s0, v in odd:
        for s in c.snaps:
            if s is s0:
                continue
            same = [r[s.bname] for r in s.rows if r[s.id] == v]
            other = [(r[s.bname], col) for r in s.rows for col in s.cols if col != s.id and r[col].replace('\xa0', '').strip() == v]
            if same:
                why.append(f'in {s.year} ID {v} is {same[0]}')
                where = where or (s, same[0], s.id)
            elif other:
                why.append(f'no {s.year} row has ID {v}; that value appears only as {other[0][0]}\'s {other[0][1]}')
                where = where or (s, other[0][0], other[0][1])
    stable = len({v for _, v in ids}) == 1
    out.append(Fact(('No problem with the key itself: the ID is the same in every snapshot.' if stable else
                     'ID is not a stable building key across snapshots' + (' (' + '; '.join(why[:2]) + ')' if why else '') + ', so an ID join can attach the '
                     'wrong building.') + ' Join on the exact Building name, unique in each snapshot.', where[0].src.sid if where else ids[-1][0].src.sid,
                    where[0].loc(where[1], where[2]) if where else ids[-1][0].loc(b, 'ID'), keep=True))
    return out


@skill
def listing_counts(c: Ctx):
    if not (_has(c.low, r'how many buildings') and _has(c.low, r'all three', r'every snapshot', r'all the files')):
        return []
    S = c.snaps
    counts = ', '.join(f'{len(s.rows)} in {s.year}' for s in S)
    last = S[-1]
    seen = set().union(*(set(s.by) for s in S[:-1]))
    extra = [n for n in last.by if n not in seen]
    withprev = [n for n in extra if last.prev and last.by[n][1][last.prev].strip()]
    out = [Fact(f'Buildings listed: {counts}; {len(c.common)} appear in all {len(S)} files (exact Building names).', last.src.sid,
                f'{last.name}, all {len(last.rows)} rows; {S[0].name}', must=[len(s.rows) for s in S] + [len(c.common)], keep=True)]
    txt = f'No: the {len(extra)} entries new in {last.year} are new to the listing, not shown to be new buildings; no construction date is recorded'
    if last.prev:
        txt += f', and {len(withprev)} of the {len(extra)} carry a Previous Rating, i.e. an earlier certificate'
    out.append(Fact(txt + '.', last.src.sid, f'{last.name}, {last.prev or last.bname}', must=[len(extra)] + ([len(withprev)] if last.prev else []), keep=True))
    if c.meta:
        d = next((r.get('description', '') for r in c.meta[1]['resources'] if re.search(r'regularly visited', r.get('description', ''), re.I)), '')
        m = re.search(r'for (all [^.]*?regularly visited by the public)', d, re.I)
        if m:
            out.append(Fact(f'The catalogue covers {m.group(1)}.', c.meta[0].sid, f'{c.meta[0].name}, resources[].description', keep=True))
    return out


@skill
def no_previous(c: Ctx):
    if not _has(c.low, r'no previous rating', r'previous rating value', r'blank previous'):
        return []
    ys = c.years() or [c.snaps[-1].year]
    s = c.year.get(ys[0])
    if not (s and s.prev):
        return []
    blank = [(k, r) for k, r in enumerate(s.rows, 2) if not r[s.prev].strip()]
    if not blank:
        return []
    names = [r[s.bname] for _, r in blank]
    earlier = [x for x in c.snaps if x.year < s.year]
    absent = [x.year for x in earlier if all(n not in x.by for n in names)]
    txt = (f'{" and ".join(names)} ' + ('is the only' if len(names) == 1 else 'are the') + f' {s.year} ' + ('entry' if len(names) == 1 else 'entries')
           + f' with an empty Previous Rating (row {blank[0][0]}' + (f', ID {blank[0][1][s.id]}' if s.id else '') + ').')
    ref = next((x for x in earlier if x.year in absent), None)
    return [Fact(txt, s.src.sid, s.loc(names[0], s.prev), keep=True),
            Fact('No: a blank cell records no reason, so it does not establish a first certificate or a new building' +
                 (f'; it is also absent from the {" and ".join(absent)} snapshot' + ('s' if len(absent) > 1 else '') + ', which does not prove either'
                  if absent else '') + '.', ref.src.sid if ref else s.src.sid, f'{ref.name}, {ref.bname} (all {len(ref.rows)} rows)' if ref else s.loc(names[0], s.prev),
                 keep=True)]


@skill
def valid_until(c: Ctx):
    m = re.search(r'\b(\d{5})\b', c.text)
    if not (m and _has(c.low, r'valid until')):
        return []
    g = c.guide[1] if c.guide else ''
    o = re.search(r'calendar date\s*=\s*(\d{4})-(\d{2})-(\d{2})\s*plus', g)
    if not o:
        return []
    n = int(m.group(1))
    day = datetime.date(int(o.group(1)), int(o.group(2)), int(o.group(3))) + datetime.timedelta(days=n)
    ys = c.years()
    s = c.year.get(ys[0]) if ys else None
    hits = [r for r in s.rows if s.valid and r[s.valid].strip() == m.group(1)] if s else []
    out = [Fact(f'{n} = {o.group(1)}-{o.group(2)}-{o.group(3)} plus {n} days = {day.isoformat()} ({day.day} {day:%B} {day.year}).', c.gsid(), c.gloc(),
                must=[n], keep=True)]
    if s:
        out.append(Fact(f'No: {s.year} labels the snapshot; the expiry is the separate Valid Until value' +
                        (f', {n} in all {len(hits)} rows of the {s.year} file' if len(hits) == len(s.rows) else '') + f', i.e. {day.isoformat()}.', s.src.sid,
                        f'{s.name}, {s.valid}', keep=True))
    return out


@skill
def co2_unit(c: Ctx):
    if not (_has(c.low, r'kgco2', r'co2 indicator') and _has(c.low, r'tonnes?', r'publish')):
        return []
    b = c.named()
    ys = c.years()
    s = c.year.get(ys[0]) if ys else c.snaps[-1]
    if not (b and s and s.co2 and b[0] in s.by):
        return []
    k, r = s.by[b[0]]
    g = c.guide[1] if c.guide else ''
    rule = bool(re.search(r'do not infer missing units', g, re.I))
    unit = re.search(r'/\s*(m²|m2|yr|year)', s.co2)
    if unit:
        return []
    return [Fact(f'No to both: {b[0]} shows {r[s.co2]} under "{s.co2}" in {s.year} (row {k}), but the column states no unit, basis (per m², per year) or '
                 'definition, so it is neither tonnes nor a rate to multiply by floor area.', s.src.sid, s.loc(b[0], s.co2), keep=True),
            Fact('Missing: the publisher\'s unit and definition' + ('; the conventions forbid inferring missing units or field definitions from a title'
                 if rule else '') + '.', c.gsid(), c.gloc() or s.loc('', s.co2), keep=True)]


# ================================================================= un bâtiment, deux instantanés
@skill
def rating_change(c: Ctx):
    if not (_has(c.low, r'ratings?') and _has(c.low, r'electricity intensity')):
        return []
    b, ys = c.named(), c.years()
    if not (b and len(ys) >= 2):
        return []
    s0, s1 = c.year[ys[0]], c.year[ys[-1]]
    if b[0] not in s0.by or b[0] not in s1.by:
        return []
    r0, r1 = s0.by[b[0]][1], s1.by[b[0]][1]
    e0, e1 = D(r0[s0.elec]), D(r1[s1.elec])
    dlt = ('+' if e1 >= e0 else '') + f2(e1 - e0)
    return [Fact(f'{b[0]}: current rating {r0[s0.cur]} in {s0.year} and {r1[s1.cur]} in {s1.year}; electricity intensity {r0[s0.elec]} to {r1[s1.elec]} '
                 f'kWh/m²/yr, {dlt} ({pc(e1, e0)}%).', s0.src.sid, s0.loc(b[0], s0.cur, s0.elec),
                 must=[r0[s0.elec], r1[s1.elec], q2(e1 - e0), q2((e1 - e0) / e0 * 100)], keep=True),
            Fact(f'No: a rating is a band; energy needs intensity × floor area (e.g. {s1.year} electricity {r1[s1.elec]} × {r1[s1.area]} m² = '
                 f'{f2(e1 * D(r1[s1.area]))} kWh).', s1.src.sid, s1.loc(b[0], s1.area), must=[q2(e1 * D(r1[s1.area]))], keep=True)]


@skill
def building_change(c: Ctx):
    if not (_has(c.low, r'retrofit', r'change at') and _has(c.low, r'proxy')):
        return []
    b, ys = c.named(), c.years()
    if not (b and len(ys) >= 2):
        return []
    s0, s1 = c.year[ys[0]], c.year[ys[-1]]
    if b[0] not in s0.by or b[0] not in s1.by:
        return []
    cols, label = _cols(c, s1)
    if not cols:
        return []
    r0, r1 = s0.by[b[0]][1], s1.by[b[0]][1]
    p0, p1 = s0.proxy(r0, cols), s1.proxy(r1, cols)
    ex = lambda s, r: f'{r[s.area]} × (' + ' + '.join(r[x] for x in cols) + ')' if len(cols) > 1 else f'{r[s.area]} × {r[cols[0]]}'
    return [Fact(f'{b[0]} {label} proxy: {s0.year} {ex(s0, r0)} = {f2(p0)} kWh.', s0.src.sid, s0.loc(b[0], s0.area, *cols), must=[q2(p0)], keep=True),
            Fact(f'{s1.year}: {ex(s1, r1)} = {f2(p1)} kWh; change {pc(p1, p0)}% (base {s0.year}).', s1.src.sid, s1.loc(b[0], s1.area, *cols),
                 must=[q2(p1), q2((p1 - p0) / p0 * 100)], keep=True),
            Fact('No: these are certificate intensities times floor area, not metered consumption, and the files record no works, weather or occupancy, so '
                 'the change does not demonstrate a retrofit saving.', c.gsid(), c.gloc() or s1.loc(b[0], s1.area), keep=True)]


@skill
def heat_compare(c: Ctx):
    b = c.named()
    if not (len(b) >= 2 and _has(c.low, r'proxy', r'annuali[sz]ed')):
        return []
    ys = c.years()
    s = c.year.get(ys[0]) if ys else c.snaps[-1]
    if not s or not all(n in s.by for n in b[:2]):
        return []
    cols, label = _cols(c, s)
    if not cols or len(cols) != 1:
        return []
    col = cols[0]
    vals = [(n, D(s.by[n][1][col]), D(s.by[n][1][s.area]), s.proxy(s.by[n][1], cols)) for n in b[:2]]
    big = max(vals, key=lambda v: v[3])
    top = max(s.rows, key=lambda r: D(r[col]))[s.bname]
    return [Fact('; '.join(f'{n}: {i} kWh/m²/yr × {a} m² = {f2(p)} kWh' for n, i, a, p in vals) + '.', s.src.sid,
                 '; '.join(s.loc(n, col) for n, *_ in vals), must=[q2(p) for *_, p in vals], keep=True),
            Fact(f'{big[0]} has the larger annualised {label} proxy' + (f', although {top} tops the {label}-intensity column' if top != big[0] else '') +
                 ': intensity ranks per m², the proxy also weighs floor area.', s.src.sid, s.loc(big[0], s.area), keep=True)]


# ================================================================= cohortes
@skill
def averages(c: Ctx):
    if not (_has(c.low, r'simple') and _has(c.low, r'weighted')):
        return []
    ys = c.years()
    if len(ys) < 2:
        return []
    common = _has(c.low, r'common', r'all three', r'present in all')
    res = []
    for y in ys[:2]:
        s = c.year[y]
        rows = [r for r in s.rows if not common or r[s.bname] in c.common]
        simple = sum(D(r[s.elec]) for r in rows) / len(rows)
        w = sum(D(r[s.area]) * D(r[s.elec]) for r in rows) / sum(D(r[s.area]) for r in rows)
        res.append((s, len(rows), simple, w))
    (s0, n0, a0, w0), (s1, n1, a1, w1) = res
    coh = f'common cohort ({n0} buildings in all {len(c.snaps)} files)' if common else 'every listed row'
    same = (a1 > a0) == (w1 > w0)
    word = lambda x: 'up' if x > 0 else 'down'
    rl = lambda s, n: f'{s.name}, {n} rows: {s.area}, {s.elec}'
    return [Fact(f'Electricity intensity, {coh}: {s0.year} simple mean {f2(a0)}, floor-area-weighted mean {f2(w0)} kWh/m²/yr.', s0.src.sid, rl(s0, n0),
                 must=[q2(a0), q2(w0)], keep=True),
            Fact(f'{s1.year}: simple {f2(a1)} ({pc(a1, a0)}%), weighted {f2(w1)} ({pc(w1, w0)}%).', s1.src.sid, rl(s1, n1), must=[q2(a1), q2(w1)], keep=True),
            Fact('Yes: both averages move the same way.' if same else f'No: the simple mean goes {word(a1 - a0)} but the weighted mean goes {word(w1 - w0)}: '
                 'the larger buildings became less intensive, so the cohort as a whole did not.' if a1 > a0 else f'No: the simple average goes {word(a1 - a0)} but the weighted one goes {word(w1 - w0)}.', c.gsid(),
                 c.gloc() or f'{s1.name}, {s1.area}', keep=True)]


@skill
def cohort_change(c: Ctx):
    if not (_has(c.low, r'every listed row', r'all listed rows', r'every row') and _has(c.low, r'all three', r'present in all', r'common')):
        return []
    ys = c.years()
    if len(ys) < 2:
        return []
    s0, s1 = c.year[ys[0]], c.year[ys[-1]]
    cols0, label = _cols(c, s0)
    cols1, _ = _cols(c, s1)
    if not cols0:
        return []
    t0, t1 = sum(s0.proxy(r, cols0) for r in s0.rows), sum(s1.proxy(r, cols1) for r in s1.rows)
    k0 = sum(s0.proxy(r, cols0) for r in s0.rows if r[s0.bname] in c.common)
    k1 = sum(s1.proxy(r, cols1) for r in s1.rows if r[s1.bname] in c.common)
    return [Fact(f'Annualised {label} proxy, every listed row: {f2(t0)} kWh ({len(s0.rows)} rows, {s0.year}) to {f2(t1)} kWh ({len(s1.rows)} rows, {s1.year}), '
                 f'{pc(t1, t0)}%.', s0.src.sid, f'{s0.name}, all {len(s0.rows)} rows; {s1.name}, all {len(s1.rows)} rows',
                 must=[q2(t0), q2(t1), q2((t1 - t0) / t0 * 100)], keep=True),
            Fact(f'Buildings in all {len(c.snaps)} files ({len(c.common)}): {f2(k0)} to {f2(k1)} kWh, {pc(k1, k0)}%.', s1.src.sid,
                 f'{s1.name}, {len(c.common)} common-cohort rows', must=[q2(k0), q2(k1), q2((k1 - k0) / k0 * 100)], keep=True),
            Fact(f'The all-rows rise comes from the {len(s1.rows) - len(c.common)} buildings added to the {s1.year} listing; like for like, the proxy '
                 + ('fell.' if k1 < k0 else 'rose.'), s1.src.sid, f'{s1.name}, {s1.bname}', keep=True) if (t1 > t0) != (k1 > k0) else
            Fact(f'Both measures move the same way; the {s1.year} listing adds {len(s1.rows) - len(c.common)} buildings outside the common cohort.', s1.src.sid,
                 f'{s1.name}, {s1.bname}', keep=True)]


@skill
def uniform_cut(c: Ctx):
    m = re.search(r'(\d+(?:\.\d+)?)%', c.text)
    if not (m and _has(c.low, r'\bcut\b', r'reduc') and _has(c.low, r'electricity')):
        return []
    ys = c.years()
    s = c.year.get(ys[0]) if ys else c.snaps[-1]
    if not s:
        return []
    f = D(m.group(1)) / 100
    best = max(s.rows, key=lambda r: s.proxy(r, [s.elec]))
    top = max(s.rows, key=lambda r: D(r[s.elec]))
    pb = s.proxy(best, [s.elec])
    out = [Fact(f'{best[s.bname]}: {f:.2f} × {best[s.area]} m² × {best[s.elec]} kWh/m²/yr = {f2(pb * f)} kWh a year, the largest {m.group(1)}% reduction in '
                f'{s.year} (annualised electricity proxy {f2(pb)} kWh).', s.src.sid, s.loc(best[s.bname], s.area, s.elec), must=[q2(pb * f), q2(pb)], keep=True)]
    if top is best:
        out.append(Fact(f'Yes: it is also the most electricity-intensive building ({top[s.elec]} kWh/m²/yr).', s.src.sid, s.loc(top[s.bname], s.elec), keep=True))
    else:
        out.append(Fact(f'No: it is not the highest-intensity building ({best[s.elec]} kWh/m²/yr); {top[s.bname]} is, at {top[s.elec]} kWh/m²/yr, but with '
                        f'{top[s.area]} m² its cut is {f2(s.proxy(top, [s.elec]) * f)} kWh.', s.src.sid, s.loc(top[s.bname], s.elec),
                        must=[top[s.elec], q2(s.proxy(top, [s.elec]) * f)], keep=True))
    return out


_ORDER = ['id_join', 'listing_counts', 'no_previous', 'valid_until', 'co2_unit', 'rating_change', 'building_change', 'averages', 'cohort_change',
          'uniform_cut', 'heat_compare']
SKILLS.sort(key=lambda fn: _ORDER.index(fn.__name__))


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError, TypeError, IndexError, StopIteration, AttributeError, InvalidOperation):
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
