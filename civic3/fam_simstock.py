"""Famille « table de simulations énergétiques et dictionnaire des paramètres » (itération 16).

Reconnue à la STRUCTURE : un CSV dont la majorité des en-têtes figurent dans la première colonne d'un classeur
dictionnaire (en-tête portant « Unit » et « Description », colonne « Type » Input/Output), le cas échéant une note de
source. Rôles des colonnes trouvés par leur nom (Energy_Use_Intensity, Weather_File, HVAC_Efficiency…). Le CSV est lu en
une passe (statistiques par groupes, valeurs distinctes, premières lignes) puis une passe par critère de sélection lu dans
le contexte ; les lignes citées (« CSV line 3 ») comptent l'en-tête comme ligne 1. Formules, quantités de scénario et
seuils sont lus dans la question. Arrondi commercial à la fin. Bibliothèque standard.
"""
from __future__ import annotations

import ast
import csv
import math
import operator
import re
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from core import Fact, read_text, read_xlsx

NAME = 'simstock'
_CACHE: dict = {}
WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5}


def dec(x, d=2):
    return f'{Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def raw(v):
    """Valeur du CSV telle qu'écrite, avec séparateur de milliers sur la partie entière."""
    m = re.fullmatch(r'(-?)(\d+)(\.\d+)?', str(v).strip())
    return f'{m.group(1)}{int(m.group(2)):,}{m.group(3) or ""}' if m else str(v)


def th(k):
    return f'{int(k):,}'


def low(s):
    return ' '.join(str(s).lower().replace('’', "'").replace('“', '"').replace('”', '"').split())


def listing(xs):
    xs = list(xs)
    return ''.join(xs) if len(xs) <= 1 else ', '.join(xs[:-1]) + ' and ' + xs[-1]


def num(tok):
    t = tok.strip().lower().replace(',', '')
    return float(WORDS.get(t, t))


class Dictionary:
    """Classeur dictionnaire : {nom: {'type', 'unit', 'desc', 'ref'}}."""

    def __init__(self, src):
        self.src = src
        self.rows, self.sheet = {}, ''
        for name, sh in read_xlsx(src.path).items():
            grid = {}
            for ref, v in sh['cells'].items():
                m = re.match(r'([A-Z]+)(\d+)', ref)
                grid.setdefault(int(m.group(2)), {})[m.group(1)] = v
            hrow = next((r for r in sorted(grid) if any(re.match(r'\s*unit\s*$', v, re.I) for v in grid[r].values())
                         and any(re.match(r'\s*description', v, re.I) for v in grid[r].values())), None)
            if not hrow:
                continue
            head = {c: v.strip().lower() for c, v in grid[hrow].items()}
            cols = sorted(head, key=lambda c: (len(c), c))
            c_unit = next(c for c in cols if head[c] == 'unit')
            c_desc = next(c for c in cols if head[c].startswith('description'))
            c_type = next((c for c in cols if head[c] == 'type'), None)
            c_name = cols[0]
            for r in sorted(grid):
                if r <= hrow or not grid[r].get(c_name, '').strip():
                    continue
                g = grid[r]
                nm = g[c_name].strip()
                desc = re.sub(r'^\s*' + re.escape(nm) + r'\s*:\s*', '', ' '.join(g.get(c_desc, '').split()))     # « Nom: » en tête retiré
                self.rows[nm] = {'type': g.get(c_type, '').strip() if c_type else '', 'unit': g.get(c_unit, '').strip(),
                                 'desc': desc, 'ref': f'{name}!{c_name}{r}:{c_desc}{r}', 'row': r}
            self.sheet = name
            break


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = q.text.replace('’', "'").replace('“', '"').replace('”', '"')
        self.low = low(self.text)
        self.ctx = q.context or ''
        self.csv = self.dic = self.note = None
        dics, csvs = [], []
        for s in q.sources:
            if s.ext == '.xlsx':
                key = ('dic', str(s.path))
                if key not in _CACHE:
                    try:
                        d = Dictionary(s)
                        _CACHE[key] = d if d.rows else None
                    except Exception:
                        _CACHE[key] = None
                if _CACHE[key]:
                    dics.append(_CACHE[key])
            elif s.ext == '.csv':
                csvs.append(s)
        if not dics or not csvs:
            return
        for s in csvs:
            key = ('head', str(s.path))
            if key not in _CACHE:
                with open(s.path, encoding='utf-8-sig', newline='') as f:
                    _CACHE[key] = next(csv.reader(f), [])
            head = _CACHE[key]
            for d in dics:
                if head and sum(1 for h in head if h in d.rows) >= max(5, len(head) // 2):
                    self.csv, self.head, self.dic = s, head, d
                    break
            if self.csv:
                break
        if not self.csv:
            return
        for s in q.sources:
            if s.ext == '.txt':
                self.note = (s, read_text(s.path))
        self.ix = {h: i for i, h in enumerate(self.head)}

    @property
    def ok(self):
        return self.csv is not None

    def col(self, pat):
        return next((h for h in self.head if re.search(pat, h, re.I)), None)

    def loc(self, what):
        return f'{self.csv.name}, {what}'

    def dloc(self, name):
        r = self.dic.rows[name]
        return f'{self.dic.src.name}, {r["ref"]}'

    def note_fact(self, text, pat):
        if not self.note:
            return None
        s = next((x.strip() for x in re.split(r'(?<=[.])\s+', ' '.join(self.note[1].split())) if re.search(pat, x, re.I)), '')
        return Fact(text, self.note[0].sid, f'{self.note[0].name}, text', claim=s, keep=True) if s else None

    # ------------------------------------------------ passes sur le CSV
    def scan(self):
        key = ('scan', str(self.csv.path))
        if key in _CACHE:
            return _CACHE[key]
        c = {k: self.col(p) for k, p in (('eui', r'energy_use_intensity'), ('w', r'weather'), ('t', r'building_type'), ('r', r'renewable'),
                                         ('simple', r'^simple.*rating'), ('ber', r'^building_energy_rating'), ('area', r'total_building_area'),
                                         ('the', r'^total_heating'), ('he', r'^heating_energy$'), ('wse', r'water_systems'))}
        ix = {k: (self.ix[v] if v else None) for k, v in c.items()}
        groups, areas, area_type, values = {}, Counter(), {}, {h: Counter() for h in self.head}
        n = mism = 0
        dmax, dwithin = 0.0, 0
        first = []
        lowcard = set(self.head)
        with open(self.csv.path, encoding='utf-8-sig', newline='') as f:
            rd = csv.reader(f)
            next(rd)
            for row in rd:
                if not row:
                    continue
                n += 1
                if n <= 10:
                    first.append(row)
                if lowcard:
                    for h in list(lowcard):
                        cnt = values[h]
                        cnt[row[self.ix[h]]] += 1
                        if len(cnt) > 400:
                            lowcard.discard(h)
                            values[h] = None
                g = (row[ix['w']] if ix['w'] is not None else '', row[ix['t']] if ix['t'] is not None else '', row[ix['r']] if ix['r'] is not None else '')
                e = groups.get(g)
                if e is None:
                    e = groups[g] = [0, 0.0]
                e[0] += 1
                if ix['eui'] is not None:
                    e[1] += float(row[ix['eui']])
                if ix['simple'] is not None and ix['ber'] is not None and row[ix['simple']] != row[ix['ber']][:1]:
                    mism += 1
                if ix['the'] is not None and ix['he'] is not None and ix['wse'] is not None:
                    d = abs(float(row[ix['the']]) - (float(row[ix['he']]) + float(row[ix['wse']])))
                    dmax = max(dmax, d)
                    dwithin += d <= 0.0100001
                if ix['area'] is not None and ix['t'] is not None:
                    area_type.setdefault(row[ix['t']], set()).add(row[ix['area']])
        out = {'n': n, 'groups': groups, 'mism': mism, 'dmax': dmax, 'dwithin': dwithin, 'first': first, 'cols': c,
               'values': {h: v for h, v in values.items() if v is not None}, 'area_type': area_type}
        _CACHE[key] = out
        return out

    def line(self, k):
        """Ligne k du fichier (l'en-tête est la ligne 1) en dictionnaire."""
        st = self.scan()
        if 2 <= k <= len(st['first']) + 1:
            return dict(zip(self.head, st['first'][k - 2]))
        return None

    def criteria(self):
        m = re.search(r'Shortlist:\s*(.+?)\.(?:\s+[A-Z]|\s*$)', self.ctx)
        if not m:
            return None
        crit = []
        for cl in [x.strip() for x in m.group(1).split(',') if x.strip()]:
            mm = re.match(r'^(.+?)\s*(≥|>=|≤|<=|>|<)\s*(-?[\d.]+)$', cl)
            if mm and mm.group(1).strip() in self.ix:
                crit.append((mm.group(1).strip(), mm.group(2), float(mm.group(3))))
                continue
            words = cl.split()
            best = None
            for h in self.head:
                toks = set(re.split(r'[_\W]+', h.lower()))
                hit = [w for w in words if w.lower() in toks]
                rest = [w for w in words if w.lower() not in toks]
                if hit and rest and (best is None or len(hit) > best[0]):
                    best = (len(hit), h, ' '.join(rest))
            if not best:
                return None
            crit.append((best[1], '=', best[2]))
        return crit

    def shortlist(self, crit):
        key = ('short', str(self.csv.path), tuple(crit))
        if key in _CACHE:
            return _CACHE[key]
        ops = {'≥': operator.ge, '>=': operator.ge, '≤': operator.le, '<=': operator.le, '>': operator.gt, '<': operator.lt}
        tests = [(self.ix[h], op, v) for h, op, v in crit]
        eui, hv = self.ix[self.scan()['cols']['eui']], self.ix.get(self.col(r'hvac'))
        rows = []
        with open(self.csv.path, encoding='utf-8-sig', newline='') as f:
            rd = csv.reader(f)
            next(rd)
            for k, row in enumerate(rd, start=2):
                ok = True
                for i, op, v in tests:
                    if op == '=':
                        if row[i] != v:
                            ok = False
                            break
                    elif not ops[op](float(row[i]), v):
                        ok = False
                        break
                if ok:
                    rows.append((float(row[eui]), k, row[eui], float(row[hv]) if hv is not None else None))
        rows.sort()
        _CACHE[key] = rows
        return rows

    def crit_text(self, crit):
        return ', '.join(f'{h} {op} {v:g}' if op != '=' else f'{h} = {v}' for h, op, v in crit)

    def cited_lines(self):
        ks = [int(x) for x in re.findall(r'(?:CSV )?lines? (\d+)(?: and (\d+))?', self.text) for x in x if x]
        if not ks and re.search(r'first (?:data )?record', self.low):
            ks = [2]
        return ks


def applies(q) -> bool:
    return Ctx(q).ok


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def _num_val(v):
    return float(v)


# ================================================================= dictionnaire et en-têtes
@skill
def header_mismatch(c: Ctx):
    if not (_has(c.low, r'header') and _has(c.low, r'mismatch', r'lookup fails', r'not found', r'differ')):
        return []
    dn = list(c.dic.rows)
    only_d = [x for x in dn if x not in c.ix]
    only_c = [h for h in c.head if h not in c.dic.rows]
    if not only_d and not only_c:
        return [Fact(f'All {len(c.head)} CSV headers match the workbook names exactly.', c.csv.sid, c.loc('line 1'), keep=True)]
    out = [Fact(f'The mismatch is {listing(only_d)} in the workbook versus {listing(only_c)} in the CSV header; the other {len(dn) - len(only_d)} workbook names '
                f'match CSV headers exactly.', c.csv.sid, c.loc('line 1 (header)'), must=[str(len(dn) - len(only_d))], keep=True)]
    for x in only_d:
        out.append(Fact(f'The workbook row for {x} reads "{c.dic.rows[x]["desc"]}"', c.dic.src.sid, c.dloc(x), keep=True))
    return out


@skill
def unit_area(c: Ctx):
    a = c.col(r'total_building_area')
    if not (a and a.lower() in c.low and _has(c.low, r'\bunit') and _has(c.low, r'floor.area', r'area measure')):
        return []
    r = c.dic.rows.get(a)
    if not r:
        return []
    is_area = bool(re.search(r'm²|m2|sq|ft²|square', r['unit'], re.I))
    vals = sorted(c.scan()['values'].get(a, {}), key=float)
    return [Fact(f'The workbook gives {a} the unit "{r["unit"]}"' + ('' if is_area else ', an energy unit rather than an area unit') + f', with the description '
                 f'"{r["desc"]}"', c.dic.src.sid, c.dloc(a), keep=True),
            Fact(('No: clarify the unit before using it as floor area; ' if not is_area else 'Yes: ') +
                 f'the {len(vals)} distinct CSV values ({listing(vals)}) carry no area unit.', c.csv.sid, c.loc(f'column {a}'), keep=True)]


@skill
def unit_people(c: Ctx):
    o = c.col(r'occupancy')
    if not (o and _has(c.low, r'occupancy') and _has(c.low, r'people|person|headcount')):
        return []
    r = c.dic.rows.get(o)
    vals = sorted(c.scan()['values'].get(o, {}), key=float)
    per_area = bool(re.search(r'/m|per m', r['unit'], re.I))
    return [Fact(f'The workbook gives {o} the unit "{r["unit"]}" and describes it as "{r["desc"]}"' +
                 ('; it is people per square metre.' if per_area else '; it is a number of people, not people per square metre.'), c.dic.src.sid, c.dloc(o), keep=True),
            Fact(f'The CSV values range from {vals[0]} to {vals[-1]}.', c.csv.sid, c.loc(f'column {o}'), keep=True)] if vals else []


@skill
def unit_label(c: Ctx):
    m = re.search(r'\bin (kW|kWh|MW|W)\b', c.text)
    cols = [h for h in c.head if h.lower() in c.low]
    if not (m and cols and _has(c.low, r'label', r'dictionary')):
        return []
    h = cols[0]
    r = c.dic.rows.get(h)
    if not r:
        return []
    ok = r['unit'].replace(' ', '').lower() == m.group(1).lower()
    return [Fact(('Yes' if ok else 'No') + f': the dictionary gives {h} the unit "{r["unit"]}" and describes it as "{r["desc"]}"' +
                 ('.' if ok else f', so {m.group(1)}, a unit of power, is not supported; label it as annual generation in {r["unit"]}.'), c.dic.src.sid, c.dloc(h), keep=True)]


@skill
def range_check(c: Ctx):
    m = re.search(r'([\d.]+) to ([\d.]+)', c.text)
    cols = [h for h in c.head if re.search(r'hvac', h, re.I)] if _has(c.low, r'hvac') else [h for h in c.head if h.lower() in c.low]
    if not (m and cols and _has(c.low, r'minimum and maximum', r'min(?:imum)? .*max')):
        return []
    h = cols[0]
    lo, hi = float(m.group(1)), float(m.group(2))
    vals = c.scan()['values'].get(h)
    if not vals:
        return []
    fv = {float(k): v for k, v in vals.items()}
    below = sum(v for k, v in fv.items() if k < lo)
    above = sum(v for k, v in fv.items() if k > hi)
    r = c.dic.rows.get(h, {})
    return [Fact(f'In the CSV, {h} runs from {min(fv):g} to {max(fv):g}, while the workbook documents "{r.get("unit", "")}".', c.csv.sid, c.loc(f'column {h}'),
                 must=[f'{min(fv):g}', f'{max(fv):g}'], keep=True),
            Fact(f'{th(below)} rows are below {m.group(1)} and {th(above)} rows are above {m.group(2)}, out of {th(c.scan()["n"])} rows.', c.csv.sid,
                 c.loc(f'column {h}'), must=[th(below), th(above)], keep=True)]


# ================================================================= taille, clés, scénarios météo
@skill
def row_count(c: Ctx):
    if not _has(c.low, r'how many data rows', r'real homes', r'number of .*homes'):
        return []
    st = c.scan()
    out = [Fact(f'The supplied CSV has {th(st["n"])} data rows ({th(st["n"] + 1)} lines with the header).', c.csv.sid, c.loc(f'lines 2-{st["n"] + 1}'),
                must=[th(st['n'])], keep=True)]
    g = c.note_fact('No: the source note describes physics-based EnergyPlus simulations, not an address census; the rows are simulated configurations, not homes '
                    'surveyed.', r'simulations')
    if g:
        out.append(g)
    return out


@skill
def unique_key(c: Ctx):
    a = c.col(r'total_building_area')
    if not (a and _has(c.low, r'unique key', r'building id', r'\bkey\b')):
        return []
    st = c.scan()
    vals = st['values'].get(a)
    if not vals:
        return []
    top = vals.most_common()
    t = st['cols']['t']
    per_type = st['area_type']
    one = t and all(len(v) == 1 for v in per_type.values())
    out = [Fact(f'{a} has only {len(vals)} distinct values over {th(st["n"])} rows: ' + listing([f'{k} ({th(v)} rows)' for k, v in sorted(top, key=lambda x: float(x[0]))])
                + '.', c.csv.sid, c.loc(f'column {a}'), must=[str(len(vals)), th(st['n'])], keep=True),
           Fact('No: it is not a unique key; ' + (f'each value corresponds to one {t} ({listing([f"{k} {next(iter(v))}" for k, v in sorted(per_type.items())])}), '
                                                  'so it identifies a building template, not a building.' if one else 'many rows share each value.'),
                c.csv.sid, c.loc(f'columns {a}; {t}'), keep=True)]
    return out


@skill
def weather_split(c: Ctx):
    w = c.col(r'weather')
    st = c.scan()
    vals = st['values'].get(w) if w else None
    if not (vals and _has(c.low, r'separate', r'split') and sum(1 for k in vals if k.lower() in c.low) >= 2):
        return []
    out = [Fact(f'{w} splits the {th(st["n"])} rows into ' + listing([f'{k}: {th(v)}' for k, v in vals.most_common()]) + '.', c.csv.sid, c.loc(f'column {w}'),
                must=[th(v) for v in vals.values()], keep=True)]
    yr = next((k for k in vals if re.fullmatch(r'(?:19|20)\d\d', k)), None)
    if yr:
        g = c.note_fact(f'No: {yr} is a weather file driving physics-based simulations; there are no {yr} meter readings.', r'simulations')
        if g:
            out.append(g)
    return out


# ================================================================= moyennes par groupe
def _groups(st, idx, val=None, w=None):
    """(nombre, somme) des groupes dont la composante idx vaut val (toutes si None), éventuellement pour une météo donnée."""
    n = s = 0
    for g, (k, sm) in st['groups'].items():
        if (val is None or g[idx] == val) and (w is None or g[0] == w):
            n += k
            s += sm
    return n, s


@skill
def group_means(c: Ctx):
    if not _has(c.low, r'all-row mean', r'averaged the two', r'equal weighting'):
        return []
    st = c.scan()
    ws = sorted({g[0] for g in st['groups']})
    n, s = _groups(st, 0)
    parts = [(w, *_groups(st, 0, w)) for w in ws]
    means = [(w, k, sm / k) for w, k, sm in parts]
    eq = sum(m for _, _, m in means) / len(means)
    allm = s / n
    return [Fact(f'The all-row mean EUI over the {th(n)} simulation rows is {dec(allm)}.', c.csv.sid, c.loc('all rows, Energy_Use_Intensity'), must=[dec(allm)], keep=True),
            Fact('The Weather_File group means are ' + listing([f'{dec(m)} for {w} ({th(k)} rows)' for w, k, m in means]) + f'; weighting them equally gives {dec(eq)}, '
                 f'{dec(abs(allm - eq))} {"below" if eq < allm else "above"} the all-row mean because the groups have different row counts.', c.csv.sid,
                 c.loc('Weather_File groups, Energy_Use_Intensity'), must=[dec(eq)], keep=True)]


@skill
def filtered_means(c: Ctx):
    m = re.search(r'(\w+)=(\w+) and (\w+)', c.text)
    st = c.scan()
    if not m or m.group(1) not in c.ix:
        return []
    w = next((g[0] for g in st['groups'] if g[0] and re.search(r'(?<![\w])' + re.escape(g[0]) + r' weather', c.text)), None)
    col, a, b = m.group(1), m.group(2), m.group(3)
    idx = 2 if col == st['cols']['r'] else 1 if col == st['cols']['t'] else None
    if idx is None:
        return []
    na, sa = _groups(st, idx, a, w)
    nb, sb = _groups(st, idx, b, w)
    if not na or not nb:
        return []
    ma, mb = sa / na, sb / nb
    scope = f'Within {w} weather' if w else 'Across all rows'
    return [Fact(f'{scope}, mean EUI is {dec(ma)} for {col}={a} ({th(na)} rows) and {dec(mb)} for {col}={b} ({th(nb)} rows); {b} minus {a} is {dec(mb - ma)} '
                 f'kWh/(m2*year).', c.csv.sid, c.loc(f'{col}; Energy_Use_Intensity'), must=[dec(ma), dec(mb), dec(mb - ma)], keep=True),
            Fact(f'No: the groups are different simulated configurations whose other inputs also vary, so the difference is an association, not the causal '
                 f'effect of installing renewables.', c.csv.sid, c.loc('input columns'), keep=True)]


@skill
def rating_mismatch(c: Ctx):
    if not (_has(c.low, r'disagree', r'mismatch') and _has(c.low, r'first letter')):
        return []
    st = c.scan()
    out = [Fact(f'{th(st["mism"])} rows have a Simple_Building_Energy_Rating that differs from the first letter of Building_Energy_Rating, out of {th(st["n"])}.',
                c.csv.sid, c.loc('columns Simple_Building_Energy_Rating; Building_Energy_Rating'), must=[th(st['mism'])], keep=True)]
    g = c.note_fact('No: agreement only shows internal consistency; the source note describes physics-based simulations, not an address census, and the CSV has '
                    'no address or certificate field.', r'simulations')
    if g:
        out.append(g)
    return out


# ================================================================= lignes citées
@skill
def line_change(c: Ctx):
    m = re.search(r'from line (\d+) to line (\d+)', c.low)
    if not (m and _has(c.low, r'percentage', r'%')):
        return []
    b, n_ = int(m.group(1)), int(m.group(2))
    rb, rn = c.line(b), c.line(n_)
    e = c.scan()['cols']['eui']
    if not (rb and rn and e):
        return []
    vb, vn = float(rb[e]), float(rn[e])
    ch = 100 * (vn - vb) / vb
    inputs = [h for h in c.head if c.dic.rows.get(h, {}).get('type', '').lower() == 'input']
    diff = [h for h in inputs if rb[h] != rn[h]]
    named = next((h for h in diff if re.search(r'hvac', h, re.I) and re.search(r'hvac', c.low)), None)
    others = [h for h in diff if h != named]
    out = [Fact(f'EUI is {dec(vn)} on CSV line {n_} and {dec(vb)} on line {b}: the change from line {b} to line {n_} is {dec(ch)}%.', c.csv.sid,
                c.loc(f'lines {min(b, n_)}-{max(b, n_)}, {e}'), must=[dec(ch)], keep=True)]
    if named:
        out.append(Fact(f'No: besides {named} ({rn[named]} vs {rb[named]}), {len(others)} other input parameters differ ({listing(others)}), so the change cannot be '
                        f'attributed to {named} alone.', c.csv.sid, c.loc(f'lines {min(b, n_)}-{max(b, n_)}, input columns'),
                        must=[str(len(others))], keep=True))
    return out


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        return _BIN[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval(node.operand)
    raise ValueError('expression non arithmétique')


@skill
def formula(c: Ctx):
    m = re.search(r'\bcalculate (\(.+?)\.(?: |$)', c.text, re.I)
    ks = c.cited_lines()
    if not (m and ks):
        return []
    r = c.line(ks[0])
    if not r:
        return []
    expr = m.group(1).replace('×', '*').replace('÷', '/')
    used = [h for h in sorted(c.head, key=len, reverse=True) if h in expr]
    sub = expr
    for h in used:
        sub = re.sub(r'(?<![\w-])' + re.escape(h) + r'(?![\w-])', f'({r[h]})', sub)
    if re.search(r'[A-Za-z_]', sub):
        return []
    val = _eval(ast.parse(sub, mode='eval'))
    target = next((h for h in c.head if h.lower() in c.low.split('match the reported', 1)[-1]), None) if 'reported' in c.low else c.scan()['cols']['eui']
    rep = float(r[target])
    same = dec(val) == dec(rep)
    shown = expr
    for h in sorted(used, key=len, reverse=True):
        shown = re.sub(r'(?<![\w-])' + re.escape(h) + r'(?![\w-])', raw(r[h]), shown)
    shown = shown.replace('*', '×')
    return [Fact(f'For CSV line {ks[0]}: {shown} = {dec(val)}.', c.csv.sid, c.loc(f'line {ks[0]}, ' + '; '.join(dict.fromkeys(used))), must=[dec(val)], keep=True),
            Fact(('Yes' if same else 'No') + f': the reported {target} is {dec(rep)}, so the formula {"matches" if same else "does not match"} to two decimals.',
                 c.csv.sid, c.loc(f'line {ks[0]}, {target}'), must=[dec(rep)], keep=True)]


_KEYS = [(r'\blighting\b', r'lighting.*energy'), (r'\bequipment\b', r'equipment.*energy'), (r'photovoltaic|\bpv\b', r'photovoltaic')]


def _terms(c, text):
    """[(signe, colonne, position)] des composants cités dans l'ordre du texte (noms exacts ou mots-clés)."""
    hits = []
    for h in c.head:
        for mm in re.finditer(r'(?<![\w-])' + re.escape(h) + r'(?![\w-])', text):
            hits.append((mm.start(), h))
    if len(hits) < 2:
        for kw, cp in _KEYS:
            mm = re.search(kw, text, re.I)
            h = c.col(cp)
            if mm and h:
                hits.append((mm.start(), h))
    hits.sort()
    out = []
    for pos, h in hits:
        before = text[max(0, pos - 12):pos].lower()
        out.append(('-' if 'minus' in before else '+', h, pos))
    return out


@skill
def component_sum(c: Ctx):
    ks = c.cited_lines()
    if not (ks and _has(c.low, r'\bplus\b', r'\badd\b', r'\bminus\b') and _has(c.low, r'reported', r'reproduce')):
        return []
    r = c.line(ks[0])
    if not r:
        return []
    m = re.search(r'(?:reproduce|reported) (\w+)', c.text)
    target = m.group(1) if m and m.group(1) in c.ix else None
    if not target:
        return []
    terms = [t for t in _terms(c, c.text[:m.start()]) if t[1] != target]
    if len(terms) < 2:
        return []
    val = sum(float(r[h]) * (1 if s == '+' else -1) for s, h, _ in terms)
    rep = float(r[target])
    expr = ''.join(f'{" + " if i and s == "+" else " − " if s == "-" else ""}{h} {raw(r[h])}' for i, (s, h, _) in enumerate(terms))
    gap = rep - val
    who = 'the first data record (CSV line 2)' if ks[0] == 2 and re.search(r'first (?:data )?record', c.low) else f'CSV line {ks[0]}'
    out = [Fact(f'For {who}: {expr} = {dec(val)}, against the reported {target} of {raw(r[target])}: '
                f'{"a gap of " + dec(abs(gap)) + (" (reported higher)" if gap > 0 else " (reported lower)") if abs(gap) >= 0.005 else "they agree to two decimals"}.',
                c.csv.sid, c.loc(f'line {ks[0]}, ' + '; '.join([h for _, h, _ in terms] + [target])),
                must=[dec(val)] + ([dec(abs(gap))] if abs(gap) >= 0.005 else []), keep=True)]
    if _has(c.low, r'assign', r'attribute', r'missing component'):
        out.append(Fact(f'No: none of the supplied columns accounts for the {dec(abs(gap))}, so the gap cannot be assigned to a particular missing component from these '
                        f'files.', c.dic.src.sid, f'{c.dic.src.name}, {c.dic.sheet}', keep=True))
    return out


@skill
def double_count(c: Ctx):
    if not (_has(c.low, r'should i add', r'add .* together') and not c.cited_lines()):
        return []
    st = c.scan()
    the, he, wse = st['cols']['the'], st['cols']['he'], st['cols']['wse']
    if not (the and he and wse and all(x in c.text for x in (the, he, wse))):
        return []
    r = c.line(2)
    s = float(r[he]) + float(r[wse])
    d = c.dic.rows.get(the, {})
    scope = f'all {th(st["n"])} rows' if st['dwithin'] == st['n'] else f'{th(st["dwithin"])} of the {th(st["n"])} rows'
    return [Fact(f'No: the workbook describes {the} as "{d.get("desc", "")}", and in the CSV it equals {he} + {wse} within {dec(st["dmax"])} on {scope} '
                 f'(line 2: {raw(r[he])} + {raw(r[wse])} = {dec(s)} vs {raw(r[the])}).', c.csv.sid, c.loc(f'all rows, {the}; {he}; {wse}'), must=[dec(s)], keep=True),
            Fact(f'Adding all three would count heating and water twice; {the} alone is the annual heating total.', c.dic.src.sid, c.dloc(the), keep=True)]


# ================================================================= scénarios hypothétiques
def _q(c, pat):
    m = re.search(pat, c.text)
    return (num(m.group(1)), m.group(1)) if m else (None, None)


@skill
def glazed_area(c: Ctx):
    wwr = c.col(r'window_to_wall')
    ks = c.cited_lines()
    a, at = _q(c, r'([\d.]+)\s*m² wall')
    if not (wwr and a and len(ks) >= 2):
        return []
    r1, r2 = c.line(ks[0]), c.line(ks[1])
    g1, g2 = a * float(r1[wwr]) / 100, a * float(r2[wwr]) / 100
    return [Fact(f'With {wwr} {r1[wwr]}% on line {ks[0]} and {r2[wwr]}% on line {ks[1]}, the {at} m² wall has {dec(g1)} m² and {dec(g2)} m² of glazing: '
                 f'{"an increase" if g2 >= g1 else "a decrease"} of {dec(abs(g2 - g1))} m² from line {ks[0]} to line {ks[1]}.', c.csv.sid,
                 c.loc(f'lines {ks[0]}-{ks[1]}, {wwr}'), must=[dec(g1), dec(g2), dec(abs(g2 - g1))], keep=True)]


@skill
def lighting_power(c: Ctx):
    ld = c.col(r'lighting_density')
    a, at = _q(c, r'([\d.]+)\s*m²')
    h, ht = _q(c, r'([\d,.]+)\s*hours')
    ks = c.cited_lines()
    if not (ld and a and h and ks and _has(c.low, r'lighting')):
        return []
    r = c.line(ks[0])
    p = float(r[ld]) * a
    e = p * h / 1000
    unit = c.dic.rows.get(ld, {}).get('unit', 'W/m²')
    return [Fact(f'The first record (line {ks[0]}) has {ld} {r[ld]} {unit}: {r[ld]} × {at} m² = {dec(p)} W ({dec(p / 1000)} kW) installed, and × {ht} h = '
                 f'{dec(e)} kWh per year at full lighting power.', c.csv.sid, c.loc(f'line {ks[0]}, {ld}') + f'; {c.dic.src.name}, {c.dic.rows.get(ld, {}).get("ref", "")}',
                 must=[dec(p), dec(e)], keep=True)]


@skill
def hot_water_energy(c: Ctx):
    dh = c.col(r'hot_water')
    a, at = _q(c, r'([\d.]+)\s*m²')
    d, dt = _q(c, r'(\d+) days')
    cp, cpt = _q(c, r'heat capacity (\d+(?:\.\d+)?)')
    dt_, dtt = _q(c, r'([\d.]+)\s*K temperature')
    eff, efft = _q(c, r'efficiency (\d+(?:\.\d+)?)')
    rho, rhot = _q(c, r'density (\d+(?:\.\d+)?)\s*kg/L')
    ks = c.cited_lines()
    if not (dh and a and d and cp and dt_ and eff and ks):
        return []
    rho = rho or 1.0
    r = c.line(ks[0])
    litres = float(r[dh]) * a * d
    useful = litres * rho * cp * dt_ / 3600
    inp = useful / eff
    return [Fact(f'{dh} on line {ks[0]} is {r[dh]} L/m²/day: {r[dh]} × {at} m² × {dt} days = {dec(litres)} L ({dec(litres * rho)} kg) per year.', c.csv.sid,
                 c.loc(f'line {ks[0]}, {dh}'), must=[dec(litres)], keep=True),
            Fact(f'Useful heat = {dec(litres * rho)} kg × {cpt} kJ/(kg·K) × {dtt} K / 3600 = {dec(useful)} kWh per year; input energy at efficiency {efft} = '
                 f'{dec(inp)} kWh per year.', c.csv.sid, c.loc(f'line {ks[0]}, {dh}'), must=[dec(useful), dec(inp)], keep=True)]


@skill
def hot_water_volume(c: Ctx):
    dh = c.col(r'hot_water')
    a, at = _q(c, r'([\d.]+)\s*m²')
    d, dt = _q(c, r'(\d+) days')
    ks = c.cited_lines()
    if not (dh and a and d and ks and _has(c.low, r'litres', r'liters')):
        return []
    r = c.line(ks[0])
    unit = c.dic.rows.get(dh, {}).get('unit', '')
    perday = float(r[dh]) * a
    return [Fact(f'The first record (line {ks[0]}) has {dh} {r[dh]} {unit}: {r[dh]} × {at} m² = {dec(perday)} litres per day, and × {dt} days = '
                 f'{dec(perday * d)} litres per year.', c.csv.sid, c.loc(f'line {ks[0]}, {dh}') + f'; {c.dic.src.name}, {c.dic.rows.get(dh, {}).get("ref", "")}',
                 must=[dec(perday), dec(perday * d)], keep=True)]


# ================================================================= sélection décrite dans le contexte
def _short(c):
    crit = c.criteria()
    if not crit:
        return None, None
    return crit, c.shortlist(crit)


@skill
def shortlist_bound(c: Ctx):
    m = re.search(r'upper (\w+) bound of ([\d.]+)', c.low)
    if not m:
        return []
    crit, rows = _short(c)
    if rows is None:
        return []
    b = float(m.group(2))
    ex = [x for x in rows if x[3] is not None and x[3] > b]
    keep = len(rows) - len(ex)
    first_out = rows and rows[0][3] is not None and rows[0][3] > b
    return [Fact(f'{th(len(ex))} of the {th(len(rows))} shortlisted rows have HVAC_Efficiency above {m.group(2)} (up to {max(x[3] for x in rows):g}), so the bound would '
                 f'exclude them and leave {th(keep)}.', c.csv.sid, c.loc('shortlisted rows, HVAC_Efficiency'), must=[th(len(ex)), th(keep)], keep=True),
            Fact(f'No: it is not a harmless formatting change; it removes {dec(100 * len(ex) / len(rows))}% of the shortlist' +
                 (f', including the lowest-EUI row (line {rows[0][1]}).' if first_out else '.'), c.csv.sid, c.loc('shortlisted rows'), keep=True)]


@skill
def shortlist_rounding(c: Ctx):
    m = re.search(r'review (\d+) shortlisted', c.low)
    if not (m and _has(c.low, r'round')):
        return []
    crit, rows = _short(c)
    k = int(m.group(1))
    if not rows or len(rows) < k:
        return []
    full = rows[k - 1]
    rnd = sorted(rows, key=lambda x: (Decimal(x[2]).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), x[1]))
    r36 = rnd[k - 1]
    if r36[1] == full[1]:
        return [Fact(f'Yes: both orderings select CSV line {full[1]} (EUI {full[2]}) as record {k}.', c.csv.sid, c.loc(f'line {full[1]}'), keep=True)]
    return [Fact(f'No: at full precision the {k}th shortlisted record is CSV line {full[1]} (EUI {full[2]}), but rounding to two decimals selects line {r36[1]} '
                 f'(EUI {r36[2]}).', c.csv.sid, c.loc(f'lines {full[1]}; {r36[1]}, Energy_Use_Intensity'), keep=True),
            Fact(f'Both round to {dec(full[0])}, and the CSV-line tie-break then puts line {min(full[1], r36[1])} first, although line {r36[1]} has the higher full-precision '
                 f'EUI.', c.csv.sid, c.loc(f'lines {full[1]}; {r36[1]}'), keep=True)]


@skill
def shortlist_first(c: Ctx):
    if not (_has(c.low, r'lowest eui', r'inspect first') and _has(c.low, r'shortlist')):
        return []
    crit, rows = _short(c)
    if not rows:
        return []
    e, k, s, _ = rows[0]
    return [Fact(f'CSV line {k} has the lowest EUI among the {th(len(rows))} shortlisted rows: {s} kWh/(m2*year), {dec(e)} to two decimals.', c.csv.sid,
                 c.loc(f'line {k}, Energy_Use_Intensity'), must=[th(len(rows)), dec(e)], keep=True)]


@skill
def shortlist_count(c: Ctx):
    if not (_has(c.low, r'shortlist') and _has(c.low, r'how many')):
        return []
    crit, rows = _short(c)
    if rows is None:
        return []
    return [Fact(f'{th(len(rows))} simulation rows meet the shortlist ({c.crit_text(crit)}); they are simulated configurations, not unique real buildings.', c.csv.sid,
                 c.loc('all rows, shortlist columns'), must=[th(len(rows))], keep=True)]


_ORDER = ['header_mismatch', 'unit_area', 'unit_people', 'unit_label', 'range_check', 'row_count', 'unique_key', 'weather_split', 'group_means', 'filtered_means',
          'rating_mismatch', 'line_change', 'formula', 'component_sum', 'double_count', 'glazed_area', 'lighting_power', 'hot_water_energy', 'hot_water_volume',
          'shortlist_bound', 'shortlist_rounding', 'shortlist_first', 'shortlist_count']
SKILLS.sort(key=lambda fn: _ORDER.index(fn.__name__))


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts, used = [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, ZeroDivisionError, TypeError, IndexError, StopIteration, AttributeError, SyntaxError):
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
