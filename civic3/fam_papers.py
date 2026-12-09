"""Famille « articles fournis en PDF et en HTML » (itération 11).

Reconnue à la STRUCTURE : une page HTML d'article (balises meta citation_doi / citation_author / citation_date) et un PDF qui
porte le même DOI. L'article visé est celui dont le premier auteur et l'année figurent dans le contexte de la question
(« Macharia et al. (2021), supplied paper »). Le texte courant vient du HTML (paragraphes et titres de section, jusqu'aux
références) ; les tableaux, absents du HTML (images), sont reconstitués depuis le PDF par `pdfdoc` : légende « Table N. »,
lignes jusqu'au DOI du tableau (…tNNN), suite sur la page précédente quand la page porte « Table N. (Continued) ».
Les valeurs citées (comtés, scénarios, seuils, distances, bandes spectrales, effectifs) sont lues dans la question ;
les nombres, libellés et phrases viennent de l'article. Bibliothèque standard seule.
"""
from __future__ import annotations

import html as htmllib
import re
from html.parser import HTMLParser

import pdfdoc
from core import Fact, read_text

NAME = 'papers'
_CACHE: dict = {}


def n2(x) -> str:
    return f'{x:.2f}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def low(s: str) -> str:
    return ' '.join(str(s).lower().replace('’', "'").replace('–', '-').split())


_WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen '
                                     'seventeen eighteen nineteen'.split())}
_TENS = {w: 10 * i for i, w in enumerate('_ _ twenty thirty forty fifty sixty seventy eighty ninety'.split()) if w != '_'}


def word_number(s: str):
    s = low(s).replace('-', ' ')
    if re.fullmatch(r'\d+', s):
        return int(s)
    parts = s.split()
    if len(parts) == 1 and parts[0] in _WORDS:
        return _WORDS[parts[0]]
    if parts and parts[0] in _TENS:
        return _TENS[parts[0]] + (_WORDS.get(parts[1], 0) if len(parts) > 1 else 0)
    return None


_NUMWORD = r'(?:\d+|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:-(?:one|two|three|four|five|six|seven|eight|nine))?|' \
           r'one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)'


# ---------------------------------------------------------------- HTML
class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.blocks = {}, []
        self.skip = 0
        self.cur, self.tag = None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'meta' and a.get('name', '').startswith('citation_'):
            self.meta.setdefault(a['name'], []).append(a.get('content') or '')
        if tag in ('script', 'style'):
            self.skip += 1
        if tag in ('h1', 'h2', 'h3', 'h4', 'p'):
            self.cur, self.tag = [], tag

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip = max(0, self.skip - 1)
        if tag == self.tag and self.cur is not None:
            self.blocks.append((tag, ' '.join(''.join(self.cur).split())))
            self.cur, self.tag = None, None

    def handle_data(self, data):
        if self.cur is not None and not self.skip:
            self.cur.append(data)


_ABBR = ('e.g.', 'i.e.', 'et al.', 'Fig.', 'Figs.', 'vs.', 'approx.', 'No.', 'Ref.', 'Eq.', 'cf.', 'Dr.', 'St.', 'p.')


def split_sentences(text: str) -> list:
    t = text
    for k, a in enumerate(_ABBR):
        t = t.replace(a, a.replace('.', f'\x00{k}\x00'))
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z(\[“"‘])', t)
    out = []
    for p in parts:
        for k, a in enumerate(_ABBR):
            p = p.replace(a.replace('.', f'\x00{k}\x00'), a)
        if p.strip():
            out.append(p.strip())
    return out


# ---------------------------------------------------------------- tableaux
_VAL = re.compile(r'^[-−]?\d[\d,]*(\.\d+)?(\s*\(.*\))?%?$|^-$')


class Table:
    def __init__(self, num, rows):
        self.num = num
        self.rows = rows            # [(page, y, [(x, texte), ...]), ...]
        self.caption = ' '.join(' '.join(t for _, t in s) for _, _, s in rows[:3]) if rows else ''
        self.page = rows[0][0] if rows else 0

    def texts(self):
        for p, y, segs in self.rows:
            yield p, [t for _, t in segs]

    def notes(self):
        return [' '.join(t for _, t in segs) for _, _, segs in self.rows if len(segs) == 1 and re.search(r'±|[Aa]djusted for|based on', segs[0][1])]


def is_val(t: str) -> bool:
    return bool(_VAL.match(t.strip()))


def cell_nums(t: str) -> list:
    return [float(x.replace(',', '')) for x in re.findall(r'\d[\d,]*\.?\d*', t)]


class Paper:
    def __init__(self, html_src, pdf_src):
        self.h, self.p = html_src, pdf_src
        x = _Text()
        x.feed(read_text(html_src.path))
        self.meta = x.meta
        self.doi = (self.meta.get('citation_doi') or [''])[0]
        self.authors = self.meta.get('citation_author') or []
        self.year = (re.findall(r'(\d{4})', (self.meta.get('citation_date') or [''])[0]) or [''])[0]
        self.title = (self.meta.get('citation_title') or [''])[0]
        self.sents = []            # (section, sentence)
        sec, started = '', False
        for tag, txt in x.blocks:
            if tag in ('h1', 'h2', 'h3', 'h4'):
                if txt in ('Abstract',):
                    started = True
                if started and re.match(r'(References|Supporting information|Acknowledgments)$', txt):
                    break
                if started:
                    sec = txt.rstrip('.')
                continue
            if started and txt:
                for s in split_sentences(htmllib.unescape(txt)):
                    self.sents.append((sec, s))
        self.pages = pdfdoc.read_pdf(pdf_src.path.read_bytes())
        self.tables = {}
        self._tables()

    def _tables(self):
        for pi, lines in enumerate(self.pages):
            for li, (y, segs) in enumerate(lines):
                t = ' '.join(s for _, s in segs)
                m = re.search(r'doi\.org/\S+\.t0*(\d+)\s*$', t)
                if not m:
                    continue
                num = int(m.group(1))
                start = max((k for k in range(li) if re.match(rf'Table {num}\.', ' '.join(s for _, s in lines[k][1]))), default=None)
                if start is None:
                    continue
                rows = [(pi + 1, yy, ss) for yy, ss in lines[start:li]]
                if 'Continued' in ' '.join(s for _, s in lines[start][1]) and pi > 0:
                    prev = self.pages[pi - 1]
                    st = max((k for k in range(len(prev)) if re.match(rf'Table {num}\.', ' '.join(s for _, s in prev[k][1]))), default=None)
                    if st is not None:
                        keep = [(pi, yy, ss) for yy, ss in prev[st:] if not re.search(r'\| https://doi|Continued|^\d+ / \d+$', ' '.join(s for _, s in ss))]
                        rows = keep + rows[1:]
                self.tables[num] = Table(num, rows)

    def find(self, *pats, section=None):
        out = []
        for sec, s in self.sents:
            if section and section.lower() not in sec.lower():
                continue
            if all(re.search(p, s, re.I) for p in pats):
                out.append((sec, s))
        return out

    def sfact(self, sec_s, claim=None, gloss=''):
        """Phrase de l'article citée comme preuve (ligne de preuve, hors du corps de la réponse : la conclusion calculée la résume déjà)."""
        sec, s = sec_s
        return Fact(f'The paper states: "{s}"' + (f' ({gloss})' if gloss else ''), self.h.sid, f'{self.h.name}, {sec or "article text"}', claim=claim or s,
                    kind='doc')

    def tloc(self, tab, what=''):
        return f'{self.p.name}, Table {tab.num}' + (f' ({what})' if what else '') + f', p. {tab.page}'

    def table_with(self, *pats):
        for num in sorted(self.tables):
            t = self.tables[num]
            text = ' '.join(' '.join(x) for _, x in t.texts())
            if all(re.search(p, text, re.I) for p in pats):
                return t
        return None

    def pdf_line(self, pat):
        for pi, lines in enumerate(self.pages):
            for y, segs in lines:
                for _, s in segs:
                    if re.search(pat, s):
                        return pi + 1, s
        return None


def load_paper(h, p):
    key = (str(h.path), str(p.path))
    if key not in _CACHE:
        try:
            _CACHE[key] = Paper(h, p)
        except Exception:
            _CACHE[key] = None
    return _CACHE[key]


def _doi_of_pdf(src):
    """DOI d'article lus dans le texte du PDF (pieds de page compris), sans suffixe de tableau ou de figure."""
    key = ('doi', str(src.path))
    if key not in _CACHE:
        try:
            pages = pdfdoc.read_pdf(src.path.read_bytes())
            txt = ' '.join(s for lines in pages[:4] for y, segs in lines for _, s in segs)
            _CACHE[key] = set(re.findall(r'doi\.org/(10\.\d+/[\w.]*?\d{5,})', txt))
        except Exception:
            _CACHE[key] = set()
    return _CACHE[key]


def _html_doi(src):
    key = ('hdoi', str(src.path))
    if key not in _CACHE:
        m = re.search(r'<meta name="citation_doi" content="([^"]+)"', read_text(src.path)[:200000])
        _CACHE[key] = m.group(1) if m else ''
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.P = None
        htmls = [s for s in q.sources if s.ext in ('.html', '.htm') and _html_doi(s)]
        pdfs = [s for s in q.sources if s.ext == '.pdf']
        if not htmls or not pdfs:
            return
        ctxl = low(q.context)
        for h in htmls:
            doi = _html_doi(h)
            pdf = next((p for p in pdfs if doi in _doi_of_pdf(p)), None)
            if not pdf:
                continue
            raw = read_text(h.path)[:200000]
            first = re.search(r'<meta name="citation_author" content="([^"]+)"', raw)
            date = re.search(r'<meta name="citation_date" content="[^"]*?(\d{4})"', raw)
            if first and date and low(first.group(1).split()[-1]) in ctxl and date.group(1) in ctxl:
                self.P = load_paper(h, pdf)
                return

    @property
    def ok(self):
        return self.P is not None


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low_text, *pats):
    return any(re.search(p, low_text) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


# ================================================================= tableaux à scénarios et à comtés
def scenario_table(P):
    """{lieu: [(v, bas, haut) par scénario]} et le tableau, depuis un tableau dont l'en-tête porte « Scenario 1 … Scenario k »."""
    for num in sorted(P.tables):
        t = P.tables[num]
        head = next((segs for _, _, segs in t.rows if sum(bool(re.fullmatch(r'Scenario \d+', s)) for _, s in segs) >= 3), None)
        if not head:
            continue
        k = sum(bool(re.fullmatch(r'Scenario \d+', s)) for _, s in head)
        out, last = {}, None
        for _, _, segs in t.rows:
            joined = ' '.join(s for _, s in segs)
            toks = re.findall(r'\d+(?:\.\d+)?\[[\d.]*[–-]?[\d.]*\]?', joined)
            if len(toks) == k:
                pre = [s for _, s in segs if not re.match(r'\d+(?:\.\d+)?\[', s)]
                name = re.sub(r'^\d+\s+', '', pre[-1]).strip() if pre else ''
                if re.fullmatch(r'\d+', name) and len(pre) > 1:
                    name = pre[-2]
                last = [name, toks]
                out[name] = last
            elif last is not None and re.fullmatch(r'([\d.]+\]\s*)+', ' '.join(x for x in joined.split() if not re.fullmatch(r'[A-Za-z][A-Za-z-]*', x)) or '-'):
                conts = re.findall(r'([\d.]+)\]', joined)
                open_ = [i for i, tk in enumerate(last[1]) if not tk.endswith(']')]
                for i, c in zip(open_, conts):
                    last[1][i] += c + ']'
                words = [x for x in joined.split() if re.fullmatch(r'[A-Za-z][A-Za-z-]*', x)]
                if words and last[0].endswith('-'):
                    del out[last[0]]
                    last[0] = last[0] + words[-1]
                    out[last[0]] = last
        res = {}
        for name, toks in out.values():
            vals = []
            for tk in toks:
                m = re.match(r'([\d.]+)\[([\d.]+)[–-]([\d.]+)\]', tk)
                vals.append((float(m.group(1)), float(m.group(2)), float(m.group(3))) if m else None)
            res[name] = vals
        return t, res
    return None, {}


def column_table(P, column):
    """Tableau dont une ligne d'en-tête contient la colonne demandée : {libellé: {colonne: valeur}}."""
    for num in sorted(P.tables):
        t = P.tables[num]
        head = next((segs for _, _, segs in t.rows if any(low(s) == low(column) for _, s in segs)), None)
        if not head:
            continue
        cols = [s for _, s in head]
        ci = [low(c) for c in cols].index(low(column))
        vcols = cols[ci - (len(cols) - 1 - ci) - 0:] if False else None
        res = {}
        for _, _, segs in t.rows:
            texts = [s for _, s in segs]
            vals = [s for s in texts if is_val(s)]
            labs = [s for s in texts if not is_val(s)]
            if not labs or len(vals) < 2:
                continue
            name = labs[-1]
            k = len(vals)
            res[name] = dict(zip(cols[-k:], vals))
        return t, res
    return None, {}


def places_in(c, names):
    """Lieux du tableau cités dans la question, dans l'ordre de la question."""
    hits = []
    for nm in names:
        m = re.search(r'\b' + re.escape(low(nm)).replace(r'\ ', r'[\s-]') + r'\b', c.low)
        if m and nm.strip():
            hits.append((m.start(), nm))
    return [nm for _, nm in sorted(hits)]


def pragmatic(P):
    """(numéro, trajet) du scénario que l'article dit « most pragmatic », lu dans l'énumération i) … vii)."""
    for sec, s in P.sents:
        for m in re.finditer(r'\b([ivx]+)\)\s*([^,;()]+?)\s*\(most pragmatic\)', s):
            roman = {'i': 1, 'ii': 2, 'iii': 3, 'iv': 4, 'v': 5, 'vi': 6, 'vii': 7, 'viii': 8, 'ix': 9, 'x': 10}.get(m.group(1))
            if roman:
                return roman, m.group(2).strip(), (sec, s)
    return None, None, None


def scen_of(c, P):
    m = re.search(r'scenario[\s-]*(\d+)', c.low)
    if m:
        return int(m.group(1))
    if 'pragmatic' in c.low:
        return pragmatic(P)[0]
    return None


def rng(v):
    return f'{v[0]:g}% [{v[1]:g}–{v[2]:g}]'


@skill
def ownership_vs_access(c: Ctx):
    if not (_has(c.low, r'ownership') and _has(c.low, r'access')):
        return []
    P = c.P
    t1, own = column_table(P, 'Total')
    t3, sc = scenario_table(P)
    k = scen_of(c, P)
    places = places_in(c, [x for x in own if x in sc])
    if not t1 or not t3 or not k or len(places) < 2:
        return []
    a, b = places[:2]
    oa, ob = float(own[a]['Total']), float(own[b]['Total'])
    va, vb = sc[a][k - 1], sc[b][k - 1]
    lo_own = a if oa < ob else b
    lo_acc = a if va[0] < vb[0] else b
    return [Fact(f'{lo_own} has the lower total transport-asset ownership: {own[a]["Total"]}% of households in {a} against {own[b]["Total"]}% in {b} (Table {t1.num}, Total).',
                 P.p.sid, P.tloc(t1, f'Total, {a} and {b}'), must=[own[a]['Total'], own[b]['Total']], keep=True),
            Fact(f'{lo_acc} also has the lower one-hour access share under the pragmatic scenario {k}: {rng(va)} of the population of {a} within 1 hour of an urban '
                 f'centre against {rng(vb)} in {b} (Table {t3.num}).' if lo_acc == lo_own else
                 f'{lo_acc} has the lower one-hour access share under the pragmatic scenario {k}: {rng(va)} of the population of {a} within 1 hour of an urban centre '
                 f'against {rng(vb)} in {b} (Table {t3.num}).', P.p.sid, P.tloc(t3, f'Scenario {k}, {a} and {b}'), must=[f'{va[0]:g}', f'{vb[0]:g}'], keep=True),
            Fact('The ownership total is a share of households owning a bicycle, motorcycle, car or other vehicle; the access share is a modelled share of the population '
                 'within 1 hour of an urban centre. They are different measures.', P.p.sid, P.tloc(t1), keep=True)]


@skill
def upper_bound_rule(c: Ctx):
    if not _has(c.low, r'upper end', r'even at the upper'):
        return []
    P = c.P
    t3, sc = scenario_table(P)
    k = scen_of(c, P)
    thr = re.search(r'below (\d+(?:\.\d+)?)\s*%', c.low)
    places = places_in(c, sc)
    if not t3 or not k or not thr or not places:
        return []
    lim = float(thr.group(1))
    rows = [(p, sc[p][k - 1]) for p in places]
    ok = [p for p, v in rows if v[2] < lim]
    return [Fact(('Only ' + join(ok) + (' qualifies' if len(ok) == 1 else ' qualify') if ok else 'None of them qualifies')
                 + f': the upper ends of the published scenario-{k} ranges are ' + join(f'{v[2]:g}% for {p}' for p, v in rows) + f', and only values below {lim:g}% pass.',
                 P.p.sid, P.tloc(t3, f'Scenario {k}'), must=[f'{v[2]:g}' for _, v in rows], keep=True),
            Fact('The central estimates are ' + join(f'{v[0]:g}% ({p})' for p, v in rows) + '.', P.p.sid, P.tloc(t3, f'Scenario {k}'), keep=True)]


@skill
def outside_priority(c: Ctx):
    if not (_has(c.low, r'outside one hour', r'outside the one-hour', r'outside 1') and _has(c.low, r'prioriti', r'order', r'largest')):
        return []
    P = c.P
    t3, sc = scenario_table(P)
    k = scen_of(c, P)
    places = places_in(c, sc)
    if not t3 or not k or len(places) < 2:
        return []
    rows = sorted(((p, 100 - sc[p][k - 1][0], sc[p][k - 1][0]) for p in places), key=lambda r: -r[1])
    return [Fact('Order by share outside one hour under scenario ' + f'{k}: ' + join(f'{p} {n2(o)}%' for p, o, _ in rows) + '.', P.p.sid, P.tloc(t3, f'Scenario {k}'),
                 must=[n2(o) for _, o, _ in rows], keep=True),
            Fact('Each share is 100% minus the printed share within one hour (' + join(f'{p} {w:g}%' for p, _, w in rows) + ').', P.p.sid, P.tloc(t3, f'Scenario {k}'),
                 keep=True)]


@skill
def outside_with_range(c: Ctx):
    if not (_has(c.low, r'outside the one-hour', r'outside one hour') and _has(c.low, r'uncertainty', r'range')) or _has(c.low, r'prioriti', r'order'):
        return []
    P = c.P
    t3, sc = scenario_table(P)
    k = scen_of(c, P)
    places = places_in(c, sc)
    if not t3 or not k or len(places) != 1:
        return []
    p = places[0]
    v = sc[p][k - 1]
    note = next((x for x in t3.notes() if '±' in x), '')
    return [Fact(f'In {p}, {n2(100 - v[0])}% of the population is outside the one-hour zone under scenario {k}, with a range of {n2(100 - v[2])}% to {n2(100 - v[1])}%.',
                 P.p.sid, P.tloc(t3, f'Scenario {k}, {p}'), must=[n2(100 - v[0]), n2(100 - v[2]), n2(100 - v[1])], keep=True),
            Fact(f'These are 100% minus the printed share within one hour, {rng(v)}.', P.p.sid, P.tloc(t3, f'Scenario {k}, {p}'), keep=True),
            Fact(f'The table note says: "{note}" The range is that speed-variation band, not a 95% confidence interval.' if note else
                 'The range is the published uncertainty band, not a 95% confidence interval.', P.p.sid, P.tloc(t3, 'note'), keep=True)]


@skill
def two_hour_join(c: Ctx):
    if not (_has(c.low, r'two-hour', r'2-hour', r'two hours') and _has(c.low, r'join', r'added', r'move')):
        return []
    P = c.P
    _, sc = scenario_table(P)
    s1 = P.find(r'most optimistic', r'more than 2-hours?')
    s2 = P.find(r'pragmatic scenario', r'also identified')
    if not s1 or not s2:
        return []
    names = [x for x in sc if x and x != 'National']
    added = sorted((n for n in names if re.search(r'\b' + re.escape(n) + r'\b', s2[0][1])), key=lambda n: s2[0][1].find(n))
    base = [n for n in names if re.search(r'\b' + re.escape(n) + r'\b', s1[0][1])]
    _, desc, _ = pragmatic(P)
    opt = re.search(r'\b[ivx]+\)\s*([^,;()]+?)\s*\(most optimistic\)', ' '.join(s for _, s in P.sents))
    return [Fact(f'{join(added)} join the list when the paper moves from the most optimistic scenario' + (f' ({opt.group(1).strip()})' if opt else '')
                 + ' to its pragmatic scenario.', P.h.sid, f'{P.h.name}, {s2[0][0]}', keep=True),
            P.sfact(s1[0], gloss=f'{len(base)} counties under the most optimistic scenario'),
            P.sfact(s2[0])]


def minutes(sent, after=None):
    m = re.search(r'([\d.]+) minutes\s*\[([^\]]+)\]', sent if after is None else sent[sent.find(after):])
    return (float(m.group(1)), m.group(2)) if m else None


@skill
def travel_time_saving(c: Ctx):
    if not (_has(c.low, r'mean travel time') and _has(c.low, r'shorter', r'difference', r'saving') and _has(c.low, r'walking')):
        return []
    P = c.P
    sw = P.find(r'walking only', r'minutes', r'mean travel time')
    sp = P.find(r'pragmatic scenario', r'minutes', r'travel time to the nearest urban')
    if not sw or not sp:
        return []
    mw = re.search(r'([\d.]+) minutes\s*\[[^\]]*\]\s*for the least optimistic scenario \(walking only\)', sw[0][1]) or re.search(r'([\d.]+) minutes[^.]*?walking only', sw[0][1])
    mp = re.search(r'pragmatic scenario[^.]*?([\d.]+) minutes', sp[0][1])
    if not mw or not mp:
        return []
    w, p = float(mw.group(1)), float(mp.group(1))
    d = w - p
    return [Fact(f'The national mean travel time is {d:.1f} minutes shorter in the pragmatic scenario ({p:g} minutes) than in walking only ({w:g} minutes), '
                 f'a reduction of {n2(100 * d / w)}%.', P.h.sid, f'{P.h.name}, {sp[0][0]}', must=[f'{d:.1f}', n2(100 * d / w)], keep=True),
            P.sfact(sw[0]) if sw[0] != sp[0] else None,
            P.sfact(sp[0])]


@skill
def pragmatic_national(c: Ctx):
    if not (_has(c.low, r'within one hour', r'within 1') and _has(c.low, r'outside two hours', r'outside 2', r'two hours') and _has(c.low, r'pragmatic')):
        return []
    P = c.P
    pat1 = r'([\d.]+) million people or ([\d.]+)%\s*\[range ([\d.]+)[–-]([\d.]+)\][^.]*?most pragmatic'
    s1 = [x for x in P.find(r'most pragmatic', r'within 1-hour', r'million') if re.search(pat1, x[1])]
    s2 = [x for x in P.find(r'pragmatic', r'more than 2-hours', r'million people or') if re.search(r'([\d.]+) million people or ([\d.]+)%', x[1])]
    if not s1 or not s2:
        return []
    m1 = re.search(pat1, s1[0][1])
    m2 = re.search(r'([\d.]+) million people or ([\d.]+)%', s2[0][1])
    a, b = float(m1.group(2)), float(m2.group(2))
    return [Fact(f'Under the pragmatic scenario, {m1.group(1)} million people ({m1.group(2)}%, range {m1.group(3)}–{m1.group(4)}%) were within one hour of an urban centre, '
                 f'and {m2.group(1)} million people ({m2.group(2)}%) were more than two hours away.', P.h.sid, f'{P.h.name}, {s1[0][0]}',
                 must=[m1.group(1), m1.group(2), m2.group(1), m2.group(2)], keep=True),
            Fact(f'No: they are not complementary groups. Together they cover {a + b:.1f}% of the population, so {100 - a - b:.1f}% lie between one and two hours.',
                 P.h.sid, f'{P.h.name}, {s1[0][0]}', must=[f'{a + b:.1f}', f'{100 - a - b:.1f}'], keep=True),
            P.sfact(s1[0]), P.sfact(s2[0])]


@skill
def pragmatic_definition(c: Ctx):
    if not (_has(c.low, r'most pragmatic') and _has(c.low, r'which (travel )?scenario', r'what journey')):
        return []
    P = c.P
    k, desc, src = pragmatic(P)
    if not k:
        return []
    t3, _ = scenario_table(P)
    return [Fact(f'Use scenario {k}, which the paper calls the most pragmatic: {desc}.', P.h.sid, f'{P.h.name}, {src[0]}', keep=True),
            P.sfact(src),
            Fact(f'Table {t3.num} gives this as scenario {k} in its list of seven travel scenarios.', P.p.sid, P.tloc(t3, 'caption'), keep=True) if t3 else None]


@skill
def street_level(c: Ctx):
    if not _has(c.low, r'side of (their|the) street', r'step-free route'):
        return []
    P = c.P
    res = P.find(r'conducted at \d+ ?km spatial resolution')
    lim = P.find(r'only considered physical access')
    near = P.find(r'computed to the nearest urban centre')
    if not res:
        return []
    km = re.search(r'(\d+ ?km)', res[0][1]).group(1)
    return [Fact(f'No: the study models travel time on a {km} grid and summarises it by county; it has no information on street sides, footpaths or step-free routes, '
                 'so it cannot tell a resident which side of their street is safe.', P.h.sid, f'{P.h.name}, {res[0][0]}', keep=True),
            P.sfact(res[0]), P.sfact(lim[0]) if lim else None, P.sfact(near[0]) if near else None]


@skill
def sdg_years(c: Ctx):
    if not (_has(c.low, r'sdg') and _has(c.low, r'measured', r'year')):
        return []
    P = c.P
    t = P.table_with(r'Year', r'SDG')
    if not t:
        return []
    blocks, cur = [], None
    for _, _, segs in t.rows:
        texts = [s for _, s in segs]
        if texts and re.fullmatch(r'\d{1,2}', texts[0]) and any(re.fullmatch(r'\d+\.\w+\.\d+', s) for s in texts):
            cur = {'code': next(s for s in texts if re.fullmatch(r'\d+\.\w+\.\d+', s)), 'year': next((s for s in texts if re.fullmatch(r'(19|20)\d\d', s)), ''), 'text': '',
                   'label': [], 'defx': next((x for x, s in segs if len(s) > 30), 1e9)}
            blocks.append(cur)
        elif cur is not None:
            cur['text'] += ' ' + ' '.join(texts)
            cur['label'] += [s for x, s in segs if x < cur['defx'] - 5]
    want = []
    for kw in re.findall(r'(electricity|mortality|poverty|wasting|literacy|water|unemployment|mobile|birth|internet)', c.low):
        b = next((b for b in blocks if kw in b['text'].lower()), None)
        if b and b not in [w[1] for w in want]:
            want.append((kw, b))
    if len(want) < 2:
        return []
    years = {b['year'] for _, b in want}
    sig = P.find(r'except for', r'p = 0\.\d+')
    out = [Fact(('No' if len(years) > 1 else 'Yes') + ': Table ' + f'{t.num} dates ' + join(f'"{" ".join(b["label"])}" (indicator {b["code"]}) to {b["year"]}' for kw, b in want) + '.',
                P.p.sid, P.tloc(t, 'Year'), must=[b['year'] for _, b in want], keep=True)]
    if sig:
        m = re.search(r'except for (?:the )?([\w\s-]+?) \(p = (0\.\d+)\)', sig[0][1])
        if m:
            out.append(Fact(f'The non-significant correlation was {m.group(1).strip()} (p = {m.group(2)}); the others were significant at p < 0.05.', P.h.sid,
                            f'{P.h.name}, {sig[0][0]}', keep=True))
        out.append(P.sfact(sig[0]))
    return out


@skill
def printed_share(c: Ctx):
    m = re.search(r'(\d+) urban areas\s*"?(\d+(?:\.\d+)?)%"? of the (\d+)', c.low) or re.search(r'call (\d+) [\w\s]+?"(\d+(?:\.\d+)?)%" of the (\d+)', c.low)
    if not m or not _has(c.low, r'arithmetic', r'consistent'):
        return []
    P = c.P
    k, pct, tot = int(m.group(1)), float(m.group(2)), int(m.group(3))
    s1 = P.find(rf'\b{k} \({pct:g}%\)')
    s2 = P.find(rf'{tot} urban centres')
    if not s1 or not s2:
        return []
    real = 100 * k / tot
    return [Fact(f'No: the arithmetic is not consistent. The paper prints {k} ({pct:g}%), but {k} of the {tot} urban centres is {n2(real)}%; {pct:g}% of {tot} would be '
                 f'about {round(pct * tot / 100)} centres.', P.h.sid, f'{P.h.name}, {s1[0][0]}', must=[n2(real)], keep=True),
            P.sfact(s1[0], gloss='the printed claim'), P.sfact(s2[0], gloss='the total count')]


@skill
def affordability(c: Ctx):
    if not _has(c.low, r'afford', r'obtain the services'):
        return []
    P = c.P
    a = P.find(r'physical access', r'affordability')
    b = P.find(r'nearest urban centre', r'services are not available')
    if not a:
        return []
    return [Fact('No: the paper models physical travel time only. It does not establish that residents inside the one-hour zone can afford the journey or obtain the '
                 'services they need.', P.h.sid, f'{P.h.name}, {a[0][0]}', keep=True),
            P.sfact(a[0]), P.sfact(b[0]) if b else None]


# ================================================================= liste de contrôle (exigences à identifiants)
def requirements(P):
    """{identifiant: texte} depuis le tableau dont les lignes portent des identifiants « XX.n » ; lignes de suite rattachées."""
    for num in sorted(P.tables):
        t = P.tables[num]
        out, last = {}, None
        for _, _, segs in t.rows:
            texts = [s for _, s in segs]
            idx = next((i for i, s in enumerate(texts) if re.fullmatch(r'[A-Z]{2,3}\.\d+', s)), None)
            if idx is not None:
                last = texts[idx]
                out[last] = ' '.join(texts[idx + 1:])
            elif last and texts and not texts[0].startswith('https://'):
                tail = [s for s in texts if not re.fullmatch(r'(Non)?[Cc]ritical|[Ss]top|[Aa]ccess to stop|[Nn]oncritical', s)]
                out[last] += ' ' + ' '.join(tail)
        if len(out) >= 5:
            return t, {k: ' '.join(v.split()) for k, v in out.items()}
    return None, {}


def prefix_counts(req):
    cnt = {}
    for k in req:
        cnt.setdefault(k.split('.')[0], []).append(k)
    return cnt


@skill
def fully_accessible(c: Ctx):
    if not _has(c.low, r'fully accessible', r'all accessib'):
        return []
    P = c.P
    a = P.find(r'meet all critical requirements for access')
    b = P.find(r'none of the \d+ bus stops met all')
    t, req = requirements(P)
    if not a or not b or not t:
        return []
    cnt = prefix_counts(req)
    pct = re.search(r'([\d.]+)%', a[0][1]).group(1)
    nstop = re.search(r'none of the (\d+)', b[0][1]).group(1)
    return [Fact(f'No: the {pct}% figure covers only the {len(cnt.get("CA", []))} critical requirements for access to the stop (CA). None of the {nstop} stops met all '
                 f'{len(cnt.get("CS", []))} critical requirements of the stop itself (CS), so no stop met every critical requirement.', P.h.sid, f'{P.h.name}, {a[0][0]}',
                 must=[pct], keep=True),
            P.sfact(a[0]), P.sfact(b[0])]


@skill
def survey_flow(c: Ctx):
    if not _has(c.low, r'flow diagram', r'full checklist'):
        return []
    P = c.P
    tot = P.find(r'A total of \d+ bus stops')
    miss = P.find(r'lacked any form of identification')
    kept = P.find(r'not entirely excluded')
    rest = P.find(r'remaining \d+ stops')
    if not tot or not miss or not rest:
        return []
    n_tot = re.search(r'A total of (\d+)', tot[0][1]).group(1)
    n_miss = re.search(r'(\d+) lacked', miss[0][1]).group(1)
    n_rest = re.search(r'remaining (\d+)', rest[0][1]).group(1)
    return [Fact(f'{n_rest} of the {n_tot} assessed stops received the full checklist. The other {n_miss} had no identification (no shelter, signage or display); they '
                 'were not dropped: only the presence of a line post and/or shelter was assessed, and both were recorded as "No".', P.h.sid, f'{P.h.name}, {rest[0][0]}',
                 must=[n_rest, n_tot, n_miss], keep=True),
            P.sfact(miss[0]), P.sfact(kept[0]) if kept else None, P.sfact(rest[0])]


@skill
def shelter_rule(c: Ctx):
    if not (_has(c.low, r'shelter') and _has(c.low, r'legislat')):
        return []
    P = c.P
    a = P.find(r'presence of a bus shelter', r'not a legislative requirement')
    b = P.find(r'If a stop has a bus shelter')
    d = P.find(r'stops had a bus shelter')
    t, req = requirements(P)
    if not a:
        return []
    sid = next((k for k, v in req.items() if re.search(r'existence of bus shelter', v, re.I)), None)
    out = [Fact('No: the authors state the opposite, that a shelter at each stop is not a legislative requirement. They still included shelter presence as a critical '
                'requirement in their own checklist' + (f' ({sid})' if sid else '') + ' and assessed the shelter-specific requirements only where a shelter exists.',
                P.h.sid, f'{P.h.name}, {a[0][0]}', keep=True), P.sfact(a[0])]
    if sid:
        out.append(Fact(f'Table {t.num} lists {sid}: "{req[sid]}".', P.p.sid, P.tloc(t, sid), keep=True))
    if d:
        out.append(P.sfact(d[0]))
    return out


@skill
def fieldwork_dates(c: Ctx):
    if not (_has(c.low, r'20\d\d survey', r'fieldwork', r'carried out') and _has(c.low, r'period', r'when', r'20\d\d')):
        return []
    P = c.P
    a = P.find(r'Conducted between \w+ and \w+ \d{4}') or P.find(r'between \d+ \w+ \d{4} and \d+ \w+ \d{4}')
    pub = P.pdf_line(r'^Published:')
    if not a:
        return []
    per = re.search(r'between (\w+ and \w+ \d{4}|\d+ \w+ \d{4} and \d+ \w+ \d{4})', a[0][1]).group(1)
    pd_ = re.sub(r'^Published:\s*', '', pub[1]).rstrip('.') if pub else ''
    return [Fact(f'No: the fieldwork was carried out between {per}. ' + (f'The article was published on {pd_}; that is the publication date, not the survey date.' if pd_ else
                 'The article was published later.'), P.h.sid, f'{P.h.name}, {a[0][0]}', keep=True),
            P.sfact(a[0]),
            Fact(f'The PDF front page reads "{pub[1]}".', P.p.sid, f'{P.p.name}, p. {pub[0]}', keep=True) if pub else None]


@skill
def count_from_percentages(c: Ctx):
    pcts = [float(x) for x in re.findall(r'(\d+\.\d+)%', c.text)]
    if len(pcts) != 2 or not _has(c.low, r'whole-number', r'single', r'count'):
        return []
    P = c.P
    tot = P.find(r'A total of \d+ bus stops')
    rest = P.find(r'remaining \d+ stops')
    if not tot or not rest:
        return []
    d1 = int(re.search(r'A total of (\d+)', tot[0][1]).group(1))
    d2 = int(re.search(r'remaining (\d+)', rest[0][1]).group(1))
    ks = [k for k in range(0, min(d1, d2) + 1) if round(100 * k / d1, 2) == pcts[0] and round(100 * k / d2, 2) == pcts[1]]
    if len(ks) != 1:
        return []
    k = ks[0]
    return [Fact(f'{k} stops is the only whole number consistent with both: {k} / {d1} = {100 * k / d1:.4f}% rounds to {pcts[0]:.2f}%, and {k} / {d2} = {100 * k / d2:.4f}% '
                 f'rounds to {pcts[1]:.2f}%.', P.h.sid, f'{P.h.name}, {tot[0][0]}', must=[str(k), str(d1), str(d2)], keep=True),
            Fact(f'The two denominators are all {d1} assessed stops and the {d2} identified stops that received the full checklist.', P.h.sid, f'{P.h.name}, {rest[0][0]}',
                 keep=True),
            P.sfact(tot[0]), P.sfact(rest[0])]


@skill
def requirement_split(c: Ctx):
    if not (_has(c.low, r'critical and non-critical') and _has(c.low, r'how many', r'split')):
        return []
    P = c.P
    t, req = requirements(P)
    if not t:
        return []
    cnt = prefix_counts(req)
    crit = [k for k in cnt if not k.startswith('N')]
    non = [k for k in cnt if k.startswith('N')]
    nc, nn = sum(len(cnt[k]) for k in crit), sum(len(cnt[k]) for k in non)
    s = P.find(r'\d+ critical requirements and \d+ non-critical')
    acc = lambda ks: next((k for k in ks if k.endswith('A')), None)
    stop = lambda ks: next((k for k in ks if k.endswith('S')), None)
    span = lambda ks: ks[0] if len(ks) == 1 else f'{ks[0]}–{ks[-1]}'
    out = [Fact(f'There are {nc} critical and {nn} non-critical requirements. Critical: {len(cnt[acc(crit)])} for reaching the stop ({span(cnt[acc(crit)])}) '
                f'and {len(cnt[stop(crit)])} for the stop itself ({span(cnt[stop(crit)])}). Non-critical: {len(cnt[acc(non)])} for reaching the stop '
                f'({span(cnt[acc(non)])}) and {len(cnt[stop(non)])} for the stop itself ({span(cnt[stop(non)])}).', P.p.sid, P.tloc(t, 'Id.'),
                must=[str(nc), str(nn)], keep=True)]
    if s:
        out.append(P.sfact(s[0]))
    return out


@skill
def seat_height(c: Ctx):
    if not _has(c.low, r'seat height'):
        return []
    P = c.P
    t, req = requirements(P)
    rid = next((k for k, v in req.items() if 'seat height' in v.lower()), None)
    if not rid:
        return []
    m = re.search(r'([\d.,]+)\s*cm seat height.*?\+/-\s*([\d.,]+)\s*cm', req[rid])
    met = P.find(r'seat height requirement', r'%')
    out = [Fact(f'No: Table {t.num} prints {rid} as "{req[rid]}".' + (f' A tolerance of ±{m.group(2)} cm around {m.group(1)} cm is larger than the value itself, so the unit '
                f'or value is evidently misprinted and cannot be used as a construction specification.' if m and float(m.group(2).replace(",", ".")) >
                float(m.group(1).replace(",", ".")) else ''), P.p.sid, P.tloc(t, rid), keep=True)]
    if met:
        pct = re.search(r'([\d.]+)%', met[0][1]).group(1)
        out.append(Fact(f'The paper only reports that the requirement is met in {pct}% of cases; the value should be confirmed in the regulation it was taken from '
                        'before construction use.', P.h.sid, f'{P.h.name}, {met[0][0]}', must=[pct], keep=True))
        out.append(P.sfact(met[0]))
    return out


@skill
def hypothetical_stop(c: Ctx):
    if not _has(c.low, r'hypothetical stop'):
        return []
    P = c.P
    t, req = requirements(P)
    if not t:
        return []
    out = []
    pw = re.search(r'pavement is ([\d.]+) ?m wide', c.low)
    cr = re.search(r'crossing is ([\d.]+) ?m away', c.low)
    en = re.search(r'entrance is ([\d.]+) ?m wide', c.low)
    res = []
    if pw:
        s = P.find(r'at least [\d.]+ metres wide \(CA\d\)')
        if s:
            mm = re.search(r'at least ([\d.]+) metres wide \((CA)(\d)\)', s[0][1])
            rid = f'{mm.group(2)}.{mm.group(3)}'
            ok = float(pw.group(1)) >= float(mm.group(1))
            res.append(('pass' if ok else 'fail', f'pavement width {pw.group(1)} m against at least {mm.group(1)} m ({rid}, "{req.get(rid, "")}")'))
            out.append(P.sfact(s[0]))
    if cr:
        rid = next((k for k, v in req.items() if 'crossing' in v.lower() and re.search(r'less than \d+ ?m', v)), None)
        if rid:
            lim = float(re.search(r'less than (\d+) ?m', req[rid]).group(1))
            ok = float(cr.group(1)) < lim
            res.append(('pass' if ok else 'fail', f'step-free crossing {cr.group(1)} m away against less than {lim:g} m ({rid}, "{req[rid]}")'))
    if en:
        rid = next((k for k, v in req.items() if 'shelter' in v.lower() and 'access' in v.lower() and re.search(r'[\d.]+ m\b', v)), None)
        if rid:
            lim = float(re.search(r'([\d.]+) m\b', req[rid]).group(1))
            ok = float(en.group(1)) >= lim
            res.append(('pass' if ok else 'fail', f'shelter entrance {en.group(1)} m wide against a minimum of {lim:.2f} m ({rid}, "{req[rid]}")'))
    if not res:
        return []
    passes = [d for r, d in res if r == 'pass']
    fails = [d for r, d in res if r == 'fail']
    return [Fact(('Pass: ' + '; '.join(passes) + '.' if passes else '') + (' Fail: ' + '; '.join(fails) + '.' if fails else ''), P.p.sid, P.tloc(t, 'Id.'), keep=True)] + out


@skill
def tree_vs_manhole(c: Ctx):
    if not (_has(c.low, r'tree pits', r'tree surrounds') and _has(c.low, r'manhole')):
        return []
    P = c.P
    a = P.find(r'manhole covers', r'\d+\.\d+%')
    b = P.find(r'tree surrounds', r'\d+\.\d+%')
    if not a or not b:
        return []
    pa = re.search(r'([\d.]+)%', a[0][1]).group(1)
    pb = re.search(r'([\d.]+)%', b[0][1]).group(1)
    return [Fact(f'No: they are reported differently. {pa}% of stops have manhole covers, grilles and gratings flush with the pavement, while {pb}% of tree surrounds are '
                 'not covered or not flush; the two figures are a compliance rate and a non-compliance rate.', P.h.sid, f'{P.h.name}, {a[0][0]}', must=[pa, pb], keep=True),
            P.sfact(a[0]), P.sfact(b[0]) if b[0] != a[0] else None]


@skill
def glass_marking(c: Ctx):
    if not _has(c.low, r'glass-marking', r'glass marking', r'horizontal stripes'):
        return []
    P = c.P
    t, req = requirements(P)
    rid = next((k for k, v in req.items() if re.search(r'transparent|translucent', v, re.I)), None)
    a = P.find(r'None of the installed bus shelters meet the requirement')
    b = P.find(r'five horizontal bands')
    if not rid or not b:
        return []
    return [Fact(f'Because the requirement is specific: {rid} asks for 2 horizontal stripes 5–10 cm wide at two set heights; the authors found five bands of smaller width '
                 'than required, so the number and width of the bands do not match.', P.h.sid, f'{P.h.name}, {b[0][0]}', keep=True),
            Fact(f'Table {t.num}, {rid}: "{req[rid]}".', P.p.sid, P.tloc(t, rid), keep=True),
            P.sfact(a[0]) if a else None, P.sfact(b[0]) if not a or b[0] != a[0] else None]


@skill
def noncritical_meaning(c: Ctx):
    if not (_has(c.low, r'non-critical') and _has(c.low, r'braille', r'unimportant', r'optional')):
        return []
    P = c.P
    a = P.find(r'Non-critical requirements, while important according to regulations')
    b = P.find(r'not critical for individuals with physical disabilities', r'other disabilities')
    if not a:
        return []
    return [Fact('Neither: "non-critical" means that people with physical disabilities can manage without it without losing autonomy or safety. The authors call these '
                 'requirements important under the regulations and kept them because they are essential for people with visual or hearing impairments.', P.h.sid,
                 f'{P.h.name}, {a[0][0]}', keep=True),
            P.sfact(a[0]), P.sfact(b[0]) if b else None]


@skill
def displays_audible(c: Ctx):
    if not (_has(c.low, r'information display') and _has(c.low, r'audible', r'announcement')):
        return []
    P = c.P
    a = P.find(_NUMWORD + r' bus stops \([\d.]+%\) are equipped with bus information displays')
    b = P.find(r'audible announcement')
    if not a:
        return []
    m = re.search(r'(' + _NUMWORD + r') bus stops \(([\d.]+)%\)', a[0][1], re.I)
    k = word_number(m.group(1))
    none = b and re.search(r'\bNone of these stops\b', b[0][1])
    return [Fact(f'{k} stops ({m.group(2)}%) had an information display, and ' + ('none of them (0) also offered audible announcements.' if none else
                 'the paper does not give how many also offered audible announcements.'), P.h.sid, f'{P.h.name}, {a[0][0]}', must=[str(k), m.group(2)], keep=True),
            P.sfact(a[0]) if not b or b[0] != a[0] else None, P.sfact(b[0]) if b else None]


# ================================================================= tableaux d'effectifs (n (%)) d'une enquête
def grouped(t):
    """[(entête, [(libellé, compte, pct), ...]), ...] pour un tableau « libellé  n (%) »."""
    out, cur = [], None
    for _, _, segs in t.rows:
        texts = [s for _, s in segs]
        if len(texts) == 2 and re.fullmatch(r'\d[\d,]*\s*\([\d.]+\)', texts[1]):
            m = re.fullmatch(r'(\d[\d,]*)\s*\(([\d.]+)\)', texts[1])
            if cur is None:
                cur = ('', [])
                out.append(cur)
            cur[1].append((texts[0], int(m.group(1).replace(',', '')), float(m.group(2))))
        elif len(texts) == 1 and not texts[0].startswith('https://'):
            cur = (texts[0], [])
            out.append(cur)
    return out


def group_in(P, *pats):
    for num in sorted(P.tables):
        t = P.tables[num]
        for head, rows in grouped(t):
            if all(re.search(p, head, re.I) for p in pats) and rows:
                n = re.search(r'\((?:n|N) = (\d+)\)', head)
                return t, head, rows, (int(n.group(1)) if n else None)
    return None, None, None, None


def row(rows, label):
    return next((r for r in rows if low(r[0]) == low(label)), None)


@skill
def gender_gap(c: Ctx):
    if not (_has(c.low, r'male') and _has(c.low, r'unaccounted', r'add up')):
        return []
    P = c.P
    t = next((P.tables[k] for k in sorted(P.tables) if re.search(r'\(N = \d+\)', P.tables[k].caption)), None)
    if not t:
        return []
    N = int(re.search(r'\(N = (\d+)\)', t.caption).group(1))
    rows = [r for _, rs in grouped(t) for r in rs]
    m, f = row(rows, 'Male'), row(rows, 'Female')
    if not m or not f:
        return []
    s = m[1] + f[1]
    return [Fact(f'{N - s} gender responses are unaccounted for: Table {t.num} labels the sample N = {N}, but Male {m[1]} plus Female {f[1]} is {s}.', P.p.sid,
                 P.tloc(t, 'Gender'), must=[str(N - s), str(s)], keep=True),
            Fact(f'The denominator consistent with the printed {m[2]}% male is {s}: {m[1]} / {s} = {n2(100 * m[1] / s)}%, whereas {m[1]} / {N} would be {n2(100 * m[1] / N)}%. '
                 'The table\'s Missing row has no count.', P.p.sid, P.tloc(t, 'Gender'), must=[n2(100 * m[1] / s), n2(100 * m[1] / N)], keep=True)]


@skill
def physical_health(c: Ctx):
    if not _has(c.low, r'physical health'):
        return []
    P = c.P
    t, head, rows, n = group_in(P, r'physical health')
    if not t:
        return []
    y, no = row(rows, 'Yes'), row(rows, 'No')
    nn = n or int(re.search(r'\(n = (\d+)\)', t.caption).group(1)) if re.search(r'\(n = (\d+)\)', t.caption) else (y[1] + no[1])
    return [Fact(f'{y[1]} green-space users ({y[2]}%) said their physical health had improved and {no[1]} ({no[2]}%) said it had not, out of {nn} users.', P.p.sid,
                 P.tloc(t, head), must=[str(y[1]), str(no[1])], keep=True)]


def band(label):
    nums = [int(x) for x in re.findall(r'\d+', label)]
    if label.strip().startswith('<'):
        return 0, nums[0] - 1
    if len(nums) == 2:
        return nums[0], nums[1]
    if len(nums) == 1:
        return nums[0], None
    return None


@skill
def distance_bands(c: Ctx):
    m = re.search(r'less than (\d+) ?(?:metres|meters|m)\b', c.low)
    if not m or not _has(c.low, r'band'):
        return []
    lim = int(m.group(1))
    P = c.P
    t, head, rows, n = group_in(P, r'Proximity|distance')
    if not t:
        return []
    inside, straddle = [], []
    for lab, k, pct in rows:
        b = band(lab)
        if not b:
            continue
        lo, hi = b
        if hi is not None and hi < lim:
            inside.append((lab, k))
        elif lo < lim and (hi is None or hi >= lim):
            straddle.append((lab, k))
    mn = sum(k for _, k in inside)
    mx = mn + sum(k for _, k in straddle)
    return [Fact(f'No exact count is possible: the {join(lab for lab, _ in straddle)} band straddles {lim} m. The tightest bounds are a minimum of {mn} users '
                 f'({join([f"{lab} {k}" for lab, k in inside], "plus")}) and a maximum of {mx} (adding the {sum(k for _, k in straddle)} in {join(lab for lab, _ in straddle)}).',
                 P.p.sid, P.tloc(t, head), must=[str(mn), str(mx)], keep=True)]


@skill
def nonuse_reason(c: Ctx):
    q = re.search(r'"([^"]+)"', c.text)
    if not q or not _has(c.low, r'reason for not using', r'not using'):
        return []
    P = c.P
    t, head, rows, n = group_in(P, r'not using')
    r_ = next((r for r in rows if low(r[0]) == low(q.group(1))), None) if t else None
    if not r_:
        return []
    cap = re.search(r'(\d+)-person', c.low)
    nn = n or sum(r[1] for r in rows)
    out = [Fact(f'{r_[1]} respondents selected "{r_[0]}" ({r_[2]}% in the table), which is {n2(100 * r_[1] / nn)}% of the {nn} non-users.', P.p.sid, P.tloc(t, head),
                must=[str(r_[1]), n2(100 * r_[1] / nn)], keep=True)]
    if cap:
        c_ = int(cap.group(1))
        out.append(Fact(f'{"Yes" if r_[1] <= c_ else "No"}: {r_[1]} people {"fit within" if r_[1] <= c_ else "exceed"} a {c_}-person pilot.', P.p.sid, P.tloc(t, head), keep=True))
    return out


@skill
def whole_sample_use(c: Ctx):
    if not (_has(c.low, r'whole') and _has(c.low, r'sample') and _has(c.low, r'using', r'use')):
        return []
    P = c.P
    t, head, rows, n = group_in(P, r'^Use of green spaces')
    t2, head2, rows2, n2_ = group_in(P, r'^Availability of green spaces')
    if not t or not t2:
        return []
    y = row(rows, 'Yes')
    tot = n2_
    return [Fact(f'{n2(100 * y[1] / tot)}% of the whole household sample reported using a community green space: {y[1]} of {tot} household heads.', P.p.sid,
                 P.tloc(t, head), must=[n2(100 * y[1] / tot), str(y[1]), str(tot)], keep=True),
            Fact(f'The {y[2]}% in the table uses a different denominator: the {n} household heads who said green spaces were available in their community.', P.p.sid,
                 P.tloc(t2, head2), keep=True)]


@skill
def weekly_use(c: Ctx):
    if not _has(c.low, r'at least once a week'):
        return []
    P = c.P
    t, head, rows, n = group_in(P, r'Frequency')
    if not t:
        return []
    wk = [r for r in rows if re.search(r'daily|/week', r[0], re.I)]
    k = sum(r[1] for r in wk)
    nn = n or sum(r[1] for r in rows)
    return [Fact(f'{k} of the {nn} green-space users went at least once a week ({n2(100 * k / nn)}%): ' + join(f'{r[0]} {r[1]}' for r in wk) + '.', P.p.sid,
                 P.tloc(t, head), must=[str(k), n2(100 * k / nn)], keep=True)]


@skill
def two_rates(c: Ctx):
    pcts = re.findall(r'(\d+\.\d)%', c.text)
    if len(pcts) != 2 or not _has(c.low, r'same thing', r'side by side'):
        return []
    P = c.P
    found = []
    for p in pcts:
        hit = None
        for num in sorted(P.tables):
            for head, rows in grouped(P.tables[num]):
                r_ = next((r for r in rows if f'{r[2]:.1f}' == p), None)
                if r_ and head:
                    hit = (P.tables[num], head, r_)
                    break
            if hit:
                break
        if not hit:
            return []
        found.append(hit)
    out = [Fact('No: they answer different questions about different groups.', P.p.sid, P.tloc(found[0][0]), keep=True)]
    for t, head, r_ in found:
        out.append(Fact(f'{r_[2]}% is "{r_[0]}" to "{head}": {r_[1]} household heads (Table {t.num}).', P.p.sid, P.tloc(t, head), must=[str(r_[1])], keep=True))
    return out


@skill
def or_change(c: Ctx):
    m = re.search(r'(high|middle|low)-income', c.low)
    if not m or not _has(c.low, r'adjust', r'odds', r'interval'):
        return []
    P = c.P
    for num in sorted(P.tables):
        t = P.tables[num]
        if _has(c.low, r'home') and not re.search(r'at home', t.caption, re.I):
            continue
        for _, _, segs in t.rows:
            texts = [s for _, s in segs]
            if texts and low(texts[0]) == f'{m.group(1)}-income' and len(texts) == 3:
                a, b = cell_nums(texts[1]), cell_nums(texts[2])
                if len(a) < 3 or len(b) < 3:
                    continue
                clear = b[2] < 1
                return [Fact(f'No: in Table {t.num} the {texts[0]} district row has a crude odds ratio of {texts[1]} but an adjusted odds ratio of {texts[2]}. '
                             + ('The adjusted interval still lies below 1.' if clear else 'The adjusted interval includes 1, so after adjustment it no longer clearly shows lower odds.'),
                             P.p.sid, P.tloc(t, texts[0]), keep=True),
                        Fact(f'Only the crude estimate (interval {a[1]:.2f}–{a[2]:.2f}) excludes 1.' if a[2] < 1 and not clear else '', P.p.sid, P.tloc(t, texts[0]), keep=True)]
    return []


@skill
def home_types(c: Ctx):
    if not (_has(c.low, r'green space at home') and _has(c.low, r'type')):
        return []
    P = c.P
    t, head, rows, n = group_in(P, r'Availability of green space in house')
    t2, head2, rows2, n_ = group_in(P, r'Type of green spaces in house')
    if not t or not t2:
        return []
    y = row(rows, 'Yes')
    s = sum(r[1] for r in rows2)
    return [Fact(f'{y[1]} households reported green space at home, but the {len(rows2)} type rows add up to {s} ({" + ".join(str(r[1]) for r in rows2)}), '
                 f'a gap of {y[1] - s} household{"s" if y[1] - s != 1 else ""} that the table does not assign to any type.', P.p.sid, P.tloc(t2, head2),
                 must=[str(y[1]), str(s), str(y[1] - s)], keep=True)]


@skill
def survey_and_image_dates(c: Ctx):
    if not (_has(c.low, r'dates?') and _has(c.low, r'ndvi') and _has(c.low, r'interview')):
        return []
    P = c.P
    a = P.find(r'Data collection took place in')
    b = P.find(r'\d{4}/\d{2}/\d{2} from Landsat')
    if not a or not b:
        return []
    when = re.search(r'took place in ([\w ,]+\d{4})', a[0][1]).group(1)
    imgs = re.findall(r'(\d{4}/\d{2}/\d{2}) from (Landsat \d)', b[0][1])
    last = max(imgs)
    return [Fact(f'Household interviews: {when}. Latest NDVI image: {last[0]} ({last[1]}). Neither is a 2023 observation; 2023 is the publication year.', P.h.sid,
                 f'{P.h.name}, {a[0][0]}', keep=True),
            P.sfact(a[0]), P.sfact(b[0])]


@skill
def or_not_probability(c: Ctx):
    if not (_has(c.low, r'times higher') and _has(c.low, r'adjusted', r'probability')):
        return []
    P = c.P
    val = re.search(r'(\d+\.\d+) times', c.low)
    if not val:
        return []
    for num in sorted(P.tables):
        t = P.tables[num]
        for _, _, segs in t.rows:
            texts = [s for _, s in segs]
            if len(texts) == 3 and texts[2].startswith(val.group(1)) and re.search(r'green space use', t.caption, re.I):
                note = next((x for x in t.notes() if 'adjusted' in x.lower()), '')
                nn = re.search(r'\(n = (\d+)\)', t.caption)
                return [Fact(f'No: {val.group(1)} is the adjusted odds ratio for {texts[0].lower()} household heads, {texts[2]}, not a ratio of probabilities. The crude '
                             f'(unadjusted) odds ratio is {texts[1]}.', P.p.sid, P.tloc(t, texts[0]), keep=True),
                        Fact(f'The table note says: "{note}"' + (f' The model covers the {nn.group(1)} household heads with green spaces available.' if nn else ''),
                             P.p.sid, P.tloc(t, 'note'), keep=True) if note else None]
    return []


@skill
def ndvi(c: Ctx):
    bands = re.findall(r'band (\d+) is (\d*\.?\d+)', c.low)
    sat = re.search(r'landsat (\d+)', c.low)
    if len(bands) < 2 or not sat:
        return []
    P = c.P
    s = P.find(r'NIR range is band \d+ and red range is band \d+')
    if not s:
        return []
    rules = {}
    for m in re.finditer(r'Landsat (\d+),?\s*the NIR range is band (\d+) and red range is band (\d+)', s[0][1].replace('for Landsat', 'Landsat').replace('For Landsat', 'Landsat')):
        rules[m.group(1)] = (m.group(2), m.group(3))
    sv = sat.group(1)
    if sv not in rules:
        return []
    nir, red = rules[sv]
    vals = {b: float(v) for b, v in bands}
    if nir not in vals or red not in vals:
        return []
    x = (vals[nir] - vals[red]) / (vals[nir] + vals[red])
    other = [k for k in rules if k != sv]
    out = [Fact(f'NDVI = (NIR − red) / (NIR + red) = ({vals[nir]:g} − {vals[red]:g}) / ({vals[nir]:g} + {vals[red]:g}) = {x:.3f}, using band {nir} as NIR and band {red} as '
                f'red for Landsat {sv}.', P.h.sid, f'{P.h.name}, {s[0][0]}', must=[f'{x:.3f}'], keep=True)]
    for o in other:
        out.append(Fact(f'No: for Landsat {o} the same formula uses band {rules[o][0]} (NIR) and band {rules[o][1]} (red), not bands {nir} and {red}.', P.h.sid,
                        f'{P.h.name}, {s[0][0]}', keep=True))
    out.append(P.sfact(s[0]))
    return out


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
    return facts, used
