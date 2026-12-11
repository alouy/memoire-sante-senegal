# -*- coding: utf-8 -*-
"""Consolide des valeurs nationales MSAS relevées dans les annuaires PDF 2017-2021.
Les chiffres additionnels sont explicitement documentés par tableau/page et n'inventent pas les années manquantes.
"""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "indicateurs_sante.csv"
OUT = ROOT / "exports_looker"
OUT.mkdir(exist_ok=True)

# Extraction manuelle contrôlée sur les PDF locaux avec pdftotext -layout.
# Pages PDF indiquées par l'annuaire; table IDs sont les références principales.
rows = [
# Malaria: suspected, confirmed, severe, deaths (all ages), under-five deaths, incidence
(2017,'msas_palu_suspects','Cas suspects de paludisme (nombre)',2035693,'Cas', 'Annuaire MSAS 2017, tableau 67, p.249'),
(2017,'msas_palu_confirmes','Cas de paludisme confirmés',395706,'Cas', 'Annuaire MSAS 2017, tableau 67, p.249'),
(2017,'msas_palu_deces','Décès liés au paludisme (tous âges)',284,'Décès', 'Annuaire MSAS 2017, tableau 90, p.272'),
(2017,'msas_palu_incidence_annuaire','Incidence du paludisme (pour 1 000 habitants)',25.94,'Pour 1 000', 'Annuaire MSAS 2017, tableau 90, p.272'),
(2018,'msas_palu_suspects','Cas suspects de paludisme (nombre)',2096124,'Cas', 'Annuaire MSAS 2018, tableau 232, p.310' ),
(2018,'msas_palu_confirmes','Cas de paludisme confirmés',530944,'Cas', 'Annuaire MSAS 2018, tableau 232, p.310' ),
(2018,'msas_palu_graves','Cas de paludisme grave',13350,'Cas', 'Annuaire MSAS 2018, tableau 232, p.310' ),
(2018,'msas_palu_deces','Décès liés au paludisme (tous âges)',555,'Décès', 'Annuaire MSAS 2018, tableau 232, p.310' ),
(2018,'msas_palu_deces_u5','Décès liés au paludisme chez les moins de 5 ans',147,'Décès', 'Annuaire MSAS 2018, tableau 232, p.310' ),
(2019,'msas_palu_suspects','Cas suspects de paludisme (nombre)',2010398,'Cas', 'Annuaire MSAS 2019, tableau 244, p.245'),
(2019,'msas_palu_confirmes','Cas de paludisme confirmés',354708,'Cas', 'Annuaire MSAS 2019, tableau 244, p.245'),
(2019,'msas_palu_graves','Cas de paludisme grave',9352,'Cas', 'Annuaire MSAS 2019, tableau 244, p.245'),
(2019,'msas_palu_deces','Décès liés au paludisme (tous âges)',260,'Décès', 'Annuaire MSAS 2019, tableau 244, p.245'),
(2019,'msas_palu_deces_u5','Décès liés au paludisme chez les moins de 5 ans',62,'Décès', 'Annuaire MSAS 2019, tableau 244, p.245'),
(2020,'msas_palu_suspects','Cas suspects de paludisme (nombre)',2206842,'Cas', 'Annuaire MSAS 2020, tableau 43, p.67'),
(2020,'msas_palu_confirmes','Cas de paludisme confirmés',445313,'Cas', 'Annuaire MSAS 2020, tableau 43, p.67'),
(2020,'msas_palu_graves','Cas de paludisme grave',9179,'Cas', 'Annuaire MSAS 2020, tableau 43, p.67'),
(2020,'msas_palu_deces','Décès liés au paludisme (tous âges)',373,'Décès', 'Annuaire MSAS 2020, tableau 43, p.67'),
(2020,'msas_palu_deces_u5','Décès liés au paludisme chez les moins de 5 ans',93,'Décès', 'Annuaire MSAS 2020, tableau 43, p.67'),
(2021,'msas_palu_suspects','Cas suspects de paludisme (nombre)',2632540,'Cas', 'Annuaire MSAS 2021, tableau 59, p.72'),
(2021,'msas_palu_confirmes','Cas de paludisme confirmés',536850,'Cas', 'Annuaire MSAS 2021, tableau 59, p.72'),
(2021,'msas_palu_graves','Cas de paludisme grave',12842,'Cas', 'Annuaire MSAS 2021, tableau 59, p.72'),
(2021,'msas_palu_deces','Décès liés au paludisme (tous âges)',399,'Décès', 'Annuaire MSAS 2021, tableau 59, p.72'),
(2021,'msas_palu_deces_u5','Décès liés au paludisme chez les moins de 5 ans',85,'Décès', 'Annuaire MSAS 2021, tableaux 59/62, p.72-73'),
(2021,'msas_palu_incidence_annuaire','Incidence du paludisme (pour 1 000 habitants)',31.2,'Pour 1 000', 'Annuaire MSAS 2021, tableau 62, p.73'),
# HIV testing and seropositivity
(2017,'msas_vih_depistes','Personnes dépistées VIH',550386,'Personnes','Annuaire MSAS 2017, tableau 76, p.254'),
(2017,'msas_vih_positifs','Personnes séropositives au VIH parmi les dépistés',9005,'Personnes','Annuaire MSAS 2017, tableau 76, p.254'),
(2017,'msas_vih_taux','Taux de séropositivité parmi les dépistés VIH (%)',1.6,'%','Annuaire MSAS 2017, tableau 76, p.254'),
(2018,'msas_vih_depistes','Personnes dépistées VIH',669012,'Personnes','Annuaire MSAS 2018, tableau 240, p.316'),
(2018,'msas_vih_positifs','Personnes séropositives au VIH parmi les dépistés',7141,'Personnes','Annuaire MSAS 2018, tableau 240, p.316'),
(2018,'msas_vih_taux','Taux de séropositivité parmi les dépistés VIH (%)',1.07,'%','Annuaire MSAS 2018, tableau 240, p.316'),
(2019,'msas_vih_depistes','Personnes dépistées VIH',687865,'Personnes','Annuaire MSAS 2019, tableau 253, p.251'),
(2019,'msas_vih_positifs','Personnes séropositives au VIH parmi les dépistés',8210,'Personnes','Annuaire MSAS 2019, tableau 253, p.251'),
(2019,'msas_vih_taux','Taux de séropositivité parmi les dépistés VIH (%)',1.2,'%','Annuaire MSAS 2019, tableau 253, p.251'),
(2020,'msas_vih_depistes','Personnes dépistées VIH',678012,'Personnes','Annuaire MSAS 2020, tableau 56, p.76'),
(2020,'msas_vih_positifs','Personnes séropositives au VIH parmi les dépistés',7148,'Personnes','Annuaire MSAS 2020, tableau 56, p.76'),
(2020,'msas_vih_taux','Taux de séropositivité parmi les dépistés VIH (%)',1.1,'%','Annuaire MSAS 2020, tableau 56, p.76'),
# National immunization rates
(2018,'msas_couv_penta1','Couverture vaccinale Penta-1 (%)',83,'%','Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_dtc3','Couverture vaccinale Penta-3 (%)',81,'%','Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_rougeole','Couverture vaccinale RR-1 (%)',82,'%','Annuaire MSAS 2018, tableau 251, p.326'),
(2019,'msas_couv_hepb24h','Couverture vaccinale HepB0/24 h (%)',81,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_penta1','Couverture vaccinale Penta-1 (%)',106,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_dtc3','Couverture vaccinale Penta-3 (%)',100,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_rougeole','Couverture vaccinale RR-1 (%)',96,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_rr2','Couverture vaccinale RR-2 (%)',78,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_vaa','Couverture vaccinale VAA (%)',89,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_vph1','Couverture vaccinale VPH-1 (%)',94,'%','Annuaire MSAS 2019, tableau 265, p.261'),
(2019,'msas_couv_vph2','Couverture vaccinale VPH-2 (%)',27,'%','Annuaire MSAS 2019, tableau 265, p.261'),
# Maternal deaths
(2017,'msas_deces_maternels','Décès maternels enregistrés',528,'Décès', 'Annuaire MSAS 2017, tableau 64, p.246'),
(2018,'msas_deces_maternels','Décès maternels enregistrés',553,'Décès', 'Annuaire MSAS 2018, tableau 229, p.307'),
(2019,'msas_deces_maternels','Décès maternels enregistrés',683,'Décès', 'Annuaire MSAS 2019, tableau 243, p.244'),
(2020,'msas_deces_maternels','Décès maternels enregistrés',737,'Décès', 'Annuaire MSAS 2020, tableau 137, p.149'),
(2021,'msas_deces_maternels','Décès maternels enregistrés',677,'Décès', 'Annuaire MSAS 2021, tableau 117, p.117'),
# TB cases notified (new+relapse / all forms)
(2017,'msas_tb_detectes','Cas de tuberculose détectés (toutes formes)',13660,'Cas', 'Annuaire MSAS 2017, tableau 75, p.253'),
(2018,'msas_tb_detectes','Cas de tuberculose détectés (toutes formes)',13663,'Cas', 'Annuaire MSAS 2018, tableau 238, p.314' ),
(2019,'msas_tb_detectes','Cas de tuberculose détectés (toutes formes)',13250,'Cas', 'Annuaire MSAS 2019, tableau 250, p.249'),
(2020,'msas_tb_detectes','Cas de tuberculose détectés (toutes formes)',12808,'Cas', 'Annuaire MSAS 2020, tableau 51, p.73'),
# Published immunization coverages
(2018,'msas_couv_dtc3','Couverture vaccinale Penta-3 (%)',81,'%', 'Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_rougeole','Couverture vaccinale RR-1 (%)',82,'%', 'Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_rr2','Couverture vaccinale RR-2 (%)',63,'%', 'Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_hepb24h','Couverture vaccinale HepB 24h (%)',63,'%', 'Annuaire MSAS 2018, tableau 251, p.326'),
(2018,'msas_couv_vaa','Couverture vaccinale VAA (%)',75,'%', 'Annuaire MSAS 2018, tableau 251, p.326'),
]
extra = pd.DataFrame(rows, columns=['annee','indicateur_code','indicateur','valeur','unite','reference']).drop_duplicates(['annee','indicateur_code'], keep='first')
extra['source']='MSAS'
extra['region']='National'
extra['niveau_validation']='Relevé du tableau national (source PDF; références documentées)'
extra.to_csv(OUT/'realisations_msas_nationales_extraites_2017_2021.csv',index=False,encoding='utf-8-sig')

# Export national existant + extra rows; dedup by source/code/year/region (prefer supplemental, which has refs in companion file).
main = pd.read_csv(SRC)
# Avoid duplicating codes already present; the companion file retains source references and unit metadata.
# Dataset intended for Looker includes extracted rows and computed ratios from source counts.
base = main[(main.region.astype(str).str.casefold()=='national') & (main.annee.between(2017,2023))].copy()
# Deliveries: ratio of skilled-attended delivery counts to deliveries in health facilities; it is not population-based coverage.
for y in range(2017,2022):
    a=base[(base.source=='MSAS')&(base.annee==y)&(base.indicateur_code=='msas_accouch_structure')]
    b=base[(base.source=='MSAS')&(base.annee==y)&(base.indicateur_code=='msas_accouch_qualifie')]
    if len(a) and len(b) and float(a.iloc[0].valeur)>0:
        extra.loc[len(extra)]=[y,'msas_ratio_qualifie_structure','Part des accouchements en structure assistés par personnel qualifié (%)',round(float(b.iloc[0].valeur)/float(a.iloc[0].valeur)*100,2),'%',f'Calcul: tableau MSAS accouchements {y}; numérateur qualifié / dénominateur en structure', 'MSAS','National','Calcul dérivé de deux valeurs extraites']
extra.to_csv(OUT/'realisations_msas_nationales_extraites_2017_2021.csv',index=False,encoding='utf-8-sig')

# Export consolidé national pour dashboard: base nationale harmonisée, y compris toutes les sources + extractions documentées.
# Supplément conserve un code séparé pour les valeurs reprises d'annuaires afin de ne pas écraser les données pipeline.
base['reference_source']='indicateurs_sante.csv; source de la donnée dans la colonne source'
base['niveau_validation']='Export existant (à revoir selon contrôle de source)'
extra_rows = extra[['source','indicateur_code','indicateur','annee','valeur','region']].copy()
extra_rows['theme']=extra_rows.indicateur_code.str.extract(r'(palu|tb|deces|couv|ratio)')[0].fillna('Santé')
extra_rows['sexe']='Total'; extra_rows['valeur_min']=pd.NA; extra_rows['valeur_max']=pd.NA
extra_rows['reference_source']=extra['reference']; extra_rows['niveau_validation']=extra['niveau_validation']
# Si un code/année est présent dans les relevés supplémentaires, ils remplacent les lignes de même clé dans le consolidé.
keys=['source','indicateur_code','annee','region']
base=base[~base.set_index(keys).index.isin(extra_rows.set_index(keys).index)]
# Thèmes harmonisés pour les ajouts manuels.
extra_rows['theme']=extra_rows.indicateur_code.map(lambda c: 'Maladies' if 'palu' in c else ('Tuberculose' if 'tb_' in c else ('Mortalité' if 'deces' in c else ('Vaccination' if 'couv_' in c else 'Accès aux soins'))))
# Compléments EDS 2023 issus de la synthèse ANSD officielle (à valider dans le tableau du rapport final).
eds_file=ROOT/'donnees_manuelles'/'eds_2023_nationales_complementaires.csv'
eds=pd.read_csv(eds_file) if eds_file.exists() else pd.DataFrame(columns=['source','indicateur_code','indicateur','theme','annee','valeur','region','sexe'])
eds_rows=eds.copy()
for c in ['valeur_min','valeur_max']:
    if c not in eds_rows: eds_rows[c]=pd.NA
eds_rows['reference_source']='ANSD, EDS-Continue 2023, synthèse officielle (rapport final; tableau à vérifier)'
eds_rows['niveau_validation']='Résumé officiel consulté; valeur à confirmer au tableau du rapport PDF'
# Remove any same-key rows from the current base, then append the two supplemental sources.
base=base[~base.set_index(keys).index.isin(eds_rows.set_index(keys).index)]
consol=pd.concat([base,extra_rows,eds_rows],ignore_index=True,sort=False)
consol.to_csv(OUT/'indicateurs_nationaux_2017_2023_consolides.csv',index=False,encoding='utf-8-sig')

# Audit de disponibilité nationale par indicateur et année.
all_codes=sorted(set(base.indicateur_code.dropna())|set(extra.indicateur_code)|set(eds.indicateur_code.dropna()))
years=range(2017,2024)
availability=[]
for code in all_codes:
 label=(base.loc[base.indicateur_code.eq(code),'indicateur'].dropna().head(1).tolist() or extra.loc[extra.indicateur_code.eq(code),'indicateur'].head(1).tolist() or eds.loc[eds.indicateur_code.eq(code),'indicateur'].head(1).tolist() or [code])[0]
 for y in years:
  exists=bool(((base.indicateur_code==code)&(base.annee==y)).any() or ((extra.indicateur_code==code)&(extra.annee==y)).any() or ((eds.indicateur_code==code)&(eds.annee==y)).any())
  availability.append({'indicateur_code':code,'indicateur':label,'annee':y,'disponible_national':exists,'note':'Disponible dans export consolidé' if exists else 'Valeur nationale non présente; ne pas imputer'})
pd.DataFrame(availability).to_csv(OUT/'disponibilite_nationale_indicateurs_2017_2023.csv',index=False,encoding='utf-8-sig')

print(f"Supplément MSAS: {len(extra)} lignes ({extra.annee.min()}-{extra.annee.max()})")
print(f"Export national consolidé: {len(consol)} lignes")
