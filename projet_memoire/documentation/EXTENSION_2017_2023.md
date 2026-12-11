# Extension du script à 2017-2023 (suppression du « calage » sur 2021)

## Ce qui a changé dans `projet_final.py`
- `ANNEE_REFERENCE = 2021` est supprimé. Tous les annuaires passent par le même lecteur (texte reconstruit à partir de la position des mots).
  L'ancien lecteur « texte 2021 » ne sert plus que de secours pour les codes encore absents.
- Nouvelles séries régionales (14 régions + National, 2017-2021, contrôle de somme ou de plage) : naissances attendues, CPN (premier contact, CPN1-4,
  4 CPN complets, 4 CPN selon les normes), VIH (dépistés, positifs, taux), décès maternels, paludisme (graves, décès, décès < 5 ans),
  tuberculose (cas détectés 2019-2020, cohorte et taux de succès 2018-2020).
- Vaccination : 2017 lue dans le tableau 92 (en-tête pivoté, colonnes relevées sur l'image du PDF) ; 2018-2019 taux publiés (9 antigènes) ;
  2020-2021 recalculés (doses 0-11 mois / population cible PEV). BCG, vaccination complète : 2020-2021.
- Personnel de santé : synthèse nationale par catégorie 2021 (tableau 13).
- Indicateurs DÉRIVÉS (libellés « [dérivé MSAS] ») : accouchements qualifiés / en structure, premier contact CPN et 4 CPN normes rapportés aux naissances
  attendues ; taux de décès maternels notifiés ; incidence palustre.
- Corrections : chiffres parasites devant un nom de région (2018), tableaux à deux blocs côte à côte (décès maternels 2019), cellules fusionnées dans la
  ligne « Sénégal » (paludisme 2017 : le « rejet » antérieur était un artefact de lecture ; 395 706 est bien le total publié).

## Validation
- 45 valeurs nationales relevées à la main (donnees_manuelles/msas_extractions_nationales_2017_2021.csv) sont retrouvées à l'identique par le script
  (documentation/validation_script_vs_releves_manuels.csv).
- Penta-3 national recalculé : 96,0 % (2020) et 89,9 % (2021), contre 96 et 90 dans le rapport de performance.
- La couverture 2021 recalculée par le nouveau lecteur est identique à celle de l'ancien extracteur.

## Limites (à lire avant d'utiliser les chiffres)
1. Annuaires 2022 et 2023 : absents du dossier pdf_sources/ (pas d'accès réseau ici). Déposez les PDF (nom contenant « annuaire » et l'année) puis lancez
   `python projet_final.py --etapes extraire --csv` : les lignes iront dans extraits_pdf_a_valider/ jusqu'à ajout de l'année dans VALIDEES. Les colonnes
   des tableaux 2022-2023 n'ont pas pu être vérifiées.
2. Personnel de santé par région 2017-2021 : non extrait. Les tableaux sont pivotés, éclatés en 15 à 30 colonnes de spécialités sans colonne total, et
   changent de forme chaque année ; une somme automatique risquerait des doubles comptages. Index des pages : tableaux_a_verifier_2017_2021.csv.
3. Performance régionale vs cibles : le détail par région est dans l'annexe du rapport de performance 2021, qui n'est pas dans le zip.
4. Tuberculose : cas détectés par région 2017, 2018, 2020, 2021 via le tableau TB/VIH (`msas_tb_cas_tbvih`, définition propre à ce tableau, différente de `msas_tb_detectes`). 2019 volontairement absent : le tableau 249 de l'annuaire 2019 reprend à l'identique les valeurs 2018 (15 lignes sur 15). Taux de succès : cohorte publiée dans l'annuaire de l'année indiquée, 2018-2020 seulement.
5. Les % dérivés ne sont pas la définition officielle : ils divisent par les naissances attendues de l'annuaire. Exemple : accouchements qualifiés 2020 =
   74,2 % en dérivé contre 96,3 % dans le rapport de performance (autre dénominateur, rupture de série DHIS2). Les ordres de grandeur concordent en
   2017-2019 (67,4 / 67,1 / 73,5 contre 65 / 68 / 71).
6. Dans les annuaires, CPN1 est parfois inférieur à CPN2 : valeurs reprises telles que publiées.
7. 129 couvertures vaccinales dépassent 100 % (dénominateur sous-estimé par le MSAS) : publiées telles quelles, à signaler dans le tableau de bord.

## Corrections ultérieures (revue)
- Vues Looker : `v_dashboard_maladies` regroupe maintenant les thèmes « Maladies », « VIH » et « Tuberculose » ; nouvelle vue `v_dashboard_ressources_humaines`.
- Un code = un thème : les séries `msas_vih_*` (2021 était classé « Maladies ») sont toutes en « VIH », `msas_tb_*` en « Tuberculose ».
- Le ratio qualifiés / structures (`msas_ratio_qualifie_structure`) est maintenant calculé pour 2017-2021 (il n'existait qu'en 2021).
- Le gabarit `TEMPLATE_EXTRACTION.csv` n'est plus lu comme une donnée (c'était l'unique ligne MSAS rejetée, `msas_cpn_consultations` 2017).

## Deuxième revue : séries incomplètes
- BCG : 2018 et 2019 recalculés (doses / population cible PEV 0-11 mois). **2018 : les doses publiées sont celles de 0 à 23 mois**, donc légèrement surestimées ;
  le statut est noté dans controle_extraction_msas.csv. Le BCG existe maintenant pour 2017-2021.
- Tuberculose régionale : voir limite 4 ci-dessus.
- Personnel de santé par région : essayé, non retenu. Les tableaux 2018-2021 sont découpés en blocs de colonnes sur 2 à 4 pages, avec cellules vides pour les zéros ;
  la somme colonne par colonne des régions contre la ligne nationale ne passe que pour une partie des blocs (2018 : 11/14, 2019 : 17/21, 2020 : 5/14, 2021 : 0/17).
  Un total régional bâti sur des blocs partiels serait faux : il reste à transcrire à la main (pages dans tableaux_a_verifier_2017_2021.csv).
- Performance régionale : l'annexe du rapport de performance 2021 n'est pas dans ce projet ; à extraire dès que le PDF est fourni.

## Troisième revue : performance, accouchements assistés
`donnees_performance/performance_msas_2017_2021.csv` mélangeait deux mesures sous `perf_accouch_qualifie`. Séparation, d'après la colonne `mesure` et les remarques du fichier :
- `perf_accouch_qualifie` : sur l'ensemble des naissances (rapport/enquête 2017-2019 ; EDS 2019 reprise en 2021 : 74,5 %). Il n'y a plus de ligne 2020 (rupture de série).
- `perf_accouch_structure_dhis2` : accouchements en structure, DHIS2. 2020 : 96,3 % (cible 100) ; 2021 : 97 % **sans cible** (valeur reprise de la remarque du relevé précédent, rapport 2021 p.13, à vérifier dans le PDF).
La performance régionale (annexe du rapport 2021) reste à extraire : le PDF fourni (11_Rapport_performance_MTN_2021) est le rapport du programme MTN, pas celui du MSAS.
