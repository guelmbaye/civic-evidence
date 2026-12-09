"""Lecture d'un fichier IFC (STEP physique, ISO 10303-21) en bibliothèque standard : entités, attributs typés, chaînes
décodées (\\X2\\ … \\X0\\, \\X\\hh, \\S\\c), unités SI, jeux de propriétés et de quantités par objet, agrégations et contenances,
placements locaux composés en coordonnées monde, faces des BRep à facettes en coordonnées monde.
"""
from __future__ import annotations

import math
import re


class Ref(int):
    pass


def decode_str(s: str) -> str:
    s = s.replace("''", "'")

    def x2(m):
        h = m.group(1)
        return ''.join(chr(int(h[k:k + 4], 16)) for k in range(0, len(h), 4))
    s = re.sub(r'\\X2\\([0-9A-Fa-f]+)\\X0\\', x2, s)
    s = re.sub(r'\\X\\([0-9A-Fa-f]{2})', lambda m: bytes([int(m.group(1), 16)]).decode('latin-1'), s)
    s = re.sub(r'\\S\\(.)', lambda m: chr(ord(m.group(1)) + 128), s)
    return s


_TOK = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<ref>#\d+)|(?P<enum>\.[A-Z0-9_]+\.)|(?P<num>[+-]?(?:\d+\.?\d*(?:[Ee][+-]?\d+)?|\.\d+(?:[Ee][+-]?\d+)?))"
                  r"|(?P<typ>[A-Z][A-Z0-9_]*)\(|(?P<open>\()|(?P<close>\))|(?P<comma>,)|(?P<null>\$)|(?P<star>\*))")


def parse_args(s: str):
    """Liste des attributs d'une entité : chaînes, Ref, énumérations ('.X.'), nombres, None, listes, valeurs typées (type, valeur)."""
    pos, stack, cur = 0, [], []
    typed = []
    n = len(s)
    while pos < n:
        m = _TOK.match(s, pos)
        if not m:
            pos += 1
            continue
        pos = m.end()
        k = m.lastgroup
        if k == 'str':
            cur.append(decode_str(m.group('str')[1:-1]))
        elif k == 'ref':
            cur.append(Ref(int(m.group('ref')[1:])))
        elif k == 'enum':
            cur.append(m.group('enum'))
        elif k == 'num':
            t = m.group('num')
            cur.append(float(t) if any(c in t for c in '.Ee') else int(t))
        elif k == 'typ':
            stack.append(cur)
            typed.append(m.group('typ'))
            cur = []
        elif k == 'open':
            stack.append(cur)
            typed.append(None)
            cur = []
        elif k == 'close':
            done = cur
            cur = stack.pop()
            t = typed.pop()
            cur.append((t, done[0] if len(done) == 1 else done) if t else done)
        elif k in ('null', 'star'):
            cur.append(None)
    return cur


class IFC:
    def __init__(self, path):
        raw = path.read_bytes().decode('latin-1')
        self.schema = (re.findall(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", raw) or [''])[0]
        self.raw = {}
        self.types = {}
        body = raw[raw.find('DATA;') + 5: raw.rfind('ENDSEC;')]
        for m in re.finditer(r'#(\d+)\s*=\s*([A-Z0-9_]+)\s*\((.*?)\)\s*;\s*(?=#\d+\s*=|$)', body, re.S):
            i = int(m.group(1))
            self.raw[i] = m.group(3)
            self.types[i] = m.group(2)
        self._cache = {}
        self.by_type = {}
        for i, t in self.types.items():
            self.by_type.setdefault(t, []).append(i)
        self._psets = None
        self._world = {}

    def get(self, i):
        if i not in self._cache:
            self._cache[i] = parse_args(self.raw[i])
        return self._cache[i]

    def of(self, t):
        return self.by_type.get(t, [])

    # ---- unités
    def units(self):
        out = {}
        for i in self.of('IFCSIUNIT'):
            a = self.get(i)
            out.setdefault(a[1].strip('.'), ((a[2] or '').strip('.') or None, a[3].strip('.')))
        return out

    def length_scale(self):
        pre, name = self.units().get('LENGTHUNIT', (None, 'METRE'))
        return {'MILLI': 1e-3, 'CENTI': 1e-2, 'DECI': 1e-1, None: 1.0, 'KILO': 1e3}.get(pre, 1.0)

    # ---- propriétés
    def psets(self):
        """{objet: {nom du jeu: {propriété: valeur}}} pour les IfcPropertySet et IfcElementQuantity reliés."""
        if self._psets is None:
            out = {}
            for i in self.of('IFCRELDEFINESBYPROPERTIES'):
                a = self.get(i)
                objs, pd = a[4], a[5]
                if not isinstance(pd, Ref) or self.types.get(pd) not in ('IFCPROPERTYSET', 'IFCELEMENTQUANTITY'):
                    continue
                pa = self.get(pd)
                name = pa[2]
                props = {}
                for r in (pa[4] if self.types[pd] == 'IFCPROPERTYSET' else pa[5]) or []:
                    t = self.types.get(r)
                    v = self.get(r)
                    if t == 'IFCPROPERTYSINGLEVALUE':
                        nv = v[2]
                        props[v[0]] = (nv[0], nv[1]) if isinstance(nv, tuple) else (None, nv)
                    elif t and t.startswith('IFCQUANTITY'):
                        props[v[0]] = (t, v[3])
                for o in objs or []:
                    out.setdefault(int(o), {})[name] = props
            self._psets = out
        return self._psets

    def prop(self, obj, pset, name, default=None):
        p = self.psets().get(obj, {}).get(pset, {}).get(name)
        return p[1] if p else default

    def prop_any(self, obj, name_pat):
        for ps, props in self.psets().get(obj, {}).items():
            for k, v in props.items():
                if re.search(name_pat, k):
                    return ps, k, v
        return None

    # ---- relations
    def aggregated(self, parent):
        out = []
        for i in self.of('IFCRELAGGREGATES'):
            a = self.get(i)
            if a[4] == parent:
                out += [int(x) for x in a[5]]
        return out

    def contained(self, parent):
        out = []
        for i in self.of('IFCRELCONTAINEDINSPATIALSTRUCTURE'):
            a = self.get(i)
            if a[5] == parent:
                out += [int(x) for x in a[4]]
        return out

    # ---- placements
    def axis_matrix(self, ap):
        a = self.get(ap)
        loc = self.get(a[0])[0]
        loc = list(loc) + [0.0] * (3 - len(loc))
        z = self.get(a[1])[0] if len(a) > 1 and a[1] else [0.0, 0.0, 1.0]
        x = self.get(a[2])[0] if len(a) > 2 and a[2] else [1.0, 0.0, 0.0]
        z = _norm(z)
        d = sum(x[k] * z[k] for k in range(3))
        x = _norm([x[k] - d * z[k] for k in range(3)])
        y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
        return [[x[0], y[0], z[0], loc[0]], [x[1], y[1], z[1], loc[1]], [x[2], y[2], z[2], loc[2]], [0, 0, 0, 1]]

    def world(self, lp):
        """Matrice monde d'un IfcLocalPlacement (composition des PlacementRelTo)."""
        if lp is None:
            return _I()
        if lp not in self._world:
            a = self.get(lp)
            parent = self.world(a[0]) if a[0] else _I()
            self._world[lp] = _mm(parent, self.axis_matrix(a[1]))
        return self._world[lp]

    def body_faces(self, prod):
        """Faces (listes de boucles, la première extérieure) du BRep « Body » d'un produit, en coordonnées monde (unités du fichier)."""
        a = self.get(prod)
        M = self.world(a[5])
        rep = a[6]
        if not rep:
            return []
        faces = []
        for sr in self.get(rep)[2]:
            s = self.get(sr)
            if s[1] != 'Body':
                continue
            for it in s[3]:
                if self.types[it] not in ('IFCFACETEDBREP',):
                    continue
                shell = self.get(it)[0]
                for f in self.get(shell)[0]:
                    loops = []
                    for b in self.get(f)[0]:
                        ba = self.get(b)
                        pts = [self.get(p)[0] for p in self.get(ba[0])[0]]
                        if ba[1] == '.F.':
                            pts = pts[::-1]
                        pts = [_apply(M, p) for p in pts]
                        loops.append((self.types[b] == 'IFCFACEOUTERBOUND', pts))
                    loops.sort(key=lambda lp: not lp[0])
                    faces.append([p for _, p in loops])
        return faces


def _norm(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def _I():
    return [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


def _mm(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _apply(M, p):
    p = list(p) + [0.0] * (3 - len(p))
    return tuple(M[i][0] * p[0] + M[i][1] * p[1] + M[i][2] * p[2] + M[i][3] for i in range(3))


# ---------------------------------------------------------------- géométrie plane
def normal(loop):
    nx = ny = nz = 0.0
    n = len(loop)
    for k in range(n):
        x1, y1, z1 = loop[k]
        x2, y2, z2 = loop[(k + 1) % n]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return nx, ny, nz


def area2d(pts):
    s = 0.0
    n = len(pts)
    x0, y0 = pts[0][0], pts[0][1]
    for k in range(n):
        x1, y1 = pts[k][0] - x0, pts[k][1] - y0
        x2, y2 = pts[(k + 1) % n][0] - x0, pts[(k + 1) % n][1] - y0
        s += x1 * y2 - x2 * y1
    return s / 2.0


def footprint(faces, eps=1e-9):
    """Projection XY du solide : faces tournées vers le haut (n_z > 0), aire signée par boucle (les trous retranchés).
    Exact pour un solide traversé une seule fois par toute verticale. Rend (aire haut, aire bas, polygones du haut)."""
    up, down, polys = 0.0, 0.0, []
    for f in faces:
        nz = normal(f[0])[2]
        tot = sum(abs(area2d(lp)) * (1 if k == 0 else -1) for k, lp in enumerate(f))
        if nz > eps * max(1.0, abs(tot)):
            up += tot
            polys.append(f)
        elif nz < -eps * max(1.0, abs(tot)):
            down += tot
    return up, down, polys


def seg_dist(p, q, a, b):
    """Distance minimale entre les segments plans pq et ab."""
    def d_pt_seg(c, u, v):
        ux, uy = v[0] - u[0], v[1] - u[1]
        L = ux * ux + uy * uy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((c[0] - u[0]) * ux + (c[1] - u[1]) * uy) / L))
        return math.hypot(c[0] - (u[0] + t * ux), c[1] - (u[1] + t * uy))

    def cross(o, a_, b_):
        return (a_[0] - o[0]) * (b_[1] - o[1]) - (a_[1] - o[1]) * (b_[0] - o[0])
    d1, d2, d3, d4 = cross(p, q, a), cross(p, q, b), cross(a, b, p), cross(a, b, q)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return 0.0
    return min(d_pt_seg(p, a, b), d_pt_seg(q, a, b), d_pt_seg(a, p, q), d_pt_seg(b, p, q))


def point_in(pt, poly):
    x, y = pt[0], pt[1]
    inside = False
    n = len(poly)
    for k in range(n):
        x1, y1 = poly[k][0], poly[k][1]
        x2, y2 = poly[(k + 1) % n][0], poly[(k + 1) % n][1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def poly_distance(A, B):
    """Distance plane minimale entre deux ensembles de polygones (0 s'ils se touchent ou se recouvrent)."""
    best = float('inf')
    for fa in A:
        for fb in B:
            pa, pb = fa[0], fb[0]
            if point_in(pa[0], pb) or point_in(pb[0], pa):
                return 0.0
            for i in range(len(pa)):
                for j in range(len(pb)):
                    d = seg_dist(pa[i], pa[(i + 1) % len(pa)], pb[j], pb[(j + 1) % len(pb)])
                    if d < best:
                        best = d
    return best
