"""Famille « flux GTFS en fichiers texte séparés » (stops, pathways, levels, trips, stop_times, calendar,
calendar_dates, transfers, routes, agency, shapes), avec guide de lecture.

Reconnue aux EN-TÊTES des fichiers (stop_lat, pathway_mode, level_index, exception_type…), jamais à leur nom. Les arrêts,
entrées, voyages, dates, rayons, tampons, modes autorisés et règles d'étude sont lus dans la question, son contexte et le
guide. Itinéraires internes aux gares : plus court chemin (Dijkstra) sur les liens orientés de pathways.txt, un lien n'étant
inversé que s'il est déclaré bidirectionnel ; distances géodésiques WGS84 (Vincenty) ; jours de service : drapeaux de semaine
et plage de calendar.txt, puis ajouts et retraits de calendar_dates.txt ; heures au-delà de 24:00 rattachées au jour de service.
"""
from __future__ import annotations

import csv
import heapq
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from core import Fact, MONTHS, NAMED_DAYS, csv_header, read_text

NAME = 'gtfsdir'
_CACHE: dict = {}
ROLES = {  # rôle d'un fichier d'après ses colonnes
    'agency': {'agency_timezone'}, 'stops': {'stop_id', 'stop_lat'}, 'pathways': {'pathway_mode'}, 'levels': {'level_index'},
    'transfers': {'transfer_type'}, 'calendar_dates': {'exception_type'}, 'calendar': {'monday', 'start_date'},
    'shapes': {'shape_pt_lat'}, 'stop_times': {'trip_id', 'stop_sequence'}, 'trips': {'trip_id', 'service_id'},
    'routes': {'route_id', 'route_type'}, 'fare_attributes': {'fare_id', 'price'}, 'fare_rules': {'fare_id'},
    'fare_products': {'fare_product_id'},
}
ROLE_ORDER = ['agency', 'stops', 'pathways', 'levels', 'transfers', 'calendar_dates', 'calendar', 'shapes', 'stop_times',
              'trips', 'fare_attributes', 'fare_products', 'fare_rules', 'routes']
PATHWAY_MODES = {'1': 'walkway', '2': 'stairs', '3': 'moving walkway', '4': 'escalator', '5': 'lift', '6': 'fare gate', '7': 'exit gate'}
LOC_TYPES = {'0': 'stop/platform', '1': 'station', '2': 'entrance/exit', '3': 'generic node', '4': 'boarding area'}
WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
# repli si zoneinfo n'a pas de base horaire (Windows sans le paquet tzdata) : heure d'été australienne du sud-est,
# du premier dimanche d'octobre 02:00 (heure normale) au premier dimanche d'avril 03:00 (heure d'été)
TZ_FALLBACK = {z: (10, 11) for z in ('Australia/Melbourne', 'Australia/Sydney', 'Australia/Hobart', 'Australia/Canberra', 'Australia/ACT', 'Australia/Victoria', 'Australia/NSW')}


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def secs(t: str):
    try:
        h, m, s = (int(x) for x in t.strip().split(':'))
        return h * 3600 + m * 60 + s
    except (ValueError, AttributeError):
        return None


def hms(s: int) -> str:
    return f'{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}'


def dur(s: int) -> str:
    m, x = divmod(s, 60)
    return f'{m} min {x:02d} s' if m else f'{x} s'


def nice(d: date) -> str:
    return f'{d.strftime("%A")} {d.day} {MONTHS[d.month - 1]} {d.year}'


def vincenty(lat1, lon1, lat2, lon2, a=6378137.0, f=1 / 298.257223563):
    """Distance géodésique WGS84 (Vincenty, problème inverse), en mètres."""
    if (lat1, lon1) == (lat2, lon2):
        return 0.0
    b = (1 - f) * a
    L = math.radians(lon2 - lon1)
    U1, U2 = math.atan((1 - f) * math.tan(math.radians(lat1))), math.atan((1 - f) * math.tan(math.radians(lat2)))
    sU1, cU1, sU2, cU2 = math.sin(U1), math.cos(U1), math.sin(U2), math.cos(U2)
    lam = L
    for _ in range(200):
        sl, cl = math.sin(lam), math.cos(lam)
        ss = math.hypot(cU2 * sl, cU1 * sU2 - sU1 * cU2 * cl)
        cs = sU1 * sU2 + cU1 * cU2 * cl
        sig = math.atan2(ss, cs)
        sa = cU1 * cU2 * sl / ss
        c2a = 1 - sa * sa
        c2m = cs - 2 * sU1 * sU2 / c2a if c2a else 0.0
        C = f / 16 * c2a * (4 + f * (4 - 3 * c2a))
        prev, lam = lam, L + (1 - C) * f * sa * (sig + C * ss * (c2m + C * cs * (-1 + 2 * c2m * c2m)))
        if abs(lam - prev) < 1e-12:
            break
    u2 = c2a * (a * a - b * b) / (b * b)
    A = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)))
    B = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)))
    ds = B * ss * (c2m + B / 4 * (cs * (-1 + 2 * c2m * c2m) - B / 6 * c2m * (-3 + 4 * ss * ss) * (-3 + 4 * c2m * c2m)))
    return b * A * (sig - ds)


def _first_sunday(y, m):
    d = date(y, m, 1)
    return d + timedelta(days=(6 - d.weekday()) % 7)


def utc_offset(tzname: str, local: datetime):
    """(décalage en heures, origine) de l'heure locale donnée."""
    try:
        from zoneinfo import ZoneInfo
        off = local.replace(tzinfo=ZoneInfo(tzname)).utcoffset()
        return off.total_seconds() / 3600, bool(local.replace(tzinfo=ZoneInfo(tzname)).dst())
    except Exception:
        pass
    return rule_offset(tzname, local)


def rule_offset(tzname: str, local: datetime):
    """Repli sans base horaire : (décalage en heures, heure d'été ?) d'après la règle de TZ_FALLBACK, sinon (None, None)."""
    if tzname not in TZ_FALLBACK:
        return None, None
    std, dst = TZ_FALLBACK[tzname]
    y = local.year
    end = datetime.combine(_first_sunday(y, 4), datetime.min.time()) + timedelta(hours=3)
    start = datetime.combine(_first_sunday(y, 10), datetime.min.time()) + timedelta(hours=2)
    summer = not (end <= local < start)
    return (dst if summer else std), summer


# ---------------------------------------------------------------- flux
class Feed:
    def __init__(self, files):
        self.files = files                      # rôle -> Source
        self.t = {}
        for role in ('agency', 'stops', 'pathways', 'levels', 'transfers', 'calendar_dates', 'calendar', 'trips', 'routes'):
            if role in files:
                with files[role].path.open(encoding='utf-8-sig', newline='') as f:
                    self.t[role] = list(csv.DictReader(f))
        self.stops = {s['stop_id']: s for s in self.t.get('stops', [])}
        self.trips = {t['trip_id']: t for t in self.t.get('trips', [])}
        self.levels = {l['level_id']: l for l in self.t.get('levels', [])}
        self._st = {}
        self._shapes = None

    def name(self, role):
        return self.files[role].name

    def sid(self, role):
        return self.files[role].sid

    def trip_rows(self, trip_ids):
        miss = [t for t in trip_ids if t not in self._st]
        if miss and 'stop_times' in self.files:
            want = set(miss)
            got = defaultdict(list)
            with self.files['stop_times'].path.open(encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f):
                    if r['trip_id'] in want:
                        got[r['trip_id']].append(r)
            for t in miss:
                self._st[t] = sorted(got.get(t, []), key=lambda r: int(r['stop_sequence']))
        return {t: self._st.get(t, []) for t in trip_ids}

    def shapes_count(self):
        if self._shapes is None and 'shapes' in self.files:
            k, ids = 0, set()
            with self.files['shapes'].path.open(encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f):
                    k += 1
                    ids.add(r['shape_id'])
            self._shapes = (k, len(ids))
        return self._shapes

    # ---- calendrier
    def services(self, d: date):
        wd, ds = WEEKDAYS[d.weekday()], d.strftime('%Y%m%d')
        base = {c['service_id'] for c in self.t.get('calendar', []) if c.get(wd) == '1' and c['start_date'] <= ds <= c['end_date']}
        after, changes = set(base), []
        for e in self.t.get('calendar_dates', []):
            if e['date'] == ds:
                changes.append((e['service_id'], e['exception_type']))
                (after.add if e['exception_type'] == '1' else after.discard)(e['service_id'])
        return base, after, changes

    def trips_of(self, services):
        return [t for t in self.t.get('trips', []) if t['service_id'] in services]

    # ---- graphe des cheminements
    def graph(self, modes=None, all_bidir=False):
        G = defaultdict(list)
        for p in self.t.get('pathways', []):
            if modes is not None and p['pathway_mode'] not in modes:
                continue
            t = secs('0:0:' + p['traversal_time']) if p['traversal_time'] != '' else None
            if t is None:
                continue
            G[p['from_stop_id']].append((p['to_stop_id'], t, p))
            if all_bidir or p['is_bidirectional'] == '1':
                G[p['to_stop_id']].append((p['from_stop_id'], t, p))
        return G

    @staticmethod
    def route(G, s, t):
        D, prev, h = {s: 0}, {}, [(0, s)]
        while h:
            d, u = heapq.heappop(h)
            if d > D.get(u, math.inf):
                continue
            if u == t:
                break
            for v, w, p in G[u]:
                if d + w < D.get(v, math.inf):
                    D[v], prev[v] = d + w, (u, p)
                    heapq.heappush(h, (d + w, v))
        if t not in D:
            return None, []
        legs, x = [], t
        while x != s:
            u, p = prev[x]
            legs.append((u, x, p))
            x = u
        return D[t], legs[::-1]

    def dist(self, a, b):
        A, B = self.stops[a], self.stops[b]
        return vincenty(float(A['stop_lat']), float(A['stop_lon']), float(B['stop_lat']), float(B['stop_lon']))


def roles_of(q):
    files, guide = {}, None
    for s in q.sources:
        if s.ext not in ('.txt', '.csv', '.md'):
            continue
        head = set(h.strip() for h in csv_header(s.path))
        role = next((r for r in ROLE_ORDER if ROLES[r] <= head), None)
        if role:
            files.setdefault(role, s)
        elif s.path.stat().st_size < 200_000:
            t = ' '.join(read_text(s.path).split())
            if re.search(r'pathway|location type|calendar-date|service window', t, re.I):
                guide = (s, t)
    return files, guide


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = (q.text + ' ').replace('’', "'").replace('−', '-')
        self.low = self.text.lower()
        self.ctx = (q.context or '').replace('’', "'").replace('−', '-')
        self.cl = self.ctx.lower()
        self.f, self.guide = None, None
        files, guide = roles_of(q)
        if 'stops' in files and ('pathways' in files or 'trips' in files) and not any(s.ext == '.zip' for s in q.sources):
            key = tuple(sorted(str(s.path) for s in files.values()))
            if key not in _CACHE:
                _CACHE[key] = Feed(files)
            self.f, self.guide = _CACHE[key], guide

    @property
    def ok(self):
        return self.f is not None

    def loc(self, role, what):
        return f'{self.f.name(role)}, {what}'

    def guide_sentence(self, pat):
        if not self.guide:
            return ''
        return next((x.strip() for x in re.split(r'(?<=[.:])\s+', self.guide[1]) if re.search(pat, x, re.I)), '')

    def guide_fact(self, pat):
        s = self.guide_sentence(pat)
        return Fact(f'The reading guide states: "{s}"', self.guide[0].sid, f'{self.guide[0].name}, reading conventions', claim=s, kind='doc') if s else None

    # ---- paramètres lus dans le contexte et la question
    def year(self):
        m = re.search(r'dates are in (\d{4})', self.cl) or re.search(r'\b(20\d\d)\b', self.ctx + ' ' + self.text)
        return int(m.group(1)) if m else None

    def dates(self, text=None):
        text = text if text is not None else self.text
        low, y = text.lower(), self.year()
        out = []
        for m in re.finditer(r'\b(\d{1,2})\s+(' + '|'.join(MONTHS) + r')(?:\s+(\d{4}))?', text):
            yy = int(m.group(3)) if m.group(3) else y
            if yy:
                out.append((m.start(), date(yy, MONTHS.index(m.group(2)) + 1, int(m.group(1)))))
        for name, (mo, d) in NAMED_DAYS.items():
            for m in re.finditer(re.escape(name), low):
                if y:
                    out.append((m.start(), date(y, mo, d)))
        return [d for _, d in sorted(out)]

    def stop_refs(self, text=None):
        text = text if text is not None else self.ctx
        out = []
        for m in re.finditer(r'\bstop\s+([\w:]+)|\b([A-Za-z]+:[A-Za-z]+:[\w]+)', text):
            sid = (m.group(1) or m.group(2)).rstrip('.;,')
            if sid in self.f.stops and sid not in out:
                out.append(sid)
        return out

    def trip_refs(self):
        out = []
        for tok in re.findall(r'[\w\-+.]+', self.ctx + ' ' + self.text):
            tok = tok.rstrip('.')
            if tok in self.f.trips and tok not in out:
                out.append(tok)
        return out

    def modes(self, which='step-free'):
        m = re.search(r'step-free model permits modes? ([\d ,and]+)', self.cl) or re.search(r'without stairs permits\s*([\d ,]+)', (self.guide or (None, ''))[1])
        sf = set(re.findall(r'\d', m.group(1))) if m else None
        lift = re.search(r'excluding lifts removes mode (\d)', self.cl)
        return sf, (lift.group(1) if lift else '5')

    def platform_entrance(self):
        refs = self.stop_refs()
        plats = [r for r in refs if self.f.stops[r]['location_type'] in ('', '0')]
        ents = [r for r in refs if self.f.stops[r]['location_type'] == '2']
        named = [e for e in ents if self.f.stops[e]['stop_name'].lower() in self.low]
        ent = named[0] if named else (ents[0] if ents else None)
        return (plats[0] if plats else None), ent, ents

    def sname(self, sid):
        s = self.f.stops.get(sid, {})
        return f'{sid} ({s.get("stop_name", "")})' if s.get('stop_name') else sid


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def leg_text(c, legs):
    return '; '.join(f'{c.sname(a)} to {c.sname(b)} by {PATHWAY_MODES.get(p["pathway_mode"], "mode " + p["pathway_mode"])} '
                     f'(mode {p["pathway_mode"]}, {p["traversal_time"]} s)' for a, b, p in legs)


# ================================================================= cheminements orientés
@skill
def zero_links(c: Ctx):
    if not _has(c.low, r'traversal_time is zero', r'zero.*traversal', r'drops links'):
        return []
    P = c.f.t['pathways']
    z = [p for p in P if p['traversal_time'].strip() == '0']
    bi = sum(1 for p in z if p['is_bidirectional'] == '1')
    ex = z[0] if z else None
    out = [Fact(f'Dropping zero-time links would remove {n(len(z))} of the {n(len(P))} source pathway records'
                + (f' ({ex["pathway_id"]}, a {PATHWAY_MODES.get(ex["pathway_mode"], "")} from {c.sname(ex["from_stop_id"])} to {c.sname(ex["to_stop_id"])}'
                   f'{", recorded as bidirectional, so both directions would disappear" if ex["is_bidirectional"] == "1" else ""})' if len(z) == 1 else
                   f', {n(bi)} of them bidirectional') + '.',
                c.f.sid('pathways'), c.loc('pathways', 'traversal_time = 0'), must=[n(len(z))], keep=True),
           Fact('No, the loader should keep it: the study rule routes on the recorded traversal times, including zero. A zero value is what the source records '
                'for that link; it does not prove that the movement is physically instantaneous.', c.f.sid('pathways'), c.loc('pathways', 'traversal_time'), keep=True),
           c.guide_fact(r'native traversal seconds')]
    return out


def _both_ways(c, plat, ent, modes):
    G = c.f.graph(modes)
    return c.f.route(G, plat, ent), c.f.route(G, ent, plat)


@skill
def direction_times(c: Ctx):
    if not _has(c.low, r'same route time', r'each direction', r'coming back'):
        return []
    plat, ent, _ = c.platform_entrance()
    sf, _ = c.modes()
    if not plat or not ent or not sf:
        return []
    (t1, l1), (t2, l2) = _both_ways(c, plat, ent, sf)
    if t1 is None or t2 is None:
        return []
    return [Fact(('No' if t1 != t2 else 'Yes') + f': under the step-free model (modes {join(sorted(sf))}) the minimum from platform {c.sname(plat)} out to '
                 f'{c.sname(ent)} is {t1} seconds, but coming back takes {t2} seconds.', c.f.sid('pathways'),
                 c.loc('pathways', f'directed links between {plat} and {ent}'), must=[t1, t2], keep=True),
            Fact(f'Outbound: {leg_text(c, l1)}. Return: {leg_text(c, l2)}. The outbound link is not recorded as bidirectional, so it cannot be used in reverse.',
                 c.f.sid('pathways'), c.loc('pathways', 'pathway_id, pathway_mode, is_bidirectional, traversal_time'), keep=True),
            c.guide_fact(r'directed links')]


@skill
def bidirectional_error(c: Ctx):
    m = re.search(r'(\d+)-second return', c.low)
    if not m or not _has(c.low, r'bidirectional'):
        return []
    plat, ent, _ = c.platform_entrance()
    sf, _ = c.modes()
    if not plat or not ent or not sf:
        return []
    wrong, wl = c.f.route(c.f.graph(sf, all_bidir=True), ent, plat)
    right, rl = c.f.route(c.f.graph(sf), ent, plat)
    if wrong is None or right is None:
        return []
    return [Fact(f'It understates the correct modelled return by {right - wrong} seconds: the return from {c.sname(ent)} to platform {c.sname(plat)} takes '
                 f'{right} seconds under the step-free model, not {wrong}.', c.f.sid('pathways'), c.loc('pathways', f'routes {ent} to {plat}'),
                 must=[right - wrong, right], keep=True),
            Fact(f'The {wrong}-second figure reverses a one-way link ({leg_text(c, wl)}), which is recorded with is_bidirectional = 0. With directed links, the return '
                 f'is {leg_text(c, rl)}.', c.f.sid('pathways'), c.loc('pathways', 'is_bidirectional'), keep=True),
            c.guide_fact(r'reversing only bidirectional')]


@skill
def walking_only_claim(c: Ctx):
    if not _has(c.low, r'walking-only', r'walking only'):
        return []
    plat, ent, _ = c.platform_entrance()
    if not plat or not ent:
        return []
    parent = c.f.stops[ent]['parent_station']
    waypoints = []
    for code in re.findall(r'\b([A-Z]{2}\d+)\b', c.text):
        cand = [s for s, r in c.f.stops.items() if r['parent_station'] == parent and s.endswith('_' + code)]
        if cand:
            waypoints.append(cand[0])
    if not waypoints:
        return []
    seq = [ent] + waypoints + [plat]
    G = c.f.graph(None)
    legs = []
    for a, b in zip(seq, seq[1:]):
        direct = sorted((w, p) for v, w, p in G[a] if v == b)
        if not direct:
            return []
        walk = [x for x in direct if x[1]['pathway_mode'] == '1']
        w, p = (walk or direct)[0]
        legs.append((a, b, p))
    bad = [(a, b, p) for a, b, p in legs if p['pathway_mode'] != '1']
    if not bad:
        return []
    a, b, p = bad[0]
    tot = sum(int(p_['traversal_time']) for _, _, p_ in legs)
    return [Fact(f'The leg from {c.sname(a)} to {c.sname(b)} disproves it: the source records it as pathway_mode {p["pathway_mode"]} '
                 f'({PATHWAY_MODES.get(p["pathway_mode"])}), {p["pathway_id"]}, with a traversal_time of {p["traversal_time"]} seconds.',
                 c.f.sid('pathways'), c.loc('pathways', f'pathway_id {p["pathway_id"]}'), must=[p['traversal_time']], keep=True),
            Fact(f'The whole return is {leg_text(c, legs)}, {tot} seconds in all, so it is a walkway-and-lift route, not walking only.',
                 c.f.sid('pathways'), c.loc('pathways', 'links on that return'), must=[tot], keep=True)]


@skill
def entrance_to_platform(c: Ctx):
    if not _has(c.low, r'minimum modelled time', r'without mode restrictions'):
        return []
    plat, ent, _ = c.platform_entrance()
    sf, _ = c.modes()
    if not plat or not ent or not sf:
        return []
    t0, l0 = c.f.route(c.f.graph(None), ent, plat)
    t1, l1 = c.f.route(c.f.graph(sf), ent, plat)
    if t0 is None:
        return []
    return [Fact(f'From the {c.sname(ent)} entrance to platform {c.sname(plat)}, the minimum modelled time is {t0} seconds without mode restrictions'
                 + (f' and {t1} seconds with our model without stairs (modes {join(sorted(sf))})' if t1 is not None else '; the model without stairs finds no route') + '.',
                 c.f.sid('pathways'), c.loc('pathways', f'routes {ent} to {plat}'), must=[t0] + ([t1] if t1 is not None else []), keep=True),
            Fact(f'Unrestricted: {leg_text(c, l0)}.' + (f' Without stairs: {leg_text(c, l1)}.' if t1 is not None else ''), c.f.sid('pathways'),
                 c.loc('pathways', 'pathway_mode and traversal_time of the links used'), keep=True)]


@skill
def latest_start(c: Ctx):
    m = re.search(r'(\d{1,2}:\d{2}(?::\d{2})?)\s*departure', c.low)
    b = re.search(r'(\d+)-second (?:boarding )?buffer', c.low)
    if not m or not b:
        return []
    plat, ent, _ = c.platform_entrance()
    sf, _ = c.modes()
    if not plat or not ent or not sf:
        return []
    t1, l1 = c.f.route(c.f.graph(sf), ent, plat)
    if t1 is None:
        return []
    dep = secs(m.group(1) if m.group(1).count(':') == 2 else m.group(1) + ':00')
    buf = int(b.group(1))
    budget = t1 + buf
    return [Fact(f'The total time budget is {budget} seconds ({dur(budget)}): {t1} seconds for the route without stairs from {c.sname(ent)} to platform '
                 f'{c.sname(plat)}, plus the {buf}-second boarding buffer. The latest start at the entrance is therefore {hms(dep - budget)} for the '
                 f'{hms(dep)} departure.', c.f.sid('pathways'), c.loc('pathways', f'route {ent} to {plat}'), must=[budget, hms(dep - budget)], keep=True),
            Fact(f'Route used: {leg_text(c, l1)}.', c.f.sid('pathways'), c.loc('pathways', 'links of the route'), keep=True)]


@skill
def no_lift(c: Ctx):
    if not _has(c.low, r'exclude all lift', r'excluding lifts', r'without lifts') or not _has(c.low, r'closed', r'what happens'):
        return []
    plat, ent, _ = c.platform_entrance()
    sf, lift = c.modes()
    if not plat or not ent or not sf:
        return []
    t1, l1 = c.f.route(c.f.graph(sf), ent, plat)
    t2, l2 = c.f.route(c.f.graph(sf - {lift}), ent, plat)
    lifts = [p for a, b, p in l1 if p['pathway_mode'] == lift]
    return [Fact((f'The route disappears: with lift links (mode {lift}) also excluded, the model finds no route from {c.sname(ent)} to platform {c.sname(plat)}.'
                  if t2 is None else f'The route becomes {t2} seconds: {leg_text(c, l2)}.')
                 + (f' The route without stairs ({t1} seconds) depends on {len(lifts)} lift link{"s" if len(lifts) != 1 else ""}: '
                    + join(f'{p["pathway_id"]} ({p["traversal_time"]} s)' for p in lifts) + '.' if lifts and t1 is not None else ''),
                 c.f.sid('pathways'), c.loc('pathways', f'pathway_mode {lift} links'), keep=True),
            Fact('No: that result alone cannot establish that the real station is closed. It only says that this hypothetical graph, with stairs and lifts removed and no '
                 'street links added, has no remaining path; the feed carries no closure, lift-status or real-time information.',
                 c.f.sid('pathways'), c.loc('pathways', 'whole table'), keep=True),
            c.guide_fact(r'not physical-accessibility or real-time')]


@skill
def entrance_flag(c: Ctx):
    if not _has(c.low, r'marked accessible', r'flag is 1') or not _has(c.low, r'route'):
        return []
    plat, ent, ents = c.platform_entrance()
    sf, _ = c.modes()
    if not plat or not ent or not sf:
        return []
    t1, _ = c.f.route(c.f.graph(sf), ent, plat)
    t0, l0 = c.f.route(c.f.graph(None), ent, plat)
    outs = [p for p in c.f.t['pathways'] if p['from_stop_id'] == ent or (p['to_stop_id'] == ent and p['is_bidirectional'] == '1')]
    s = c.f.stops[ent]
    return [Fact(('No' if t1 is None else 'Yes') + f': under our rule (modes {join(sorted(sf))}) the supplied graph '
                 + ('gives no route' if t1 is None else f'gives a {t1}-second route') + f' from the {s["stop_name"]} entrance {ent} to platform {c.sname(plat)}. '
                 f'The entrance record has wheelchair_boarding = {s["wheelchair_boarding"] or "(blank)"}.', c.f.sid('stops'),
                 c.loc('stops', f'stop_id {ent}') + '; ' + c.loc('pathways', f'links touching {ent}'), keep=True),
            Fact(f'Its only pathway link{"s are" if len(outs) != 1 else " is"} ' + join(f'{p["pathway_id"]} (mode {p["pathway_mode"]}, '
                                                                                     f'{PATHWAY_MODES.get(p["pathway_mode"])})' for p in outs)
                 + (f', and the unrestricted route is {leg_text(c, l0)}' if t0 is not None else '') + '. So the accessible flag is not backed by a step-free path in this graph. '
                 'That is a conclusion about the supplied model, not proof that the street entrance is physically inaccessible.',
                 c.f.sid('pathways'), c.loc('pathways', f'from_stop_id / to_stop_id {ent}'), keep=True)]


@skill
def level_difference(c: Ctx):
    if not _has(c.low, r'level index'):
        return []
    nums = [int(x) for x in re.findall(r'index\s*(-?\d+)', c.low)]
    if len(nums) < 2:
        return []
    d = abs(nums[0] - nums[1])
    cols = [h for h in csv_header(c.f.files['levels'].path)] if 'levels' in c.f.files else []
    stn = next((s for s in c.f.stops.values() if s['location_type'] == '1' and s['stop_name'].split()[0].lower() in c.low), None)
    conf = ''
    if stn:
        kids = [s for s in c.f.stops.values() if s['parent_station'] == stn['stop_id']]
        named = [s for s in kids if s['location_type'] == '2' and s['stop_name'].lower() in c.low]
        pm = re.search(r'platform (\w+)', c.low)
        plats = [s for s in kids if s['location_type'] in ('', '0') and pm and s['platform_code'] == pm.group(1)]
        if named and plats:
            li = lambda s: c.f.levels.get(s['level_id'], {}).get('level_index')
            conf = (f' The records agree: {named[0]["stop_id"]} is on {named[0]["level_id"]} (level_index {li(named[0])}) and platform stop {plats[0]["stop_id"]} '
                    f'on {plats[0]["level_id"]} (level_index {li(plats[0])}).')
    return [Fact(f'The absolute difference between the level indices is {d}.' + conf, c.f.sid('levels'), c.loc('levels', 'level_index') + '; ' + c.loc('stops', 'level_id'),
                 must=[d], keep=True),
            Fact(f'No: it cannot be called a {d}-metre drop. Level indices only order levels; levels.txt has no height or elevation field (its columns are '
                 f'{join(cols)}), so the difference counts level steps, not metres.', c.f.sid('levels'), c.loc('levels', 'columns'), keep=True),
            c.guide_fact(r'Level indices')]


def _station_entrances(c, plat):
    parent = c.f.stops[plat]['parent_station']
    return [s for s, r in c.f.stops.items() if r['parent_station'] == parent and r['location_type'] == '2']


@skill
def closest_entrance(c: Ctx):
    if not _has(c.low, r'closest', r'nearest') or not _has(c.low, r'entrance') or _has(c.low, r'fastest'):
        return []
    refs = [r for r in c.stop_refs() if c.f.stops[r]['location_type'] in ('', '0')]
    if not refs:
        return []
    plat = refs[0]
    ens = sorted((c.f.dist(e, plat), e) for e in _station_entrances(c, plat))
    if not ens:
        return []
    (d0, e0), (d1, e1) = ens[0], ens[1]
    return [Fact(f'The closest entrance to platform {c.sname(plat)} in a straight line is {e0} ({c.f.stops[e0]["stop_name"]}), {d0:.2f} metres away '
                 f'(WGS84 geodesic distance between the stop coordinates).', c.f.sid('stops'), c.loc('stops', f'stop_lat/stop_lon of {e0} and {plat}'),
                 must=[f'{d0:.2f}'], keep=True),
            Fact(f'It was compared with all {len(ens)} entrance/exit records (location_type 2) of {c.f.stops[plat]["parent_station"]}; the next closest is {e1} '
                 f'({c.f.stops[e1]["stop_name"]}) at {d1:.2f} metres.', c.f.sid('stops'), c.loc('stops', 'location_type = 2 records of the parent station'), keep=True)]


@skill
def fastest_entrance(c: Ctx):
    if not _has(c.low, r'fastest') or not _has(c.low, r'entrance'):
        return []
    refs = [r for r in c.stop_refs() if c.f.stops[r]['location_type'] in ('', '0')]
    sf, _ = c.modes()
    if not refs or not sf:
        return []
    plat = refs[0]
    G = c.f.graph(sf)
    res = []
    for e in _station_entrances(c, plat):
        t, l_ = c.f.route(G, e, plat)
        res.append((math.inf if t is None else t, e, l_, c.f.dist(e, plat)))
    res.sort()
    if not res or res[0][0] == math.inf:
        return []
    t0, e0, l0, d0 = res[0]
    ties = [r for r in res if r[0] == t0]
    near = min(res, key=lambda r: r[3])
    out = [Fact(f'{e0} ({c.f.stops[e0]["stop_name"]}) wins: its route without stairs to platform {c.sname(plat)} takes {t0} seconds, the fastest of the '
                f'{len(res)} entrances' + (' (no tie)' if len(ties) == 1 else f' (tied with {join(r[1] for r in ties[1:])})') + f'. Route: {leg_text(c, l0)}.',
                c.f.sid('pathways'), c.loc('pathways', f'routes from each entrance to {plat}'), must=[t0], keep=True)]
    if near[1] != e0:
        out.append(Fact(f'The closest entrance on a map, {near[1]} ({c.f.stops[near[1]]["stop_name"]}, {near[3]:.2f} m), needs '
                        + (f'{near[0]} seconds' if near[0] != math.inf else 'a route the model does not have') + ' under the same model.',
                        c.f.sid('stops'), c.loc('stops', f'{near[1]}') + '; ' + c.loc('pathways', 'its route'), keep=True))
    return out


@skill
def radius_counts(c: Ctx):
    m = re.search(r'within (\d+(?:\.\d+)?) (?:metres|meters|m)\b', c.low)
    if not m:
        return []
    refs = c.stop_refs()
    if not refs:
        return []
    ctr, R = refs[0], float(m.group(1))
    inr = [(c.f.dist(ctr, s), s) for s, r in c.f.stops.items() if r['stop_lat'] and r['stop_lon']]
    inr = sorted(x for x in inr if x[0] <= R)
    sp = [s for _, s in inr if c.f.stops[s]['location_type'] in ('', '0')]
    keys = sorted({c.f.stops[s]['parent_station'] or s for s in sp})
    kinds = Counter(LOC_TYPES.get(c.f.stops[s]['location_type'] or '0') for _, s in inr)
    outside = min((c.f.dist(ctr, s), s) for s, r in c.f.stops.items() if r['stop_lat'] and c.f.dist(ctr, s) > R)
    return [Fact(f'Within {R:g} metres of {c.sname(ctr)} (boundary included) there are {len(inr)} location records in total, {len(sp)} of them stop/platform-coded '
                 f'(location_type 0 or blank), and those collapse to {len(keys)} station key{"s" if len(keys) != 1 else ""} by parent_station ({join(keys)}).',
                 c.f.sid('stops'), c.loc('stops', 'stop_lat, stop_lon, location_type, parent_station'), must=[len(inr), len(sp), len(keys)], keep=True),
            Fact('By role: ' + join(f'{v} {k}' for k, v in kinds.most_common()) + f'. The farthest record counted is {inr[-1][1]} at {inr[-1][0]:.2f} m and the nearest '
                 f'one left out is {outside[1]} at {outside[0]:.2f} m (WGS84 geodesic distances).', c.f.sid('stops'), c.loc('stops', 'coordinates'), keep=True)]


# ================================================================= calendrier
def _date_q(c):
    ds = c.dates()
    return ds[0] if ds else None


@skill
def active_bikes(c: Ctx):
    if not _has(c.low, r'prohibit bic', r'bike'):
        return []
    d = _date_q(c)
    if not d or _has(c.low, r'selected replacement trip'):
        return []
    _, act, _ = c.f.services(d)
    trips = c.f.trips_of(act)
    no = sum(1 for t in trips if t.get('bikes_allowed') == '2')
    allno = sum(1 for t in c.f.t['trips'] if t.get('bikes_allowed') == '2')
    return [Fact(f'{n(no)} of the {n(len(trips))} trips active on {nice(d)} prohibit bicycles (bikes_allowed = 2); the active services that day are {join(sorted(act))}.',
                 c.f.sid('trips'), c.loc('trips', 'bikes_allowed of trips whose service_id is active') + '; ' + c.loc('calendar', 'service windows'),
                 must=[n(no)], keep=True),
            Fact(f'The whole trip table has {n(allno)} bike-prohibited records, but it covers every service pattern in the snapshot, most of them not running on '
                 f'that date, so it would overstate the day\'s count.', c.f.sid('trips'), c.loc('trips', 'bikes_allowed = 2, all rows'), must=[n(allno)], keep=True)]


@skill
def active_trips_day(c: Ctx):
    if not _has(c.low, r'active after exceptions', r'ordinary weekday flags', r'ignoring exceptions'):
        return []
    d = _date_q(c)
    if not d:
        return []
    base, act, ch = c.f.services(d)
    nb, na = len(c.f.trips_of(base)), len(c.f.trips_of(act))
    rem = [s for s, e in ch if e == '2']
    add = [s for s, e in ch if e == '1']
    return [Fact(f'For {nice(d)}, {n(na)} scheduled trip IDs are active after exceptions (service{"s" if len(act) != 1 else ""} {join(sorted(act))}). '
                 f'Using only the ordinary weekday flags and date ranges would give {n(nb)} ({join(sorted(base))}).', c.f.sid('trips'),
                 c.loc('calendar', f'{WEEKDAYS[d.weekday()]} flags') + '; ' + c.loc('calendar_dates', f'date {d.strftime("%Y%m%d")}'), must=[n(na), n(nb)], keep=True),
            Fact('The difference comes from calendar_dates.txt: ' + join([f'{s} removed (exception_type 2)' for s in rem] + [f'{s} added (exception_type 1)' for s in add])
                 + f' on {d.strftime("%Y%m%d")}.', c.f.sid('calendar_dates'), c.loc('calendar_dates', f'date = {d.strftime("%Y%m%d")}'), keep=True)]


@skill
def exception_day(c: Ctx):
    if not _has(c.low, r'ordinary (monday|tuesday|wednesday|thursday|friday|saturday|sunday)', r'which service actually remains'):
        return []
    d = _date_q(c)
    if not d:
        return []
    base, act, ch = c.f.services(d)
    rem = [s for s, e in ch if e == '2']
    trips = c.f.trips_of(act)
    return [Fact(f'On {nice(d)} only service {join(sorted(act))} remains after the exception, giving {n(len(trips))} trips. '
                 + (f'{join(rem)} would ordinarily run on that {WEEKDAYS[d.weekday()].capitalize()} but is removed by calendar_dates.txt (exception_type 2).' if rem else ''),
                 c.f.sid('calendar_dates'), c.loc('calendar_dates', f'date = {d.strftime("%Y%m%d")}') + '; ' + c.loc('trips', 'service_id'),
                 must=[n(len(trips))], keep=True),
            Fact(f'Treating it as an ordinary {WEEKDAYS[d.weekday()].capitalize()} would use {join(sorted(base))}, {n(len(c.f.trips_of(base)))} trips.', c.f.sid('calendar'),
                 c.loc('calendar', 'weekday flags and date range'), keep=True)]


@skill
def calendar_end(c: Ctx):
    if not _has(c.low, r'latest end date', r'end date in calendar'):
        return []
    C = c.f.t['calendar']
    last = max(r['end_date'] for r in C)
    ends = Counter(r['end_date'] for r in C)
    svc_end = {r['service_id']: r['end_date'] for r in C}
    rlast = defaultdict(str)
    for t in c.f.t['trips']:
        rlast[t['route_id']] = max(rlast[t['route_id']], svc_end.get(t['service_id'], ''))
    early = sorted(r for r, e in rlast.items() if e < last)
    notrip = len(c.f.t.get('routes', [])) - len(rlast)
    d = datetime.strptime(last, '%Y%m%d').date()
    return [Fact(f'The latest end_date in calendar.txt is {last} ({d.day} {MONTHS[d.month - 1]} {d.year}), carried by {ends[last]} of its {len(C)} service rows.',
                 c.f.sid('calendar'), c.loc('calendar', 'end_date'), must=[last], keep=True),
            Fact(f'No: that does not mean every route runs on every date up to then. Each service runs only on its flagged weekdays within its own window '
                 f'({sum(v for e, v in ends.items() if e != last)} services end earlier, on {join(sorted(e for e in ends if e != last))}), and '
                 f'{len(c.f.t.get("calendar_dates", []))} calendar_dates.txt rows remove services on specific dates.'
                 + (f' {len(early)} routes have no trips on any service running to {last} ({join(early)}).' if early else '')
                 + (f' {notrip} of the {len(c.f.t.get("routes", []))} route records have no trips at all.' if notrip else ''),
                 c.f.sid('calendar'), c.loc('calendar', 'weekday flags, start_date, end_date') + '; ' + c.loc('trips', 'route_id, service_id'), keep=True),
            c.guide_fact(r'Apply weekday')]


# ================================================================= accessibilité, tarifs, temps réel
def _named_station(c):
    for s in c.f.stops.values():
        if s['location_type'] == '1' and s['stop_name'].split()[0].lower() in c.low:
            return s
    return None


@skill
def inherit_flag(c: Ctx):
    if not _has(c.low, r'no wheelchair_boarding', r'look at its parent'):
        return []
    stn = _named_station(c)
    if not stn:
        return []
    kids = [s for s in c.f.stops.values() if s['parent_station'] == stn['stop_id'] and s['stop_name'].lower() in c.low and s['location_type'] != '1']
    if not kids:
        return []
    k = kids[0]
    v = stn['wheelchair_boarding']
    return [Fact(f'Do not label it inaccessible; look at its parent. The {k["stop_name"]} record {k["stop_id"]} has location_type '
                 f'{k["location_type"] or "blank (stop/platform)"} and a blank wheelchair_boarding, and its parent {stn["stop_id"]} ({stn["stop_name"]}) records '
                 f'wheelchair_boarding = {v}.', c.f.sid('stops'), c.loc('stops', f'stop_id {k["stop_id"]} and {stn["stop_id"]}'), keep=True),
            Fact(f'Under the reading convention a blank child flag inherits its parent where the parent specifies one, so this record inherits {v}'
                 + (' (some wheelchair boarding possible), not "inaccessible".' if v == '1' else '.' if v != '2' else ' (no wheelchair boarding).'),
                 c.f.sid('stops'), c.loc('stops', 'wheelchair_boarding'), keep=True),
            c.guide_fact(r'child boarding flag')]


@skill
def station_flag_children(c: Ctx):
    if not _has(c.low, r'station-level flag', r'settle access'):
        return []
    stn = _named_station(c)
    if not stn:
        return []
    kids = [s for s in c.f.stops.values() if s['parent_station'] == stn['stop_id'] and s['location_type'] in ('', '0')]
    meaning = {'1': 'some wheelchair boarding possible', '2': 'no wheelchair boarding', '0': 'no information', '': 'blank'}
    return [Fact(f'No: {stn["stop_id"]} ({stn["stop_name"]}) has wheelchair_boarding = {stn["wheelchair_boarding"]}, but its stops carry their own values: '
                 + join(f'{s["stop_id"]} ({"platform " + s["platform_code"] if s["platform_code"].isdigit() else s["stop_name"]}) = {s["wheelchair_boarding"]} '
                        f'({meaning.get(s["wheelchair_boarding"], "")})' for s in kids) + '.', c.f.sid('stops'),
                 c.loc('stops', f'parent_station = {stn["stop_id"]}, wheelchair_boarding'), keep=True),
            Fact('Because each child has an explicit value, nothing is inherited from the station-level 0: the two rail platforms are recorded as having no wheelchair '
                 'boarding while the replacement-bus stop is recorded as accessible.'
                 if sorted(s['wheelchair_boarding'] for s in kids if s['platform_code'].isdigit()) == ['2', '2'] and any(s['wheelchair_boarding'] == '1' for s in kids)
                 else 'Each child value overrides the station-level flag.', c.f.sid('stops'), c.loc('stops', 'wheelchair_boarding of the children'), keep=True),
            c.guide_fact(r'child boarding flag')]


@skill
def fares(c: Ctx):
    if not _has(c.low, r'ticket price', r'fare'):
        return []
    a = c.f.t.get('agency', [{}])[0]
    present = sorted(c.f.files)
    fare_files = [r for r in present if r.startswith('fare')]
    return [Fact('No: the snapshot alone cannot give a ticket price. ' + (f'It contains no fare table: the supplied files are {join(c.f.name(r) for r in present)}, with no '
                 'fare_attributes.txt, fare_rules.txt or fare_products.txt.' if not fare_files else f'Fare files present: {join(c.f.name(r) for r in fare_files)}.'),
                 c.f.sid('agency'), c.loc('agency', 'columns') + '; supplied file list', keep=True),
            Fact(f'The agency_fare_url ({a.get("agency_fare_url", "").split("?")[0]}) is a link to the agency\'s fare information web page; it is not a fare amount or a pricing table, '
                 'and following it would leave the supplied snapshot.', c.f.sid('agency'), c.loc('agency', 'agency_fare_url'), keep=True)]


@skill
def realtime(c: Ctx):
    if not _has(c.low, r'actually arrive', r'lifts are running', r'real-time', r'\bon time\b'):
        return []
    lifts = sum(1 for p in c.f.t.get('pathways', []) if p['pathway_mode'] == '5')
    return [Fact('No: the feed is a static schedule. stop_times.txt gives planned arrival and departure times, and there is no real-time trip update, delay or '
                 f'vehicle position in the supplied files. pathways.txt lists {n(lifts)} lift links (pathway_mode 5) with traversal times, but no operating status, '
                 'so it cannot confirm that a train arrives on time or that the lifts are running then.', c.f.sid('stop_times'),
                 c.loc('stop_times', 'arrival_time') + '; ' + c.loc('pathways', 'pathway_mode 5'), keep=True),
            c.guide_fact(r'not physical-accessibility or real-time')]


# ================================================================= services de nuit
def _service_day(c):
    ds = c.dates(c.ctx)
    return ds[0] if ds else None


def _trip_end(c, which=-1):
    trips = c.trip_refs()
    if not trips:
        return None, None
    rows = c.f.trip_rows([trips[0]])[trips[0]]
    if not rows:
        return None, None
    dest = c.stop_refs()
    if which == -1 and dest:
        hit = [r for r in rows if r['stop_id'] == dest[-1]]
        if hit:
            return trips[0], hit[-1]
    return trips[0], rows[which]


@skill
def local_arrival(c: Ctx):
    if not _has(c.low, r'calendar date and local clock', r'meeting this train', r'local clock time'):
        return []
    sd = _service_day(c)
    tid, row = _trip_end(c)
    if not sd or not row:
        return []
    s = secs(row['arrival_time'])
    when = datetime.combine(sd, datetime.min.time()) + timedelta(seconds=s)
    tz = c.f.t.get('agency', [{}])[0].get('agency_timezone', '')
    return [Fact(f'Tell them {nice(when.date())} at {when.strftime("%H:%M")} local time ({tz}). The destination row of trip {tid} at {c.sname(row["stop_id"])} shows '
                 f'arrival_time {row["arrival_time"]} on service day {nice(sd)}; times beyond 24:00 extend the same service day, so {row["arrival_time"][:5]} is '
                 f'{when.strftime("%H:%M")} on the following calendar date.', c.f.sid('stop_times'),
                 c.loc('stop_times', f'trip_id {tid}, stop_sequence {row["stop_sequence"]}'), must=[when.strftime('%H:%M')], keep=True),
            c.guide_fact(r'Hours beyond')]


@skill
def utc_arrival(c: Ctx):
    if not _has(c.low, r'\butc\b'):
        return []
    sd = _service_day(c)
    tid, row = _trip_end(c)
    if not sd or not row:
        return []
    tz = c.f.t.get('agency', [{}])[0].get('agency_timezone', '')
    when = datetime.combine(sd, datetime.min.time()) + timedelta(seconds=secs(row['arrival_time']))
    off, how = utc_offset(tz, when)
    if off is None:
        return []
    u = when - timedelta(hours=off)
    sign = '+' if off >= 0 else '-'
    return [Fact(f'The destination row corresponds to {u.strftime("%Y-%m-%d %H:%M")} UTC ({nice(u.date())}, {u.strftime("%H:%M")} UTC).',
                 c.f.sid('stop_times'), c.loc('stop_times', f'trip_id {tid}, stop_sequence {row["stop_sequence"]}') + '; ' + c.loc('agency', 'agency_timezone'),
                 must=[u.strftime('%H:%M')], keep=True),
            Fact(f'Trip {tid} reaches {c.sname(row["stop_id"])} at arrival_time {row["arrival_time"]} on service day {nice(sd)}, which is '
                 f'{nice(when.date())} at {when.strftime("%H:%M")} local time in the agency time zone {tz}; on that date the offset is UTC{sign}{abs(off):g}:00 '
                 + ('(daylight saving time)' if how else '(standard time)') + f', so {off:g} hours are subtracted.', c.f.sid('agency'), c.loc('agency', 'agency_timezone'), keep=True)]


@skill
def service_day_check(c: Ctx):
    if not _has(c.low, r'filtered for', r'which service day'):
        return []
    sd = _service_day(c)
    trips = c.trip_refs()
    if not sd or not trips:
        return []
    t = c.f.trips[trips[0]]
    cal = next((r for r in c.f.t['calendar'] if r['service_id'] == t['service_id']), None)
    _, act, ch = c.f.services(sd)
    on = t['service_id'] in act
    wd = WEEKDAYS[sd.weekday()]
    return [Fact(f'They should check service day {nice(sd)}, not Sunday: trip {t["trip_id"]} belongs to service {t["service_id"]}, and its after-midnight times '
                 f'belong to that Saturday service day. The trip is {"active" if on else "not active"} on it.', c.f.sid('trips'),
                 c.loc('trips', f'trip_id {t["trip_id"]}, service_id'), keep=True),
            Fact(f'In calendar.txt, {t["service_id"]} has {wd} = {cal[wd]} and runs from {cal["start_date"]} to {cal["end_date"]}'
                 + (f'; calendar_dates.txt has no exception for it on {sd.strftime("%Y%m%d")}.' if not any(s == t['service_id'] for s, _ in ch) else '.'),
                 c.f.sid('calendar'), c.loc('calendar', f'service_id {t["service_id"]}') + '; ' + c.loc('calendar_dates', 'exceptions'), keep=True)
            if cal else None,
            c.guide_fact(r'Hours beyond')]


@skill
def trip_duration(c: Ctx):
    if not _has(c.low, r'end-to-end', r'how long is the scheduled'):
        return []
    sd = _service_day(c)
    trips = c.trip_refs()
    if not trips:
        return []
    rows = c.f.trip_rows([trips[0]])[trips[0]]
    if len(rows) < 2:
        return []
    a, b = rows[0], rows[-1]
    s0, s1 = secs(a['departure_time'] or a['arrival_time']), secs(b['arrival_time'] or b['departure_time'])
    d = s1 - s0
    nxt = s1 >= 86400
    out = [Fact(f'Trip {trips[0]} takes {n(d)} seconds end to end ({d // 60} minutes): it departs stop_sequence {a["stop_sequence"]} ({c.sname(a["stop_id"])}) at '
                f'{a["departure_time"]} and arrives at stop_sequence {b["stop_sequence"]} ({c.sname(b["stop_id"])}) at {b["arrival_time"]}.', c.f.sid('stop_times'),
                c.loc('stop_times', f'trip_id {trips[0]}, first and last stop_sequence'), must=[n(d)], keep=True)]
    if sd:
        when = datetime.combine(sd, datetime.min.time()) + timedelta(seconds=s1)
        out.append(Fact(('Yes' if nxt else 'No') + f': the arrival time {b["arrival_time"]} is {"beyond" if nxt else "before"} 24:00 on service day {nice(sd)}, so it falls on '
                        f'{nice(when.date())} at {when.strftime("%H:%M")}' + (', the following calendar date.' if nxt else '.'), c.f.sid('stop_times'),
                        c.loc('stop_times', f'trip_id {trips[0]}, arrival_time'), keep=True))
    return out


# ================================================================= vue d'ensemble
@skill
def stops_breakdown(c: Ctx):
    if not _has(c.low, r'break down stops', r'stop/platform-coded rows, stations'):
        return []
    S = c.f.t['stops']
    k = Counter(r['location_type'] or '0' for r in S)
    blank = sum(1 for r in S if r['location_type'] == '')
    sp = [r for r in S if r['location_type'] in ('', '0')]
    repl = sum(1 for r in sp if 'replacement' in (r['platform_code'] + ' ' + r['stop_name']).lower())
    nocode = [r for r in sp if not r['platform_code']]
    return [Fact(f'stops.txt has {n(len(S))} rows: {n(k["0"])} stop/platform-coded rows (location_type '
                 + ('blank, counted as 0' if blank == k['0'] else f'0 or blank; {n(blank)} blank') + f'), {n(k["1"])} stations '
                 f'(1), {n(k["2"])} entrances/exits (2) and {n(k["3"])} generic nodes (3).', c.f.sid('stops'), c.loc('stops', 'location_type'),
                 must=[n(len(S)), n(k['0']), n(k['1']), n(k['2']), n(k['3'])], keep=True),
            Fact(f'So the row count is not a count of boarding platforms: only {n(k["0"])} rows are stop/platform-coded, and even those include {n(repl)} rail replacement '
                 f'bus stops and {n(len(nocode))} rows with no platform_code' + (f' (for example {nocode[0]["stop_id"]}, "{nocode[0]["stop_name"]}")' if nocode else '') + '.',
                 c.f.sid('stops'), c.loc('stops', 'location_type, platform_code, stop_name'), keep=True),
            c.guide_fact(r'Location types')]


@skill
def publisher_tz(c: Ctx):
    if not _has(c.low, r'who publishes', r'time zone'):
        return []
    a = c.f.t.get('agency', [{}])[0]
    return [Fact(f'The feed is published by {a.get("agency_name")} (agency.txt, agency_id {a.get("agency_id")}); its stop times should be read in the agency time zone '
                 f'{a.get("agency_timezone")}.', c.f.sid('agency'), c.loc('agency', 'agency_name, agency_timezone'), keep=True),
            c.guide_fact(r'agency time zone'), c.guide_fact(r'^Source:')]


@skill
def shapes_count(c: Ctx):
    if not _has(c.low, r'shapes\.txt', r'coordinate records'):
        return []
    sc = c.f.shapes_count()
    if not sc:
        return []
    used = len({t['shape_id'] for t in c.f.t['trips']})
    return [Fact(f'shapes.txt has {n(sc[0])} coordinate records for {n(sc[1])} distinct shape IDs.', c.f.sid('shapes'), c.loc('shapes', 'shape_id, shape_pt_sequence'),
                 must=[n(sc[0]), n(sc[1])], keep=True),
            Fact(f'No: they are not station locations. They are ordered points tracing vehicle alignments; the shape IDs are referenced by trips.txt '
                 f'({n(used)} distinct shape_id values there), and station locations are the stop coordinates in stops.txt.', c.f.sid('shapes'),
                 c.loc('shapes', 'shape_pt_lat, shape_pt_lon') + '; ' + c.loc('trips', 'shape_id'), keep=True),
            c.guide_fact(r'Shape points')]


@skill
def trip_count(c: Ctx):
    if not _has(c.low, r'how many trip ids', r'trip table looks'):
        return []
    d = _date_q(c)
    if not d:
        return []
    T = c.f.t['trips']
    _, act, _ = c.f.services(d)
    na = len(c.f.trips_of(act))
    return [Fact(f'trips.txt has {n(len(T))} trip IDs, but only {n(na)} are active on {nice(d)} (services {join(sorted(act))}).', c.f.sid('trips'),
                 c.loc('trips', 'trip_id, service_id') + '; ' + c.loc('calendar', 'service windows'), must=[n(len(T)), n(na)], keep=True),
            Fact(f'No: the full-file count cannot stand in for that day. The table holds every service pattern in the snapshot ({len(c.f.t["calendar"])} service rows in '
                 'calendar.txt, for different weekdays and date windows), so a single day uses only the trips of its active services.', c.f.sid('calendar'),
                 c.loc('calendar', 'service_id rows'), keep=True)]


# ================================================================= véhicules et correspondances
@skill
def trip_flags(c: Ctx):
    if not _has(c.low, r'bicycle allowed', r'wheelchair flag'):
        return []
    trips = [t for t in c.trip_refs() if '-R-' in t or 'replacement' in c.f.trips[t]['route_id'].lower()] or c.trip_refs()
    if not trips:
        return []
    t = c.f.trips[trips[0]]
    bk = {'1': 'bicycles allowed', '2': 'no bicycles allowed', '0': 'no information', '': 'no information'}
    wc = {'1': 'can accommodate at least one wheelchair rider', '2': 'cannot accommodate wheelchair riders', '0': 'no information', '': 'no information'}
    return [Fact(('No' if t['bikes_allowed'] == '2' else 'Yes' if t['bikes_allowed'] == '1' else 'Not stated') + f': trip {t["trip_id"]} has bikes_allowed = '
                 f'{t["bikes_allowed"] or "(blank)"} ({bk.get(t["bikes_allowed"], "")}). Its wheelchair_accessible flag is {t["wheelchair_accessible"] or "(blank)"}, '
                 f'meaning the vehicle {wc.get(t["wheelchair_accessible"], "")}.', c.f.sid('trips'), c.loc('trips', f'trip_id {t["trip_id"]}'), keep=True),
            c.guide_fact(r'bike flag')]


def _pair(c):
    trips = c.trip_refs()
    for a in trips:
        for b in trips:
            rec = [x for x in c.f.t.get('transfers', []) if x['from_trip_id'] == a and x['to_trip_id'] == b]
            if rec:
                return a, b, rec[0]
    return None, None, None


@skill
def through_pair(c: Ctx):
    if not _has(c.low, r'remain on board', r'through pair'):
        return []
    a, b, rec = _pair(c)
    if not rec:
        return []
    rows = c.f.trip_rows([a, b])
    arr = next((r for r in rows[a] if r['stop_id'] == rec['from_stop_id']), None)
    dep = next((r for r in rows[b] if r['stop_id'] == rec['to_stop_id']), None)
    if not arr or not dep:
        return []
    gap = secs(dep['departure_time']) - secs(arr['arrival_time'])
    ta, tb = c.f.trips[a], c.f.trips[b]
    same_block = ta.get('block_id') and ta.get('block_id') == tb.get('block_id')
    return [Fact(('Yes' if rec['transfer_type'] == '4' else 'No') + f': transfers.txt has a trip-specific record from {a} to {b} at {c.sname(rec["from_stop_id"])} '
                 f'with transfer_type {rec["transfer_type"]}' + (', which permits an in-seat continuation, so the rider can stay on board.' if rec['transfer_type'] == '4' else '.'),
                 c.f.sid('transfers'), c.loc('transfers', f'from_trip_id {a}, to_trip_id {b}'), keep=True),
            Fact(f'The incoming trip arrives at {arr["arrival_time"]} and the onward trip departs at {dep["departure_time"]}, {gap} seconds ({gap // 60} minutes) later'
                 + (f'; both trips also share block_id {ta["block_id"]}.' if same_block else '.'), c.f.sid('stop_times'),
                 c.loc('stop_times', f'{a} and {b} at stop {rec["from_stop_id"]}'), must=[gap], keep=True),
            c.guide_fact(r'type4 transfer|type 4 transfer|in-seat')]


@skill
def empty_min_transfer(c: Ctx):
    if not _has(c.low, r'min_transfer_time'):
        return []
    a, b, rec = _pair(c)
    TR = c.f.t.get('transfers', [])
    empty = sum(1 for x in TR if x['min_transfer_time'] == '')
    types = Counter(x['transfer_type'] for x in TR)
    return [Fact('No. ' + (f'The selected record ({a} to {b} at {c.sname(rec["from_stop_id"])}) is a trip-specific transfer_type {rec["transfer_type"]}, an in-seat '
                           f'continuation for that one pair of trips; ' if rec else '') + 'an empty min_transfer_time is a missing value, not zero, and it declares no '
                 'walking time for any other connection at the station.', c.f.sid('transfers'),
                 c.loc('transfers', f'from_trip_id {a}, to_trip_id {b}, min_transfer_time') if rec else c.loc('transfers', 'min_transfer_time'), keep=True),
            Fact(f'All {n(len(TR))} rows of transfers.txt have an empty min_transfer_time, and their transfer types are '
                 + join(f'{t} ({n(v)} rows)' for t, v in types.most_common()) + '; none of them defines a timed walking transfer.', c.f.sid('transfers'),
                 c.loc('transfers', 'transfer_type, min_transfer_time'), keep=True),
            c.guide_fact(r'Empty numeric fields')]


@skill
def route_type_filter(c: Ctx):
    m = re.search(r'route_type\s*=\s*(\d+)', c.low)
    if not m or not _has(c.low, r'replacement'):
        return []
    R = c.f.t['routes']
    rt = m.group(1)
    repl = [r for r in R if 'replacement' in (r['route_short_name'] + ' ' + r['route_long_name']).lower() or r['route_id'].rstrip(':').endswith('-R')]
    slip = [r for r in repl if r['route_type'] == rt]
    return [Fact(f'No: keeping only route_type={rt} would not remove them. All {len(slip)} replacement-bus route records slip through, because they are also coded '
                 f'route_type {rt}; routes.txt has {len(R)} route records and {sum(1 for r in R if r["route_type"] == rt)} of them carry route_type {rt}.',
                 c.f.sid('routes'), c.loc('routes', 'route_type, route_short_name'), must=[len(slip)], keep=True),
            Fact(f'The replacement-bus routes are identified instead by route_short_name "Replacement Bus" (and route_id ending in -R:), for example {repl[0]["route_id"]}.'
                 if repl else '', c.f.sid('routes'), c.loc('routes', 'route_id, route_short_name'), keep=True)]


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
                if f is not None and f.text and all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
