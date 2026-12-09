"""Contrôles sans modèle de la famille « séries annuelles d'un distributeur d'électricité » (itération 12) sur des classeurs
SYNTHÉTIQUES écrits ici (xlsx minimal, chaînes en ligne, cellules mises en forme sans valeur) : autres périodes (2001/2002 à
2006/2007), autres seuils, une baisse des demandes FBE, une perte publiée égale au calcul, une croissance stockée à 0.
  python civic3\\selftest_iter12.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_utility  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def cell(ref, v):
    if v is None:
        return f'<c r="{ref}" s="1"/>'
    if isinstance(v, str):
        return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'
    return f'<c r="{ref}"><v>{v!r}</v></c>'


def write_xlsx(path, rows, dim, extra_styled=()):
    letters = 'ABCDEFGHIJKLMNOP'
    xml_rows = []
    for i, r in enumerate(rows, 1):
        xml_rows.append(f'<row r="{i}">' + ''.join(cell(f'{letters[j]}{i}', v) for j, v in enumerate(r)) + '</row>')
    for ref in extra_styled:
        xml_rows.append(f'<row r="{ref[1:]}">{cell(ref, None)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<dimension ref="{dim}"/><sheetData>' + ''.join(xml_rows) + '</sheetData></worksheet>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', sheet)


HEAD = ['Year', 'Maximum kVA', 'Percent growth', 'Energy (kWh) sold', 'Percent energy growth (%)', 'Energy (kWh) purchased', 'Percent growth (%)',
        'Percent loss (%)', 'Power factor at system peak (%)', 'Average monthly load factor (%)', 'Number of customers']
ROWS = [('2001/2002', 1000000, 0.05, 5.0e9, 0.02, 5.4e9, 0.03, 0.074, None, None, 500000),
        ('2002/2003', 1100000, 0.1, 5.2e9, 0.04, 5.5e9, 0.0185, 0.0545, 0.95, 0.70, 520000),
        ('2003/2004', 1099950, 0, 5.3e9, 0.0192, 5.8e9, 0.0545, 0.0862, 0.96, 0.71, 600000),
        ('2004/2005', 1200000, 0.0909, 5.6e9, 0.0566, 6.1e9, 0.0517, 0.082, 0.97, 0.72, 610000),
        ('2005/2006', 1150000, -0.0417, 5.5e9, -0.0179, 6.2e9, 0.0164, 0.11, 0.98, 0.71, 640000),
        ('2006/2007', 1180000.5, 0.0261, 5.45e9, -0.00909090909, 5.9e9, -0.0484, 0.07627, 0.99, 0.73, 660000)]
FBE = [('03/04', 1000), ('04/05', 1234.5), ('05/06', 2000), ('06/07', 1800)]


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    write_xlsx(src / 'SRC_eu__electricity-use.xlsx', [HEAD] + [list(r) for r in ROWS], 'A1:P20', extra_styled=['B15', 'C18'])
    write_xlsx(src / 'SRC_fb__fbe-claims.xlsx', [['Year', 'Average FBE claims per year']] + [list(r) for r in FBE], 'A1:B5')
    cat = {'notes': 'Testville Electricity distributes power to all types of users from big firms to homes.\r\nData from 2001 - 2007.',
           'resources': [{'name': 'Test electricity use (2001 - 2007)', 'description': 'Annual statistics.'},
                         {'name': 'Test electricity use and revenue (2001 - 2007)', 'description': 'Revenue per sector.'},
                         {'name': 'Annual Free Basic Electricity Claims (2003/2004 - 2006/2007)',
                          'description': 'Free basic electricity is aimed at the indigent. Only indigent households who consume less than 100 kWh per month, are eligible.'},
                         {'name': 'Test Tariff Booklet 2006_2007.pdf', 'description': 'Tariff booklet, valid until 30 June 2007. Billing information.'}]}
    (src / 'SRC_ca__CatalogueRecord.json').write_text(json.dumps(cat), encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    qs = [('acc', 'Compare 2002/2003 with 2006/2007. What percentage change is there in customer accounts, and what percentage change in energy sold, using 2002/2003 as the base for each?'),
          ('rule', 'Under the consumption test quoted in the frozen FBE catalogue description alone, how would 99 kWh and exactly 100 kWh in a month be treated?'),
          ('cal', 'Can I label the final record simply "calendar year 2007", with a known January-to-December interval?'),
          ('fchg', 'How did the reported average FBE claims figure change from 05/06 to 06/07? Give the absolute change and the percentage relative to 05/06.'),
          ('finv', 'What period labels and how many records are supplied in the free-basic-electricity claims workbook?'),
          ('screen', 'For a hypothetical retrospective screen, keep periods with reported loss strictly above 8% and at least 600,000 customer accounts. Which period labels qualify?'),
          ('kva', 'Can we recover exact annual kWh simply by multiplying maximum kVA by 8760 and the average monthly load factor in this file?'),
          ('fmax', 'Which supplied period has the largest reported average FBE claims figure?'),
          ('peak', 'For a hypothetical peak-power estimate in 2004/2005, use P(kW)=S(kVA)×the recorded power factor. What does that formula give?'),
          ('frac', 'The 04/05 claims figure has a fractional value. What is it to two decimals?'),
          ('share', 'Match 06/07 in the FBE workbook to 2006/2007 in the utility series. What percentage is the average FBE claims indicator divided by all customer accounts?'),
          ('dir', 'From 2004/2005 to 2005/2006, did sales and purchases move in the same direction?'),
          ('lchk', 'For 2002/2003, compare the published loss percentage with 100×(purchased−sold)/purchased.'),
          ('msold', 'Which period has the highest energy sold in this file? Give its value in GWh.'),
          ('grow', 'How much did energy sold grow in 2006/2007 relative to 2005/2006? Report an ordinary percentage.'),
          ('blank', 'For 2001/2002, the power factor and monthly load-factor cells are blank. Are these reported as zero?'),
          ('first', 'The first period already has a growth figure. What percentage is published for maximum kVA in 2001/2002?'),
          ('pool', 'For 2003/2004 through 2005/2006 combined, what loss percentage follows from total purchases minus total sales? How does it compare with a simple average?'),
          ('gap', 'For 2006/2007, how much purchased energy was not sold?'),
          ('zero', 'The dashboard says zero peak growth for 2003/2004. Was maximum kVA exactly unchanged?'),
          ('pop', 'The electricity sheet looks longer than its data. How many period records are actually populated, and what are the first and last period labels?'),
          ('acct', 'For 2006/2007, what is energy sold per reported customer account?'),
          ('mkva', 'When was the largest recorded maximum kVA, and how large was it?'),
          ('rev', 'Do the supplied files alone let us calculate actual electricity-billing revenue for 2006/2007?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, 'Frozen synthetic utility workbooks.', json.dumps([m['Source_ID'] for m in man])])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_utility for q in qs))
        check('accounts_and_sales', 'customer accounts changed by 26.92%' in T['acc'] and 'energy sold changed by 4.81%' in T['acc'])
        check('fbe_rule_strict_threshold', '99 kWh meets it' in T['rule'] and '100 kWh does not meet it' in T['rule'] and 'indigent' in T['rule'])
        check('calendar_label', T['cal'].startswith('No: the final record is labelled "2006/2007"') and 'valid until 30 June 2007' in T['cal'])
        check('fbe_decrease_wording', 'a decrease of 200 (-10.00% relative to 05/06)' in T['fchg'])
        check('fbe_inventory', '4 records, labelled 03/04 to 06/07' in T['finv'] and 'Average FBE claims per year' in T['finv'])
        check('loss_screen', T['screen'].startswith('3 period labels qualify') and '2003/2004 (loss 8.62%' in T['screen'] and '2006/2007' not in T['screen'])
        check('kva_not_energy', T['kva'].startswith('No:') and f'{1180000.5 * 8760 * 0.73 / 1e6:,.2f} GWh' in T['kva'])
        check('fbe_max', T['fmax'].startswith('05/06 has the largest') and '2,000' in T['fmax'])
        check('peak_power', '1,164,000.00 kW' in T['peak'])
        check('fbe_fraction', '1,234.50' in T['frac'])
        check('fbe_share', '0.27%' in T['share'] and 'less than 100 kWh' in T['share'])
        check('direction', T['dir'].startswith('No:') and '-1.79%' in T['dir'] and '1.64%' in T['dir'] and '+2.80 percentage points' in T['dir'])
        check('loss_check_equal', 'published loss is 5.45%' in T['lchk'] and 'gives 5.45%' in T['lchk'] and 'differ' not in T['lchk'])
        check('max_sold', T['msold'].startswith('2004/2005 has the highest') and '5,600.00 GWh' in T['msold'])
        check('sold_growth', 'grew by -0.91%' in T['grow'])
        check('blank_cells', 'cells I2 and J2 hold no value' in T['blank'] and '7.40%' in T['blank'])
        tp, ts = 5.8e9 + 6.1e9 + 6.2e9, 5.3e9 + 5.6e9 + 5.5e9
        check('pooled_loss', f'{100 * (tp - ts) / tp:.2f}%' in T['pool'] and f'{(8.62 + 8.2 + 11) / 3:.2f}%' in T['pool'])
        check('first_growth', '5.00% growth in maximum kVA for 2001/2002' in T['first'] and 'first record' in T['first'])
        check('unsold_gap', '450.00 GWh' in T['gap'] and '7.63%' in T['gap'])
        check('zero_growth', '1,100,000 in 2002/2003 to 1,099,950 in 2003/2004' in T['zero'] and '-50 kVA' in T['zero'])
        check('populated', T['pop'].startswith('6 period records are populated, from 2001/2002') and 'A1:P20' in T['pop'])
        check('per_account', '8,257.58 kWh' in T['acct'] and 'to all types of users from big firms to homes' in T['acct'])
        check('max_kva', '1,200,000 kVA, in 2004/2005' in T['mkva'])
        check('revenue_missing_input', T['rev'].startswith('No:') and 'Test electricity use and revenue (2001 - 2007)' in T['rev'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
