# Complément d'extraction MSAS — 2017 à 2021

## Données ajoutées et traçabilité

Un fichier de données manuel standard est inclus : `donnees_manuelles/msas_extractions_nationales_2017_2021.csv`. Le pipeline le lit comme une source manuelle prioritaire. La version avec unité et références de tableaux/pages (quand elles sont établies) est `exports_looker/realisations_msas_nationales_extraites_2017_2021.csv`.

Les valeurs ont été relevées dans les annuaires PDF présents dans `pdf_sources/` à l'aide de l'extraction texte avec mise en page (`pdftotext -layout`) et vérifiées contre les lignes nationales des tableaux. Les données ne sont pas imputées.

### Séries complétées

- Paludisme : cas suspects, confirmés, graves, décès tous âges, décès moins de 5 ans; incidence publiée disponible pour 2017 et 2021.
- Mortalité maternelle : décès notifiés 2017–2021.
- VIH : personnes dépistées, personnes positives et taux de séropositivité 2017–2021.
- Vaccination : couvertures Penta-1, Penta-3, RR-1, RR-2, HepB 24h, VAA et HPV 2018–2019.
- Tuberculose : cas détectés toutes formes (nouveau + récidive) 2017–2020. L'annuaire 2021 disponible ne permet pas d'ajouter un total national comparable dans ce relevé.
- Vaccination : couverture Penta-3, RR-1, RR-2, HepB 24 h et VAA pour 2018.
- Accouchements : nombres d'accouchements en structure et assistés par personnel qualifié déjà extraits 2017–2021; un ratio dérivé (qualifiés / en structure) est fourni, et **ne doit pas être présenté comme la couverture nationale des accouchements**.

## Contrôle de cohérence

- Les valeurs nationales paludisme et décès maternels ont été relevées dans les lignes `Sénégal`, `SENEGAL` ou `TOTAL` des tableaux nationaux.
- Les cas TB ont été relevés dans les lignes annuelles nationales des tableaux PNT.
- Les couvertures vaccinales sont des taux publiés; elles ne doivent pas être additionnées entre régions.
- `exports_looker/indicateurs_nationaux_2017_2023_consolides.csv` est un export de travail national pour Looker Studio; les lignes de complément ont leur référence et leur niveau de validation dans le fichier annexe.
- `exports_looker/disponibilite_nationale_indicateurs_2017_2023.csv` signale les absences par code et année. L'absence d'une valeur ne signifie pas zéro.

## Limites restant à traiter

Voir `documentation/EXTENSION_2017_2023.md` (mise à jour : CPN, VIH, décès maternels, TB, vaccination 2017/2020 et indicateurs dérivés sont désormais extraits
par région ; restent 2022-2023, le personnel par région et la performance régionale).
