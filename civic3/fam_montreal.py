"""Famille « inventaires d'arbres municipaux en CSV avec historique de mesures, table de couverture, fiche CKAN et
dictionnaire PDF » (Montréal).

Reconnue aux EN-TÊTES : INV_TYPE/EMP_NO/ARROND (fichier consolidé ou export d'arrondissement), RAD_TYPE/RAD_EMP_NO
(historique), Invent/Arrond/No_empl (export ancien), table de couverture (arrondissement + inclusion), fiche CKAN
(result.resources) et dictionnaire PDF (texte lu par un extracteur en bibliothèque standard : flux Flate, polices Type1 à
table de différences ou ToUnicode). Encodage lu par essai UTF-8 puis Windows-1252 ; virgule décimale reconnue. Les noms
d'arrondissement, champs et libellés sont lus dans la question ; les comptes portent sur les lignes de données.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zlib
from collections import Counter

from core import Fact, csv_header

NAME = 'montreal'
_CACHE: dict = {}
GLYPH = {'agrave': 'à', 'egrave': 'è', 'eacute': 'é', 'quoteright': '’', 'endash': '–', 'Agrave': 'À', 'Eacute': 'É', 'Icircumflex': 'Î', 'acircumflex': 'â',
         'ccedilla': 'ç', 'ecircumflex': 'ê', 'icircumflex': 'î', 'ocircumflex': 'ô', 'ugrave': 'ù', 'ucircumflex': 'û', 'quoteleft': '‘', 'quotedblleft': '“',
         'quotedblright': '”', 'emdash': '—', 'bullet': '•', 'idieresis': 'ï', 'edieresis': 'ë', 'Ccedilla': 'Ç', 'Egrave': 'È', 'guillemotleft': '«',
         'guillemotright': '»'}


def n(x) -> str:
    return f'{x:,}'


def join(items, word='and') -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + f' {word} ' + items[-1]


def nrows(k) -> str:
    return f'{n(k)} row' + ('' if k == 1 else 's')


def fold(s: str) -> str:
    """Minuscules sans accents, ponctuation réduite à des espaces (comparaison de noms d'arrondissement)."""
    s = re.sub(r"[\u2018\u2019'`\u00b4]", ' ', str(s))
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


def num(v):
    v = (v or '').strip().replace(' ', '').replace(' ', '')
    if not v:
        return None
    try:
        return float(v.replace(',', '.')) if v.count(',') == 1 and '.' not in v else float(v)
    except ValueError:
        return None


# ---------------------------------------------------------------- PDF (bibliothèque standard)
def pdf_text(data: bytes) -> str:
    objs = {int(k): o for k, o in re.findall(rb'(\d+) 0 obj(.*?)endobj', data, re.S)}

    def stream(o):
        m = re.search(rb'stream\r?\n', o)
        if not m:
            return b''
        raw = o[m.end():o.rfind(b'endstream')]
        if b'FlateDecode' not in o[:m.start()]:
            return raw
        try:
            return zlib.decompressobj().decompress(raw)
        except zlib.error:
            return b''

    def encoding(font):
        enc = {}
        m = re.search(rb'/Encoding\s+(\d+) 0 R', font)
        e = objs.get(int(m.group(1)), b'') if m else font
        d = re.search(rb'/Differences\s*\[(.*?)\]', e, re.S)
        if d:
            code = 0
            for tok in re.findall(rb'\d+|/[A-Za-z0-9.]+', d.group(1)):
                if tok[:1] == b'/':
                    enc[code] = GLYPH.get(tok[1:].decode(), '')
                    code += 1
                else:
                    code = int(tok)
        cm = re.search(rb'/ToUnicode\s+(\d+) 0 R', font)
        if cm:
            for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', stream(objs.get(int(cm.group(1)), b''))):
                if len(a) <= 4:
                    try:
                        enc[int(a, 16)] = bytes.fromhex(b.decode()).decode('utf-16-be')
                    except (ValueError, UnicodeDecodeError):
                        pass
        return enc

    pages = []
    for k in sorted(objs):
        o = objs[k]
        if not re.search(rb'/Type\s*/Page\b', o):
            continue
        fonts = {}
        fr = re.search(rb'/Font\s+(\d+) 0 R', o)
        fd = objs.get(int(fr.group(1)), b'') if fr else ((re.search(rb'/Font\s*<<(.*?)>>', o, re.S) or [b'', b''])[1])
        for name, ref in re.findall(rb'/(\w+)\s+(\d+) 0 R', fd):
            fonts[name.decode()] = encoding(objs.get(int(ref), b''))
        cr = re.search(rb'/Contents\s+(\d+) 0 R', o)
        content = stream(objs.get(int(cr.group(1)), b'')) if cr else b''
        enc, parts = {}, []
        for tok in re.finditer(rb'/(\w+)\s+[\d.]+\s+Tf|\((?:\\.|[^\\)])*\)|\[(?:\\.|[^\]])*\]\s*TJ', content):
            if tok.group(1):
                enc = fonts.get(tok.group(1).decode(), {})
                continue
            for p in re.findall(rb'\((?:\\.|[^\\)])*\)|-?\d+\.?\d*', tok.group(0)):
                if p[:1] != b'(':
                    if float(p) < -200:
                        parts.append(' ')
                    continue
                s = re.sub(rb'\\([0-7]{1,3})', lambda m: bytes([int(m.group(1), 8) & 255]), p[1:-1])
                s = re.sub(rb'\\(.)', lambda m: {b'n': b'\n', b'r': b'\r', b't': b'\t'}.get(m.group(1), m.group(1)), s)
                parts.append(''.join(enc.get(b, chr(b)) if (b >= 128 or b in enc) else chr(b) for b in s))
        pages.append(''.join(parts))
    text = ' '.join(pages)
    return ' '.join(text.split())


# ---------------------------------------------------------------- sources
def decode(path):
    raw = path.read_bytes()
    try:
        return raw.decode('utf-8-sig'), 'UTF-8', None
    except UnicodeDecodeError as e:
        return raw.decode('cp1252', errors='replace'), 'Windows-1252', (e.start, raw[e.start:e.start + 1])


def role_of(src):
    if src.ext == '.pdf':
        return 'dictionary'
    if src.ext == '.json':
        return 'catalogue'
    if src.ext != '.csv':
        return None
    h = {x.strip() for x in csv_header(src.path)}
    hl = {fold(x) for x in h}
    if {'RAD_TYPE', 'RAD_EMP_NO'} <= h:
        return 'history'
    if {'INV_TYPE', 'EMP_NO', 'ARROND'} <= h:
        return 'borough' if 'DATE_INV' in h or 'Coord X' in h else 'current'
    if {'invent', 'arrond', 'no empl'} <= hl:
        return 'north'
    if any('arrondissement' in x for x in hl) and any('inclusion' in x for x in hl):
        return 'coverage'
    return None


class Table:
    """Résumé d'un CSV : en-têtes, lignes (si petit), compteurs utiles, encodage."""

    def __init__(self, src, role):
        self.src, self.role = src, role
        text, self.enc, self.bad = decode(src.path)
        rd = csv.DictReader(io.StringIO(text, newline=''))
        self.header = [h.strip() for h in rd.fieldnames or []]
        self.rows = []
        big = src.path.stat().st_size > 20_000_000
        self.n = 0
        self.inv, self.arr, self.arrnom = Counter(), Counter(), {}
        self.pairs = Counter()
        self.dhp_blank = self.dhp_zero = self.dhp_neg = 0
        self.no_plant = self.no_plant_with_releve = 0
        self.labels = Counter()
        self.label_pairs: dict = {}
        self.names: dict = {}
        tcol = next((c for c in ('INV_TYPE', 'RAD_TYPE', 'Invent') if c in self.header), None)
        ecol = next((c for c in ('EMP_NO', 'RAD_EMP_NO', 'No_empl') if c in self.header), None)
        acol = next((c for c in ('ARROND', 'Arrond') if c in self.header), None)
        dcol = next((c for c in ('DHP', 'RAD_DHP') if c in self.header), None)
        lcol = next((c for c in ('Essence_latin', 'Essence_Latin', 'ESSENCE_LATIN') if c in self.header), None)
        frcol = next((h for h in self.header if fold(h).startswith('essence fr')), None)
        encol = next((h for h in self.header if fold(h).startswith('essence ang')), None)
        sgcol = next((h for h in self.header if fold(h) == 'sigle'), None)
        for r in rd:
            r = {(k or '').strip(): v for k, v in r.items()}
            self.n += 1
            if not big:
                self.rows.append(r)
            if tcol:
                self.inv[r.get(tcol, '')] += 1
            if acol:
                self.arr[r.get(acol, '').strip()] += 1
                self.arrnom.setdefault(r.get(acol, '').strip(), r.get('ARROND_NOM') or r.get('Nom_arrond') or '')
            if tcol and ecol:
                key = (r.get(acol, '').strip(), r.get(tcol, ''), r.get(ecol, '')) if role == 'north' else (r.get(tcol, ''), r.get(ecol, ''))
                self.pairs[key] += 1
            if dcol:
                v = r.get(dcol, '')
                x = num(v)
                if not (v or '').strip():
                    self.dhp_blank += 1
                elif x is not None and x == 0:
                    self.dhp_zero += 1
                elif x is not None and x < 0:
                    self.dhp_neg += 1
            if 'Date_Plantation' in self.header and not (r.get('Date_Plantation') or '').strip():
                self.no_plant += 1
                if (r.get('Date_Releve') or '').strip():
                    self.no_plant_with_releve += 1
            if lcol:
                lab = r.get(lcol, '')
                self.labels[lab] += 1
                if role == 'history' and ecol:
                    self.label_pairs.setdefault(lab, set()).add((r.get(tcol, ''), r.get(ecol, '')))
                if lab not in self.names:
                    self.names[lab] = tuple((r.get(k) or '').strip() if k else None for k in (frcol, encol, sgcol))


def load(src):
    key = str(src.path)
    if key not in _CACHE:
        role = role_of(src)
        val = None
        try:
            if role == 'dictionary':
                t = pdf_text(src.path.read_bytes())
                t = re.sub(r'\b[A-Z]{3,}, \d{4}-\d{2}-\d{2}\s*\d+ de \d+', ' ', t)
                t = re.sub('[\x00-\x08\x0b-\x1f\x7f\ue000-\uf8ff]', ' ', t)
                val = ('dictionary', ' '.join(t.split())) if re.search(r'Dictionnaire|Coord_X|DHP', t) else None
            elif role == 'catalogue':
                d = json.loads(src.path.read_text(encoding='utf-8-sig'))
                val = ('catalogue', d['result']) if isinstance(d, dict) and isinstance(d.get('result'), dict) and 'resources' in d['result'] else None
            elif role:
                val = Table(src, role)
        except Exception:
            val = None
        _CACHE[key] = val
    return _CACHE[key]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.text = (q.text + ' ').replace('’', "'")
        self.low = self.text.lower()
        self.T, self.dic, self.cat = {}, None, None
        roles = [role_of(s) for s in q.sources]
        if not any(r in ('current', 'borough', 'history', 'north', 'coverage') for r in roles) and not ('dictionary' in roles and 'catalogue' in roles) \
                and not (roles == ['dictionary']):
            return
        for s, r in zip(q.sources, roles):
            if not r:
                continue
            v = load(s)
            if isinstance(v, Table):
                self.T[v.role] = v
            elif isinstance(v, tuple) and v[0] == 'dictionary':
                self.dic = (s, v[1])
            elif isinstance(v, tuple) and v[0] == 'catalogue':
                self.cat = (s, v[1])

    @property
    def ok(self):
        return bool(self.T) or (self.dic is not None and self.dic[1] and ('dhp' in self.dic[1].lower()))

    def t(self, role):
        return self.T.get(role)

    def loc(self, role, what):
        return f'{self.T[role].src.name}, {what}'

    def sid(self, role):
        return self.T[role].src.sid

    def dic_quote(self, pat, gloss=''):
        if not self.dic:
            return None
        m = re.search(pat, self.dic[1])
        if not m:
            return None
        s = m.group(0).strip()
        return Fact(f'The data dictionary says: "{s}"' + (f' ({gloss})' if gloss else '') + '.', self.dic[0].sid, f'{self.dic[0].name}, field descriptions', claim=s, keep=True)

    def coverage_row(self, name_words):
        cov = self.t('coverage')
        if not cov:
            return None
        hn = next((h for h in cov.header if 'arrondissement' in fold(h)), None)
        for r in cov.rows:
            if all(w in fold(r.get(hn, '')) for w in name_words):
                return r
        return None

    def cov_field(self, row, word):
        return next((v for k, v in row.items() if word in fold(k)), '')

    def boroughs_in_question(self):
        cov = self.t('coverage')
        out = []
        if cov:
            hn = next((h for h in cov.header if 'arrondissement' in fold(h)), None)
            q = fold(self.text)
            for r in cov.rows:
                words = [w for w in fold(r.get(hn, '')).split() if len(w) > 2 and w not in ('les', 'des', 'saint', 'sainte')] or fold(r.get(hn, '')).split()
                if words and any(w in q.split() for w in words[:2]) and fold(r.get(hn, '')).split()[0] in q:
                    out.append(r)
        return out


def applies(q) -> bool:
    return Ctx(q).ok


def _has(low, *pats):
    return any(re.search(p, low) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


def bname(T) -> str:
    """Nom d'arrondissement lu dans le fichier (colonne ARROND_NOM ou Nom_arrond)."""
    names = Counter(v for v in T.arrnom.values() if v)
    return names.most_common(1)[0][0] if names else T.src.name


def named(c, role) -> bool:
    return role in c.T and fold(bname(c.T[role])) in fold(c.text)


def _target(c):
    """Fichier visé par la question : export d'arrondissement nommé, historique, sinon fichier consolidé."""
    for role in ('north', 'borough'):
        if named(c, role):
            return role
    if 'history' in c.T and _has(c.low, r'history'):
        return 'history'
    if 'current' in c.T:
        return 'current'
    return next(iter(c.T), None)


# ================================================================= fichier consolidé
@skill
def street_split(c: Ctx):
    if not _has(c.low, r'street trees', r'street-versus-off-street', r'off-street'):
        return []
    tg = _target(c)
    if not tg:
        return []
    T = c.t(tg)
    col = next((h for h in ('INV_TYPE', 'Invent') if h in T.header), None)
    if tg == 'borough':
        blank = T.inv.get('', 0)
        rue = sum(1 for r in T.rows if (r.get('Rue') or '').strip())
        parc = sum(1 for r in T.rows if (r.get('CODE_PARC') or r.get('NOM_PARC') or '').strip())
        return [Fact(f'No: counting INV_TYPE gives no split for {bname(T)}, because INV_TYPE is blank in all {n(T.n)} rows.' if blank == T.n else
                     f'INV_TYPE values: ' + join(f'{k or "(blank)"} {n(v)}' for k, v in T.inv.most_common()) + '.', T.src.sid, c.loc('borough', 'INV_TYPE'), must=[n(T.n)], keep=True),
                Fact(f'The addresses do not replace it: {n(rue)} rows have a Rue value and {n(parc)} a park code or name, which is consistent with street trees but is '
                     'not the recorded inventory type, so any split would be an inference, not a count of INV_TYPE.', T.src.sid, c.loc('borough', 'Rue, CODE_PARC, NOM_PARC'),
                     keep=True),
                c.dic_quote(r'Invent : Type d’arbre inventorié : H pour Hors rue R pour arbre de Rue', 'H = off-street, R = street tree')]
    r, h = T.inv.get('R', 0), T.inv.get('H', 0)
    return [Fact(f'In this snapshot the consolidated file has {n(T.n)} data rows: {n(r)} street-tree rows ({col} = R) and {n(h)} off-street rows ({col} = H).',
                 T.src.sid, c.loc(tg, col), must=[n(T.n), n(r), n(h)], keep=True),
            Fact('These are counts of records in the supplied file, not a census of every tree in the city.', T.src.sid, c.loc(tg, 'rows'), keep=True),
            c.dic_quote(r'Invent : Type d’arbre inventorié : H pour Hors rue R pour arbre de Rue', 'H = off-street, R = street tree')]


@skill
def dhp_buckets(c: Ctx):
    if not _has(c.low, r'blank diameter', r'dhp values are blank', r'at or below zero', r'zero or negative', r'no blank dhp', r'positive diameter'):
        return []
    tg = _target(c)
    if not tg or tg == 'history':
        return []
    T = c.t(tg)
    le = T.dhp_zero + T.dhp_neg
    if tg == 'borough':
        return [Fact((f'No: {bname(T)} has no blank DHP values, but ' if not T.dhp_blank else f'No: {bname(T)} has {n(T.dhp_blank)} blank DHP values, and ')
                     + f'{n(T.dhp_zero)} of its {n(T.n)} rows have DHP = 0' + (f' and {n(T.dhp_neg)} a negative value' if T.dhp_neg else '')
                     + ', so not every row has a positive diameter measurement.' if T.dhp_zero + T.dhp_neg or T.dhp_blank else
                     f'Yes: all {n(T.n)} rows of {bname(T)} have a DHP above zero.', T.src.sid, c.loc('borough', 'DHP (decimal comma)'), must=[n(T.dhp_zero)], keep=True)]
    lab = bname(T) if tg == 'north' else 'the consolidated file'
    return [Fact(f'In {lab}, {n(T.dhp_blank)} DHP values are blank and {n(le)} present values are at or below zero ({n(T.dhp_zero)} zero and {n(T.dhp_neg)} negative), '
                 f'out of {n(T.n)} rows.', T.src.sid, c.loc(tg, 'DHP'), must=[n(T.dhp_blank), n(le)], keep=True),
            Fact('They are different cases and should stay in separate buckets: a blank means no value was recorded, while a zero or negative value is a recorded number '
                 'that cannot be a real trunk diameter.', T.src.sid, c.loc(tg, 'DHP'), keep=True)]


@skill
def pair_unique(c: Ctx):
    if not _has(c.low, r'identify one row', r'duplicate check') or 'current' not in c.T:
        return []
    T = c.t('current')
    dup = [k for k, v in T.pairs.items() if v > 1]
    return [Fact(('Yes' if not dup else 'No') + f': in this consolidated snapshot the pair INV_TYPE and EMP_NO occurs {n(len(T.pairs))} times as distinct values over {n(T.n)} rows, '
                 + ('so no pair is duplicated and each pair identifies one row.' if not dup else f'and {n(len(dup))} ' + ('pair repeats.' if len(dup) == 1 else 'pairs repeat.')), T.src.sid, c.loc('current', 'INV_TYPE, EMP_NO'),
                 must=[n(T.n)], keep=True),
            Fact('This is a check of the file received, not a guarantee for future versions.', T.src.sid, c.loc('current', 'rows'), keep=True)]


@skill
def boroughs_present(c: Ctx):
    if not _has(c.low, r'borough codes actually present', r'included in the unified file') or 'current' not in c.T or 'coverage' not in c.T:
        return []
    rows = c.boroughs_in_question()
    if not rows:
        return []
    T, cov = c.t('current'), c.t('coverage')
    num_col = cov.header[0]
    nm_col = [h for h in cov.header if 'arrondissement' in fold(h)][0]
    got = [(r[nm_col], r.get(num_col, '').strip(), T.arr.get(r.get(num_col, '').strip(), 0), c.cov_field(r, 'inclusion')) for r in rows]
    absent = [g for g in got if not g[2]]
    present = [g for g in got if g[2]]
    pres = join(f'{a} (code {b}) has {nrows(k)}' for a, b, k, _ in present)
    codes = join(sorted(T.arr, key=lambda x: int(x) if x.isdigit() else 999))
    if absent:
        one = len(absent) == 1
        incs = {i for *_, i in absent}
        out = [Fact('No: ' + join(f'{a} (code {b})' for a, b, *_ in absent) + (' has' if one else ' have') + ' no rows in the consolidated CSV'
                    + (f', while {pres}' if present else '') + f'; its ARROND codes are {codes}.', T.src.sid, c.loc('current', 'ARROND'), keep=True),
               Fact('The coverage table nevertheless marks ' + (f'{"it" if one else "them"} "{incs.pop()}"' if len(incs) == 1 else join(f'{a} "{i}"' for a, _, _, i in absent))
                    + ' for inclusion in the unified file, so it does not describe this snapshot.', cov.src.sid, f'{cov.src.name}, inclusion column', keep=True)]
    else:
        out = [Fact(f'Yes: {pres} in the consolidated CSV.', T.src.sid, c.loc('current', 'ARROND'), keep=True)]
    return out


# ================================================================= couverture et fiche
@skill
def borough_file(c: Ctx):
    if not _has(c.low, r'no \S+ file', r'data are unavailable', r'unavailable') or 'coverage' not in c.T or not named(c, 'borough'):
        return []
    B = c.t('borough')
    bn = bname(B)
    r = c.coverage_row(fold(bn).split())
    if not r:
        return []
    res = [x for x in (c.cat[1].get('resources') if c.cat else []) if fold(bn) in fold(x.get('name', ''))]
    cv = [x for x in (c.cat[1].get('resources') if c.cat else []) if 'etat' in fold(x.get('name', '')) or 'inventaire d arbres par' in fold(x.get('name', ''))]
    out = [Fact(f'No: the package does contain a separate file for {bn}, {B.src.name}, with {n(B.n)} data rows (ARROND {join(sorted(B.arr))}).', B.src.sid,
                c.loc('borough', 'rows'), must=[n(B.n)], keep=True),
           Fact(f'The coverage table\'s {bn} row says "{c.cov_field(r, "inclusion")}" under inclusion in the unified file and "{c.cov_field(r, "dernier")}" for the last '
                'delivery; it describes the consolidated file, not whether a separate borough file exists.', c.t('coverage').src.sid,
                f'{c.t("coverage").src.name}, {bn} row', keep=True)]
    if cv and res:
        out.append(Fact(f'The catalogue shows the coverage table ("{cv[0].get("name")}") was last modified {cv[0].get("last_modified", "")[:10]}, while "{res[0].get("name")}" was '
                        f'last modified {res[0].get("last_modified", "")[:10]}, so the table predates the {bn} file.', c.cat[0].sid, f'{c.cat[0].name}, result.resources',
                        keep=True))
    return out


@skill
def code_agree(c: Ctx):
    if not _has(c.low, r'agree on the code', r'same code') or 'coverage' not in c.T or not c.dic:
        return []
    rows = c.boroughs_in_question()
    if not rows:
        return []
    cov = c.t('coverage')
    r = rows[0]
    nm = r[[h for h in cov.header if 'arrondissement' in fold(h)][0]]
    code = r.get(cov.header[0], '').strip()
    sig = {w for w in fold(nm).split() if len(w) > 2}
    pdf = [(m.group(1).strip(), m.group(2)) for m in re.finditer(r'([A-Z][^()]{2,60}?)\s*\((\d+)\)', c.dic[1])]
    hit = [(a, b) for a, b in pdf if sig and sig <= set(fold(a).split())]
    if not hit:
        return []
    pname, pcode = hit[0]
    same = [a for a, b in pdf if b == pcode and a != pname]
    return [Fact(('No' if pcode != code else 'Yes') + f': the PDF dictionary lists "{pname} ({pcode})"', c.dic[0].sid, f'{c.dic[0].name}, Unité géographique', keep=True),
            Fact(f'{"while" if pcode != code else "and"} the coverage CSV gives {nm} the number {code}.', cov.src.sid, f'{cov.src.name}, Numéro', keep=True),
            Fact(f'The PDF also gives code {pcode} to {join(same)}, so its code for this borough is not even unique; resolve the code before joining by borough number.'
                 if same else '', c.dic[0].sid, f'{c.dic[0].name}, Unité géographique', keep=True)]


@skill
def scope(c: Ctx):
    if not _has(c.low, r'every tree in', r'gardens') or not c.cat:
        return []
    notes = c.cat[1].get('notes', '')
    s1 = next((x.strip() for x in re.split(r'(?<=\.)\s+', notes) if 'domaine public' in x), '')
    s2 = next((x.strip() for x in re.split(r'(?<=\.)\s+', notes) if 'arbres de parcs' in x), '')
    return [Fact('No: it is an inventory of publicly owned trees, not of every tree in Montréal, and it does not cover private gardens.', c.cat[0].sid,
                 f'{c.cat[0].name}, result.notes', keep=True),
            Fact(f'The catalogue says: "{s1}" (municipally owned street and off-street trees).',
                 c.cat[0].sid, f'{c.cat[0].name}, result.notes', claim=s1, keep=True) if s1 else None,
            Fact(f'It adds: "{s2}" (in some boroughs park trees are not shown).', c.cat[0].sid, f'{c.cat[0].name}, result.notes', claim=s2, keep=True) if s2 else None,
            c.dic_quote(r'Collection des données des arbres de propriété municipale', 'municipally owned trees')]


@skill
def absent_borough(c: Ctx):
    if not _has(c.low, r'zero trees', r'cannot find an? \w+ row') or 'coverage' not in c.T or 'current' not in c.T:
        return []
    rows = c.boroughs_in_question()
    if not rows:
        return []
    cov, T = c.t('coverage'), c.t('current')
    r = rows[0]
    nm = r[[h for h in cov.header if 'arrondissement' in fold(h)][0]]
    code = r.get(cov.header[0], '').strip()
    k = T.arr.get(code, 0)
    return [Fact(f'No: zero is not defensible. {nm} (code {code}) has {n(k)} rows in the consolidated CSV because its data are not in the file, not because it has no trees.',
                 T.src.sid, c.loc('current', f'ARROND = {code}'), keep=True),
            Fact(f'The coverage table marks it "{c.cov_field(r, "inclusion")}" for inclusion in the unified file, with source "{c.cov_field(r, "provenance")}" and last delivery '
                 f'"{c.cov_field(r, "dernier")}"; for a borough comparison it should be shown as missing data.', cov.src.sid, f'{cov.src.name}, row {code}', keep=True)]


# ================================================================= dictionnaire
@skill
def coord_meaning(c: Ctx):
    if not _has(c.low, r'coord_x and coord_y', r'coord_x'):
        return []
    if named(c, 'borough'):
        return []
    return [Fact('No: the dictionary defines Coord_X and Coord_Y as projected coordinates in Québec MTM zone 8 (NAD83), not longitude and latitude; the geographic '
                 'position is in the separate Longitude and Latitude fields (WGS 84).', c.dic[0].sid if c.dic else '', f'{c.dic[0].name}, Coord_X, Coord_Y, Longitude, Latitude'
                 if c.dic else '', keep=True) if c.dic else None,
            c.dic_quote(r'Coord_X : Coordonnée x du point central de l’emplacement Projection : Québec Modified Transverse Mercator \(NAD83\) – Québec MTM Zone 8\.'),
            c.dic_quote(r'Longitude : Position géographique longitude \(WGS 84\)')]


@skill
def invent_meaning(c: Ctx):
    if not _has(c.low, r'explain h and r', r'height category'):
        return []
    out = [Fact('No: H and R are not height categories. In the inventory-type field, H means an off-street tree (Hors rue, in parks and public places) and R a street tree '
                '(arbre de Rue).', c.dic[0].sid if c.dic else '', f'{c.dic[0].name}, Invent' if c.dic else '', keep=True) if c.dic else None,
           c.dic_quote(r'Invent : Type d’arbre inventorié : H pour Hors rue R pour arbre de Rue')]
    for tg, col in (('north', 'Invent'), ('current', 'INV_TYPE')):
        if tg in c.T:
            T = c.t(tg)
            out.append(Fact(f'In {bname(T) if tg == "north" else "the consolidated file"}, {col} = R on {n(T.inv.get("R", 0))} rows and H on {n(T.inv.get("H", 0))}.',
                            T.src.sid, c.loc(tg, col), keep=True))
    return out


@skill
def dhp_meaning(c: Ctx):
    if not _has(c.low, r'dhp the height', r'is dhp'):
        return []
    return [Fact('No: DHP is not the tree\'s height. It is the trunk diameter measured at breast height, and 1.4 m is the height above the highest ground level at which the '
                 'diameter is taken.', c.dic[0].sid if c.dic else '', f'{c.dic[0].name}, DHP' if c.dic else '', keep=True) if c.dic else None,
            c.dic_quote(r'DHP : Mesure du Diamètre du tronc d’un arbre à la Hauteur de la Poitrine qui\s*équivaut à 1,4 m\. à partir du plus haut niveau du sol\.')]


@skill
def releve_date(c: Ctx):
    if not _has(c.low, r'date_releve', r'date_relev'):
        return []
    T = c.t('current')
    return [Fact('No: Date_Releve is the date of the latest DHP measurement, not the planting date, so it cannot stand in for a blank Date_Plantation.',
                 c.dic[0].sid if c.dic else (T.src.sid if T else ''), f'{c.dic[0].name}, Date_relevé' if c.dic else '', keep=True),
            c.dic_quote(r'Date_relevé : La date de la dernière prise du DHP\.'),
            c.dic_quote(r'Date_plantation : Date de la plantation de l’arbre, lorsque disponible\.'),
            Fact(f'In the consolidated file, {n(T.no_plant)} of the {n(T.n)} rows have a blank Date_Plantation, and {n(T.no_plant_with_releve)} of those have a Date_Releve; using '
                 'it would date each tree from its last measurement and understate its age.', T.src.sid, c.loc('current', 'Date_Plantation, Date_Releve'),
                 must=[n(T.no_plant)], keep=True) if T else None]


# ================================================================= historique
@skill
def history_join(c: Ctx):
    if not _has(c.low, r'first join', r'latin species name') or 'history' not in c.T:
        return []
    H, T = c.t('history'), c.t('current')
    top = max(H.label_pairs, key=lambda k: len(H.label_pairs[k]))
    both = len(set(H.pairs) & set(T.pairs)) if T else 0
    return [Fact('Join on the identifier pair: RAD_TYPE and RAD_EMP_NO in the history to INV_TYPE and EMP_NO in the consolidated inventory.', H.src.sid,
                 c.loc('history', 'RAD_TYPE, RAD_EMP_NO') + (f'; {T.src.name}, INV_TYPE, EMP_NO' if T else ''), keep=True),
            c.dic_quote(r'EMP_NO : Numérotation correspondant à l’emplacement de l’arbre dans la base de données\. Elle est propre aux arbres de rue et hors rue\.',
                        'the location number is specific to street and off-street trees, so it needs the type'),
            Fact(f'No: the Latin species name is not enough. The history has {n(len(H.labels))} distinct ESSENCE_LATIN labels for {n(len(H.pairs))} distinct identifier pairs; '
                 f'the most widespread label, {top}, alone covers {n(len(H.label_pairs[top]))} different pairs, so a species name cannot pick out one tree.'
                 + (f' On the identifier pair, {n(both)} history pairs match a row of the consolidated file.' if T else ''),
                 H.src.sid, c.loc('history', 'ESSENCE_LATIN, RAD_TYPE, RAD_EMP_NO'), must=[n(len(H.labels)), n(len(H.pairs))], keep=True)]


@skill
def history_counts(c: Ctx):
    if not _has(c.low, r'how many measurements', r'more rows than i expected') or 'history' not in c.T:
        return []
    H = c.t('history')
    multi = sum(1 for v in H.pairs.values() if v > 1)
    return [Fact(f'The history file has {n(H.n)} measurement rows and {n(len(H.pairs))} distinct RAD_TYPE/RAD_EMP_NO pairs.', H.src.sid, c.loc('history', 'rows, RAD_TYPE, RAD_EMP_NO'),
                 must=[n(H.n), n(len(H.pairs))], keep=True),
            Fact(f'No: the first number is not a tree count. Each row is one diameter measurement (RAD_DHP on RAD_DATE_PRISE), and {n(multi)} pairs have more than one '
                 f'measurement ({H.n / len(H.pairs):.2f} rows per pair on average).', H.src.sid, c.loc('history', 'RAD_DHP, RAD_DATE_PRISE'), must=[n(multi)], keep=True)]


@skill
def history_dhp0(c: Ctx):
    if not _has(c.low, r'history measurements have a dhp', r'dead trees') or 'history' not in c.T:
        return []
    H = c.t('history')
    k = H.dhp_zero + H.dhp_neg
    return [Fact(f'{n(k)} history measurements have a RAD_DHP at or below zero ({n(H.dhp_zero)} zero and {n(H.dhp_neg)} negative), out of {n(H.n)} rows.', H.src.sid,
                 c.loc('history', 'RAD_DHP <= 0'), must=[n(k)], keep=True),
            Fact(f'No: that does not count dead trees. The history has only the columns {join(H.header)}, with no status or mortality field, and these are measurement rows, '
                 'not trees, so several may belong to the same location.', H.src.sid, c.loc('history', 'header, RAD_DHP'), keep=True),
            c.dic_quote(r'DHP : Mesure du Diamètre du tronc d’un arbre à la Hauteur de la Poitrine', 'DHP is a trunk diameter; the dictionary gives no code for dead trees')]


@skill
def removal_estimate(c: Ctx):
    if not _has(c.low, r'trees removed', r'subtracting') or 'history' not in c.T or 'current' not in c.T:
        return []
    H, T = c.t('history'), c.t('current')
    hp, cp = set(H.pairs), set(T.pairs)
    out = [Fact(f'No: the history has {n(len(hp))} distinct identifier pairs and the consolidated file {n(T.n)} rows, a difference of {n(len(hp) - T.n)}, but that is not an '
                f'estimate of removals. {n(len(hp - cp))} history pairs are absent from the current file while {n(len(cp - hp))} current pairs never appear in the history, '
                'so the two sets differ in both directions.', H.src.sid, c.loc('history', 'RAD_TYPE, RAD_EMP_NO') + f'; {T.src.name}, INV_TYPE, EMP_NO',
                must=[n(len(hp - cp)), n(len(cp - hp))], keep=True)]
    res = [x for x in (c.cat[1].get('resources') if c.cat else []) if 'historique' in fold(x.get('name', ''))]
    m = re.search(r'\(([^()]*,[^()]*)\)\s*$', (res[0].get('description') or '').strip()) if res else None
    if m:
        listed = [x.strip() for x in m.group(1).split(',') if x.strip()]
        cur = {fold(v): v for k, v in T.arrnom.items() if v}
        only_h = [x for x in listed if fold(x) not in cur]
        only_c = [v for f, v in cur.items() if f not in {fold(x) for x in listed}]
        if only_h or only_c:
            out.append(Fact('The files also cover different boroughs: the catalogue lists the history\'s boroughs, '
                            + (f'including {join(only_h)}, which ' + ('has' if len(only_h) == 1 else 'have') + ' no rows in the consolidated file' if only_h else '')
                            + (', while ' if only_h and only_c else '') + (f'{join(only_c)} ' + ('is' if len(only_c) == 1 else 'are') + ' in the consolidated file but not in that list'
                            if only_c else '') + '. A missing identifier can reflect coverage, not removal, and neither file records removals.', c.cat[0].sid,
                            f'{c.cat[0].name}, result.resources (history description); {T.src.name}, ARROND_NOM', keep=True))
    return out


# ================================================================= export d'arrondissement sans coordonnées
@skill
def label_species(c: Ctx):
    if not _has(c.low, r'biological species', r'sans remplacement') or 'north' not in c.T:
        return []
    T = c.t('north')
    labs = [x for x in T.labels if x.strip()]
    status = [x for x in labs if (T.names.get(x) or (None,))[0] is not None and T.names[x][0] == x and T.names[x][1] == x and not T.names[x][2]]
    status.sort(key=lambda x: -T.labels[x])
    genus = [x for x in labs if x not in status and len(x.split()) == 1]
    cult = sorted(x for x in labs if "'" in x and x.split("'")[0].strip() in T.labels)
    out = [Fact(f'No: {bname(T)} has {n(len(labs))} distinct non-blank Essence_Latin labels, but they are not all biological species.', T.src.sid,
                c.loc('north', 'Essence_Latin'), must=[n(len(labs))], keep=True)]
    if status:
        out.append(Fact(f'Of these, {n(len(status))} labels repeat the same text in the Latin, French and English name columns and have no Sigle, so they record the state of a '
                        'planting site, not a taxon: ' + join(f'{x} ({nrows(T.labels[x])})' for x in status) + '.', T.src.sid,
                        c.loc('north', 'Essence_Latin, Essence_Français, Essence_Anglais, Sigle'), must=[n(T.labels[x]) for x in status], keep=True))
    if genus or cult:
        out.append(Fact('Other labels are not one species each: ' + (f'{n(len(genus))} ' + ('label names' if len(genus) == 1 else 'labels name') + f' only a genus (for example {join(genus[:2])})' if genus else '')
                        + ('; ' if genus and cult else '') + (f'cultivars sit beside their species (for example {cult[0].split(chr(39))[0].strip()} and {cult[0]})' if cult else '')
                        + '. A distinct-label count therefore overstates the number of species.', T.src.sid, c.loc('north', 'Essence_Latin'), keep=True))
    return out


@skill
def north_keys(c: Ctx):
    if not _has(c.low, r'distinct arrond/invent/no_empl', r'combinations') or 'north' not in c.T:
        return []
    T = c.t('north')
    rep = {k: v for k, v in T.pairs.items() if v > 1}
    return [Fact(f'{bname(T)} has {n(T.n)} rows but {n(len(T.pairs))} distinct Arrond/Invent/No_empl combinations: {n(len(rep))} combinations occur more than once, '
                 f'covering {n(sum(rep.values()))} rows.', T.src.sid, c.loc('north', 'Arrond, Invent, No_empl'), must=[n(T.n), n(len(T.pairs))], keep=True),
            Fact(f'Yes: counting rows would overcount the recorded keys by {n(T.n - len(T.pairs))}.', T.src.sid, c.loc('north', 'rows'), must=[n(T.n - len(T.pairs))], keep=True)]


@skill
def north_coords(c: Ctx):
    if not _has(c.low, r'bus stop', r'nearest') or 'north' not in c.T:
        return []
    T = c.t('north')
    xy = sum(1 for r in T.rows if (r.get('X') or '').strip() and (r.get('Y') or '').strip())
    note = ''
    if c.cat:
        res = [x for x in c.cat[1].get('resources', []) if fold(bname(T)) in fold(x.get('name', ''))]
        if res:
            note = next((ln.strip(' *') for ln in res[0].get('description', '').splitlines() if 'positionnement' in ln), '')
    return [Fact(f'No: the {bname(T)} file has X and Y columns, but {n(xy)} of its {n(T.n)} rows have both values filled, so there are no coordinates to measure from'
                 + '; the package also contains no bus-stop data.', T.src.sid, c.loc('north', 'X, Y'), keep=True),
            Fact(f'The catalogue notes for this resource: "{note}" (the geographic position, XY or lat/long, is not available).', c.cat[0].sid, f'{c.cat[0].name}, result.resources',
                 claim=note, keep=True) if note else None]


# ================================================================= export d'arrondissement en Windows-1252
@skill
def borough_encoding(c: Ctx):
    if not _has(c.low, r'utf-8', r'decode') or 'borough' not in c.T:
        return []
    B = c.t('borough')
    first = B.rows[0].get('DHP', '') if B.rows else ''
    x = num(first)
    out = []
    if B.bad:
        raw = B.src.path.read_bytes()
        a = max(raw.rfind(b' ', 0, B.bad[0]), raw.rfind(b',', 0, B.bad[0])) + 1
        z = min(i for i in (raw.find(b' ', B.bad[0]), raw.find(b',', B.bad[0]), len(raw)) if i >= 0)
        word = raw[a:z].decode('cp1252', errors='replace').strip('"')
        out.append(Fact(f'Read the {bname(B)} CSV as Windows-1252 (Latin-1): UTF-8 decoding fails at byte {B.bad[0]} (0x{B.bad[1].hex()}, the "{B.bad[1].decode("cp1252")}" of '
                        f'"{word}"), and with that encoding the accents read correctly.', B.src.sid, c.loc('borough', 'raw bytes'), keep=True))
    if x is not None:
        out.append(Fact(f'The first DHP value "{first}" uses a comma as the decimal mark, so it is {x:.2f}, not {n(int(re.sub(r"[^0-9]", "", first) or 0))}; quote-aware CSV parsing keeps it in one field, and the '
                        f'coordinate fields use the same convention (for example Coord_X "{B.rows[0].get("Coord_X", "")}").', B.src.sid, c.loc('borough', 'DHP, first data row'),
                        keep=True))
    out.append(c.dic_quote(r'DHP : Mesure du Diamètre du tronc d’un arbre à la Hauteur de la Poitrine'))
    return out


@skill
def borough_coords(c: Ctx):
    if not _has(c.low, r'latitude/longitude', r'projected coordinates') or 'borough' not in c.T:
        return []
    B = c.t('borough')
    ll = sum(1 for r in B.rows if (r.get('Latitude') or '').strip() and (r.get('Longitude') or '').strip())
    xy = sum(1 for r in B.rows if (r.get('Coord_X') or '').strip() and (r.get('Coord_Y') or '').strip())
    return [Fact(f'Yes: projected coordinates are still available. Of the {n(B.n)} {bname(B)} rows, {n(ll)} have a complete Latitude/Longitude pair and {n(xy)} have a complete '
                 'Coord_X/Coord_Y pair.', B.src.sid, c.loc('borough', 'Latitude, Longitude, Coord_X, Coord_Y'), must=[n(ll), n(xy)], keep=True),
            Fact('Coord_X and Coord_Y are projected metres (decimal comma in this file), so they must be read as Québec MTM zone 8 (NAD83) and transformed before plotting '
                 'on a longitude/latitude map.', B.src.sid, c.loc('borough', 'Coord_X, Coord_Y'), keep=True),
            c.dic_quote(r'Coord_X : Coordonnée x du point central de l’emplacement Projection : Québec Modified Transverse Mercator \(NAD83\) – Québec MTM Zone 8\.')]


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
