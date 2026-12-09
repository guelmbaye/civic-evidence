"""Contrôles sans modèle du décodeur LAZ en couches (LAS 1.4, POINT14 v3) et des outils LiDAR sur les points
(itération 24). Les points synthétiques sont produits ici (générateur déterministe) ; le fichier LAZ intégré plus bas a été
compressé une fois pour toutes par lazrs (implémentation Rust indépendante de LASzip), en blocs de 3 000 points, à partir
de ces mêmes points : le décodeur doit les retrouver à l'identique. Chemins parcourus : quatre canaux de scanner (contextes
créés en cours de bloc), retours sautés (même temps GPS), nombre de retours jusqu'à 15, bloc à couches classe et
drapeaux vides, drapeau withheld, classes 1/2/5/7/9/18/20. Outils : filtrage withheld + classes de bruit, Z min/max d'une
classe en mètres, premiers et derniers retours comptés une fois, classe non végétale. Cas négatifs : classe définie comme
végétation (pas de « No: »), tuile sans WKT (non couverte).
  python civic3\\selftest_iter24.py
"""
from __future__ import annotations

import base64
import csv
import hashlib
import json
import random
import struct
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_lidar  # noqa: E402
import lazdoc  # noqa: E402
import run  # noqa: E402

RESULTS = []
CHUNK = 3000
SCALE = 0.01
WKT = ('COMPD_CS["Test Grid (ftUS) + Test height (ftUS)",PROJCS["Test Grid (ftUS)",GEOGCS["NAD83",DATUM["NAD83",SPHEROID["GRS 1980",6378137,298.257222101]],'
       'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Lambert_Conformal_Conic_2SP"],UNIT["US survey foot",0.3048006096012192,'
       'AUTHORITY["EPSG","9003"]],AUTHORITY["EPSG","2285"]],VERT_CS["Test height (ftUS)",VERT_DATUM["Test vertical datum",2005],'
       'UNIT["US survey foot",0.3048006096012192,AUTHORITY["EPSG","9003"]],AUTHORITY["EPSG","6360"]]]')


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def synth14(n=7000):
    """Points (X, Y, Z, intensité, r, n, drapeaux, canal, sens, bord, classe, données, angle, source, temps GPS)."""
    rng = random.Random(24)
    pts = []
    x, y, g = 1_000_000, 2_000_000, 1.0e8
    while len(pts) < n:
        nret = rng.choice((1, 1, 1, 2, 2, 3, 4, 5)) if rng.random() > 0.03 else rng.choice((9, 15))
        ch = rng.choice((0, 0, 0, 1, 1, 2, 3))
        g += rng.choice((0.0001, 0.00015, 0.0002, 0.01))
        x += rng.randrange(-300, 301)
        y += rng.randrange(-300, 301)
        sd, ed = rng.randrange(2), int(rng.random() < 0.05)
        rets = list(range(1, nret + 1))
        if nret > 2 and rng.random() < 0.15:
            del rets[1]                                  # retour sauté : saut de 2 au même temps GPS
        for r in rets:
            if len(pts) >= 2 * CHUNK:               # bloc 3 : classe, Z et drapeaux constants -> couches vides
                pts.append((x, y, 5000, 100, r, nret, 0, ch, 0, 0, 9, 0, 0, 1, g))
                continue
            if r == nret and rng.random() < 0.5:
                cls = 2
            else:
                cls = rng.choice((1, 1, 1, 5, 9, 20, 7, 18))
            w = cls in (7, 18) or rng.random() < 0.03
            fl = (4 if w else 0) | (1 if rng.random() < 0.02 else 0)
            z = {2: rng.randrange(400, 3200), 7: rng.randrange(-90000, -1000), 18: rng.randrange(80000, 90000)}.get(cls, rng.randrange(400, 9000))
            pts.append((x + rng.randrange(-20, 21), y + rng.randrange(-20, 21), z, rng.randrange(0, 3000), r, nret, fl, ch, sd, ed, cls,
                        rng.randrange(0, 4), rng.randrange(-300, 301), 7 + ch, g))
    return pts[:n]


def pack14(p):
    x, y, z, it, r, n, fl, ch, sd, ed, cls, ud, sa, ps, g = p
    return struct.pack('<iiiHBBBBhHd', x, y, z, it, r | (n << 4), fl | (ch << 4) | (sd << 6) | (ed << 7), cls, ud, sa, ps, g)


def header14(pts, laszip_vlr, wkt=WKT):
    vlrs = b''
    nv = 0
    if wkt:
        body = wkt.encode() + b'\0'
        vlrs += struct.pack('<H16sHH32s', 0, b'LASF_Projection', 2112, len(body), b'WKT') + body
        nv += 1
    vlrs += struct.pack('<H16sHH32s', 0, b'laszip encoded', 22204, len(laszip_vlr), b'lazrs') + laszip_vlr
    nv += 1
    h = bytearray(375)
    h[0:4] = b'LASF'
    struct.pack_into('<H', h, 6, 0x11 if wkt else 0x01)
    h[24], h[25] = 1, 4
    struct.pack_into('<HH', h, 90, 100, 2021)
    struct.pack_into('<HII', h, 94, 375, 375 + len(vlrs), nv)
    h[104] = 6 | 0x80
    struct.pack_into('<HI', h, 105, 30, 0)
    struct.pack_into('<3d3d', h, 131, SCALE, SCALE, SCALE, 0.0, 0.0, 0.0)
    xs, ys, zs = [p[0] * SCALE for p in pts], [p[1] * SCALE for p in pts], [p[2] * SCALE for p in pts]
    struct.pack_into('<6d', h, 179, max(xs), min(xs), max(ys), min(ys), max(zs), min(zs))
    struct.pack_into('<Q', h, 247, len(pts))
    by = [0] * 15
    for p in pts:
        if 1 <= p[4] <= 15:
            by[p[4] - 1] += 1
    struct.pack_into('<15Q', h, 255, *by)
    return bytes(h) + vlrs


# LAZ 1.4 compressé par lazrs (blocs de 3 000 points) à partir de synth14() ; voir l'en-tête du module
LAZ14_B64 = (
    'TEFTRgAAEQAAAAAAAAAAAAAAAAAAAAAAAQQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
    'ZADlB3cBAQQAAAIAAACGHgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB7FK5H4XqEP3sUrkfheoQ/exSuR+F6hD8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA+'
    'CtejMJHDQArXo3C98MJAUrgehRuU00AVrkfhynXTQHsUrkfhHIxAXI/C9SgSjMAAAAAAAAAAAAAAAAAAAAAAAAAAAFgbAAAAAAAAiwoAAAAAAAAaBgAAAAAA'
    'ABkEAAAAAAAA1wIAAAAAAACRAQAAAAAAAE8AAAAAAAAATwAAAAAAAABPAAAAAAAAAE8AAAAAAAAAKQAAAAAAAAApAAAAAAAAACkAAAAAAAAAKQAAAAAAAAAp'
    'AAAAAAAAACkAAAAAAAAAAABMQVNGX1Byb2plY3Rpb24AQAj2AVdLVAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQ09NUERfQ1NbIlRlc3QgR3JpZCAo'
    'ZnRVUykgKyBUZXN0IGhlaWdodCAoZnRVUykiLFBST0pDU1siVGVzdCBHcmlkIChmdFVTKSIsR0VPR0NTWyJOQUQ4MyIsREFUVU1bIk5BRDgzIixTUEhFUk9J'
    'RFsiR1JTIDE5ODAiLDYzNzgxMzcsMjk4LjI1NzIyMjEwMV1dLFBSSU1FTVsiR3JlZW53aWNoIiwwXSxVTklUWyJkZWdyZWUiLDAuMDE3NDUzMjkyNTE5OTQz'
    'M11dLFBST0pFQ1RJT05bIkxhbWJlcnRfQ29uZm9ybWFsX0NvbmljXzJTUCJdLFVOSVRbIlVTIHN1cnZleSBmb290IiwwLjMwNDgwMDYwOTYwMTIxOTIsQVVU'
    'SE9SSVRZWyJFUFNHIiwiOTAwMyJdXSxBVVRIT1JJVFlbIkVQU0ciLCIyMjg1Il1dLFZFUlRfQ1NbIlRlc3QgaGVpZ2h0IChmdFVTKSIsVkVSVF9EQVRVTVsi'
    'VGVzdCB2ZXJ0aWNhbCBkYXR1bSIsMjAwNV0sVU5JVFsiVVMgc3VydmV5IGZvb3QiLDAuMzA0ODAwNjA5NjAxMjE5MixBVVRIT1JJVFlbIkVQU0ciLCI5MDAz'
    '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'
    '4JreMT7y/QoQ1/tkkXVKan+MGYnYHUy3XS6IJe6U2zeK+qKkr0lJfnILxPgVyChRC65WeP2Kf5Te8v9DeXmjYHv/RA+hxQ6HAw94cjQKEDYI/Sk0nLtN0Y3/'
    'zS3e3sYt17Wi2uOTqzyE2PoKBwmOVWinLmbabI7X7h+HcB+Vbgf6lbe+46/agE+2jhFya5c5KPEIcgfrtQWprt13+mYPG1kn2qs9hE0uu5bHhcxBroACk+v1'
    'HGrjZuAoV+eoCN84dTtLYmFxWvVK/pLacwAAAEAAEDr78812ABADE55787686J7c714AAA/+AABADD57734ABAGEz6853AB0767534A/+AAA/+BA9+BA+DD5'
    '734BACA3+ED777738D7777875734AAAAAAAAFD577//43yz6757787548B7778757787534AAA/+BACD87587587534D/4ED39D57777876757734/+AA//F'
    'B24LLlr/4EA3+ED886557777788523+/+BACD77734EE32FD68557875787578767685538E75743/ACD734CBfC15QrrcwAAADCkipG/M7XK1ShlLB40nN1'
    'YBlploAAZj/CYCAPLvyiLcknttsu4G91RO0ktZi9wCtzDhk1Rk012Zigtwi42MSHUog0ABePNEX2U4zMO8ngorApUAAfYIG+BFYAAFsi4Tk/olEZRcsgqAqq'
    '6VkUbXfhatKSGwv8l3AUVthtNh0VlR3mTdrQuAjlwLf6vRm0A1S1+V1k5XiC2xM5fvONUAAAfcbhBIFzWBCNaCJ1VeW92iYPNKNVocVNaP5epvEEgDgAViGp'
    'PcJfy/im32F+SQAAaA371O3jp85vR1Aj+uHhoI1OAiAmRetMPFtfoKkWDPqq/s5NSYy6qWkzF3xr1B/kSaAG20EgmbaWpyGmtgsKowsAXzvS3Ilpm7D1JlY6'
    'f6dfR2UbjHZOVUu8e8K+wG1Q725xAOeWSg6B1r0sPms429jA3ziUj3l7Vx2Ivro8H1cs3d1jge0CZuED/mKG+qFjS8ncnxtgpT95V64X7YMJtTCLbhUEKeHT'
    'OXu+d6hQ7tn6k/lQyQoyQoySIWq61/+3RgAhgAWWpU47NVW0PyqrWK44HuYlQZl0ZHkaV7h73sV0F13SOCcRYcyjac4Rjo4fEoDh5GqHJuyqAKpYT85RKIm7'
    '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'
    'DkvVdZ5poPRdiu7eSCyQrhyKPQGFBDHfgdLm/JCNGYZ9ovclA9biPgR1eOFZGxiw3I+DEfau9GidMMIe99kfvHgtbh6RTlH9x2Fyak0tiIP4naWlYq//LcDq'
    'ejrUb/IaQd5Hl4T7KYiGHTOKECXkBNGkn9kUOTvJ/YTm7m+WY3BrZrWnr7A8YlegyGOc6umr7fBcvoYfXgIVnhj9cAyu9iNk/JUQ/TEnEl5xjobNvIUKJ3Oe'
    'EVOf9HjvhpRhAnY5nQiWc7e0SL9QUeffU0LPZWFiYchWVCSq5/BFAAAAAgEBAoH+foABAQCBgID/fwIBAP9/AgD/AIABgQABf38AAgAAAgGB/wGDAX6AgAH/'
    '/oMCAYEBggB+fwICAf//gX+AAQKBf4EBf/8Cf/6AAAIBAf+Agf///4GC/wCCAAIAfn+BAf+CAf6BAAECAQEBAgH+gYEBgoGAf4IAgIGCAgF/f4GCf/+BgIEB'
    'gf8AgQD/ggAAf/8DAwF+foACAwIBfoGAAIACAgF+/4ACgQCBgQIA/n8DAAGA/4GBfwAAAIMBgYABgICBf/8BgwD/fwCCAn7/gv9/gQJ/f3//ggIBAgABgn+A'
    'goIAfn8BAgCB/4CCAf/+gIABgQAAgn+AggEBAP//AYD+/4ACAf8CAf6CAf6AAP+CgQGBgIH+/oEAAn/+gv/+gAMBAIKAAH+CAwCBf/5/gQIBfv8DAwCBggF/'
    'f4GBf/8Bf/8DAwB/ggGBggF/foCBAYB/AIAAgwB+f4EhgXSJ0+B+AD0TgpYWGzuSo7bBgCACVKABn3QBoRN2by4AAM+8by+fdZ90ANCJu6HjRUB9I7S8JZb4'
    'dmHI0UkZ1Q7uXCajuVB7PcrX1h5myBIYwKnFE5cluOq9KpXRXjJp94qTLBQFr2UKzbR7YtSyFQWUFjCsinBUgD60IcjQJn+4u5L8AMmX5Al7otHu4umDfain'
    'Z7S+MbGvhGNjXwB0EZy6um4+4XCcFxPoPpNHAwAH1Qu/gAEwdZN794fE7RNazn4umcpu7blukaQrlFamdUvIIQjO9xLgQyOI5mdbwWwMrXGysrwUtvlU+IU2'
    'IXBvmCng7lFDX/z8rczd/8jYviimm60dWsU3FC7j5a/yYJzxwH34F7jtIs2RB/2iUk5Gd/XRkwB2fqQUzhewj6KoQKWKCQp6AJB6U/9m2sAmwsYkCCYghsHA'
    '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'
    'iH58iAiCj36KAP0IA4B9goGGhA2GfgB+hn/8gYCBAIATkXf4ARN//QiOfXgAAYCBAYARE3f4AYAEAI+BeQETAAgRd/kIgASBfYYABZGPePcBAYARCHgNgIsA'
    'igF9EwOJ/X0AfoZ//YaBhYgCfI6EiQSJEHj+//yBk3/4AIEBgQgH/Y+GB/18EYZ4AJF+gBGEfg+QfP0QfngRAAAAgoF9gQaRDn37/n6AEYF5AREF+P6AABOE'
    'dv+AhAB/gYYAA4h+gpEFiQJ5EJL/Cf2IBAkCgAJ9f5EICQ199/2AgIaIjnyLEXcJBnwOfngTk372/YCAAICAgYGEERF7+v+PgQkAAACAhn5+gYYA/YQGfn6A'
    'iASPf3cIBnx+hJD/fAERf/8GfY6S+AoBeAgBAn/+hIAGiHx9hoEOgAsEdv+GgRCF/Q5+eAQAfoSAfpORdvgAgIGGgAOIhY2AeAKGgpB+ewGPhf39hYh8fYGG'
    'Bf2QgHgAhAB+gYCGE314CIYNfXkBkP/+AX2IAH2TgAoEeASBAYX+fYGIgQSRAngDkX15AYAGBoN9foCAAIaBjof+BIONgYr/dxEAiRF3+QGBA///iH/8kYiK'
    '/HgBhBL+iAZ3/YCRiIj8gACNgIAAgoB9hoF+gQAEAIaEfX6GAH2Gk354AAQRfnwRhn4AgX5+kYB5E3/4AIEBhAD/gAABhH//k4AIE3j3EwB3AICBkZEI+AsB'
    'dwAEgH6AkYB4CIGNkvf/EYSLAHcCkX54AIGBh//8gICAiIZ8joZ4/pMACAiLDXb4AICGgX6AAAGGgAOEkIZ3/IYIhX19gAYRjoj9+AWAj4R+/n2AiAiEgHyR'
    'k3cIAYsECBF4/xMPevb+hIB+hJGRiPb4AJORfwkNd/wEhoZ8fISAfoCAkYB+AJCGfP1+gYEIEQ14+AAGkYN3/YGBgQABEYYAA31+gAAAgICTgHsGhI59eAaG'
    'fZCEfQZ9fIiGgn2QgX8EAI9+fgGFgACAfpGId/yRgXkQ//gAgYSIBIR9fJGBeRD//BN/fQQBf4aAD4B3E4B4EYD5A//+gIGAgQSS/3cABoh9fYiD/ZGA+wYC'
    'hX6EgI+BdwABk5D6+P6AE4F4ABEIeQ+Q/v/8fICBgYQH/3yTBnb+gJEAeACBgJMEd/6GAYOGEH17E4Z9AIOCfn6RBIsRigoJ/v8AgH+Gf/yRgXgBCJD8eQGA'
    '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'
    'GzXqUegJWJUjCHVXPLZiUOccVx4sEG/4LuGDlpx8P8x0ATfdGH2k+vx5Jk1evhNH5oKVQyVIAEwAAAACAQD/fwECAIEAgf9/ggF//wGAAgEAgn//f4CAAYIB'
    'AAECgP6AAQKBfoADAH9/gIIAggJ/foCC/3+AAn//gAKCAIAAAYJ/AIEBAoEBgf9/goJ+foIB//8CggGB/oGB/n8BAwB/gH+BggEB/wCB/wADAn6AgwABf36C'
    'Av8BgAGBAX9+gwH/gAKBgID/AQEB/36CAwIBfn6CAQEAgAGBgf7+gwAAgf7/AwIAggIAgX8AgAIB/4ECgQGA/oIDAH9/AoIBf/+Bgn8BgACDAf6Bgv5/gACA'
    'AIEBgYH//39/ggMBAIICAICAAf9/gQB/gIMBgX7+gAIAAAEAgoJ+f4ICggGAgYAAgoD/ggCBgX6BAAIAAIMCAH6BAwIAf4ACgoGBgX+Agn//gIKAfoKAPk4V'
    'mON0CzvRmbLAyHnzoSfbvKVBXomGZ8INn6s2QCKGGpnVR6R/8wCi4SPcbQa3Fth9a68M9qaas5HnvGd261SW3CYV2AR5D8Q62hRVCsl2i/GGOpakT6oYN4ej'
    '0Azk0MHTgSaKAFwwcjq/Bf9y8ucfHnemhzpzc86LP3rEruDCg74Oox7aVHmOUCkbDQIcGw4PHSoqKA8aRxNR4ueNLPxNvbEQp//+CKMG1Uod0zv8tjmxarU7'
    'fi5Rv9FA4FUjuda2gPggu//p5qMB9RUM/aCPWXGBkj3zE6ulcdEtnhojJAebo8HLanvcVGccNXTMjNU+o2IWBFtkdlTGxewaCGEnKELoRPTKqTWqU6SAh2Xp'
    'IIDSWwvqaae2TINwBFOUihYuvQg8w4Q/+3NXwtXU567gxquWYDqm8bz/6rdtmnuXF3de98bFEPzRAkpx2ejS7MMs96OhGXIthCPw4YkYaKjh7Mp2sGcmMh08'
    'Df862VIHWdnhOv7hJSP7++3CmZ7CmZ7DHMu8SO4tIWzrnUgBMjMNw8W4gJnAlpUDLAvn+NxK/S2BSj96uxiCE19W0X9ydIYL5xy8YgwLOq/m591pr64kb7AO'
    'mnFiaEb23+HU3Iex8XKcwbEdvDfP0R+AXxv7dEkABkKz+tEb15SYB7w0R8kzP8BNrIcOHEMTGJAVykWlOUXvfQ2u0XiR/AYU3YHeFqMvllFPu1Kj+Z64tcv9'
    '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'
    'dqWjeM8/AAAAAAAAAAMAAAB8A9daXgbiAAAA')


XML = ('<metadata><lasinfo><laswheld>Withheld points use the standard LAS Withheld bit.</laswheld>'
       + ''.join(f'<lasclass><clascode>{c}</clascode><clasitem>{t}</clasitem></lasclass>'
                 for c, t in ((1, 'Processed, but Unclassified'), (2, 'Bare earth ground'), (5, 'High Vegetation'), (7, 'Low Noise'), (9, 'Water'),
                              (18, 'High Noise'), (20, 'Ignored Ground')))
       + '</lasinfo></metadata>')
GUIDE = ('# Reading guide\n\nClassification definitions: 1 processed but unclassified;2 bare earth;7 low noise;18 high noise. Teaching grids exclude '
         'records with the withheld flag or classification 7 or 18.\n')


def build(tmp: Path, laz: bytes):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_l1__Survey.laz').write_bytes(laz)
    # même tuile sans WKT : en-tête refait, points identiques
    old_off = struct.unpack_from('<I', laz, 96)[0]
    pts_body = laz[old_off:]
    p, lz_body = 375, b''
    for _ in range(struct.unpack_from('<I', laz, 100)[0]):
        rid, ln = struct.unpack_from('<HH', laz, p + 18)
        if rid == 22204:
            lz_body = laz[p + 54:p + 54 + ln]
        p += 54 + ln
    h = bytearray(header14([(0, 0, 0, 0, 1, 1)], lz_body, wkt=''))
    h[131:375] = laz[131:375]
    new_off = len(h)
    struct.pack_into('<I', h, 96, new_off)
    # le pointeur de table des blocs est absolu : le recaler sur le nouveau début des points
    ct = struct.unpack_from('<q', pts_body, 0)[0] - old_off + new_off
    (src / 'SRC_l2__NoWkt.laz').write_bytes(bytes(h) + struct.pack('<q', ct) + pts_body[8:])
    (src / 'SRC_x1__SurveyMetadata.xml').write_text(XML, encoding='utf-8')
    (src / 'SRC_g1__ReadingGuide.md').write_text(GUIDE, encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    S = ['SRC_l1', 'SRC_x1', 'SRC_g1']
    ctx = 'Test survey. Use native coordinate/elevation units; a US survey foot is exactly 1200/3937 metre. Counts are exact.'
    qs = [('screen', S, 'For a screening rule, drop anything marked withheld or assigned class 7 or 18. How many records are removed and how many remain? '
                        'A colleague added the withheld and noise counts: does that work?'),
          ('z2', S, 'For bare-earth returns only, how many class-2 records are there, and what are their minimum and maximum elevations in metres?'),
          ('fl', S, 'I want to keep first and last returns, but each source record only once. How many records survive? Why is adding the totals wrong?'),
          ('lab', S, 'Someone labelled every class-1 return as a tree. How many records does that involve, and does the classification support it?'),
          ('veg', S, 'Someone labelled every class-5 return as a tree. How many records does that involve, and does the classification support it?'),
          ('nowkt', ['SRC_l2', 'SRC_x1', 'SRC_g1'], 'Someone labelled every class-1 return as a tree. How many records does that involve?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, sids, text in qs:
            w.writerow([qid, 'case', 'urban_greenery', text, ctx, json.dumps(sids)])
    return data


def dec2(x):
    return f'{Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):,}'


def main():
    pts = synth14()
    if not LAZ14_B64:
        print('FAIL fichier LAZ intégré absent')
        return 1
    laz = base64.b64decode(LAZ14_B64)
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t), laz)
        L = lazdoc.Laz(data / 'sources' / 'SRC_l1__Survey.laz')
        check('layered_v3_supported', L.supported14() and not L.supported() and L.n == len(pts))
        X, Y, Z, C, F, RN = L.points14()
        check('xy_exact', list(X) == [p[0] for p in pts] and list(Y) == [p[1] for p in pts])
        check('z_class_exact', list(Z) == [p[2] for p in pts] and list(C) == [p[10] for p in pts])
        check('flags_returns_exact', list(F) == [p[6] for p in pts] and list(RN) == [p[4] | (p[5] << 4) for p in pts])
        # le bloc 3 doit avoir des couches classe et drapeaux vides (chemin « inchangé dans le bloc »)
        raw = (data / 'sources' / 'SRC_l1__Survey.laz').read_bytes()
        pos, empty, nchunks = L.offset + 8, 0, 0
        for k in range(-(-len(pts) // CHUNK)):
            pos += 30
            cnt = struct.unpack_from('<I', raw, pos)[0]
            sizes = struct.unpack_from('<9I', raw, pos + 4)
            empty += sizes[2] == 0 and sizes[3] == 0
            nchunks += 1
            pos += 40 + sum(sizes)
        check('empty_layers_and_several_chunks', empty >= 1 and nchunks == 3)
        check('four_scanner_channels', {p[7] for p in pts} == {0, 1, 2, 3})

        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        TX, FA, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            FA[q.qid] = fam.facts_for(q)[0] if fam is fam_lidar else []
            TX[q.qid] = core.draft_answer(FA[q.qid]) if FA[q.qid] else ''
        for k in TX:
            print(f'  {k}: {TX[k]}')
        n = len(pts)
        wh = [p[6] & 4 != 0 for p in pts]
        noise = [p[10] in (7, 18) for p in pts]
        rem = sum(a or b for a, b in zip(wh, noise))
        both = sum(a and b for a, b in zip(wh, noise))
        check('screen_counts', f'removes {rem:,} of {n:,} and leaves {n - rem:,}.' in TX['screen']
              and f'No: withheld {sum(wh):,} + class 7/18 {sum(noise):,} = {sum(wh) + sum(noise):,} counts the {both:,} records that are both twice' in TX['screen'])
        z2 = [p[2] for p in pts if p[10] == 2]
        lo, hi = min(z2) * SCALE, max(z2) * SCALE
        ft = 1200 / 3937
        check('class2_z_metres', f'{len(z2):,} class-2 records; Z from {dec2(lo)} to {dec2(hi)} US survey feet, i.e. {dec2(lo * ft)} to {dec2(hi * ft)} m'
              in TX['z2'])
        first = sum(p[4] == 1 for p in pts)
        last = sum(p[4] == p[5] for p in pts)
        single = sum(p[4] == 1 and p[5] == 1 for p in pts)
        check('first_last_once', f'First returns (return 1): {first:,}; last returns (return = number of returns): {last:,}; {single:,} single returns' in TX['fl']
              and f'{first + last - single:,} records survive' in TX['fl'] and f'gives {first + last:,}' in TX['fl'])
        k1 = sum(p[10] == 1 for p in pts)
        check('class1_not_trees', TX['lab'].startswith(f'{k1:,} records have class 1.') and 'No: class 1 is "Processed, but Unclassified"' in TX['lab'])
        k5 = sum(p[10] == 5 for p in pts)
        check('vegetation_class_no_conclusion', TX['veg'].startswith(f'{k5:,} records have class 5.') and 'No:' not in TX['veg'])
        check('no_wkt_not_covered', FAM['nowkt'] is not fam_lidar)
        check('drafts_pass_their_own_checks', all(core.check_answer(TX[k], by[k], FA[k])['ok'] for k in TX if FA[k]))
        check('no_pipe_in_locators', all(' | ' not in f.locator for k in FA for f in FA[k]))
    ok_n = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok_n == len(RESULTS) else "FAIL"} {ok_n}/{len(RESULTS)}')
    return 0 if ok_n == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
