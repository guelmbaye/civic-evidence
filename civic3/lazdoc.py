"""Lecture de nuages de points LAS / LAZ en bibliothèque standard (itérations 23 et 24).

- En-tête LAS 1.0 à 1.4 : nombre de points, échelles, décalages, VLR (dont l'enregistrement LASzip 22204).
- Points non compressés : formats 0 et 1.
- LASzip « pointwise » (compresseur 1, un seul flux arithmétique, sans blocs) avec POINT10 v1, suivi ou non de
  GPSTIME11 v1 (itération 23) : X, Y, Z et classe.
- LASzip en couches (compresseur 3, LAS 1.4, item POINT14 v3 seul, par blocs) (itération 24) : seules les couches
  XY / retours, Z, classe et drapeaux sont décodées ; les autres couches sont sautées, comme le permet la décompression
  sélective de LASzip. Quatre contextes de canal de scanner, médianes mobiles sur cinq valeurs, contextes de retour.
- Tout autre schéma lève NotImplementedError : la question garde la baseline.

Le décodeur arithmétique, les modèles adaptatifs, le compresseur d'entiers et les lecteurs d'items sont une traduction
en Python des algorithmes de LASzip (https://github.com/LASzip/LASzip, © rapidlasso GmbH / Martin Isenburg, licence
Apache 2.0) ; seule la partie lecture est traduite, sans modification des algorithmes.
"""
from __future__ import annotations

import array
import struct

MASK = 0xFFFFFFFF
MINLEN = 0x01000000


class SymModel:
    __slots__ = ('symbols', 'last', 'dist', 'cnt', 'table', 'tshift', 'tsize', 'total', 'cycle', 'until')

    def __init__(self, symbols):
        self.symbols = symbols
        self.last = symbols - 1
        if symbols > 16:
            tb = 3
            while symbols > (1 << (tb + 2)):
                tb += 1
            self.tsize = 1 << tb
            self.tshift = 15 - tb
            self.table = [0] * (self.tsize + 2)
        else:
            self.table = None
            self.tsize = self.tshift = 0
        self.dist = [0] * symbols
        self.cnt = [1] * symbols
        self.total = 0
        self.cycle = symbols
        self.update()
        self.cycle = self.until = (symbols + 6) >> 1

    def update(self):
        self.total += self.cycle
        cnt = self.cnt
        n = self.symbols
        if self.total > 32768:
            t = 0
            for i in range(n):
                v = (cnt[i] + 1) >> 1
                cnt[i] = v
                t += v
            self.total = t
        scale = 0x80000000 // self.total
        dist = self.dist
        s = 0
        if self.table is None:
            for k in range(n):
                dist[k] = (scale * s) >> 16
                s += cnt[k]
        else:
            table = self.table
            sh = self.tshift
            j = 0
            for k in range(n):
                d = (scale * s) >> 16
                dist[k] = d
                s += cnt[k]
                w = d >> sh
                while j < w:
                    j += 1
                    table[j] = k - 1
            table[0] = 0
            while j <= self.tsize:
                j += 1
                table[j] = n - 1
        c = (5 * self.cycle) >> 2
        mx = (n + 6) << 3
        self.cycle = self.until = c if c <= mx else mx


class BitModel:
    __slots__ = ('b0', 'bc', 'p0', 'cycle', 'until')

    def __init__(self):
        self.b0 = 1
        self.bc = 2
        self.p0 = 1 << 12
        self.cycle = self.until = 4

    def update(self):
        self.bc += self.cycle
        if self.bc > 8192:
            self.bc = (self.bc + 1) >> 1
            self.b0 = (self.b0 + 1) >> 1
            if self.b0 == self.bc:
                self.bc += 1
        scale = 0x80000000 // self.bc
        self.p0 = (self.b0 * scale) >> 18
        c = (5 * self.cycle) >> 2
        self.cycle = self.until = c if c <= 64 else 64


class Dec:
    __slots__ = ('d', 'pos', 'value', 'length')

    def __init__(self, data, pos):
        self.d = data
        self.value = int.from_bytes(data[pos:pos + 4], 'big')
        self.pos = pos + 4
        self.length = MASK

    def renorm(self):
        d, p, v, ln = self.d, self.pos, self.value, self.length
        while True:
            v = ((v << 8) | d[p]) & MASK
            p += 1
            ln = (ln << 8) & MASK
            if ln >= MINLEN:
                break
        self.pos, self.value, self.length = p, v, ln

    def bit(self, m):
        x = m.p0 * (self.length >> 13)
        if self.value < x:
            s = 0
            self.length = x
            m.b0 += 1
        else:
            s = 1
            self.value -= x
            self.length -= x
        if self.length < MINLEN:
            self.renorm()
        m.until -= 1
        if m.until == 0:
            m.update()
        return s

    def sym(self, m):
        y = self.length
        dist = m.dist
        if m.table is not None:
            ln = y >> 15
            self.length = ln
            dv = self.value // ln
            t = dv >> m.tshift
            s = m.table[t]
            n = m.table[t + 1] + 1
            while n > s + 1:
                k = (s + n) >> 1
                if dist[k] > dv:
                    n = k
                else:
                    s = k
            x = dist[s] * ln
            if s != m.last:
                y = dist[s + 1] * ln
        else:
            x = s = 0
            ln = y >> 15
            n = m.symbols
            k = n >> 1
            v = self.value
            while True:
                z = ln * dist[k]
                if z > v:
                    n = k
                    y = z
                else:
                    s = k
                    x = z
                k = (s + n) >> 1
                if k == s:
                    break
        self.value -= x
        self.length = y - x
        if self.length < MINLEN:
            self.renorm()
        m.cnt[s] += 1
        m.until -= 1
        if m.until == 0:
            m.update()
        return s

    def bits(self, b):
        if b > 19:
            lo = self.bits(16)
            hi = self.bits(b - 16)
            return (hi << 16) | lo
        self.length >>= b
        s = self.value // self.length
        self.value -= self.length * s
        if self.length < MINLEN:
            self.renorm()
        return s

    def int64(self):
        lo = self.bits(16) | (self.bits(16) << 16)
        hi = self.bits(16) | (self.bits(16) << 16)
        v = (hi << 32) | lo
        return v - (1 << 64) if v >= (1 << 63) else v


class IC:
    __slots__ = ('dec', 'bits', 'contexts', 'bits_high', 'corr_bits', 'corr_range', 'corr_min', 'mbits', 'mcorr', 'k')

    def __init__(self, dec, bits=16, contexts=1, bits_high=8):
        self.dec = dec
        self.contexts = contexts
        self.bits_high = bits_high
        if bits and bits < 32:
            self.corr_bits = bits
            self.corr_range = 1 << bits
            self.corr_min = -(self.corr_range // 2)
        else:
            self.corr_bits = 32
            self.corr_range = 0
            self.corr_min = -(1 << 31)
        self.k = 0
        self.mbits = [SymModel(self.corr_bits + 1) for _ in range(contexts)]
        self.mcorr = [BitModel()] + [SymModel(1 << i) if i <= bits_high else SymModel(1 << bits_high) for i in range(1, self.corr_bits + 1)]

    def decompress(self, pred, ctx=0):
        dec = self.dec
        k = dec.sym(self.mbits[ctx])
        self.k = k
        if k:
            if k < 32:
                if k <= self.bits_high:
                    c = dec.sym(self.mcorr[k])
                else:
                    k1 = k - self.bits_high
                    c = dec.sym(self.mcorr[k])
                    c = (c << k1) | dec.bits(k1)
                if c >= (1 << (k - 1)):
                    c += 1
                else:
                    c -= (1 << k) - 1
            else:
                c = self.corr_min
        else:
            c = dec.bit(self.mcorr[0])
        real = pred + c
        if self.corr_range:
            if real < 0:
                real += self.corr_range
            elif real >= self.corr_range:
                real -= self.corr_range
        else:
            real = ((real + 0x80000000) & MASK) - 0x80000000
        return real


def _i32(v):
    return ((v + 0x80000000) & MASK) - 0x80000000


class Laz:
    """En-tête d'un fichier LAS/LAZ et décodage des points."""

    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            h = f.read(375)
            if h[:4] != b'LASF':
                raise ValueError('pas un fichier LAS')
            self.version = (h[24], h[25])
            self.hsize, self.offset, nvlr = struct.unpack_from('<HII', h, 94)
            self.fmt = h[104] & 0x3F
            self.compressed = bool(h[104] & 0xC0)
            self.rec_len = struct.unpack_from('<H', h, 105)[0]
            self.n = struct.unpack_from('<I', h, 107)[0]
            if self.version >= (1, 4) and self.n == 0 and len(h) >= 255:
                self.n = struct.unpack_from('<Q', h, 247)[0]
            self.scale = struct.unpack_from('<3d', h, 131)
            self.off = struct.unpack_from('<3d', h, 155)
            f.seek(self.hsize)
            self.laszip = None
            for _ in range(nvlr):
                vh = f.read(54)
                if len(vh) < 54:
                    break
                uid = vh[2:18].split(b'\0', 1)[0].decode('latin-1')
                rid, ln = struct.unpack_from('<HH', vh, 18)
                body = f.read(ln)
                if rid == 22204 and uid.startswith('laszip'):
                    comp, coder, vmaj, vmin, vrev, opts, chunk = struct.unpack_from('<HHBBHII', body, 0)
                    nitems = struct.unpack_from('<H', body, 32)[0]
                    items = [struct.unpack_from('<HHH', body, 34 + 6 * k) for k in range(nitems)]
                    self.laszip = {'compressor': comp, 'coder': coder, 'items': items}

    def supported14(self):
        """LASzip en couches (compresseur 3) avec le seul item POINT14 v3 (format 6)."""
        z = self.laszip
        return bool(self.compressed and z and z['compressor'] == 3 and z['coder'] == 0 and z['items'] == [(10, 30, 3)] and self.fmt == 6)

    def points14(self):
        """(X, Y, Z, classe, drapeaux de classification, retour | nombre de retours << 4) de tous les points LAS 1.4."""
        if not self.supported14():
            raise NotImplementedError('schéma de points non pris en charge')
        with open(self.path, 'rb') as f:
            data = f.read()
        return _decode_v3(data, self.offset, self.n)

    def supported(self):
        if not self.compressed:
            return self.fmt in (0, 1) and self.rec_len >= (20 if self.fmt == 0 else 28)
        z = self.laszip
        if not z or z['compressor'] != 1 or z['coder'] != 0:
            return False
        return z['items'] in ([(6, 20, 1)], [(6, 20, 1), (7, 8, 1)])

    def points(self, want_gps=False):
        """(X, Y, Z, classification) de tous les points, dans l'ordre du fichier ; avec want_gps, les temps GPS (entiers
        64 bits du double) en cinquième élément."""
        if not self.supported():
            raise NotImplementedError('schéma de points non pris en charge')
        with open(self.path, 'rb') as f:
            data = f.read()
        if not self.compressed:
            X, Y, Z, C, G = array.array('i'), array.array('i'), array.array('i'), array.array('B'), array.array('q')
            o = self.offset
            for i in range(self.n):
                x, y, z, _i, _b, c = struct.unpack_from('<iiiHBB', data, o + i * self.rec_len)
                X.append(x)
                Y.append(y)
                Z.append(z)
                C.append(c)
                if want_gps and self.fmt == 1:
                    G.append(struct.unpack_from('<q', data, o + i * self.rec_len + 20)[0])
            return (X, Y, Z, C, G) if want_gps else (X, Y, Z, C)
        return _decode_v1(data, self.offset, self.n, len(self.laszip['items']) == 2, want_gps)


def _decode_v1(data, off, n, with_gps, want_gps=False):
    x, y, z, inten, b14, cls, sa, ud, psid = struct.unpack_from('<iiiHBBBBH', data, off)
    pos = off + 20
    gps = 0
    if with_gps:
        gps = struct.unpack_from('<q', data, pos)[0]
        pos += 8
    X, Y, Z, C = array.array('i', [x]), array.array('i', [y]), array.array('i', [z]), array.array('B', [cls])
    G = array.array('q', [gps]) if want_gps else None
    if n <= 1:
        return (X, Y, Z, C, G) if want_gps else (X, Y, Z, C)
    dec = Dec(data + b'\0' * 16, pos)
    ic_dx = IC(dec, 32)
    ic_dy = IC(dec, 32, 20)
    ic_z = IC(dec, 32, 20)
    ic_int = IC(dec, 16)
    ic_sa = IC(dec, 8, 2)
    ic_ps = IC(dec, 16)
    m_changed = SymModel(64)
    m_bb, m_cls, m_ud = {}, {}, {}
    m_multi = SymModel(512)
    m_0diff = SymModel(3)
    ic_gps = IC(dec, 32, 6)
    lx0 = lx1 = lx2 = ly0 = ly1 = ly2 = 0
    incr = 0
    last_gd = 0
    extreme = 0
    ax, ay, az, ac = X.append, Y.append, Z.append, C.append
    sym = dec.sym
    for _ in range(n - 1):
        # POINT10 v1 : médiane des trois dernières différences en x et en y
        if lx0 < lx1:
            mx = lx1 if lx1 < lx2 else (lx2 if lx0 < lx2 else lx0)
        else:
            mx = lx0 if lx0 < lx2 else (lx2 if lx1 < lx2 else lx1)
        if ly0 < ly1:
            my = ly1 if ly1 < ly2 else (ly2 if ly0 < ly2 else ly0)
        else:
            my = ly0 if ly0 < ly2 else (ly2 if ly1 < ly2 else ly1)
        xd = ic_dx.decompress(mx)
        x = ((x + xd + 0x80000000) & MASK) - 0x80000000
        kb = ic_dx.k
        yd = ic_dy.decompress(my, kb if kb < 19 else 19)
        y = ((y + yd + 0x80000000) & MASK) - 0x80000000
        kb = (kb + ic_dy.k) // 2
        z = ic_z.decompress(z, kb if kb < 19 else 19)
        ch = sym(m_changed)
        if ch:
            if ch & 32:
                inten = ic_int.decompress(inten) & 0xFFFF
            if ch & 16:
                m = m_bb.get(b14)
                if m is None:
                    m = m_bb[b14] = SymModel(256)
                b14 = sym(m)
            if ch & 8:
                m = m_cls.get(cls)
                if m is None:
                    m = m_cls[cls] = SymModel(256)
                cls = sym(m)
            if ch & 4:
                sa = ic_sa.decompress(sa, 1 if kb < 3 else 0) & 0xFF
            if ch & 2:
                m = m_ud.get(ud)
                if m is None:
                    m = m_ud[ud] = SymModel(256)
                ud = sym(m)
            if ch & 1:
                psid = ic_ps.decompress(psid) & 0xFFFF
        if incr == 0:
            lx0, ly0, incr = xd, yd, 1
        elif incr == 1:
            lx1, ly1, incr = xd, yd, 2
        else:
            lx2, ly2, incr = xd, yd, 0
        if with_gps:
            # GPSTIME11 v1 (entier 64 bits du double, différences sur 32 bits)
            if last_gd == 0:
                multi = sym(m_0diff)
                if multi == 1:
                    last_gd = ic_gps.decompress(0, 0)
                    gps += last_gd
                elif multi == 2:
                    gps = dec.int64()
            else:
                multi = sym(m_multi)
                if multi < 510:
                    if multi == 1:
                        gd = ic_gps.decompress(last_gd, 1)
                        last_gd = gd
                        extreme = 0
                    elif multi == 0:
                        gd = ic_gps.decompress(int(last_gd / 4), 2)
                        extreme += 1
                        if extreme > 3:
                            last_gd = gd
                            extreme = 0
                    else:
                        gd = ic_gps.decompress(_i32(multi * last_gd), 3 if multi < 10 else 4 if multi < 50 else 5)
                        if multi == 509:
                            extreme += 1
                            if extreme > 3:
                                last_gd = gd
                                extreme = 0
                    gps += gd
                elif multi < 511:
                    gps = dec.int64()
        ax(x)
        ay(y)
        az(z)
        ac(cls)
        if G is not None:
            G.append(gps)
    return (X, Y, Z, C, G) if want_gps else (X, Y, Z, C)


# ---------------------------------------------------------------- sélection de points dans des polygones
def _exact_where(px, py, ring):
    """'b' (bord), 'i' (dedans) ou 'o' (dehors) en fractions exactes des valeurs flottantes."""
    from fractions import Fraction as Fr
    p = (Fr(px), Fr(py))
    pts = [(Fr(a), Fr(b)) for a, b in ring]
    inside = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) == 0 and min(x1, x2) <= p[0] <= max(x1, x2) and min(y1, y2) <= p[1] <= max(y1, y2):
            return 'b'
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return 'i' if inside else 'o'


class Ring:
    """Anneau (sommets flottants, sans répétition du premier) découpé en bandes horizontales d'arêtes candidates."""

    BAND = 1.0

    def __init__(self, pts):
        self.pts = pts
        self.ymin = min(p[1] for p in pts)
        self.ymax = max(p[1] for p in pts)
        self.xmin = min(p[0] for p in pts)
        self.xmax = max(p[0] for p in pts)
        nb = int((self.ymax - self.ymin) / self.BAND) + 1
        self.bands = [[] for _ in range(nb)]
        for i in range(len(pts)):
            (x1, y1), (x2, y2) = pts[i - 1], pts[i]
            lo, hi = min(y1, y2), max(y1, y2)
            for b in range(max(0, int((lo - self.ymin) / self.BAND) - 1), min(nb - 1, int((hi - self.ymin) / self.BAND) + 1) + 1):
                self.bands[b].append((x1, y1, x2, y2))

    def where(self, px, py):
        if px < self.xmin or px > self.xmax or py < self.ymin or py > self.ymax:
            return 'o'
        inside = False
        for x1, y1, x2, y2 in self.bands[int((py - self.ymin) / self.BAND)]:
            if y1 == y2:
                if py == y1 and min(x1, x2) - 1e-6 <= px <= max(x1, x2) + 1e-6:
                    return _exact_where(px, py, self.pts)
                continue
            if (y1 > py) != (y2 > py) or py == y1 or py == y2:
                xi = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                if abs(px - xi) <= 1e-6:
                    return _exact_where(px, py, self.pts)
                if (y1 > py) != (y2 > py) and px < xi:
                    inside = not inside
        return 'i' if inside else 'o'


def select_points(polys, X, Y, scale, offset):
    """Pour chaque polygone [anneau extérieur, trous...] (sommets flottants) : index des points dont (X*sx+ox, Y*sy+oy)
    est dans le polygone fermé, bord compris, hors intérieur des trous."""
    sx, sy = scale[0], scale[1]
    ox, oy = offset[0], offset[1]
    rings = [[Ring(r) for r in p] for p in polys]
    boxes = []
    for p in rings:
        e = p[0]
        boxes.append((int((e.xmin - ox) / sx) - 2, int((e.xmax - ox) / sx) + 2, int((e.ymin - oy) / sy) - 2, int((e.ymax - oy) / sy) + 2))
    gx0 = min(b[0] for b in boxes)
    gx1 = max(b[1] for b in boxes)
    gy0 = min(b[2] for b in boxes)
    gy1 = max(b[3] for b in boxes)
    out = [array.array('l') for _ in polys]
    k = 0
    for xi, yi in zip(X, Y):
        if gx0 <= xi <= gx1 and gy0 <= yi <= gy1:
            px = py = None
            for j, (a, b, c, d) in enumerate(boxes):
                if a <= xi <= b and c <= yi <= d:
                    if px is None:
                        px = xi * sx + ox
                        py = yi * sy + oy
                    rs = rings[j]
                    if rs[0].where(px, py) == 'o':
                        continue
                    if any(h.where(px, py) == 'i' for h in rs[1:]):
                        continue
                    out[j].append(k)
        k += 1
    return out


# ---------------------------------------------------------------- LASzip v3 en couches (LAS 1.4, POINT14 v3), itération 24
MAP6 = (
    (0, 1, 2, 3, 4, 5, 3, 4, 4, 5, 5, 5, 5, 5, 5, 5), (1, 0, 1, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3),
    (2, 1, 2, 4, 4, 4, 4, 4, 4, 4, 4, 3, 3, 3, 3, 3), (3, 3, 4, 5, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
    (4, 3, 4, 4, 5, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4), (5, 3, 4, 4, 4, 5, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
    (3, 3, 4, 4, 4, 4, 5, 4, 4, 4, 4, 4, 4, 4, 4, 4), (4, 3, 4, 4, 4, 4, 4, 5, 4, 4, 4, 4, 4, 4, 4, 4),
    (4, 3, 4, 4, 4, 4, 4, 4, 5, 4, 4, 4, 4, 4, 4, 4), (5, 3, 4, 4, 4, 4, 4, 4, 4, 5, 4, 4, 4, 4, 4, 4),
    (5, 3, 4, 4, 4, 4, 4, 4, 4, 4, 5, 4, 4, 4, 4, 4), (5, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 4, 4, 4),
    (5, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 5, 4, 4), (5, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 5, 4),
    (5, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 5), (5, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5))
LEVEL8 = tuple(tuple(min(abs(n - r), 7) for r in range(16)) for n in range(16))


class Median5:
    """StreamingMedian5 de LASzip."""
    __slots__ = ('v', 'high')

    def __init__(self):
        self.v = [0, 0, 0, 0, 0]
        self.high = True

    def add(self, x):
        v = self.v
        if self.high:
            if x < v[2]:
                v[4] = v[3]
                v[3] = v[2]
                if x < v[0]:
                    v[2] = v[1]
                    v[1] = v[0]
                    v[0] = x
                elif x < v[1]:
                    v[2] = v[1]
                    v[1] = x
                else:
                    v[2] = x
            else:
                if x < v[3]:
                    v[4] = v[3]
                    v[3] = x
                else:
                    v[4] = x
                self.high = False
        else:
            if v[2] < x:
                v[0] = v[1]
                v[1] = v[2]
                if v[4] < x:
                    v[2] = v[3]
                    v[3] = v[4]
                    v[4] = x
                elif v[3] < x:
                    v[2] = v[3]
                    v[3] = x
                else:
                    v[2] = x
            else:
                if v[1] < x:
                    v[0] = v[1]
                    v[1] = x
                else:
                    v[0] = x
                self.high = True


class _Ctx14:
    """Contexte d'un canal de scanner : modèles et compresseurs (remis à neuf à chaque bloc), dernier point."""
    __slots__ = ('m_changed', 'm_scanner', 'm_n', 'm_r', 'm_r_same', 'ic_dx', 'ic_dy', 'ic_z', 'mx', 'my', 'last_z', 'm_cls', 'm_flags',
                 'x', 'y', 'z', 'r', 'n', 'cls', 'cflags', 'sdir', 'edge', 'gps_change')

    def __init__(self, dxy, dz, src):
        self.m_changed = [SymModel(128) for _ in range(8)]
        self.m_scanner = SymModel(3)
        self.m_n = {}
        self.m_r = {}
        self.m_r_same = SymModel(13)
        self.ic_dx = IC(dxy, 32, 2)
        self.ic_dy = IC(dxy, 32, 22)
        self.ic_z = IC(dz, 32, 20) if dz is not None else None
        self.mx = [Median5() for _ in range(12)]
        self.my = [Median5() for _ in range(12)]
        self.m_cls = {}
        self.m_flags = {}
        self.x, self.y, self.z, self.r, self.n, self.cls, self.cflags, self.sdir, self.edge = src
        self.last_z = [self.z] * 8
        self.gps_change = False

    def state(self):
        return (self.x, self.y, self.z, self.r, self.n, self.cls, self.cflags, self.sdir, self.edge)


def _decode_v3(data, off, n_total):
    """Points LAS 1.4 (POINT14 v3, en couches, par blocs) : couches XY/retours, Z, classe et drapeaux seulement."""
    X, Y, Z = array.array('i'), array.array('i'), array.array('i')
    C, F, RN = array.array('B'), array.array('B'), array.array('B')
    pos = off + 8                       # pointeur vers la table des blocs
    done = 0
    while done < n_total:
        x, y, z, _it, rnb, fb, cls, _ud, _sa, _ps, _g = struct.unpack_from('<iiiHBBBBhHd', data, pos)
        pos += 30
        count = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        sizes = struct.unpack_from('<9I', data, pos)
        pos += 36
        starts = []
        p = pos
        for s in sizes:
            starts.append(p)
            p += s
        nxt = p
        pad = b'\0' * 16
        dxy = Dec(data[starts[0]:starts[0] + sizes[0]] + pad, 0)
        dz = Dec(data[starts[1]:starts[1] + sizes[1]] + pad, 0) if sizes[1] else None
        dc = Dec(data[starts[2]:starts[2] + sizes[2]] + pad, 0) if sizes[2] else None
        df = Dec(data[starts[3]:starts[3] + sizes[3]] + pad, 0) if sizes[3] else None
        r0, n0 = rnb & 15, rnb >> 4
        cf0, ch0, sd0, ed0 = fb & 15, (fb >> 4) & 3, (fb >> 6) & 1, fb >> 7
        ctxs = [None, None, None, None]
        cur = ch0
        ctxs[cur] = _Ctx14(dxy, dz, (x, y, z, r0, n0, cls, cf0, sd0, ed0))
        X.append(x)
        Y.append(y)
        Z.append(z)
        C.append(cls)
        F.append(cf0)
        RN.append(rnb)
        sym = dxy.sym
        for _ in range(count - 1):
            c = ctxs[cur]
            lr, ln = c.r, c.n
            lpr = (1 if lr == 1 else 0) + (2 if lr >= ln else 0) + (4 if c.gps_change else 0)
            changed = sym(c.m_changed[lpr])
            if changed & 64:
                diff = sym(c.m_scanner)
                sc = (cur + diff + 1) % 4
                if ctxs[sc] is None:
                    ctxs[sc] = _Ctx14(dxy, dz, c.state())
                cur = sc
                c = ctxs[cur]
                lr, ln = c.r, c.n
            gpsc = 1 if changed & 16 else 0
            if changed & 4:
                m = c.m_n.get(ln)
                if m is None:
                    m = c.m_n[ln] = SymModel(16)
                n = sym(m)
                c.n = n
            else:
                n = ln
            cv = changed & 3
            if cv == 0:
                r = lr
            elif cv == 1:
                r = (lr + 1) % 16
            elif cv == 2:
                r = (lr + 15) % 16
            else:
                if gpsc:
                    m = c.m_r.get(lr)
                    if m is None:
                        m = c.m_r[lr] = SymModel(16)
                    r = sym(m)
                else:
                    r = (lr + sym(c.m_r_same) + 2) % 16
            c.r = r
            mm = MAP6[n][r]
            lv = LEVEL8[n][r]
            cpr = (2 if r == 1 else 0) + (1 if r >= n else 0)
            k = (mm << 1) | gpsc
            n1 = 1 if n == 1 else 0
            med = c.mx[k]
            d = c.ic_dx.decompress(med.v[2], n1)
            c.x = ((c.x + d + 0x80000000) & MASK) - 0x80000000
            med.add(d)
            med = c.my[k]
            kb = c.ic_dx.k
            d = c.ic_dy.decompress(med.v[2], n1 + ((kb & ~1) if kb < 20 else 20))
            c.y = ((c.y + d + 0x80000000) & MASK) - 0x80000000
            med.add(d)
            if dz is not None:
                kb = (c.ic_dx.k + c.ic_dy.k) // 2
                c.z = c.ic_z.decompress(c.last_z[lv], n1 + ((kb & ~1) if kb < 18 else 18))
                c.last_z[lv] = c.z
            if dc is not None:
                ccc = ((c.cls & 0x1F) << 1) + (1 if cpr == 3 else 0)
                m = c.m_cls.get(ccc)
                if m is None:
                    m = c.m_cls[ccc] = SymModel(256)
                c.cls = dc.sym(m)
            if df is not None:
                lf = (c.edge << 5) | (c.sdir << 4) | c.cflags
                m = c.m_flags.get(lf)
                if m is None:
                    m = c.m_flags[lf] = SymModel(64)
                f = df.sym(m)
                c.edge, c.sdir, c.cflags = (f >> 5) & 1, (f >> 4) & 1, f & 15
            X.append(c.x)
            Y.append(c.y)
            Z.append(c.z)
            C.append(c.cls)
            F.append(c.cflags)
            RN.append(c.r | (c.n << 4))
            c.gps_change = bool(gpsc)
        done += count
        pos = nxt
    return X, Y, Z, C, F, RN
