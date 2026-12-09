"""Lecture de PDF en bibliothèque standard, avec positions : objets (table xref ou balayage séquentiel, flux d'objets),
arbre des pages, polices (ToUnicode bfchar/bfrange, Differences, WinAnsi/MacRoman/Standard, Type0 Identity à codes de
2 octets, largeurs /Widths et /W), interprétation des opérateurs de texte (Tm, Td, TD, T*, TL, Tc, Tw, Tz, Ts, cm, q/Q,
TJ/Tj/'/"), formulaires XObject. Sortie : pour chaque page, des lignes reconstituées (y décroissant) faites de segments
(x, texte) ; un espace est inséré entre deux tracés séparés de plus de 0,15 corps, un segment nouveau commence au-delà de
1 corps (colonne de tableau).
"""
from __future__ import annotations

import re
import unicodedata
import zlib

# ---------------------------------------------------------------- objets
_WS = b' \t\r\n\f\x00'
_DELIM = b'()<>[]{}/%'


class Ref:
    __slots__ = ('n',)

    def __init__(self, n):
        self.n = n

    def __repr__(self):
        return f'Ref({self.n})'


class Name(str):
    pass


class Stream:
    __slots__ = ('dict', 'raw')

    def __init__(self, d, raw):
        self.dict, self.raw = d, raw


class Parser:
    def __init__(self, data: bytes, pos: int = 0):
        self.d, self.i = data, pos

    def ws(self):
        d, i, n = self.d, self.i, len(self.d)
        while i < n:
            c = d[i]
            if c in _WS:
                i += 1
            elif c == 0x25:  # %
                while i < n and d[i] not in b'\r\n':
                    i += 1
            else:
                break
        self.i = i

    def token(self):
        self.ws()
        d, i = self.d, self.i
        if i >= len(d):
            return None
        c = d[i:i + 1]
        if c == b'/':
            j = i + 1
            while j < len(d) and d[j] not in _WS and d[j] not in _DELIM:
                j += 1
            raw = d[i + 1:j]
            self.i = j
            return Name(re.sub(rb'#([0-9A-Fa-f]{2})', lambda m: bytes([int(m.group(1), 16)]), raw).decode('latin-1'))
        if c == b'(':
            depth, j, out = 1, i + 1, bytearray()
            while j < len(d) and depth:
                ch = d[j]
                if ch == 0x5c:  # backslash
                    nx = d[j + 1:j + 2]
                    if nx in b'01234567' and nx:
                        m = re.match(rb'[0-7]{1,3}', d[j + 1:j + 4])
                        out.append(int(m.group(0), 8) & 255)
                        j += 1 + len(m.group(0))
                        continue
                    esc = {b'n': 10, b'r': 13, b't': 9, b'b': 8, b'f': 12}
                    if nx in esc:
                        out.append(esc[nx])
                    elif nx == b'\r':
                        j += 1 + (d[j + 2:j + 3] == b'\n')
                        j += 1
                        continue
                    elif nx == b'\n':
                        pass
                    else:
                        out += nx
                    j += 2
                    continue
                if ch == 0x28:
                    depth += 1
                elif ch == 0x29:
                    depth -= 1
                    if not depth:
                        j += 1
                        break
                out.append(ch)
                j += 1
            self.i = j
            return bytes(out)
        if d[i:i + 2] == b'<<':
            self.i = i + 2
            return '<<'
        if d[i:i + 2] == b'>>':
            self.i = i + 2
            return '>>'
        if c == b'<':
            j = d.index(b'>', i)
            h = re.sub(rb'\s', b'', d[i + 1:j])
            if len(h) % 2:
                h += b'0'
            self.i = j + 1
            return bytes.fromhex(h.decode('ascii'))
        if c in (b'[', b']', b'{', b'}'):
            self.i = i + 1
            return c.decode()
        j = i
        while j < len(d) and d[j] not in _WS and d[j] not in _DELIM:
            j += 1
        if j == i:
            self.i = i + 1
            return ('kw', c.decode('latin-1'))
        w = d[i:j]
        self.i = j
        if re.fullmatch(rb'[+-]?(\d+\.?\d*|\.\d+)', w):
            return float(w) if b'.' in w else int(w)
        return ('kw', w.decode('latin-1'))

    def obj(self, tok=None):
        t = self.token() if tok is None else tok
        if t == '<<':
            out = {}
            while True:
                k = self.token()
                if k == '>>' or k is None:
                    return out
                out[str(k)] = self.obj()
        if t == '[':
            out = []
            while True:
                save = self.i
                k = self.token()
                if k == ']' or k is None:
                    return out
                if isinstance(k, int):
                    # « n g R » : référence indirecte
                    s2 = self.i
                    k2 = self.token()
                    if isinstance(k2, int):
                        k3 = self.token()
                        if k3 == ('kw', 'R'):
                            out.append(Ref(k))
                            continue
                    self.i = s2
                    out.append(k)
                    continue
                self.i = save
                out.append(self.obj())
        if isinstance(t, int):
            save = self.i
            k2 = self.token()
            if isinstance(k2, int):
                k3 = self.token()
                if k3 == ('kw', 'R'):
                    return Ref(t)
            self.i = save
            return t
        if isinstance(t, tuple):
            return {'true': True, 'false': False, 'null': None}.get(t[1], t)
        return t


class Doc:
    def __init__(self, data: bytes):
        self.d = data
        self.offsets: dict = {}
        self.cache: dict = {}
        self._scan()

    def _scan(self):
        d = self.d
        for m in re.finditer(rb'(?<![0-9])(\d+)\s+(\d+)\s+obj\b', d):
            self.offsets[int(m.group(1))] = m.end()
        # flux d'objets (PDF 1.5) : objets compressés
        for n in list(self.offsets):
            o = self.get(n)
            if isinstance(o, Stream) and o.dict.get('Type') == 'ObjStm':
                data = self.decode(o)
                first, cnt = self.res(o.dict.get('First')), self.res(o.dict.get('N'))
                p = Parser(data)
                nums = [p.token() for _ in range(2 * cnt)]
                for k in range(cnt):
                    on, off = nums[2 * k], nums[2 * k + 1]
                    if on not in self.offsets and on not in self.cache:
                        self.cache[on] = Parser(data, first + off).obj()

    def get(self, n):
        if n in self.cache:
            return self.cache[n]
        if n not in self.offsets:
            return None
        p = Parser(self.d, self.offsets[n])
        try:
            o = p.obj()
            save = p.i
            t = p.token()
            if t == ('kw', 'stream') and isinstance(o, dict):
                i = p.i
                if self.d[i:i + 2] == b'\r\n':
                    i += 2
                elif self.d[i:i + 1] in (b'\n', b'\r'):
                    i += 1
                ln = o.get('Length')
                ln = self.get(ln.n) if isinstance(ln, Ref) else ln
                if isinstance(ln, int) and self.d[i + ln:i + ln + 30].lstrip().startswith(b'endstream'):
                    raw = self.d[i:i + ln]
                else:
                    j = self.d.find(b'endstream', i)
                    raw = self.d[i:j].rstrip(b'\r\n')
                o = Stream(o, raw)
            else:
                p.i = save
        except (ValueError, IndexError):
            o = None
        self.cache[n] = o
        return o

    def res(self, o):
        seen = 0
        while isinstance(o, Ref) and seen < 50:
            o = self.get(o.n)
            seen += 1
        return o

    def decode(self, s: Stream) -> bytes:
        f = self.res(s.dict.get('Filter'))
        fl = [self.res(x) for x in (f if isinstance(f, list) else [f] if f else [])]
        data = s.raw
        for x in fl:
            if x == 'FlateDecode':
                try:
                    data = zlib.decompressobj().decompress(data)
                except zlib.error:
                    return b''
            elif x in ('ASCIIHexDecode',):
                data = bytes.fromhex(re.sub(rb'[^0-9A-Fa-f]', b'', data.split(b'>')[0]).decode())
            else:
                return b''
        return data

    def pages(self):
        root = None
        for n in sorted(self.offsets):
            o = self.get(n)
            if isinstance(o, dict) and o.get('Type') == 'Catalog':
                root = o
                break
        out = []

        def walk(node, inherited, depth=0):
            node = self.res(node)
            if not isinstance(node, dict) or depth > 30:
                return
            inh = dict(inherited)
            for k in ('Resources', 'MediaBox'):
                if k in node:
                    inh[k] = node[k]
            if node.get('Type') == 'Pages' or 'Kids' in node:
                for k in self.res(node.get('Kids')) or []:
                    walk(k, inh, depth + 1)
            else:
                out.append((node, inh))

        if root:
            walk(root.get('Pages'), {})
        return out


# ---------------------------------------------------------------- polices
_ACC = {'acute': 'ACUTE', 'grave': 'GRAVE', 'circumflex': 'CIRCUMFLEX', 'dieresis': 'DIAERESIS', 'tilde': 'TILDE', 'ring': 'RING ABOVE',
        'cedilla': 'CEDILLA', 'caron': 'CARON', 'ogonek': 'OGONEK', 'macron': 'MACRON', 'breve': 'BREVE', 'dotaccent': 'DOT ABOVE',
        'slash': 'STROKE', 'hungarumlaut': 'DOUBLE ACUTE'}
_NAMED = {'space': ' ', 'exclam': '!', 'quotedbl': '"', 'numbersign': '#', 'dollar': '$', 'percent': '%', 'ampersand': '&', 'quotesingle': "'",
          'parenleft': '(', 'parenright': ')', 'asterisk': '*', 'plus': '+', 'comma': ',', 'hyphen': '-', 'period': '.', 'slash': '/', 'colon': ':',
          'semicolon': ';', 'less': '<', 'equal': '=', 'greater': '>', 'question': '?', 'at': '@', 'bracketleft': '[', 'backslash': '\\',
          'bracketright': ']', 'asciicircum': '^', 'underscore': '_', 'grave': '`', 'braceleft': '{', 'bar': '|', 'braceright': '}', 'asciitilde': '~',
          'quoteright': '’', 'quoteleft': '‘', 'quotedblleft': '“', 'quotedblright': '”', 'quotesinglbase': '‚', 'quotedblbase': '„', 'endash': '–',
          'emdash': '—', 'bullet': '•', 'degree': '°', 'plusminus': '±', 'multiply': '×', 'divide': '÷', 'minus': '−', 'mu': 'µ', 'fi': 'fi', 'fl': 'fl',
          'ff': 'ff', 'ffi': 'ffi', 'ffl': 'ffl', 'ellipsis': '…', 'dagger': '†', 'daggerdbl': '‡', 'section': '§', 'paragraph': '¶', 'copyright': '©',
          'registered': '®', 'trademark': '™', 'guillemotleft': '«', 'guillemotright': '»', 'guilsinglleft': '‹', 'guilsinglright': '›',
          'exclamdown': '¡', 'questiondown': '¿', 'cent': '¢', 'sterling': '£', 'yen': '¥', 'Euro': '€', 'euro': '€', 'currency': '¤',
          'brokenbar': '¦', 'logicalnot': '¬', 'periodcentered': '·', 'middot': '·', 'onehalf': '½', 'onequarter': '¼', 'threequarters': '¾',
          'twosuperior': '²', 'threesuperior': '³', 'onesuperior': '¹', 'ordfeminine': 'ª', 'ordmasculine': 'º', 'germandbls': 'ß', 'ae': 'æ',
          'AE': 'Æ', 'oe': 'œ', 'OE': 'Œ', 'oslash': 'ø', 'Oslash': 'Ø', 'dotlessi': 'ı', 'lessequal': '≤', 'greaterequal': '≥', 'notequal': '≠',
          'approxequal': '≈', 'infinity': '∞', 'arrowright': '→', 'arrowleft': '←', 'nbspace': ' ', 'uni00A0': ' ', 'sfthyphen': '-', 'eth': 'ð',
          'thorn': 'þ', 'Eth': 'Ð', 'Thorn': 'Þ', 'zero': '0', 'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5', 'six': '6',
          'seven': '7', 'eight': '8', 'nine': '9', 'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'chi': 'χ', 'sigma': 'σ'}


def glyph_char(name: str) -> str:
    if name in _NAMED:
        return _NAMED[name]
    if len(name) == 1:
        return name
    m = re.fullmatch(r'uni([0-9A-Fa-f]{4,6})', name) or re.fullmatch(r'u([0-9A-Fa-f]{4,6})', name)
    if m:
        return chr(int(m.group(1), 16))
    m = re.fullmatch(r'([A-Za-z])(' + '|'.join(_ACC) + ')', name)
    if m:
        try:
            return unicodedata.lookup(f'LATIN {"CAPITAL" if m.group(1).isupper() else "SMALL"} LETTER {m.group(1).upper()} WITH {_ACC[m.group(2)]}')
        except KeyError:
            return m.group(1)
    base = name.split('.')[0].split('_')[0]
    if base != name:
        return glyph_char(base)
    return ''


_STD_HIGH = {0x27: '’', 0x60: '‘', 0xA1: '¡', 0xA2: '¢', 0xA3: '£', 0xA4: '⁄', 0xA5: '¥', 0xA6: 'ƒ', 0xA7: '§', 0xA8: '¤', 0xA9: "'", 0xAA: '“',
             0xAB: '«', 0xAC: '‹', 0xAD: '›', 0xAE: 'fi', 0xAF: 'fl', 0xB1: '–', 0xB2: '†', 0xB3: '‡', 0xB4: '·', 0xB6: '¶', 0xB7: '•', 0xB8: '‚',
             0xB9: '„', 0xBA: '”', 0xBB: '»', 0xBC: '…', 0xBD: '‰', 0xBF: '¿', 0xC1: '`', 0xC2: '´', 0xC3: 'ˆ', 0xC4: '˜', 0xC5: '¯', 0xC8: '¨',
             0xD0: '—', 0xE1: 'Æ', 0xE8: 'Ł', 0xE9: 'Ø', 0xEA: 'Œ', 0xF1: 'æ', 0xF5: 'ı', 0xF8: 'ł', 0xF9: 'ø', 0xFA: 'œ', 0xFB: 'ß'}


def base_table(name):
    t = {}
    for c in range(256):
        if name == 'MacRomanEncoding':
            t[c] = bytes([c]).decode('mac_roman')
        elif name == 'WinAnsiEncoding':
            t[c] = bytes([c]).decode('cp1252', errors='replace').replace('�', '')
        else:  # StandardEncoding
            t[c] = _STD_HIGH.get(c, chr(c) if 32 <= c < 127 else '')
    return t


def parse_cmap(data: bytes) -> dict:
    out = {}

    def u(h):
        try:
            return bytes.fromhex(h.decode()).decode('utf-16-be', errors='ignore')
        except ValueError:
            return ''
    for blk in re.findall(rb'beginbfchar(.*?)endbfchar', data, re.S):
        for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>', blk):
            out[(int(a, 16), len(a) // 2)] = u(b)
    for blk in re.findall(rb'beginbfrange(.*?)endbfrange', data, re.S):
        for a, b, rest in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]+>)', blk):
            lo, hi, nb = int(a, 16), int(b, 16), len(a) // 2
            if hi - lo > 65535:
                continue
            if rest.startswith(b'['):
                for k, h in enumerate(re.findall(rb'<([0-9A-Fa-f]+)>', rest)):
                    out[(lo + k, nb)] = u(h)
            else:
                start = rest[1:-1]
                v = int(start, 16)
                for k in range(hi - lo + 1):
                    out[(lo + k, nb)] = u(f'{v + k:0{len(start)}X}'.encode())
    return out


class Font:
    def __init__(self, doc: Doc, fd: dict):
        self.two = False
        self.cmap: dict = {}
        self.enc: dict = {}
        self.widths: dict = {}
        self.dw = 0
        self.missing = 500
        sub = fd.get('Subtype')
        tu = doc.res(fd.get('ToUnicode'))
        if isinstance(tu, Stream):
            self.cmap = parse_cmap(doc.decode(tu))
        if sub == 'Type0':
            self.two = True
            desc = doc.res(fd.get('DescendantFonts'))
            desc = doc.res(desc[0]) if isinstance(desc, list) and desc else {}
            self.dw = doc.res(desc.get('DW')) or 1000
            w = doc.res(desc.get('W')) or []
            k = 0
            while k < len(w):
                a = doc.res(w[k])
                b = doc.res(w[k + 1]) if k + 1 < len(w) else None
                if isinstance(b, list):
                    for j, x in enumerate(b):
                        self.widths[a + j] = doc.res(x)
                    k += 2
                else:
                    c2 = doc.res(w[k + 2]) if k + 2 < len(w) else 0
                    if isinstance(a, int) and isinstance(b, int) and b - a < 70000:
                        for j in range(a, b + 1):
                            self.widths[j] = c2
                    k += 3
            self.missing = self.dw
        else:
            enc = doc.res(fd.get('Encoding'))
            base = 'StandardEncoding'
            diffs = None
            if isinstance(enc, str):
                base = enc
            elif isinstance(enc, dict):
                base = enc.get('BaseEncoding') or ('WinAnsiEncoding' if sub == 'TrueType' else 'StandardEncoding')
                diffs = doc.res(enc.get('Differences'))
            elif sub == 'TrueType':
                base = 'WinAnsiEncoding'
            self.enc = base_table(base)
            if diffs:
                code = 0
                for x in diffs:
                    x = doc.res(x)
                    if isinstance(x, int):
                        code = x
                    elif isinstance(x, str):
                        self.enc[code] = glyph_char(x)
                        code += 1
            first = doc.res(fd.get('FirstChar')) or 0
            for j, x in enumerate(doc.res(fd.get('Widths')) or []):
                self.widths[first + j] = doc.res(x)
            desc = doc.res(fd.get('FontDescriptor')) or {}
            self.missing = doc.res(desc.get('MissingWidth')) or (0 if self.widths else 500)

    def codes(self, s: bytes):
        if self.two:
            return [((s[k] << 8) | (s[k + 1] if k + 1 < len(s) else 0), 2) for k in range(0, len(s), 2)]
        return [(b, 1) for b in s]

    def char(self, code, nb):
        if (code, nb) in self.cmap:
            return self.cmap[(code, nb)]
        if self.two:
            return ''
        return self.enc.get(code, '')

    def width(self, code):
        w = self.widths.get(code)
        return float(w if isinstance(w, (int, float)) else self.missing) / 1000.0


# ---------------------------------------------------------------- contenu
def mul(a, b):
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


_OPS = re.compile(rb"[A-Za-z'\"*]+")


def content_tokens(data: bytes):
    p = Parser(data)
    stack = []
    while True:
        t = p.token()
        if t is None:
            return
        if isinstance(t, tuple):
            op = t[1]
            if op == 'BI':
                j = re.search(rb'\sEI\s', data[p.i:])
                p.i += j.end() if j else len(data)
                stack = []
                continue
            yield op, stack
            stack = []
        elif t in ('[', '<<'):
            stack.append(p.obj(t))
        elif t in (']', '>>', '{', '}'):
            continue
        else:
            stack.append(t)


def page_runs(doc: Doc, page: dict, inh: dict):
    """Tracés de texte d'une page : (x, y, x_fin, taille, texte)."""
    runs = []

    def run_stream(data, resources, ctm0, depth=0):
        resources = doc.res(resources) or {}
        fonts_d = doc.res(resources.get('Font')) or {}
        xobj = doc.res(resources.get('XObject')) or {}
        fonts = {}
        ctm = list(ctm0)
        gstack = []
        tm = tlm = [1, 0, 0, 1, 0, 0]
        font, fs, tc, tw, th, tl, rise = None, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0

        def getfont(name):
            if name not in fonts:
                fd = doc.res(fonts_d.get(name))
                key = id(fd)
                fonts[name] = _FONT_CACHE.setdefault((id(doc), key), Font(doc, fd)) if isinstance(fd, dict) else None
            return fonts[name]

        def show(s):
            nonlocal tm
            if font is None or not isinstance(s, bytes):
                return
            trm = mul([fs * th, 0, 0, fs, 0, rise], mul(tm, ctm))
            x0, y0 = trm[4], trm[5]
            size = abs(fs * (tm[3] * ctm[3] + tm[1] * ctm[2])) or abs(fs)
            out = []
            for code, nb in font.codes(s):
                ch = font.char(code, nb)
                out.append(ch)
                adv = (font.width(code) * fs + tc + (tw if (nb == 1 and code == 32) else 0)) * th
                tm = mul([1, 0, 0, 1, adv, 0], tm)
            x1 = mul([1, 0, 0, 1, 0, rise], mul(tm, ctm))[4]
            txt = ''.join(out)
            if txt.strip():
                runs.append((x0, y0, x1, size, txt))

        for op, a in content_tokens(data):
            try:
                if op == 'q':
                    gstack.append(list(ctm))
                elif op == 'Q':
                    ctm = gstack.pop() if gstack else ctm
                elif op == 'cm' and len(a) == 6:
                    ctm = mul([float(x) for x in a], ctm)
                elif op == 'BT':
                    tm = tlm = [1, 0, 0, 1, 0, 0]
                elif op == 'Tf' and len(a) >= 2:
                    font, fs = getfont(str(a[0])), float(a[1])
                elif op == 'Tc':
                    tc = float(a[0])
                elif op == 'Tw':
                    tw = float(a[0])
                elif op == 'Tz':
                    th = float(a[0]) / 100.0
                elif op == 'TL':
                    tl = float(a[0])
                elif op == 'Ts':
                    rise = float(a[0])
                elif op in ('Td', 'TD') and len(a) >= 2:
                    if op == 'TD':
                        tl = -float(a[1])
                    tlm = mul([1, 0, 0, 1, float(a[0]), float(a[1])], tlm)
                    tm = list(tlm)
                elif op == 'Tm' and len(a) == 6:
                    tlm = [float(x) for x in a]
                    tm = list(tlm)
                elif op == 'T*':
                    tlm = mul([1, 0, 0, 1, 0, -tl], tlm)
                    tm = list(tlm)
                elif op == 'Tj' and a:
                    show(a[-1])
                elif op in ("'", '"') and a:
                    if op == '"' and len(a) >= 3:
                        tw, tc = float(a[0]), float(a[1])
                    tlm = mul([1, 0, 0, 1, 0, -tl], tlm)
                    tm = list(tlm)
                    show(a[-1])
                elif op == 'TJ' and a and isinstance(a[-1], list):
                    for x in a[-1]:
                        if isinstance(x, bytes):
                            show(x)
                        elif isinstance(x, (int, float)):
                            tm = mul([1, 0, 0, 1, -float(x) / 1000.0 * fs * th, 0], tm)
                elif op == 'Do' and a and depth < 5:
                    xo = doc.res(xobj.get(str(a[-1])))
                    if isinstance(xo, Stream) and xo.dict.get('Subtype') == 'Form':
                        m = doc.res(xo.dict.get('Matrix')) or [1, 0, 0, 1, 0, 0]
                        run_stream(doc.decode(xo), xo.dict.get('Resources') or resources, mul([float(doc.res(v)) for v in m], ctm), depth + 1)
            except (ValueError, TypeError, IndexError, ZeroDivisionError):
                continue

    cont = doc.res(page.get('Contents'))
    parts = cont if isinstance(cont, list) else [cont]
    data = b'\n'.join(doc.decode(doc.res(c)) for c in parts if isinstance(doc.res(c), Stream))
    run_stream(data, page.get('Resources') or inh.get('Resources'), [1, 0, 0, 1, 0, 0])
    return runs


_FONT_CACHE: dict = {}


def lines_of(runs, gap_space=0.15, gap_cell=1.0):
    """Regroupe les tracés en lignes (même ligne de base à 0,4 corps près) ; chaque ligne : (y, [(x, texte), ...])."""
    rs = sorted(runs, key=lambda r: (-r[1], r[0]))
    lines = []
    for r in rs:
        tol = 0.4 * max(r[3], 1)
        for ln in lines[-6:]:
            if abs(ln[0] - r[1]) <= tol:
                ln[1].append(r)
                break
        else:
            lines.append([r[1], [r]])
    out = []
    for y, items in sorted(lines, key=lambda ln: -ln[0]):
        items.sort(key=lambda r: r[0])
        segs, cur_x, cur, last_end, size = [], None, '', None, 0
        for x0, _, x1, sz, txt in items:
            size = max(size, sz)
            if cur_x is None:
                cur_x, cur = x0, txt
            else:
                gap = x0 - last_end
                if gap > gap_cell * max(sz, 1):
                    segs.append((cur_x, ' '.join(cur.split())))
                    cur_x, cur = x0, txt
                elif gap > gap_space * max(sz, 1) and not cur.endswith(' ') and not txt.startswith(' '):
                    cur += ' ' + txt
                else:
                    cur += txt
            last_end = max(x1, last_end if last_end is not None else x1)
        if cur_x is not None:
            segs.append((cur_x, ' '.join(cur.split())))
        out.append((y, [s for s in segs if s[1]]))
    return out


def read_pdf(data: bytes):
    """Liste des pages ; chaque page : liste de lignes (y, segments)."""
    doc = Doc(data)
    pages = []
    for page, inh in doc.pages():
        pages.append(lines_of(page_runs(doc, page, inh)))
    return pages


def page_text(lines) -> str:
    return '\n'.join(' '.join(t for _, t in segs) for _, segs in lines)
