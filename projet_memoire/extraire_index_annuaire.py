# -*- coding: utf-8 -*-
"""Indexe les pages d'annuaires MSAS contenant les tableaux utiles (2017-2021).
Usage: python extraire_index_annuaire.py [pdf_sources] [sortie_csv]
Ce script localise les pages et extraits; il ne valide ni ne chiffre les tableaux.
"""
from pathlib import Path
import subprocess, sys, csv, re
base = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'pdf_sources'
out = Path(sys.argv[2]) if len(sys.argv)>2 else Path(__file__).parent/'documentation'/'tableaux_a_verifier.csv'
patterns = {
 'CPN / consultations prénatales': r'consultations?\s+pr[ée]nat|\bcpn\b',
 'Tuberculose / cohortes / succès': r'tubercul|cohorte|succ[eè]s\s+th[eé]rapeut',
 'Ressources humaines / personnel': r'ressources?\s+humaines|personnel\s+de\s+sant[eé]|effectif.*personnel',
 'Décès maternels': r'd[eé]c[eè]s\s+maternel',
 'Dépistage VIH': r'd[eé]pistage.*vih|vih.*d[eé]pist|s[eé]rologie',
 'Population cible / naissances attendues': r'naissances?\s+attendues|population\s+cible.*matern',
 'Vaccination / PEV': r'couverture\s+vaccinale|vaccination|pev',
 'Accouchements': r'accouchements?\s+selon\s+le\s+lieu|accouchements?.*personnel\s+qualifi[eé]',
 'Paludisme': r'cas\s+de\s+paludisme|paludisme',
}
rows=[]
for pdf in sorted(base.glob('*.pdf')):
 year = next((int(y) for y in re.findall(r'20\d\d',pdf.name) if 2017<=int(y)<=2021),None)
 if year is None: continue
 txt=pdf.with_suffix('.index.txt')
 if not txt.exists():
  subprocess.run(['pdftotext','-layout',str(pdf),str(txt)],check=True)
 pages=txt.read_text(encoding='utf-8',errors='replace').split('\f')
 for pageno,page in enumerate(pages,1):
  for label,pattern in patterns.items():
   if re.search(pattern,page,re.I):
    snippets=[line.strip() for line in page.splitlines() if re.search(pattern,line,re.I)]
    rows.append([year,pdf.name,pageno,label,' || '.join(snippets[:4])[:700]])
out.parent.mkdir(parents=True,exist_ok=True)
with out.open('w',newline='',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['annee','pdf','page_pdf','famille_tableau','extrait_page']);w.writerows(rows)
print(f'{len(rows)} pages indexées; fichier: {out}')
print('Attention : index de recherche seulement, les valeurs doivent être saisies/contrôlées depuis les PDF.')
