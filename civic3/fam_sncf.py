"""Famille « référentiel des gares et équipements » : fichiers NeTEx (PublicationDelivery avec StopPlace, Quay,
EquipmentPlace), CSV des gares voyageurs, CSV d'état des équipements avec sa fiche de métadonnées, CSV des
horaires d'ouverture des gares.

Reconnue à la STRUCTURE des fichiers (racine PublicationDelivery NeTEx, en-têtes des CSV), jamais au nom de
fichier ni à l'identifiant de la question. La gare, l'équipement, le jour et les éditions sont lus dans la
question ; le sens des états (OK / KO / INCONNU) est lu dans la fiche de métadonnées fournie.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from xml.etree import ElementTree as ET

from core import Fact, read_text

NAME = 'sncf'
NS = '{http://www.netex.org.uk/netex}'
GUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
DAYS = {'monday': 'Lundi', 'tuesday': 'Mardi', 'wednesday': 'Mercredi', 'thursday': 'Jeudi', 'friday': 'Vendredi',
        'saturday': 'Samedi', 'sunday': 'Dimanche'}
_CACHE: dict = {}


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def hm(minutes: int) -> str:
    h, m = divmod(abs(minutes), 60)
    return f'{h} h {m:02d} min'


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


def parse_netex(src):
    key = ('netex', str(src.path))
    if key in _CACHE:
        return _CACHE[key]
    sps, stamp = [], ''
    for ev, el in ET.iterparse(str(src.path), events=('end',)):
        if el.tag == NS + 'PublicationTimestamp':
            stamp = el.text or ''
        if el.tag != NS + 'StopPlace':
            continue
        sid = el.get('id') or ''
        g = re.search(GUID, sid)
        c = el.find(f'{NS}Centroid/{NS}Location')
        aa = el.find(NS + 'AccessibilityAssessment')
        flags = {}
        if aa is not None:
            flags['MobilityImpairedAccess'] = aa.findtext(NS + 'MobilityImpairedAccess')
            lim = aa.find(f'{NS}limitations/{NS}AccessibilityLimitation')
            if lim is not None:
                for x in lim:
                    flags[x.tag[len(NS):]] = x.text
        eq = []
        for ep in el.iter(NS + 'EquipmentPlace'):
            loc = ep.find(f'{NS}Centroid/{NS}Location')
            for e in (ep.find(NS + 'placeEquipments') or []):
                eq.append({'id': e.get('id'), 'type': e.tag[len(NS):], 'status': e.get('status'), 'name': (e.findtext(NS + 'Name') or '').strip(),
                           'desc': (e.findtext(NS + 'Description') or '').strip(),
                           'lon': float(loc.findtext(NS + 'Longitude')) if loc is not None and loc.findtext(NS + 'Longitude') else None,
                           'lat': float(loc.findtext(NS + 'Latitude')) if loc is not None and loc.findtext(NS + 'Latitude') else None})
        quays = []
        for qy in el.iter(NS + 'Quay'):
            ql = qy.find(f'{NS}Centroid/{NS}Location')
            qf = {x.tag[len(NS):]: x.text for x in qy.iter() if x.tag in (NS + 'WheelchairAccess', NS + 'StepFreeAccess')}
            quays.append({'id': qy.get('id'), 'name': (qy.findtext(NS + 'Name') or '').strip(), 'desc': (qy.findtext(NS + 'Description') or '').strip(),
                          'lon': ql.findtext(NS + 'Longitude') if ql is not None else None, 'lat': ql.findtext(NS + 'Latitude') if ql is not None else None, **qf})
        sps.append({'id': sid, 'guid': g.group(0) if g else None, 'name': (el.findtext(NS + 'Name') or '').strip(),
                    'lon': float(c.findtext(NS + 'Longitude')) if c is not None else None, 'lat': float(c.findtext(NS + 'Latitude')) if c is not None else None,
                    'flags': flags, 'eq': eq, 'quays': quays})
        el.clear()
    links = 0
    with src.path.open(encoding='utf-8', errors='replace') as f:
        for line in f:
            if 'PathLink' in line or 'NavigationPath' in line:
                links += 1
    edition = re.search(r'(\d{8})', src.name)
    out = {'src': src, 'stops': sps, 'stamp': stamp, 'links': links, 'edition': edition.group(1) if edition else src.name}
    _CACHE[key] = out
    return out


def read_csv(src):
    key = ('csv', str(src.path))
    if key not in _CACHE:
        with src.path.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.reader(f, delimiter=';'))
        head = [h.lstrip('﻿').strip() for h in rows[0]]
        _CACHE[key] = (head, [dict(zip(head, r)) for r in rows[1:]])
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = self.text.lower()
        self.netex, self.stations, self.status, self.hours, self.meta = [], None, None, None, None
        for s in q.sources:
            try:
                if s.ext == '.xml':
                    head = s.path.open(encoding='utf-8', errors='replace').read(600)
                    if 'PublicationDelivery' in head and 'netex' in head.lower():
                        self.netex.append(parse_netex(s))
                elif s.ext == '.csv':
                    head, rows = read_csv(s)
                    if 'Horaire en jour normal' in head:
                        self.hours = (s, head, rows)
                    elif 'Etat de fonctionnement' in head and 'Id_equipement' in head:
                        self.status = (s, head, rows)
                    elif 'Id_Gare' in head and 'Nom_Gare' in head:
                        self.stations = (s, head, rows)
                elif s.ext == '.json' and s.path.stat().st_size < 1_000_000:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('fields'), list) and any(f.get('label') == 'Etat de fonctionnement' for f in d['fields']):
                        self.meta = (s, d)
            except Exception:
                continue
        self.netex.sort(key=lambda x: x['edition'])

    @property
    def ok(self):
        return bool(self.netex or self.hours)

    @property
    def current(self):
        return self.netex[-1] if self.netex else None

    def station(self, nx=None):
        """StopPlace dont le nom est cité dans la question (le plus long nom trouvé)."""
        nx = nx or self.current
        best = None
        for sp in nx['stops']:
            nm = sp['name']
            if nm and re.search(r'(?<![\w-])' + re.escape(nm) + r'(?![\w-])', self.text) and (best is None or len(nm) > len(best['name'])):
                best = sp
        return best

    def status_of(self):
        if not self.status:
            return {}
        return {r['Id_equipement']: r for r in self.status[2]}

    def legend(self):
        if not self.meta:
            return ''
        desc = (((self.meta[1].get('metas') or {}).get('default') or {}).get('description') or '')
        txt = re.sub(r'<[^>]+>', ' ', desc).replace(' ', ' ')
        txt = ' '.join(txt.split())
        m = re.search(r'(OK\s*:\s*[^,]+,\s*KO\s*:\s*[^,]+,\s*Inconnu\s*:\s*[^.<]+?)(?=\s+A noter|$)', txt)
        return m.group(1).strip() if m else ''

    def meta_note(self, pattern):
        if not self.meta:
            return ''
        desc = (((self.meta[1].get('metas') or {}).get('default') or {}).get('description') or '')
        for li in re.findall(r'<li[^>]*>(.*?)</li>', desc, re.S):
            t = ' '.join(re.sub(r'<[^>]+>', ' ', li).replace(' ', ' ').split())
            if re.search(pattern, t, re.I):
                return t
        return ''


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ------------------------------------------------------------------ horaires d'ouverture
def _interval(txt):
    m = re.fullmatch(r'(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})', (txt or '').strip())
    if not m:
        return None
    a = int(m.group(1)) * 60 + int(m.group(2))
    b = int(m.group(3)) * 60 + int(m.group(4))
    return a, b, (b - a) % 1440 or 1440


@skill
def opening_compare(c: Ctx):
    if not c.hours or not _has(c.low, r'holiday', r'férié'):
        return []
    s, head, rows = c.hours
    names = {r['Gare'] for r in rows}
    station = max((nm for nm in names if nm and nm in c.text), key=len, default=None)
    day = next((fr for en, fr in DAYS.items() if en in c.low), None)
    if not station or not day:
        return []
    hit = [r for r in rows if r['Gare'] == station and r['Jour de la semaine'] == day]
    if len(hit) != 1:
        return []
    r = hit[0]
    norm, hol = r['Horaire en jour normal'], r['Horaire en jour férié']
    a, b = _interval(norm), _interval(hol)
    en = next(k for k, v in DAYS.items() if v == day).capitalize()
    loc = f'{s.name}, row Gare="{station}", Jour de la semaine="{day}", columns "Horaire en jour normal" and "Horaire en jour férié"'
    if not a or not b:
        return [Fact(f'The {en} row for {station} gives "{norm}" on a normal day and "{hol or "(blank)"}" on a holiday, so two opening intervals cannot be compared.',
                     s.sid, loc, keep=True)]
    d = b[2] - a[2]
    later_close = (b[1] - a[1]) % 1440
    later_open = (b[0] - a[0]) % 1440
    head_txt = ('No' if d < 0 else 'Yes' if d > 0 else 'No')
    out = [Fact(f'{head_txt}: closing later does not by itself mean a longer opening. On the {en} row, {station} is open {norm} on a normal day '
                f'({hm(a[2])}, {a[2] / 60:.2f} hours) and {hol} on a listed holiday ({hm(b[2])}, {b[2] / 60:.2f} hours).'
                if d <= 0 else
                f'Yes: on the {en} row, {station} is open {norm} on a normal day ({hm(a[2])}, {a[2] / 60:.2f} hours) and {hol} on a listed holiday '
                f'({hm(b[2])}, {b[2] / 60:.2f} hours).', s.sid, loc, must=[f'{a[2] / 60:.2f}', f'{b[2] / 60:.2f}'], keep=True)]
    if d < 0:
        out.append(Fact(f'The holiday interval closes {hm(later_close)} later but also opens {hm(later_open)} later, so it is {hm(-d)} shorter: '
                        f'a difference of {-d} minutes, or {-d / 60:.2f} hours.', s.sid, loc, must=[-d, f'{-d / 60:.2f}'], keep=True))
    elif d > 0:
        out.append(Fact(f'The holiday interval is {hm(d)} longer: a difference of {d} minutes, or {d / 60:.2f} hours.', s.sid, loc, must=[d], keep=True))
    else:
        out.append(Fact('The two intervals have the same length, so the difference is 0 minutes.', s.sid, loc, keep=True))
    return out


# ------------------------------------------------------------------ référentiel des gares
@skill
def station_match(c: Ctx):
    if not c.stations or not c.current or not _has(c.low, r'guid', r'one-to-one', r'only one side'):
        return []
    s, head, rows = c.stations
    nx = c.current
    csv_ids = [r['Id_Gare'] for r in rows]
    xml_ids = [sp['guid'] for sp in nx['stops']]
    a, b = set(csv_ids), set(xml_ids)
    only_x = [sp for sp in nx['stops'] if sp['guid'] not in a]
    only_c = [r for r in rows if r['Id_Gare'] not in b]
    out = [Fact(('No' if only_x or only_c or len(csv_ids) != len(a) else 'Yes')
                + f': matching by station GUID, {n(len(a & b))} GUIDs are shared, {n(len(only_x))} occur only in the XML and {n(len(only_c))} only in the CSV. '
                f'The XML edition {nx["edition"]} has {n(len(xml_ids))} StopPlaces ({n(len(b))} distinct GUIDs) and the passenger-station CSV has '
                f'{n(len(csv_ids))} rows ({n(len(a))} distinct Id_Gare values).', s.sid,
                f'{s.name}, column Id_Gare; {nx["src"].name}, StopPlace/@id (GUID part)', must=[len(a & b), len(only_x), len(only_c)], keep=True)]
    if only_x:
        out.append(Fact(f'The {len(only_x)} StopPlaces without a CSV row are ' + join(f'{sp["name"]} ({sp["guid"]})' for sp in only_x[:10]) + '.',
                        nx['src'].sid, f'{nx["src"].name}, StopPlace elements ' + ', '.join(sp['id'] for sp in only_x[:3]) + (' ...' if len(only_x) > 3 else ''), keep=True))
    multi = [r for r in rows if ';' in (r.get('Code_UIC') or '')]
    if multi:
        out.append(Fact(f'The CSV is also not a field-for-field copy: {len(multi)} of its rows carry two UIC codes in Code_UIC (for example {multi[0]["Nom_Gare"]}: '
                        f'{multi[0]["Code_UIC"]}).', s.sid, f'{s.name}, column Code_UIC, row Nom_Gare="{multi[0]["Nom_Gare"]}"'))
    return out


# ------------------------------------------------------------------ éditions successives
@skill
def edition_diff(c: Ctx):
    if len(c.netex) < 2 or not _has(c.low, r'added', r'disappeared', r'net change'):
        return []
    old, new = c.netex[0], c.netex[-1]
    eo = {e['id']: (sp, e) for sp in old['stops'] for e in sp['eq']}
    en = {e['id']: (sp, e) for sp in new['stops'] for e in sp['eq']}
    add = sorted(set(en) - set(eo))
    gone = sorted(set(eo) - set(en))
    net = len(en) - len(eo)
    out = [Fact(f'Between edition {old["edition"]} ({n(len(eo))} equipment IDs) and edition {new["edition"]} ({n(len(en))} equipment IDs), {len(add)} equipment IDs were added '
                f'and {len(gone)} disappeared, so the net change is {net:+d}.', new['src'].sid,
                f'{old["src"].name} and {new["src"].name}, equipment @id inside StopPlace/equipmentPlaces/EquipmentPlace/placeEquipments',
                must=[len(add), len(gone)], keep=True),
           Fact(f'The net figure of {net:+d} therefore hides {len(add) + len(gone)} separate changes; it is not the number of new installations.',
                new['src'].sid, f'{new["src"].name}, equipment @id', keep=True)]
    if add:
        out.append(Fact('Added: ' + '; '.join(f'{k} ({en[k][1]["type"].replace("Equipment", "").lower()} "{en[k][1]["name"]}", {en[k][0]["name"]})' for k in add[:8]) + '.',
                        new['src'].sid, f'{new["src"].name}, equipment @id ' + ', '.join(add[:3]) + (' ...' if len(add) > 3 else '')))
    if gone:
        out.append(Fact('Disappeared: ' + '; '.join(f'{k} ({eo[k][1]["type"].replace("Equipment", "").lower()} "{eo[k][1]["name"]}", {eo[k][0]["name"]})' for k in gone[:8]) + '.',
                        old['src'].sid, f'{old["src"].name}, equipment @id ' + ', '.join(gone[:3])))
    return out


# ------------------------------------------------------------------ état d'un équipement
def _named_equipment(c, sp):
    best = None
    for e in sp['eq']:
        if e['name'] and e['name'] in c.text and (best is None or len(e['name']) > len(best['name'])):
            best = e
    return best


@skill
def equipment_status(c: Ctx):
    if not c.current or not c.status:
        return []
    sp = c.station()
    if not sp:
        return []
    e = _named_equipment(c, sp)
    if not e:
        return []
    nx = c.current
    st = c.status_of().get(e['id'])
    s = c.status[0]
    allst = Counter(x['status'] for p in nx['stops'] for x in p['eq'])
    kind = {'LiftEquipment': 'lift', 'EscalatorEquipment': 'escalator', 'TravelatorEquipment': 'travelator'}.get(e['type'], 'equipment')
    state = st['Etat de fonctionnement'] if st else None
    legend = c.legend()
    word = {'OK': 'working', 'KO': 'not working', 'INCONNU': 'in an unknown state'}.get((state or '').upper(), state)
    if state and state.upper() != 'OK':
        lead = f'No: the XML "active" status is not enough. The supplied equipment-status CSV records {sp["name"]}\'s {kind} "{e["name"]}" as {state}, i.e. {word}, so it should not be recommended as a working {kind} in this snapshot.'
    elif state:
        lead = f'The supplied equipment-status CSV records {sp["name"]}\'s {kind} "{e["name"]}" as {state}, i.e. {word}.'
    else:
        lead = f'No: the equipment-status CSV has no row for {sp["name"]}\'s {kind} "{e["name"]}", so its working state is not established by the supplied files.'
    out = [Fact(lead, s.sid, f'{s.name}, row Id_equipement={e["id"]}, column "Etat de fonctionnement"', keep=True)]
    if len(allst) == 1:
        v = next(iter(allst))
        out.append(Fact(f'In the XML edition {nx["edition"]}, equipment {e["id"]} carries status="{e["status"]}", but every one of the {n(sum(allst.values()))} equipment items '
                        f'in that file carries status="{v}", so the attribute describes the record, not whether the {kind} is operating.', nx['src'].sid,
                        f'{nx["src"].name}, StopPlace "{sp["name"]}", {e["type"]} @id={e["id"]} @status', must=[sum(allst.values())], keep=True))
    else:
        out.append(Fact(f'In the XML edition {nx["edition"]}, equipment {e["id"]} carries status="{e["status"]}".', nx['src'].sid,
                        f'{nx["src"].name}, StopPlace "{sp["name"]}", {e["type"]} @id={e["id"]} @status'))
    if legend and c.meta:
        note = c.meta_note(r'contractuel')
        when = (((c.meta[1].get('metas') or {}).get('default') or {}).get('data_processed') or '')
        out.append(Fact(f'The status metadata defines the CSV states as "{legend}" (KO means not working)' + (f', and says the state "{note}" (is not contractual for availability)' if note else '')
                        + (f'; this snapshot was processed at {when}.' if when else '.'), c.meta[0].sid, f'{c.meta[0].name}, metas.default.description and metas.default.data_processed',
                        claim=legend, keep=True))
    return out


# ------------------------------------------------------------------ itinéraire sans marche
@skill
def step_free_route(c: Ctx):
    if not c.current or not c.status or not _has(c.low, r'step-free', r'route', r'end-to-end'):
        return []
    sp = c.station()
    if not sp:
        return []
    nx = c.current
    s = c.status[0]
    st = c.status_of()
    flags = sp['flags']
    kinds = Counter(e['type'] for e in sp['eq'])
    states = Counter((e['type'], (st.get(e['id']) or {}).get('Etat de fonctionnement', 'absent')) for e in sp['eq'])
    lifts = [e for e in sp['eq'] if e['type'] == 'LiftEquipment']
    bad_lifts = [e for e in lifts if (st.get(e['id']) or {}).get('Etat de fonctionnement') != 'OK']
    bad_other = [e for e in sp['eq'] if e['type'] != 'LiftEquipment' and (st.get(e['id']) or {}).get('Etat de fonctionnement') != 'OK']
    out = [Fact(f'No: an end-to-end working step-free route to each quay cannot be promised from these files. The XML edition {nx["edition"]} flags {sp["name"]} '
                f'with WheelchairAccess={flags.get("WheelchairAccess")} and StepFreeAccess={flags.get("StepFreeAccess")}, but its MobilityImpairedAccess is '
                f'"{flags.get("MobilityImpairedAccess")}", and those are static station-level attributes, not live equipment states.',
                nx['src'].sid, f'{nx["src"].name}, StopPlace @id={sp["id"]}, AccessibilityAssessment', keep=True)]
    lift_txt = join(f'"{e["name"]}" ({e["desc"]}) is {(st.get(e["id"]) or {}).get("Etat de fonctionnement", "absent from the CSV")}' for e in bad_lifts)
    out.append(Fact(f'The equipment-status CSV marks {len(bad_lifts)} of the station\'s {len(lifts)} lifts as not OK: {lift_txt}'
                    + (f'; {len(bad_other)} of its {sum(kinds.values()) - len(lifts)} escalators or travelators are also not OK' if bad_other else '') + '.',
                    s.sid, f'{s.name}, rows with Id_Gare={sp["guid"]} (' + ', '.join(f'Id_equipement={e["id"]}' for e in bad_lifts[:3]) + ')',
                    must=[len(bad_lifts), len(lifts)], keep=True))
    # quais nommés dans la description des ascenseurs
    quay_names = [q['name'] for q in sp['quays']]
    served = {q: [e for e in lifts if re.search(r'\b' + re.escape(re.sub(r'^Voie\s+', '', q)) + r'\b', e['desc'])] for q in quay_names}
    only_ko = [q for q, ls in served.items() if ls and all((st.get(e['id']) or {}).get('Etat de fonctionnement') != 'OK' for e in ls)]
    if only_ko:
        out.append(Fact(f'For {join(only_ko)}, the only lift whose description names {"it" if len(only_ko) == 1 else "them"} is not OK.', s.sid,
                        f'{s.name}, column Localisation and "Etat de fonctionnement" for the lifts of Id_Gare={sp["guid"]}', keep=True))
    same = [q for q in sp['quays'] if q['lon'] == f'{sp["lon"]}'.rstrip('0').rstrip('.') or (q['lon'] and float(q['lon']) == sp['lon'] and float(q['lat']) == sp['lat'])]
    if sp['quays'] and len(same) == len(sp['quays']):
        dists = [vincenty(sp['lat'], sp['lon'], e['lat'], e['lon']) for e in lifts if e['lat'] is not None]
        out.append(Fact(f'The geometry cannot close that gap: all {len(sp["quays"])} quays ({join(quay_names)}) are placed at the station centroid '
                        f'({sp["lat"]}, {sp["lon"]}), with the description "{sp["quays"][0]["desc"]}", so equipment positions cannot be tied to a particular quay'
                        + (f' (the lifts lie {min(dists):.2f} to {max(dists):.2f} m from that centroid)' if dists else '')
                        + (', and the file contains no path links describing a route.' if nx['links'] == 0 else '.'),
                        nx['src'].sid, f'{nx["src"].name}, StopPlace "{sp["name"]}", quays/Quay/Centroid and Description', keep=True))
    note = c.meta_note(r'contractuel')
    if note and c.meta:
        out.append(Fact(f'The status metadata also says the state is updated hourly and "{note}".', c.meta[0].sid, f'{c.meta[0].name}, metas.default.description',
                        claim=note, kind='doc'))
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
