"""CIVIC-EVIDENCE V3 — socle commun (bibliothèque standard seule).

Chaîne par question : sources vérifiées -> outils de famille (calculs paramétrés par le
texte de la question) -> faits en anglais avec preuve -> rédaction par le modèle ->
contrôle nombre par nombre -> bloc officiel. Aucun identifiant de question, aucune
réponse et aucune valeur attendue ne figurent dans ce code : tout nombre rendu est
calculé à l'exécution à partir des fichiers sources.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
          'September', 'October', 'November', 'December']
MONTH_RE = '|'.join(MONTHS)
NAMED_DAYS = {'christmas day': (12, 25), 'new year\'s day': (1, 1), 'christmas eve': (12, 24),
              'boxing day': (12, 26), 'new year\'s eve': (12, 31)}


# ---------------------------------------------------------------- données
@dataclass
class Source:
    sid: str
    name: str          # nom d'origine (ex. hour.csv)
    path: Path
    ext: str


@dataclass
class Question:
    qid: str
    case: str
    domain: str
    text: str
    context: str
    sources: list


@dataclass
class Fact:
    text: str                      # phrase anglaise complète, utilisable telle quelle
    sid: str                       # identifiant de source
    locator: str                   # emplacement vérifiable
    claim: str = ''                # affirmation soutenue (défaut : text)
    must: list = field(default_factory=list)   # nombres que la réponse doit reprendre
    kind: str = 'data'             # data | schema | doc (guide cité par un outil) | note (extrait retrouvé, hors preuves)
    keep: bool = False             # conclusion calculée : le modèle doit la recopier mot pour mot


def load_manifest(data: Path):
    with (data / 'SourceManifest.csv').open(encoding='utf-8-sig', newline='') as f:
        return {r['Source_ID']: r for r in csv.DictReader(f)}


def load_questions(data: Path, name='Test.csv'):
    man = load_manifest(data)
    out = []
    with (data / name).open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            srcs = []
            for sid in json.loads(r['Source_IDs']):
                m = man[sid]
                p = data / m['File']
                srcs.append(Source(sid, m['Original_File'], p, p.suffix.lower()))
            out.append(Question(r['ID'], r.get('Case_ID', ''), r['Domain'], r['Question'], r.get('Context', ''), srcs))
    return out, man


_VERIFIED: dict = {}


def verify_source(src: Source, man) -> bool:
    """Taille et SHA-256 conformes au manifeste (résultat gardé en mémoire : une lecture par fichier et par exécution)."""
    key = str(src.path)
    if key not in _VERIFIED:
        m = man[src.sid]
        if not src.path.is_file() or src.path.stat().st_size != int(m['Bytes']):
            _VERIFIED[key] = False
        else:
            h = hashlib.sha256()
            with src.path.open('rb') as f:
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
            _VERIFIED[key] = h.hexdigest().lower() == m['SHA256'].lower()
    return _VERIFIED[key]


_CSV_CACHE: dict = {}


def read_csv(path: Path):
    """(colonnes, lignes) ; lignes = dictionnaires de chaînes, valeurs telles que publiées."""
    key = str(path)
    if key not in _CSV_CACHE:
        with path.open(encoding='utf-8-sig', newline='') as f:
            rd = csv.DictReader(f)
            rows = list(rd)
            _CSV_CACHE[key] = (list(rd.fieldnames or []), rows)
    return _CSV_CACHE[key]


_HEAD_CACHE: dict = {}


def csv_header(path: Path) -> list:
    """Noms de colonnes seuls : la table n'est pas chargée (certaines sources dépassent 100 Mo)."""
    key = str(path)
    if key not in _HEAD_CACHE:
        try:
            with path.open(encoding='utf-8-sig', errors='replace', newline='') as f:
                _HEAD_CACHE[key] = next(csv.reader(f), [])
        except OSError:
            _HEAD_CACHE[key] = []
    return _HEAD_CACHE[key]



_XLSX_CACHE: dict = {}
_XNS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def read_xlsx(path: Path) -> dict:
    """Classeur .xlsx lu avec la bibliothèque standard : {feuille: {'dim', 'cells', 'styled'}}.

    cells  : {référence: texte natif de la cellule} pour les cellules qui portent une valeur ;
    styled : références des cellules présentes dans le fichier sans valeur (mise en forme seule).
    """
    import zipfile
    from xml.etree import ElementTree as ET
    key = str(path)
    if key in _XLSX_CACHE:
        return _XLSX_CACHE[key]
    out = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if 'xl/sharedStrings.xml' in names:
            for si in ET.fromstring(z.read('xl/sharedStrings.xml')):
                shared.append(''.join(t.text or '' for t in si.iter(_XNS + 't')))
        wb = ET.fromstring(z.read('xl/workbook.xml'))
        rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
        target = {r.get('Id'): r.get('Target') for r in rels}
        rid = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
        for sh in wb.find(_XNS + 'sheets'):
            t = target[sh.get(rid)].lstrip('/')
            root = ET.fromstring(z.read(t if t.startswith('xl/') else 'xl/' + t))
            cells, styled = {}, set()
            for c in root.iter(_XNS + 'c'):
                v = c.find(_XNS + 'v')
                if v is None or v.text is None:
                    inline = c.find(_XNS + 'is')
                    if inline is not None:
                        cells[c.get('r')] = ''.join(t.text or '' for t in inline.iter(_XNS + 't'))
                    else:
                        styled.add(c.get('r'))
                elif c.get('t') == 's':
                    cells[c.get('r')] = shared[int(v.text)]
                else:
                    cells[c.get('r')] = v.text
            dim = root.find(_XNS + 'dimension')
            out[sh.get('name')] = {'dim': dim.get('ref') if dim is not None else '', 'cells': cells, 'styled': styled}
    _XLSX_CACHE[key] = out
    return out


def read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8-sig', errors='replace')


# ---------------------------------------------------------------- nombres et dates
def rnd(x, places=2) -> str:
    """Arrondi commercial à la fin du calcul, rendu sans séparateur de milliers."""
    q = Decimal(1).scaleb(-places)
    return str(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))


def money(x, places=2) -> str:
    return rnd(x, places)


def thousands(n) -> str:
    return f'{int(n):,}'


def group_thousands(text: str) -> str:
    """Séparateurs de milliers dans une phrase rédigée : 1243103 -> 1,243,103 ; 4584.82 -> 4,584.82.

    Laissés tels quels : années (4 chiffres entre 1900 et 2100), dates ISO, valeurs après « = »,
    identifiants de ligne (« instant 17379 ») et tout ce qui est entre guillemets.
    """
    def one(m):
        digits, dec = m.group(1), m.group(2) or ''
        before = m.string[max(0, m.start() - 9):m.start()]
        if (len(digits) == 4 and not dec and 1900 <= int(digits) <= 2100) or before.endswith(('instant ', 'row ', 'line ')):
            return m.group(0)
        return f'{int(digits):,}' + dec
    parts = re.split(r'("[^"]*")', text)
    return ''.join(p if p.startswith('"') else re.sub(r'(?<![\w.,=-])(\d{4,})(\.\d+)?(?![\w-]|,\d)', one, p) for p in parts)


def nice_date(iso: str) -> str:
    y, m, d = iso.split('-')
    return f'{int(d)} {MONTHS[int(m) - 1]} {y}'


def parse_dates(text: str) -> list:
    """Dates citées dans la question, au format ISO, dans l'ordre de citation."""
    found = []
    for m in re.finditer(r'\b(\d{4})-(\d{2})-(\d{2})\b', text):
        found.append((m.start(), f'{m.group(1)}-{m.group(2)}-{m.group(3)}'))
    for m in re.finditer(rf'\b(\d{{1,2}})(?:\s*(?:[–-]|to|and)\s*(\d{{1,2}}))?\s+({MONTH_RE})\s+(\d{{4}})\b', text):
        mo = MONTHS.index(m.group(3)) + 1
        days = [int(m.group(1))]
        if m.group(2):
            a, b = int(m.group(1)), int(m.group(2))
            days = list(range(a, b + 1)) if re.search(r'[–-]|to', m.group(0)) else [a, b]
        for d in days:
            found.append((m.start() + d / 100, f'{m.group(4)}-{mo:02d}-{d:02d}'))
    for m in re.finditer(rf'\b({MONTH_RE})\s+(\d{{1,2}}),?\s+(\d{{4}})\b', text):
        found.append((m.start(), f'{m.group(3)}-{MONTHS.index(m.group(1)) + 1:02d}-{int(m.group(2)):02d}'))
    low = text.lower()
    for name, (mo, d) in NAMED_DAYS.items():
        for m in re.finditer(re.escape(name) + r'\s+(\d{4})', low):
            found.append((m.start(), f'{m.group(1)}-{mo:02d}-{d:02d}'))
    out = []
    for _, iso in sorted(found):
        if iso not in out:
            out.append(iso)
    return out


def parse_years(text: str) -> list:
    out = []
    for y in re.findall(r'\b((?:19|20)\d{2})\b', text):
        if y not in out:
            out.append(y)
    return out


NUM_RE = re.compile(r'(?<![\w.])-?\d[\d,]*(?:\.\d+)?')


def numbers_in(text: str) -> list:
    """Nombres écrits en chiffres, normalisés (sans séparateur de milliers ni zéros de fin)."""
    out = []
    for tok in NUM_RE.findall(text):
        tok = tok.rstrip(',')
        tok = re.sub(r',(?=\d{3}(?:\D|$))', '', tok)
        if ',' in tok:
            out.extend(norm_num(t) for t in tok.split(',') if t)
        else:
            out.append(norm_num(tok))
    return out


def norm_num(tok: str) -> str:
    tok = tok.strip().lstrip('+')
    if '.' in tok:
        tok = tok.rstrip('0').rstrip('.')
    neg = tok.startswith('-')
    tok = tok.lstrip('-').lstrip('0') or '0'
    if tok.startswith('.'):
        tok = '0' + tok
    return ('-' if neg else '') + tok


# ---------------------------------------------------------------- documents guides
STOP = set('a an the of in on at to for from and or is are was were be been do does did can could should would will '
           'with without by as it its this that these those we i you our my me us what which how many much when where why '
           'not no yes there their them than then so if into also only both each any all per please give tell say says '
           'have has had using use used need want like just rather'.split())


def tokens(text: str) -> list:
    return [t for t in re.findall(r'[a-z][a-z0-9_]+', text.lower()) if t not in STOP and len(t) > 2]


def doc_units(src: Source) -> list:
    """Unités citables d'un document guide : (emplacement, texte)."""
    units = []
    if src.ext == '.json':
        def walk(node, path):
            if isinstance(node, dict):
                if 'name' in node and 'description' in node and isinstance(node['name'], str):
                    units.append((f'{path}[name={node["name"]}]', ' ; '.join(
                        f'{k}: {v}' for k, v in node.items() if isinstance(v, (str, int, float)) and str(v).strip())))
                    return
                for k, v in node.items():
                    walk(v, f'{path}.{k}' if path else k)
            elif isinstance(node, list):
                if all(isinstance(v, (str, int, float)) for v in node):
                    if node:
                        units.append((path, ', '.join(map(str, node))))
                else:
                    for i, v in enumerate(node):
                        walk(v, f'{path}[{i}]')
            elif node is not None and str(node).strip():
                for part in re.split(r'[\r\n]+', str(node)):
                    if part.strip():
                        units.append((path, part.strip()))
        try:
            walk(json.loads(read_text(src.path)), '')
        except json.JSONDecodeError:
            pass
    else:
        for i, line in enumerate(read_text(src.path).splitlines(), 1):
            if line.strip() and not set(line.strip()) <= set('=-#*_ '):
                units.append((f'line {i}', line.strip()))
    return units


def retrieve_notes(q: Question, guides: list, extra_terms=(), k=2, max_chars=260) -> list:
    """Extraits des guides les plus proches de la question (recouvrement de mots, sans modèle)."""
    want = set(tokens(q.text)) | {t.lower() for t in extra_terms}
    scored = []
    for src in guides:
        for loc, text in doc_units(src):
            got = set(tokens(text))
            hit = want & got
            if len(hit) < 2 or len(text) > 260:
                continue
            score = len(hit) + 2 * len({t.lower() for t in extra_terms} & got) - 0.002 * len(text)
            scored.append((score, src, loc, text))
    scored.sort(key=lambda s: -s[0])
    out, seen = [], set()
    for score, src, loc, text in scored:
        short = text if len(text) <= max_chars else text[:max_chars].rsplit(' ', 1)[0] + ' …'
        if short in seen:
            continue
        seen.add(short)
        out.append(Fact(f'{src.name} ({loc}) states: "{short}"', src.sid, f'{src.name}, {loc}', short, kind='doc'))
        if len(out) >= k:
            break
    return out


# ---------------------------------------------------------------- rédaction
SYSTEM = (
    'You edit a DRAFT answer written for a city official. The DRAFT is already correct and complete. '
    'Rewrite it as one short paragraph of fluent natural English, keeping the same order. '
    'Copy every number exactly as written. '
    'Lines marked [KEEP] are conclusions: copy them word for word, without the mark. '
    'Do not add any fact, reason, guess or opinion that is not in the DRAFT. Do not add the words Yes or No. '
    'Do not mention the draft or these instructions.')


def body_facts(facts: list) -> list:
    return [f for f in facts if f.kind not in ('doc', 'note')]


def build_prompt(q: Question, facts: list) -> str:
    lines = ['QUESTION: ' + q.text, '', 'DRAFT:']
    lines += [('[KEEP] ' if f.keep else '') + f.text for f in body_facts(facts)]
    lines += ['', 'Write the rewritten answer now.']
    return '\n'.join(lines)


def ollama_chat(host, model, system, user, num_predict=320, num_ctx=4096, timeout=900):
    req = {'model': model, 'stream': False, 'think': False,
           'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
           'options': {'temperature': 0, 'seed': 42, 'num_predict': num_predict, 'num_ctx': num_ctx}}
    r = urllib.request.Request(host.rstrip('/') + '/api/chat', data=json.dumps(req).encode('utf-8'),
                               headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        out = json.loads(resp.read().decode('utf-8'))
    msg = out.get('message') or {}
    return {'text': (msg.get('content') or '').strip(), 'thinking': msg.get('thinking') or '',
            'eval_count': int(out.get('eval_count') or 0), 'prompt_eval_count': int(out.get('prompt_eval_count') or 0),
            'done_reason': out.get('done_reason')}


ALWAYS_OK = {'0', '1', '2', '24', '100'}
GLUE = set('however therefore thus while whereas because since although though which whose these those there their '
           'also both each every between during within across under over about into from with without that this than then '
           'when where what been being were have having does doing would could should must might will shall they them '
           'gives given giving shows showed shown showing means meaning meant contains contained containing remains '
           'compared comparing respectively overall instead still only just even same other another such very more most '
           'less least much many some none first second last next after before above below here only based using used '
           'corresponds corresponding represents representing indicates indicating results resulting resulted leaves leaving '
           'total totals value values figure figures number numbers data file files supplied recorded record records'.split())


def _norm_text(s: str) -> str:
    return re.sub(r'[^a-z0-9%.=+-]+', ' ', s.lower()).strip(' .')


def _stems(text: str) -> set:
    out = set()
    for t in re.findall(r'[a-z][a-z_]{3,}', text.lower()):
        out.add(t)
        out.add(re.sub(r'(ing|ed|es|s|ly)$', '', t))
    return out


def novelty(answer: str, q: Question, facts: list) -> float:
    """Part des mots pleins de la réponse qui ne viennent ni du brouillon ni de la question."""
    known = _stems(' '.join(f.text for f in body_facts(facts)) + ' ' + q.text) | GLUE | _stems(' '.join(GLUE))
    words = [t for t in re.findall(r'[a-z][a-z_]{3,}', answer.lower())]
    if not words:
        return 1.0
    new = [t for t in words if t not in known and re.sub(r'(ing|ed|es|s|ly)$', '', t) not in known]
    return round(len(new) / len(words), 3)


MAX_NOVELTY = 0.20     # réglé sur 23 réponses réelles de qwen3:1.7b (itération 1) : à revoir à chaque famille


def added_sentence(answer: str, q: Question, facts: list) -> str:
    """Première phrase faite surtout de mots absents du brouillon (raison ou fait inventé), sinon ''."""
    known = _stems(' '.join(f.text for f in body_facts(facts)) + ' ' + q.text) | GLUE | _stems(' '.join(GLUE))
    for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z"])', answer):
        words = re.findall(r'[a-z][a-z_]{3,}', sent.lower())
        new = [t for t in words if t not in known and re.sub(r'(ing|ed|es|s|ly)$', '', t) not in known]
        if len(new) >= 4 and len(new) / max(1, len(words)) > 0.35:
            return sent
    return ''


def sentences(text: str) -> list:
    """Phrases d'une réponse (coupure après . ! ? suivie d'une majuscule ou d'un guillemet)."""
    return [x for x in re.split(r'(?<=[.!?])\s+(?=[A-Z"])', text.strip()) if x]


def check_answer(answer: str, q: Question, facts: list) -> dict:
    """Contrôles d'une réponse rédigée par le modèle.

    nombres  : aucun nombre étranger au brouillon ou à la question, tous les nombres exigés présents ;
    keep     : chaque conclusion calculée recopiée mot pour mot ;
    oui/non  : pas plus de « yes » ni de « no » que dans le brouillon ;
    ajouts   : part de mots nouveaux plafonnée ; longueur bornée des deux côtés par rapport au brouillon ;
    forme    : aucune phrase répétée ; la première phrase du brouillon reste en tête de la réponse.
    """
    body = body_facts(facts)
    draft = ' '.join(f.text for f in body)
    allowed = set(ALWAYS_OK)
    for f in body:
        allowed.update(numbers_in(f.text))
    allowed.update(numbers_in(q.text))
    got = numbers_in(answer)
    foreign = sorted({n for n in got if n not in allowed and n.lstrip('-') not in allowed})
    need = []
    for f in body:
        for m in f.must:
            for n in (numbers_in(m) if isinstance(m, str) and ':' in m else [norm_num(str(m).replace(',', ''))]):
                if n not in need:
                    need.append(n)
    missing = [n for n in need if n not in got]
    na = _norm_text(answer)
    lost = [f.text for f in body if f.keep and _norm_text(f.text) not in na]
    count = lambda w, s: len(re.findall(rf'\b{w}\b', s.lower()))
    polarity = count('yes', answer) <= count('yes', draft) and count('no', answer) <= count('no', draft) \
        and count('not', answer) + count('cannot', answer) >= count('not', draft) + count('cannot', draft)
    nov = novelty(answer, q, facts)
    added = added_sentence(answer, q, facts)
    clean = bool(answer.strip()) and not re.search(r'</?think>|\[KEEP\]|^\s*[-*#]', answer, re.M)
    size = 0.6 * len(draft) - 40 <= len(answer) <= 1.15 * len(draft) + 40
    # pas de phrase répétée (sauf si le brouillon la répète) ; la première phrase du brouillon reste en tête
    sents = [_norm_text(x) for x in sentences(answer) if len(_norm_text(x)) > 12]
    base = [_norm_text(x) for x in sentences(draft)]
    repeated = next((x for x in sents if sents.count(x) > max(1, base.count(x))), '')
    first = _norm_text(sentences(draft)[0]) if draft.strip() else ''
    lead = na.startswith(first)
    ok = (clean and size and polarity and not foreign and not missing and not lost and nov <= MAX_NOVELTY and not added
          and not repeated and lead)
    return {'ok': ok, 'foreign': foreign, 'missing': missing, 'lost_keep': len(lost), 'polarity': polarity,
            'novelty': nov, 'added': added, 'clean': clean, 'size': size, 'repeated': repeated, 'lead': lead}


def draft_answer(facts: list) -> str:
    """Réponse sans modèle : les faits et conclusions calculés, tels quels."""
    return ' '.join(f.text for f in body_facts(facts))


def tidy(answer: str) -> str:
    answer = re.sub(r'<think>.*?</think>', '', answer, flags=re.S)
    answer = re.sub(r'\[\s*KEEP\s*\]\s*', '', answer)      # marque de consigne recopiée par le modèle : retirée, pas sanctionnée
    return ' '.join(answer.replace('#', '').split())


# ---------------------------------------------------------------- soumission
def render_block(qid: str, answer: str, facts: list, max_evidence=6) -> str:
    lines = [f'## {qid}', '', tidy(answer), '', '### Evidence']
    seen = set()
    for f in facts:
        if f.kind == 'note':
            continue
        claim = ' '.join((f.claim or f.text).replace('|', '/').split())
        key = (f.sid, f.locator)
        if key in seen:
            continue
        seen.add(key)
        if len(claim) > 300:
            claim = claim[:300].rsplit(' ', 1)[0] + ' ...'
        lines.append(f'- {f.sid} | {f.locator.replace("|", "/")} | {claim}')
        if len(seen) >= max_evidence:
            break
    return '\n'.join(lines) + '\n'


SIZE_BUDGET = 260_000      # octets ; marge de 2 Kio sous 256 Kio (262 144 octets), garde appliquée à chaque fichier écrit


def _cut(text: str, cap) -> str:
    if not cap or len(text) <= cap:
        return text
    return text[:cap].rsplit(' ', 1)[0].rstrip(',;:') + ' ...'


_FILE_PREFIX = re.compile(r'^[\w.\-]+\.(?:csv|txt|json|geojson|xml|zip|sqlite|xlsx|ods|md|gml|gpkg|pdf|html|xsd|tiff?|ifc)\b\s*[,:]?\s*', re.I)


def _drop_file(loc: str) -> str:
    """Retire le nom de fichier en tête d'un emplacement : l'identifiant de source le donne déjà."""
    parts = []
    for part in loc.split('; '):
        rest = _FILE_PREFIX.sub('', part, count=1)
        parts.append(rest if rest.strip() else part)
    return '; '.join(parts)


_NUM = re.compile(r'(?<![\w:/=.\-])(?:\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}(?::\d{2})?|[-+−]?\d[\d,]*(?:\.\d+)?%?)(?![\w:/])')


def numeric_claim(claim: str, cap: int) -> str:
    """Les valeurs de l'affirmation, dans l'ordre, séparées par « ; », jusqu'à cap caractères (itération 25). Les chiffres
    collés à un identifiant (BON_LI2, page=13, vic:rail) et les entiers d'un seul chiffre sont laissés de côté."""
    vals = []
    for m in _NUM.finditer(claim):
        t = m.group(0).rstrip(',')
        bare = t.lstrip('+-−').rstrip('%').replace(',', '')
        if re.fullmatch(r'\d', bare) and not t.endswith('%'):
            continue
        if t not in vals:
            vals.append(t)
    out = ''
    for t in vals:
        cand = f'{out}; {t}' if out else t
        if len(cand) > cap:
            break
        out = cand
    return out


def shorten_evidence(block: str, cap: int, loc_cap: int = None, max_lines: int = None, drop_file: bool = False, dedupe: bool = False,
                     per_source: bool = False, numeric: int = 0) -> str:
    """Raccourcit les lignes de preuve « - SRC | emplacement | affirmation » : nom de fichier retiré de l'emplacement
    (drop_file), affirmation à cap caractères, emplacement à loc_cap caractères, et au plus max_lines lignes (les premières,
    qui portent les faits calculés). Avec dedupe, une ligne dont la source et l'emplacement raccourcis répètent ceux d'une ligne
    précédente du même bloc est retirée : l'affirmation, coupée à quelques caractères, n'y ajoutait rien (itération 18).
    Avec per_source, une seule ligne par source : la suivante n'est gardée que si elle cite un autre fichier (itération 20).
    Avec numeric (nombre de caractères), l'affirmation devient la liste de ses valeurs ; sans valeur, ses premiers mots (itération 25)."""
    out, kept, seen, sids = [], 0, set(), set()
    for line in block.split('\n'):
        if line.startswith('- ') and line.count(' | ') >= 2:
            if max_lines and kept >= max_lines:
                continue
            sid, loc, claim = line[2:].split(' | ', 2)
            if drop_file:
                loc = _drop_file(loc)
            if cap and len(claim) > cap:
                claim = re.sub(r'^(?:(?:No|Yes)[:.,]\s+|The (?:reading|source) guide states: |The \w+ metadata says: )', '', claim)
            if dedupe and (sid, _cut(loc, loc_cap)) in seen:
                continue
            if per_source and sid in sids:
                continue
            seen.add((sid, _cut(loc, loc_cap)))
            sids.add(sid)
            short = numeric_claim(claim, numeric) if numeric else ''
            line = f'- {sid} | {_cut(loc, loc_cap)} | {short or _cut(claim, cap)}'
            kept += 1
        out.append(line)
    return '\n'.join(out)


# paliers du garde-fou de taille, du plus doux au plus fort : (affirmation, emplacement, lignes, nom de fichier retiré)
SHRINK_STEPS = [(200, None, None, False), (150, None, None, False), (110, None, None, True), (110, 90, None, True), (100, 80, 5, True),
                (90, 70, 4, True), (80, 60, 4, True), (70, 55, 3, True), (60, 50, 3, True), (50, 40, 3, True), (45, 35, 3, True),
                (40, 30, 3, True), (35, 30, 3, True),
                # au-delà, les preuves des blocs restés à la baseline sont raccourcies elles aussi (cinquième élément) avant de retirer une ligne ;
                # l'affirmation tronquée (début de phrase) cède avant l'emplacement, qui dit où vérifier (itérations 14 et 15)
                (35, 30, 3, True, True), (30, 30, 3, True, True), (25, 30, 3, True, True), (20, 30, 3, True, True),
                # itération 18 : une fois l'affirmation réduite à 20 caractères ou moins, les lignes qui répètent source et emplacement
                # sont retirées (sixième élément) ; on ne raccourcit plus rien avant d'avoir retiré ces doublons
                (20, 30, 3, True, True, True),
                # itération 25 : au-delà, l'affirmation devient la liste de ses valeurs (huitième élément, en caractères) ; une ligne sans
                # valeur garde ses premiers mots. Une affirmation de quelques caractères (« The ... ») ne prouvait plus rien.
                (14, 30, 3, True, True, True, True, 40), (12, 25, 3, True, True, True, True, 32), (12, 22, 2, True, True, True, True, 30),
                (10, 20, 2, True, True, True, True, 26), (10, 18, 2, True, True, True, True, 24), (8, 16, 2, True, True, True, True, 22),
                (8, 15, 2, True, True, True, True, 20), (6, 14, 2, True, True, True, True, 16), (4, 12, 2, True, True, True, True, 14),
                (12, 20, 1, True, True, True)]


def split_submission(text: str):
    """(en-tête, {id: bloc}) d'un fichier de soumission officiel."""
    parts = re.split(r'(?m)^## +', text)
    head, blocks, order = parts[0], {}, []
    for p in parts[1:]:
        qid = p.split('\n', 1)[0].strip()
        blocks[qid] = '## ' + p.rstrip('\n') + '\n'
        order.append(qid)
    return head, blocks, order
