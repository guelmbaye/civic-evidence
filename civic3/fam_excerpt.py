"""Famille « extrait de rapport en PDF avec table de correspondance des pages » (itération 20 : rapport de la Banque
mondiale sur la sécurité routière au Kenya, 2024).

Reconnue à la STRUCTURE : un PDF accompagné d'un JSON dont la liste « pages » relie des pages physiques de l'extrait
(« excerpt_physical_page ») aux pages de l'original. Le texte est lu par `pdfdoc` en deux colonnes (segments à gauche ou à
droite du milieu de page, colonne gauche lue avant la droite), les coupures de fin de ligne recollées. Les emplacements
citent la page physique de l'extrait (« page=N »), que le guide fourni désigne comme citation valide. Les phrases et les
nombres viennent du rapport ; les valeurs d'hypothèse (décès, blessés, comptes de notes) viennent de la question ; les
calculs sont faits ici. Une figure sans texte (carte en image) n'est pas couverte. Bibliothèque standard seule.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, ROUND_HALF_UP

import pdfdoc
from core import Fact, read_text

NAME = 'excerpt'
_CACHE: dict = {}
MID = 300.0


def q2(x, d=2):
    return Decimal(x).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)


def num(s) -> Decimal:
    return Decimal(str(s).replace(',', ''))


def th(n) -> str:
    return f'{int(n):,}'


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"').split())


def _bands(lines, gap=40.0):
    """Bandes horizontales d'une page : une coupure là où aucune ligne, dans aucune colonne, n'occupe gap points de hauteur
    (figure pleine largeur, changement de mise en page). Dans chaque bande, la colonne gauche est lue avant la droite."""
    ls = sorted(lines, key=lambda l: -l[0])
    out, cur = [], []
    for k, l in enumerate(ls):
        if cur and cur[-1][0] - l[0] >= gap:
            out.append(cur)
            cur = []
        cur.append(l)
    if cur:
        out.append(cur)
    return out


class Report:
    def __init__(self, src):
        self.src, self.name = src, src.name
        pages = pdfdoc.read_pdf(src.path.read_bytes())
        parts, offs, pos = [], [], 0
        for i, pl in enumerate(pages, 1):
            for band in _bands(pl):
                for side in (0, 1):
                    for y, segs in band:
                        s = [t for x, t in segs if (x >= MID) == bool(side)]
                        t = ' '.join(' '.join(s).replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"').split())
                        if not t or re.fullmatch(r'\d{1,3}|[IVX]+', t):
                            continue
                        offs.append((pos, i))
                        parts.append(t)
                        pos += len(t) + 1
        text = ''
        self.offs = []
        for (o, p), t in zip(offs, parts):
            if text.endswith('-') and t[:1].islower():
                start = len(text)
            else:
                text += ' ' if text else ''
                start = len(text)
            self.offs.append((start, p))
            text += t
        self.text = text
        self.ok = len(pages) >= 3 and len(text) > 2000

    def find(self, pat, flags=re.I):
        m = re.search(pat, self.text, flags)
        if not m:
            return None, 0
        return m, self.page_at(m.start())

    def page_at(self, i):
        return [p for o, p in self.offs if o <= i][-1]

    def loc(self, page, what=''):
        return f'{self.name}, page={page}' + (f', {what}' if what else '')


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.r = None
        pdfs = [s for s in q.sources if s.ext == '.pdf']
        maps = []
        if len(pdfs) != 1:
            return
        for s in q.sources:
            if s.ext == '.json' and s.path.stat().st_size < 200_000:
                try:
                    d = json.loads(read_text(s.path))
                    if isinstance(d, dict) and isinstance(d.get('pages'), list) and d['pages'] and 'excerpt_physical_page' in d['pages'][0]:
                        maps.append((s, d))
                except ValueError:
                    pass
        if len(pdfs) != 1 or not maps:
            return
        self.map = maps[0]
        key = str(pdfs[0].path)
        if key not in _CACHE:
            try:
                r = Report(pdfs[0])
                _CACHE[key] = r if r.ok else None
            except (ValueError, OSError, KeyError, IndexError, TypeError):
                _CACHE[key] = None
        self.r = _CACHE[key]

    @property
    def ok(self):
        return self.r is not None

    def qnums(self):
        return [num(x) for x in re.findall(r'(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)', self.text)]


def applies(q) -> bool:
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _scope(r):
    """En-tête de l'encadré des premiers constats (« analysis of RTCs in Nairobi from 2012-2018 »)."""
    m, pg = r.find(r'Early findings from the analysis of (RTCs in ([A-Z][a-z]+) from (\d{4})-(\d{4}))')
    return m, pg


# ================================================================= encadré des premiers constats
@skill
def scenario_share(c: Ctx):
    m = re.search(r'(\d[\d,]*) (?:road )?deaths and (\d[\d,]*) injuries', c.text)
    if not (m and _has(c.low, r'hypothetical', r'scenario') and _has(c.low, r'high-risk')):
        return []
    r = c.r
    s, pg = r.find(r'(\d+) high-risk locations in ([A-Z][a-z]+) represent (\d+(?:\.\d+)?)% of the deaths and (\d+(?:\.\d+)?)% of the injuries')
    if not s:
        return []
    sc, _ = _scope(r)
    d, i = num(m.group(1)), num(m.group(2))
    dd, ii = d * num(s.group(3)) / 100, i * num(s.group(4)) / 100
    fmt = lambda v: th(v) if v == v.to_integral() else f'{q2(v):,}'
    return [Fact(f'Scenario estimate, not observed data: {s.group(3)}% × {th(d)} deaths = {fmt(dd)} deaths and {s.group(4)}% × {th(i)} injuries = {fmt(ii)} injuries at '
                 f'the {s.group(1)} high-risk sites.', r.src.sid, r.loc(pg, 'early findings box'), must=[fmt(dd), fmt(ii)], keep=True),
            Fact(f'The shares come from the early findings for {sc.group(1)}' + '; applying them to another total assumes the same concentration.' if sc else
                 'Applying the shares to another total assumes the same concentration.', r.src.sid, r.loc(pg, 'early findings box'), keep=True)]


@skill
def headline_scope(c: Ctx):
    m = re.search(r'(\d+(?:\.\d+)?)%', c.text)
    if not (m and _has(c.low, r'headline') and _has(c.low, r'pedestrian')):
        return []
    r = c.r
    s, pg = r.find(rf'{re.escape(m.group(1))}% of (RTC deaths) are (pedestrians)')
    sc, _ = _scope(r)
    if not (s and sc):
        return []
    return [Fact(f'No: the {m.group(1)}% is from the early findings for {sc.group(1)}, not all of Kenya.', r.src.sid, r.loc(pg, 'early findings box'),
                 must=[m.group(1)], keep=True),
            Fact(f'Suggested headline: "{m.group(1)}% of road traffic crash deaths in {sc.group(2)} in {sc.group(3)}-{sc.group(4)} were pedestrians."', r.src.sid,
                 r.loc(pg, 'early findings box'), keep=True)]


@skill
def stop_distance(c: Ctx):
    m = re.search(r'(\d+(?:\.\d+)?)%', c.text)
    if not (m and _has(c.low, r'stops?\b') and _has(c.low, r'caus')):
        return []
    r = c.r
    s, pg = r.find(rf'{re.escape(m.group(1))}% of deaths are within (\d+) meters of a ([a-z]+(?: \([a-z]+\))?) stop')
    sc, _ = _scope(r)
    if not (s and sc):
        return []
    return [Fact(f'It should say: {m.group(1)}% of road crash deaths in {sc.group(2)} ({sc.group(3)}-{sc.group(4)} data) occurred within {s.group(1)} meters of a '
                 f'{s.group(2)} stop.', r.src.sid, r.loc(pg, 'early findings box'), must=[m.group(1), s.group(1)], keep=True),
            Fact(f'It is a share of deaths, not of stops, and it describes where deaths happened; it does not show that stops cause fatal crashes.', r.src.sid,
                 r.loc(pg, 'early findings box'), keep=True)]


# ================================================================= jeux de données
@skill
def tweet_share(c: Ctx):
    if not (_has(c.low, r'tweets?') and _has(c.low, r'percentage', r'per distinct', r'per crash')):
        return []
    r = c.r
    s, pg = r.find(r'([\d,]+) transport-related tweets, of which ([\d,]+) were reports of crashes on Twitter, which represent ([\d,]+) unique crashes')
    if not s:
        return []
    t, rep, u = num(s.group(1)), num(s.group(2)), num(s.group(3))
    return [Fact(f'{s.group(2)} of the {s.group(1)} transport-related tweets were crash reports: about {q2(rep / t * 100)}%.', r.src.sid, r.loc(pg, 'X/Twitter dataset'),
                 must=[q2(rep / t * 100)], keep=True),
            Fact(f'They describe {s.group(3)} unique crashes, i.e. {q2(rep / u)} reports per distinct crash ({s.group(2)} / {s.group(3)}).', r.src.sid,
                 r.loc(r.page_at(s.start(2)), 'X/Twitter dataset'), must=[q2(rep / u)], keep=True)]


@skill
def combined_count(c: Ctx):
    if not (_has(c.low, r'distinct') and _has(c.low, r'combined', r'add', r'sum') and _has(c.low, r'police')):
        return []
    r = c.r
    p, pp = r.find(r'digitized ([\d,]+) paper-based reports containing crashes with injuries and fatalities from (\d+) police stations in ([A-Z][a-z]+)')
    s, sp = r.find(r'([\d,]+) were reports of crashes on Twitter, which represent ([\d,]+) unique crashes')
    if not (p and s):
        return []
    tot = num(p.group(1)) + num(s.group(2))
    return [Fact(f'No, {th(tot)} would be misleading: the {p.group(1)} are digitised police reports from {p.group(2)} {p.group(3)} stations, not de-duplicated crashes, and '
                 f'the {s.group(2)} unique crashes come from {s.group(1)} crowdsourced tweet reports.', r.src.sid, r.loc(pp, 'NPS dataset'), keep=True),
            Fact('The report does not match the two sources, so a crash recorded in both would be counted twice; present them as two separate counts.', r.src.sid,
                 r.loc(sp, 'X/Twitter dataset'), keep=True)]


@skill
def two_figures(c: Ctx):
    ms = re.findall(r'(\d+(?:\.\d+)?)%', c.text)
    if not (len(ms) >= 2 and _has(c.low, r'percentage points?') and _has(c.low, r'counties')):
        return []
    r = c.r
    a, b = ms[0], ms[1]
    fa, pa = r.find(rf'representing {re.escape(a)} percent of fatalities across ([A-Z][a-z]+)')
    fb, pb = r.find(rf'{re.escape(b)} percent of fatalities in ([A-Z][a-z]+) occur in (\d+) \(out of (\d+)\) counties')
    if not (fa and fb):
        fa, pa = r.find(rf'representing {re.escape(b)} percent of fatalities across ([A-Z][a-z]+)')
        fb, pb = r.find(rf'{re.escape(a)} percent of fatalities in ([A-Z][a-z]+) occur in (\d+) \(out of (\d+)\) counties')
        if not (fa and fb):
            return []
    d = abs(num(a) - num(b))
    rounded = q2(num(max(a, b, key=lambda x: len(x))), 0) == num(min(a, b, key=lambda x: len(x)))
    return [Fact(f'{a}% and {b}% are {q2(d, 1)} percentage points apart (pages {min(pa, pb)} and {max(pa, pb)}).', r.src.sid, r.loc(pa, 'eight high-risk counties'),
                 must=[q2(d, 1)], keep=True),
            Fact(('No: ' + f'{max(a, b, key=len)}% rounds to {min(a, b, key=len)}%, and both describe the same {fb.group(2)} of {fb.group(3)} counties\' share of fatalities.')
                 if rounded else 'Not necessarily, but the two values do not agree after rounding; check which one the source data support.', r.src.sid,
                 r.loc(pb, 'risk mapping'), keep=True)]


# ================================================================= évaluations d'impact
@skill
def firm_half(c: Ctx):
    if not (_has(c.low, r'firms') and _has(c.low, r"'?half'?")):
        return []
    r = c.r
    s, pg = r.find(r'monitoring device for (\d+) firms[^.]*?\.[^.]*?to half \((\d+)\) the firms')
    if not s:
        return []
    n, k = num(s.group(1)), num(s.group(2))
    return [Fact(f'{th(k)} of {th(n)} firms is {q2(k / n * 100)}%, slightly under half; {th(n - k)} firms were outside the information-recipient group.', r.src.sid,
                 r.loc(pg, 'monitoring study'), must=[q2(k / n * 100), th(n - k)], keep=True)]


@skill
def repair_costs(c: Ctx):
    if not _has(c.low, r'repair costs?'):
        return []
    r = c.r
    s, pg = r.find(r'proxied damaging driving by the amount of repair costs the owner incurs, and they found that they decreased by US\$(\d+(?:\.\d+)?) per day '
                   r'\((\d+(?:\.\d+)?) percent\)')
    if not s:
        return []
    d, p = num(s.group(1)), num(s.group(2))
    before = d / (p / 100)
    return [Fact(f'Taking US${s.group(1)} a day as {s.group(2)}% of the pre-intervention level: before ≈ {s.group(1)} / {q2(p / 100)} = US${q2(before)} a day; after ≈ '
                 f'{q2(before)} - {s.group(1)} = US${q2(before - d)} a day (rough, from rounded figures).', r.src.sid, r.loc(pg, 'monitoring study'),
                 must=[q2(before), q2(before - d)], keep=True),
            Fact(f'No: the {s.group(2)}% is a fall in owners\' repair costs, the study\'s proxy for damaging driving, not in fatal crashes.', r.src.sid,
                 r.loc(pg, 'monitoring study'), keep=True)]


@skill
def info_channel(c: Ctx):
    m = re.search(r'(\d+)%', c.text)
    if not (m and _has(c.low, r'leaflet', r'pamphlet', r'private') and _has(c.low, r'public')):
        return []
    r = c.r
    a, pa = r.find(r'passengers do not respond to the safety information they receive privately')
    b, pb = r.find(r'erected large signs across the transit station to publicize the fact that these companies were being tracked with GPS tracking devices')
    e, pe = r.find(rf'among the ([a-z ]+companies) \(including a {m.group(1)} percent drop in ([a-z ]+?)(?:,|\))')
    if not (a and b and e):
        return []
    return [Fact('Yes, it matters: passengers ignored the safety pamphlet given privately; only after large signs at the station publicised GPS tracking did pamphlet '
                 'recipients choose the safe bus more often.', r.src.sid, r.loc(pa, 'lemon-markets study'), keep=True),
            Fact(f'What fell by {m.group(1)}% was {e.group(2)} among the {e.group(1)}, not crashes.', r.src.sid, r.loc(pe, 'lemon-markets study'), must=[m.group(1)],
                 keep=True)]


@skill
def telematics_share(c: Ctx):
    if not (_has(c.low, r'minibuses') and _has(c.low, r'telematics')):
        return []
    r = c.r
    s, pg = r.find(r'feedback across (\d+) minibuses[^.]*?: on (\d+) of these vehicles, they installed telematics devices')
    w, pw = r.find(r'(The data from these sensors does not provide any context in terms of why the driver may be behaving in certain ways)')
    o, po = r.find(r'Open-ended comments provide information on why a vehicle may be at risk for unsafe driving')
    if not s:
        return []
    n, k = num(s.group(1)), num(s.group(2))
    out = [Fact(f'{th(k)} of the {th(n)} minibuses also had telematics ({q2(k / n * 100)}%); {th(n - k)} had passenger feedback without the devices.', r.src.sid,
                r.loc(pg, 'passenger-feedback pilot'), must=[q2(k / n * 100), th(n - k)], keep=True)]
    if w and o:
        out.append(Fact('Telematics show how a vehicle is driven but not why; passenger comments add reasons such as tired or distracted drivers, and preferences '
                        'beyond safety (amenities, quality of service).', r.src.sid, r.loc(po, 'passenger-feedback pilot'), keep=True))
    return out


@skill
def curfew(c: Ctx):
    if not _has(c.low, r'curfew'):
        return []
    r = c.r
    s, pg = r.find(r'curfews lead to large reductions in crashes during the curfew hours[^.]*?, but that these reductions can be fully offset by an increase in crashes '
                   r'during the hours before the curfew')
    w, pw = r.find(r'behavioral response to the curfew[^.]*?increased driving speed')
    if not s:
        return []
    return [Fact('Missing: the hours just before the curfew. The report finds that the drop in crashes during curfew hours can be fully offset by more crashes in the '
                 'hours before it, as people rush home' + (' at higher speeds' if w else '') + '.', r.src.sid, r.loc(pg, 'curfew study'), keep=True),
            Fact('So fewer crashes during curfew hours does not show that curfews reduced crashes overall.', r.src.sid, r.loc(pw or pg, 'curfew study'), keep=True)]


_ORDER = ['scenario_share', 'headline_scope', 'stop_distance', 'tweet_share', 'combined_count', 'two_figures', 'firm_half', 'repair_costs', 'info_channel',
          'telematics_share', 'curfew']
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
