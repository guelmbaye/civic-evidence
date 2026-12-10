# CIVIC-EVIDENCE V3 — itération 27 (trente familles, 587 questions, réassemblage des preuves)

Pipeline indépendant des fichiers installés (`competition_runner.py`, `civic_v2_*`, `v2_holdout_kit`) : rien n'est modifié.
Bibliothèque standard Python seule.

## Familles

| Module | Reconnue à | Questions Test | Domaine |
|---|---|---|---|
| `fam_bikeshare.py` | colonnes `dteday / hr / casual / registered / cnt` | 24 | transport |
| `fam_trees.py` | enregistrements JSON `ID / Condition / Street / Height / Species` ou `Tree_code / Common_nam / Site_name / Location / Act_height` | 36 | verdure |
| `fam_load.py` | en-tête `timestamp;MT_xxx;…` (point-virgule, virgule décimale) | 24 | énergie |
| `fam_grid.py` (itération 4) | feuille de classeur et CSV d'en-tête `X1..Xn, Y1..Ym`, avec catalogue JSON des variables | 24 | énergie |
| `fam_wfs.py` (itération 4) | couches de points GeoJSON avec CRS déclaré, schéma XSD annoté, GML et GeoPackage frères | 32 | verdure |
| `fam_sncf.py` (itération 5) | fichiers NeTEx (PublicationDelivery), CSV des gares, des états d'équipements et des horaires d'ouverture | 5 | transport |
| `fam_cityjson.py` (itération 5) | pages d'API FeatureCollection de CityJSONFeature (3DBAG) | 10 | transport |
| `fam_gtfs.py` (itération 5) | archives ZIP GTFS (stops, trips, stop_times, calendar) | 12 | transport |
| `fam_nullgeo.py` (itération 5) | collections GeoJSON sans aucune géométrie, questions de cartographie | 1 | énergie |
| `fam_stats19.py` (itération 6) | tables collision / vehicle / casualty STATS19, classeur des codes, fichier des révisions | 24 | transport |
| `fam_helsinki.py` (itération 7) | base SQLite d'un graphe de ville : tables `nodes`, `edges`, `projection_metadata`, propriétés en JSON | 24 | transport |
| `fam_gtfsdir.py` (itération 8) | flux GTFS en fichiers texte séparés (stops, pathways, levels, trips, stop_times, calendar, transfers…) | 32 | transport |
| `fam_zurich.py` (itération 9) | registre et inventaire d'arbres en points GeoJSON, vues de dessin, vue 3D, comptage WFS, fiches CKAN | 32 | verdure |
| `fam_montreal.py` (itération 10) | CSV d'inventaire `INV_TYPE / EMP_NO / ARROND`, historique `RAD_TYPE / RAD_EMP_NO`, export `Invent / Arrond / No_empl`, table de couverture, fiche CKAN, dictionnaire PDF | 24 | verdure |
| `fam_papers.py` (itération 11) | page HTML d'article (balises `citation_doi`, `citation_author`) et PDF au même DOI ; article choisi par l'auteur et l'année du contexte ; tableaux lus dans le PDF par `pdfdoc.py` | 36 | transport, verdure |
| `fam_utility.py` (itération 12) | classeur d'en-tête `Maximum kVA / Energy (kWh) sold / Energy (kWh) purchased` (périodes « 2018/2019 »), classeur `Average FBE claims`, fiche CKAN, dictionnaire PDF | 24 | énergie |
| `fam_ifc.py` (itération 13) | fichier STEP `FILE_SCHEMA(('IFC…'))` contenant des IfcSpace (lu par `ifcdoc.py`), classeur d'exigences dont l'en-tête porte `IFC reference` et `Data Type` | 24 | énergie |
| `fam_rnb.py` (itération 14) | objets JSON natifs portant `rnb_id`, `point` et `shape` (liste ou pages), détails avec `plots`, FeatureCollection équivalente, fiche de collecte `city_complete` / `selection_method`, guide texte | 32 | énergie |
| `fam_lidar.py` (itération 17) | en-tête de tuile « LASF » portant un WKT, grilles GeoTIFF flottantes, métadonnées XML, fiche catalogue, guide ; points LAS 1.4 décodés par `lazdoc.py` quand la tuile est compressée en couches (itération 24) ; seules les questions qu'un outil traite sont couvertes | 16 | verdure |
| `fam_simstock.py` (itération 16) | CSV dont la majorité des en-têtes figurent dans la première colonne d'un classeur dictionnaire (en-tête « Unit », « Description », « Type » Input/Output), note de source | 24 | énergie |
| `fam_pvgis.py` (itération 18) | PDF seul dont la table des matières (titres numérotés à points de conduite) se retrouve dans le corps ; sections délimitées par leurs titres, « Table 1 » (comptes par année) et « Table 2 » (ancienne / nouvelle version) relus par position des colonnes ; page physique citée | 16 | énergie |
| `fam_certs.py` (itération 19) | au moins deux CSV au même en-tête avec noms de bâtiments, surface « m² » et intensités « kWh/m² » de chauffage et d'électricité ; un instantané par fichier, libellé par l'année de son nom ; cohorte commune par nom exact ; conventions lues dans le guide | 11 | énergie |
| `fam_monthly.py` (itération 19) | CSV mois × années (au moins dix mois reconnus par leurs trois premières lettres, en-têtes d'années, ligne de totaux), fiche CKAN | 6 | énergie |
| `fam_plan.py` (itération 19) | série annuelle (CSV ou JSON) dont quatre colonnes entières vérifient plantations + abattages = solde annuel et cumul = cumul précédent + solde annuel, quel que soit leur nom ; fiche catalogue et guide | 6 | verdure |
| `fam_excerpt.py` (itération 20) | PDF accompagné d'un JSON dont la liste « pages » porte « excerpt_physical_page » ; texte lu en bandes horizontales puis en deux colonnes ; page physique de l'extrait citée | 11 | transport |
| `fam_need.py` (itération 20) | classeur .xlsx dont des feuilles portent côte à côte des blocs « Year » titrés effectifs / moyenne / médiane ; énergie et ventilation lues dans le titre, zone dans la garde ; feuille de garde et notes citées | 12 | énergie |
| `fam_grdf.py` (itération 21) | CSV à point-virgule : série mensuelle à triplets consommation_brute / consommation_corrigee / correction_climatique par périmètre, ou tableau annuel année / région / secteur / points de livraison / consommation ; fiche catalogue de la série | 9 | énergie |
| `fam_dsm.py` (itération 22) | deux GeoTIFF flottants à une bande sur la même grille (LZW, DEFLATE ou bruts, lus en entier par `rastdoc.py`), la surface étant la grille qui dépasse l'autre dans la majorité des paires valides ; note d'analyse portant « a <= DSM-DTM <= b » ; contours GeoJSON dans le même EPSG (membre crs), coûts d'audit, en-tête LAS/LAZ, fiche CKAN ; points LAZ « pointwise » v1 décodés par `lazdoc.py` (itération 23), XY rapportés à l'EPSG que la note d'analyse leur attribue | 24 | énergie, transport, verdure |
| `fam_sanborn.py` (itération 25) | images JPEG de planches et note d'analyse les présentant comme « fire-insurance map sheets » ; les images ne sont pas lues : seules les questions auxquelles les textes répondent (date de l'édition, usage actuel, échelle sur image redimensionnée, couleur prise pour de la végétation) | 4 | énergie, transport, verdure |
| `fam_worldcover.py` (itération 15) | GeoTIFF à une bande de 8 bits dont les métadonnées GDAL portent une légende de classes (lu par `rastdoc.py`), FeatureCollection de limites nommées, fiche de limite `boundaryYearRepresented`, journal de dérivation, notes produit | 28 | verdure, énergie, transport |

Total : 587 questions sur 600. Les 13 autres gardent le bloc de la baseline.

## Chaîne par question

1. Sources vérifiées contre le manifeste (taille, SHA-256).
2. Famille reconnue au schéma des tables, jamais au nom de fichier ni à l'identifiant.
3. Outils de la famille : calculs déclenchés par le vocabulaire de la question et paramétrés par ce qu'elle cite
   (dates, clients, libellés, codes, plafonds, tarifs). Les règles d'analyse (règle « Poor-and-tall », bords inférieurs des
   bandes, diviseur kW -> kWh, remarques de l'éditeur) sont lues dans les guides et métadonnées fournis, à l'exécution.
   Chaque outil rend les nombres ET la conclusion qui en découle, calculée par une condition explicite sur les données.
4. Le modèle reformule le brouillon (1 appel, 2 si rejet). Il ne juge pas.
5. Contrôles de la reformulation : aucun nombre étranger, nombres exigés présents, conclusions recopiées mot pour mot,
   pas de « yes » / « no » ajouté ni de négation perdue, part de mots nouveaux plafonnée. En cas d'échec : le brouillon.
6. Bloc officiel. Deux fichiers : `candidate_facts.md` (brouillons seuls) et `candidate_model.md` (reformulations acceptées,
   brouillon sinon). Les questions hors famille gardent le bloc de la baseline.

Aucune réponse, aucune valeur attendue et aucun identifiant de question ne figurent dans le code.

## Changements depuis l'itération 26

- Le score du 10/12 (format de l'itération 25 : affirmations réduites à leurs valeurs, emplacement de 14 caractères) est en
  baisse de 0,026 sur celui du format de l'itération 24. Deux profils de `assemble.py` sans liste de valeurs, qui donnent la
  place à l'emplacement :
  - `deux-lignes` : deux lignes par réponse comme à l'itération 24, affirmation coupée à 4 caractères, emplacement jusqu'à
    22 caractères avec `--budget 262000` (18 à l'itération 24) ;
  - `une-ligne-longue` : une seule ligne par réponse (la première source), emplacement presque entier (jusqu'à 96 caractères
    avec `--budget 262000`), affirmation coupée à 4 caractères.
- `run.py` et les familles ne changent toujours pas (version `iter25`).

## Changements de l'itération 26

- `assemble.py` (nouveau) : refait `candidate_model.md` et `candidate_facts.md` à partir d'un dossier de sortie déjà produit
  (`progress.jsonl`), en quelques secondes, sans recalculer les faits ni appeler le modèle. Seule la mise en forme des lignes
  de preuve change ; le texte des réponses est recopié tel quel. Profils :
  - `auto` : barème de `run.py` (itération 25, affirmation réduite à ses valeurs, deux lignes par réponse). Au budget par
    défaut, la sortie doit être identique octet pour octet au `candidate_model.md` du dossier source (contrôlé, sinon FAIL) ;
  - `iter24` : barème de l'itération 24 (affirmation coupée au début de la phrase, emplacement de 18 caractères au palier
    (8, 18, 2)). Il faut `--budget 262000` pour garder ce palier avec les 4 réponses de l'itération 25 ;
  - `une-ligne` : une seule ligne de preuve par réponse (la première source), emplacement jusqu'à 40 caractères, affirmation
    réduite à ses valeurs.
- `--budget` : 260 000 octets par défaut, refusé à partir de 256 Kio (262 144 octets).
- `run.py` et les familles ne changent pas (version `iter25`) : `v3-out-25` reste valable, inutile de le refaire.

## Changements de l'itération 25

- Preuves : au-delà du palier (20, 30, 3), l'affirmation d'une ligne de preuve devient la liste de ses valeurs (« 677; 734.04;
  +57.04 », dates et heures entières, identifiants et chiffres isolés écartés) au lieu de ses premiers mots coupés à quelques
  caractères (« The ... »). Une ligne sans valeur garde ses premiers mots. Nouveaux paliers (huitième élément = longueur de
  la liste) ; le fichier reste sous 260 000 octets.
- Famille `fam_sanborn.py` : 4 questions des planches de Tombstone auxquelles les textes fournis répondent ; les 11 autres
  demandent de lire l'image et gardent la baseline.

## Commandes

```powershell
.\.venv\Scripts\python.exe .\civic3\selftest.py
.\.venv\Scripts\python.exe .\civic3\selftest_families.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter4.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter5.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter6.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter7.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter8.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter9.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter10.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter11.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter12.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter13.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter14.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter15.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter16.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter17.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter18.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter19.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter20.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter21.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter22.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter23.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter24.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter25.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter26.py
.\.venv\Scripts\python.exe .\civic3\selftest_iter27.py
.\.venv\Scripts\python.exe .\civic3\run.py --data .\data --baseline .\runs\zindi-first-release\submission.md --out-dir .\v3-out-25 --reuse .\v3-out-24
```

Attendu : `PASS 34/34`, `PASS 21/21`, `PASS 17/17`, `PASS 20/20`, `PASS 10/10`, `PASS 27/27`, `PASS 31/31`, `PASS 21/21`, `PASS 27/27`, `PASS 25/25`, `PASS 26/26`, `PASS 25/25`, `PASS 38/38`, `PASS 30/30`, `PASS 26/26`, `PASS 15/15`, `PASS 21/21`, `PASS 28/28`, `PASS 29/29`, `PASS 15/15`, `PASS 31/31`, `PASS 17/17`, `PASS 14/14`, `PASS 15/15`, `PASS 14/14`, `PASS 8/8`, puis `réponses V3 : 587/587` et `VERDICT=PASS`.
Sorties dans `v3-out-25` : `candidate_facts.md`, `candidate_model.md`, `review.md`, `summary.json`, `progress.jsonl`.
Options : `--no-model` (faits seuls, dix minutes environ), `--limit N`, `--model NOM`.

Réassemblage d'un dossier déjà produit (quelques secondes) :

```powershell
.\.venv\Scripts\python.exe .\civic3\assemble.py --data .\data --baseline .\runs\zindi-first-release\submission.md --from .\v3-out-25 --profile auto --out-dir .\v3-out-25-auto
.\.venv\Scripts\python.exe .\civic3\assemble.py --data .\data --baseline .\runs\zindi-first-release\submission.md --from .\v3-out-25 --profile iter24 --budget 262000 --out-dir .\v3-out-25-fmt24
.\.venv\Scripts\python.exe .\civic3\assemble.py --data .\data --baseline .\runs\zindi-first-release\submission.md --from .\v3-out-25 --profile une-ligne --out-dir .\v3-out-25-1ligne
.\.venv\Scripts\python.exe .\civic3\assemble.py --data .\data --baseline .\runs\zindi-first-release\submission.md --from .\v3-out-25 --profile deux-lignes --budget 262000 --out-dir .\v3-out-25-2lignes
.\.venv\Scripts\python.exe .\civic3\assemble.py --data .\data --baseline .\runs\zindi-first-release\submission.md --from .\v3-out-25 --profile une-ligne-longue --budget 262000 --out-dir .\v3-out-25-1lignelongue
```

Attendu pour chacun : `VERDICT=PASS` ; pour `auto`, en plus, `identique à .\v3-out-25\candidate_model.md : oui`.

Retour arrière : supprimer `civic3`, puis renommer `civic3.iter26.bak` en `civic3`. `v3-out-25` et les dossiers `v3-out-25-*` ne sont pas touchés.
