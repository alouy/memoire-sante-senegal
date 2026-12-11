# Importer les données nationales dans Looker Studio

## Fichier principal recommandé
`indicateurs_nationaux_2017_2023.csv` — 334 lignes consolidées (toutes sources; uniquement `region = National`), années 2017 à 2023. Les ajouts MSAS documentés sont intégrés sans doublons par source/code/année/région/sexe.

## Autres fichiers
- `performance_nationale_2017_2021.csv` : réalisation, cible, écart et statut des indicateurs MSAS (2017–2021).
- `realisations_msas_nationales_extraites_2017_2021.csv` : 67 relevés MSAS ajoutés, références de tables et unités.
- `disponibilite_nationale_indicateurs_2017_2023.csv` : présence/absence par code-indicateur et année.
- `resume_disponibilite_source_annee.csv` : volumes de lignes nationales par source et année.
- `resume_msas_national_2017_2023.csv` : volume MSAS national par année, avec alerte années non sourcées.
- Deux indicateurs complémentaires EDS 2023 (fécondité et contraception) sont intégrés avec un statut « à confirmer au tableau du rapport final ».

## Champs
`source`, `indicateur_code`, `indicateur`, `theme`, `annee`, `valeur`, `valeur_min`, `valeur_max`, `sexe`, `region`, `reference_source`, `niveau_validation`.

## Conseils de modèle
- Filtre de période sur `annee` (2017–2023).
- Pour les graphiques, utiliser les valeurs nationales; ne pas mélanger les lignes régionales dans les totaux.
- Distinguer les unités selon le libellé (cas, décès, %, pour 1 000, pour 100 000).
- Les indicateurs dérivés (ex. ratio qualifiés / accouchements en structure) ont un libellé spécifique et ne remplacent pas les définitions EDS.
- Les trous de données ne sont pas des zéros. Utiliser la matrice de disponibilité pour afficher la complétude.
- Les réalisations/cibles MSAS 2017–2021 se chargent séparément, car la définition et la méthode de mesure peuvent changer entre années (voir colonne `remarque`).
