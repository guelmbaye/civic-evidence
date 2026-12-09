"""Contrôles sans modèle des familles de l'itération 20 sur des fichiers SYNTHÉTIQUES écrits ici :
- extrait de rapport : PDF à deux colonnes (phrases qui passent d'une colonne à l'autre, coupure « high-/risk », page dont
  le haut n'a qu'une colonne), table de correspondance des pages, autres villes, années et nombres ;
- tableaux NEED : deux classeurs (zone principale et Écosse), blocs effectifs / moyenne / médiane côte à côte, autre année,
  autres bandes de surface, autres règles d'arrondi, autre note sur les bandes fusionnées.
Cas négatifs : PDF sans table de correspondance, classeur sans blocs moyenne / médiane, question sans outil.
  python civic3\\selftest_iter20.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import textwrap
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_excerpt  # noqa: E402
import fam_need  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


# ---------------------------------------------------------------- PDF
REV = {'–': 0x96, '—': 0x97, '“': 0x93, '”': 0x94, '’': 0x92}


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
        objs[nxt + 1] = b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ' + str(nxt).encode() + b' 0 R >>'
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


def wrap(text, width=46):
    return textwrap.wrap(text, width=width, break_on_hyphens=True)


def two_col(left, right, y0=740, step=18, label=None):
    items = [(43, y0 - k * step, t) for k, t in enumerate(wrap(left))] + [(319, y0 - k * step, t) for k, t in enumerate(wrap(right))]
    if label:
        items.append((571, 36, str(label)))
    return items


P_DATA = ('Multiyear crash dataset from NPS records for the city of Mombasa (2014-23). Working closely with NPS, the team digitized 12,000 paper-based reports '
          'containing crashes with injuries and fatalities from 9 police stations in Mombasa. Multiyear crash dataset derived from tweets. The team queried and '
          'analyzed 500,000 transport-related tweets, of which 20,000 were reports of crashes on Twitter, which represent 16,000 unique crashes.')
P_DATA_R = ('This analysis identified high-risk locations across the six counties with the highest number of crashes, representing 50 percent of fatalities '
            'across Kenya. The team also mapped the high-risk corridors of the coast region in great detail for the agencies.')
P_BOX_L = ('For instance, the risk mapping shows that 49.6 percent of fatalities in Kenya occur in 6 (out of 47) counties, and many crashes take place along the '
           'coast. The team led discussions on this work at several national forums and workshops.')
P_BOX_R = ('Early findings from the analysis of RTCs in Mombasa from 2014-2019 illustrate four actionable observations: 150 high-risk locations in Mombasa '
           'represent 40% of the deaths and 35% of the injuries across the city. 60% of RTC deaths are pedestrians. 25% of deaths are within 30 meters of a '
           'boda (motorbike) stop.')
P_FIRMS = ('The team implemented a randomized control trial where they introduced a monitoring device for 300 firms (vehicle owners) operating in the transit '
           'industry. They designed a novel mobile phone application that provided information to half (140) the firms in the sample regarding the location of the '
           'vehicle. The team proxied damaging driving by the amount of repair costs the owner incurs, and they found that they decreased by US$3 per day (40 '
           'percent).')
P_LEMON = ('This information was provided privately in the form of a safety pamphlet. They found that passengers do not respond to the safety information they '
           'receive privately. A few months later, the team erected large signs across the transit station to publicize the fact that these companies were being '
           'tracked with GPS tracking devices. Behavioral changes materialized. The team detected meaningful safety improvements among the lowest performing '
           'companies (including a 30 percent drop in speeding alerts, likely contributing to safety).')
P_PILOT = ('The data from these sensors does not provide any context in terms of why the driver may be behaving in certain ways. The team enabled passengers to '
           'provide feedback across 60 minibuses by rating safety and speed and providing open-ended comments: on 15 of these vehicles, they installed telematics '
           'devices that measure speed. Open-ended comments provide information on why a vehicle may be at risk for unsafe driving, such as tired drivers.')
P_CURFEW_TOP = 'Figure 9. Illustration of a passenger survey sticker.'
P_CURFEW_L = ('The Unintended Consequences of Curfews. The analysis shows that curfews lead to large reductions in crashes during the curfew hours when cars are '
              'off the road, but')
P_CURFEW_R = ('that these reductions can be fully offset by an increase in crashes during the hours before the curfew when people rush to get home. These '
              'spillover effects result from a behavioral response to the curfew, increased driving speed, leading to higher crash rates.')


def build_pdf():
    p1 = [(43, 740, 'Copyright page of the synthetic report.'), (43, 720, 'Some rights reserved.')]
    p2 = two_col(P_DATA, P_DATA_R, label=5)
    p3 = two_col(P_BOX_L, P_BOX_R, label=6) + [(43, 500, 'Figure 2. Top six counties (map image, no text).')]
    p4 = two_col(P_FIRMS, P_LEMON, label=7)
    p5 = two_col('Pilot Data on Passenger Feedback. ' + P_PILOT, 'Other notes on the pilot study and the matatu sector.', label=8)
    p6 = ([(319, 740, t) for t in [P_CURFEW_TOP]] + [(43, 640 - k * 18, t) for k, t in enumerate(wrap(P_CURFEW_L))]
          + [(319, 640 - k * 18, t) for k, t in enumerate(wrap(P_CURFEW_R))] + [(571, 36, '9')])
    return make_pdf([p1, p2, p3, p4, p5, p6])


PAGEMAP = {'omitted_original_pages': [1], 'pages': [{'excerpt_physical_page': k, 'original_physical_page': k + 1} for k in range(1, 7)]}


# ---------------------------------------------------------------- XLSX
def write_xlsx(path, sheets):
    esc = lambda v: str(v).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        rels, sh = [], []
        for k, (name, rows) in enumerate(sheets.items(), 1):
            sh.append(f'<sheet name="{name}" sheetId="{k}" r:id="rId{k}"/>')
            rels.append(f'<Relationship Id="rId{k}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{k}.xml"/>')
            xml = ''
            for r, vals in enumerate(rows, 1):
                cells = ''
                for c, v in enumerate(vals):
                    if v is None:
                        continue
                    ref = fam_need.col_letter(c) + str(r)
                    if isinstance(v, (int, float)):
                        cells += f'<c r="{ref}"><v>{v}</v></c>'
                    else:
                        cells += f'<c r="{ref}" t="inlineStr"><is><t>{esc(v)}</t></is></c>'
                xml += f'<row r="{r}">{cells}</row>'
            z.writestr(f'xl/worksheets/sheet{k}.xml', '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f'<sheetData>{xml}</sheetData></worksheet>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + ''.join(sh) + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + ''.join(rels) + '</Relationships>')


def table(title, coverage, sub, cats, rows):
    """rows : {année: (effectifs, moyennes, médianes)} ; trois blocs côte à côte séparés d'une colonne vide."""
    n = len(cats) + 1
    head = [title], [coverage], ['This worksheet contains three tables presented next to each other horizontally.'], ['Source: synthetic']
    tit = [None] * (3 * n + 2)
    hdr = [None] * (3 * n + 2)
    for b, word in enumerate(('a: Number of dwellings in sample', f'b: Mean {sub} consumption (kWh)', f'c: Median {sub} consumption (kWh)')):
        tit[b * (n + 1)] = f'Table X{word}'
        hdr[b * (n + 1):b * (n + 1) + n] = ['Year'] + cats
    out = list(head) + [tit, hdr]
    for y, blocks in sorted(rows.items()):
        line = [None] * (3 * n + 2)
        for b, vals in enumerate(blocks):
            line[b * (n + 1):b * (n + 1) + n] = [y] + list(vals)
        out.append(line)
    return out


ND = '[no data]'
AREA = ['50 or less', '51 - 100', '101 - 150', 'Over 150', '151 - 200', 'All dwellings']
TYPES = ['Detached', 'Semi detached', 'All houses', 'Converted flat', 'Purpose built flat', 'All flats', 'Unknown', 'All dwellings']
SC_TYPES = ['Detached', 'Semi detached', 'Terraced', 'All Houses', 'All Flats', 'Unknown', 'All dwellings']


def ew_book():
    t1 = table('Table 1: Gas consumption by floor area (square metres) [Note 1]', 'Coverage: Region A', 'gas', AREA, {
        2019: ((90000, 280000, 190000, 45000, ND, 605000), (5100, 8100, 12100, 20100, ND, 9100), (4600, 7600, 11100, 19100, ND, 8100)),
        2030: ((100000, 300000, 200000, 50000, ND, 650000), (5000.5, 8000.25, 12000, 20000, ND, 9000.123), (4500, 7500, 11000, 19000, ND, 8000.5))})
    t2 = table('Table 2: Electricity consumption by floor area (square metres) [Note 1]', 'Coverage: Region A', 'electricity', AREA, {
        2030: ((120000, 350000, 210000, 60000, ND, 740000), (2000, 2500, 3000, 4000, ND, 2600.5), (1800, 2300, 2800, 3800, ND, 2400))})
    t5 = table('Table 5: Gas consumption by property type', 'Coverage: Region A', 'gas', TYPES, {
        2030: ((200000, 250000, 450000, 50000, 150000, 200000, ND, 650000), (15000.5, 10000.25, 12222.38, 7000, 6000.75, 6250.56, ND, 9000.123),
               (14000, 9500, 11000, 6500, 5500.5, 5800, ND, 8000.5))})
    cover = [['Energy consumption: England and Wales Headline Tables'], ['National Energy Efficiency Data-Framework (NEED)'],
             ['This workbook presents statistics on annual domestic gas and electricity consumption in England and Wales.'],
             ['The gas years from 2018 onwards are mid-May to mid-May. For example, the gas year 2030 refers to the period mid-May 2030 to mid-May 2031. '],
             ['The electricity years used cover the period February to January. For example, the electricity year 2030 refers to the period February 2030 to January 2031. '],
             ['For gas, only properties with an annual gas consumption in the range of 100 kWh to 60,000 kWh are included for the given year. For electricity the '
              'permitted range is 100 kWh to 30,000 kWh. Additionally, households with consumption values imputed from previous years have been excluded.'],
             ['Consumption values are provided in kWh. Consumption values up to 2021 are rounded to the nearest 100 kWh and are provided unrounded from 2022 onwards.'],
             ['Sample sizes up to 2021 have been rounded to the nearest 10 and are provided unrounded from 2022 onwards.']]
    notes = [['Notes '], ['Note', 'Description'],
             ['Note 1 ', "Properties with a floor area over 150 square metres were split into '151 to 200' and 'Over 200'. Due to small sample sizes these two "
                         'categories have been combined from 2012. ']]
    return {'Cover sheet': cover, 'Notes': notes, 'Table_1': t1, 'Table_2': t2, 'Table_5': t5}


def sc_book():
    t3 = table('Table 3: Gas consumption by property type [Note 1]', 'Coverage: Scotland', 'gas', SC_TYPES, {
        2030: ((30000, 40000, 50000, 120000, 35000, 5000, 160000), (16000.6, 12000, 10000, 12500, 8000, 9000, 11500), (15000, 11000, 9500, 11800, 7000, 8000, 10400))})
    t4 = table('Table 4: Electricity consumption by property type [Note 1]', 'Coverage: Scotland', 'electricity', SC_TYPES, {
        2030: ((40000, 50000, 60000, 150000, 70000, 600, 220600), (5000, 4000, 3500, 4100, 3000, 6000, 3800), (4500, 3600, 3200, 3700, 2600, 5000, 3400))})
    cover = [['Energy consumption: Scotland Headline Tables'], ['This workbook presents statistics on domestic gas and electricity consumption in Scotland.'],
             ['Consumption values are provided in kWh. Consumption values up to 2017 are rounded to the nearest 100 kWh and are provided unrounded from 2018 onwards.']]
    return {'Cover sheet': cover, 'Table_3': t3, 'Table_4': t4}


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_kr__Report_Excerpt.pdf').write_bytes(build_pdf())
    (src / 'SRC_km__PageMap.json').write_text(json.dumps(PAGEMAP), encoding='utf-8')
    (src / 'SRC_kg__SourceGuide.txt').write_text('Synthetic excerpt; cite excerpt PDF page numbers.\n', encoding='utf-8')
    write_xlsx(src / 'SRC_ne__Consumption_headline_EW_2030.xlsx', ew_book())
    write_xlsx(src / 'SRC_ns__Consumption_headline_Scotland_2030.xlsx', sc_book())
    write_xlsx(src / 'SRC_nx__Other.xlsx', {'Table_1': [['Table 1: Gas consumption by floor area'], ['Year', '50 or less'], [2030, 100]]})
    (src / 'SRC_ng__SourceGuide.txt').write_text('ODS and XLSX are alternative representations.\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    K, N = ['SRC_kr', 'SRC_km', 'SRC_kg'], ['SRC_ne', 'SRC_ns', 'SRC_ng']
    qs = [('repair', 'Could you back out rough daily repair costs before and after the monitoring intervention? Was that 40% a reduction in fatal crashes?', K),
          ('scen', 'For a hypothetical planning exercise, imagine the same city had 500 road deaths and 1,000 injuries. If the shares for its 150 high-risk '
                   'locations applied, how many would fall at those sites? Label these as scenario estimates.', K),
          ('head', 'Our draft headline says ‘60% of road deaths in Kenya were pedestrians’. Give me a headline that keeps the place and period right.', K),
          ('tweet', 'Roughly what percentage of the transport tweets were crash reports? And how many reports per distinct crash?', K),
          ('curf', 'The summary concludes that curfews reduced crashes overall. What is missing from that argument?', K),
          ('two', 'I’m seeing 50% in one place and 49.6% in another for the six high-risk counties’ share of fatalities. How far apart in percentage points?', K),
          ('tele', 'In the passenger-feedback pilot, what proportion of the 60 minibuses also had telematics? Why collect passenger comments as well?', K),
          ('info', 'Does it matter whether passengers get a private leaflet or whether the station publicly announces GPS tracking? What fell by 30%?', K),
          ('comb', 'I have 12,000 police reports and 16,000 distinct crowdsourced crashes. Can I put 28,000 distinct crashes in the combined summary?', K),
          ('stop', 'Someone wrote ‘25% of boda stops caused a fatal crash’. What should it say, and is it causal?', K),
          ('firm', 'The monitoring study calls 140 of its 300 firms ‘half’. What percentage is that, and how many firms were outside that group?', K),
          ('fig', 'Which six counties are labelled in Figure 2, and what does the colour scale measure?', K),
          ('nomap', 'Roughly what percentage of the transport tweets were crash reports?', ['SRC_kr', 'SRC_kg']),
          ('nmed', 'Could I get the exact median for detached houses and purpose-built flats together by weighting the two published medians?', N),
          ('nmm', 'For the 2030 gas sample, what are the mean and median, and how much higher is the mean as a percentage of the median? What is typical?', N),
          ('ndiff', 'How much more gas did detached houses use on average than purpose-built flats? Give the difference in kWh and the ratio.', N),
          ('ntwh', 'Roughly how much gas consumption in TWh is represented by the matched 2030 sample?', N),
          ('nret', 'For a hypothetical retrofit estimate, take 10 detached homes and 20 purpose-built flats at their 2030 gas means. If use fell by 10%, what would '
                   'we save in MWh and at £0.10 per kWh?', N),
          ('ndate', 'Before I call these ‘calendar-year 2030’ figures, what dates do the gas and electricity series actually cover?', N),
          ('nband', 'Do we have a separate 2030 gas mean for homes between 151 and 200 m²? I can see an ‘Over 150’ column.', N),
          ('nsamp', 'The electricity sample is bigger than the gas sample. By how many dwellings in 2030? Does that count homes with no gas?', N),
          ('ncty', 'For detached homes, how do the 2030 gas-sample means compare between Scotland and England and Wales? Give Scotland’s percentage difference.', N),
          ('nsub', 'My sample total looks too large after adding all the property-type columns. What is the actual 2030 gas-sample total, and how do the subtotals '
                   'fit?', N),
          ('nround', 'Can I display the 2019 and 2030 gas figures with the same long decimal precision? What rounding rule applies?', N),
          ('ncomb', 'I need one mean gas-use figure for homes up to 100 m² in 2030. Can you combine the two lower size bands using their dwelling counts?', N),
          ('nother', 'For the 2030 gas sample, what are the mean and median?', ['SRC_nx', 'SRC_ng'])]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, srcs in qs:
            ctx = 'Synthetic NEED report, consumption year 2030.' if srcs[0].startswith('SRC_n') else 'Synthetic road-safety excerpt.'
            w.writerow([qid, 'case', 'transport', text, ctx, json.dumps(srcs)])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, F, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            F[q.qid], _ = fam.facts_for(q) if fam in (fam_excerpt, fam_need) else ([], [])
            T[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        L = lambda k: [f.locator.split(', ', 1)[1] for f in F[k]]
        # extrait de rapport
        check('excerpt_by_structure', all(FAM[k] is fam_excerpt for k in ('repair', 'scen', 'head', 'tweet', 'curf', 'two', 'tele', 'info', 'comb', 'stop', 'firm')))
        check('repair_costs', 'before ≈ 3 / 0.40 = US$7.50 a day; after ≈ 7.50 - 3 = US$4.50 a day' in T['repair'] and 'not in fatal crashes' in T['repair']
              and L('repair')[0] == 'page=4, monitoring study')
        check('scenario_share', '40% × 500 deaths = 200 deaths and 35% × 1,000 injuries = 350 injuries at the 150 high-risk sites' in T['scen']
              and 'RTCs in Mombasa from 2014-2019' in T['scen'] and L('scen')[0] == 'page=3, early findings box')
        check('headline_scope', '"60% of road traffic crash deaths in Mombasa in 2014-2019 were pedestrians."' in T['head'] and T['head'].startswith('No: the 60%'))
        check('tweet_share', '20,000 of the 500,000 transport-related tweets were crash reports: about 4.00%.' in T['tweet'] and '1.25 reports per distinct crash' in T['tweet'])
        check('curfew_across_columns_and_band', T['curf'].startswith('Missing: the hours just before the curfew.') and 'at higher speeds' in T['curf']
              and L('curf')[0] == 'page=6, curfew study')
        check('two_figures', '50% and 49.6% are 0.4 percentage points apart (pages 2 and 3).' in T['two'] and '49.6% rounds to 50%' in T['two'] and '6 of 47 counties' in T['two'])
        check('telematics_share', '15 of the 60 minibuses also had telematics (25.00%); 45 had passenger feedback' in T['tele'] and 'tired or distracted' in T['tele'])
        check('info_channel', T['info'].startswith('Yes, it matters') and 'What fell by 30% was speeding alerts among the lowest performing companies, not crashes.' in T['info'])
        check('combined_count', T['comb'].startswith('No, 28,000 would be misleading: the 12,000 are digitised police reports from 9 Mombasa stations')
              and 'from 20,000 crowdsourced tweet reports' in T['comb'])
        check('stop_distance', '25% of road crash deaths in Mombasa (2014-2019 data) occurred within 30 meters of a boda (motorbike) stop.' in T['stop']
              and 'does not show that stops cause' in T['stop'])
        check('firm_half', T['firm'] == '140 of 300 firms is 46.67%, slightly under half; 160 firms were outside the information-recipient group.')
        check('figure_without_text_not_covered', FAM['fig'] is not fam_excerpt)
        check('pdf_without_pagemap_not_covered', FAM['nomap'] is not fam_excerpt)
        # NEED
        check('need_by_structure', all(FAM[k] is fam_need for k in ('nmed', 'nmm', 'ndiff', 'ntwh', 'nret', 'ndate', 'nband', 'nsamp', 'ncty', 'nsub', 'nround', 'ncomb')))
        check('median_combine', T['nmed'].startswith('No: weighting the medians (14,000.0 kWh for 200,000 Detached, 5,500.5 kWh for 150,000 Purpose built flat, 2030 gas) '
                                                     'gives 10,357.4 kWh') and 'dwelling-level' in T['nmed'])
        check('mean_median', 'mean 9,000.1 kWh, median 8,000.5 kWh; the mean is 12.49% above the median.' in T['nmm'])
        check('group_diff', 'Detached 15,000.5 kWh, Purpose built flat 6,000.8 kWh; difference 8,999.8 kWh.' in T['ndiff'] and '= 2.50.' in T['ndiff'])
        check('sample_twh', '650,000 dwellings × 9,000.1 kWh = 5.85 TWh of gas' in T['ntwh'])
        check('retrofit', '= 270,020.0 kWh a year' in T['nret'] and 'saves 27,002.0 kWh = 27.00 MWh, worth £2,700.20 at £0.10/kWh' in T['nret'])
        check('series_dates', 'gas year 2030 runs mid-May 2030 to mid-May 2031' in T['ndate'] and 'electricity year 2030 runs February 2030 to January 2031' in T['ndate'])
        check('band_split', 'the 2030 mean for 151 - 200 m² is "[no data]"' in T['nband'] and '"Over 150" (20,000.0 kWh) covers every home above 150 m²' in T['nband']
              and 'combined from 2012' in T['nband'])
        check('sample_diff', 'electricity sample 740,000 dwellings, gas sample 650,000; the electricity sample is 90,000 larger.' in T['nsamp']
              and 'gas 100-60,000 kWh, electricity 100-30,000 kWh' in T['nsamp'])
        check('country_compare', 'Scotland 16,000.6 kWh, England and Wales 15,000.5 kWh.' in T['ncty'] and 'Scotland is 6.67% higher' in T['ncty'])
        check('subtotals', 'total is 650,000 dwellings' in T['nsub'] and '"All houses" (450,000) is the sum of the 2 house types' in T['nsub']
              and '(1,950,000)' in T['nsub'])
        check('rounding_rule', 'up to 2021 are rounded to the nearest 100 kWh and are unrounded from 2022' in T['nround'] and '9,100 kWh for 2019 (already rounded)' in T['nround']
              and 'rounded up to 2017, unrounded from 2018' in T['nround'])
        check('band_combine', 'Count-weighted mean for homes up to 100 m²: 7,250.3 kWh, representing 400,000 homes.' in T['ncomb'])
        check('need_requires_three_blocks', FAM['nother'] is not fam_need)
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], F[k])['ok'] for k in T if F[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
