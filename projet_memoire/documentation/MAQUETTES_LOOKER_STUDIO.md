# Maquettes de dashboards Looker Studio — Sénégal, 2017–2023

## Sources CSV à importer
- `exports_looker/indicateurs_nationaux_2017_2023.csv` : séries au niveau National, prêt à connecter.
- `exports_looker/performance_nationale_2017_2021.csv` : réalisation, cible et source/page des rapports de performance.
- Après exécution du script, `indicateurs_sante.csv` : toutes les régions et tous les niveaux de sources.

## Maquette 1 — Synthèse nationale (page d'accueil)
**Bandeau filtres :** année (2017–2023), thème, source.
**4 cartes KPI :** mortalité infantile (/1 000), couverture DTC3 (%), accouchements assistés (%), incidence paludisme (/1 000 à risque). Ajouter sous chaque valeur la date/année et la source.
**Graphiques :** courbe d'évolution (années en X) par indicateur; scorecard de variation 2017→2023; tableau de disponibilité par indicateur/année.
**Note :** ne pas mélanger les taux OMS/Banque mondiale/EDS et les chiffres de routine MSAS sans afficher la source.

## Maquette 2 — Accès aux soins et santé maternelle
- Scorecards : CPN qualifiée, CPN4, accouchements en structure, accouchements assistés.
- Courbes annuelles; comparaison MSAS (volumes) et EDS/indicateurs internationaux (pourcentages) séparée par source.
- Tableau : indicateur, année, valeur, source, couverture géographique.
- Décliner les volumes en taux uniquement si le dénominateur (naissances attendues/population cible) est disponible et documenté.

## Maquette 3 — Vaccination et maladies
- DTC3, rougeole, BCG et vaccination complète.
- Paludisme : suspects, confirmés, graves, décès, incidence calculée.
- VIH : dépistage, positifs, taux de positivité. Tuberculose : incidence mondiale et taux de succès MSAS si extraction vérifiée.
- Courbes temporelles et tableau « années disponibles »; afficher « données manquantes » plutôt que zéro.

## Maquette 4 — Performance par rapport aux cibles
- Source : rapports de performance MSAS et `performance_cibles.csv`.
- Scorecards : nombre d'indicateurs atteints/proches/en retard.
- Barres : réalisation vs cible (par indicateur et année).
- Tableau détaillé : indicateur, réalisation, cible, écart, statut, page du rapport.
- Seuil « proche » = 90 % de la cible, convention paramétrée dans le script. Pour les indicateurs où « moins est mieux », utiliser la colonne `sens`.

## Maquette 5 — Qualité et disponibilité
- Matrice indicateur × année, code couleur par présence de donnée.
- Sources; nombre de régions extraites; statut contrôle (accepté/rejeté/absent); page PDF.
- Liens/nom de document, écarts de somme et lignes rejetées.

## Conseils de mise en page
Palette sobre : bleu pétrole, turquoise, gris clair; fond gris très clair; cartes blanches; titres explicites avec unité.
Chaque graphique doit préciser unité, période, source et niveau (National/Région). Préférer une courbe aux barres si série temporelle.
Ne jamais traiter une absence comme 0. Prévoir un filtre source et une dimension `region` pour les pages régionales.
