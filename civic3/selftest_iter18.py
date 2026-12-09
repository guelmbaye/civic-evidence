"""Contrôles sans modèle de la famille « rapport d'activité technique en PDF » (itération 18) sur un rapport SYNTHÉTIQUE
écrit ici : autre année, autres versions, autres comptes, autres résolutions et périodes, autre bande côtière, table des
matières à points de conduite, légendes de figures listées comme dans le sommaire (elles ne doivent pas devenir des
sections), page imprimée décalée de deux. Un second PDF sans sommaire ne doit pas être couvert.
  python civic3\\selftest_iter18.py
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
import fam_pvgis  # noqa: E402
import pdfdoc  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


REV = {'–': 0x96, '—': 0x97, '“': 0x93, '”': 0x94, '’': 0x92, '°': 0xb0, '×': 0xd7}


def pstr(text):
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


def make_pdf(pages):
    objs = {1: b'<< /Type /Catalog /Pages 2 0 R >>'}
    kids, nxt = [], 4
    for items in pages:
        data = zlib.compress(b'\n'.join(b'BT /F1 9 Tf 1 0 0 1 %.1f %.1f Tm ' % (x, y) + pstr(t) + b' Tj ET' for x, y, t in items))
        objs[nxt] = b'<< /Length ' + str(len(data)).encode() + b' /Filter /FlateDecode >>\nstream\n' + data + b'\nendstream'
        objs[nxt + 1] = b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R >> >> /Contents ' + str(nxt).encode() + b' 0 R >>'
        kids.append(nxt + 1)
        nxt += 2
    objs[2] = b'<< /Type /Pages /Kids [' + b' '.join(b'%d 0 R' % k for k in kids) + b'] /Count ' + str(len(kids)).encode() + b' >>'
    objs[3] = (b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 32 /LastChar 255 /Widths [' + ' '.join(['500'] * 224).encode()
               + b'] /Encoding /WinAnsiEncoding >>')
    out = bytearray(b'%PDF-1.4\n')
    for k in sorted(objs):
        out += f'{k} 0 obj\n'.encode() + objs[k] + b'\nendobj\n'
    out += b'trailer << /Root 1 0 R >>\n%%EOF\n'
    return bytes(out)


def para(y0, lines, x=70, step=12):
    return [(x, y0 - k * step, t) for k, t in enumerate(lines)]


def head(y, num, title):
    return [(70, y, num), (92, y, title)] if '.' not in num else [(70, y, f'{num} {title}')]


def label(n):
    return [(292, 50, str(n))]


TOC = [('', 'Abstract', 1), ('1', 'Introduction', 1), ('2', 'Operation', 2), ('2.2', 'Software', 2), ('3', 'Impact in 2030', 3), ('3.1', 'Internet Access', 3),
       ('3.2', 'User Queries', 4), ('3.3', 'PVGIS 7.2 Release', 4), ('4', 'Research Activities', 7), ('4.2', 'PV performance modelling', 7),
       ('4.3', 'Horizon shading profiles', 7), ('5', 'Modernising the PVGIS Code and Launching PVGIS 8', 8), ('5.1', 'Python core', 8),
       ('6', 'Summary and Conclusions', 8), ('', 'References', 8)]
FIGS = [('Figure 1 Monthly hits in PVGIS', 3), ('Figure 2 Monthly data traffic in PVGIS', 3), ('Figure 3 Visitors by origin', 3)]


def build_pdf():
    p1 = [(70, 700, 'Photovoltaic Testing System: Status Report 2030'), (70, 680, 'Doe, J., Roe, A.')]
    p2 = [(70, 750, 'Contents')] + [(70 + 14 * n.count('.'), 720 - 18 * k, (f'{n} ' if n else '') + t + ' ' + '.' * 40 + f' {pg}')
                                    for k, (n, t, pg) in enumerate(TOC)] + label(0)
    p3 = ([(70, 750, 'Abstract')] + para(730, ['In 2030 the use of PVGIS continued, with more than 5.1 million users and over 600 million hits.'])
          + head(690, '1', 'Introduction') + para(670, ['PVGIS gives information on solar radiation for any location.']) + label(1))
    p4 = (head(750, '2', 'Operation') + head(720, '2.2', 'Software')
          + para(700, ['Following the introduction of version 7.2 in 2030, access to PVGIS 7.0 was removed both from the GUI and the API. However users can',
                       'continue to use PVGIS 7.1. Likewise the NSRDB dataset has been taken offline.']) + label(2))
    p5 = (head(750, '3', 'Impact in 2030') + head(730, '3.1', 'Internet Access')
          + para(710, ['In 2030, PVGIS has had 640 million hits (total requests) and 5.1 million unique visitors2. The number of hits',
                       'went down from 800 million and up from 4 million in number of visitorsin 2029. Figure 1 shows the monthly trends.'])
          + [(160, 600, FIGS[0][0])]
          + para(560, ['Figure 2 shows the monthly volume of data in PVGIS in terabytes. Please note that the way this is measured',
                       'has varied along the period considered, and so the graph is only shown to give a broad idea of the data volume',
                       'generated rather than to draw conclusions of variations over time. In 2030, 9.5 TB of data were provided on',
                       'average monthly by PVGIS, and a total of 114 TB for the whole year.',
                       'Figure 3 shows the information available in terms of geographic source of PVGIS visitors. A large amount still',
                       'originate from IPs in Europe (but this is now down to 48%, compared to 60% last year).'])
          + [(160, 420, FIGS[1][0]), (160, 300, FIGS[2][0])]
          + para(100, ['2 Unique visitors refer to all page views from one IP address per day, including robots. This definition mi ght be debatable,',
                       'yet the trend is useful.'], step=10) + label(3))
    t1 = [[(76, 'Email topic'), (300, '2028'), (360, '2029'), (420, '2030')],
          [(76, 'Inbox (pending allocation)'), (310, '5'), (370, '40'), (430, '12')],
          [(76, 'API'), (310, '30'), (370, '25'), (430, '21')],
          [(76, 'Data'), (305, '100'), (370, '60'), (430, '90')],
          [(76, 'pvgis.com'), (430, '27')],
          [(76, 'Total'), (305, '135'), (365, '125'), (425, '150')]]
    p6 = (head(750, '3.2', 'User Queries')
          + para(730, ['In 2030 the test functional mailbox received 150 email requests for assistance', 'and/or information. Table 1 gives a subject breakdown, '
                       'although for 2030 only a fraction of the', 'emails were sorted by subject.'])
          + [(70, 680, 'Table 1 Counts of emails received to the test mailbox.')]
          + [(x, 660 - 15 * k, t) for k, row in enumerate(t1) for x, t in row] + [(70, 560, 'Source: analysis of the mailbox')]
          + head(530, '3.3', 'PVGIS 7.2 Release')
          + para(510, ['PVGIS 7.2 was released on 3 March 2030 [2]. The new release includes the following improvements:',
                       '— Update and extension of the temporal coverage of the solar radiation and meteorological', '  datasets, up to the year 2029.',
                       '— Data availability is extended to cover 15 km outside the coastline and inside the water areas.',
                       'Currently, both PVGIS 7.1.1 and 7.2 (default) are available online, and PVGIS 7.0 is decommissioned.']) + label(4))
    p7 = (para(750, ['The out-dated NSRDB dataset previously available for large parts of America has now been removed.',
                     'The SARAH -2 and SARAH-3 datasets contain not available numbers (NaN). In short, no NaN values were found in the developed',
                     'ERA5LandPlus dataset, but some were found in the original files of both SARAH versions. For SARAH-3, the higher number of SID NaN',
                     'values is close to 900 hourly timestamps out of almost 157776 included in the 18 years temporal range, which amounts to',
                     '0.57%.For SARAH-2 the higher number of SID NaN values is close to 7000 out of 131496 for 15 years, which corresponds to',
                     '5.32% of the points.']) + label(5))
    col = lambda y, a, b, lab=None: ([(90, y, lab)] if lab else []) + ([(170.8, y, a)] if a else []) + ([(373.3, y, b)] if b else [])
    rows = [('CMSAF SARAH-2', 'CMSAF SARAH-3', None), ('Time frame: 2006-2019', 'Time frame: 2006-2022', None),
            ('Spatial resolution: 4 km', 'Spatial resolution: unchanged', 'Solar radiation'), ('Sea: not covered', 'Sea: 15 km coastal zone', '(satellite)'),
            ('NREL NSRDB', 'NREL NSRDB removed', None), ('Time frame: 2006-2012', None, None),
            ('ECMWF ERA5', 'ECMWF ERA5', None), ('Time frame: 2006-2019', 'Time frame: 2006-2022', None),
            ('Spatial resolution: 28 km', 'Spatial resolution: unchanged', 'Solar radiation'), ('Sea: not covered', 'Sea: 15 km coastal zone', '(reanalysis)'),
            ('Land: ERA5-Land & ERA5', 'Land: ERA5-Land & ERA5', None), ('Time frame: 2006-2019', 'Time frame: 2006-2022', 'T2m, wind speed'),
            ('Spatial resolution: 9 km', 'Spatial resolution: unchanged', None)]
    p8 = ([(70, 760, 'Table 2 Dataset changes from PVGIS 7.1.1 to PVGIS 7.2.'), (94, 740, 'Parameter'), (240, 740, 'PVGIS 7.1.1'),
           (385, 740, 'PVGIS 7.2 (since March 2030)')]
          + [it for k, (a, b, lab) in enumerate(rows) for it in col(720 - 12 * k, a, b, lab)] + [(70, 540, 'Source: test elaboration')] + label(6))
    p9 = (head(750, '4', 'Research Activities') + head(730, '4.2', 'PV performance modelling')
          + para(710, ['The results show that the model with updated coefficients describes the power output of the modern thin glass',
                       'modules, with a Mean Absolute Bias Error (MABE) of less than 2% in most cases, against an MABE of over 4.5% with the current coefficients.',
                       'The study was submitted to scientific journal and is under review. Once published, the online PV performance model in PVGIS will be updated.'])
          + head(640, '4.3', 'Horizon shading profiles')
          + para(620, ['Currently, PVGIS uses the Digital Elevation Model (DEM) database “TEST DEM” with a spatial resolution of 30 m x 30 m. Based in this data it',
                       'calculates the effect of shadows from nearby ridges (horizon shading profiles); if the user needs to take into consideration surrounding',
                       'buildings, he/she needs to insert manually the corresponding data per each case.']) + label(7))
    p10 = (head(750, '5', 'Modernising the PVGIS Code and Launching PVGIS 8')
           + para(730, ['In March 2030 the ITB approved the project to rewrite the PVGIS code. This is now being implemented, with the goal to release the',
                        'new version (PVGIS 8 in late 2031).']) + head(690, '5.1', 'Python core') + para(670, ['The core is written in Python.'])
           + head(640, '6', 'Summary and Conclusions')
           + para(620, ['In 2030 PVGIS again registered strong internet traffic, with 700 million hits (total requests) and 4.5 million unique visitors up to',
                        'December 2030. The main functionalities for calculating energy production are now available via a web-API running on a development',
                        'server.']) + [(70, 560, 'References'), (70, 540, '1. Nothing here.')] + label(8))
    p11 = [(70, 750, 'List of figures')] + [(70, 720 - 18 * k, f'{t} ' + '.' * 40 + f' {pg}') for k, (t, pg) in enumerate(FIGS)] + label(9)
    return make_pdf([p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11])


QS = [('nan', 'Using the approximate worst-case SID counts quoted there, what missing-data percentages do you get for SARAH-3 and SARAH-2? Would a clean '
              'ERA5LandPlus check justify saying that neither SARAH series contains gaps?'),
      ('rel', 'When did PVGIS 7.2 come out, and what is the latest data year included in that release?'),
      ('share', 'The European share goes from 60% to 48%. Could you express that both in percentage points and as a relative percentage change?'),
      ('cal', 'A supplier promises less than 2% error for every roof. Is that a fair reading of the calibration study, and were the updated coefficients online?'),
      ('people', 'May I write that section 3.1 proves 5.1 million different people used the service that year?'),
      ('chg', 'Using section 3.1, what were the percentage changes in requests and unique visitors? Did they move in the same direction?'),
      ('mail', 'Roughly what share of the 2030 assistance emails is explicitly in the API row? Use the reported total as the denominator.'),
      ('tb', 'The monthly average is 9.5 TB but the annual figure is 114 TB. Is that necessarily a contradiction?'),
      ('grid', 'Does Table 2 support a finer solar-radiation grid in the newer release? Distinguish the satellite and reanalysis grids.'),
      ('hor', 'Can I assume the default horizon calculation already accounts for the buildings next door?'),
      ('nsrdb', 'Can our handover note say that NSRDB remains one of the supplied PVGIS 7.2 radiation datasets?'),
      ('years', 'For the SARAH and ERA5 solar-radiation data in Table 2, how many calendar years are in the old and new ranges, and how much longer is the new range?'),
      ('coast', 'Two hypothetical floating-solar sites lie 12 km and 18 km seaward of the coastline. Which distance falls inside the coastal extension?'),
      ('tot', 'I have two different traffic totals in my notes. Check the Internet Access section against the conclusions and give both pairs.'),
      ('ver', 'The migration note says moving to 7.2 means nobody can use 7.1.1 any more. Is that what the report says? What about 7.0?'),
      ('six', 'Can I cite the PVGIS 8 section as proof that the new public service had already launched? I see a date and a working API.'),
      ('none', 'Who wrote the acknowledgements?')]


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_rp__Status_Report_2030.pdf').write_bytes(build_pdf())
    (src / 'SRC_np__Leaflet.pdf').write_bytes(make_pdf([[(70, 700, 'PVGIS 7.2 was released on 3 March 2030. Data run up to the year 2029.')]]))
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in QS:
            w.writerow([qid, 'case', 'energy', text, 'Supplied status report. Cite physical PDF pages; printed labels are two lower.', json.dumps(['SRC_rp'])])
        w.writerow(['leaf', 'case', 'energy', QS[1][1], 'Supplied leaflet.', json.dumps(['SRC_np'])])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        pages = pdfdoc.read_pdf((data / 'sources' / 'SRC_rp__Status_Report_2030.pdf').read_bytes())
        check('pdf_pages_and_quotes', len(pages) == 11 and any('“TEST DEM”' in s for _, segs in pages[8] for _, s in segs))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, F = {}, {}
        for q in qs:
            fam = run.family_of(q)
            F[q.qid], _ = fam.facts_for(q) if fam is fam_pvgis else ([], [])
            T[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        rep = fam_pvgis.Ctx(by['rel']).r
        check('toc_sections_not_figures', [n for _, n, _ in sorted(rep.heads) if n] == [n for n, _, _ in TOC if n]
              and not any(ti.startswith('Figure') for _, _, ti in rep.heads))
        locs = lambda k: [f.locator for f in F[k]]
        check('missing_data', '900 of 157776 hourly timestamps (18 years) = 0.57% missing' in T['nan'] and '7000 of 131496' in T['nan'] and '= 5.32% missing' in T['nan']
              and 'No: the report found no NaN in ERA5LandPlus' in T['nan'] and locs('nan')[0].endswith('page=7, section 3.3'))
        check('release_date_and_year', 'PVGIS 7.2 was released on 3 March 2030.' in T['rel'] and 'up to the year 2029.' in T['rel'] and locs('rel')[0].endswith('page=6, section 3.3'))
        check('share_points_and_relative', 'from 60% to 48%: a drop of 12 percentage points and a relative change of -20.00%' in T['share'] and 'Figure 3' in T['share'])
        check('calibration_not_per_roof', T['cal'].startswith('No: the re-calibration study found a mean absolute bias error (MABE) under 2% in most cases for modern thin glass')
              and 'over 4.5%' in T['cal'] and 'still under review' in T['cal'] and locs('cal')[0].endswith('page=9, section 4.2'))
        check('unique_visitors_footnote', 'counts 5.1 million unique visitors, and footnote 2 defines them as all page views from one IP address per day, including robots; '
              'the report calls this definition debatable' in T['people'] and '4.5 million unique visitors' in T['people'] and locs('people')[0].endswith('page=5, footnote 2'))
        check('year_changes_and_direction', 'fell from 800 million in 2029 to 640 million in 2030, -20.00%' in T['chg'] and 'rose from 4 million to 5.1 million, +27.50%' in T['chg']
              and 'opposite directions' in T['chg'])
        check('email_share_table_columns', T['mail'].startswith('21 of the 150 emails in 2030 are in the API row of Table 1: 14.00%.') and '(12 still pending allocation)' in T['mail']
              and locs('mail')[0].endswith('page=6, Table 1, API 2030'))
        check('data_volume_arithmetic', '9.5 TB × 12 months = 114 TB, which matches the reported 114 TB' in T['tb'] and 'Figure 2 only gives a broad idea' in T['tb'])
        check('grid_unchanged_both', '4 km for the satellite data (CMSAF SARAH-2 to CMSAF SARAH-3) and 28 km for the reanalysis (ECMWF ERA5)' in T['grid']
              and 'in PVGIS 7.2:' in T['grid'] and '(2006-2019 to 2006-2022)' in T['grid'] and '15 km coastal zone' in T['grid'] and locs('grid')[0].endswith('page=8, Table 2'))
        check('horizon_buildings', '30 m x 30 m digital elevation model' in T['hor'] and 'nearby ridges' in T['hor'] and 'entered manually' in T['hor'])
        check('dataset_removed', 'No: Table 2 marks "NREL NSRDB removed" in PVGIS 7.2 (it covered 2006-2012 in PVGIS 7.1.1).' in T['nsrdb'] and 'large parts of America' in T['nsrdb'])
        check('calendar_years', '14 calendar years before and 17 after' in T['years'] and '3 years longer, 21.43% more' in T['years'])
        check('coastal_band', T['coast'].startswith('Only the 12 km site falls inside: PVGIS 7.2 data availability extends 15 km') and '18 km is beyond it' in T['coast'])
        check('two_totals', '640 million hits and 5.1 million unique visitors for 2030' in T['tot'] and '700 million hits and 4.5 million unique visitors up to December 2030' in T['tot']
              and 'section 6 (Summary and Conclusions)' in T['tot'] and locs('tot')[1].endswith('page=10, section 6'))
        check('versions', 'both PVGIS 7.1.1 and 7.2 (the default) are available online, so 7.1.1 can still be used' in T['ver']
              and 'PVGIS 7.0 is the version withdrawn: it is decommissioned, with access removed from both the GUI and the API' in T['ver']
              and locs('ver')[1].endswith('page=4, section 2.2'))
        check('launch_not_yet', 'No: March 2030 is when the ITB approved the project to rewrite the PVGIS code; releasing PVGIS 8 was a goal for late 2031.' in T['six']
              and 'development server' in T['six'])
        check('unanswered_and_other_pdf_not_covered', run.family_of(by['none']) is not fam_pvgis and run.family_of(by['leaf']) is not fam_pvgis)
        sz = core.shorten_evidence('## x\n\nA.\n\n### Evidence\n- S | f.pdf, page=5, section 3.1 | one two\n- S | f.pdf, page=5, section 3.1 | three\n- S | f.pdf, page=6 | four\n',
                                   12, 20, 3, True, dedupe=True)
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], F[k])['ok'] for k in T if F[k]))
        check('dedupe_same_source_and_place', sz.count('\n- S | page=5, section 3.1 |') == 1 and '- S | page=6 | four' in sz)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
