"""Contrôles sans modèle de la famille « inventaires d'arbres municipaux en CSV, historique, couverture, fiche et dictionnaire PDF »
(itération 10) sur des fichiers SYNTHÉTIQUES écrits ici : autres arrondissements (Alpha-Centre, Beta-Parc, Gamma-Nord, Rivebois,
Sud-Clairval…), autres codes, autres libellés, un dictionnaire PDF fabriqué ici (flux Flate, police Type1 à table de différences,
puces sans glyphe) et un export en Windows-1252 à virgule décimale.
  python civic3\\selftest_iter10.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_montreal  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def write_csv(path, header, rows, enc='utf-8'):
    with path.open('w', encoding=enc, newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


DIFF = {0x92: 'quoteright', 0x96: 'endash', 0xab: 'guillemotleft', 0xbb: 'guillemotright', 0xce: 'Icircumflex', 0xe0: 'agrave', 0xe8: 'egrave', 0xe9: 'eacute'}
REV = {'’': 0x92, '–': 0x96, '«': 0xab, '»': 0xbb, 'Î': 0xce, 'à': 0xe0, 'è': 0xe8, 'é': 0xe9, '•': 0x02}


def pdf_string(text):
    out = bytearray()
    for ch in text:
        b = REV.get(ch, ord(ch))
        if ch in '()\\':
            out += b'\\' + ch.encode()
        elif b < 32 or b > 126:
            out += f'\\{b:03o}'.encode()
        else:
            out.append(b)
    return b'(' + bytes(out) + b')'


def make_pdf(lines):
    body = b'BT /F1 9 Tf 40 780 Td 11 TL ' + b' '.join(pdf_string(ln + ' ') + b" Tj T*" for ln in lines) + b' ET'
    comp = zlib.compress(body)
    diffs = '[' + ' '.join(f'{k} /{v}' for k, v in sorted(DIFF.items())) + ']'
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
            b'<< /Length ' + str(len(comp)).encode() + b' /Filter /FlateDecode >>\nstream\n' + comp + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding 6 0 R >>',
            b'<< /Type /Encoding /Differences ' + diffs.encode() + b' >>']
    out = bytearray(b'%PDF-1.4\n')
    for k, o in enumerate(objs, 1):
        out += f'{k} 0 obj\n'.encode() + o + b'\nendobj\n'
    out += b'trailer << /Root 1 0 R >>\n%%EOF\n'
    return bytes(out)


PDF_LINES = ['Description* Collection des données des arbres de propriété municipale, appelé « Domaine public » les arbres de rue, et hors rue '
             '(parcs et places publiques).',
             'Unité géographique Arrondissements : • Alpha-Centre (1) • L’Île-Verte (24) • Lacroix (24) • Rivebois (40)',
             'Invent : Type d’arbre inventorié : • H pour Hors rue • R pour arbre de Rue',
             'EMP_NO : Numérotation correspondant à l’emplacement de l’arbre dans la base de données. Elle est propre aux arbres de rue et hors rue.',
             'Coord_X : Coordonnée x du point central de l’emplacement Projection : Québec Modified Transverse Mercator (NAD83) – Québec MTM Zone 8.',
             'DHP : Mesure du Diamètre du tronc d’un arbre à la Hauteur de la Poitrine qui',
             'équivaut à 1,4 m. à partir du plus haut niveau du sol.',
             'Date_relevé : La date de la dernière prise du DHP.',
             'Date_plantation : Date de la plantation de l’arbre, lorsque disponible.',
             'Longitude : Position géographique longitude (WGS 84) Latitude : Position géographique latitude (WGS 84)',
             'ABCD, 2030-01-01 1 de 1']


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    cur_h = ['INV_TYPE', 'EMP_NO', 'ARROND', 'ARROND_NOM', 'Rue', 'Essence_latin', 'Essence_fr', 'Essence_ang', 'Sigle', 'DHP', 'Date_Releve',
             'Date_Plantation', 'CODE_PARC', 'NOM_PARC', 'Coord_X', 'Coord_Y', 'Longitude', 'Latitude']
    cur = [('R', '1', '1', 'Alpha-Centre', 'A', 'Acer rubrum', '', '', 'ACRU', '30', '2020-01-01', '2001-01-01'),
           ('R', '2', '1', 'Alpha-Centre', 'A', 'Acer rubrum', '', '', 'ACRU', '', '2020-01-02', ''),
           ('R', '3', '1', 'Alpha-Centre', 'A', 'Acer rubrum', '', '', 'ACRU', '0', '', ''),
           ('R', '3', '5', 'Beta-Parc', 'B', 'Tilia cordata', '', '', 'TICO', '12', '2019-05-05', '2010-01-01'),
           ('H', '1', '5', 'Beta-Parc', '', 'Tilia cordata', '', '', 'TICO', '-2', '2021-03-03', ''),
           ('H', '2', '5', 'Beta-Parc', '', 'Tilia cordata', '', '', 'TICO', '45', '2021-03-03', '1999-01-01'),
           ('H', '7', '5', 'Beta-Parc', '', 'Ulmus americana', '', '', 'ULAM', '8', '2021-03-03', '2010-01-01'),
           ('R', '9', '1', 'Alpha-Centre', 'A', 'Ulmus americana', '', '', 'ULAM', '20', '2021-03-03', '2012-01-01')]
    write_csv(src / 'SRC_cu__current.csv', cur_h, [r + ('', '', '290000.1', '5040000.2', '-73.6', '45.5') for r in cur])
    hist = [('R', 1, 10, 'Acer rubrum'), ('R', 1, 20, 'Acer rubrum'), ('R', 2, 0, 'Acer rubrum'), ('R', 4, 15, 'Acer rubrum'), ('R', 4, 0, 'Acer rubrum'),
            ('H', 1, 5, 'Tilia cordata'), ('H', 8, 9, 'Tilia cordata'), ('H', 8, 10, 'Tilia cordata'), ('R', 3, 4, 'Ulmus americana'),
            ('H', 20, 7, 'Tilia cordata'), ('H', 21, 6, 'Tilia cordata'), ('R', 22, 11, 'Ulmus americana')]
    write_csv(src / 'SRC_hi__history.csv', ['RAD_TYPE', 'RAD_EMP_NO', 'RAD_DHP', 'RAD_DATE_PRISE', 'ESSENCE_LATIN'],
              [(t, e, d, f'20{10 + k:02d}-06-01T00:00:00', lab) for k, (t, e, d, lab) in enumerate(hist)])
    nh = ['Invent', 'Arrond', 'Nom_arrond', 'No_empl', 'X', 'Y', 'Sigle', 'Essence_Latin', 'Essence_Français', 'Essence_Anglais', 'DHP']
    north = [('R', '30', '1', 'TICO', 'TILIA CORDATA', 'TILLEUL', 'LINDEN', '20'), ('R', '30', '1', 'TICOGR', "TILIA CORDATA 'GREENSPIRE'", 'TILLEUL G', 'LINDEN G', ''),
             ('R', '30', '2', '', 'VIDE', 'VIDE', 'VIDE', ''), ('H', '30', '2', 'QU', 'QUERCUS', 'CHENE', 'OAK', '0'), ('H', '30', '3', '', 'VIDE', 'VIDE', 'VIDE', '0'),
             ('R', '30', '4', '', 'A PLANTER', 'A PLANTER', 'A PLANTER', '15'), ('R', '30', '4', 'ACSA', 'ACER SACCHARINUM', 'ERABLE ARGENTE', 'SILVER MAPLE', '-1'),
             ('H', '30', '5', 'ACSA', 'ACER SACCHARINUM', 'ERABLE ARGENTE', 'SILVER MAPLE', '33')]
    write_csv(src / 'SRC_no__north.csv', nh, [(i, a, 'Sud-Clairval', e, '', '', sg, la, fr, en, d) for i, a, e, sg, la, fr, en, d in north])
    bh = ['INV_TYPE', 'EMP_NO', 'ARROND', 'ARROND_NOM', 'Rue', 'Emplacement', 'Coord X', 'Coord Y', 'DHP', 'DATE_INV', 'CODE_PARC', 'NOM_PARC', 'Coord_X', 'Coord_Y',
          'Latitude', 'Longitude']
    br = [('', '0001', '40', 'Rivebois', 'DES ÉRABLES', 'rivière', '301000,10', '5040000,20', '12,50', '2015-01-01', '', '', '301000,10', '5040000,20', '', ''),
          ('', '0002', '40', 'Rivebois', 'MAIN', 'parterre', '301001,10', '5040001,20', '0,00', '2015-01-01', '', '', '301001,10', '5040001,20', '', ''),
          ('', '0003', '40', 'Rivebois', '', 'parterre', '', '', '7,25', '2015-01-01', '', '', '', '5040002,20', '', ''),
          ('', '0004', '40', 'Rivebois', 'MAIN', 'parterre', '301003,10', '5040003,20', '0,00', '2015-01-01', '', '', '301003,10', '5040003,20', '', ''),
          ('', '0005', '40', 'Rivebois', 'MAIN', 'parterre', '301004,10', '5040004,20', '30,00', '2015-01-01', '', '', '301004,10', '5040004,20', '45,51', '-73,61')]
    write_csv(src / 'SRC_ri__rivebois.csv', bh, br, enc='cp1252')
    raw = (src / 'SRC_ri__rivebois.csv').read_bytes()
    bad_at = raw.index('É'.encode('cp1252'))
    ch = ['Numéro ', 'Arrondissement', 'Provenance des données', 'Inclusion des données dans le fichier unifié', 'Date du dernier versement des données']
    cov = [('1', 'Alpha-Centre', 'GDV', 'oui', 'MAJ'), ('5', 'Beta-Parc', 'GDV', 'oui', 'MAJ'), ('8', 'Gamma-Nord', 'GDV', 'oui', 'MAJ'),
           ('9', 'Delta', 'SIGMA', 'non', 'données non disponibles'), ('22', "L'Île-Verte", 'EXCEL', 'non', 'données non disponibles'),
           ('30', 'Sud-Clairval', 'SIGMA', 'non', '2016-12-06'), ('40', 'Rivebois', 'SIGMA', 'non', 'données non disponibles')]
    write_csv(src / 'SRC_co__coverage.csv', ch, cov)
    cat = {'result': {'notes': 'Données sur les arbres appartenant à la municipalité, désignés du « domaine public » : les arbres de rue et hors rue. '
                               'Dans certains arrondissements, les arbres de parcs ne sont pas indiqués.',
                      'resources': [{'name': 'Historique DHP - Fichier consolidé', 'last_modified': '2030-01-01T00:00:00',
                                     'description': 'Historique des mesures\r\n\r\n(Alpha-Centre, Gamma-Nord)'},
                                    {'name': "État de l'inventaire d'arbres par arrondissement", 'last_modified': '2019-01-01T00:00:00', 'description': ''},
                                    {'name': 'Arbres publics - Sud-Clairval', 'last_modified': '2019-01-01T00:00:00',
                                     'description': "Arbres.\r\n\r\n*Il est à noter que le positionnement géographique (XY ou lat/long) n'est pas disponible."},
                                    {'name': 'Arbres publics - Rivebois', 'last_modified': '2030-02-02T00:00:00', 'description': ''}]}}
    (src / 'SRC_ca__catalogue.json').write_text(json.dumps(cat, ensure_ascii=False), encoding='utf-8')
    (src / 'SRC_di__dictionary.pdf').write_bytes(make_pdf(PDF_LINES))
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    S = {'cu': 'SRC_cu', 'hi': 'SRC_hi', 'no': 'SRC_no', 'ri': 'SRC_ri', 'co': 'SRC_co', 'ca': 'SRC_ca', 'di': 'SRC_di'}
    qs = [('s-split', 'I need a simple breakdown for the consolidated file: how many rows are street trees and how many are off-street? Include the total.', 'cu di'),
          ('s-dhp', 'Our importer puts blank diameters and values at or below zero into the same bucket. How many of each are actually in the consolidated file?', 'cu'),
          ('s-pair', 'Does the pair INV_TYPE and EMP_NO identify one row in this consolidated snapshot? I want an actual duplicate check.', 'cu'),
          ('s-present', 'The old coverage table marks Gamma-Nord and Alpha-Centre as included in the unified file. Are their borough codes actually present in the '
                        'consolidated CSV we received?', 'co cu'),
          ('s-file', 'The coverage table says Rivebois data are unavailable. Should I tell my colleague that there is no Rivebois file in this package?', 'co ca ri'),
          ('s-code', "Before I join these files by borough number, do the PDF and the coverage CSV agree on the code for L'Île-Verte?", 'co di'),
          ('s-scope', "Can I describe this as an inventory of every tree in the city, including people's gardens?", 'ca di'),
          ('s-absent', 'I cannot find a Delta row in the consolidated inventory. Is zero trees a defensible number for a borough comparison?', 'co cu'),
          ('s-coord', 'My map script is treating Coord_X and Coord_Y as longitude and latitude. Does the dictionary support that?', 'di'),
          ('s-hr', 'Could you explain H and R in the inventory? Someone read H as a height category.', 'di no cu'),
          ('s-dhpm', 'Is DHP the height of the tree? I saw 1.4 m in the documentation.', 'di'),
          ('s-releve', 'For an age estimate, can I use Date_Releve as the planting date when Date_Plantation is blank?', 'di cu'),
          ('s-join', 'Which fields would you use for a first join from diameter history to the consolidated inventory? Is joining on the Latin species name enough?',
           'hi cu di'),
          ('s-hcount', 'The history file has a lot more rows than I expected. How many measurements and distinct RAD_TYPE/RAD_EMP_NO pairs are there?', 'hi'),
          ('s-h0', 'How many history measurements have a DHP value at or below zero? Does that tell us how many dead trees there were?', 'hi di'),
          ('s-removed', 'There are more identifier pairs in the history than rows in today\'s consolidated file. Is subtracting the two a valid estimate of trees '
                        'removed?', 'hi cu ca'),
          ('s-labels', 'Could I just count every distinct Essence_Latin label in Sud-Clairval as a biological species? One of the common labels is VIDE.', 'no'),
          ('s-keys', 'For Sud-Clairval, how many rows do we have, and how many distinct Arrond/Invent/No_empl combinations? Would row count overcount them?', 'no'),
          ('s-ndhp', 'I am reviewing missing measurements in Sud-Clairval. How many DHP values are blank, and how many present values are zero or negative?', 'no'),
          ('s-bus', 'Can we assign the Sud-Clairval records to their nearest bus stop using just the coordinates supplied in that borough file?', 'no ca'),
          ('s-enc', 'The Rivebois CSV will not decode cleanly as UTF-8, and the first DHP value looks like 12,50. How should I read that value?', 'ri di'),
          ('s-inv', 'Can you give me a street-versus-off-street split for Rivebois by counting INV_TYPE? The rows have street addresses.', 'ri di'),
          ('s-odhp', 'There are no blank DHP values in Rivebois. Can I write that every row therefore has a positive diameter measurement?', 'ri'),
          ('s-ocoord', "My map stays empty when I use Rivebois's Latitude/Longitude fields. Are projected coordinates still available? Give the number of rows with "
                       'complete Latitude/Longitude pairs and with complete Coord_X/Coord_Y pairs.', 'ri di')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, srcs in qs:
            w.writerow([qid, 'case', 'synthetic', text, 'Supplied synthetic public-tree snapshots. Counts mean data records.', json.dumps([S[k] for k in srcs.split()])])
    return data, bad_at


def main():
    with tempfile.TemporaryDirectory() as t:
        data, bad_at = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_montreal for q in qs))
        check('pdf_differences_and_bullets', 'Type d’arbre inventorié : H pour Hors rue R pour arbre de Rue' in T['s-hr'] and 'ABCD' not in fam_montreal.load(by['s-hr'].sources[0])[1])
        check('street_split', 'has 8 data rows: 5 street-tree rows (INV_TYPE = R) and 3 off-street rows (INV_TYPE = H)' in T['s-split'])
        check('dhp_buckets_separate', '1 DHP values are blank and 2 present values are at or below zero (1 zero and 1 negative)' in T['s-dhp'])
        check('pair_duplicate_found', T['s-pair'].startswith('No:') and '1 pair repeats' in T['s-pair'])
        check('borough_codes_present', T['s-present'].startswith('No: Gamma-Nord (code 8) has no rows in the consolidated CSV, while Alpha-Centre (code 1) has 4 rows; '
                                                                 'its ARROND codes are 1 and 5.') and 'marks it "oui" for inclusion' in T['s-present'])
        check('borough_file_exists', 'separate file for Rivebois, rivebois.csv, with 5 data rows' in T['s-file'] and 'predates the Rivebois file' in T['s-file'])
        check('pdf_code_conflict', 'lists "L’Île-Verte (24)"' in T['s-code'] and 'the number 22' in T['s-code'] and 'code 24 to Lacroix' in T['s-code'])
        check('scope_public_trees', 'publicly owned trees' in T['s-scope'] and 'arbres de parcs' in T['s-scope'])
        check('absent_is_missing_data', 'Delta (code 9) has 0 rows' in T['s-absent'] and '"SIGMA"' in T['s-absent'])
        check('coord_mtm', 'MTM zone 8' in T['s-coord'] and 'Position géographique longitude (WGS 84)' in T['s-coord'])
        check('h_r_counts', 'Invent = R on 5 rows and H on 3' in T['s-hr'] and 'INV_TYPE = R on 5 rows and H on 3' in T['s-hr'])
        check('dhp_breast_height', 'équivaut à 1,4 m. à partir du plus haut niveau du sol.' in T['s-dhpm'])
        check('releve_not_planting', '3 of the 8 rows have a blank Date_Plantation, and 2 of those' in T['s-releve'])
        check('join_on_pair', 'Tilia cordata, alone covers 4 different pairs' in T['s-join'] and '3 distinct ESSENCE_LATIN labels for 9 distinct' in T['s-join']
              and '4 history pairs match' in T['s-join'] and 'propre aux arbres de rue et hors rue' in T['s-join'])
        check('history_counts', '12 measurement rows and 9 distinct' in T['s-hcount'] and '3 pairs have more than one' in T['s-hcount'])
        check('history_dhp0', '2 history measurements have a RAD_DHP at or below zero' in T['s-h0'] and 'RAD_TYPE, RAD_EMP_NO' in T['s-h0'])
        check('removal_sets_and_boroughs', '5 history pairs are absent' in T['s-removed'] and '3 current pairs never appear' in T['s-removed']
              and 'including Gamma-Nord, which has no rows' in T['s-removed'] and 'Beta-Parc is in the consolidated file but not in that list' in T['s-removed'])
        check('status_labels', '6 distinct non-blank' in T['s-labels'] and 'VIDE (2 rows) and A PLANTER (1 row)' in T['s-labels']
              and "TILIA CORDATA and TILIA CORDATA 'GREENSPIRE'" in T['s-labels'] and '1 label names only a genus (for example QUERCUS)' in T['s-labels'])
        check('north_keys', '8 rows but 6 distinct' in T['s-keys'] and '2 combinations occur more than once, covering 4 rows' in T['s-keys'] and 'by 2' in T['s-keys'])
        check('north_dhp', 'In Sud-Clairval, 2 DHP values are blank and 3 present values are at or below zero (2 zero and 1 negative)' in T['s-ndhp'])
        check('north_no_coords', '0 of its 8 rows' in T['s-bus'] and "n'est pas disponible" in T['s-bus'])
        check('cp1252_and_decimal_comma', f'fails at byte {bad_at}' in T['s-enc'] and 'the "É" of "ÉRABLES"' in T['s-enc'] and 'so it is 12.50, not 1,250' in T['s-enc'])
        check('inv_type_blank', 'blank in all 5 rows' in T['s-inv'] and '4 rows have a Rue value' in T['s-inv'])
        check('zero_dhp_not_positive', 'No: Rivebois has no blank DHP values, but 2 of its 5 rows have DHP = 0' in T['s-odhp'])
        check('coordinate_pairs', '1 have a complete Latitude/Longitude pair and 4 have a complete Coord_X/Coord_Y pair' in T['s-ocoord'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        bad = [k for k in T if not facts[k]]
        if bad:
            print('sans faits :', bad)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
