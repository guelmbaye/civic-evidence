"""Famille « rapport d'activité technique en PDF » (itération 18 : rapport annuel PVGIS 2024 du JRC).

Reconnue à la STRUCTURE : un PDF seul dont la table des matières (titres numérotés suivis de points de conduite) se
retrouve dans le corps du texte. Les sections sont délimitées par leurs titres ; les tableaux « Table 1 » (comptes par
année) et « Table 2 » (ancienne et nouvelle version côte à côte) sont relus par position des colonnes. Les emplacements
citent la page PHYSIQUE du PDF (« page=N », numéro d'ordre de la page, comme la baseline), comme le demande le contexte. Les valeurs citées par la
question (pourcentages, distances, versions, jeu de données) sont lues dans la question ; les nombres, dates et phrases
viennent du rapport ; les calculs (parts, écarts, durées) sont faits ici. Bibliothèque standard seule.
"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

import pdfdoc
from core import Fact

NAME = 'pvgis'
_CACHE: dict = {}


def dec(x, d=2) -> str:
    return str(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP))


def sgn(x, d=2) -> str:
    s = dec(x, d)
    return s if s.startswith('-') else '+' + s


def num(s: str) -> float:
    return float(str(s).replace(',', ''))


def low(s) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


def clean(t: str) -> str:
    t = ' '.join(t.replace('­', '').split())
    return re.sub(r'(\w) -(\d)', r'\1-\2', t)


def qty(s: str) -> float:
    """« 819 million », « 1 billion » -> millions."""
    m = re.match(r'([\d.,]+)\s*(million|billion)', s.strip(), re.I)
    return num(m.group(1)) * (1000 if m.group(2).lower() == 'billion' else 1)


def word(v: float) -> str:
    return f'{v / 1000:g} billion' if v >= 1000 and v % 1000 == 0 else f'{v:g} million'


_LEADER = re.compile(r'^(?:(\d+(?:\.\d+)*)\s+)?(\S.*?)\s*\.{3,}\s*(\d+)?$')


class Report:
    def __init__(self, src):
        self.src, self.name = src, src.name
        pages = pdfdoc.read_pdf(src.path.read_bytes())
        self.L = []                                     # (page physique, y, texte, segments)
        for i, pl in enumerate(pages, 1):
            for y, segs in pl:
                t = clean(' '.join(s for _, s in segs))
                if t:
                    self.L.append((i, y, t, segs))
        toc, toc_pages = [], set()
        for p, y, t, _ in self.L:
            m = _LEADER.match(t)
            if m and re.search(r'\.{6,}', t):
                toc_pages.add(p)
                toc.append((m.group(1) or '', m.group(2).strip()))
        self.toc = toc
        want = {low(f'{n} {ti}'.strip()): (n, ti) for n, ti in toc if not re.match(r'(Figure|Table|Annex)\b', ti)}
        self.heads, seen = [], set()
        for k, (p, y, t, _) in enumerate(self.L):
            key = low(t)
            if p not in toc_pages and key in want and key not in seen:
                seen.add(key)
                self.heads.append((k,) + want[key])
        self.body = [k for k, (p, *_r) in enumerate(self.L) if p not in toc_pages]
        self.ok = sum(1 for n, _ in toc if n) >= 5 and len(self.heads) >= 5

    # ------------------------------------------------------------ texte
    def span(self, a, b):
        parts, offs, pos = [], [], 0
        for k in range(a, b):
            p, y, t, _ = self.L[k]
            if re.fullmatch(r'\d{1,3}', t):
                continue                                  # numéro de page imprimé
            offs.append((pos, p))
            parts.append(t)
            pos += len(t) + 1
        return ' '.join(parts), offs

    def section(self, pat):
        """(numéro, titre, début, fin) de la première section dont le titre (ou le numéro exact) correspond."""
        hs = sorted(self.heads)
        for exact in (True, False):
            for i, (k, n, ti) in enumerate(hs):
                if (n == pat) if exact else (not re.fullmatch(r'[\d.]+', pat) and re.search(pat, ti, re.I)):
                    end = hs[i + 1][0] if i + 1 < len(hs) else len(self.L)
                    return n, ti, k + 1, end
        return None

    def find(self, pat, sec=None, flags=re.I):
        """(correspondance, page physique, libellé de section) ; recherche dans une section ou dans tout le corps."""
        if sec:
            s = self.section(sec)
            if not s:
                return None, 0, ''
            ranges = [(s[2], s[3], s)]
        else:
            hs = sorted(self.heads)
            ranges = [(hs[i][0] + 1, hs[i + 1][0] if i + 1 < len(hs) else len(self.L), (hs[i][1], hs[i][2], 0, 0)) for i in range(len(hs))]
        for a, b, s in ranges:
            txt, offs = self.span(a, b)
            m = re.search(pat, txt, flags)
            if m:
                page = [p for o, p in offs if o <= m.start()][-1]
                return m, page, s[0] or s[1]
        return None, 0, ''

    def loc(self, page, label=''):
        return f'{self.name}, page={page}' + (f', {label}' if label else '')

    def sloc(self, page, secnum):
        return self.loc(page, f'section {secnum}' if secnum and secnum[0].isdigit() else secnum)

    # ------------------------------------------------------------ tableaux
    def caption(self, n):
        for k in self.body:
            if re.match(rf'Table {n}\s+[A-Z][a-z]', self.L[k][2]):
                return k
        return None

    def table_counts(self, n):
        """Tableau de comptes : {libellé: {année: texte}}, page."""
        k = self.caption(n)
        if k is None:
            return None, 0
        rows, years = {}, None
        for j in range(k + 1, min(k + 60, len(self.L))):
            p, y, t, segs = self.L[j]
            if t.startswith('Source:') or (years and p != self.L[k][0]):
                break
            cells = [(x, s.strip()) for x, s in segs if s.strip()]
            if not years:
                if len(cells) > 2 and all(re.fullmatch(r'(19|20)\d\d', s) for _, s in cells[1:]):
                    years = [(x, s) for x, s in cells[1:]]
                continue
            rows[cells[0][1]] = {min(years, key=lambda c: abs(c[0] - x))[1]: s for x, s in cells[1:]}
        return rows, self.L[k][0]

    def table_versions(self, n):
        """Tableau « ancienne / nouvelle version » : blocs {nom, nouveau, attributs, libellé}, entêtes, page."""
        k = self.caption(n)
        if k is None:
            return None
        head, items = None, []
        for j in range(k + 1, min(k + 120, len(self.L))):
            p, y, t, segs = self.L[j]
            if t.startswith('Source:'):
                break
            if head is None:
                if len(segs) >= 3:
                    head = [s for _, s in segs]
                continue
            items.append((y, segs))
        xs = sorted({round(x, 1) for _, segs in items for x, s in segs if s.startswith('Time frame')})
        if not head or len(xs) < 2:
            return None
        x_old, x_new = xs[0], xs[-1]
        blocks, labels = [], []
        for y, segs in items:
            for x, s in segs:
                s = s.strip()
                if x < x_old - 3:
                    labels.append((y, s))
                    continue
                col = 'old' if x < (x_old + x_new) / 2 else 'new'
                m = re.match(r'(Time frame|Temporal resolution|Spatial resolution|Spatial extent|Sea|Temperature downscaling):\s*(.*)$', s)
                if m and blocks:
                    blocks[-1]['attrs'].setdefault(m.group(1), {})[col] = m.group(2)
                elif col == 'old' and not m:
                    blocks.append({'name': s, 'new': '', 'y': y, 'attrs': {}, 'label': ''})
                elif col == 'new' and blocks and not blocks[-1]['new'] and abs(blocks[-1]['y'] - y) < 2:
                    blocks[-1]['new'] = s
        for i, b in enumerate(blocks):
            lo = blocks[i + 1]['y'] if i + 1 < len(blocks) else -1e9
            b['label'] = ' '.join(s for y, s in labels if lo < y <= b['y'] + 8)
        return {'blocks': blocks, 'old': re.sub(r'\s*\(.*\)$', '', head[1]), 'new': re.sub(r'\s*\(.*\)$', '', head[2]), 'page': self.L[k][0]}

    def radiation(self, t2, kind):
        for b in t2['blocks']:
            if re.search(r'solar radiation', b['label'], re.I) and re.search(kind, b['label'], re.I) and 'Time frame' in b['attrs']:
                return b
        return None


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.r = None
        pdfs = [s for s in q.sources if s.ext == '.pdf']
        if len(pdfs) != 1 or len(q.sources) != 1:
            return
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


def applies(q) -> bool:
    # la famille ne couvre que les questions qu'un outil sait traiter : les autres gardent la baseline
    return Ctx(q).ok and bool(facts_for(q)[0])


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


_Q = r'([\d.,]+ (?:million|billion))'


def _traffic(r):
    """Section « accès internet » : (année, requêtes, visiteurs), page, section, (année précédente, requêtes, visiteurs)."""
    m, pg, s = r.find(rf'In (\d{{4}}), \w+ has had {_Q} hits[^.]*? and {_Q} unique visitors')
    if not m:
        return None, 0, '', None
    m2, _, _ = r.find(r'went (?:down|up) from ' + _Q + r' and (?:down|up) from ' + _Q + r'(?: in number of visitors\s*in (\d{4}))?', s if s[:1].isdigit() else None)
    prev = (m2.group(3) or str(int(m.group(1)) - 1), m2.group(1), m2.group(2)) if m2 else None
    return (m.group(1), m.group(2), m.group(3)), pg, s, prev


# ================================================================= diffusion et versions
@skill
def two_totals(c: Ctx):
    if not (_has(c.low, r'two different', r'both pairs') and _has(c.low, r'conclusion')):
        return []
    r = c.r
    m, pg, s, _ = _traffic(r)
    m2, pg2, s2 = r.find(rf'with {_Q} hits \(total requests\) and {_Q} unique visitors( up to \w+ \d{{4}})?', 'conclusion')
    if not (m and m2):
        return []
    return [Fact(f'Section {s} ({r.section(s)[1]}) gives {m[1]} hits and {m[2]} unique visitors for {m[0]}; section {s2} ({r.section(s2)[1]}) '
                 f'gives {m2.group(1)} hits and {m2.group(2)} unique visitors{m2.group(3) or ""}.', r.src.sid, r.sloc(pg, s),
                 must=[m[1], m[2], m2.group(1), m2.group(2)], keep=True),
            Fact('No: the PDF does not explain the difference or say which pair is correct, so it does not settle the question.', r.src.sid, r.sloc(pg2, s2), keep=True)]


@skill
def share_change(c: Ctx):
    m = re.search(r'from (\d+(?:\.\d+)?)% to (\d+(?:\.\d+)?)%', c.low)
    if not (m and _has(c.low, r'percentage points?')):
        return []
    a, b = m.group(1), m.group(2)
    r = c.r
    hit, pg, s = r.find(rf'([^.]*\b{re.escape(b)}%[^.]*\b{re.escape(a)}%[^.]*)')
    if not hit:
        return []
    sent = hit.group(1)
    reg = re.search(r'\bin ([A-Z][a-z]+(?: [A-Z][a-z]+)?)', sent)
    region = reg.group(1) if reg else 'the region'
    fig, _, _ = r.find(r'Figure (\d+) shows the information available in terms of geographic source of (?:\w+ )?visitors')
    pp, rel = num(b) - num(a), (num(b) - num(a)) / num(a) * 100
    how = 'fell' if pp < 0 else 'rose'
    ip = 'by IP address' if re.search(r'\bIPs?\b', sent) else 'by origin'
    return [Fact(f'The share of PVGIS visitors from {region} ({ip}) {how} from {a}% to {b}%: {"a drop" if pp < 0 else "a rise"} of {dec(abs(pp), 0)} percentage points and a relative change of '
                 f'{sgn(rel)}% (({b} - {a}) / {a}).', r.src.sid, r.sloc(pg, s), must=[dec(abs(pp), 0), dec(rel)], keep=True),
            Fact(f'This is the report\'s web-traffic measure (geographic source of visitors' + (f', Figure {fig.group(1)}' if fig else '') +
                 f'), not the share of {region}\'s citizens using solar.', r.src.sid, r.sloc(pg, s), keep=True)]


@skill
def year_change(c: Ctx):
    if not (_has(c.low, r'percentage changes?') and _has(c.low, r'requests') and _has(c.low, r'visitors')):
        return []
    r = c.r
    m, pg, s, m2 = _traffic(r)
    if not (m and m2):
        return []
    h1, v1, h0, v0 = qty(m[1]), qty(m[2]), qty(m2[1]), qty(m2[2])
    dh, dv = (h1 - h0) / h0 * 100, (v1 - v0) / v0 * 100
    word_ = lambda d: 'fell' if d < 0 else 'rose'
    same = (dh < 0) == (dv < 0)
    return [Fact(f'Section {s}: requests (hits) {word_(dh)} from {word(h0)} in {m2[0]} to {m[1]} in {m[0]}, {sgn(dh)}%; unique visitors {word_(dv)} from '
                 f'{word(v0)} to {m[2]}, {sgn(dv)}%.', r.src.sid, r.sloc(pg, s), must=[dec(dh), dec(dv)], keep=True),
            Fact('Yes: both moved in the same direction.' if same else 'No: they moved in opposite directions, requests down and unique visitors up.'
                 if dh < 0 else 'No: they moved in opposite directions, requests up and unique visitors down.', r.src.sid, r.sloc(pg, s), keep=True)]


@skill
def unique_people(c: Ctx):
    if not (_has(c.low, r'different people', r'distinct people', r'individual people') or (_has(c.low, r'footnote') and _has(c.low, r'million'))):
        return []
    r = c.r
    m, pg, s, _ = _traffic(r)
    fn, fpg, _ = r.find(r'(\d+)\s+Unique visitors refer to ([^.]+)\.')
    if not (m and fn):
        return []
    deb = bool(r.find(r'definition\s.{0,12}debatable')[0])
    m2, pg2, s2 = r.find(rf'and {_Q} unique visitors', 'conclusion')
    out = [Fact(f'No: section {s} counts {m[2]} unique visitors, and footnote {fn.group(1)} defines them as {fn.group(2)}'
                + ('; the report calls this definition debatable' if deb else '') + '. Repeat visits on different days and web crawlers count, so it is not a '
                'number of different people.', r.src.sid, r.loc(fpg, f'footnote {fn.group(1)}'), must=[m[2]], keep=True)]
    if m2 and m2.group(1) != m[2]:
        out.append(Fact(f'The conclusions give {m2.group(1)} unique visitors for the same year.', r.src.sid, r.sloc(pg2, s2), must=[m2.group(1)], keep=True))
    return out


@skill
def email_share(c: Ctx):
    m = re.search(r'\b(\w+) row\b', c.text)
    if not (m and _has(c.low, r'e-?mails?') and _has(c.low, r'share')):
        return []
    r = c.r
    rows, pg = r.table_counts(1)
    if not rows:
        return []
    yr = (re.findall(r'\b(20\d\d)\b', c.text) or [''])[-1]
    row = next((k for k in rows if k.lower() == m.group(1).lower()), None)
    tot = next((k for k in rows if k.lower() == 'total'), None)
    if not (row and tot and yr in rows[row] and yr in rows[tot]):
        return []
    a, n = int(rows[row][yr]), int(rows[tot][yr])
    pend = next((k for k in rows if re.search(r'pending', k, re.I)), None)
    frac, fpg, _ = r.find(rf'for {yr} only a fraction of the e-?mails were sorted by subject')
    out = [Fact(f'{a} of the {n} emails in {yr} are in the {row} row of Table 1: {dec(a / n * 100)}%.', r.src.sid, r.loc(pg, f'Table 1, {row} {yr}'),
                must=[str(a), str(n), dec(a / n * 100)], keep=True)]
    out.append(Fact(f'No: these are mailbox requests, not service users' + (f', and only a fraction of the {yr} emails were sorted by subject' if frac else '')
                    + (f' ({rows[pend][yr]} still {pend.split("(")[-1].rstrip(")")})' if pend and yr in rows[pend] else '') + f', so {row} questions may also sit in other rows.', r.src.sid, r.loc(fpg or pg, 'section 3.2' if frac else f'Table 1, Total {yr}'), keep=True))
    return out


@skill
def data_volume(c: Ctx):
    if not (re.search(r'\btb\b', c.low) and _has(c.low, r'contradiction', r'monthly')):
        return []
    r = c.r
    m, pg, s = r.find(r'In (\d{4}), ([\d.]+) TB of data were provided on average monthly[^.]*?total of ([\d.]+) TB')
    if not m:
        return []
    cav, cpg, _ = r.find(r'Figure (\d+) shows the monthly volume of data[^.]*\. Please note that the way this is measured has varied[^.]*?rather than to draw '
                         r'conclusions of variations over time')
    y12 = num(m.group(2)) * 12
    out = [Fact(f'No contradiction: {m.group(2)} TB × 12 months = {y12:g} TB, which {"matches" if f"{y12:g}" == m.group(3) else "rounds to"} the reported {m.group(3)} TB for {m.group(1)}; the monthly figure '
                'is the annual total spread over the year.', r.src.sid, r.sloc(pg, s), must=[f'{y12:g}', m.group(3)], keep=True)]
    if cav:
        out.append(Fact(f'No: the report says the measurement method varied over the period, so Figure {cav.group(1)} only gives a broad idea of data volume and '
                        'is not a basis for conclusions about change over time.', r.src.sid, r.sloc(cpg, s), keep=True))
    return out


@skill
def release(c: Ctx):
    v = re.search(r'pvgis (\d+(?:\.\d+)+)', c.low)
    if not (v and _has(c.low, r'come out', r'released?\b', r'release date') and _has(c.low, r'data year', r'latest year')):
        return []
    r = c.r
    m, pg, s = r.find(rf'PVGIS {re.escape(v.group(1))} was released on (\d{{1,2}} \w+ \d{{4}})')
    y, ypg, ys = r.find(r'up to the year (\d{4})', s)
    if not (m and y):
        return []
    cov, cpg, cs = r.find(r'coverage is now (\d{4}) to (\d{4})')
    return [Fact(f'PVGIS {v.group(1)} was released on {m.group(1)}.', r.src.sid, r.sloc(pg, s), must=m.group(1).split()[::2], keep=True),
            Fact(f'Its solar radiation and meteorological data run up to the year {y.group(1)}' + (f' (coverage {cov.group(1)} to {cov.group(2)})' if cov else '')
                 + '.', r.src.sid, r.sloc(ypg, ys), must=[y.group(1)], keep=True)]


@skill
def versions(c: Ctx):
    vs = re.findall(r'\b(\d\.\d(?:\.\d)?)\b', c.text)
    if not (len(set(vs)) >= 2 and _has(c.low, r'\buse\b', r'available', r'any ?more')):
        return []
    r = c.r
    m, pg, s = r.find(r'Currently, both PVGIS ([\d.]+) and ([\d.]+) \(default\) are available online, and PVGIS ([\d.]+) is decommissioned')
    if not m:
        return []
    live, gone = {m.group(1), m.group(2)}, m.group(3)
    g, gpg, gs = r.find(rf'access to PVGIS {re.escape(gone)} was removed both from the GUI and the API')
    out = []
    for v in dict.fromkeys(vs):
        if v in live and v != m.group(2):
            out.append(Fact(f'No: the report says both PVGIS {m.group(1)} and {m.group(2)} (the default) are available online, so {v} can still be used.',
                            r.src.sid, r.sloc(pg, s), keep=True))
        elif v == gone:
            out.append(Fact(f'PVGIS {gone} is the version withdrawn: it is decommissioned' + (', with access removed from both the GUI and the API' if g else '') + '.',
                            r.src.sid, r.sloc(gpg if g else pg, gs if g else s), keep=True))
    return out if len(out) >= 2 else []


@skill
def dataset_removed(c: Ctx):
    if not _has(c.low, r'remains?', r'still', r'supplied'):
        return []
    r = c.r
    t2 = r.table_versions(2)
    if not t2:
        return []
    for b in t2['blocks']:
        mm = re.match(r'(.+?)\s+removed$', b['new'])
        short = b['name'].split()[-1]
        if not (mm and re.search(rf'\b{re.escape(short)}\b', c.text)):
            continue
        tf = b['attrs'].get('Time frame', {}).get('old')
        out = [Fact(f'No: Table 2 marks "{b["new"]}" in {t2["new"]}' + (f' (it covered {tf} in {t2["old"]})' if tf else '') + '.', r.src.sid,
                    r.loc(t2['page'], 'Table 2'), keep=True)]
        s, pg, sec = r.find(rf'The out-dated {re.escape(short)} dataset previously available for ([^.]+?) has now been removed')
        if s:
            out.append(Fact(f'The report says the out-dated {short} dataset, previously available for {s.group(1)}, has been removed.', r.src.sid,
                            r.sloc(pg, sec), keep=True))
        return out
    return []


@skill
def coastal(c: Ctx):
    ds = [m for m in re.findall(r'(\d+(?:\.\d+)?) ?km', c.low)]
    if not (len(ds) >= 2 and _has(c.low, r'coast', r'seaward', r'offshore')):
        return []
    r = c.r
    m, pg, s = r.find(r'extended to cover (\d+(?:\.\d+)?) km outside the coastline')
    if not m:
        return []
    ext = num(m.group(1))
    inside = [d for d in ds if num(d) <= ext]
    outside = [d for d in ds if num(d) > ext]
    lead = (('Only the ' + ' and '.join(f'{d} km' for d in inside) + (' site falls' if len(inside) == 1 else ' sites fall') + ' inside')
            if inside and outside else ('Both sites fall inside' if inside else 'Neither site falls inside'))
    rel = next((re.match(r'(.+?) Release$', ti).group(1) for _, n, ti in r.heads if re.search(r'\bRelease$', ti)), 'the new release')
    return [Fact(f'{lead}: {rel} data availability extends {m.group(1)} km outside the coastline'
                 + (', so ' + ' and '.join(f'{d} km' for d in outside) + ' is beyond it.' if outside and inside else '.'), r.src.sid, r.sloc(pg, s),
                 must=[m.group(1)] + ds, keep=True),
            Fact('This is a coverage statement only; the report does not promise good data at either site.', r.src.sid, r.sloc(pg, s), keep=True)]


# ================================================================= tableau 2
@skill
def grid_resolution(c: Ctx):
    if not (_has(c.low, r'finer', r'resolution') and _has(c.low, r'\bgrid')):
        return []
    r = c.r
    t2 = r.table_versions(2)
    if not t2:
        return []
    sat, rea = r.radiation(t2, 'satellite'), r.radiation(t2, 'reanalysis')
    if not (sat and rea):
        return []
    res = lambda b: b['attrs']['Spatial resolution']
    if not all(res(b).get('new', '').lower() == 'unchanged' for b in (sat, rea)):
        return []
    tf = lambda b: b['attrs']['Time frame']
    return [Fact(f'No: Table 2 lists the spatial resolution as unchanged in {t2["new"]}: {res(sat)["old"]} for the satellite data ({sat["name"]} to '
                 f'{sat["new"]}) and {res(rea)["old"]} for the reanalysis ({rea["name"]}).', r.src.sid, r.loc(t2['page'], 'Table 2'),
                 must=[res(sat)['old'], res(rea)['old']], keep=True),
            Fact(f'What changed is the time frame ({tf(sat)["old"]} to {tf(sat)["new"]}) and the sea coverage ({sat["attrs"]["Sea"]["new"]}).', r.src.sid,
                 r.loc(t2['page'], 'Table 2'), keep=True)]


@skill
def year_span(c: Ctx):
    if not (_has(c.low, r'calendar years') and _has(c.low, r'range')):
        return []
    r = c.r
    t2 = r.table_versions(2)
    if not t2:
        return []
    bl = [b for b in (r.radiation(t2, 'satellite'), r.radiation(t2, 'reanalysis')) if b]
    rng = {(b['attrs']['Time frame']['old'], b['attrs']['Time frame']['new']) for b in bl}
    if len(bl) < 2 or len(rng) != 1:
        return []
    old, new = rng.pop()
    span = lambda s: int(s.split('-')[1]) - int(s.split('-')[0]) + 1
    a, b = span(old), span(new)
    return [Fact(f'Both solar-radiation rows ({" and ".join(x["name"].split()[-1] for x in bl)}) go from {old} in {t2["old"]} to {new} in {t2["new"]}: {a} '
                 f'calendar years before and {b} after, counting both end years.', r.src.sid, r.loc(t2['page'], 'Table 2'), must=[str(a), str(b)], keep=True),
            Fact(f'The new range is {b - a} years longer, {dec((b - a) / a * 100)}% more than the old one ({b - a} / {a}).', r.src.sid,
                 r.loc(t2['page'], 'Table 2'), must=[dec((b - a) / a * 100)], keep=True)]


# ================================================================= modélisation et toitures
@skill
def calibration(c: Ctx):
    if not _has(c.low, r'less than 1%', r'calibration', r'1% error'):
        return []
    r = c.r
    m, pg, s = r.find(r'modern ([^.]*?) modules, with a Mean Absolute Bias Error \(MABE\) of less than ([\d.]+)% in ([^,]+), against an MABE of over ([\d.]+)% '
                      r'with the current coefficients')
    u, upg, us = r.find(r'The study was submitted to [^.]+ and is under review\. Once published, the online PV performance model in PVGIS will be updated')
    if not (m and u):
        return []
    thin = r.find(r'For the thin film technologies,[^.]*? but more data[^.]* is needed')[0]
    return [Fact(f'No: the re-calibration study found a mean absolute bias error (MABE) under {m.group(2)}% in {m.group(3)} for modern {m.group(1)} modules, '
                 f'against over {m.group(4)}% with the current coefficients' + ('; thin film needs more data' if thin else '') + '. It is a model fit, not a '
                 'per-roof error guarantee.', r.src.sid, r.sloc(pg, s), must=[m.group(2), m.group(4)], keep=True),
            Fact('No: the study was still under review; the online PV performance model will only be updated once it is published.', r.src.sid,
                 r.sloc(upg, us), keep=True)]


@skill
def horizon(c: Ctx):
    if not (_has(c.low, r'horizon') and _has(c.low, r'building')):
        return []
    r = c.r
    m, pg, s = r.find(r'with a spatial resolution of (\d+ m x \d+ m)\. Based in this data it calculates the effect of shadows from ([^(;]+?) \(', 'horizon')
    b, bpg, bs = r.find(r'if the user needs to take into consideration surrounding buildings, [^.]*?manually', 'horizon')
    if not (m and b):
        return []
    inv, ipg, isec = r.find(r'An investigation into [^.]*? is underway\. This approach considers the impact of both terrain and built structures', 'horizon')
    return [Fact(f'No: the default horizon comes from a {m.group(1)} digital elevation model and covers shading from {m.group(2)}, not buildings.', r.src.sid,
                 r.sloc(pg, s), keep=True),
            Fact('You must supply the horizon of neighbouring buildings yourself, entered manually for each case' +
                 ('; including built structures was still under investigation' if inv else '') + '.', r.src.sid, r.sloc(bpg, bs), keep=True)]


@skill
def launch(c: Ctx):
    v = re.search(r'pvgis (\d+)\b', c.low)
    if not (v and _has(c.low, r'launch', r'released?\b') and _has(c.low, r'\bapi\b', r'date')):
        return []
    r = c.r
    m, pg, s = r.find(rf'In (\w+ \d{{4}}) the (\w+) approved the project to ([^.]+?)\. This is now being implemented, with the goal to release the new version '
                      rf'\(PVGIS {v.group(1)} in ([\w -]*?\d{{4}})\)')
    a, apg, asec = r.find(r'available via a (web-API) running on a development server')
    if not (m and a):
        return []
    return [Fact(f'No: {m.group(1)} is when the {m.group(2)} approved the project to {m.group(3)}; releasing PVGIS {v.group(1)} was a goal for {m.group(4)}.',
                 r.src.sid, r.sloc(pg, s), keep=True),
            Fact('The working API is a web-API running on a development server, not a launched public service.', r.src.sid, r.sloc(apg, asec), keep=True)]


@skill
def missing_data(c: Ctx):
    if not (_has(c.low, r'missing', r'\bnan\b', r'gaps') and _has(c.low, r'sarah')):
        return []
    r = c.r
    m0, _, sec = r.find(r'For SARAH-\d,? the higher number of (?:SID|SIS) NaN values')
    s = r.section(sec) if sec else None
    if not s:
        return []
    txt, offs = r.span(s[2], s[3])
    allm = [(m, [p for o, p in offs if o <= m.start()][-1]) for m in
            re.finditer(r'For (SARAH-\d),? the higher number of (SID|SIS) NaN values is close to ([\d,]+)\D{0,40}?out of (?:almost )?([\d,]+)\D{0,30}?(\d+) years',
                        txt)]
    if len(allm) < 2:
        return []
    clean_, cpg, cs = r.find(r'no NaN values were found in the (?:developed )?([\w-]+) dataset,? but some were found in ([^.]+)')
    parts = [f'{m.group(1)} about {m.group(3)} of {m.group(4)} hourly timestamps ({m.group(5)} years) = {dec(num(m.group(3)) / num(m.group(4)) * 100)}% missing'
             for m, _ in allm]
    out = [Fact(f'With the worst-case {allm[0][0].group(2)} counts: ' + '; '.join(parts) + '.', r.src.sid, r.sloc(allm[0][1], sec),
                must=[dec(num(m.group(3)) / num(m.group(4)) * 100) for m, _ in allm], keep=True)]
    if clean_:
        out.append(Fact(f'No: the report found no NaN in {clean_.group(1)} but NaN values in {clean_.group(2)}, inherited by the PVGIS SARAH datasets, so a '
                        f'clean {clean_.group(1)} check says nothing about SARAH gaps.', r.src.sid, r.sloc(cpg, cs), keep=True))
    return out


_ORDER = ['two_totals', 'share_change', 'year_change', 'unique_people', 'email_share', 'data_volume', 'release', 'versions', 'dataset_removed', 'coastal',
          'grid_resolution', 'year_span', 'calibration', 'horizon', 'launch', 'missing_data']
SKILLS.sort(key=lambda fn: _ORDER.index(fn.__name__))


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
