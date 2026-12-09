"""Contrôles sans modèle de la famille « articles fournis en PDF et en HTML » (itération 11) sur un article SYNTHÉTIQUE écrit
ici (Doe et al., 2030) : page HTML à balises citation_*, PDF de trois pages fabriqué ici (police Type1 à largeurs et table de
différences, texte positionné), tableaux à colonnes, tableau à scénarios dont les intervalles tiennent sur deux lignes et
dont la suite est sur la page suivante, liste d'exigences à identifiants, tableau d'effectifs « n (%) », rapports de cotes.
  python civic3\\selftest_iter11.py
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
import fam_papers  # noqa: E402
import pdfdoc  # noqa: E402
import run  # noqa: E402

RESULTS = []
DOI = '10.9999/journal.test.0000001'


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


DIFF = {0x96: 'endash', 0xb3: 'greaterequal', 0xb1: 'plusminus', 0x92: 'quoteright'}
REV = {'–': 0x96, '≥': 0xb3, '±': 0xb1, '’': 0x92}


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


def page_stream(items):
    """items : [(x, y, texte), ...] en points, corps 9."""
    return b'\n'.join(b'BT /F1 9 Tf 1 0 0 1 %.1f %.1f Tm ' % (x, y) + pstr(t) + b' Tj ET' for x, y, t in items)


def make_pdf(pages):
    objs = {}
    objs[1] = b'<< /Type /Catalog /Pages 2 0 R >>'
    kids = []
    nxt = 5
    for items in pages:
        data = zlib.compress(page_stream(items))
        objs[nxt] = b'<< /Length ' + str(len(data)).encode() + b' /Filter /FlateDecode >>\nstream\n' + data + b'\nendstream'
        objs[nxt + 1] = b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R >> >> /Contents ' + str(nxt).encode() + b' 0 R >>'
        kids.append(nxt + 1)
        nxt += 2
    objs[2] = b'<< /Type /Pages /Kids [' + b' '.join(b'%d 0 R' % k for k in kids) + b'] /Count ' + str(len(kids)).encode() + b' >>'
    widths = ' '.join(['500'] * 224)
    objs[3] = b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 32 /LastChar 255 /Widths [' + widths.encode() + b'] /Encoding 4 0 R >>'
    objs[4] = b'<< /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [' + ' '.join(f'{k} /{v}' for k, v in sorted(DIFF.items())).encode() + b'] >>'
    out = bytearray(b'%PDF-1.4\n')
    for k in sorted(objs):
        out += f'{k} 0 obj\n'.encode() + objs[k] + b'\nendobj\n'
    out += b'trailer << /Root 1 0 R >>\n%%EOF\n'
    return bytes(out)


def rows_at(y0, rows, step=12):
    items = []
    for k, cells in enumerate(rows):
        for x, t in cells:
            items.append((x, y0 - k * step, t))
    return items


def build_pdf():
    foot = lambda n: [(36, 30, f'TEST | https://doi.org/{DOI} June 1, 2030'), (540, 30, f'{n} / 3')]
    p1 = [(36, 760, 'Testing access to towns in Testland in 2029'), (36, 740, 'Published: June 1, 2030')] + foot(1)
    t1 = rows_at(700, [[(36, 'Table 1. Percentage of households owning a means of transport by county.')],
                       [(36, 'ID'), (80, 'County Name'), (250, 'Bicycle'), (330, 'Car'), (420, 'Total')],
                       [(36, '1'), (80, 'Alpha'), (255, '10.0'), (335, '5.0'), (425, '15.0')],
                       [(36, '2'), (80, 'Beta'), (255, '4.0'), (335, '2.5'), (425, '6.5')],
                       [(36, '3'), (80, 'Gamma'), (255, '8.0'), (335, '1.0'), (425, '9.0')],
                       [(36, f'https://doi.org/{DOI}.t001')]])
    t2a = rows_at(560, [[(36, 'Table 2. Share within 1 hour for three scenarios.')],
                        [(36, 'Province'), (80, 'ID County Name'), (200, 'Scenario 1'), (300, 'Scenario 2'), (400, 'Scenario 3')],
                        [(36, 'North'), (80, '1'), (95, 'Alpha'), (200, '20.50[18.1–'), (300, '40.00[35.5–'), (400, '61.25[55.75–')],
                        [(200, '23.2]'), (300, '44.4]'), (400, '66.6]')]])
    p2 = t1 + t2a + [(36, 480, '(Continued )')] + foot(2)
    t2b = rows_at(760, [[(36, 'Table 2. (Continued)')],
                        [(36, 'Province'), (80, 'ID County Name'), (200, 'Scenario 1'), (300, 'Scenario 2'), (400, 'Scenario 3')],
                        [(80, '2 Beta'), (200, '10.00[8.0–'), (300, '25.00[22.5–'), (400, '27.10[24.0–')],
                        [(200, '12.0]'), (300, '28.0]'), (400, '29.90]')],
                        [(80, '3 Gamma'), (200, '30.0[28.0–32.0]'), (300, '33.00[31.0–'), (352, '50.00[45.00–')],
                        [(300, '35.0]'), (352, '55.50]')],
                        [(36, 'The mean speed was varied by ±20% to define an upper and lower bound of uncertainty.')],
                        [(36, f'https://doi.org/{DOI}.t002')]])
    t3 = rows_at(640, [[(36, 'Table 3. Requirements analysed.')],
                       [(36, 'Critical'), (100, 'CA.1'), (150, 'Unevenness saved by ramps')],
                       [(100, 'CA.2'), (150, 'Wide enough pavement')],
                       [(100, 'CA.3'), (150, 'Existence of step free access road crossing at a distance less than 80 m')],
                       [(36, 'Critical'), (100, 'CS.1'), (150, 'Bus shelter side/ centre, min step access. 1.00 m')],
                       [(100, 'CS.2'), (150, 'Existence of bus shelter')],
                       [(36, 'Noncritical'), (100, 'NCA.1'), (150, 'Tree trenches covered or flush with pavement')],
                       [(36, 'Noncritical'), (100, 'NCS.1'), (150, 'Braille signpost')],
                       [(100, 'NCS.2'), (150, 'Digital display information panel')],
                       [(100, 'NCS.3'), (150, 'Digital display with audible information available')],
                       [(36, f'https://doi.org/{DOI}.t003')]])
    t4 = rows_at(500, [[(36, 'Table 4. Characteristics of household heads (N = 120).')],
                       [(36, 'Gender')], [(36, 'Male'), (300, '60 (52.2)')], [(36, 'Female'), (300, '55 (47.8)')], [(36, 'Missing')],
                       [(36, 'Availability of green spaces in community (n = 120)')], [(36, 'Yes'), (300, '40 (33.3)')], [(36, 'No'), (300, '80 (66.7)')],
                       [(36, 'Use of green spaces in community (n = 40)')], [(36, 'Yes'), (300, '20 (50.0)')], [(36, 'No'), (300, '20 (50.0)')],
                       [(36, 'Frequency of green space use (n = 20)')], [(36, 'Daily'), (300, '3 (15.0)')], [(36, '1x/Week'), (300, '4 (20.0)')],
                       [(36, 'Once/Month'), (300, '5 (25.0)')], [(36, 'Occasionally'), (300, '8 (40.0)')],
                       [(36, 'Proximity of house to preferred green space (n = 20)')], [(36, '<50m'), (300, '6 (30.0)')], [(36, '50 – 99m'), (300, '3 (15.0)')],
                       [(36, '100 – 199m'), (300, '5 (25.0)')], [(36, '≥200m'), (300, '6 (30.0)')],
                       [(36, f'https://doi.org/{DOI}.t004')]], step=11)
    t5 = rows_at(220, [[(36, 'Table 5. Association of green space development at home and district characteristics.')],
                       [(36, 'Characteristics'), (250, 'Crude Odds ratio (95% CI)'), (400, 'Adjusted Odds ratio (95% CI)')],
                       [(36, 'High-income'), (250, '0.40 (0.25, 0.60)'), (400, '0.90 (0.70, 1.20)')],
                       [(36, f'https://doi.org/{DOI}.t005')]])
    p3 = t2b + t3 + t4 + t5 + foot(3)
    return make_pdf([p1, p2, p3])


HTML = f'''<html><head><title>Testing access to towns</title>
<meta name="citation_doi" content="{DOI}"><meta name="citation_author" content="Jane Q. Doe"><meta name="citation_author" content="Ann Roe">
<meta name="citation_date" content="Jun 1, 2030"><meta name="citation_title" content="Testing access to towns in Testland in 2029"></head><body>
<h2>Abstract</h2><p>Three travel scenarios were considered: i) walking only (least optimistic), ii) vehicle only (most optimistic), and iii) walking followed by bus
transport (most pragmatic).</p>
<h2>Methods</h2><p>The analysis was conducted at 5 km spatial resolution. Data collection took place in March, 2029. The satellite images used were captured on
the following dates: 2020–2020/05/01 from Landsat 5, and 2028–2028/09/30 from Landsat 9. For Landsat 5, the NIR range is band 4 and red range is band 3 whereas
for Landsat 9, the NIR range is band 5 and red range is band 4.</p>
<p>Conducted between March and May 2029, the research covers every stop. Non-critical requirements, while important according to regulations, can be managed by
people with physical disabilities without significantly affecting their autonomy and safety when using public transport.</p>
<h2>Results</h2><p>A total of 160 urban centres were digitised. Two counties (Alpha and Beta) contained 40 (30%) urban areas. Nationally, the mean travel time to
nearest urban centre was 300.0 minutes [20% uncertainty range: 250.0 to 360.0 minutes] for the least optimistic scenario (walking only) and 50.0 minutes
[40.0–60.0 minutes range] for the most optimistic scenario (vehicle only). For the pragmatic scenario (walking followed by bus), the average travel time to the
nearest urban area was 120.0 minutes [100.0–150.0 minutes range]. Based on the most optimistic scenario, the most marginalised counties with an average travel
time of more than 2-hours included Gamma. In addition to this county, the pragmatic scenario, also identified Beta and Alpha counties as having an average travel
time of more than 120 minutes.</p>
<p>A total of 200 bus stops in Testtown were assessed using in-situ observations. Of these, 20 lacked any form of identification. Nevertheless, these stops
were not entirely excluded from the analysis. For the remaining 180 stops, all requirements were reviewed. Pavements must be at least 1.20 metres wide (CA2) to
facilitate passage. Twelve bus stops (6.00%) are equipped with bus information displays (NCS2) like the one in Fig 3. None of these stops have an audible
announcement system (NCS3).</p>
<h2>References</h2><p>1. Nothing to see here (99%).</p></body></html>'''


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_ph__paper.html').write_text(HTML, encoding='utf-8')
    (src / 'SRC_pp__paper.pdf').write_bytes(build_pdf())
    (src / 'SRC_sg__SourceGuide.md').write_text('# Source packet\nPDF and HTML versions of each article.\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    qs = [('own', 'Between Alpha and Beta, which has lower total transport-asset ownership, and which has the lower pragmatic one-hour access share?'),
          ('upper', 'Suppose a fund accepts a county only when its scenario-3 one-hour access share is below 30% even at the upper end of the published range. '
                    'Among Alpha, Beta and Gamma, who qualifies?'),
          ('order', 'Prioritise Alpha, Beta and Gamma by the largest share outside one hour under scenario 2. What is the order?'),
          ('range', 'For Gamma in scenario 3, what share is outside the one-hour zone? Please carry through the uncertainty range.'),
          ('join', 'Which counties join the more-than-two-hour mean-travel-time list when the paper moves from vehicle only to its pragmatic scenario?'),
          ('saving', 'How much shorter is national mean travel time in the pragmatic scenario than in walking only, in minutes and as a percentage?'),
          ('share', 'The results call 40 urban areas “30%” of the 160 total. Is that arithmetic consistent?'),
          ('prag', 'Which travel scenario should I use if I want the paper’s “most pragmatic” estimate, and what journey does it represent?'),
          ('street', 'Could I use the study to tell a resident which side of their street has a safe step-free route?'),
          ('split', 'How many checklist requirements are critical and non-critical, and how are they split between reaching the stop and the stop itself?'),
          ('count', 'The results say 49.50% meet all critical access requirements, or 55.00% after excluding the unidentified stops. What single whole-number count is '
                    'consistent with both rounded percentages?'),
          ('stop', 'Here is a hypothetical stop: the approach pavement is 1.10 m wide, the step-free crossing is 70 m away, and the shelter entrance is 1.05 m wide. '
                   'Which pass and which fail?'),
          ('flow', 'For the survey flow diagram, how many stops received the full checklist?'),
          ('display', 'How many stops had an information display, and how many of those displays also offered audible announcements?'),
          ('fieldwork', 'Is this a 2030 survey of the stops? What period was the fieldwork actually carried out in?'),
          ('gender', 'Table 4 labels the sample as 120, but the male and female rows do not add up to that. How many gender responses are unaccounted for?'),
          ('bands', 'I want to count users whose preferred green space is less than 150 metres from home. Can we get one exact count from the distance bands?'),
          ('weekly', 'Among the green-space users, how many said they went at least once a week?'),
          ('whole', 'What percentage of the whole household sample actually reported using a community green space?'),
          ('oddsr', 'In the home-greening results, does the high-income district row still clearly show lower odds after adjustment?'),
          ('dates', 'What dates should I put next to the household interviews and the latest NDVI image?'),
          ('ndvi', 'For a hypothetical pixel, Landsat 9 band 5 is 0.50 and band 4 is 0.10. What NDVI does the paper’s method give, and would I use those same band '
                   'numbers for its Landsat 5 image?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, 'Doe et al. (2030), supplied paper. Use its printed figures.', json.dumps([m['Source_ID'] for m in man])])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        pages = pdfdoc.read_pdf((data / 'sources' / 'SRC_pp__paper.pdf').read_bytes())
        check('pdf_reader_pages_and_glyphs', len(pages) == 3 and any('≥200m' in s for _, segs in pages[2] for _, s in segs))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_papers for q in qs))
        check('ownership_and_access', T['own'].startswith('Beta has the lower total') and '15.0% of households in Alpha against 6.5% in Beta' in T['own']
              and 'pragmatic scenario 3: 61.25% [55.75–66.6]' in T['own'] and '27.1% [24–29.9] in Beta' in T['own'])
        check('upper_bound_with_continued_table', T['upper'].startswith('Only Beta qualifies') and '29.9% for Beta' in T['upper'] and '55.5% for Gamma' in T['upper'])
        check('outside_order_merged_cells', 'Beta 75.00%, Alpha 60.00% and Gamma 67.00%' not in T['order'] and 'Beta 75.00%, Gamma 67.00% and Alpha 60.00%' in T['order'])
        check('outside_range_and_note', '50.00% of the population' in T['range'] and '44.50% to 55.00%' in T['range'] and 'not a 95% confidence interval' in T['range'])
        check('two_hour_join', T['join'].startswith('Beta and Alpha join'))
        check('travel_time_saving', '180.0 minutes shorter' in T['saving'] and '60.00%' in T['saving'])
        check('printed_share', '40 of the 160 urban centres is 25.00%' in T['share'] and 'about 48 centres' in T['share'])
        check('pragmatic_definition', 'scenario 3' in T['prag'] and 'walking followed by bus transport' in T['prag'])
        check('street_level', T['street'].startswith('No:') and '5 km grid' in T['street'])
        check('requirement_split', '5 critical and 4 non-critical' in T['split'] and '3 for reaching the stop (CA.1–CA.3)' in T['split'] and '3 for the stop itself (NCS.1–NCS.3)' in T['split']
              and '1 for reaching the stop (NCA.1)' in T['split'])
        check('count_from_percentages', T['count'].startswith('99 stops') and 'all 200' in T['count'] and 'the 180 identified' in T['count'])
        check('hypothetical_stop', 'Fail: pavement width 1.10 m against at least 1.20 m (CA.2' in T['stop'] and 'less than 80 m (CA.3' in T['stop']
              and 'shelter entrance 1.05 m wide against a minimum of 1.00 m (CS.1' in T['stop'])
        check('survey_flow', '180 of the 200 assessed stops' in T['flow'] and 'other 20' in T['flow'])
        check('displays_number_word', T['display'].startswith('12 stops (6.00%)') and 'none of them (0)' in T['display'])
        check('fieldwork_vs_publication', 'between March and May 2029' in T['fieldwork'] and 'published on June 1, 2030' in T['fieldwork'])
        check('gender_gap', T['gender'].startswith('5 gender responses') and 'is 115' in T['gender'] and '60 / 115 = 52.17%' in T['gender'])
        check('distance_bands', 'minimum of 9 users' in T['bands'] and 'maximum of 14' in T['bands'])
        check('weekly_use', T['weekly'].startswith('7 of the 20') and '(35.00%)' in T['weekly'])
        check('whole_sample_use', T['whole'].startswith('16.67% of the whole household sample') and '20 of 120' in T['whole'])
        check('odds_ratio_change', 'adjusted odds ratio of 0.90 (0.70, 1.20)' in T['oddsr'] and 'includes 1' in T['oddsr'])
        check('survey_and_image_dates', 'March, 2029' in T['dates'] and '2028/09/30 (Landsat 9)' in T['dates'])
        check('ndvi', '= 0.667' in T['ndvi'] and 'Landsat 5 the same formula uses band 4 (NIR) and band 3 (red)' in T['ndvi'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
