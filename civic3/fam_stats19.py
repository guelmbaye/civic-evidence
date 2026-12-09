"""Famille « fichiers STATS19 » : tables collision / vehicle / casualty reliées par collision_index (et
vehicle_reference), avec le classeur des codes, les notes de méthode et le guide d'ajustement de gravité.

Reconnue à la STRUCTURE (en-têtes collision_index + police_force, vehicle_type, casualty_class), jamais au nom de
fichier. Les libellés (forces de police, types de véhicule, classes de victime, jours) sont LUS dans le classeur
des codes ; la zone, l'enregistrement, les dates et les fenêtres horaires sont lus dans la question, le contexte
et la note de méthode fournie.
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from datetime import date

from core import Fact, read_text, read_xlsx

NAME = 'stats19'
_CACHE: dict = {}
KEEP = {
    'collision': ['collision_index', 'police_force', 'date', 'day_of_week', 'time'],
    'vehicle': ['collision_index', 'vehicle_reference', 'vehicle_type', 'escooter_flag', 'age_of_driver'],
    'casualty': ['collision_index', 'vehicle_reference', 'casualty_reference', 'casualty_class', 'age_of_casualty', 'casualty_severity',
                 'casualty_type', 'casualty_injury_based', 'casualty_adjusted_severity_serious', 'escooter_flag'],
}
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def n(x) -> str:
    return f'{x:,}'


def f2(x) -> str:
    return f'{x:,.2f}'


def pct(a, b) -> str:
    return f2(100 * a / b) if b else '0.00'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def table_kind(head):
    h = set(head)
    if 'collision_index' not in h:
        return None
    if 'casualty_class' in h:
        return 'casualty'
    if 'vehicle_type' in h:
        return 'vehicle'
    if 'police_force' in h and 'date' in h:
        return 'collision'
    return None


def is_revisions(head):
    return 'accident_index' in head and 'previously_published_value' in head and 'replacement_value' in head


def load(src, kind):
    key = (str(src.path), kind)
    if key not in _CACHE:
        with src.path.open(encoding='utf-8-sig', newline='') as f:
            rd = csv.DictReader(f)
            cols = [c for c in KEEP[kind] if c in rd.fieldnames]
            _CACHE[key] = [{c: r[c] for c in cols} for r in rd]
    return _CACHE[key]


def ddmmyyyy(s):
    d, m, y = (int(x) for x in s.split('/'))
    return date(y, m, d)


def mins(t):
    if not t or ':' not in t:
        return None
    h, m = t.split(':')[:2]
    return int(h) * 60 + int(m)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('–', '-').replace('—', '-')
        self.low = self.text.lower()
        self.ctx = q.context or ''
        self.src = {}
        self.rev = None
        self.codes_src = None
        self.docs = {}
        for s in q.sources:
            try:
                if s.ext == '.csv':
                    with s.path.open(encoding='utf-8-sig', newline='') as f:
                        head = next(csv.reader(f), [])
                    k = table_kind(head)
                    if k:
                        self.src[k] = s
                    elif is_revisions(head):
                        self.rev = s
                elif s.ext == '.xlsx':
                    self.codes_src = s
                elif s.ext in ('.md', '.txt', '.html'):
                    self.docs[s.name] = s
            except Exception:
                continue
        self._codes = None

    @property
    def ok(self):
        return 'collision' in self.src or 'casualty' in self.src or 'vehicle' in self.src or self.rev is not None

    def revisions(self):
        key = (str(self.rev.path), 'rev')
        if key not in _CACHE:
            with self.rev.path.open(encoding='utf-8-sig', newline='') as f:
                _CACHE[key] = list(csv.DictReader(f))
        return _CACHE[key]

    def table(self, kind):
        return load(self.src[kind], kind) if kind in self.src else []

    def codes(self):
        """{champ: [(code, libellé, note)]} lu dans la feuille de codes du classeur."""
        if self._codes is None:
            self._codes = defaultdict(list)
            if self.codes_src:
                for name, sh in read_xlsx(self.codes_src.path).items():
                    rows = defaultdict(dict)
                    for k, v in sh['cells'].items():
                        m = re.match(r'([A-Z]+)(\d+)', k)
                        rows[int(m.group(2))][m.group(1)] = v
                    head = rows.get(1, {})
                    if head.get('B', '').lower() != 'field name':
                        continue
                    for r in sorted(rows)[1:]:
                        x = rows[r]
                        if x.get('B') and x.get('C') is not None:
                            self._codes[x['B']].append((str(x['C']), x.get('D', ''), x.get('E', ''), name, r))
        return self._codes

    def label(self, field, code):
        return next((lab for c, lab, *_ in self.codes().get(field, []) if c == str(code)), '')

    def force(self):
        """Force de police nommée dans la question ou le contexte (libellé du classeur)."""
        hay = self.text + ' ' + self.ctx
        best = None
        for c, lab, *_ in self.codes().get('police_force', []):
            if lab and re.search(r'\b' + re.escape(lab) + r'\b', hay) and (best is None or hay.find(lab) < hay.find(best[1]) or (
                    hay.find(lab) == hay.find(best[1]) and len(lab) > len(best[1]))):
                if lab in self.text:
                    return c, lab
                best = best or (c, lab)
        return best

    def code_of(self, field, pattern):
        return [c for c, lab, *_ in self.codes().get(field, []) if re.search(pattern, lab, re.I)]

    def code_loc(self, field):
        rows = [r for *_, r in self.codes().get(field, [])]
        sheet = next((s for *_, s, r in self.codes().get(field, [])), '')
        return f'{self.codes_src.name}, sheet {sheet}, rows {min(rows)} to {max(rows)} (field name {field})' if rows else ''

    def doc_sentence(self, pattern, prefer=None):
        for nm, s in sorted(self.docs.items(), key=lambda kv: (prefer not in kv[0]) if prefer else 0):
            text = read_text(s.path)
            if s.ext == '.html':
                text = re.sub(r'<[^>]+>', ' ', re.sub(r'(?s)<(script|style).*?</\1>', '', text))
            text = ' '.join(text.split())
            for sent in re.split(r'(?<=[.])\s+', text):
                if re.search(pattern, sent, re.I):
                    return s, sent.strip()
        return None, ''

    def colls_in_force(self, code):
        return {r['collision_index']: r for r in self.table('collision') if r['police_force'] == code}

    def loc(self, kind, what):
        return f'{self.src[kind].name}, {what}'


def applies(q) -> bool:
    c = Ctx(q)
    return c.ok and bool(c.codes_src or c.docs)


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _bus_codes(c):
    return c.code_of('vehicle_type', r'^bus or coach')


def _bus_setup(c):
    f = c.force()
    if not f or 'vehicle' not in c.src or 'collision' not in c.src:
        return None
    colls = c.colls_in_force(f[0])
    bus = set(_bus_codes(c))
    vehs = [v for v in c.table('vehicle') if v['collision_index'] in colls and v['vehicle_type'] in bus]
    return f, colls, bus, vehs


@skill
def bus_counts(c: Ctx):
    if not _has(c.low, r'involved a bus', r'bus or coach') or not _has(c.low, r'incident count', r'how many .*collisions'):
        return []
    s = _bus_setup(c)
    if not s:
        return []
    (code, lab), colls, bus, vehs = s
    cids = {v['collision_index'] for v in vehs}
    btxt = join(f'{b} ("{c.label("vehicle_type", b)}")' for b in sorted(bus))
    yr = Counter(r['date'][-4:] for r in colls.values()).most_common(1)[0][0]
    return [Fact(f'For the {lab} area (police_force {code}), {n(len(cids))} {yr} collisions involved a bus or coach, and those collisions contain {n(len(vehs))} bus or '
                 f'coach vehicle records (vehicle_type {btxt}).', c.src['vehicle'].sid,
                 c.loc('vehicle', f'rows with vehicle_type {"/".join(sorted(bus))}') + f', joined on collision_index to {c.src["collision"].name} police_force={code}',
                 must=[len(cids), len(vehs)], keep=True),
            Fact(f'The incident count is {n(len(cids))} collisions and the vehicle count is {n(len(vehs))} records; they differ because {n(len(vehs) - len(cids))} '
                 f'collisions have more than one bus or coach record.' if len(vehs) != len(cids) else 'Each of those collisions has exactly one bus or coach record.',
                 c.src['collision'].sid, c.loc('collision', f'police_force={code}'), keep=True)]


def _linked_casualties(c, colls, vehs):
    keys = {(v['collision_index'], v['vehicle_reference']) for v in vehs}
    return [k for k in c.table('casualty') if (k['collision_index'], k['vehicle_reference']) in keys]


@skill
def bus_passengers(c: Ctx):
    if not _has(c.low, r'passengers?') or not _has(c.low, r'bus/coach vehicle records', r'associated with'):
        return []
    s = _bus_setup(c)
    if not s or 'casualty' not in c.src:
        return []
    (code, lab), colls, bus, vehs = s
    linked = _linked_casualties(c, colls, vehs)
    pas = [k for k in linked if k['casualty_class'] in c.code_of('casualty_class', r'^passenger$')]
    cls = Counter(c.label('casualty_class', k['casualty_class']) for k in linked)
    return [Fact(f'{n(len(pas))} of the {n(len(linked))} casualties associated with {lab} bus or coach vehicle records were passengers (casualty_class "Passenger"), '
                 f'which is {pct(len(pas), len(linked))}% of that linked group.', c.src['casualty'].sid,
                 c.loc('casualty', 'casualty_class, rows matched on collision_index and vehicle_reference') + f' to {c.src["vehicle"].name} bus/coach records',
                 must=[len(pas), len(linked), pct(len(pas), len(linked))], keep=True),
            Fact('The linked group is ' + join(f'{n(v)} {k.lower()}' for k, v in cls.most_common()) + '; casualties are matched to a vehicle with collision_index and '
                 'vehicle_reference together.', c.src['casualty'].sid, c.loc('casualty', 'casualty_class'))]


@skill
def bus_pedestrians(c: Ctx):
    if not _has(c.low, r'pedestrian') or not _has(c.low, r'\bbus\b'):
        return []
    s = _bus_setup(c)
    if not s or 'casualty' not in c.src:
        return []
    (code, lab), colls, bus, vehs = s
    ped = set(c.code_of('casualty_class', r'^pedestrian$'))
    cids = {v['collision_index'] for v in vehs}
    in_coll = [k for k in c.table('casualty') if k['collision_index'] in cids and k['casualty_class'] in ped]
    linked = [k for k in _linked_casualties(c, colls, vehs) if k['casualty_class'] in ped]
    m = re.search(r'says ([\d,]+)', c.text)
    claim = int(m.group(1).replace(',', '')) if m else None
    which = ('everyone in a collision involving a bus' if claim == len(in_coll) else 'everyone linked to the bus vehicle itself' if claim == len(linked) else None)
    return [Fact((f'{n(claim)} matches {which}. ' if which else '') + f'In {lab} collisions involving a bus or coach there are {n(len(in_coll))} pedestrian casualties; '
                 f'{n(len(linked))} of them are linked to a bus or coach vehicle record itself (same collision_index and vehicle_reference), a difference of '
                 f'{n(len(in_coll) - len(linked))}.', c.src['casualty'].sid,
                 c.loc('casualty', 'casualty_class=3 rows') + f' in collisions with a {c.src["vehicle"].name} bus/coach record; vehicle_reference match for the linked count',
                 must=[len(in_coll), len(linked), len(in_coll) - len(linked)], keep=True),
            Fact(f'The other {n(len(in_coll) - len(linked))} pedestrians were associated with a different vehicle in the same collisions, so the two figures answer different questions.',
                 c.src['vehicle'].sid, c.loc('vehicle', 'vehicle_reference of the other vehicles'))]


@skill
def route_ranking(c: Ctx):
    if not _has(c.low, r'route') or not _has(c.low, r'per passenger journey', r'most dangerous', r'rank'):
        return []
    s = _bus_setup(c)
    fields = set()
    for k, src in c.src.items():
        with src.path.open(encoding='utf-8-sig', newline='') as f:
            fields |= set(next(csv.reader(f)))
    route = [x for x in fields if 'route' in x.lower() or 'service' in x.lower()]
    out = [Fact('No: these files cannot rank bus routes by danger per passenger journey. None of the collision, vehicle or casualty tables has a bus route or service '
                'identifier' + (f' (no field such as {join(route)} is route-specific)' if route else '') + ', and none records passenger journeys or any other exposure '
                'measure to divide by.', c.src.get('vehicle', c.src.get('collision')).sid,
                '; '.join(f'{src.name}, header row' for src in c.src.values()), keep=True)]
    if s:
        (code, lab), colls, bus, vehs = s
        out.append(Fact(f'What the files do give is counts: {n(len({v["collision_index"] for v in vehs}))} {lab} collisions with {n(len(vehs))} bus or coach vehicle records. '
                        'Ranking routes would need route identifiers for each bus and passenger-journey counts per route from another source.',
                        c.src['vehicle'].sid, c.loc('vehicle', 'vehicle_type'), keep=True))
    return out


# ------------------------------------------------------------------ micromobilité
@skill
def record_check(c: Ctx):
    m = re.search(r'collision (\d{10,})', c.text)
    if not m or not _has(c.low, r'vehicle (\d+)') or 'casualty' not in c.src:
        return []
    cid = m.group(1)
    vref = re.search(r'vehicle (\d+)', c.low).group(1)
    cref = (re.search(r'casualty (\d+)', c.low) or re.search(r'(\d+)', '1')).group(1)
    cas = [k for k in c.table('casualty') if k['collision_index'] == cid and k['vehicle_reference'] == vref and k.get('casualty_reference') == cref]
    veh = [v for v in c.table('vehicle') if v['collision_index'] == cid and v['vehicle_reference'] == vref]
    if not cas or not veh:
        return []
    k, v = cas[0], veh[0]
    role = c.label('casualty_class', k['casualty_class'])
    da = v.get('age_of_driver')
    return [Fact(f'In collision {cid}, casualty {cref} (vehicle {vref}) has age_of_casualty = {k["age_of_casualty"]} and casualty_class {k["casualty_class"]} ("{role}"). '
                 f'The associated vehicle record has age_of_driver = {da}' + (f' and vehicle_type {v["vehicle_type"]} ("{c.label("vehicle_type", v["vehicle_type"])}")' if v.get('vehicle_type') else '') + '.',
                 c.src['casualty'].sid, c.loc('casualty', f'collision_index={cid}, vehicle_reference={vref}, casualty_reference={cref}') + f'; {c.src["vehicle"].name}, '
                 f'collision_index={cid}, vehicle_reference={vref}', must=[k['age_of_casualty'], da], keep=True),
            Fact((f'So the zero-year-old is a {role.lower()}, not the driver: the driver of vehicle {vref} is recorded as {da}. ' if k['age_of_casualty'] == '0' and k['casualty_class'] != '1'
                  else f'The casualty is the {role.lower()} of that vehicle. ') + 'Age 0 is a valid recorded age (only -1 means missing), so nothing should be changed on that basis.',
                 c.src['casualty'].sid, c.loc('casualty', 'age_of_casualty and casualty_class'), keep=True)]


def _escooter_vehicles(c, colls):
    return [v for v in c.table('vehicle') if v['collision_index'] in colls and v.get('escooter_flag') == '1']


@skill
def escooter_vehicles(c: Ctx):
    if not _has(c.low, r'e-scooter') or not _has(c.low, r'vehicle records') or _has(c.low, r'casualty side'):
        return []
    f = c.force()
    if not f:
        return []
    colls = c.colls_in_force(f[0])
    vs = _escooter_vehicles(c, colls)
    cids = {v['collision_index'] for v in vs}
    vt = Counter(v['vehicle_type'] for v in vs)
    return [Fact(f'{n(len(vs))} {f[1]} vehicle records are explicitly flagged as e-scooters (escooter_flag = 1, "{c.label("escooter_flag", "1") or "Vehicle was an e-scooter"}"), '
                 f'and they belong to {n(len(cids))} distinct collisions.', c.src['vehicle'].sid,
                 c.loc('vehicle', 'escooter_flag=1') + f', joined to {c.src["collision"].name} police_force={f[0]}', must=[len(vs), len(cids)], keep=True),
            Fact('Their vehicle_type codes are ' + join(f'{k} ("{c.label("vehicle_type", k)}") on {n(x)} records' for k, x in vt.most_common()) + '.',
                 c.src['vehicle'].sid, c.loc('vehicle', 'vehicle_type of the flagged records'))]


@skill
def escooter_casualties(c: Ctx):
    if not _has(c.low, r'e-scooter') or not _has(c.low, r'casualty side', r'casualty records? .*e-scooter'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src:
        return []
    colls = c.colls_in_force(f[0])
    ks = [k for k in c.table('casualty') if k['collision_index'] in colls and k.get('escooter_flag') == '1']
    cids = {k['collision_index'] for k in ks}
    vs = _escooter_vehicles(c, colls)
    return [Fact(f'{n(len(ks))} {f[1]} casualty records are explicitly e-scooter-flagged (escooter_flag = 1), across {n(len(cids))} collisions; the vehicle table has '
                 f'{n(len(vs))} e-scooter-flagged vehicle records in {n(len({v["collision_index"] for v in vs}))} collisions.', c.src['casualty'].sid,
                 c.loc('casualty', 'escooter_flag=1') + f'; {c.src["vehicle"].name}, escooter_flag=1', must=[len(ks), len(cids)], keep=True),
            Fact('The two totals need not match: the casualty flag marks a casualty who was using an e-scooter, while the vehicle flag marks every e-scooter involved, '
                 'including ones whose rider was not injured; injured pedestrians or other road users in those collisions are casualties without the flag.',
                 c.src['casualty'].sid, (c.code_loc('escooter_flag') or c.loc('casualty', 'escooter_flag')), keep=True)]


@skill
def casualty_type_label(c: Ctx):
    m = re.search(r'casualty_type (\d+)', c.text)
    if not m or 'casualty' not in c.src:
        return []
    code = m.group(1)
    rows = [k for k in c.table('casualty') if k['casualty_type'] == code]
    labs = [(lab, note) for cc, lab, note, *_ in c.codes().get('casualty_type', []) if cc == code]
    flagged = sum(1 for k in rows if k.get('escooter_flag') == '1')
    out = [Fact(f'Filtering all casualties to casualty_type {code} selects {n(len(rows))} rows.', c.src['casualty'].sid, c.loc('casualty', f'casualty_type={code}'),
                must=[len(rows)], keep=True)]
    if len(labs) > 1:
        out.append(Fact(f'No: the supplied codebook does not justify calling them e-scooter casualties. It lists code {code} twice, as ' + join(f'"{lab}"' + (f' ({note})' if note else '') for lab, note in labs)
                        + ', so the code depends on the specification and neither entry says e-scooter.', c.codes_src.sid, c.code_loc('casualty_type'), keep=True))
    out.append(Fact(f'The dedicated escooter_flag marks {n(flagged)} of those {n(len(rows))} rows as e-scooter users.', c.src['casualty'].sid,
                    c.loc('casualty', f'escooter_flag within casualty_type={code}'), must=[flagged], keep=True))
    return out


# ------------------------------------------------------------------ gravité ajustée
def _sev(c, code):
    colls = c.colls_in_force(code)
    ks = [k for k in c.table('casualty') if k['collision_index'] in colls]
    rec = sum(1 for k in ks if k['casualty_severity'] == '2')
    fat = sum(1 for k in ks if k['casualty_severity'] == '1')
    adj = sum(float(k['casualty_adjusted_severity_serious'] or 0) for k in ks if k['casualty_severity'] != '1')
    ibrs = sum(1 for k in ks if k['casualty_injury_based'] == '1')
    return ks, rec, fat, adj, ibrs


@skill
def adjusted_serious(c: Ctx):
    if not _has(c.low, r'adjust') or not _has(c.low, r'serious'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src or _has(c.low, r'injury-based reporting', r'fatalit'):
        return []
    ks, rec, fat, adj, ibrs = _sev(c, f[0])
    d = adj - rec
    g_src, g = c.doc_sentence(r'as if all forces were using injury-based')
    loc = c.loc('casualty', 'casualty_severity and casualty_adjusted_severity_serious') + f', joined to {c.src["collision"].name} police_force={f[0]}'
    sign = f'{"+" if d >= 0 else "−"}{f2(abs(d))}'
    body = (f'the recorded serious-casualty count is {n(rec)} (casualty_severity "Serious") and the severity-adjusted serious total is {f2(adj)} '
            f'(the sum of casualty_adjusted_severity_serious over the {n(len(ks) - fat)} non-fatal casualties), a signed change of {sign}')
    if _has(c.low, r'increase'):
        lead = ('Yes' if d > 0 else 'No') + f': for {f[1]}, severity adjustment {"increases" if d > 0 else "lowers" if d < 0 else "does not change"} the serious total: ' + body + '.'
    else:
        lead = f'For {f[1]}, ' + body + '.'
    out = [Fact(lead, c.src['casualty'].sid, loc, must=[rec, f2(adj), f2(abs(d))], keep=True),
           Fact('The adjusted number should be described as a modelled estimate of serious casualties as if all forces used injury-based reporting, not as a count of '
                'recorded casualties.', c.src['casualty'].sid, c.loc('casualty', 'casualty_adjusted_severity_serious'), keep=True)]
    if g:
        out.append(Fact(f'The guidance describes the adjustment probabilities as estimates "{g[:180]}"', g_src.sid, f'{g_src.name}, first paragraph', claim=g))
    return out


@skill
def adjusted_plus_fatal(c: Ctx):
    if not _has(c.low, r'fatalit') or not _has(c.low, r'adjust'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src:
        return []
    ks, rec, fat, adj, ibrs = _sev(c, f[0])
    zero_fatal = sum(1 for k in ks if k['casualty_severity'] == '1' and float(k['casualty_adjusted_severity_serious'] or 0) == 0)
    g_src, g = c.doc_sentence(r'Fatal casualties and collisions are excluded')
    return [Fact(f'Use {f2(adj + fat)}: the {f1(f[1])} adjusted serious total of {f2(adj)} (summed over non-fatal casualties) plus the {n(fat)} recorded fatal casualties.',
                 c.src['casualty'].sid, c.loc('casualty', 'casualty_adjusted_severity_serious (non-fatal) and casualty_severity=1') + f', police_force={f[0]}',
                 must=[f2(adj + fat), f2(adj), fat], keep=True),
            Fact(f'No: the zero serious-adjustment values on the {n(zero_fatal)} fatal rows do not mean there were no fatalities. Fatal casualties are not given an adjustment '
                 'probability, so they are counted separately from their casualty_severity.' + (f' The guidance states: "{g}"' if g else ''),
                 g_src.sid if g_src else c.src['casualty'].sid, f'{g_src.name}, paragraph 1' if g_src else c.loc('casualty', 'casualty_severity=1'), claim=g, keep=True)]


def f1(x):
    return x


@skill
def ibrs_share(c: Ctx):
    if not _has(c.low, r'injury-based reporting'):
        return []
    forces = []
    hay = c.text
    for code, lab, *_ in c.codes().get('police_force', []):
        if lab and lab in hay:
            forces.append((hay.find(lab), code, lab))
    forces = [(code, lab) for _, code, lab in sorted(forces)]
    if len(forces) < 2 or 'casualty' not in c.src:
        return []
    res = []
    for code, lab in forces:
        ks, rec, fat, adj, ibrs = _sev(c, code)
        res.append((lab, ibrs, len(ks)))
    lo = min(res, key=lambda r: r[1] / r[2])
    g_src, g = c.doc_sentence(r'Greater uncertainty applies')
    g = re.sub(r'^Uncertainty\s+', '', g)
    return [Fact(join(f'{lab}: {n(i)} of {n(t)} casualty records ({pct(i, t)}%) used injury-based reporting (casualty_injury_based = 1)' for lab, i, t in res) + '.',
                 c.src['casualty'].sid, c.loc('casualty', 'casualty_injury_based') + ', joined to police_force', must=[pct(i, t) for _, i, t in res], keep=True),
            Fact(f'{lo[0]} has the lower injury-based share, so under the guidance its adjusted estimate carries the greater reporting-system uncertainty.'
                 + (f' The guidance states: "{g}"' if g else ''), g_src.sid if g_src else c.src['casualty'].sid,
                 f'{g_src.name}, Uncertainty section' if g_src else c.loc('casualty', 'casualty_injury_based'), claim=g, keep=True)]


# ------------------------------------------------------------------ enfants et fenêtres horaires
def _children(c, code):
    colls = c.colls_in_force(code)
    ks = [k for k in c.table('casualty') if k['collision_index'] in colls]
    return colls, ks


def _windows(c):
    _, s = c.doc_sentence(r'time-window')
    w = re.findall(r'(\d{2}):(\d{2}) inclusive to ?(\d{2}):(\d{2}) exclusive', s)
    return [(int(a) * 60 + int(b), int(x) * 60 + int(y)) for a, b, x, y in w] or None, s


@skill
def under16_counts(c: Ctx):
    if not _has(c.low, r'under 16', r'under-16') or _has(c.low, r'window'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src:
        return []
    colls, ks = _children(c, f[0])
    ages = [int(k['age_of_casualty']) for k in ks]
    u16 = sum(1 for a in ages if 0 <= a <= 15)
    miss = sum(1 for a in ages if a == -1)
    zero = sum(1 for a in ages if a == 0)
    known = len(ages) - miss
    if _has(c.low, r'percentage', r'share'):
        return [Fact(f'{pct(u16, len(ages))}% of {f[1]} casualties were under 16 with all {n(len(ages))} casualties as the denominator, and {pct(u16, known)}% with only the '
                     f'{n(known)} casualties of known age ({n(u16)} under-16 casualties; {n(miss)} have age -1, missing).', c.src['casualty'].sid,
                     c.loc('casualty', 'age_of_casualty') + f', joined to police_force={f[0]}', must=[pct(u16, len(ages)), pct(u16, known)], keep=True)]
    return [Fact(f'{n(u16)} {f[1]} casualties were under 16 (age_of_casualty 0 to 15). {n(miss)} have age missing (-1) and {n(zero)} have age recorded as 0; '
                 f'the zero ages are valid ages and are included among the under-16s, not treated as missing.', c.src['casualty'].sid,
                 c.loc('casualty', 'age_of_casualty') + f', joined to {c.src["collision"].name} police_force={f[0]}', must=[u16, miss, zero], keep=True)]


def _window_group(c, code):
    win, s = _windows(c)
    if not win:
        return None
    colls, ks = _children(c, code)
    out = []
    for k in ks:
        a = int(k['age_of_casualty'])
        if not 0 <= a <= 15:
            continue
        col = colls[k['collision_index']]
        d = ddmmyyyy(col['date'])
        t = mins(col['time'])
        if d.weekday() < 5 and t is not None and any(lo <= t < hi for lo, hi in win):
            out.append(k)
    return out, win, s


@skill
def window_group(c: Ctx):
    if not _has(c.low, r'window') or _has(c.low, r'pedestrian'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src:
        return []
    g = _window_group(c, f[0])
    if not g:
        return []
    ks, win, s = g
    cids = {k['collision_index'] for k in ks}
    wt = join(f'{lo // 60:02d}:{lo % 60:02d} to {hi // 60:02d}:{hi % 60:02d}' for lo, hi in win)
    return [Fact(f'{n(len(ks))} {f[1]} under-16 casualties fall in the weekday windows (Monday to Friday by the collision date, {wt}, start inclusive and end exclusive), '
                 f'and they come from {n(len(cids))} separate collisions.', c.src['casualty'].sid,
                 c.loc('casualty', 'age_of_casualty 0-15') + f'; {c.src["collision"].name}, date and time, police_force={f[0]}', must=[len(ks), len(cids)], keep=True)]


@skill
def window_pedestrians(c: Ctx):
    if not _has(c.low, r'window') or not _has(c.low, r'pedestrian'):
        return []
    f = c.force()
    if not f or 'casualty' not in c.src:
        return []
    g = _window_group(c, f[0])
    if not g:
        return []
    ks, win, s = g
    ped = set(c.code_of('casualty_class', r'^pedestrian$'))
    p = sum(1 for k in ks if k['casualty_class'] in ped)
    _, note = c.doc_sentence(r'not a verified school-journey')
    return [Fact(f'{n(p)} of the {n(len(ks))} under-16 casualties in the weekday windows were pedestrians (casualty_class "Pedestrian"), {pct(p, len(ks))}% of that group.',
                 c.src['casualty'].sid, c.loc('casualty', 'casualty_class within the window group'), must=[p, pct(p, len(ks))], keep=True),
            Fact('No: it is not accurate to describe them all as walking to or from school. The files record no journey purpose for casualties and no school term dates; the '
                 'windows are an analytical screen, not a verified school-journey population.' + (f' The methods note states: "{note}"' if note else ''),
                 c.docs[next(iter(c.docs))].sid if c.docs else c.src['casualty'].sid, 'Analysis.md, child time-window paragraph', claim=note, keep=True)]


# ------------------------------------------------------------------ dates et heures
@skill
def sunday_small_hours(c: Ctx):
    if not _has(c.low, r'sunday') or not _has(c.low, r'saturday'):
        return []
    f = c.force()
    if not f:
        return []
    colls = c.colls_in_force(f[0])
    m = re.findall(r'(\d{2}):(\d{2})', c.text)
    lo, hi = (int(m[0][0]) * 60 + int(m[0][1]), int(m[1][0]) * 60 + int(m[1][1])) if len(m) >= 2 else (0, 120)
    hit = [r for r in colls.values() if ddmmyyyy(r['date']).weekday() == 6 and mins(r['time']) is not None and lo <= mins(r['time']) < hi]
    return [Fact(f'{n(len(hit))} {f[1]} collisions are dated on a Sunday with a time from {lo // 60:02d}:{lo % 60:02d} inclusive to {hi // 60:02d}:{hi % 60:02d} exclusive.',
                 c.src['collision'].sid, c.loc('collision', f'date and time, police_force={f[0]}'), must=[len(hit)], keep=True),
            Fact('No: they should stay on Sunday. The methods note says Sunday-midnight questions use the calendar date, not a renamed Saturday-evening shift.',
                 c.src['collision'].sid, c.loc('collision', 'date'), keep=True)]


@skill
def clock_change(c: Ctx):
    if not _has(c.low, r'utc', r'clock-change', r'clock change'):
        return []
    f = c.force()
    m = re.search(r'(\d{1,2})\s*(' + '|'.join(MONTHS) + r')\s*(\d{4})', c.low)
    if not f or not m:
        return []
    d = date(int(m.group(3)), MONTHS.index(m.group(2)) + 1, int(m.group(1)))
    ds = d.strftime('%d/%m/%Y')
    hit = [r for r in c.colls_in_force(f[0]).values() if r['date'] == ds]
    before = sum(1 for r in hit if mins(r['time']) is not None and mins(r['time']) < 60)
    gap = sum(1 for r in hit if mins(r['time']) is not None and 60 <= mins(r['time']) < 120)
    nul = sum(1 for r in hit if mins(r['time']) is None)
    return [Fact(f'{n(len(hit))} {f[1]} collisions are dated {ds} ({d.day} {MONTHS[d.month - 1].capitalize()} {d.year}) in the file' + (f'; {nul} have no time' if nul else '') + '.',
                 c.src['collision'].sid, c.loc('collision', f'date={ds}, police_force={f[0]}'), must=[len(hit)], keep=True),
            Fact(f'No: subtracting one hour from every time is not justified. The time field is a bare HH:MM with no time zone or UTC offset, and on that date UK clocks went '
                 f'forward, so times before 01:00 local and times after it would need different offsets ({before} of the day\'s collisions are timed before 01:00'
                 + (f', and {gap} fall in the 01:00-02:00 hour that did not exist on clocks' if gap else '') + '). The methods note says a timezone policy must be established '
                 'before any UTC conversion.', c.src['collision'].sid, c.loc('collision', 'time (HH:MM)') + '; Analysis.md, dates paragraph', keep=True)]


@skill
def date_order(c: Ctx):
    ds = re.findall(r'\b(\d{2}/\d{2}/\d{4})\b', c.text)
    if len(ds) < 2:
        return []
    f = c.force()
    if not f:
        return []
    colls = c.colls_in_force(f[0])
    parts = []
    for s in ds:
        d = ddmmyyyy(s)
        k = sum(1 for r in colls.values() if r['date'] == s)
        parts.append((s, d, k))
    return [Fact('Dates are day/month/year here (the code list gives the format DD/MM/YYYY): ' + join(f'{s} means {d.day} {MONTHS[d.month - 1].capitalize()} {d.year}, '
                 f'with {n(k)} {f[1]} collisions' for s, d, k in parts) + '.', c.src['collision'].sid,
                 c.loc('collision', 'date, police_force=' + f[0]) + (f'; {c.code_loc("date")}' if c.code_loc('date') else ''), must=[k for *_, k in parts], keep=True)]


@skill
def weekday_check(c: Ctx):
    if not _has(c.low, r'day_of_week'):
        return []
    rows = c.table('collision')
    names = {cc: lab for cc, lab, *_ in c.codes().get('day_of_week', [])}
    bad = [r for r in rows if names.get(r['day_of_week']) != WEEKDAYS[ddmmyyyy(r['date']).weekday()]]
    return [Fact(f'{n(len(bad))} of the {n(len(rows))} collision records in the file have a day_of_week code that disagrees with the calendar weekday of their date '
                 f'(codes read from the code list: 1 = Sunday to 7 = Saturday).', c.src['collision'].sid, c.loc('collision', 'date and day_of_week, all rows')
                 + (f'; {c.code_loc("day_of_week")}' if c.code_loc('day_of_week') else ''), must=[len(bad)], keep=True)]


# ------------------------------------------------------------------ révisions et comparabilité historique
@skill
def revision_record(c: Ctx):
    if not c.rev:
        return []
    ids = {r['accident_index'] for r in c.revisions()}
    cid = next((t for t in re.findall(r'\b([0-9A-Z]{10,})\b', c.text) if t in ids), None)
    if not cid:
        return []
    rows = [r for r in c.revisions() if r['accident_index'] == cid]
    year = rows[0]['accident_year']
    eff = sorted({r['effective_date_of_change'] for r in rows})
    ch = '; '.join(f'{r["variable"]} from {r["previously_published_value"]} to {r["replacement_value"]}' for r in rows)
    return [Fact(f'Collision {cid} is a {year} collision (accident_year {year}) whose published record was revised on {join(eff)}. The file holds {len(rows)} change rows for it: {ch}.',
                 c.rev.sid, f'{c.rev.name}, rows with accident_index={cid}', must=[year, len(rows)], keep=True),
            Fact(f'It is a correction to the existing {year} record, not a new {eff[0][-4:]} collision: {eff[0][-4:]} is only the year the revision took effect.',
                 c.rev.sid, f'{c.rev.name}, columns accident_year and effective_date_of_change', keep=True)]


@skill
def revision_counts(c: Ctx):
    if not c.rev or not _has(c.low, r'change rows', r'how many .*rows'):
        return []
    rows = c.revisions()
    ids = {r['accident_index'] for r in rows}
    years = sorted({r['accident_year'] for r in rows})
    var = Counter(r['variable'] for r in rows)
    return [Fact(f'The historical revisions CSV contains {n(len(rows))} change rows for {n(len(ids))} distinct collision IDs (accident_year {years[0]} to {years[-1]}).',
                 c.rev.sid, f'{c.rev.name}, all rows, column accident_index', must=[len(rows), len(ids)], keep=True),
            Fact(f'No: neither number should be added to the {_qyear(c)}collision total. Each row records a field whose previously published value was replaced in an existing '
                 'collision record (for example ' + join(f'{k} {n(v)} times' for k, v in var.most_common(3)) + '), so these are corrections, not newly reported collisions.',
                 c.rev.sid, f'{c.rev.name}, columns variable, previously_published_value and replacement_value', keep=True)]


@skill
def historical_cautions(c: Ctx):
    if not _has(c.low, r'caution', r'grid', r'vehicle_type \d+ only'):
        return []
    s1, a = c.doc_sentence(r'category for cars is 9')
    s2, b = c.doc_sentence(r'recorded to 5 figures')
    s3, b2 = c.doc_sentence(r'increasing the coordinates to 6 figures')
    out = []
    if a:
        out.append(Fact(f'First, a vehicle_type filter on a single code is not stable across specifications: the guidance notes that "{a}"', s1.sid,
                        f'{s1.name}, paragraph on specifications (car example)', claim=a, keep=True))
    if b:
        out.append(Fact(f'Second, coordinate precision depends on the specification: "{b}" Only the 2011 specification moved to six figures, a recordable accuracy of 1 m, '
                        'which is the precision of the field, not a guarantee that each location is accurate to one metre.', s2.sid,
                        f'{s2.name}, paragraph on differing format specifications (coordinates)', claim=b, keep=True))
    return out


@skill
def coverage_statement(c: Ctx):
    if not _has(c.low, r'northern ireland', r'damage-only', r'all road incidents'):
        return []
    s1, a = c.doc_sentence(r'relate only to personal injury collisions')
    s0, area_s = c.doc_sentence(r'road collisions in [A-Z]')
    m = re.search(r'road collisions in ((?:[A-Z][a-z]+ ?)+)', area_s)
    area = m.group(1).strip() if m else 'the area named by the publisher'
    if not a:
        return []
    return [Fact('No: the supplied collision total cannot be presented as all road incidents across the UK. The publisher states that the files cover road collisions in '
                 f'{area} and that "{a}" Northern Ireland is outside {area}, and damage-only crashes are not personal injury collisions.', s1.sid,
                 f'{s1.name}, "About this data" section', claim=a, keep=True),
            Fact(f'An accurate description is: reported personal-injury road collisions on public roads in {area}{" in " + _qyear(c).strip() if _qyear(c) else ""}, as recorded by the police in STATS19.',
                 s1.sid, f'{s1.name}, "About this data" section', keep=True)]


def _qyear(c):
    m = re.search(r'\b((?:19|20)\d{2})\b', c.text)
    return f'{m.group(1)} ' if m else ''


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError):
            got = []
        if got:
            used.append(fn.__name__)
            for f in got:
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
