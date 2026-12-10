"""Famille « planches de cartes d'assurance incendie numérisées » (itération 25).

Reconnue à la STRUCTURE : au moins une image JPEG de planche et une note d'analyse (.md / .txt) qui présente les sources
comme des « fire-insurance map sheets ». Les images ne sont pas lues (ni OCR ni modèle de vision) : la famille ne couvre que
les questions auxquelles les textes fournis répondent seuls :
- date de l'édition (mois et année lus dans la note de provenance « Original work: … » ou dans la note d'analyse), à opposer
  à une ligne de copyright citée par la question ;
- usage actuel (itinéraire, accès) d'un espace de la carte : la note d'analyse dit qu'un symbole cartographié n'est ni un état
  actuel ni un accès légal ;
- mesure à l'échelle sur une image redimensionnée : la note d'analyse limite l'exercice à la carte imprimée d'origine ;
- couleur prise pour de la végétation : la note d'analyse dit qu'un symbole n'est pas une mesure de végétation.
Les valeurs lues sur l'image (échelle imprimée, légende des couleurs) ne sont pas inventées : la réponse dit qu'elles se lisent
sur la planche.
"""
from __future__ import annotations

import re

from core import Fact, read_text

NAME = 'sanborn'
MONTHS = 'January|February|March|April|May|June|July|August|September|October|November|December'


def spaced(t: str) -> str:
    """Rétablit les espaces manquants des notes (« July1886fire-insurance », « Arizona,July1886 »)."""
    t = re.sub(r'(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])', ' ', t)
    t = re.sub(r'(?<=[,;:])(?=[^\s/\d])', ' ', t)
    t = re.sub(r'(?<=[a-z][.])(?=[A-Z])', ' ', t)
    return ' '.join(t.split())


def sentences(t: str):
    return [x.strip() for x in re.split(r'(?<=[.])\s+(?=[A-Z])', t) if x.strip()]


class Ctx:
    def __init__(self, q):
        self.q = q
        self.low = ' '.join(q.text.lower().replace('’', "'").replace('“', '"').replace('”', '"').split())
        self.images, self.analysis, self.prov = [], None, None
        for s in q.sources:
            if s.ext in ('.jpg', '.jpeg'):
                self.images.append(s)
            elif s.ext in ('.md', '.txt') and s.path.stat().st_size < 50_000:
                t = spaced(read_text(s.path))
                if re.search(r'fire-insurance map', t, re.I):
                    self.analysis = (s, t)
                elif re.search(r'Original work:', t):
                    self.prov = (s, t)

    @property
    def ok(self):
        return bool(self.images and self.analysis)

    def sent(self, pat, which=None):
        src = which or self.analysis
        if not src:
            return ''
        return next((x for x in sentences(src[1]) if re.search(pat, x, re.I)), '')


def _has(t, *pats):
    return any(re.search(p, t) for p in pats)


SKILLS = []


def skill(fn):
    SKILLS.append(fn)
    return fn


@skill
def edition_date(c: Ctx):
    if not (_has(c.low, r'copyright', r'date of the') and _has(c.low, r'month') and _has(c.low, r'\byear\b')):
        return []
    out = []
    src = c.prov or c.analysis
    m = re.search(rf'Original work: ([^.]*?\b({MONTHS}) (\d{{4}}))', src[1]) if c.prov else None
    if m:
        out.append(Fact(f'Use {m.group(2)} {m.group(3)}: the source guide gives the original work as {m.group(1)}.', src[0].sid, 'Original work',
                        must=[m.group(3)], keep=True))
        month, year = m.group(2), m.group(3)
    else:
        m = re.search(rf'\b({MONTHS}) (\d{{4}})', c.analysis[1])
        if not m:
            return []
        month, year = m.group(1), m.group(2)
        out.append(Fact(f'Use {month} {year}: the analysis note dates these sheets to {month} {year}.', c.analysis[0].sid, 'first sentence',
                        must=[year], keep=True))
    cy = re.search(r'copyright[^.?]*?\b(1[5-9]\d\d|20\d\d)\b', c.low)
    if cy and cy.group(1) != year:
        out.append(Fact(f'The {cy.group(1)} copyright line is not the date of this edition; the analysis note also calls the sheets {month} {year} '
                        'fire-insurance maps.', c.analysis[0].sid, 'first sentence', must=[cy.group(1), year], keep=True))
    return out


@skill
def present_use(c: Ctx):
    if not (_has(c.low, r'present-day', r'\bcurrent', r'\btoday') and _has(c.low, r'route', r'shortcut', r'access', r'walk', r'path')):
        return []
    s = c.sent(r'not current condition')
    m = re.search(rf'\b({MONTHS}) (\d{{4}})', c.analysis[1])
    if not s or not m:
        return []
    return [Fact(f'No: these are historical {m.group(1)} {m.group(2)} fire-insurance map sheets, not a current survey.', c.analysis[0].sid,
                 'first sentence', must=[m.group(2)], keep=True),
            Fact('An uncoloured or mapped area says nothing about present-day condition, ownership or legal access, so it cannot justify the route.',
                 c.analysis[0].sid, 'symbol or mapped use', claim=s, keep=True)]


@skill
def screen_scale(c: Ctx):
    m = re.search(r'(\d+(?:\.\d+)?) inch', c.low)
    if not (m and _has(c.low, r'\bscale\b') and _has(c.low, r'resized', r'screen')):
        return []
    s = c.sent(r'resized display|not physical inches')
    if not s:
        return []
    out = [Fact(f'The distance is {m.group(1)} inches times the scale printed on the original sheet; that scale is read on the sheet image, which '
                'is not transcribed in the text files, so the feet and metres are not computed here.', c.images[0].sid, 'printed scale on the sheet',
                must=[m.group(1)], keep=True),
           Fact(f'No: the exercise holds only for {m.group(1)} inches on the original printed map at its own scale, not on a resized screen image, '
                'whose inches have no fixed relation to ground distance.', c.analysis[0].sid, 'scale exercise', claim=s, must=[m.group(1)], keep=True)]
    f = re.search(r'1\s*international\s*foot\s*=\s*(0\.\d+)\s*met', c.analysis[1], re.I)
    if f:
        out.append(Fact(f'Feet convert with 1 international foot = {f.group(1)} m exactly.', c.analysis[0].sid, 'unit rule', must=[f.group(1)],
                        keep=True))
    return out


@skill
def colour_vegetation(c: Ctx):
    if not (_has(c.low, r'\bgreen\b', r'colou?r') and _has(c.low, r'\bpark', r'\btree', r'green space', r'vegetation')):
        return []
    s = c.sent(r'vegetation measurement')
    k = c.sent(r'own key')
    if not s:
        return []
    out = [Fact('No: a fill colour is a symbol of this edition\'s map key, not a vegetation measurement, so green-filled buildings cannot give park or '
                'tree-cover totals.', c.analysis[0].sid, 'symbol or mapped use', claim=s, keep=True)]
    if k:
        out.append(Fact('What green stands for has to be read in the key printed on the sheet.', c.images[0].sid, 'map key', keep=True))
    return out


def applies(q) -> bool:
    c = Ctx(q)
    return c.ok and bool(facts_for(q)[0])


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    for fn in SKILLS:
        try:
            got = fn(c)
        except (KeyError, ValueError, IndexError, AttributeError, TypeError):
            got = []
        for f in got:
            f.must = [re.sub(r'[^\d.,-]', '', str(m_)) for m_ in f.must if re.search(r'\d', str(m_))]
        if got:
            return got, [fn.__name__]
    return [], []
