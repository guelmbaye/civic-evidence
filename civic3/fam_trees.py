"""Famille « inventaires d'arbres » : export à bandes de texte (ID / Condition / Street / Height / Species)
et export à codes numériques (Tree_code / Common_nam / Site_name / Location / Act_height).

La famille est reconnue au SCHÉMA des enregistrements JSON, jamais au nom de fichier ni à
l'identifiant de la question. Les règles d'analyse (règle « Poor-and-tall », bords inférieurs
des bandes, libellés exclus, plafond de crédits) sont LUES dans le guide fourni à l'exécution.
Chaque outil est déclenché par le vocabulaire de la question et paramétré par ce qu'elle cite
(libellés, codes, préfixe, bande, plafond).
"""
from __future__ import annotations

import csv
import itertools
import json
import math
import re
from collections import Counter

from core import Fact, csv_header, read_text, rnd

NAME = 'trees'
BAND_KEYS = {'ID', 'Condition', 'Street', 'Height', 'Species', 'Spread', 'Age'}
CODE_KEYS = {'Tree_code', 'Common_nam', 'Site_name', 'Location', 'Act_height', 'Height', 'Age'}
_JSON: dict = {}


def _load(path):
    key = str(path)
    if key not in _JSON:
        try:
            _JSON[key] = json.loads(read_text(path))
        except (json.JSONDecodeError, OSError):
            _JSON[key] = None
    return _JSON[key]


def _head(path, size=600) -> str:
    try:
        with path.open(encoding='utf-8-sig', errors='replace') as f:
            return f.read(size)
    except OSError:
        return ''


def n(x) -> str:
    return f'{x:,}' if isinstance(x, int) else str(x)


def num(x) -> str:
    """Valeur stockée, sans zéro décoratif : 15.0 -> 15 ; 19.5 -> 19.5."""
    return str(int(x)) if float(x) == int(x) else str(x)


def pct(a, b) -> str:
    return rnd(100 * a / b, 2) if b else 'n/a'


def blank(v) -> bool:
    return v is None or not str(v).strip()


def norm(s: str) -> str:
    return ' '.join(str(s).split()).lower()


def title(s: str) -> str:
    return ' '.join(w.capitalize() for w in s.split())


def join(items, word='and') -> str:
    items = list(items)
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def find_labels(text: str, values) -> list:
    """Libellés présents tels quels dans le texte, du plus long au plus court, sans recouvrement ; ordre du texte."""
    hits, taken = [], []
    for v in sorted({v for v in values if v and len(v) >= 4}, key=len, reverse=True):
        for m in re.finditer(r'(?<![\w-])' + re.escape(v) + r'(?![\w-])', text):
            if all(m.end() <= a or m.start() >= b for a, b in taken):
                taken.append((m.start(), m.end()))
                hits.append((m.start(), v))
    out = []
    for _, v in sorted(hits):
        if v not in out:
            out.append(v)
    return out


class Ctx:
    def __init__(self, q):
        self.q = q
        self.low = q.text.lower()
        self.band = self.code = self.band_src = self.code_src = self.cost_src = None
        self.guides, self.meta = [], []
        for s in q.sources:
            if s.ext == '.json':
                head = _head(s.path)
                is_table = head.lstrip().startswith('[') and ('"Tree_code"' in head or '"Condition"' in head)
                is_meta = head.lstrip().startswith('{') and '"result"' in head and s.path.stat().st_size < 2_000_000
                if not (is_table or is_meta):
                    continue
                d = _load(s.path)
                if isinstance(d, list) and d and isinstance(d[0], dict):
                    keys = set(d[0])
                    if BAND_KEYS <= keys:
                        self.band, self.band_src = d, s
                    elif CODE_KEYS <= keys:
                        self.code, self.code_src = d, s
                elif isinstance(d, dict) and isinstance(d.get('result'), dict):
                    self.meta.append((s, d['result']))
            elif s.ext in ('.md', '.txt'):
                self.guides.append(s)
            elif s.ext == '.csv':
                cols = csv_header(s.path)
                if len(cols) == 2 and any('cost' in k.lower() for k in cols):
                    with s.path.open(encoding='utf-8-sig', newline='') as f:
                        self.cost_src, self.costs = s, list(csv.DictReader(f))
        if self.band is None and self.code is None:
            self.guide_text = ''
            return
        self.guide_text = '\n'.join(read_text(g.path) for g in self.guides)

    @property
    def ok(self):
        return self.band is not None or self.code is not None

    # ---- guide
    def guide_fact(self, pattern):
        """(source, emplacement, phrase) de la première phrase du guide qui contient le motif."""
        for g in self.guides:
            paras = [p for p in re.split(r'\n\s*\n', read_text(g.path)) if p.strip()]
            for i, p in enumerate(paras, 1):
                for sent in re.split(r'(?<=[.;])\s+', ' '.join(p.split())):
                    if re.search(pattern, sent, re.I):
                        return g, f'{g.name}, paragraph {i}', sent.strip()
        return None

    def meta_for(self, src):
        """Métadonnées de l'éditeur qui décrivent cet export (nombre d'enregistrements identique)."""
        size = len(self.band if src is self.band_src else self.code)
        for s, res in self.meta:
            if any(r.get('total_record_count') == size for r in res.get('resources', [])):
                return s, res
        return self.meta[0] if len(self.meta) == 1 else None

    # ---- règle de dépistage lue dans le guide
    def screen_rule(self):
        m = re.search(r'screening rule selects (.*?)\.(?:\s|$)', self.guide_text, re.S)
        if not m:
            return None
        seg = ' '.join(m.group(1).split())
        cond = re.search(r'Condition exactly "([^"]+)"', seg)
        hpart = re.search(r'Height in (.*?)(?:, and excludes|$)', seg)
        excl = re.search(r'excludes Species exactly "([^"]+)"', seg)
        if not cond or not hpart:
            return None
        return {'condition': cond.group(1), 'heights': re.findall(r'"([^"]+)"', hpart.group(1)),
                'exclude': excl.group(1) if excl else None}

    def screened(self):
        rule = self.screen_rule()
        if not rule or self.band is None:
            return None, rule
        rows = [r for r in self.band if r['Condition'] == rule['condition'] and r['Height'] in rule['heights']
                and r['Species'] != rule['exclude']]
        return rows, rule

    def street_counts(self, rows):
        return Counter(norm(r['Street']) for r in rows if not blank(r['Street']))

    def short_labels(self, col):
        """{forme courte: valeur complète}, ex. « Poor » -> « Poor (Low Vitality/Extensive Defects) »."""
        return {v.split(' (')[0]: v for v in {r[col] for r in self.band if r[col]}}


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def band_loc(c, what):
    return f'{c.band_src.name}, {what}'


def code_loc(c, what):
    return f'{c.code_src.name}, {what}'


# =================================================================== export à bandes de texte
@skill
def screening(c: Ctx):
    """Règle de dépistage du guide : effectif, rue en tête, paire de rues sous plafond de coût."""
    if c.band is None or not _has(c.low, r'poor-and-tall', r'screening rule', r'screening records'):
        return []
    rows, rule = c.screened()
    if rows is None:
        return []
    src, g = c.band_src, c.guide_fact(r'screening rule selects')
    where = f'records where Condition="{rule["condition"]}", Height in {"/".join(rule["heights"])}, Species not "{rule["exclude"]}"'
    by_street = c.street_counts(rows)
    out = []
    if c.cost_src is not None and _has(c.low, r'credit', r'cost'):
        scol, ccol = list(c.costs[0])
        cost = {norm(r[scol]): int(float(r[ccol])) for r in c.costs}
        cap = re.search(r'(\d[\d,]*)\s*credits?', c.low) or re.search(r'(\d[\d,]*)-credit cap', c.guide_text)
        cap = int(cap.group(1).replace(',', ''))
        pairs = [(by_street.get(a, 0) + by_street.get(b, 0), -(cost[a] + cost[b]), a, b)
                 for a, b in itertools.combinations(cost, 2) if cost[a] + cost[b] <= cap]
        if not pairs:
            return [Fact(f'No two streets in {c.cost_src.name} fit within {n(cap)} credits.', c.cost_src.sid, f'{c.cost_src.name}, all rows', keep=True)]
        pairs.sort(reverse=True)
        best, _, a, b = pairs[0]
        ties = [p for p in pairs if p[0] == best]
        out.append(Fact(f'The best pair within {n(cap)} credits is {title(a)} and {title(b)}: together they cost {n(cost[a] + cost[b])} credits '
                        f'({cost[a]} + {cost[b]}) and cover {n(best)} Poor-and-tall screening records ({by_street.get(a, 0)} + {by_street.get(b, 0)}).',
                        src.sid, band_loc(c, where + f', Street (case-insensitive) = {a} or {b}'), must=[best, cost[a] + cost[b]], keep=True))
        out.append(Fact(f'{c.cost_src.name} lists {title(a)} at {cost[a]} credits and {title(b)} at {cost[b]} credits.',
                        c.cost_src.sid, f'{c.cost_src.name}, rows street={a} and street={b}', kind='doc'))
        if len(ties) > 1:
            out.append(Fact(f'{len(ties)} pairs tie at {n(best)} covered records; any of them is an acceptable answer.', src.sid, band_loc(c, where)))
        over = [(by_street.get(x, 0) + by_street.get(y, 0), x, y) for x, y in itertools.combinations(cost, 2) if cost[x] + cost[y] > cap]
        better = sorted(p for p in over if p[0] > best)
        if better:
            cov, x, y = better[-1]
            out.append(Fact(f'{title(x)} with {title(y)} would cover more ({cov}) but costs {n(cost[x] + cost[y])} credits, over the cap.',
                            c.cost_src.sid, f'{c.cost_src.name}, rows street={x} and street={y}'))
        out.append(Fact('These costs are hypothetical organiser assumptions, not real council prices.', g[0].sid if g else src.sid,
                        (c.guide_fact(r'costs are organiser assumptions') or g or (src, band_loc(c, where), ''))[1], kind='data'))
        if g:
            out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
        return out
    if _has(c.low, r'street (containing|with) the most', r'which street', r'which is it'):
        rank = by_street.most_common()
        top, cnt = rank[0]
        out.append(Fact(f'{title(top)} has the most Poor-and-tall screening records: {n(cnt)} qualify.', src.sid,
                        band_loc(c, where + f', grouped by Street ignoring letter case'), must=[cnt], keep=True))
        if _has(c.low, r'largest overall', r'overall inventory', r'most records overall'):
            big, big_n = c.street_counts(c.band).most_common(1)[0]
            if big == top:
                out.append(Fact(f'Yes: {title(top)} is also the street with the largest overall inventory ({n(big_n)} records).', src.sid,
                                band_loc(c, 'all records grouped by Street ignoring letter case'), keep=True))
            else:
                pos = [s for s, _ in rank].index(big) + 1 if big in by_street else 0
                place = {1: 'first', 2: 'second', 3: 'third'}.get(pos, f'number {pos}')
                out.append(Fact(f'No: the street with the largest overall inventory is {title(big)} ({n(big_n)} records), which has only '
                                f'{by_street.get(big, 0)} Poor-and-tall records and ranks {place} on this screen.', src.sid,
                                band_loc(c, 'all records grouped by Street ignoring letter case'), must=[by_street.get(big, 0)], keep=True))
    elif _has(c.low, r'how many'):
        out.append(Fact(f'Under the Poor-and-tall screening rule, {n(len(rows))} DCC records qualify.', src.sid, band_loc(c, where),
                        must=[len(rows)], keep=True))
        if _has(c.low, r'street text', r'nonblank street', r'non-blank street'):
            ok = sum(1 for r in rows if not blank(r['Street']))
            out.append(Fact(f'All {n(ok)} of them have nonblank Street text.' if ok == len(rows) else
                            f'{n(ok)} of them have nonblank Street text; the other {n(len(rows) - ok)} have none.', src.sid,
                            band_loc(c, where + ', field Street nonblank after trimming'), must=[ok], keep=True))
    if out and g:
        out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
    return out


@skill
def street_labels(c: Ctx):
    """Rue en tête après normalisation, et répartition d'une rue citée entre ses graphies."""
    if c.band is None or _has(c.low, r'poor-and-tall', r'credit') or not _has(c.low, r'normalis', r'letter case', r'spelling'):
        return []
    src, out = c.band_src, []
    counts = c.street_counts(c.band)
    raw = Counter(r['Street'] for r in c.band if not blank(r['Street']))
    names = []
    if _has(c.low, r'most records', r'largest'):
        top, cnt = counts.most_common(1)[0]
        names.append(top)
        out.append(Fact(f'After ignoring letter case and surrounding spaces, the DCC street label with the most records is {title(top)}, with {n(cnt)} records.',
                        src.sid, band_loc(c, 'all records grouped by Street, trimmed and case-insensitive'), must=[cnt], keep=True))
    for lab in sorted(counts, key=len, reverse=True):
        if re.search(r'(?<![\w-])' + re.escape(lab) + r'(?![\w-])', c.low) and not any(lab in x for x in names):
            names.append(lab)
    literal = re.findall(r"\b[A-Z][A-Z']+(?: [A-Z][A-Z']+)+\b", c.q.text)
    for lab in names[:2]:
        spell = sorted(((v, k) for k, v in raw.items() if norm(k) == lab), reverse=True)
        total = counts[lab]
        lit = next((x for x in literal if norm(x) == lab), None)
        if lit is not None:
            exact = raw.get(lit, 0)
            others = [(v, k) for v, k in spell if k != lit]
            out.append(Fact(f'Searching only the exact text {lit} finds {n(exact)} records; the other {n(total - exact)} '
                            f'{"is" if total - exact == 1 else "are"} spelled {join(chr(34) + k + chr(34) for _, k in others)}, '
                            f'which a case-insensitive count includes.', src.sid, band_loc(c, f'records where Street = "{lit}" exactly'),
                            must=[exact, total - exact], keep=True))
        elif out and names[0] == lab:
            continue
        else:
            out.append(Fact(f'Ignoring letter case, {title(lab)} has {n(total)} DCC records: '
                            + join(f'{n(v)} spelled "{k}"' for v, k in spell) + '.', src.sid,
                            band_loc(c, f'records where Street (case-insensitive) = {lab}, split by exact spelling'),
                            must=[total] + [v for v, _ in spell], keep=True))
    g = c.guide_fact(r'Ignore English letter case')
    if out and g:
        out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
    return out


@skill
def missing_height(c: Ctx):
    """Enregistrements sans bande de hauteur, éventuellement restreints à un état cité."""
    if c.band is None or not _has(c.low, r'no height (band|value)', r'without a height', r'height is (null|missing)'):
        return []
    src = c.band_src
    cond = find_labels(c.q.text, c.short_labels('Condition'))
    out = []
    if cond:
        full = c.short_labels('Condition')[cond[0]]
        k = sum(1 for r in c.band if r['Condition'] == full and r['Height'] is None)
        out.append(Fact(f'{n(k)} DCC records marked {cond[0]} have no Height band (Height is null).', src.sid,
                        band_loc(c, f'records where Condition="{full}" and Height is null'), must=[k], keep=True))
    else:
        k = sum(1 for r in c.band if r['Height'] is None)
        out.append(Fact(f'{n(k)} DCC records have no Height value (null), which is {pct(k, len(c.band))}% of all {n(len(c.band))} records.',
                        src.sid, band_loc(c, 'records where Height is null, against all records'), must=[k, pct(k, len(c.band))], keep=True))
    if _has(c.low, r'zero', r'measured'):
        g = c.guide_fact(r'unknown height')
        if g:
            out.append(Fact('No: under the Analysis conventions a record with unknown height does not satisfy a known height-band criterion, '
                            'and it is not a measured zero.', g[0].sid, g[1], claim=g[2], keep=True))
    return out


@skill
def condition_share(c: Ctx):
    """Effectif d'un état cité et sa part selon deux dénominateurs."""
    if c.band is None or not _has(c.low, r'percentage') or not _has(c.low, r'denominator', r'recorded condition', r'of all'):
        return []
    labels = c.short_labels('Condition')
    cond = find_labels(c.q.text, labels)
    if not cond or _has(c.low, r'starts with', r'no height'):
        return []
    full, src, total = labels[cond[0]], c.band_src, len(c.band)
    k = sum(1 for r in c.band if r['Condition'] == full)
    rec = sum(1 for r in c.band if not blank(r['Condition']))
    return [Fact(f'{n(k)} DCC rows are marked {full}.', src.sid, band_loc(c, f'records where Condition="{full}"'), must=[k], keep=True),
            Fact(f'That is {pct(k, total)}% of all {n(total)} DCC rows, and {pct(k, rec)}% of the {n(rec)} rows that have a recorded Condition '
                 f'({n(total - rec)} rows have none).', src.sid, band_loc(c, 'field Condition: all records, and records where Condition is not null'),
                 must=[pct(k, total), pct(k, rec)], keep=True)]


@skill
def prefix_group(c: Ctx):
    """Groupe défini par un préfixe de texte cité, et part d'un état dans ce groupe."""
    m = re.search(r'starts with ([A-Z][\w-]*)', c.q.text)
    if c.band is None or not m:
        return []
    prefix = m.group(1) + (' ' if _has(c.low, r'followed by a space') else '')
    col = next((k for k in ('Species', 'Street', 'Condition', 'Age') if re.search(rf'\b{k}\b', c.q.text)), 'Species')
    grp = [r for r in c.band if r[col] and r[col].startswith(prefix)]
    src, labels = c.band_src, c.short_labels('Condition')
    out = [Fact(f'{n(len(grp))} DCC records have {col} text starting with "{prefix}".', src.sid,
                band_loc(c, f'records where {col} starts with "{prefix}"'), must=[len(grp)], keep=True)]
    for short in find_labels(c.q.text, labels)[:1]:
        k = sum(1 for r in grp if r['Condition'] == labels[short])
        out.append(Fact(f'{n(k)} of them are {short}, which is {pct(k, len(grp))}% of that group.', src.sid,
                        band_loc(c, f'same records, Condition="{labels[short]}"'), must=[k, pct(k, len(grp))], keep=True))
    return out


@skill
def category_counts(c: Ctx):
    """Effectifs de libellés cités (Age, Condition, Species) et croisement libellé × état."""
    if c.band is None or _has(c.low, r'poor-and-tall', r'percentage', r'starts with', r'no height', r'distinct', r'spread band', r'lower edge'):
        return []
    if c.code is not None and _has(c.low, r'\bdlr\b'):
        return []
    src, out = c.band_src, []
    age, cond = c.short_labels('Age'), c.short_labels('Condition')
    species = {v for v in {r['Species'] for r in c.band if r['Species']} if len(v.split()) >= 2}
    sp = find_labels(c.q.text, species)
    masked = c.q.text
    for s in sp:
        masked = masked.replace(s, ' ')
    a_hits, c_hits = find_labels(masked, age), find_labels(masked, cond)
    if sp:
        rows = [r for r in c.band if r['Species'] == sp[0]]
        out.append(Fact(f'{n(len(rows))} DCC rows are labelled {sp[0]}.', src.sid, band_loc(c, f'records where Species="{sp[0]}"'),
                        must=[len(rows)], keep=True))
        for short in c_hits[:1]:
            k = sum(1 for r in rows if r['Condition'] == cond[short])
            rest = Counter('no Condition' if r['Condition'] is None else r['Condition'].split(' (')[0] for r in rows if r['Condition'] != cond[short])
            parts = [f'{v} have {k2}' if k2 == 'no Condition' else f'{v} ' + ('is' if v == 1 else 'are') + f' marked {k2}' for k2, v in rest.most_common()]
            tail = f' ({join(parts)})' if rest else ''
            out.append(Fact((f'Yes: {n(k)} of them also have a {short} condition{tail}.' if k else f'No: none of them has a {short} condition{tail}.'),
                            src.sid, band_loc(c, f'records where Species="{sp[0]}", field Condition'), must=[k] if k else [], keep=True))
        if _has(c.low, r'existing trees?', r'confirmed'):
            g = c.guide_fact(r'not an asserted current census')
            out.append(Fact(f'No, that does not make them confirmed existing trees: the Species field itself labels each of these rows as a '
                            f'"{sp[0]}", and the Analysis conventions describe the files as historic inventory resources, not a census of living trees.',
                            g[0].sid if g else src.sid, g[1] if g else band_loc(c, f'records where Species="{sp[0]}"'), claim=g[2] if g else '', keep=True))
        return out
    hits = [('Age', s, age[s]) for s in a_hits] + [('Condition', s, cond[s]) for s in c_hits]
    if not hits or not _has(c.low, r'how many', r'number'):
        return []
    parts = []
    for col, short, full in hits:
        k = sum(1 for r in c.band if r[col] == full)
        parts.append((col, short, full, k))
    if len(parts) == 1:
        col, short, full, k = parts[0]
        out.append(Fact(f'{n(k)} DCC records have {col} "{full}".', src.sid, band_loc(c, f'records where {col}="{full}"'), must=[k], keep=True))
    else:
        out.append(Fact('DCC has ' + join(f'{n(k)} records with {col} "{full}"' for col, short, full, k in parts) + '.', src.sid,
                        band_loc(c, 'records where ' + ' / '.join(f'{col}="{full}"' for col, short, full, k in parts)),
                        must=[k for *_, k in parts], keep=True))
        if _has(c.low, r'separate', r'apart', r'distinct categor'):
            out.append(Fact(f'These are separate {parts[0][0]} categories, so the two counts are reported side by side and not added together.',
                            src.sid, band_loc(c, f'field {parts[0][0]}')))
    if _has(c.low, r'average', r'mean') and _has(c.low, r'years?'):
        col = parts[0][0]
        numeric = any(re.fullmatch(r'\s*\d+(\.\d+)?\s*', str(r[col])) for r in c.band if r[col] is not None)
        if not numeric:
            out.append(Fact(f'No: {col} holds text categories describing a life stage (for example "{parts[0][2]}"), not a number of years, '
                            f'so these labels cannot be averaged into an average age in years.', src.sid,
                            band_loc(c, f'field {col}, distinct values'), keep=True))
    return out


@skill
def schema_and_dates(c: Ctx):
    """Présence de colonnes de coordonnées ou de date dans l'export ; dates du portail."""
    if c.band is None:
        return []
    src, keys, out = c.band_src, list(c.band[0]), []
    if _has(c.low, r'x/y', r'latitude', r'longitude', r'coordinate'):
        geo = [k for k in keys if re.search(r'^(x|y|lat|lon|lng|latitude|longitude|easting|northing|geom|geometry|coord)', k, re.I)]
        if geo:
            out.append(Fact(f'Yes: the DCC export has the coordinate columns {join(geo)}.', src.sid, band_loc(c, 'field names'), keep=True))
        else:
            out.append(Fact(f'No: the supplied DCC export has no X/Y or latitude/longitude columns. Its fields are {join(keys)}.', src.sid,
                            band_loc(c, 'field names of every record'), keep=True))
        if _has(c.low, r'street') and _has(c.low, r'null'):
            k = sum(1 for r in c.band if r['Street'] is None)
            out.append(Fact(f'{n(k)} records have Street recorded as null.', src.sid, band_loc(c, 'records where Street is null'), must=[k], keep=True))
    if _has(c.low, r'observation date', r'per-record', r'survey date', r'inspection date'):
        dated = [k for k in keys if re.search(r'date|year|time|survey|inspect|updated|modified', k, re.I)]
        if dated:
            out.append(Fact(f'The DCC rows carry the date-like field(s) {join(dated)}.', src.sid, band_loc(c, 'field names'), keep=True))
        else:
            out.append(Fact(f'No: the DCC rows have no per-record observation date, so they cannot confirm any tree\'s condition in '
                            f'{(re.search(r"(?:January|February|March|April|May|June|July|August|September|October|November|December) [0-9]{4}", c.q.text) or re.search("this period", "this period")).group(0)}. '
                            f'The fields are {join(keys)}.', src.sid, band_loc(c, 'field names of every record'), keep=True))
        m = c.meta_for(src)
        if _has(c.low, r'portal', r'file-update', r'update date', r'metadata') and not dated:
            if m:
                s, res = m
                res0 = next((r for r in res.get('resources', []) if r.get('total_record_count') == len(c.band)), {})
                dates = [f'{k} {str(v)[:10]}' for k, v in (('issued', res.get('issued')), ('updated', res.get('updated')),
                                                           ('resource last_modified', res0.get('last_modified'))) if v]
                out.append(Fact(f'No: the portal dates ({join(dates)}) describe when the dataset file and its metadata were published or updated, '
                                f'not when each tree was observed, so they cannot stand in for an observation date.', s.sid,
                                f'{s.name}, result.issued, result.updated, result.resources[].last_modified', keep=True))
            else:
                out.append(Fact('No: a portal file-update date says when the file was published, not when each tree was observed, '
                                'so it cannot stand in for an observation date.', src.sid, band_loc(c, 'field names of every record'), keep=True))
    return out


@skill
def id_keys(c: Ctx):
    """Lignes, identifiants distincts et répétés ; chaîne d'identifiant citée."""
    if c.band is None or not _has(c.low, r'\bid\b'):
        return []
    src, out = c.band_src, []
    ids = Counter(r['ID'] for r in c.band)
    lit = re.search(r'ID value (\S+)', c.q.text)
    if lit and ids.get(lit.group(1).rstrip('?.,;:')):
        v = lit.group(1).rstrip('?.,;:')
        rows = [r for r in c.band if r['ID'] == v]
        streets = len({r['Street'] for r in rows})
        species = len({r['Species'] for r in rows})
        out.append(Fact(f'{n(len(rows))} DCC rows have the exact ID string "{v}".', src.sid, band_loc(c, f'records where ID="{v}"'),
                        must=[len(rows)], keep=True))
        if _has(c.low, r'zero', r'one (confirmed )?tree', r'number'):
            g = c.guide_fact(r'Preserve literal IDs')
            same = streets == 1 and species == 1
            out.append(Fact((f'No: the Analysis conventions say to preserve literal IDs, so the string should stay as text. ' if g else 'No: the ID is stored as text. ')
                            + (f'The rows share one Street and Species, but a shared ID alone does not confirm a single tree.' if same else
                               f'These rows are not one tree: they carry {streets} different Street values and {species} different Species labels.'),
                            g[0].sid if g else src.sid, g[1] if g else band_loc(c, f'records where ID="{v}"'), claim=g[2] if g else '', keep=True))
            out.append(Fact(f'The {n(len(rows))} rows with ID "{v}" carry {streets} Street values and {species} Species labels.', src.sid,
                            band_loc(c, f'records where ID="{v}", fields Street and Species'), kind='doc'))
        return out
    if _has(c.low, r'distinct id', r'id values', r'dedup'):
        rep = sum(1 for v in ids.values() if v > 1)
        total = len(c.band)
        out.append(Fact(f'DCC has {n(total)} rows and {n(len(ids))} distinct ID values; {n(rep)} ID values occur more than once.', src.sid,
                        band_loc(c, 'field ID, all records'), must=[total, len(ids), rep], keep=True))
        if _has(c.low, r'dedup', r'discard'):
            out.append(Fact(f'An ID-only deduplication would discard {n(total - len(ids))} rows.', src.sid,
                            band_loc(c, 'field ID, rows beyond the first for each repeated value'), must=[total - len(ids)], keep=True))
        g = c.guide_fact(r'Count records unless')
        if g and _has(c.low, r'inventory total', r'quote'):
            out.append(Fact(f'Under the Analysis conventions counts mean records, so the inventory total to quote is the {n(total)} rows, '
                            f'not the deduplicated figure.', g[0].sid, g[1], claim=g[2]))
    return out


NON_SPECIES_STRONG = r'location|stump|vacant|dead|unknown|\bpit\b'
NON_SPECIES = r'mixed|\bspp\b|group|various|other'


@skill
def label_inventory(c: Ctx):
    """Nombre de libellés distincts d'un champ de nom d'essence, dans un export ou dans les deux."""
    if not _has(c.low, r'distinct') or not _has(c.low, r'label'):
        return []
    out, shown = [], []
    for rows, src, col, tag in ((c.band, c.band_src, 'Species', 'DCC'), (c.code, c.code_src, 'Common_nam', 'DLR')):
        if rows is None:
            continue
        labels = Counter(r[col] for r in rows if r[col] is not None)
        none = sum(1 for r in rows if r[col] is None)
        empty = sum(1 for k in labels if not k.strip())
        odd = [k for k, _ in labels.most_common() if re.search(NON_SPECIES_STRONG, k, re.I)] \
            + [k for k, _ in labels.most_common() if re.search(NON_SPECIES, k, re.I) and not re.search(NON_SPECIES_STRONG, k, re.I)]
        shown.append((tag, col, len(labels), none, odd, src, empty))
    if len(shown) == 1:
        tag, col, k, none, odd, src, empty = shown[0]
        out.append(Fact(f'{tag} has {n(k)} distinct non-null {col} labels, and {n(none)} rows have no label.', src.sid,
                        f'{src.name}, field {col}: distinct non-null values and nulls', must=[k, none], keep=True))
        if _has(c.low, r'biological species', r'species count', r'count of .*species'):
            ex = join(f'"{x}"' for x in odd[:3])
            out.append(Fact(f'No: the labels are free text, and some are not species at all (for example {ex}), so the distinct-label count '
                            f'is not necessarily a count of biological species.' if odd else
                            'No: the labels are free text, so spelling or naming variants can split one species across labels; the count is not '
                            'necessarily a count of biological species.', src.sid, f'{src.name}, field {col}, distinct values', keep=True))
    elif len(shown) == 2:
        out.append(Fact(join(f'{tag} has {n(k)} distinct non-null {col} labels' + (' (one of them is blank text)' if s[6] == 1 else '')
                             for s in shown for tag, col, k in [s[:3]]) + '.', shown[0][5].sid,
                        f'{shown[0][5].name}, field {shown[0][1]}: distinct non-null values', must=[s[2] for s in shown], keep=True))
        out.append(Fact(f'{shown[1][0]} label count: {n(shown[1][2])} distinct non-null {shown[1][1]} values.', shown[1][5].sid,
                        f'{shown[1][5].name}, field {shown[1][1]}: distinct non-null values', kind='doc'))
        if _has(c.low, r'biodiversity', r'rank', r'richer', r'more diverse'):
            ex = [f'"{s[4][0]}" in {s[0]}' for s in shown if s[4]]
            out.append(Fact(f'No: a larger label count is not enough to rank biodiversity. The two fields are recorded differently '
                            f'({shown[0][1]} in {shown[0][0]}, {shown[1][1]} in {shown[1][0]}), both include labels that are not species'
                            + (f' (for example {join(ex)})' if ex else '') +
                            ', and the files are selected historic inventories rather than complete, comparable surveys.',
                            shown[0][5].sid, f'{shown[0][5].name}, field {shown[0][1]}, distinct values', keep=True))
    return out


@skill
def crown_area(c: Ctx):
    """Aire d'un cercle pour une bande de diamètre citée, et effectif de cette bande."""
    m = re.search(r'(\d+)\s*[–-]\s*(\d+)\s*m\b', c.q.text)
    if c.band is None or not m or not _has(c.low, r'circular', r'circle', r'crown'):
        return []
    a, b = int(m.group(1)), int(m.group(2))
    band = next((v for v in {r['Spread'] for r in c.band if r['Spread']} if re.match(rf'0?{a}\s*-\s*0?{b}\s*m', v)), None)
    if band is None:
        return []
    src = c.band_src
    k = sum(1 for r in c.band if r['Spread'] == band)
    lo, hi = math.pi * a * a / 4, math.pi * b * b / 4
    out = [Fact(f'A circular crown with a diameter of {a} to {b} m has an area of {rnd(lo, 2)} to {rnd(hi, 2)} square metres.', src.sid,
                band_loc(c, f'field Spread, band "{band}"'), must=[rnd(lo, 2), rnd(hi, 2)], keep=True),
           Fact(f'{n(k)} DCC records carry the "{band}" Spread band.', src.sid, band_loc(c, f'records where Spread="{band}"'), must=[k], keep=True)]
    if _has(c.low, r'canopy cover', r'measured'):
        g = c.guide_fact(r'circular-crown exercise')
        out.append(Fact('No: adding those circles would not give measured canopy cover. The circle is an assumption applied to a diameter band, '
                        'not observed canopy geometry, and the export has no positions from which overlap could be worked out.',
                        g[0].sid if g else src.sid, g[1] if g else band_loc(c, 'field names'), claim=g[2] if g else '', keep=True))
    return out


@skill
def lower_edge_mean(c: Ctx):
    """Moyenne des bords inférieurs de bande, selon la table de correspondance du guide."""
    if c.band is None or not _has(c.low, r'lower edge', r'lower-edge'):
        return []
    m = re.search(r'use ([\d, ]+) metres for the \w+ \w+ bands ((?:"[^"]+"[, ]*)+)', c.guide_text)
    if not m:
        return []
    edges = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', m.group(1))]
    bands = re.findall(r'"([^"]+)"', m.group(2))
    low = dict(zip(bands, edges))
    vals = [low[r['Height']] for r in c.band if r['Height'] in low]
    src, g = c.band_src, c.guide_fact(r'lower-edge height calculation')
    out = [Fact(f'{n(len(vals))} DCC records have a height band and can be used, and the mean of the bands\' lower edges is {rnd(sum(vals) / len(vals), 2)} m.',
                src.sid, band_loc(c, 'records where Height is not null, lower edges ' + '/'.join(num(e) for e in edges)),
                must=[len(vals), rnd(sum(vals) / len(vals), 2)], keep=True)]
    if _has(c.low, r'upper bound', r'observed mean', r'exact'):
        open_band = next((b for b in bands if re.match(r'over|above|more than|>', b, re.I)), None)
        g2 = c.guide_fact(r'conservative band-bound')
        out.append(Fact((f'No: the top band "{open_band}" has no upper limit, so the bands give no finite upper bound, ' if open_band else
                         'No: ') + 'and banded data cannot give an exact observed mean; the figure is a conservative lower-bound calculation.',
                        (g2 or g or (src,))[0].sid, (g2 or g)[1] if (g2 or g) else band_loc(c, 'field Height'), claim=(g2 or g)[2] if (g2 or g) else '', keep=True))
    if g:
        out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
    return out


# =================================================================== export à codes numériques
def _mean(vals):
    return sum(vals) / len(vals)


@skill
def area_summaries(c: Ctx):
    """Effectif et moyenne brute d'Act_height pour une ou deux zones citées ; filtre strictement positif."""
    if c.code is None or not _has(c.low, r'act_height', r'mean', r'average') or _has(c.low, r'maximum', r'height code', r'tree_code'):
        return []
    src = c.code_src
    found = []
    for col in ('Location', 'Site_name'):
        for v in find_labels(c.q.text, {r[col].strip() for r in c.code if not blank(r[col])}):
            if all(v != f[1] for f in found):
                found.append((col, v))
    if not found:
        return []
    stats = []
    for col, v in found[:2]:
        rows = [r for r in c.code if r[col].strip() == v]
        vals = [r['Act_height'] for r in rows if isinstance(r['Act_height'], (int, float))]
        stats.append((col, v, rows, vals))
    out = []
    if _has(c.low, r'positive'):
        col, v, rows, vals = stats[0]
        pos = [x for x in vals if x > 0]
        gone = [r for r in rows if not r['Act_height'] > 0]
        out.append(Fact(f'For {v}, the raw mean Act_height is {rnd(_mean(vals), 2)} over all {n(len(vals))} records; keeping only strictly positive '
                        f'values gives {rnd(_mean(pos), 2)} over {n(len(pos))} records, so {n(len(gone))} records are removed.', src.sid,
                        code_loc(c, f'records where {col}="{v}", field Act_height; then Act_height > 0'),
                        must=[rnd(_mean(vals), 2), rnd(_mean(pos), 2), len(gone)], keep=True))
        if _has(c.low, r'bad measurement', r'error', r'invalid', r'identify'):
            zero = all(r['Act_height'] == 0 for r in gone)
            labs = Counter(r['Common_nam'].strip() for r in gone if r['Common_nam'].strip()).most_common(2)
            out.append(Fact(f'No: the filter only shows that those {n(len(gone))} stored values are {"zero" if zero else "not positive"}; it does not identify them '
                            f'as bad measurements. They include records labelled {join(f"{k} ({v2})" for k, v2 in labs)}, so a zero can simply go with a record that is not a standing tree.',
                            src.sid, code_loc(c, f'records where {col}="{v}" and Act_height <= 0, field Common_nam'), keep=True))
        return out
    if len(stats) == 1:
        col, v, rows, vals = stats[0]
        out.append(Fact(f'{v} has {n(len(rows))} DLR records, and the mean of their recorded Act_height values is {rnd(_mean(vals), 2)}, '
                        f'using every matching record{" (zeros included)" if any(x == 0 for x in vals) else ""}.', src.sid,
                        code_loc(c, f'records where {col}="{v}", field Act_height'), must=[len(rows), rnd(_mean(vals), 2)], keep=True))
    else:
        (c1, v1, r1, a1), (c2, v2, r2, a2) = stats
        out.append(Fact(f'{v1} has {n(len(r1))} DLR records with a raw mean Act_height of {rnd(_mean(a1), 2)}; {v2} has {n(len(r2))} records '
                        f'with a raw mean of {rnd(_mean(a2), 2)}.', src.sid, code_loc(c, f'records where {c1}="{v1}", field Act_height'),
                        must=[len(r1), len(r2), rnd(_mean(a1), 2), rnd(_mean(a2), 2)], keep=True))
        more = v1 if len(r1) > len(r2) else v2
        high = v1 if _mean(a1) > _mean(a2) else v2
        out.append(Fact(f'{more} has more records, and {high} has the higher mean.' if more != high else
                        f'{more} has both more records and the higher mean.', src.sid, code_loc(c, f'records where {c2}="{v2}", field Act_height'), keep=True))
    return out


@skill
def record_lookup(c: Ctx):
    """Lecture d'un enregistrement cité par son Tree_code."""
    m = re.search(r'(?:tree_code|record)\s+(\d+)', c.low)
    if c.code is None or not m:
        return []
    code = int(m.group(1))
    r = next((x for x in c.code if x['Tree_code'] == code), None)
    if r is None:
        return [Fact(f'No DLR record has Tree_code {code}.', c.code_src.sid, code_loc(c, f'field Tree_code = {code}'), keep=True)]
    src, out = c.code_src, []
    loc = code_loc(c, f'record Tree_code={code}')
    asked = [k for k in r if k not in ('_id', 'FID', 'Tree_code') and re.search(rf'(?<![\w]){re.escape(k.lower())}(?![\w])', c.low)]
    if asked and _has(c.low, r'what are', r'read', r'values?'):
        out.append(Fact(f'Record Tree_code {code} has ' + join(f'{k} {num(r[k]) if isinstance(r[k], (int, float)) else r[k]}' for k in asked) + '.',
                        src.sid, loc + ', fields ' + ', '.join(asked), must=[num(r[k]) for k in asked if isinstance(r[k], (int, float))], keep=True))
    m2 = c.meta_for(src)
    if _has(c.low, r'newly planted', r'planted this year', r'age=0', r'age 0'):
        when = re.search(r'\b(19|20)\d{2}\b', (m2[1].get('title') or '') + ' ' + (m2[1].get('notes') or '')) if m2 else None
        out.append(Fact(f'No: Age is a numeric class code with no documented meaning in the supplied files, so Age={r["Age"]} does not establish that the tree '
                        f'was newly planted this year. The same record has Act_height {num(r["Act_height"])}'
                        + (f', and the publisher describes the data as trees recorded in {when.group(0)}.' if when else '.'),
                        src.sid, loc + ', fields Age and Act_height', keep=True))
        if when:
            out.append(Fact(m2[1].get('notes', '').split('.')[0] + '.', m2[0].sid, f'{m2[0].name}, result.notes', kind='doc'))
    if _has(c.low, r'ownership', r'public access', r'council-owned', r'owned'):
        keys = [k for k in r if re.search(r'own|access|tenure|public|private', k, re.I)]
        place = f'Its Tree_locn text reads "{r["Tree_locn"]}"'
        note = ''
        if m2 and re.search(r'information purposes only', m2[1].get('notes') or ''):
            note = ' The publisher also says the data is for information purposes only and is only a partial representation.'
        out.append(Fact((f'No. Inclusion in the inventory does not establish council ownership or current public access for record {code}. {place}, '
                         f'and the export has no ownership or access field.{note}') if not keys else
                        f'The export has the field(s) {join(keys)} for record {code}.', src.sid, loc + ', field Tree_locn; field names', keep=True))
        if note:
            out.append(Fact('Please note this data is for information purposes only and may not be an exact representation of the infrastructure.',
                            m2[0].sid, f'{m2[0].name}, result.notes', kind='doc'))
    return out


@skill
def maximum_height(c: Ctx):
    """Maximum stocké d'Act_height, enregistrements qui l'atteignent, et ce qu'ils disent de leur emplacement."""
    if c.code is None or not _has(c.low, r'maximum act_height', r'max(imum)? .*act_height', r'tallest'):
        return []
    src = c.code_src
    mx = max(r['Act_height'] for r in c.code)
    rows = [r for r in c.code if r['Act_height'] == mx]
    codes = join(f'{r["Tree_code"]}' for r in rows)
    out = []
    if _has(c.low, r'location text', r'map', r'place them'):
        out.append(Fact(f'The {n(len(rows))} records at the maximum Act_height ({num(mx)}) have only short Tree_locn text: '
                        + join(f'"{r["Tree_locn"]}" (Tree_code {r["Tree_code"]})' for r in rows) + '. '
                        + ('Their Site_name and Location fields are blank.' if all(blank(r['Site_name']) and blank(r['Location']) for r in rows)
                           else 'Site_name / Location: ' + join(f'"{r["Site_name"].strip()}" / "{r["Location"].strip()}"' for r in rows) + '.'),
                        src.sid, code_loc(c, f'records where Act_height={num(mx)}, fields Tree_locn, Site_name, Location'), keep=True))
        geo = [k for k in c.code[0] if re.search(r'^(x|y|lat|lon|lng|easting|northing|geom|coord)', k, re.I)]
        if not geo:
            out.append(Fact('No: the supplied export has no coordinate fields, and these text fragments name no street, site or area, '
                            'so the records cannot be placed reliably on a map from this export alone.', src.sid,
                            code_loc(c, 'field names of every record'), keep=True))
        return out
    out.append(Fact(f'The stored maximum Act_height is {num(mx)}, attained by Tree_code {codes}.', src.sid,
                    code_loc(c, f'records where Act_height={num(mx)}, field Tree_code'), must=[num(mx)], keep=True))
    alt = re.search(r'to (\d+(?:\.\d+)?)', c.low)
    if _has(c.low, r'silently', r'chang', r'correct', r'justified'):
        g = c.guide_fact(r'Report the recorded numerical statistic')
        out.append(Fact(f'No: nothing in the supplied files documents a correction, so silently changing it'
                        + (f' to {alt.group(1)}' if alt else '') + ' is not justified. The recorded value should be reported as stored and, '
                        'if it looks implausible, flagged for checking with the publisher.', g[0].sid if g else src.sid,
                        g[1] if g else code_loc(c, 'field Act_height'), claim=g[2] if g else '', keep=True))
    return out


@skill
def exclusion_screen(c: Ctx):
    """Retrait de libellés cités exactement ; effectif de chacun et reste."""
    if c.code is None or not _has(c.low, r'remove', r'exclud'):
        return []
    labels = find_labels(c.q.text, {r['Common_nam'] for r in c.code if not blank(r['Common_nam'])})
    if not labels and _has(c.low, r'exclusion screen', r'screening exercise'):
        m = re.search(r'removes only Common_nam exactly ((?:"[^"]+"(?:, | and )?)+)', c.guide_text)
        labels = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    if not labels or _has(c.low, r'positive'):
        return []
    src = c.code_src
    cnt = [(lab, sum(1 for r in c.code if r['Common_nam'] == lab)) for lab in labels]
    gone = sum(k for _, k in cnt)
    left = len(c.code) - gone
    out = [Fact(f'The screen removes {join(f"{n(k)} {lab} records" for lab, k in cnt)}, {n(gone)} in all, leaving {n(left)} of the {n(len(c.code))} DLR records.',
                src.sid, code_loc(c, 'records where Common_nam = ' + ' / '.join(f'"{lab}"' for lab in labels)),
                must=[k for _, k in cnt] + [left], keep=True)]
    if _has(c.low, r'living', r'census', r'verified'):
        g = c.guide_fact(r'does not certify')
        out.append(Fact('No: the remainder is not a verified living-tree census. The screen removes only those exact labels and does not certify the '
                        'remaining records as living trees.', g[0].sid if g else src.sid, g[1] if g else code_loc(c, 'field Common_nam'),
                        claim=g[2] if g else '', keep=True))
    return out


@skill
def zero_and_positive(c: Ctx):
    """Valeurs nulles d'Act_height par libellé ; lignes conservées par deux filtres « > 0 »."""
    if c.code is None:
        return []
    src, out = c.code_src, []
    if _has(c.low, r'height\s*>\s*0') and _has(c.low, r'act_height\s*>\s*0'):
        a = sum(1 for r in c.code if r['Height'] > 0)
        b = sum(1 for r in c.code if r['Act_height'] > 0)
        out.append(Fact((f'Yes, the two filters retain different numbers of rows: ' if a != b else 'No, the two filters retain the same number of rows: ')
                        + f'Height>0 keeps {n(a)} of the {n(len(c.code))} DLR rows, while Act_height>0 keeps {n(b)}.', src.sid,
                        code_loc(c, 'records where Height > 0; records where Act_height > 0'), must=[a, b], keep=True))
        if a != b:
            out.append(Fact(f'The two fields are therefore not interchangeable: {n(abs(a - b))} rows pass one filter but not the other.', src.sid,
                            code_loc(c, 'fields Height and Act_height')))
        return out
    if _has(c.low, r'act_height\s*=\s*0', r'zero-valued', r'zero act_height'):
        zero = [r for r in c.code if r['Act_height'] == 0]
        lab = (find_labels(c.q.text, {r['Common_nam'] for r in c.code}) or ['Stump'])[0]
        other = sum(1 for r in zero if r['Common_nam'] != lab)
        out.append(Fact((f'Yes: ' if other else 'No: ') + f'{n(len(zero))} DLR records have Act_height=0, and {n(other)} of them are not labelled {lab} '
                        f'({n(len(zero) - other)} are).', src.sid, code_loc(c, f'records where Act_height=0, split by Common_nam = "{lab}"'),
                        must=[len(zero), other], keep=True))
    return out


@skill
def class_code(c: Ctx):
    """Lignes portant un code de classe cité et plage d'Act_height observée."""
    m = re.search(r'\b(height|spread|trunk|age) code (\d+)', c.low)
    if c.code is None or not m or c.band is not None and _has(c.low, r'newly planted'):
        return []
    col, code = m.group(1).capitalize(), int(m.group(2))
    rows = [r for r in c.code if r[col] == code]
    if not rows or not _has(c.low, r'act_height', r'range'):
        return []
    src = c.code_src
    vals = [r['Act_height'] for r in rows]
    lo, hi = min(vals), max(vals)
    out = [Fact(f'{n(len(rows))} DLR records have {col} code {code}, and their raw Act_height values range from {num(lo)} to {num(hi)}.', src.sid,
                code_loc(c, f'records where {col}={code}, field Act_height'), must=[len(rows), num(lo), num(hi)], keep=True)]
    if _has(c.low, r'metre', r'meter', r'measurement'):
        inside = lo <= code <= hi
        out.append(Fact((f'No: {col} is a class code, not a measurement. ' if not inside else f'Not on this evidence: {col} is an undocumented class code. ')
                        + f'Rows with code {code} have Act_height between {num(lo)} and {num(hi)}'
                        + (f', nowhere near {code}' if not inside else '') + ', and the supplied files do not document what the codes mean.',
                        src.sid, code_loc(c, f'records where {col}={code}, minimum and maximum of Act_height'), keep=True))
    return out


@skill
def blank_text(c: Ctx):
    """Contrôles de texte vide après suppression des espaces : Location et Site_name."""
    if c.code is None or not _has(c.low, r'blank', r'nonblank', r'trim', r'missing'):
        return []
    if not _has(c.low, r'location', r'site_name'):
        return []
    src, total, out = c.code_src, len(c.code), []
    if _has(c.low, r'null') and _has(c.low, r'site_name'):
        nulls = sum(1 for r in c.code if r['Site_name'] is None)
        blanks = sum(1 for r in c.code if r['Site_name'] is not None and not r['Site_name'].strip())
        out.append(Fact((f'Yes: ' if blanks else 'No: ') + f'a null check finds {n(nulls)} null Site_name values, but a trim-aware check finds {n(blanks)} '
                        f'DLR records whose Site_name is blank once spaces are removed.', src.sid,
                        code_loc(c, 'field Site_name: is null; empty after trimming'), must=[nulls, blanks], keep=True))
        g = c.guide_fact(r'null-only check differs')
        if g:
            out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
    elif _has(c.low, r'site_name'):
        bl = [r for r in c.code if blank(r['Location'])]
        with_site = sum(1 for r in bl if not blank(r['Site_name']))
        both = len(bl) - with_site
        out.append(Fact(f'Among the {n(len(bl))} DLR rows with blank Location text, {n(with_site)} still have a nonblank Site_name and {n(both)} '
                        f'have both fields blank' + (', so the two fields are not always missing together.' if with_site else
                                                     ', so the two fields are always missing together.'), src.sid,
                        code_loc(c, 'records where Location is empty after trimming, split by Site_name empty after trimming'),
                        must=[with_site, both], keep=True))
    else:
        k = sum(1 for r in c.code if not blank(r['Location']))
        out.append(Fact(f'After trimming spaces, {n(k)} DLR records have nonblank Location text, which is {pct(k, total)}% of the full export of '
                        f'{n(total)} records.', src.sid, code_loc(c, 'records where Location is not empty after trimming, against all records'),
                        must=[k, pct(k, total)], keep=True))
    return out


# =================================================================== les deux exports ensemble
@skill
def cross_exports(c: Ctx):
    """Comparabilité des champs de hauteur et d'âge entre les deux exports."""
    if c.band is None or c.code is None:
        return []
    out = []
    if _has(c.low, r'combined mean', r'averaging', r'midpoint') and _has(c.low, r'height'):
        bands = sorted({r['Height'] for r in c.band if r['Height']})
        codes = sorted({r['Height'] for r in c.code})
        numeric_band = all(re.fullmatch(r'-?\d+(\.\d+)?', str(b)) for b in bands)
        if not numeric_band:
            out.append(Fact(f'No: the two inputs are not already comparable. DCC Height is a text band (for example "{bands[1] if len(bands) > 1 else bands[0]}"), '
                            f'so a midpoint is an assumed value, not a measurement; DLR Height is an integer class code from {codes[0]} to {codes[-1]} '
                            f'with no documented unit or meaning.', c.band_src.sid, band_loc(c, 'field Height, distinct values'), keep=True))
            out.append(Fact('Averaging them together would mix band estimates with class codes and would not give a valid combined mean tree height.',
                            c.code_src.sid, code_loc(c, 'field Height, distinct values')))
            g = c.guide_fact(r'not midpoint imputation') or c.guide_fact(r'undocumented class-code')
            if g:
                out.append(Fact(g[2], g[0].sid, g[1], kind='doc'))
    m = re.search(r'age code (\d+)', c.low)
    if m:
        code = int(m.group(1))
        k = sum(1 for r in c.code if r['Age'] == code)
        age = c.short_labels('Age')
        lab = find_labels(c.q.text, set(age.values()) | set(age))
        if lab:
            full = age.get(lab[0], lab[0])
            k2 = sum(1 for r in c.band if r['Age'] == full)
            out.append(Fact(f'DLR has {n(k)} entries with Age code {code}; DCC has {n(k2)} records with the explicit label "{full}".', c.code_src.sid,
                            code_loc(c, f'records where Age={code}'), must=[k, k2], keep=True))
            out.append(Fact(f'No: they cannot be counted as the same age group. DLR Age is a numeric class code whose meaning is not documented in the '
                            f'supplied files, while the DCC value is an explicit text category.', c.band_src.sid,
                            band_loc(c, f'records where Age="{full}"'), keep=True))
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
                if all(f.text != g.text for g in facts):
                    facts.append(f)
    return facts, used
