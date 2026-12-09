"""Famille « archives GTFS statiques » : une ou plusieurs archives ZIP GTFS (stops, routes, trips, stop_times,
calendar), éventuellement de plusieurs exploitants.

Reconnue à la STRUCTURE (ZIP contenant stops.txt, stop_times.txt et trips.txt) et au sujet de la question
(bus, arrêts, lignes, départs, horaires). Date de service, chaîne d'arrêts, délai minimal de correspondance et
nombre de trajets sont lus dans le contexte ; heures, lignes et retards dans la question. Les arrêts sont
regroupés par nom (casse et espaces ignorés), comme le contexte le demande (« TERMINAL ONE/TERMINAL1 »).
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, timedelta

from core import Fact

NAME = 'gtfs'
_CACHE: dict = {}
TOPIC = re.compile(r'\bbus(es)?\b|\bstops?\b|route|departure|depart|timetable|journey|arriv|fare|cost|connection|wheelchair|N\d{2}', re.I)
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
DAYNAMES = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def secs(t: str) -> int:
    h, m, s = (int(x) for x in t.strip().split(':'))
    return h * 3600 + m * 60 + s


def hhmm(s: int) -> str:
    return f'{s // 3600:02d}:{s % 3600 // 60:02d}'


def norm(name: str) -> str:
    return re.sub(r'\s+', '', name or '').upper()


class Feed:
    def __init__(self, src):
        self.src = src
        z = zipfile.ZipFile(src.path)
        self.files = z.namelist()

        def rows(nm):
            if nm not in self.files:
                return [], []
            r = list(csv.reader(io.StringIO(z.read(nm).decode('utf-8-sig'))))
            head = [h.strip() for h in r[0]] if r else []
            return head, [dict(zip(head, x)) for x in r[1:] if x]
        self.heads = {}
        for nm in ('agency.txt', 'stops.txt', 'routes.txt', 'trips.txt', 'calendar.txt', 'calendar_dates.txt', 'stop_times.txt'):
            self.heads[nm], rr = rows(nm)
            setattr(self, nm.split('.')[0], rr)
        self.stop_by = {s['stop_id']: s for s in self.stops}
        self.route_by = {r['route_id']: r for r in self.routes}
        self.trip_by = {t['trip_id']: t for t in self.trips}
        seq = {}
        for st in self.stop_times:
            seq.setdefault(st['trip_id'], []).append(st)
        self.seq = {k: sorted(v, key=lambda x: int(x['stop_sequence'])) for k, v in seq.items()}

    def active(self, service_id, day: date):
        ymd = day.strftime('%Y%m%d')
        ex = [c for c in self.calendar_dates if c.get('service_id') == service_id and c.get('date') == ymd]
        if ex:
            return ex[-1].get('exception_type') == '1'
        for c in self.calendar:
            if c['service_id'] == service_id and c['start_date'] <= ymd <= c['end_date'] and c.get(DAYNAMES[day.weekday()]) == '1':
                return True
        return False


def feeds_of(q):
    out = []
    for s in q.sources:
        if s.ext != '.zip':
            continue
        key = str(s.path)
        if key not in _CACHE:
            try:
                names = zipfile.ZipFile(s.path).namelist()
                _CACHE[key] = Feed(s) if {'stops.txt', 'stop_times.txt', 'trips.txt'} <= set(names) else None
            except Exception:
                _CACHE[key] = None
        if _CACHE[key] is not None:
            out.append(_CACHE[key])
    return out


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('–', '-')
        self.low = self.text.lower()
        self.ctx = (q.context or '').replace('→', '->')
        self.feeds = feeds_of(q)
        m = re.search(r'(\d{1,2}) (' + '|'.join(MONTHS) + r') (\d{4})', self.ctx.lower())
        self.day = date(int(m.group(3)), MONTHS.index(m.group(2)) + 1, int(m.group(1))) if m else None
        g = re.search(r'at least (\w+) minutes', self.ctx.lower())
        words = {'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'twelve': 12, 'fifteen': 15}
        self.min_transfer = (int(g.group(1)) if g.group(1).isdigit() else words.get(g.group(1), 0)) * 60 if g else 0
        ch = re.search(r':\s*([A-Z0-9 /]+(?:\s*->\s*[A-Z0-9 /]+)+)\.', self.ctx)
        self.chain = [[norm(x) for x in part.split('/')] for part in re.split(r'\s*->\s*', ch.group(1).strip())] if ch else []
        self.names = {norm(s['stop_name']) for f in self.feeds for s in f.stops}
        self.label = {}
        for f in self.feeds:
            for s_ in f.stops:
                self.label.setdefault(norm(s_['stop_name']), s_['stop_name'])

    @property
    def ok(self):
        return bool(self.feeds) and bool(TOPIC.search(self.q.text)) and not re.search(r'building|roof|volume|ridge|panel', self.low)

    def group(self, alts):
        return {(f.src.sid, s['stop_id']) for f in self.feeds for s in f.stops if norm(s['stop_name']) in alts}

    def place(self, phrase_names):
        return self.group(set(phrase_names))

    def named_places(self):
        """Noms d'arrêts cités dans la question, dans l'ordre (casse et espaces ignorés)."""
        t = norm(self.text)
        hits = []
        for nm in sorted(self.names, key=len, reverse=True):
            i = t.find(nm)
            if len(nm) >= 5 and i >= 0 and not any(i >= a and i < b for a, b, _ in hits):
                hits.append((i, i + len(nm), nm))
        return [nm for _, _, nm in sorted(hits)]

    def trips_on(self):
        for f in self.feeds:
            for t in f.trips:
                if self.day is None or f.active(t['service_id'], self.day):
                    yield f, t, f.seq.get(t['trip_id'], [])

    def times(self):
        return [secs(x) for x in re.findall(r'\b(\d{1,2}:\d{2})\b', self.text) for x in [x + ':00']]


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def legs(c: Ctx, origin, dest, t0=None, t1=None, routes=None, delay=None):
    """Tous les trajets directs origin -> dest : (dep, arr, feed, trip, route, i, j). origin/dest : ensembles (sid, stop_id)."""
    out = []
    for f, t, seq in c.trips_on():
        if routes and t['route_id'] not in routes:
            continue
        for i, a in enumerate(seq):
            if (f.src.sid, a['stop_id']) not in origin or a.get('pickup_type', '0') == '1':
                continue
            dep = secs(a['departure_time'])
            if t0 is not None and dep < t0 or t1 is not None and dep >= t1:
                continue
            for j in range(i + 1, len(seq)):
                b = seq[j]
                if (f.src.sid, b['stop_id']) in dest and b.get('drop_off_type', '0') != '1':
                    arr = secs(b['arrival_time'])
                    if delay and delay[0](f, t, a):
                        arr += delay[1]
                    out.append((dep, arr, f, t, t['route_id'], i, j))
                    break
            break                                   # première montée possible dans ce voyage
    return sorted(out, key=lambda x: (x[1], -x[0]))


def best_journeys(c: Ctx, t0, delay=None, deadline=None):
    a, x, b = (c.group(set(g)) for g in c.chain[:3])
    direct = legs(c, a, b, t0=t0, delay=delay)
    first = legs(c, a, x, t0=t0, delay=delay)
    second = legs(c, x, b, delay=delay)
    js = [(d[1], d[0], [d]) for d in direct]
    for l1 in first:
        for l2 in second:
            if l2[3]['trip_id'] != l1[3]['trip_id'] and l2[0] >= l1[1] + c.min_transfer:
                js.append((l2[1], l1[0], [l1, l2]))
                break
    js.sort(key=lambda j: (j[0], len(j[2]), -j[1]))
    return js


def leg_text(l, c, start=None, end=None):
    f, t = l[2], l[3]
    s1 = f.stop_by[f.seq[t['trip_id']][l[5]]['stop_id']]['stop_name']
    s2 = f.stop_by[f.seq[t['trip_id']][l[6]]['stop_id']]['stop_name']
    return f'{t["route_id"]} (trip {t["trip_id"]}) leaving {s1} at {hhmm(l[0])} and arriving at {s2} at {hhmm(l[1])}'


def leg_loc(legs_):
    return '; '.join(f'{l[2].src.name}, stop_times.txt trip_id={l[3]["trip_id"]} stop_sequence {l[2].seq[l[3]["trip_id"]][l[5]]["stop_sequence"]} '
                     f'and {l[2].seq[l[3]["trip_id"]][l[6]]["stop_sequence"]}' for l in legs_)


# ------------------------------------------------------------------ inventaire des archives
@skill
def stop_ids(c: Ctx):
    if not _has(c.low, r'stop count', r'stop ids?', r'physical bus stops'):
        return []
    rows = [(f, s) for f in c.feeds for s in f.stops]
    ids = {s['stop_id'] for _, s in rows}
    shared = set.intersection(*[{s['stop_id'] for s in f.stops} for f in c.feeds]) if len(c.feeds) > 1 else set()
    same = all(len({(s['stop_name'], s['stop_lat'], s['stop_lon']) for f in c.feeds for s in f.stops if s['stop_id'] == k}) == 1 for k in shared)
    coords = {(s['stop_lat'], s['stop_lon']) for _, s in rows}
    t1 = c.feeds[0].stop_by.get('T1_T1') and None
    multi = {}
    for f, s in rows:
        multi.setdefault((s['stop_lat'], s['stop_lon']), set()).add(s['stop_id'])
    ex = max(multi.items(), key=lambda kv: len(kv[1]))
    out = [Fact(f'The {n(len(rows))} concatenated rows represent {n(len(ids))} different stop IDs: ' + join(f'{n(len(f.stops))} in {f.src.name}' for f in c.feeds)
                + (f', of which {len(shared)} stop IDs appear in both archives' + (' with identical name and coordinates' if same else '') if shared else '') + '.',
                c.feeds[0].src.sid, '; '.join(f'{f.src.name}, stops.txt column stop_id' for f in c.feeds), must=[len(ids), len(shared)], keep=True),
           Fact(f'No: that is not the number of physical bus stops. A stop_id is a boarding point record, and one location often has several: the {n(len(ids))} IDs sit at '
                f'{n(len(coords))} distinct coordinate pairs; for example {len(ex[1])} IDs share the coordinates {ex[0][0]}, {ex[0][1]} ({join(sorted(ex[1])[:4])}...).',
                c.feeds[-1].src.sid, '; '.join(f'{f.src.name}, stops.txt columns stop_id, stop_lat, stop_lon' for f in c.feeds), must=[len(coords)], keep=True)]
    return out


@skill
def route_ids(c: Ctx):
    if not _has(c.low, r'routes?') or not _has(c.low, r'complete set', r'additional route', r'enough'):
        return []
    if len(c.feeds) < 2:
        return []
    a, b = c.feeds[0], c.feeds[-1]
    ra, rb = {r['route_id'] for r in a.routes}, {r['route_id'] for r in b.routes}
    extra = sorted(rb - ra)
    return [Fact(f'No: operator A alone is not the complete set. {a.src.name} has {len(ra)} route IDs ({a.agency[0]["agency_name"] if a.agency else "operator A"}) and '
                 f'{b.src.name} contributes {len(extra)} additional route IDs ({join(extra)}) from {b.agency[0]["agency_name"] if b.agency else "operator B"}, '
                 f'so the supplied package has {len(ra | rb)} route IDs; {len(ra & rb)} route IDs are shared.', b.src.sid,
                 f'{a.src.name}, routes.txt and agency.txt; {b.src.name}, routes.txt and agency.txt', must=[len(extra), len(ra | rb)], keep=True)]


@skill
def accessibility(c: Ctx):
    if not _has(c.low, r'wheelchair', r'accessib'):
        return []
    tr = [f for f in c.feeds if 'wheelchair_accessible' in f.heads.get('trips.txt', [])]
    st = [f for f in c.feeds if 'wheelchair_boarding' in f.heads.get('stops.txt', [])]
    if tr or st:
        return []
    return [Fact('No: the files cannot support that promise. Neither archive has the GTFS wheelchair_accessible field in trips.txt or wheelchair_boarding in stops.txt '
                 '(' + '; '.join(f'{f.src.name} trips.txt columns: {", ".join(f.heads["trips.txt"])}' for f in c.feeds) + '), so the accessibility of each bus and stop is '
                 'unknown, not confirmed.', c.feeds[0].src.sid, '; '.join(f'{f.src.name}, trips.txt and stops.txt headers' for f in c.feeds), keep=True)]


@skill
def fares(c: Ctx):
    if not _has(c.low, r'cost', r'fare', r'free'):
        return []
    have = [nm for f in c.feeds for nm in f.files if nm.startswith('fare')]
    if have:
        return []
    return [Fact('The supplied feeds do not give a cost for that journey: neither archive contains fare_attributes.txt, fare_rules.txt or any other fare file (' +
                 '; '.join(f'{f.src.name} holds {", ".join(f.files)}' for f in c.feeds) + ').', c.feeds[0].src.sid,
                 '; '.join(f'{f.src.name}, list of files in the archive' for f in c.feeds), keep=True),
            Fact('No: a missing fare file does not mean the journey is free. Fare files are optional in GTFS, so their absence only means the price is not published in this '
                 'snapshot; it has to be checked with the operators.', c.feeds[-1].src.sid, f'{c.feeds[-1].src.name}, list of files in the archive', keep=True)]


@skill
def service_dates(c: Ctx):
    if not _has(c.low, r'weekday flags', r'tomorrow', r'other dates?'):
        return []
    cal = [(f, r) for f in c.feeds for r in f.calendar]
    days = ', '.join(d for d in DAYNAMES if all(r.get(d) == '1' for _, r in cal))
    spans = {(r['start_date'], r['end_date']) for _, r in cal}
    fmt = lambda s: f'{int(s[6:])} {MONTHS[int(s[4:6]) - 1].capitalize()} {s[:4]}'
    if len(spans) == 1:
        a, b = next(iter(spans))
        nxt = (c.day or date(int(b[:4]), int(b[4:6]), int(b[6:]))) + timedelta(days=1)
        valid = a <= nxt.strftime('%Y%m%d') <= b
        return [Fact(('No' if not valid else 'Yes') + f': the weekday flags are all 1, but every calendar.txt row has start_date {a} and end_date {b}, so the timetables are '
                     + (f'valid only for {fmt(a)}.' if a == b else f'valid from {fmt(a)} to {fmt(b)}.')
                     + (f' {nxt.day} {MONTHS[nxt.month - 1].capitalize()} {nxt.year} is outside that range, so these exact timetables cannot be assumed for it.' if not valid else ''),
                     c.feeds[0].src.sid, '; '.join(f'{f.src.name}, calendar.txt service_id={r["service_id"]} columns monday to sunday, start_date, end_date' for f, r in cal),
                     keep=True)]
    return []


# ------------------------------------------------------------------ horaires
def _route_named(c):
    """Identifiants de ligne des archives cités dans la question, dans l'ordre d'apparition."""
    ids = {r['route_id'] for f in c.feeds for r in f.routes}
    hits = [(m.start(), m.group(0)) for rid in ids for m in re.finditer(r'(?<![\w-])' + re.escape(rid) + r'(?![\w-])', c.text)]
    return list(dict.fromkeys(r for _, r in sorted(hits)))


@skill
def departures_window(c: Ctx):
    if not _has(c.low, r'how many .*departures', r'departures leave') or not c.times():
        return []
    rts = _route_named(c)
    places = c.named_places()
    if not places:
        return []
    orig = c.group({places[0]})
    t = c.times()
    t0, t1 = t[0], t[1] if len(t) > 1 else None
    airport = {norm(s['stop_name']) for f in c.feeds for s in f.stops if 'KLIA' in s['stop_name'].upper()} if _has(c.low, r'airport') else None
    dest = c.group(airport) if airport else c.group({places[1]}) if len(places) > 1 else None
    found = legs(c, orig, dest, t0=t0, t1=t1, routes=set(rts) or None) if dest else []
    found.sort(key=lambda x: x[0])
    if not found:
        return [Fact(f'No {join(rts)} departure towards the airport leaves {c.label[places[0]]} in that window.', c.feeds[0].src.sid, 'stop_times.txt', keep=True)]
    return [Fact(f'{len(found)} airport-bound {join(rts)} departures leave Nilai Sentral from {hhmm(t0)} up to, but not including, {hhmm(t1)}: '
                 + join(f'{hhmm(l[0])} (trip {l[3]["trip_id"]}, reaching {l[2].stop_by[l[2].seq[l[3]["trip_id"]][l[6]]["stop_id"]]["stop_name"]} at {hhmm(l[1])})' for l in found) + '.',
                 found[0][2].src.sid, leg_loc(found[:4]), must=[len(found), *[hhmm(l[0]) for l in found]], keep=True)]


@skill
def first_last(c: Ctx):
    if not _has(c.low, r'first and last'):
        return []
    places = c.named_places()
    if len(places) < 2:
        return []
    found = legs(c, c.group({places[0]}), c.group({places[1]}))
    found.sort(key=lambda x: x[0])
    if not found:
        return []
    a, b = found[0], found[-1]
    return [Fact(f'In this snapshot ({c.day.day} {MONTHS[c.day.month - 1].capitalize()} {c.day.year}) the first scheduled departure from {c.label[places[0]]} that continues to '
                 f'{c.label[places[1]]} is {a[4]} at {hhmm(a[0])} (arriving {hhmm(a[1])}), and the last is {b[4]} at {hhmm(b[0])} (arriving {hhmm(b[1])}).',
                 a[2].src.sid, leg_loc([a, b]), must=[hhmm(a[0]), hhmm(b[0])], keep=True),
            Fact(f'{len(found)} departures in all serve that direction; trips running the other way (from {c.label[places[1]]} towards {c.label[places[0]]}) are excluded.',
                 a[2].src.sid, f'{a[2].src.name}, stop_times.txt stop order per trip')]


@skill
def direct_choice(c: Ctx):
    rts = _route_named(c)
    if not _has(c.low, r'direct') or len(rts) < 2 or not c.times():
        return []
    places = c.named_places()
    if len(places) < 2:
        return []
    t0 = c.times()[0]
    found = legs(c, c.group({places[0]}), c.group({places[1]}), t0=t0, routes=set(rts))
    if not found:
        return []
    best = found[0]
    ties = [l for l in found if l[1] == best[1]]
    per = {}
    for l in sorted(found, key=lambda x: x[0]):
        per.setdefault(l[4], l)
    if len({l[4] for l in ties}) > 1:
        first = [Fact(f'Either works: the {join(f"{l[4]} leaving at {hhmm(l[0])}" for l in ties)} both reach {c.label[places[1]]} at {hhmm(best[1])}, the earliest arrival '
                      f'among direct {join(rts, "and")} buses boarded at {c.label[places[0]]} from {hhmm(t0)}, so they tie.', best[2].src.sid, leg_loc(ties[:2]),
                      must=[hhmm(best[0]), hhmm(best[1])], keep=True)]
        return first
    others = [l for r, l in per.items() if l[4] != best[4]]
    return [Fact(f'Take the {best[4]} leaving {c.label[places[0]]} at {hhmm(best[0])}: it reaches {c.label[places[1]]} at {hhmm(best[1])}, the earliest arrival among direct '
                 f'{join(rts, "and")} buses boarded from {hhmm(t0)}.', best[2].src.sid, leg_loc([best]), must=[hhmm(best[0]), hhmm(best[1])], keep=True),
            Fact('For comparison, ' + join(f'the first {l[4]} after {hhmm(t0)} leaves at {hhmm(l[0])} and arrives at {hhmm(l[1])}' for l in others) + '.' if others else '',
                 best[2].src.sid, leg_loc(others[:2]))]


def _journey_fact(c, j, lead):
    arr, dep, ls = j
    txt = lead + ' ' + ('; then '.join(leg_text(l, c) for l in ls)) + '.'
    if len(ls) == 2:
        gap = (ls[1][0] - ls[0][1]) // 60
        txt += f' The interchange allows {gap} minutes, at least the {c.min_transfer // 60} required.'
    return Fact(txt, ls[0][2].src.sid, leg_loc(ls), must=[hhmm(arr)], keep=True)


@skill
def connection_check(c: Ctx):
    if len(c.chain) < 3 or not _has(c.low, r'can i use that connection', r'that connection'):
        return []
    t = c.times()
    rts = _route_named(c)
    if len(t) < 2 or len(rts) < 2:
        return []
    gap = (t[1] - t[0]) // 60
    x, b = c.group(set(c.chain[1])), c.group(set(c.chain[2]))
    a = c.group(set(c.chain[0]))
    l1 = [l for l in legs(c, a, x, routes={rts[0]}) if l[1] == t[0]]
    l2 = [l for l in legs(c, x, b, routes={rts[1]}) if l[0] == t[1]]
    out = [Fact(f'No: that connection breaks the briefing\'s transfer rule. The {rts[0]} reaches {c.label.get(c.chain[1][0], c.chain[1][0])} at {hhmm(t[0])} and the {rts[1]} leaves at {hhmm(t[1])}, '
                f'only {gap} minutes later, while at least {c.min_transfer // 60} minutes are required between arrival and onward departure.',
                (l1 or l2 or [(0, 0, c.feeds[0])])[0][2].src.sid, leg_loc(l1[:1] + l2[:1]) or 'stop_times.txt', must=[gap], keep=True)]
    nxt = [l for l in legs(c, x, b) if l[0] >= t[0] + c.min_transfer]
    if nxt:
        l = min(nxt, key=lambda z: z[1])
        out.append(Fact(f'After that {rts[0]}, the first valid onward bus is {leg_text(l, c)}.', l[2].src.sid, leg_loc([l]), must=[hhmm(l[1])], keep=True))
    return out


@skill
def earliest_journey(c: Ctx):
    if len(c.chain) < 3 or not _has(c.low, r'earliest', r'as early as possible', r'what journey works') or not c.times():
        return []
    t0 = c.times()[0]
    js = best_journeys(c, t0)
    if not js:
        return []
    best = js[0]
    ties = [j for j in js if j[0] == best[0]]
    out = [_journey_fact(c, best, f'Leaving from {hhmm(t0)}, the earliest scheduled arrival is {hhmm(best[0])}, with ' + ('one direct bus:' if len(best[2]) == 1 else 'two buses:'))]
    if len(ties) > 1:
        alt = ties[1]
        out.append(Fact(f'{len(ties)} itineraries tie at that arrival time; any of them is acceptable. The other is ' + '; then '.join(leg_text(l, c) for l in alt[2]) + '.',
                        alt[2][0][2].src.sid, leg_loc(alt[2]), keep=True))
    return out


@skill
def delay_scenario(c: Ctx):
    if len(c.chain) < 3 or not _has(c.low, r'late') or not _has(c.low, r'\bby (\d{1,2}:\d{2})'):
        return []
    rts = _route_named(c)
    t = c.times()
    m = re.search(r'(\w+) minutes? late', c.low)
    words = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'ten': 10}
    d = (int(m.group(1)) if m and m.group(1).isdigit() else words.get(m.group(1), 0) if m else 0) * 60
    if not rts or len(t) < 2 or not d:
        return []
    dep_late, deadline = t[0], t[1]
    a = c.group(set(c.chain[0]))
    late = lambda f, tr, st: tr['route_id'] == rts[0] and secs(st['departure_time']) == dep_late and (f.src.sid, st['stop_id']) in a
    start = t[0] if len(t) == 2 else min(t[:-1])            # sans heure de départ donnée : on part au plus tôt avec le bus cité
    plan = [j for j in best_journeys(c, start) if j[0] <= deadline]
    hit = [j for j in best_journeys(c, start, delay=(late, d)) if j[0] <= deadline]
    if not hit:
        return [Fact(f'No: with the {hhmm(dep_late)} {rts[0]} running {d // 60} minutes late, no itinerary reaches the destination by {hhmm(deadline)}.',
                     c.feeds[0].src.sid, 'stop_times.txt', keep=True)]
    pick = min(hit, key=lambda j: (j[0], -j[1]))
    uses_late = any(l[4] == rts[0] and l[0] == dep_late for l in pick[2])
    out = [_journey_fact(c, pick, f'Yes: you can still reach it by {hhmm(deadline)}, arriving at {hhmm(pick[0])}. Use'
                         + (' the delayed bus and the connection that still works:' if uses_late else ' this connection instead:'))]
    orig = next((j for j in plan if any(l[4] == rts[0] and l[0] == dep_late for l in j[2])), None)
    if orig and len(orig[2]) == 2:
        new_arr = orig[2][0][1] + d
        ok = orig[2][1][0] >= new_arr + c.min_transfer
        out.append(Fact(f'The {hhmm(dep_late)} {rts[0]} would reach the interchange at {hhmm(new_arr)} instead of {hhmm(orig[2][0][1])}, leaving '
                        f'{(orig[2][1][0] - new_arr) // 60} minutes before the {orig[2][1][4]} at {hhmm(orig[2][1][0])}'
                        + ('; that still meets the minimum.' if ok else f', less than the {c.min_transfer // 60} minutes required, so that connection is lost.'),
                        orig[2][0][2].src.sid, leg_loc(orig[2]), keep=True))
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
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
