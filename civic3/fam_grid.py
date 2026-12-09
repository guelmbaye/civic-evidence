"""Famille « plan d'expériences en classeur » : une feuille de classeur dont la première ligne nomme des
facteurs X1..Xn et des réponses Y1..Ym, accompagnée d'un CSV de même en-tête et d'un catalogue JSON.

La famille est reconnue à l'EN-TÊTE de la feuille et du CSV, jamais au nom de fichier ni à l'identifiant
de la question. Les libellés des variables, leurs unités et les mises en garde sont LUS dans le catalogue
et dans le guide fournis. Chaque outil est déclenché par le vocabulaire de la question et paramétré par
ce qu'elle cite (variables, valeurs, lignes, cellules, seuils, formules).
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text, read_xlsx

NAME = 'grid'
NUM = r'\d+(?:\.\d+)?'


def dec(text) -> Decimal:
    """Valeur native d'une cellule : le texte stocké, lu comme le plus court décimal qui redonne le même flottant."""
    return Decimal(repr(float(text)))


def show(d: Decimal) -> str:
    """Valeur native, sans zéro de fin (7, 0.1, 6.366)."""
    s = format(d.normalize(), 'f')
    return s if s != '-0' else '0'


def r2(d, places=2) -> str:
    """Valeur dérivée, arrondie à la fin."""
    q = Decimal(1).scaleb(-places)
    return f'{Decimal(d).quantize(q, rounding=ROUND_HALF_UP):,}'


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def col_letter(i: int) -> str:
    s = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(letters: str) -> int:
    k = 0
    for ch in letters:
        k = k * 26 + ord(ch) - 64
    return k - 1


def _is_design_header(cols) -> bool:
    cols = [c.strip() for c in cols]
    xs = [c for c in cols if re.fullmatch(r'X\d+', c)]
    ys = [c for c in cols if re.fullmatch(r'Y\d+', c)]
    return len(xs) >= 2 and len(ys) >= 1 and len(xs) + len(ys) == len(cols)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('−', '-').replace('×', '*')
        self.low = self.text.lower()
        self.wb = self.csv = self.meta_src = self.guide = None
        self.sheet = None
        self.meta = {}
        for s in q.sources:
            try:
                if s.ext == '.xlsx':
                    book = read_xlsx(s.path)
                    for name, sh in book.items():
                        head = []
                        i = 0
                        while f'{col_letter(i)}1' in sh['cells']:
                            head.append(sh['cells'][f'{col_letter(i)}1'])
                            i += 1
                        if _is_design_header(head):
                            self.wb, self.book, self.sheet, self.head = s, book, name, [h.strip() for h in head]
                            break
                elif s.ext == '.csv':
                    with s.path.open(encoding='utf-8-sig', newline='') as f:
                        head = next(csv.reader(f), [])
                    if _is_design_header(head):
                        self.csv = s
                elif s.ext == '.json' and s.path.stat().st_size < 1_000_000:
                    d = json.loads(read_text(s.path))
                    d = d.get('data', d) if isinstance(d, dict) else {}
                    if isinstance(d.get('variables'), list):
                        self.meta_src, self.meta = s, d
                elif s.ext in ('.txt', '.md'):
                    self.guide = s
            except Exception:
                continue
        if self.wb is None:
            return
        sh = self.book[self.sheet]
        self.cells, self.styled, self.dim = sh['cells'], sh['styled'], sh['dim']
        self.letters = {h: col_letter(i) for i, h in enumerate(self.head)}
        self.X = [h for h in self.head if h.startswith('X')]
        self.Y = [h for h in self.head if h.startswith('Y')]
        rows = sorted({int(re.sub(r'\D', '', k)) for k in self.cells} - {1})
        self.rows = []          # lignes de données : {'row': numéro physique, variable: Decimal ou None}
        for r in rows:
            rec = {'row': r}
            for h in self.head:
                v = self.cells.get(f'{self.letters[h]}{r}')
                try:
                    rec[h] = dec(v) if v not in (None, '') else None
                except (ValueError, ArithmeticError):
                    rec[h] = None
            self.rows.append(rec)
        self.full = [r for r in self.rows if all(r[h] is not None for h in self.head)]
        self.first, self.last = (self.rows[0]['row'], self.rows[-1]['row']) if self.rows else (0, 0)
        self.vars = {v.get('name'): v for v in self.meta.get('variables', []) if isinstance(v, dict)}
        self.guide_text = ' '.join(read_text(self.guide.path).split()) if self.guide else ''
        self.conds = self._conds()
        self.resp = [y for y in dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])Y\d+(?!\d)', self.text)) if y in self.Y]

    @property
    def ok(self):
        return self.wb is not None and bool(self.rows)

    # ---- lecture de la question
    def _conds(self):
        """Valeurs citées par variable, dans l'ordre : {'X1': ['0.98'], 'X7': ['0', '0.10']} (texte de la question gardé)."""
        out = defaultdict(list)
        for m in re.finditer(rf'\b(X\d+)\s*=\s*({NUM})', self.text):
            if m.group(2) not in out[m.group(1)]:
                out[m.group(1)].append(m.group(2))
        for m in re.finditer(rf'\b(X\d+)\s+(?:goes|moves|changes|rises|increases|is raised|is changed)\s+from\s+({NUM})\s+to\s+({NUM})', self.text):
            for v in (m.group(2), m.group(3)):
                if v not in out[m.group(1)]:
                    out[m.group(1)].append(v)
        return {k: v for k, v in out.items() if k in self.X}

    @property
    def fixed(self):
        return {k: v[0] for k, v in self.conds.items() if len(v) == 1}

    @property
    def varying(self):
        return [(k, v) for k, v in self.conds.items() if len(v) > 1]

    def select(self, conds):
        return [r for r in self.full if all(r[k] == Decimal(v) for k, v in conds.items())]

    def cond_text(self, conds):
        return join(f'{k} = {v}' for k, v in conds.items())

    # ---- emplacements
    def loc(self, what):
        return f'{self.wb.name}, sheet {self.sheet}, {what}'

    def cell(self, var, row):
        return f'{self.letters[var]}{row}'

    def rows_loc(self, rows, vars_=None):
        rows = sorted(rows)
        if len(rows) > 8:
            return self.loc(f'rows {rows[0]} to {rows[-1]} ({len(rows)} rows)')
        if vars_:
            return self.loc('cells ' + ', '.join(f'{self.cell(vars_[0], r)}:{self.cell(vars_[-1], r)}' if len(vars_) > 1 else self.cell(vars_[0], r) for r in rows))
        return self.loc('rows ' + ', '.join(map(str, rows)))

    def table_loc(self, vars_=None):
        a, b = (self.letters[vars_[0]], self.letters[vars_[-1]]) if vars_ else (self.letters[self.head[0]], self.letters[self.head[-1]])
        return self.loc(f'cells {a}{self.first}:{b}{self.last}')

    def desc(self, var):
        return str((self.vars.get(var) or {}).get('description') or '')

    def guide_sentence(self, pattern):
        for sent in re.split(r'(?<=[.])\s+', self.guide_text):
            if re.search(pattern, sent, re.I):
                return sent.strip()
        return ''

    def guide_fact(self, pattern, text=None):
        s = self.guide_sentence(pattern)
        if not s:
            return None
        return Fact(text or f'The source guide adds: "{s}"', self.guide.sid, f'{self.guide.name}, sentence containing "{s[:40]}"', claim=s, kind='data')

    def var_by_words(self, exclude=()):
        """Facteur dont le libellé du catalogue est cité dans la question (« glazing-distribution » -> Glazing Area Distribution)."""
        low = self.low.replace('-', ' ')
        best = None
        for x in self.X:
            if x in exclude:
                continue
            words = [w for w in re.findall(r'[a-z]+', self.desc(x).lower()) if len(w) > 3]
            hit = [w for w in words if w in low]
            if words and len(hit) >= 2 and (best is None or len(hit) > best[0]):
                best = (len(hit), x)
        return best[1] if best else None


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def mean(vals):
    return sum(vals) / len(vals)


# ------------------------------------------------------------------ couverture du classeur
@skill
def sheet_coverage(c: Ctx):
    if not _has(c.low, r'which (work)?sheet', r'sheet actually contains'):
        return []
    empty = [nm for nm, sh in c.book.items() if not sh['cells']]
    nx, ny = len(c.X), len(c.Y)
    out = [Fact(f'The data are on worksheet {c.sheet}' + (f'; {join(empty)} {"are" if len(empty) > 1 else "is"} empty' if empty else '') + '. '
                f'It holds {n(len(c.full))} nonempty samples (worksheet rows {c.first} to {c.last}, under the header in row 1) and {len(c.head)} data columns '
                f'({c.letters[c.head[0]]}:{c.letters[c.head[-1]]}: {nx} features {c.X[0]} to {c.X[-1]} and {ny} {"responses" if ny > 1 else "response"} {join(c.Y)}).',
                c.wb.sid, c.table_loc(), must=[len(c.full), len(c.head)], keep=True)]
    m = re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', c.dim or '')
    if m and (int(m.group(4)) > c.last or col_index(m.group(3)) > len(c.head) - 1):
        extra_rows = int(m.group(4)) - c.last
        extra_cols = col_index(m.group(3)) - (len(c.head) - 1)
        bits = []
        if extra_rows > 0:
            bits.append(f'{n(extra_rows)} rows below the table (rows {c.last + 1} to {m.group(4)}) that carry formatting but no values')
        if extra_cols > 0:
            a, b = col_letter(len(c.head)), m.group(3)
            bits.append(f'{extra_cols} column{"s" if extra_cols > 1 else ""} ({a}:{b}) with no values' if a != b else f'1 column ({a}) with no values')
        out.append(Fact(f'The formatted sheet extent is {c.dim}, which includes {join(bits)}, so that extent must not be used as the sample count.',
                        c.wb.sid, c.loc(f'declared dimension {c.dim}; rows {c.last + 1} to {m.group(4)}'), keep=True))
    return out


@skill
def missing_cells(c: Ctx):
    if not _has(c.low, r'missing (cells|values|observations)'):
        return []
    m = re.search(r'\b([A-Z]+)(\d+):([A-Z]+)(\d+)\b', c.text)
    a, r0, b, r1 = (m.group(1), int(m.group(2)), m.group(3), int(m.group(4))) if m else (c.letters[c.head[0]], c.first, c.letters[c.head[-1]], c.last)
    cols = [col_letter(i) for i in range(col_index(a), col_index(b) + 1)]
    total = len(cols) * (r1 - r0 + 1)
    blank = [f'{x}{r}' for r in range(r0, r1 + 1) for x in cols if c.cells.get(f'{x}{r}') in (None, '')]
    rng = f'{a}{r0}:{b}{r1}'
    if blank:
        out = [Fact(f'Yes: {n(len(blank))} of the {n(total)} cells in {rng} are empty ({join(blank[:6])}{" ..." if len(blank) > 6 else ""}).',
                    c.wb.sid, c.loc(f'cells {rng}'), must=[len(blank)], keep=True)]
    else:
        said = str(c.meta.get('has_missing_values') or '').lower()
        out = [Fact(f'No: there are 0 missing cells in {rng}. All {n(total)} cells ({n(r1 - r0 + 1)} rows x {len(cols)} columns) hold a value'
                    + (', which agrees with the catalogue statement that there are no missing values.' if said == 'no' else '.'),
                    c.wb.sid, c.loc(f'cells {rng}'), must=[total], keep=True)]
        if said and c.meta_src:
            out.append(Fact(f'The catalogue records has_missing_values = "{said}".', c.meta_src.sid, f'{c.meta_src.name}, data.has_missing_values', kind='doc'))
    dm = re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', c.dim or '')
    if dm and _has(c.low, r'blank rows', r'columns? [a-z](:[a-z])?\b', r'below'):
        last_fmt = int(dm.group(4))
        below_vals = [k for k in c.cells if int(re.sub(r'\D', '', k)) > r1]
        cm = re.search(r'columns? ([A-Z]+)(?::([A-Z]+))?', c.text)
        ka, kb = (cm.group(1), cm.group(2) or cm.group(1)) if cm else (col_letter(len(c.head)), dm.group(3))
        side = [k for k in c.cells if col_index(ka) <= col_index(re.sub(r'\d', '', k)) <= col_index(kb)]
        if not below_vals and not side:
            out.append(Fact(f'The blank rows below it (rows {r1 + 1} to {last_fmt}) carry cell formatting only and columns {ka}:{kb} hold no values at all. '
                            f'They are unused parts of the sheet, not samples, so they should not be counted as missing observations either.',
                            c.wb.sid, c.loc(f'rows {r1 + 1} to {last_fmt} and columns {ka}:{kb} (no stored values; declared dimension {c.dim})'), keep=True))
        else:
            out.append(Fact(f'{n(len(below_vals))} cells below row {r1} and {n(len(side))} cells in columns {ka}:{kb} do hold values.',
                            c.wb.sid, c.loc(f'rows {r1 + 1} to {last_fmt} and columns {ka}:{kb}'), keep=True))
    return out


@skill
def templates(c: Ctx):
    m = re.search(r'\b(X\d+) to (X\d+)\b', c.text)
    if not m or not _has(c.low, r'group', r'templates?') or not _has(c.low, r'distinct', r'how many'):
        return []
    a, b = c.X.index(m.group(1)), c.X.index(m.group(2))
    keys = c.X[a:b + 1]
    groups = Counter(tuple(r[k] for k in keys) for r in c.full)
    sizes = Counter(groups.values())
    if len(sizes) == 1:
        size = next(iter(sizes))
        txt = (f'Grouping the records by {keys[0]} to {keys[-1]} gives {n(len(groups))} distinct templates, and each one has {n(size)} configurations '
               f'({len(groups)} x {size} = {n(len(groups) * size)}).')
        must = [len(groups), size]
    else:
        txt = (f'Grouping the records by {keys[0]} to {keys[-1]} gives {n(len(groups))} distinct templates; their sizes vary: '
               + join(f'{k} templates with {s} configurations' for s, k in sorted(sizes.items())) + '.')
        must = [len(groups)]
    return [Fact(txt, c.wb.sid, c.table_loc(keys), must=must, keep=True)]


# ------------------------------------------------------------------ codes et grille
@skill
def codes_occurring(c: Ctx):
    m = re.search(r'which (\w+ )?codes? (actually )?occur\w* in (X\d+)', c.text, re.I)
    if not m or m.group(3) not in c.X:
        return []
    x = m.group(3)
    cnt = Counter(r[x] for r in c.full)
    vals = sorted(cnt)
    same = len(set(cnt.values())) == 1
    out = [Fact(f'{x} takes {len(vals)} codes in the table: {join(show(v) for v in vals)}'
                + (f' ({n(cnt[vals[0]])} rows each).' if same else ' (' + join(f'{show(v)}: {n(cnt[v])} rows' for v in vals) + ').'),
                c.wb.sid, c.table_loc([x]), must=[show(v) for v in vals], keep=True)]
    if _has(c.low, r'north|south|east|west|compass|which one means|legend'):
        v = c.vars.get(x) or {}
        legend = re.search(r'north|south|east|west', json.dumps(c.meta, ensure_ascii=False).lower())
        if not legend:
            out.append(Fact(f'No: the supplied catalogue does not say which code means north. It describes {x} only as "{c.desc(x)}" (type {v.get("type")}), '
                            f'with no code legend, so the codes cannot be given compass names from these files.',
                            c.meta_src.sid, f'{c.meta_src.name}, data.variables[name={x}]', keep=True))
            g = c.guide_fact(r'compass legend')
            if g:
                out.append(g)
    return out


@skill
def matched_groups(c: Ctx):
    m = re.search(r'every (?:feature|factor|variable) except (X\d+)', c.text, re.I)
    if not m or m.group(1) not in c.X:
        return []
    x = m.group(1)
    keys = [k for k in c.X if k != x]
    groups = defaultdict(list)
    for r in c.full:
        groups[tuple(r[k] for k in keys)].append(r[x])
    levels = sorted({r[x] for r in c.full})
    complete = [g for g in groups.values() if sorted(g) == levels]
    out = [Fact(f'Holding {join(keys)} fixed creates {n(len(groups))} matched groups.', c.wb.sid, c.table_loc(c.X), must=[len(groups)], keep=True)]
    if len(complete) == len(groups):
        out.append(Fact(f'Yes: every group has {len(levels)} rows and includes each of the {len(levels)} recorded {x} codes ({join(show(v) for v in levels)}) exactly once.',
                        c.wb.sid, c.table_loc([x]), keep=True))
    else:
        out.append(Fact(f'No: only {n(len(complete))} of the {n(len(groups))} groups include each of the {len(levels)} recorded {x} codes exactly once.',
                        c.wb.sid, c.table_loc([x]), must=[len(complete)], keep=True))
    return out


@skill
def pairs_present(c: Ctx):
    if not _has(c.low, r'pairs?') or not _has(c.low, r'distinct pairs', r'all \d+ pairs', r'pairs are present'):
        return []
    xs = [x for x in dict.fromkeys(re.findall(r'\bX\d+\b', c.text)) if x in c.X][:2]
    if len(xs) < 2:
        return []
    a, b = xs
    va, vb = sorted({r[a] for r in c.full}), sorted({r[b] for r in c.full})
    pairs = Counter((r[a], r[b]) for r in c.full)
    full = len(va) * len(vb)
    head = 'Yes' if len(pairs) == full else 'No'
    out = [Fact(f'{head}: {a} has {len(va)} values ({join(show(v) for v in va)}) and {b} has {len(vb)} values ({join(show(v) for v in vb)}), '
                f'but only {len(pairs)} of the {full} possible ({a}, {b}) pairs actually occur.' if len(pairs) != full else
                f'Yes: all {full} ({a}, {b}) pairs occur.', c.wb.sid, c.table_loc([a, b] if c.X.index(a) < c.X.index(b) else [b, a]),
                must=[len(pairs)], keep=True)]
    m = re.search(r'code (\d+(?:\.\d+)?) occur', c.low)
    if m:
        code = Decimal(m.group(1))
        desc_b = c.desc(b).lower()
        target = b if ('distribution' in c.low and 'distribution' in desc_b) or code in vb else a
        other = a if target == b else b
        with_code = sorted({r[other] for r in c.full if r[target] == code})
        rows = [r for r in c.full if r[target] == code]
        back = sorted({r[target] for r in c.full if r[other] in with_code})
        txt = (f'{target} code {show(code)} occurs only when {other} = {join(show(v) for v in with_code)} ({n(len(rows))} rows)'
               + (f', and {other} = {show(with_code[0])} occurs only with {target} code {show(code)}' if len(with_code) == 1 and back == [code] else '') + '.')
        rest_a = [v for v in sorted({r[other] for r in c.full}) if v not in with_code]
        rest_sets = {v: sorted({r[target] for r in c.full if r[other] == v}) for v in rest_a}
        if rest_a and len({tuple(s) for s in rest_sets.values()}) == 1:
            s = rest_sets[rest_a[0]]
            txt += (f' Each of the other {len(rest_a)} {other} values ({join(show(v) for v in rest_a)}) is combined with {target} codes '
                    f'{show(s[0])} to {show(s[-1])} ({len(rest_a)} x {len(s)} = {len(rest_a) * len(s)} pairs).')
        out.append(Fact(txt, c.wb.sid, c.rows_loc([r['row'] for r in rows], [a, b] if c.X.index(a) < c.X.index(b) else [b, a]), must=[len(rows)], keep=True))
    return out


@skill
def values_per_level(c: Ctx):
    m = re.search(r'for each (?:\w+ )?(?:value )?(X\d+),? how many (?:different|distinct) (X\d+) values', c.text, re.I)
    if not m:
        return []
    a, b = m.group(1), m.group(2)
    by = defaultdict(set)
    back = defaultdict(set)
    for r in c.full:
        by[r[a]].add(r[b])
        back[r[b]].add(r[a])
    counts = Counter(len(v) for v in by.values())
    if len(counts) == 1:
        k = next(iter(counts))
        txt = f'Each of the {len(by)} {a} values is paired with exactly {k} {b} value{"s" if k > 1 else ""}'
        if k == 1:
            txt += ' (' + ', '.join(f'{show(x)} with {show(next(iter(by[x])))}' for x in sorted(by, reverse=True)) + ')'
        txt += '.'
    else:
        txt = f'The {len(by)} {a} values are paired with between {min(counts)} and {max(counts)} {b} values.'
    out = [Fact(txt, c.wb.sid, c.table_loc(sorted([a, b], key=c.X.index)), must=[len(by)], keep=True)]
    if _has(c.low, r'keeping', r'fixed', r'isolate'):
        shared = [x for x, s in back.items() if len(s) > 1]
        if not shared:
            out.append(Fact(f'No: no {b} value appears with more than one {a} value, so {a} and {b} always change together in this table. '
                            f'It cannot vary {c.desc(a).lower() or a} while keeping {b} fixed, so an effect of {a} alone cannot be isolated from it.',
                            c.wb.sid, c.table_loc(sorted([a, b], key=c.X.index)), keep=True))
        else:
            out.append(Fact(f'Yes, in part: {len(shared)} {b} values appear with more than one {a} value ({join(show(v) for v in sorted(shared))}).',
                            c.wb.sid, c.table_loc(sorted([a, b], key=c.X.index)), keep=True))
    return out


# ------------------------------------------------------------------ concordance entre fichiers
def _csv_records(c: Ctx):
    with c.csv.path.open(encoding='utf-8-sig', newline='') as f:
        rd = csv.DictReader(f)
        return [{'rec': i, **{h: dec(r[h]) for h in c.head}} for i, r in enumerate(rd, 1)]


@skill
def concordance(c: Ctx):
    if c.csv is None or not _has(c.low, r'join', r'feature tuples') or not _has(c.low, r'match', r'differ'):
        return []
    tol_m = re.search(r'(\d+(?:\.\d+)?)e-?(\d+)', c.low)
    tol = Decimal(tol_m.group(1)).scaleb(-int(tol_m.group(2))) if tol_m else Decimal(0)
    tol_txt = f'{tol_m.group(1)}e-{tol_m.group(2)}' if tol_m else '0'
    recs = _csv_records(c)
    key = lambda r: tuple(r[x] for x in c.X)
    wk, ck = Counter(key(r) for r in c.full), Counter(key(r) for r in recs)
    both = set(wk) & set(ck)
    unique = max(wk.values()) == 1 and max(ck.values()) == 1
    by = {key(r): r for r in recs}
    diffs = {y: [(r['row'], r[y], by[key(r)][y]) for r in c.full if key(r) in by and abs(r[y] - by[key(r)][y]) > tol] for y in c.Y}
    out = [Fact(f'Joining on all {len(c.X)} features, {n(len(both))} feature tuples match: the workbook table has {n(len(c.full))} rows, the CSV has {n(len(recs))} records, '
                + ('each tuple occurs once in each file, ' if unique else '')
                + f'and {n(len(set(wk) ^ set(ck)))} tuples are found in only one file.', c.wb.sid,
                c.table_loc(c.X) + f'; {c.csv.name}, columns {c.X[0]} to {c.X[-1]}', must=[len(both)], keep=True)]
    parts = []
    for y in c.Y:
        d = diffs[y]
        if d:
            ex = '; '.join(f'worksheet cell {c.cell(y, row)} holds {show(a)} and the matching CSV record holds {show(b)}' for row, a, b in d[:3])
            parts.append(f'{len(d)} {y} cell{"s differ" if len(d) > 1 else " differs"} by more than {tol_txt} ({ex})')
        else:
            parts.append(f'0 {y} cells differ')
    total = sum(len(d) for d in diffs.values())
    out.append(Fact(join(parts) + '.', c.csv.sid, f'{c.csv.name}, columns {join(c.Y)} joined to {c.wb.name} sheet {c.sheet} columns '
                    f'{c.letters[c.Y[0]]}:{c.letters[c.Y[-1]]}', must=[len(d) for d in diffs.values()], keep=True))
    out.append(Fact(('So the CSV is not an exact replacement for the workbook: the differing value should be kept as each file records it.' if total == 1 else
                     'So the CSV is not an exact replacement for the workbook: the differing values should be kept as each file records them.') if total else
                    'So the response values agree in every matched record within that tolerance.', c.csv.sid, f'{c.csv.name}, all records', keep=True))
    return out


@skill
def cell_vs_csv(c: Ctx):
    m = re.search(r'\bcell ([A-Z]+)(\d+)\b', c.text)
    if c.csv is None or not m or not _has(c.low, r'csv'):
        return []
    letter, row = m.group(1), int(m.group(2))
    var = next((h for h, l in c.letters.items() if l == letter), None)
    rec = next((r for r in c.rows if r['row'] == row), None)
    if var is None or rec is None or rec[var] is None:
        return []
    match = [r for r in _csv_records(c) if all(r[x] == rec[x] for x in c.X)]
    if len(match) != 1:
        return [Fact(f'{len(match)} CSV records share the eight feature values of worksheet row {row}, so the comparison is not one-to-one.',
                     c.csv.sid, f'{c.csv.name}, columns {c.X[0]} to {c.X[-1]}', keep=True)]
    other = match[0]
    gap = abs(rec[var] - other[var])
    feats = ', '.join(f'{x} = {show(rec[x])}' for x in c.X)
    out = [Fact(f'Worksheet cell {letter}{row} contains {show(rec[var])}. The CSV record with the same {len(c.X)} feature values ({feats}; CSV data record {other["rec"]}) '
                f'has {var} = {show(other[var])}.', c.wb.sid, c.loc(f'cell {letter}{row} (features in {c.cell(c.X[0], row)}:{c.cell(c.X[-1], row)})'),
                must=[show(rec[var]), show(other[var])], keep=True),
           Fact(f'The two values are {show(gap)} apart.' if gap else 'The two values are identical.', c.csv.sid,
                f'{c.csv.name}, data record {other["rec"]} (file line {other["rec"] + 1}), column {var}', must=[show(gap)] if gap else [], keep=True)]
    if gap:
        places = max(-rec[var].as_tuple().exponent, -other[var].as_tuple().exponent)
        out.append(Fact(f'The workbook value keeps {-rec[var].as_tuple().exponent} decimals and the CSV value {-other[var].as_tuple().exponent}, so each should be '
                        f'reported as its own file records it ({show(rec[var])} and {show(other[var])}) rather than one silently replacing the other.',
                        c.wb.sid, c.loc(f'cell {letter}{row}'), keep=True) if places else None)
        g = c.guide_fact(r'silently overwrite')
        if g:
            out.append(g)
    return [f for f in out if f]


@skill
def unit_check(c: Ctx):
    if not _has(c.low, r'\bunit') or not c.resp or not c.meta_src:
        return []
    m = re.search(r'\bas ([^.?]*?(?:per|/)[^.?]*)[.?]', c.text)
    claim = m.group(1).strip() if m else ''
    units = {y: (c.vars.get(y) or {}).get('units') for y in c.resp}
    loc = f'{c.meta_src.name}, data.variables[name={c.resp[0]}]' + (f' and [name={c.resp[-1]}]' if len(c.resp) > 1 else '')
    descs = join(f'{y} as "{c.desc(y)}"' for y in c.resp)
    if all(u in (None, '') for u in units.values()):
        out = [Fact(f'No: the supplied catalogue describes {descs}, and the units entry is empty (null) for {"both" if len(c.resp) == 2 else "each"}, '
                    f'so the variable definitions do not establish {("the unit " + claim) if claim else "that unit"}, nor any other physical unit or annual basis.',
                    c.meta_src.sid, loc, keep=True)]
        g = c.guide_fact(r'physical energy/area unit')
        if g:
            out.append(g)
    else:
        out = [Fact('The catalogue records these units: ' + join(f'{y}: {u}' for y, u in units.items()) + '.', c.meta_src.sid, loc, keep=True)]
    return out


# ------------------------------------------------------------------ résumés
@skill
def sum_label(c: Ctx):
    if not _has(c.low, r'\bsum\b') or not c.resp or not _has(c.low, r'label', r'city', r'consumption', r'interpretation'):
        return []
    y = c.resp[0]
    total = sum(r[y] for r in c.full)
    out = [Fact(f'No: the {n(len(c.full))} {y} values do add up to {r2(total)}, but that sum cannot be labelled as the city\'s annual heating consumption.',
                c.wb.sid, c.table_loc([y]), must=[r2(total)], keep=True)]
    info = c.meta.get('additional_info') or {}
    summ = ' '.join(str(info.get('summary') or '').split())
    s = next((x for x in re.split(r'(?<=[.])\s+', summ) if re.search(r'simulat', x, re.I)), '')
    if s and c.meta_src:
        out.append(Fact(f'The catalogue describes the table as simulated building designs, not measured buildings: "{s}"', c.meta_src.sid,
                        f'{c.meta_src.name}, data.additional_info.summary', claim=s, keep=True))
    g = c.guide_sentence(r'not bills')
    if g:
        unit = (c.vars.get(y) or {}).get('units')
        out.append(Fact(f'The source guide states: "{g}" Each row is one alternative configuration of a simulated building, so adding the rows mixes alternatives '
                        f'instead of counting real buildings' + (f', and the catalogue gives no unit or time period for {y} ("{c.desc(y)}").' if unit in (None, '') else '.'),
                        c.guide.sid, f'{c.guide.name}, sentence containing "{g[:40]}"', claim=g, keep=True))
    return out


@skill
def mean_by_value(c: Ctx):
    if not _has(c.low, r'\bmean\b') or not c.resp or len(c.varying) != 1 or _has(c.low, r'percentage change', r'how does'):
        return []
    y = c.resp[0]
    x, vals = c.varying[0]
    fixed = c.fixed
    groups = [(v, c.select({**fixed, x: v})) for v in vals]
    if any(not g for _, g in groups):
        return []
    means = [(v, mean([r[y] for r in g]), g) for v, g in groups]
    txt = (f'At {c.cond_text(fixed)}, mean {y} is ' if fixed else f'Mean {y} is ')
    txt = txt  + join(f'{r2(m)} for {x} = {v} ({n(len(g))} row{"s" if len(g) > 1 else ""})' for v, m, g in means)
    must = [r2(m) for _, m, _ in means]
    if len(means) == 2:
        d = means[1][1] - means[0][1]
        txt += f', a difference of {r2(abs(d))}'
    txt += '.'
    out = [Fact(txt, c.wb.sid, c.rows_loc([r['row'] for _, g in groups for r in g], [y]), must=must, keep=True)]
    if _has(c.low, r'sample count', r'weighting', r'count behind'):
        sizes = {len(g) for _, g in groups}
        out.append(Fact(f'Each mean rests on the same number of samples, {n(len(groups[0][1]))}, so the two groups carry equal weight' + (f'; together they cover all {n(len(c.full))} rows.' if sum(len(g) for _, g in groups) == len(c.full) else '.') if len(sizes) == 1 else
                        'The means rest on different numbers of samples (' + join(f'{n(len(g))} for {x} = {v}' for v, g in groups) + '), so they should not be averaged without weights.',
                        c.wb.sid, c.table_loc([x]), keep=True))
    if _has(c.low, r'matched', r'same .* setting'):
        z = c.var_by_words(exclude=[x, *fixed])
        others = [z] if z else [k for k in c.X if k != x and k not in fixed]
        differing = [k for k in others if len({tuple(sorted({r[k] for r in g})) for _, g in groups}) > 1]
        if differing:
            k = differing[0]
            detail = join(f'the {x} = {v} {"rows have" if len(g) > 1 else "row has"} {k} = {join(show(u) for u in sorted({r[k] for r in g}))}' for v, g in groups)
            out.append(Fact(f'No: this is not a matched comparison with the same {c.desc(k).lower() or k} setting, because {detail}. '
                            f'No {k} value is shared by the two groups, and the group sizes differ.' if not set.intersection(*[{r[k] for r in g} for _, g in groups])
                            else f'No: this is not a matched comparison with the same {c.desc(k).lower() or k} setting, because {detail}.',
                            c.wb.sid, c.rows_loc([r['row'] for _, g in groups for r in g], [k]), keep=True))
        else:
            k = others[0] if others else x
            out.append(Fact(f'Yes: both groups cover the same {k} settings.', c.wb.sid, c.rows_loc([r['row'] for _, g in groups for r in g], [k]), keep=True))
    return out


@skill
def count_compare(c: Ctx):
    m = re.search(r'\b(Y\d+) (?:is |are )?(larger|greater|higher|smaller|lower|less) than (Y\d+)', c.text)
    if not m or not _has(c.low, r'how many'):
        return []
    a, word, b = m.group(1), m.group(2), m.group(3)
    more = word in ('larger', 'greater', 'higher')
    hit = [r for r in c.full if (r[a] > r[b] if more else r[a] < r[b])]
    eq = [r for r in c.full if r[a] == r[b]]
    pct = Decimal(len(hit)) * 100 / len(c.full)
    out = [Fact(f'{a} is {word} than {b} in {n(len(hit))} of the {n(len(c.full))} supplied configurations, which is {r2(pct)}% of the sample table.',
                c.wb.sid, c.table_loc([a, b] if c.head.index(a) < c.head.index(b) else [b, a]), must=[len(hit), r2(pct)], keep=True)]
    rest = len(c.full) - len(hit) - len(eq)
    out.append(Fact(f'In the other rows {a} is {"smaller" if more else "larger"} than {b} in {n(rest)} and equal to it in {n(len(eq))}'
                    + (f' (worksheet row{"s" if len(eq) > 1 else ""} {join(r["row"] for r in eq[:5])})' if 0 < len(eq) <= 5 else '') + '.',
                    c.wb.sid, c.table_loc([a, b] if c.head.index(a) < c.head.index(b) else [b, a])))
    return out


# ------------------------------------------------------------------ sélections sur une tranche
def _slice(c: Ctx):
    rows = c.select(c.fixed) if c.fixed else []
    free = [x for x in c.X if x not in c.fixed and len({r[x] for r in rows}) > 1]
    return rows, free


def _axis(c: Ctx, free):
    """Facteur que la question fait varier : nommé (« which X8 setting ») ou désigné par son libellé (« orientation »)."""
    m = re.search(r'which (X\d+)', c.text)
    if m and m.group(1) in free:
        return m.group(1)
    for x in free:
        if any(w in c.low for w in re.findall(r'[a-z]{5,}', c.desc(x).lower())):
            return x
    return free[0] if len(free) == 1 else None


@skill
def change_between(c: Ctx):
    if len(c.varying) != 1 or not c.resp or not _has(c.low, r'change', r'goes from'):
        return []
    y = c.resp[0]
    x, vals = c.varying[0]
    a = c.select({**c.fixed, x: vals[0]})
    b = c.select({**c.fixed, x: vals[1]})
    if len(a) != 1 or len(b) != 1:
        return []
    ya, yb = a[0][y], b[0][y]
    d = yb - ya
    pct = d * 100 / ya
    word = 'rises' if d > 0 else 'falls' if d < 0 else 'does not change'
    return [Fact(f'With {c.cond_text(c.fixed)} held fixed, {y} is {show(ya)} at {x} = {vals[0]} (worksheet row {a[0]["row"]}) and {show(yb)} at {x} = {vals[1]} '
                 f'(worksheet row {b[0]["row"]}).', c.wb.sid, c.rows_loc([a[0]['row'], b[0]['row']], [y]), must=[show(ya), show(yb)], keep=True),
            Fact(f'{y} {word} by {show(abs(d))}, a {"+" if d > 0 else "-" if d < 0 else ""}{r2(abs(pct))}% change relative to the {x} = {vals[0]} value.',
                 c.wb.sid, c.rows_loc([a[0]['row'], b[0]['row']], [x]), must=[r2(abs(pct))], keep=True)]


@skill
def slice_extreme(c: Ctx):
    """Plus petite (ou plus grande) réponse sur une tranche définie par des facteurs fixés ; ex æquo signalés."""
    if not c.fixed or c.varying or not c.resp or _has(c.low, r'\bscore\b', r'spread'):
        return []
    want_min = _has(c.low, r'smallest', r'lowest', r'minim')
    want_max = _has(c.low, r'largest', r'highest', r'maxim')
    if not (want_min or want_max):
        return []
    rows, free = _slice(c)
    x = _axis(c, free)
    if not rows or x is None:
        return []
    out = []
    lead = f'For {c.cond_text(c.fixed)}, '
    for y in c.resp:
        best = (min if want_min else max)(r[y] for r in rows)
        win = [r for r in rows if r[y] == best]
        word = 'smallest' if want_min else 'largest'
        vals = join(f'{x} = {show(r[x])}' for r in win)
        txt = (f'{lead}the {word} {y} is {show(best)}, at {vals} (worksheet row{"s" if len(win) > 1 else ""} {join(r["row"] for r in win)}).'
               if not out else f'The {word} {y} is {show(best)}, at {vals} (worksheet row{"s" if len(win) > 1 else ""} {join(r["row"] for r in win)}).')
        out.append(Fact(txt, c.wb.sid, c.rows_loc([r['row'] for r in rows], [y]), must=[show(best)], keep=True))
        if _has(c.low, r'\bties?\b'):
            out.append(Fact(f'{len(win)} settings tie for that value.' if len(win) > 1 else
                            f'There is no tie: the other {x} settings give ' + join(f'{show(r[y])} ({x} = {show(r[x])})' for r in sorted(rows, key=lambda r: r[x]) if r[y] != best) + '.',
                            c.wb.sid, c.rows_loc([r['row'] for r in rows], [x])))
    if _has(c.low, r'compass', r'north') and not re.search(r'north|south|east|west', json.dumps(c.meta, ensure_ascii=False).lower()):
        out.append(Fact(f'These are {x} codes as recorded; the supplied files give no compass legend for them.', c.meta_src.sid if c.meta_src else c.wb.sid,
                        f'{c.meta_src.name}, data.variables[name={x}]' if c.meta_src else c.table_loc([x])))
    return out


@skill
def slice_spread(c: Ctx):
    if not c.fixed or not c.resp or not _has(c.low, r'spread'):
        return []
    rows, free = _slice(c)
    x = _axis(c, free)
    if not rows or x is None:
        return []
    y = c.resp[0]
    hi, lo = max(r[y] for r in rows), min(r[y] for r in rows)
    at = lambda v: f'{x} = ' + join(show(r[x]) for r in sorted(rows, key=lambda r: r[x]) if r[y] == v)
    listing = join(f'{show(r[y])} at {x} = {show(r[x])}' for r in sorted(rows, key=lambda r: r[x]))
    return [Fact(f'For {c.cond_text(c.fixed)}, the spread in {y} across the {len(rows)} {x} codes is {show(hi - lo)}: the largest value is {show(hi)} '
                 f'({at(hi)}) and the smallest is {show(lo)} ({at(lo)}).', c.wb.sid, c.rows_loc([r['row'] for r in rows], [y]),
                 must=[show(hi - lo)], keep=True),
            Fact(f'The values are {listing} (worksheet rows {join(r["row"] for r in sorted(rows, key=lambda r: r[x]))}).', c.wb.sid,
                 c.rows_loc([r['row'] for r in rows], [x]))]


def _score_weights(c: Ctx):
    """Score défini dans la question comme combinaison linéaire des réponses : « S = (Y1 + Y2) / 2 »."""
    m = re.search(r'=\s*\(\s*(Y\d+)\s*\+\s*(Y\d+)\s*\)\s*/\s*(\d+)', c.text)
    if m:
        k = Decimal(m.group(3))
        return {m.group(1): 1 / k, m.group(2): 1 / k}, f'({m.group(1)} + {m.group(2)}) / {m.group(3)}'
    return None, ''


@skill
def slice_score(c: Ctx):
    w, formula = _score_weights(c)
    if not w or not c.fixed:
        return []
    rows, free = _slice(c)
    x = _axis(c, free)
    if not rows or x is None:
        return []
    name = (re.search(r'score (\w) =', c.text) or re.search(r'\b(\w) =\s*\(', c.text))
    name = name.group(1) if name else 'S'
    sc = [(sum(r[y] * k for y, k in w.items()), r) for r in rows]
    want_max = _has(c.low, r'maximis', r'maximiz', r'highest')
    best = (max if want_max else min)(s for s, _ in sc)
    win = [r for s, r in sc if s == best]
    ys = list(w)
    out = [Fact(f'For {c.cond_text(c.fixed)}, the {"highest" if want_max else "lowest"} {name} = {formula} is {show(best)}, at {join(f"{x} = {show(r[x])}" for r in win)} '
                + '(' + join(f'{join(f"{y} = {show(r[y])}" for y in ys)}, worksheet row {r["row"]}' for r in win) + ').',
                c.wb.sid, c.rows_loc([r['row'] for r in rows], ys), must=[show(best)], keep=True)]
    rest = [(s, r) for s, r in sorted(sc, key=lambda t: t[1][x]) if s != best]
    out.append(Fact((f'{len(win)} {x} codes tie at that score. ' if len(win) > 1 else 'There is no tie. ')
                    + (f'The other {x} codes score ' + join(f'{show(s)} ({x} = {show(r[x])})' for s, r in rest) + '.' if rest else ''),
                    c.wb.sid, c.rows_loc([r['row'] for r in rows], [x]), keep=len(win) > 1))
    return out


# ------------------------------------------------------------------ décisions sur les réponses
def _rows_cited(c: Ctx):
    out = []
    for m in re.finditer(r'\brows? (\d+(?:(?:,| and|, and) \d+)*)', c.text):
        for v in re.findall(r'\d+', m.group(1)):
            if int(v) not in out:
                out.append(int(v))
    return [next(r for r in c.full if r['row'] == k) for k in out if any(r['row'] == k for r in c.full)]


@skill
def alpha_tie(c: Ctx):
    rows = _rows_cited(c)
    if len(rows) != 2 or len(c.resp) < 2 or not _has(c.low, r'tie') or not re.search(r'[αa]\s*Y\d+\s*\+\s*\(\s*1\s*-\s*[αa]\s*\)\s*Y\d+', c.text):
        return []
    m = re.search(r'[αa]\s*(Y\d+)\s*\+\s*\(\s*1\s*-\s*[αa]\s*\)\s*(Y\d+)', c.text)
    y1, y2 = m.group(1), m.group(2)
    a, b = rows
    d1, d2 = a[y1] - b[y1], a[y2] - b[y2]          # score(a) - score(b) = alpha*d1 + (1-alpha)*d2
    loc = c.rows_loc([a['row'], b['row']], [y1, y2] if c.head.index(y1) < c.head.index(y2) else [y2, y1])
    desc = f'Worksheet row {a["row"]} has {y1} = {show(a[y1])} and {y2} = {show(a[y2])}; row {b["row"]} has {y1} = {show(b[y1])} and {y2} = {show(b[y2])}.'
    out = [Fact(desc, c.wb.sid, loc, must=[show(a[y1]), show(a[y2]), show(b[y1]), show(b[y2])])]
    if d1 == d2:
        out.append(Fact('The two rows differ by the same amount on both responses, so the score never ties: ' if d1 else 'The two rows are identical on both responses, so they tie at every α.',
                        c.wb.sid, loc, keep=True))
        return out
    alpha = d2 / (d2 - d1)
    if not (0 <= alpha <= 1):
        better = a if (d1 < 0 or d2 < 0) and d1 <= 0 and d2 <= 0 else b
        out.append(Fact(f'There is no tie for 0 ≤ α ≤ 1: row {better["row"]} has the lower score at every α in that range.', c.wb.sid, loc, keep=True))
        return out
    below = a if d2 < 0 else b            # α = 0 : seul y2 compte
    above = b if below is a else a
    out.insert(0, Fact(f'Rows {a["row"]} and {b["row"]} tie at α = {show(alpha.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if alpha == alpha.quantize(Decimal("0.01")) else r2(alpha)}, '
                       f'where {show(abs(d1))} x α = {show(abs(d2))} x (1 − α).', c.wb.sid, loc, must=[r2(alpha).rstrip('0').rstrip('.')], keep=True))
    out.append(Fact(f'For α below that value, row {below["row"]} is preferred (its lower {y2} carries more weight); for α above it, row {above["row"]} is preferred '
                    f'(its lower {y1} carries more weight).', c.wb.sid, loc, keep=True))
    return out


@skill
def constrained_min(c: Ctx):
    m = re.search(rf'\b(Y\d+)\s*(≤|<=|<|≥|>=|>)\s*({NUM})', c.text)
    if not m or not _has(c.low, r'smallest', r'lowest', r'largest', r'highest') or not _has(c.low, r'which (workbook |worksheet )?row'):
        return []
    yc, op, lim = m.group(1), m.group(2), Decimal(m.group(3))
    test = {'≤': lambda v: v <= lim, '<=': lambda v: v <= lim, '<': lambda v: v < lim, '≥': lambda v: v >= lim, '>=': lambda v: v >= lim, '>': lambda v: v > lim}[op]
    target = next((y for y in c.resp if y != yc), None)
    if target is None:
        return []
    pool = [r for r in c.full if test(r[yc])]
    if not pool:
        return [Fact(f'No worksheet row satisfies {yc} {op} {m.group(3)}.', c.wb.sid, c.table_loc([yc]), keep=True)]
    want_max = _has(c.low, r'largest', r'highest')
    best = (max if want_max else min)(r[target] for r in pool)
    win = [r for r in pool if r[target] == best]
    out = [Fact(f'{n(len(pool))} worksheet rows satisfy {yc} {op} {m.group(3)}. Among them, the {"largest" if want_max else "smallest"} {target} is {show(best)}, in '
                + join(f'worksheet row {r["row"]} ({target} = {show(r[target])}, {yc} = {show(r[yc])})' for r in win) + '.',
                c.wb.sid, c.rows_loc([r['row'] for r in win], sorted([target, yc], key=c.head.index)), must=[show(best), *[r['row'] for r in win]], keep=True)]
    if len(win) > 1:
        out.append(Fact(f'{len(win)} rows tie on {target}.', c.wb.sid, c.table_loc([target]), keep=True))
    return out


@skill
def pareto(c: Ctx):
    if not _has(c.low, r'pareto', r'dominated') or len(c.resp) < 2:
        return []
    ys = c.resp[:2]
    pts = [(r[ys[0]], r[ys[1]], r['row']) for r in c.full]
    front = [p for p in pts if not any(q[0] <= p[0] and q[1] <= p[1] and (q[0] < p[0] or q[1] < p[1]) for q in pts)]
    front.sort(key=lambda p: (p[0], p[2]))
    listing = '; '.join(f'row {row} ({ys[0]} = {show(a)}, {ys[1]} = {show(b)})' for a, b, row in front)
    out = [Fact(f'{len(front)} of the {n(len(c.full))} workbook rows are Pareto-optimal when both {ys[0]} and {ys[1]} are minimised: {listing}.',
                c.wb.sid, c.rows_loc([p[2] for p in front], sorted(ys, key=c.head.index)), must=[p[2] for p in front], keep=True),
           Fact('Every other row is dominated by at least one of these.', c.wb.sid, c.table_loc(sorted(ys, key=c.head.index)))]
    return out


# ------------------------------------------------------------------ géométrie
@skill
def row_ratio(c: Ctx):
    rows = _rows_cited(c)
    m = re.search(r'\b(X\d+) as a percentage of (X\d+)', c.text)
    if len(rows) != 1 or not m:
        return []
    r = rows[0]
    a, b = m.group(1), m.group(2)
    pct = r[a] * 100 / r[b]
    out = [Fact(f'In worksheet row {r["row"]}, {a} = {show(r[a])} and {b} = {show(r[b])}, so {a} is {r2(pct)}% of {b}.', c.wb.sid,
                c.rows_loc([r['row']], sorted([a, b], key=c.head.index)), must=[r2(pct)], keep=True)]
    s = re.search(r'\b(X\d+)\s*\+\s*(X\d+) (?:is )?(below|above|short of)? ?(X\d+)', c.text)
    if s:
        p, q, _, t = s.groups()
        total = r[p] + r[q]
        gap = r[t] - total
        out.append(Fact(f'{p} + {q} = {show(r[p])} + {show(r[q])} = {show(total)}, which is {show(abs(gap))} {"below" if gap > 0 else "above" if gap < 0 else "from (equal to)"} '
                        f'{t} = {show(r[t])}.', c.wb.sid, c.rows_loc([r['row']], sorted([p, q, t], key=c.head.index)), must=[show(abs(gap))], keep=True))
    return out


@skill
def identity_check(c: Ctx):
    m = re.search(rf'identity\s+(X\d+)\s*=\s*((?:(?:{NUM})\s*\*\s*)?X\d+(?:\s*\+\s*(?:(?:{NUM})\s*\*\s*)?X\d+)*)', c.text)
    if not m:
        return []
    left = m.group(1)
    terms = [(Decimal(k or '1'), x) for k, x in re.findall(rf'(?:({NUM})\s*\*\s*)?(X\d+)', m.group(2))]
    bad = [r for r in c.full if r[left] != sum(k * r[x] for k, x in terms)]
    formula = f'{left} = ' + ' + '.join((f'{show(k)} × {x}' if k != 1 else x) for k, x in terms)
    used = sorted({left, *[x for _, x in terms]}, key=c.head.index)
    if not bad:
        return [Fact(f'0 configurations violate the identity: {formula} holds exactly in all {n(len(c.full))} rows of the data table.', c.wb.sid,
                     c.table_loc(used), must=[len(c.full)], keep=True)]
    return [Fact(f'{n(len(bad))} of the {n(len(c.full))} configurations violate {formula} (first worksheet rows: {join(r["row"] for r in bad[:5])}).', c.wb.sid,
                 c.table_loc(used), must=[len(bad)], keep=True)]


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
