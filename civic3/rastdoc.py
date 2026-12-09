"""Lecture de rasters GeoTIFF catégoriels et sélection de cellules par un contour (bibliothèque standard).

- TIFF classique (petit ou grand boutiste), tuilé ou en bandes, une bande de 8 bits, sans compression, en DEFLATE
  (codes 8 et 32946) ou en LZW (code 5, itération 22), prédicteur horizontal accepté ; géoréférencement par ModelPixelScale + ModelTiepoint ou
  ModelTransformation ; nodata (tag 42113) et métadonnées GDAL (tag 42112) lues.
- Sélection des cellules par leur centre dans un polygone, avec la même règle de balayage que GDAL (all_touched=False) :
  centre de ligne y + 0,5, arêtes en intervalle semi-ouvert [y1, y2), intersections arrondies par floor(x + 0,5), cellules
  de floor(x1 + 0,5) à floor(x2 + 0,5) - 1, parité sur tous les anneaux de la géométrie, coordonnées passées en pixels par
  la géotransformation inverse.
- Aires géodésiques WGS84 : une cellule de longitude-latitude a pour aire (b²/2)·Δλ·(q(φ2) - q(φ1)) (latitude authalique) ;
  polygones vectoriels : excès sphérique sur la sphère authalique, arêtes en grands cercles.
"""
from __future__ import annotations

import math
import re
import struct
import sys
import zlib

_TYPES = {1: ('B', 1), 2: ('s', 1), 3: ('H', 2), 4: ('I', 4), 5: ('II', 8), 6: ('b', 1), 7: ('B', 1), 8: ('h', 2), 9: ('i', 4),
          11: ('f', 4), 12: ('d', 8), 16: ('Q', 8)}


class Tiff:
    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as fh:
            head = fh.read(8)
            if head[:2] not in (b'II', b'MM'):
                raise ValueError('pas un TIFF')
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(0)
            # en-tête et étiquettes seulement : les tuiles sont lues à la demande
            d = fh.read(min(size, 1 << 20))
            off = struct.unpack(('<' if head[:2] == b'II' else '>') + 'I', head[4:8])[0]
            if off + 2 > len(d):
                fh.seek(off)
                d = d + b'\x00' * (off - len(d)) + fh.read(1 << 16)
        self.data = d
        if d[:2] == b'II':
            self.bo = '<'
        elif d[:2] == b'MM':
            self.bo = '>'
        else:
            raise ValueError('pas un TIFF')
        if struct.unpack(self.bo + 'H', d[2:4])[0] != 42:
            raise ValueError('BigTIFF non pris en charge')
        off = struct.unpack(self.bo + 'I', d[4:8])[0]
        n = struct.unpack(self.bo + 'H', d[off:off + 2])[0]
        self.tags = {}
        for i in range(n):
            e = off + 2 + 12 * i
            tag, typ, cnt = struct.unpack(self.bo + 'HHI', d[e:e + 8])
            fmt, size = _TYPES.get(typ, ('B', 1))
            total = size * cnt
            raw = d[e + 8:e + 8 + total] if total <= 4 else d[struct.unpack(self.bo + 'I', d[e + 8:e + 12])[0]:][:total]
            if typ == 2:
                val = raw.rstrip(b'\x00').decode('latin-1')
            elif typ == 5:
                v = struct.unpack(self.bo + 'I' * (2 * cnt), raw)
                val = [v[k] / v[k + 1] if v[k + 1] else 0.0 for k in range(0, len(v), 2)]
            else:
                val = list(struct.unpack(self.bo + fmt * cnt, raw))
            self.tags[tag] = val
        t = self.tags
        self.width, self.height = t[256][0], t[257][0]
        self.bits = t.get(258, [1])[0]
        self.spp = t.get(277, [1])[0]
        self.compression = t.get(259, [1])[0]
        self.predictor = t.get(317, [1])[0]
        self.sfmt = t.get(339, [1])[0]
        codes = {(8, 1): 'B', (8, 2): 'b', (16, 1): 'H', (16, 2): 'h', (32, 1): 'I', (32, 2): 'i', (32, 3): 'f', (64, 3): 'd'}
        if self.spp != 1 or (self.bits, self.sfmt) not in codes:
            raise ValueError('seuls les rasters à une bande (entiers ou flottants) sont pris en charge')
        self.code, self.bpp = codes[(self.bits, self.sfmt)], self.bits // 8
        if self.bpp > 1 and t.get(317, [1])[0] != 1:
            raise ValueError('prédicteur non pris en charge pour ce type')
        if self.compression not in (1, 5, 8, 32946):
            raise ValueError(f'compression {self.compression} non prise en charge')
        if 322 in t:
            self.tw, self.th = t[322][0], t[323][0]
            self.offsets, self.counts = t[324], t[325]
        else:
            self.tw, self.th = self.width, t.get(278, [self.height])[0]
            self.offsets, self.counts = t[273], t[279]
        self.nodata = self.nodata_f = None
        if 42113 in t:
            try:
                self.nodata_f = float(t[42113].strip())
                self.nodata = int(self.nodata_f)
            except (ValueError, OverflowError):
                pass
        self.meta = {}
        if 42112 in t:
            for m in re.finditer(r'<Item name="([^"]+)"[^>]*>(.*?)</Item>', t[42112], re.S):
                self.meta[m.group(1)] = (m.group(2).replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
                                         .replace('&quot;', '"').replace('&#10;', '\n'))
        if 33550 in t and 33922 in t:
            sx, sy = t[33550][0], t[33550][1]
            i, j, _, x, y, _ = t[33922][:6]
            self.gt = (x - i * sx, sx, 0.0, y + j * sy, 0.0, -sy)
        elif 34264 in t:
            m = t[34264]
            self.gt = (m[3], m[0], m[1], m[7], m[4], m[5])
        else:
            raise ValueError('géoréférencement absent')
        self.datetime = t.get(306, '')

    def _block(self, k):
        with open(self.path, 'rb') as fh:
            fh.seek(self.offsets[k])
            raw = fh.read(self.counts[k])
        if self.compression in (8, 32946):
            raw = zlib.decompress(raw)
        elif self.compression == 5:
            raw = lzw_decode(raw)
        if self.predictor == 2:
            b = bytearray(raw)
            for r in range(0, len(b), self.tw):
                acc = 0
                for c in range(r, min(r + self.tw, len(b))):
                    acc = (acc + b[c]) & 255
                    b[c] = acc
            raw = bytes(b)
        return raw

    def bands(self):
        """Blocs de lignes : (première ligne, [octets de chaque ligne sur toute la largeur])."""
        across = -(-self.width // self.tw)
        down = -(-self.height // self.th)
        for br in range(down):
            rows = min(self.th, self.height - br * self.th)
            blocks = [self._block(br * across + bc) for bc in range(across)]
            out = []
            bp = self.bpp
            for r in range(rows):
                parts = []
                for bc, blk in enumerate(blocks):
                    w = min(self.tw, self.width - bc * self.tw)
                    parts.append(blk[r * self.tw * bp:(r * self.tw + w) * bp])
                out.append(b''.join(parts))
            yield br * self.th, out

    def values(self, row):
        """Valeurs numériques d'une ligne (tableau array) ; NaN conservés pour les flottants."""
        import array
        a = array.array(self.code)
        a.frombytes(row)
        if (self.bo == '>') != (sys.byteorder == 'big') and self.bpp > 1:
            a.byteswap()
        return a

    def bounds(self):
        x0, dx, _, y0, _, dy = self.gt
        return x0, y0 + dy * self.height, x0 + dx * self.width, y0


def lzw_decode(data):
    """Décompression LZW des TIFF (codes MSB d'abord, 9 à 12 bits, Clear = 256, EOI = 257, changement de largeur anticipé)."""
    data = bytes(data) + b'\x00\x00\x00\x00'
    nbits = (len(data) - 4) * 8
    tbl = [bytes((i,)) for i in range(256)] + [b'', b'']
    out = []
    app = out.append
    p, width, mask, nxt, prev = 0, 9, 511, 258, None
    while p + width <= nbits:
        i = p >> 3
        code = (((data[i] << 16) | (data[i + 1] << 8) | data[i + 2]) >> (24 - (p & 7) - width)) & mask
        p += width
        if code == 256:
            del tbl[258:]
            width, mask, nxt, prev = 9, 511, 258, None
            continue
        if code == 257:
            break
        if prev is None:
            if code >= nxt:
                raise ValueError('flux LZW invalide')
            prev = tbl[code]
            app(prev)
            continue
        if code < nxt:
            s = tbl[code]
            tbl.append(prev + s[:1])
        elif code == nxt:
            s = prev + prev[:1]
            tbl.append(s)
        else:
            raise ValueError('flux LZW invalide')
        app(s)
        nxt += 1
        prev = s
        if nxt + 1 >= 4096:
            width, mask = 12, 4095
        elif nxt + 1 >= 2048:
            width, mask = 12, 4095
        elif nxt + 1 >= 1024:
            width, mask = 11, 2047
        elif nxt + 1 >= 512:
            width, mask = 10, 1023
    return b''.join(out)


# ---------------------------------------------------------------- sélection des cellules par leur centre
def inv_gt(gt):
    if gt[2] == 0.0 and gt[4] == 0.0 and gt[1] != 0.0 and gt[5] != 0.0:
        return (-gt[0] / gt[1], 1.0 / gt[1], 0.0, -gt[3] / gt[5], 0.0, 1.0 / gt[5])
    det = gt[1] * gt[5] - gt[2] * gt[4]
    inv_det = 1.0 / det
    return (( gt[2] * gt[3] - gt[0] * gt[5]) * inv_det, gt[5] * inv_det, -gt[2] * inv_det,
            (-gt[1] * gt[3] + gt[0] * gt[4]) * inv_det, -gt[4] * inv_det, gt[1] * inv_det)


def rings_of(geom):
    t, co = geom.get('type'), geom.get('coordinates')
    polys = [co] if t == 'Polygon' else co if t == 'MultiPolygon' else []
    return [ring for poly in polys for ring in poly]


def spans(geom, gt, width, height):
    """{ligne: [(col_début, col_fin_exclue)]} des cellules dont le centre est dans la géométrie (règle GDAL)."""
    iv = inv_gt(gt)
    parts = []
    for ring in rings_of(geom):
        px = [iv[0] + p[0] * iv[1] + p[1] * iv[2] for p in ring]
        py = [iv[3] + p[0] * iv[4] + p[1] * iv[5] for p in ring]
        parts.append((px, py))
    if not parts:
        return {}
    allys = [y for _, py in parts for y in py]
    miny, maxy = max(0, int(min(allys))), min(height - 1, int(max(allys)))
    ints, horiz = {}, {}
    maxx = width - 1
    for px, py in parts:
        n = len(px)
        for i in range(n):
            j = n - 1 if i == 0 else i - 1          # arête (j -> i), anneau fermé sur lui-même comme dans GDAL
            y1, y2 = py[j], py[i]
            if y1 < y2:
                dx1, dx2 = px[j], px[i]
            elif y1 > y2:
                y1, y2 = y2, y1
                dx1, dx2 = px[i], px[j]
            else:
                # arête horizontale : remplie à part si elle va de droite à gauche et tombe sur un centre de ligne
                if px[j] > px[i] and y1 == math.floor(y1) + 0.5:
                    y = int(math.floor(y1))
                    if miny <= y <= maxy:
                        h1, h2 = int(math.floor(px[i] + 0.5)), int(math.floor(px[j] + 0.5))
                        if not (h1 > maxx or h2 <= 0):
                            horiz.setdefault(y, []).append((h1, h2))
                continue
            lo = max(miny, int(math.ceil(y1 - 0.5)))
            hi = min(maxy, int(math.ceil(y2 - 0.5)) - 1)
            for y in range(lo, hi + 1):
                dy = y + 0.5
                if dy < y2 and dy >= y1:
                    ints.setdefault(y, []).append(int(math.floor((dy - y1) * (dx2 - dx1) / (y2 - y1) + dx1 + 0.5)))
    out = {}
    for y in set(ints) | set(horiz):
        sp = []
        xs = sorted(ints.get(y, []))
        for k in range(0, len(xs) - 1, 2):
            if xs[k] <= maxx and xs[k + 1] > 0:
                sp.append((max(0, xs[k]), min(width, xs[k + 1])))
        for h1, h2 in horiz.get(y, []):
            sp.append((max(0, h1), min(width, h2)))
        sp = [s for s in sp if s[1] > s[0]]
        sp.sort()
        merged = []
        for a, b in sp:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        if merged:
            out[y] = merged
    return out


# ---------------------------------------------------------------- aires WGS84
A_WGS84, F_WGS84 = 6378137.0, 1 / 298.257223563
E2 = F_WGS84 * (2 - F_WGS84)
E = math.sqrt(E2)
B_WGS84 = A_WGS84 * (1 - F_WGS84)


def _q(phi):
    s = math.sin(phi)
    return s / (1 - E2 * s * s) + math.log((1 + E * s) / (1 - E * s)) / (2 * E)


def cell_area(lat1, lat2, dlon):
    """Aire géodésique (m²) d'une cellule entre deux parallèles et deux méridiens (degrés)."""
    return abs(B_WGS84 ** 2 / 2 * math.radians(dlon) * (_q(math.radians(lat2)) - _q(math.radians(lat1))))


_QP = _q(math.pi / 2)
R_AUTH2 = B_WGS84 ** 2 / 2 * _QP          # rayon authalique au carré


def _beta(lat):
    return math.asin(max(-1.0, min(1.0, _q(math.radians(lat)) / _QP)))


def ring_area(ring):
    """Aire (m², signée) d'un anneau lon/lat dont les arêtes sont des géodésiques, sur la sphère authalique."""
    s = 0.0
    pts = ring if ring[0] != ring[-1] else ring[:-1]
    n = len(pts)
    for i in range(n):
        lon1, lat1 = pts[i][0], pts[i][1]
        lon2, lat2 = pts[(i + 1) % n][0], pts[(i + 1) % n][1]
        dl = math.radians(lon2 - lon1)
        t1, t2 = math.tan(_beta(lat1) / 2), math.tan(_beta(lat2) / 2)
        s += 2 * math.atan2(math.tan(dl / 2) * (t1 + t2), 1 + t1 * t2)
    return s * R_AUTH2


def geom_area(geom):
    t, co = geom.get('type'), geom.get('coordinates')
    polys = [co] if t == 'Polygon' else co if t == 'MultiPolygon' else []
    tot = 0.0
    for poly in polys:
        tot += abs(ring_area(poly[0])) - sum(abs(ring_area(h)) for h in poly[1:])
    return tot


def clip_ring(ring, xmin, ymin, xmax, ymax):
    """Anneau découpé par un rectangle (Sutherland-Hodgman) ; les points d'entrée et de sortie sont exacts."""
    def clip(pts, inside, cut):
        out = []
        if not pts:
            return out
        prev = pts[-1]
        for cur in pts:
            if inside(cur):
                if not inside(prev):
                    out.append(cut(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cut(prev, cur))
            prev = cur
        return out

    def at_x(x):
        return lambda p, q: (x, p[1] + (q[1] - p[1]) * (x - p[0]) / (q[0] - p[0]))

    def at_y(y):
        return lambda p, q: (p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]), y)

    pts = [tuple(p[:2]) for p in (ring[:-1] if ring[0] == ring[-1] else ring)]
    pts = clip(pts, lambda p: p[0] >= xmin, at_x(xmin))
    pts = clip(pts, lambda p: p[0] <= xmax, at_x(xmax))
    pts = clip(pts, lambda p: p[1] >= ymin, at_y(ymin))
    pts = clip(pts, lambda p: p[1] <= ymax, at_y(ymax))
    return pts


# ---------------------------------------------------------------- comptages par classe
def _row_area(gt, y):
    x0, dx, _, y0, _, dy = gt
    return cell_area(y0 + y * dy, y0 + (y + 1) * dy, dx)


def class_stats(T, sp):
    """{valeur: [cellules, aire m²]} des cellules retenues ({ligne: [(c0, c1)]}), nodata compris sous sa propre valeur."""
    from collections import Counter
    out = {}
    for r0, rows in T.bands():
        for k, row in enumerate(rows):
            ss = sp.get(r0 + k)
            if not ss:
                continue
            cnt = Counter()
            for a, b in ss:
                cnt.update(row[a:b])
            ca = _row_area(T.gt, r0 + k)
            for v, c in cnt.items():
                e = out.setdefault(v, [0, 0.0])
                e[0] += c
                e[1] += c * ca
    return out


def pair_stats(T1, T2, sp):
    """{(valeur 1, valeur 2): [cellules, aire m²]} cellule par cellule sur deux rasters de même grille."""
    from collections import Counter
    out = {}
    g1, g2 = T1.bands(), T2.bands()
    for (r0, rows1), (r0b, rows2) in zip(g1, g2):
        if r0 != r0b:
            raise ValueError('grilles différentes')
        for k, (ra, rb) in enumerate(zip(rows1, rows2)):
            ss = sp.get(r0 + k)
            if not ss:
                continue
            seen = set()
            for a, b in ss:
                seen |= set(ra[a:b]) | set(rb[a:b])
            idx = sorted(seen)
            if len(idx) > 16:
                raise ValueError('trop de valeurs distinctes')
            tab = bytearray(256)
            for i, v in enumerate(idx):
                tab[v] = i
            tab = bytes(tab)
            cnt = Counter()
            for a, b in ss:
                n = b - a
                x = int.from_bytes(ra[a:b].translate(tab), 'little') * 16 + int.from_bytes(rb[a:b].translate(tab), 'little')
                cnt.update(x.to_bytes(n, 'little'))
            ca = _row_area(T1.gt, r0 + k)
            for code, c in cnt.items():
                key = (idx[code >> 4], idx[code & 15])
                e = out.setdefault(key, [0, 0.0])
                e[0] += c
                e[1] += c * ca
    return out
