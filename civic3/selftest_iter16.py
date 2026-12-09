"""Contrôles sans modèle de la famille « table de simulations et dictionnaire » (itération 16) sur des fichiers SYNTHÉTIQUES
écrits ici : 40 lignes de simulation avec les mêmes en-têtes, un dictionnaire xlsx (Heating_Usage au lieu de Heating_Energy,
plage HVAC « 0.5 to 3.5 »), une autre météo (2050), d'autres lignes citées, deux notes discordantes, un autre critère de
sélection et une égalité d'arrondi construite exprès au 3e rang. Les valeurs attendues sont recalculées ici, ligne à ligne.
  python civic3\\selftest_iter16.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_simstock  # noqa: E402
import run  # noqa: E402

RESULTS = []
HEAD = ('Simple_Building_Energy_Rating,Weather_File,Building_Type,Renewable_Energy_Usage,Floor_Insulation_U-Value,Door_Insulation_U-Value,'
        'Roof_Insulation_U-Value,Window_Insulation_U-Value,Wall_Insulation_U-Value,Building_Energy_Rating,HVAC_Efficiency,Domestic_Hot_Water_Usage,'
        'Building_Orientation,Lighting_Density,Occupancy_Level,Equipment_Density,Heating_Setpoint_Temperature,Heating_Setback_Temperature,Air_Change_Rate,'
        'Window_to_Wall_Ratio,Total_Building_Area,Total_Heating_Energy,Water_Systems_Energy,Interior_Lighting_Energy,Interior_Equipment_Energy,Heating_Energy,'
        'Photovoltaic_Power,Total_Electricity_Energy,Electricity_Primary_Conversion_Factor,Heating_Primary_Conversion_Factor,Energy_Use_Intensity').split(',')
OUTPUTS = {'Simple_Building_Energy_Rating', 'Total_Heating_Energy', 'Water_Systems_Energy', 'Interior_Lighting_Energy', 'Interior_Equipment_Energy',
           'Heating_Energy', 'Photovoltaic_Power', 'Total_Electricity_Energy', 'Energy_Use_Intensity'}
UNITS = {'HVAC_Efficiency': '0.5 to 3.5', 'Total_Building_Area': 'kWh/year', 'Occupancy_Level': 'Person', 'Photovoltaic_Power': 'kWh/year',
         'Domestic_Hot_Water_Usage': 'liter/m²/day', 'Lighting_Density': 'W/m²', 'Total_Heating_Energy': 'kWh/year'}
DESCS = {'Total_Building_Area': 'Total_Building_Area: The total area of the building.', 'Occupancy_Level': 'Occupancy_Level: The number of people in the building.',
         'Photovoltaic_Power': 'Photovoltaic_Power: Energy generated annually by photovoltaic systems.',
         'Total_Heating_Energy': 'Total_Heating_Energy: The total annual energy usage for heating including heating and water.'}
AREA = {'Detached': 140.5, 'Terraced': 92.25, 'Bungalow': 80.0, 'Semi Detached': 110.75}
SHORT_EUI = [19.5, 19.6, 20.113, 20.114, 25.0, 26.0, 27.0, 28.0, 29.0]


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def rows():
    out = []
    for i in range(40):
        r = {}
        r['Weather_File'] = 'Historical' if i % 2 == 0 else '2050'
        r['Building_Type'] = ['Detached', 'Terraced', 'Bungalow', 'Semi Detached'][i % 4]
        r['Renewable_Energy_Usage'] = 'Yes' if i % 3 == 0 else 'No'
        r['HVAC_Efficiency'] = [0.4, 1.5, 2.5, 3.6, 3.0][i % 5]
        r['Wall_Insulation_U-Value'] = 0.6 if i % 7 == 3 else 0.3
        for k, h in enumerate(('Floor_Insulation_U-Value', 'Door_Insulation_U-Value', 'Roof_Insulation_U-Value', 'Window_Insulation_U-Value')):
            r[h] = round(0.1 + 0.05 * ((i + k) % 6), 2)
        r['Building_Energy_Rating'] = ['A2', 'B1', 'C3', 'D1', 'E2', 'G'][i % 6]
        r['Simple_Building_Energy_Rating'] = r['Building_Energy_Rating'][0] if i not in (7, 8) else 'F'
        r['Domestic_Hot_Water_Usage'] = [1.5, 0.5, 2.5][i % 3]
        r['Building_Orientation'] = (45 * i) % 360
        r['Lighting_Density'] = [5, 7, 9][i % 3]
        r['Occupancy_Level'] = 2 + i % 4
        r['Equipment_Density'] = 10 + i % 7
        r['Heating_Setpoint_Temperature'] = 18 + i % 4
        r['Heating_Setback_Temperature'] = 10 + i % 3
        r['Air_Change_Rate'] = [0.35, 0.7, 1.35][i % 3]
        r['Window_to_Wall_Ratio'] = [20, 40, 60][i % 3]
        r['Total_Building_Area'] = AREA[r['Building_Type']]
        he, wse = round(5000 + 137.25 * i, 2), round(800 + 11.5 * i, 2)
        r['Heating_Energy'], r['Water_Systems_Energy'] = he, wse
        r['Total_Heating_Energy'] = round(he + wse + (0.01 if i == 5 else 0.0), 2)
        r['Interior_Lighting_Energy'], r['Interior_Equipment_Energy'] = round(300 + 3.5 * i, 2), round(2000 + 21.25 * i, 2)
        r['Photovoltaic_Power'] = round(100.5 * (i % 3), 3)
        r['Total_Electricity_Energy'] = round(r['Interior_Lighting_Energy'] + r['Interior_Equipment_Energy'] - r['Photovoltaic_Power'] + 40.125, 3)
        r['Electricity_Primary_Conversion_Factor'] = 1.83
        r['Heating_Primary_Conversion_Factor'] = 1.1 if i % 2 else 1.83
        r['Energy_Use_Intensity'] = 100 + 7.25 * i + 0.123456789 * (i % 5)
        out.append(r)
    sl = [i for i, r in enumerate(out) if r['Weather_File'] == 'Historical' and r['Building_Type'] == 'Detached' and r['Renewable_Energy_Usage'] == 'No'
          and r['HVAC_Efficiency'] >= 2 and r['Wall_Insulation_U-Value'] <= 0.5]
    # rangs construits : le 3e et le 4e à pleine précision arrondissent tous deux à 20.11, le 4e ayant la ligne la plus petite
    order = sorted(sl, key=lambda i: -i)
    for v, i in zip(SHORT_EUI, order):
        out[i]['Energy_Use_Intensity'] = v
    r = out[2]
    r['Energy_Use_Intensity'] = (r['Total_Heating_Energy'] / r['HVAC_Efficiency'] * r['Heating_Primary_Conversion_Factor']
                                 + r['Total_Electricity_Energy'] * r['Electricity_Primary_Conversion_Factor']) / r['Total_Building_Area']
    return out, sorted(sl)


def cell(ref, v):
    return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'


def write_xlsx(path, grid):
    letters = 'ABCDE'
    xml = ''.join(f'<row r="{i}">' + ''.join(cell(f'{letters[j]}{i}', v) for j, v in enumerate(r)) + '</row>' for i, r in enumerate(grid, 1))
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<dimension ref="A1:E{len(grid)}"/><sheetData>' + xml + '</sheetData></worksheet>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="ReadMe" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', sheet)


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    rs, sl = rows()
    with (src / 'SRC_c1__simulations_v9.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        for r in rs:
            w.writerow([repr(r[h]) if isinstance(r[h], float) else r[h] for h in HEAD])
    grid = [['CSV_Paramters_Name', 'Type', 'Paramters_Name', 'Unit', 'Description ']]
    for h in HEAD:
        nm = 'Heating_Usage' if h == 'Heating_Energy' else h
        grid.append([nm, 'Output' if h in OUTPUTS else 'Input', nm.replace('_', ' '), UNITS.get(h, 'Numeric'), DESCS.get(h, f'{nm}: test description.')])
    write_xlsx(src / 'SRC_x1__ReadMe_test.xlsx', grid)
    (src / 'SRC_n1__SourceNote.txt').write_text('Test note. The study describes physics-based simulations using EnergyPlus and construction templates, not a municipal '
                                               'address census. CSV line references count the header as line1.', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(),
                    'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    base = 'Test simulation CSV and ReadMe. CSV line 1 is the header. Round other results to two decimals, HALF_UP, only at the end.'
    short = base + (' Shortlist: Historical weather, Detached type, renewable usage No, HVAC_Efficiency ≥ 2, Wall_Insulation_U-Value ≤ 0.5. Rank by full-precision '
                    'Energy_Use_Intensity ascending, then CSV line number.')
    qs = [('chg', base, 'CSV lines 6 and 7 are compared. What is the percentage EUI change from line 7 to line 6? Can I attribute that entire change just to their '
                        'different HVAC parameter?'),
          ('gm', base, 'I averaged the two weather-group mean EUIs. What is the actual all-row mean, and what does equal weighting of those two group means give?'),
          ('rat', base, 'How many rows have a Simple_Building_Energy_Rating that disagrees with the first letter of Building_Energy_Rating?'),
          ('fm', base, 'Within 2050 weather only, what are the mean EUI values for Renewable_Energy_Usage=No and Yes? Give Yes minus No.'),
          ('frm', base, 'For a formula check on CSV line 4, calculate (Total_Heating_Energy/HVAC_Efficiency × Heating_Primary_Conversion_Factor + '
                        'Total_Electricity_Energy × Electricity_Primary_Conversion_Factor)/Total_Building_Area. Does it match the reported Energy_Use_Intensity?'),
          ('cmp', base, 'For CSV line 5, does lighting plus equipment minus photovoltaic generation reproduce Total_Electricity_Energy? Can we assign that gap to a '
                        'particular missing component?'),
          ('add', base, 'For the first data record, add Heating_Energy and Water_Systems_Energy. How far is it from the reported Total_Heating_Energy?'),
          ('dbl', base, 'Should I add Total_Heating_Energy, Heating_Energy and Water_Systems_Energy together to get annual heat demand?'),
          ('key', base, 'Can I join the simulations by Total_Building_Area as if it were a building ID? Is it a suitable unique key?'),
          ('hdr', base, 'Our import expects Heating_Usage, but the CSV lookup fails. What are the actual mismatching headers?'),
          ('cnt', base, 'How many data rows are actually in this CSV? Should I describe that as the number of real homes surveyed?'),
          ('wth', base, 'Could you separate the Historical and 2050 weather cases for me? Give their row counts.'),
          ('ua', base, 'What unit does the workbook give Total_Building_Area? Can we use that unit as a floor-area measure?'),
          ('up', base, 'Is Occupancy_Level a number of people or people per square metre according to the workbook?'),
          ('ul', base, 'A chart labels Photovoltaic_Power in kW. Does the supplied dictionary support that label?'),
          ('rng', base, 'The workbook gives 0.5 to 3.5 as the HVAC parameter range. What minimum and maximum are in the CSV, and how many rows fall below or above?'),
          ('lp', base, 'Use the lighting density in the first data record for a hypothetical 200 m² room operated for 1000 hours per year. What power and energy?'),
          ('hwe', base, "Take the first record's hot-water rate, a hypothetical 100 m² building and 30 days. Assume water density 1 kg/L, heat capacity 4.2 kJ/(kg·K), "
                        'a 40 K temperature rise and a boiler efficiency 0.9. Give useful and input energy in kWh.'),
          ('hwv', base, "For a hypothetical 100 m² building, apply the first record's Domestic_Hot_Water_Usage for 30 days. How many litres per day and per year?"),
          ('gl', base, 'For a hypothetical 50 m² wall, apply the Window_to_Wall_Ratio values from CSV lines 2 and 3. Give the glazed area for each.'),
          ('sb', short, 'Someone wants to add an upper HVAC bound of 3 as a cleanup rule. How many shortlisted rows would that exclude?'),
          ('sc', short, 'How many simulation rows meet this shortlist?'),
          ('sr', short, 'We can review 3 shortlisted configurations. If the spreadsheet rounds EUI to two decimals before sorting and uses CSV line as the tie-break, '
                        'does it select the same 3rd record?'),
          ('sf', short, 'Which shortlisted simulation should we inspect first if we want the lowest EUI?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, ctx, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
    return data, rs, sl


def q2(x):
    return f'{Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):,}'


def main():
    with tempfile.TemporaryDirectory() as t:
        data, rs, sl = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_simstock for q in qs))
        L = lambda k: rs[k - 2]
        e = 'Energy_Use_Intensity'
        a, b = L(6), L(7)
        diff = [h for h in HEAD if h not in OUTPUTS and a[h] != b[h] and h != 'HVAC_Efficiency']
        check('line_change', f'{q2(100 * (a[e] - b[e]) / b[e])}%' in T['chg'] and f'{len(diff)} other input parameters' in T['chg'])
        allm = sum(r[e] for r in rs) / len(rs)
        gm = {w: [r[e] for r in rs if r['Weather_File'] == w] for w in ('Historical', '2050')}
        eq = sum(sum(v) / len(v) for v in gm.values()) / 2
        check('group_means', q2(allm) in T['gm'] and q2(eq) in T['gm'])
        check('rating_mismatch', T['rat'].startswith('2 rows'))
        no = [r[e] for r in rs if r['Weather_File'] == '2050' and r['Renewable_Energy_Usage'] == 'No']
        ye = [r[e] for r in rs if r['Weather_File'] == '2050' and r['Renewable_Energy_Usage'] == 'Yes']
        check('filtered_means', T['fm'].startswith('Within 2050 weather') and q2(sum(no) / len(no)) in T['fm'] and q2(sum(ye) / len(ye) - sum(no) / len(no)) in T['fm'])
        check('formula', T['frm'].endswith('matches to two decimals.') and f'= {q2(L(4)[e])}' in T['frm'])
        r5 = L(5)
        c5 = r5['Interior_Lighting_Energy'] + r5['Interior_Equipment_Energy'] - r5['Photovoltaic_Power']
        check('component_sum', f'= {q2(c5)}' in T['cmp'] and 'a gap of 40.13' in T['cmp'] and 'No:' in T['cmp'])
        check('component_first_record', 'first data record (CSV line 2)' in T['add'] and 'they agree to two decimals' in T['add'])
        check('double_count', T['dbl'].startswith('No:') and 'on all 40 rows' in T['dbl'] and 'twice' in T['dbl'])
        check('unique_key', 'only 4 distinct values over 40 rows' in T['key'] and 'No:' in T['key'] and 'Terraced 92.25' in T['key'])
        check('header_mismatch', 'Heating_Usage in the workbook versus Heating_Energy in the CSV' in T['hdr'])
        check('row_count', '40 data rows' in T['cnt'] and 'No:' in T['cnt'])
        check('weather_split', 'Historical: 20' in T['wth'] and '2050: 20' in T['wth'])
        check('unit_area', 'unit "kWh/year"' in T['ua'] and 'No:' in T['ua'])
        check('unit_people', 'unit "Person"' in T['up'] and 'number of people' in T['up'] and 'from 2 to 5' in T['up'])
        check('unit_label', T['ul'].startswith('No:') and 'kWh/year' in T['ul'])
        hv = [r['HVAC_Efficiency'] for r in rs]
        check('range_check', 'from 0.4 to 3.6' in T['rng'] and f'{sum(1 for x in hv if x < 0.5)} rows are below 0.5' in T['rng']
              and f'{sum(1 for x in hv if x > 3.5)} rows are above 3.5' in T['rng'])
        r2 = L(2)
        check('lighting_power', f'{q2(r2["Lighting_Density"] * 200)} W' in T['lp'] and f'{q2(r2["Lighting_Density"] * 200 * 1000 / 1000)} kWh' in T['lp'])
        lit = r2['Domestic_Hot_Water_Usage'] * 100 * 30
        check('hot_water_energy', f'{q2(lit * 4.2 * 40 / 3600)} kWh' in T['hwe'] and f'{q2(lit * 4.2 * 40 / 3600 / 0.9)} kWh' in T['hwe'])
        check('hot_water_volume', f'{q2(r2["Domestic_Hot_Water_Usage"] * 100)} litres per day' in T['hwv'] and f'{q2(lit)} litres per year' in T['hwv'])
        check('glazed_area', f'{q2(50 * L(2)["Window_to_Wall_Ratio"] / 100)} m²' in T['gl'] and f'{q2(50 * L(3)["Window_to_Wall_Ratio"] / 100)} m²' in T['gl'])
        srows = sorted((rs[i][e], i + 2) for i in sl)
        ex = sum(1 for i in sl if rs[i]['HVAC_Efficiency'] > 3)
        check('shortlist_count', T['sc'].startswith(f'{len(sl)} simulation rows'))
        check('shortlist_bound', f'{ex} of the {len(sl)} shortlisted rows' in T['sb'] and f'leave {len(sl) - ex}' in T['sb'])
        check('shortlist_first', f'CSV line {srows[0][1]} has the lowest EUI' in T['sf'])
        rnd = sorted(srows, key=lambda x: (Decimal(repr(x[0])).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), x[1]))
        check('shortlist_rounding', T['sr'].startswith('No:') and f'CSV line {srows[2][1]}' in T['sr'] and f'selects line {rnd[2][1]}' in T['sr']
              and srows[2][1] != rnd[2][1])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
