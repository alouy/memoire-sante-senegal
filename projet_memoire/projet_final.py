# -*- coding: utf-8 -*-
"""
PROJET FINAL - Plateforme BI santé du Sénégal (BigQuery + Looker Studio)
=========================================================================
Un seul fichier qui exécute toute la chaîne :
  1. TÉLÉCHARGER  les PDF : annuaires MSAS (portail officiel), rapports EDS-Continue de l'ANSD / DHS Program
  2. EXTRAIRE     les tableaux des PDF (MSAS par région et par année, ANSD-EDS 2023)
  3. COLLECTER    OMS (GHO API), Banque mondiale (API), Our World in Data (CSV)
  4. NETTOYER     harmoniser, contrôler la qualité, isoler les lignes rejetées
  5. CHARGER      BigQuery : raw -> staging -> mart (schéma en étoile) + vues pour Looker Studio

Installation :  pip install pandas requests pdfplumber google-cloud-bigquery pyarrow db-dtypes pydata-google-auth
Lancement    :  python projet_final.py                    (tout)
                python projet_final.py --csv              (sans BigQuery : produit seulement les CSV)
                python projet_final.py --etapes extraire,collecter --csv
                python projet_final.py --hors-ligne --csv   (OMS/Banque mondiale/OWID relus depuis zone_brute/, sans Internet)
                python projet_final.py --sans-ssl         (portail MSAS dont le certificat SSL est expiré)
                python projet_final.py --lister           (affiche les PDF trouvés sans télécharger)
                python projet_final.py --annees 2019,2020,2021   (limite les annuaires MSAS traités ; sinon toutes les années)
                python projet_final.py --periode 2017-2023       (période d'étude ; 2017-2023 par défaut, voir PERIODE_ETUDE)
                python projet_final.py --toutes-annees           (aucun filtre de période)
                python projet_final.py --forcer                  (charge BigQuery même si une source n'a pas pu être téléchargée)
Étapes       :  telecharger, extraire, performance, collecter, charger
Annuaires 2022, 2023 : déposez les PDF (nom contenant « annuaire » et l'année) dans pdf_sources/, puis lancez --etapes telecharger,extraire --csv :
               les tableaux extraits sont mis à part (donnees_manuelles/extraits_pdf_a_valider/) tant que l'année n'est pas dans VALIDEES.
Rapports de performance MSAS : CSV vérifiés dans donnees_performance/ -> performance_cibles.csv (étape « performance »).
Les CSV que vous ajoutez à la main dans  donnees_manuelles/  sont aussi intégrés (colonnes : voir COLS).
"""
import io, re, sys, time, shutil, subprocess, logging, datetime as dt
from pathlib import Path
import requests
import pandas as pd

# ============================== CONFIGURATION ==============================
PROJECT_ID = "prime-framing-514717-v4"
LOCATION = "EU"
DS_RAW, DS_STAGING, DS_MART = "sante_raw", "sante_staging", "sante_mart"
PAYS = "SEN"
PERIODE_ETUDE = (2017, 2023)    # période d'étude du mémoire : seules ces années sont conservées (voir --periode / --toutes-annees)

DOSSIER = Path(__file__).resolve().parent
PDF_DIR = DOSSIER / "pdf_sources"
ZONE_BRUTE = DOSSIER / "zone_brute"
MANUEL = DOSSIER / "donnees_manuelles"
SORTIE_CSV, REJETS_CSV = DOSSIER / "indicateurs_sante.csv", DOSSIER / "rejets_qualite.csv"
PERF_DIR = DOSSIER / "donnees_performance"      # rapports de performance MSAS 2017-2021 : CSV vérifiés (réalisation, cible)
PERF_CSV = DOSSIER / "performance_cibles.csv"
A_VALIDER = MANUEL / "extraits_pdf_a_valider"   # extractions d'années non encore contrôlées à la main : jamais chargées automatiquement
SEUIL_PROCHE = 0.90      # réalisation >= 90 % de la cible = « proche » ; en dessous = « en retard » (convention propre au mémoire)
ANNEES_SANS_SECOURS = False   # True : n'utilise jamais l'ancien extracteur texte (pdf_sources/*.txt)
VALIDEES = set(range(2003, 2022))   # années d'annuaire MSAS dont l'extraction détaillée a été contrôlée ; ajoutez 2022, 2023 après vérification

PORTAIL_MSAS = "https://informationsanitaire.sec.gouv.sn"
RESSOURCES_MSAS = ["11f615ec-5edd-463e-ad7b-807bad1ab576", "95909bb8-65da-42c6-aab0-7e5ec33d3194",
                   "7aa54796-601b-4cc5-bb18-e4eca67b47fd", "76cab824-ecb7-4ac1-a950-223212e11f5c"]  # 2019,2018,2020,2021
EDS_PDF = {"PR152": "https://dhsprogram.com/pubs/pdf/PR152/PR152.pdf",    # EDS-Continue 2023, indicateurs-clés
           "FR390": "https://dhsprogram.com/pubs/pdf/FR390/FR390.pdf"}    # EDS-Continue 2023, rapport complet

OMS = {"WHOSIS_000001": ("Espérance de vie à la naissance (ans)", "Démographie"),
       "MDG_0000000001": ("Mortalité infantile (pour 1000 naissances)", "Mortalité"),
       "MDG_0000000007": ("Mortalité des moins de 5 ans (pour 1000)", "Mortalité"),
       "MDG_0000000026": ("Mortalité maternelle (pour 100 000 naissances)", "Mortalité"),
       "WHS4_100": ("Couverture vaccinale BCG (%)", "Vaccination"),
       "WHS4_544": ("Couverture vaccinale DTC3 (%)", "Vaccination"),
       "WHS8_110": ("Couverture vaccinale rougeole 1re dose (%)", "Vaccination"),
       "MALARIA_EST_INCIDENCE": ("Incidence estimée du paludisme (pour 1000 à risque)", "Maladies"),
       "MALARIA_EST_DEATHS": ("Décès estimés du paludisme", "Maladies"),
       "MDG_0000000020": ("Incidence de la tuberculose (pour 100 000)", "Maladies"),
       "HIV_0000000001": ("Personnes vivant avec le VIH (estimation)", "Maladies")}
BANQUE_MONDIALE = {
    "SP.DYN.IMRT.IN": ("Mortalité infantile (pour 1000 naissances vivantes)", "Mortalité"),
    "SH.DYN.MORT": ("Mortalité des moins de 5 ans (pour 1000)", "Mortalité"),
    "SH.DYN.NMRT": ("Mortalité néonatale (pour 1000 naissances vivantes)", "Mortalité"),
    "SH.STA.MMRT": ("Mortalité maternelle modélisée (pour 100 000 naissances vivantes)", "Mortalité"),
    "SH.IMM.IDPT": ("Vaccination DTC, enfants 12-23 mois (%)", "Vaccination"),
    "SH.IMM.MEAS": ("Vaccination rougeole, enfants 12-23 mois (%)", "Vaccination"),
    "SH.STA.BRTC.ZS": ("Naissances assistées par du personnel qualifié (%)", "Accès aux soins"),
    "SH.MLR.INCD.P3": ("Incidence du paludisme (pour 1000 à risque)", "Maladies"),
    "SH.TBS.INCD": ("Incidence de la tuberculose (pour 100 000)", "Maladies"),
    "SH.DYN.AIDS.ZS": ("Prévalence du VIH, 15-49 ans (%)", "Maladies")}
OWID = {"life-expectancy": ("Espérance de vie (OWID, ans)", "Démographie"),
        "child-mortality": ("Mortalité des moins de 5 ans (OWID, %)", "Mortalité"),
        "maternal-mortality": ("Mortalité maternelle (OWID, pour 100 000)", "Mortalité")}
# ===========================================================================

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
log = logging.getLogger("sante")
COLS = ["source", "indicateur_code", "indicateur", "theme", "annee", "valeur",
        "valeur_min", "valeur_max", "sexe", "region"]
AUJOURDHUI = dt.date.today().isoformat()
ANNEES = set()   # rempli par --annees 2019,2020,2021 (vide = toutes les années)
HEADERS = {"User-Agent": "Mozilla/5.0 (memoire-sante-senegal)"}
REGIONS = ["Dakar", "Diourbel", "Fatick", "Kaffrine", "Kaolack", "Kédougou", "Kolda", "Louga", "Matam",
           "Saint-Louis", "Sédhiou", "Tambacounda", "Thiès", "Ziguinchor"]

# ============================ 1. TÉLÉCHARGEMENT ============================
VERIFIER_SSL = True   # --sans-ssl : le certificat du portail MSAS est expiré (à utiliser en connaissance de cause)

def api_msas(action, **p):
    r = requests.get(f"{PORTAIL_MSAS}/api/3/action/{action}", params=p, headers=HEADERS, timeout=60, verify=VERIFIER_SSL)
    r.raise_for_status(); j = r.json()
    if not j.get("success"): raise RuntimeError(str(j)[:200])
    return j["result"]

def _annee(*txt):
    for t in txt:
        m = re.search(r"(20[0-2]\d)", t or "")
        if m: return int(m.group(1))

def pdfs_annuaires():
    """Annuaires présents dans pdf_sources/, quel que soit leur nom (annuaire-ss-2019.pdf ou
    16_Annuaire_Statistique_Sanitaire_et_sociale_2020.pdf) : {année: chemin}. Les rapports de performance sont exclus."""
    res = {}
    for f in sorted(PDF_DIR.glob("*.pdf")) if PDF_DIR.exists() else []:
        if re.search("annuaire", f.name, re.I) and not re.search("performance|rapport", f.name, re.I):
            an = _annee(f.name)
            if an: res[an] = f
    return res

def lister_annuaires_msas():
    """Trouve les annuaires en ligne ET les PDF déjà présents localement.

    Le portail CKAN peut être temporairement indisponible (certificat SSL expiré).
    Dans ce cas, les PDF placés dans pdf_sources/ restent utilisables hors ligne.
    """
    exclure = re.compile(r"recherche|(^|[^a-z])rh([^a-z]|$)|performance|ressources.humaines", re.I)
    trouves = {}
    def ajouter(res):
        # CKAN resource_show renvoie {"resource": {...}} contrairement à package_search.
        if isinstance(res, dict) and isinstance(res.get("resource"), dict):
            res = res["resource"]
        if not isinstance(res, dict):
            return
        url = str(res.get("url", ""))
        nom = f"{res.get('name', '')} {url}"
        fmt = str(res.get("format", "")).lower()
        est_pdf = url.lower().split("?", 1)[0].endswith(".pdf") or fmt == "pdf"
        an = _annee(res.get("name"), url)
        if est_pdf and an and re.search("annuaire", nom, re.I) and not exclure.search(nom):
            trouves.setdefault(an, url)

    # Priorité aux fichiers déjà téléchargés : aucun accès Internet requis.
    for an, fichier in pdfs_annuaires().items():
        trouves[an] = fichier.resolve().as_uri()
    try:
        for q in ("annuaire", "annuaire statistiques sanitaires et sociales"):
            for ds in api_msas("package_search", q=q, rows=100)["results"]:
                for res in ds.get("resources", []): ajouter(res)
    except Exception as e:
        log.warning("Recherche API MSAS indisponible : %s", e)
    for rid in RESSOURCES_MSAS:
        try: ajouter(api_msas("resource_show", id=rid))
        except Exception as e: log.warning("ressource MSAS %s : %s", rid[:8], str(e)[:80])
    return dict(sorted(trouves.items()))

def telecharger_fichier(url, dest):
    with requests.get(url, headers=HEADERS, stream=True, timeout=180, verify=VERIFIER_SSL) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for b in r.iter_content(1 << 20): f.write(b)
    with open(dest, "rb") as f:
        if f.read(5) != b"%PDF-": dest.unlink(); raise ValueError("ce n'est pas un PDF")

def pdf_vers_texte(pdf, txt, layout=False, pages=None, plumber=False):
    """pdftotext si disponible (rapide), sinon pdfplumber. pages=(debut, fin) en numéros PDF.
    plumber=True force pdfplumber : le parseur des annuaires MSAS est écrit pour CE format (une ligne = une ligne de tableau).
    pdftotext en mode normal met chaque cellule sur sa propre ligne et casse l'extraction."""
    if not plumber and shutil.which("pdftotext"):
        cmd = ["pdftotext"] + (["-layout"] if layout else []) + (["-f", str(pages[0]), "-l", str(pages[1])] if pages else []) + [str(pdf), str(txt)]
        if subprocess.run(cmd, capture_output=True).returncode == 0: return
    import pdfplumber
    with pdfplumber.open(pdf) as doc, open(txt, "w", encoding="utf-8") as out:
        sel = doc.pages[pages[0] - 1:pages[1]] if pages else doc.pages
        for p in sel:
            out.write((p.extract_text(layout=layout) or "") + "\n")

def etape_telecharger(lister=False):
    PDF_DIR.mkdir(exist_ok=True)
    msas = {a: u for a, u in lister_annuaires_msas().items() if not ANNEES or a in ANNEES}
    log.info("Annuaires MSAS trouvés : %s", ", ".join(map(str, msas)) or "aucun")
    if lister:
        for a, u in msas.items(): print(f"  MSAS {a} : {u}")
        fichiers_msas = sorted(MANUEL.glob("msas_*.csv"))
        if fichiers_msas:
            print(f"  CSV MSAS déjà disponibles : {len(fichiers_msas)} fichiers dans {MANUEL}")
            for f in fichiers_msas: print(f"    - {f.name}")
        for c, u in EDS_PDF.items(): print(f"  EDS {c} : {u}")
        return
    # Le texte « pdfplumber » (ancien extracteur, validé sur 2021) n'est produit que pour l'annuaire de référence ;
    # les autres années utilisent l'extraction générique (texte avec mise en page, produit à l'étape extraire).
    local = pdfs_annuaires()
    chemin = lambda a: local.get(a, PDF_DIR / f"annuaire-ss-{a}.pdf")
    # Plus d'année de référence : tous les annuaires (2017 à 2023) passent par le même lecteur, qui reconstruit le texte à partir de la
    # position des mots (cache_texte/). Aucune conversion « pdftotext » n'est plus nécessaire ; l'ancien .txt 2021 n'est utilisé qu'en secours.
    jobs = [(chemin(a), u, None) for a, u in msas.items()]
    jobs += [(PDF_DIR / f"{c}.pdf", u, {"layout": True}) for c, u in EDS_PDF.items()]
    for pdf, url, opt in jobs:
        txt = pdf.with_suffix(".txt")
        try:
            if not pdf.exists():
                if url.startswith("file:"): log.warning("PDF local introuvable : %s", pdf.name); continue
                log.info("Téléchargement %s", pdf.name); telecharger_fichier(url, pdf); time.sleep(1)
            if opt is None: continue
            if not txt.exists():
                log.info("Conversion en texte %s (patience)…", pdf.name)
                pages = (95, 140) if pdf.stem == "FR390" else None       # FR390 : seul le tableau 8.3 nous intéresse
                pdf_vers_texte(pdf, txt, pages=pages, **opt)
        except Exception as e:
            log.warning("ECHEC %s : %s", pdf.name, e)

# ============================ 2. EXTRACTION ============================
ALIAS = {"saintlouis": "Saint-Louis", "tamba": "Tambacounda"}
def norm_region(s):
    k = s.strip().lower().replace("-", " ").replace("  ", " ")
    if k.replace(" ", "") in ALIAS: return ALIAS[k.replace(" ", "")]
    return next((r for r in REGIONS if r.lower() == k.replace("-", " ") or r.lower().replace("-", " ") == k), None)

def segmentations(tokens, k):
    res = []
    def rec(i, cur):
        if i == len(tokens):
            if len(cur) == k: res.append(list(cur))
            return
        if len(cur) > k: return
        t = tokens[i]
        cur.append(int(t)); rec(i + 1, cur); cur.pop()
        if cur and len(t) == 3 and i > 0:
            prev = cur.pop(); cur.append(prev * 1000 + int(t)); rec(i + 1, cur)
            cur.pop(); cur.append(prev)
    rec(0, [])
    return res

def lire_nombres(texte, k, check=None):
    toks = re.findall(r"\d+", texte)
    c = segmentations(toks, k)
    if check: c = [x for x in c if check(x)] or []
    if not c: raise ValueError("lecture impossible : " + texte[:60])
    return c[0]

def paires_ok(c, n=None):
    """Garçons ≈ filles pour chaque paire de colonnes (M, F)."""
    for i in range(0, (n or len(c)) - 1, 2):
        a, b = c[i], c[i + 1]
        if max(a, b) >= 1000 and not (b > 0 and 0.7 <= a / b <= 1.43): return False
    return True

def trouver_tableaux(L, motif):
    """Index (dans le corps du document) de tous les tableaux dont le titre correspond au motif.
    Les lignes de la 'Liste des tableaux' se terminent par un numéro de page : on les ignore."""
    return [n for n, l in enumerate(L)
            if re.match(r"\s*Tableau[ .]*\d+", l) and re.search(motif, l, re.I) and not re.search(r"\s\d{1,3}\s*$", l)]

def total_par_region(L, n0, k, check_fn, fenetre=240):
    """Tableaux où chaque région a une ligne 'Total' puis des lignes Urbaine / Rural.
    Deux dispositions existent dans les annuaires :
      (A) le nom de la région est seul sur sa ligne, AVANT la ligne 'Total' ;
      (B) la ligne 'Total' vient d'abord, et le nom de la région apparaît sur la ligne suivante : 'Dakar Urbaine ...'
          (cas de l'annuaire 2021). Les deux sont gérées."""
    res, region, total_en_attente = {}, None, None
    def lire(r, texte):
        if r and r not in res:
            try: res[r] = lire_nombres(texte, k, (lambda c, rr=r: check_fn(c, rr)) if check_fn else None)
            except ValueError: pass
    for l in L[n0:n0 + fenetre]:
        s = l.strip()
        if re.fullmatch(r"[A-Za-zéèô\- ]+", s) and norm_region(s):      # disposition (A)
            region, total_en_attente = norm_region(s), None; continue
        m = re.match(r"(Saint[ -]?Louis|[A-Za-zéèÉô]+)\s+Urbaine\b", s)   # disposition (B)
        if m and norm_region(m.group(1)):
            if total_en_attente is not None: lire(norm_region(m.group(1)), total_en_attente)
            region, total_en_attente = norm_region(m.group(1)), None; continue
        m = re.match(r"Total\s+(\d.*)$", s)
        if m:
            if region and region not in res and total_en_attente is None and not re.search(r"Urbaine|Rural", s):
                # (A) : la région est déjà connue ; (B) : on garde la ligne pour la région qui suit
                if disposition_A(L, n0, fenetre): lire(region, m.group(1)); continue
            total_en_attente = m.group(1)
    return res

def disposition_A(L, n0, fenetre):
    """Vrai si les noms de région sont seuls sur leur ligne (disposition A)."""
    return any(re.fullmatch(r"[A-Za-zéèô\- ]+", l.strip()) and norm_region(l.strip()) for l in L[n0:n0 + fenetre])

def lignes_region(L, n0, k, check=None, fenetre=90):
    """Tableaux où chaque région est sur une ligne : 'Dakar 12 345 ...'."""
    res = {}
    for l in L[n0:n0 + fenetre]:
        m = re.match(r"\s*(Saint[ -]?Louis|[A-Za-zéèÉô]+)\s+(\d[\d ,%]*)$", l)
        if m and norm_region(m.group(1)) and norm_region(m.group(1)) not in res:
            try: res[norm_region(m.group(1))] = lire_nombres(m.group(2).replace(",", "."), k, check)
            except ValueError: pass
    return res

def mk(source, code, nom, theme, region, valeur, annee):
    return dict(source=source, indicateur_code=code, indicateur=nom, theme=theme, annee=annee, valeur=valeur,
                valeur_min=None, valeur_max=None, sexe="Total", region=region)

def avec_national(rows, code, nom, theme, annee, d, mode="somme", denom=None):
    """Ajoute les lignes régionales + une ligne National (somme, ou rapport somme/somme)."""
    if not d: raise ValueError("aucune région lue")   # évite d'écrire un faux 'National = 0' quand l'extraction échoue
    for r, v in d.items(): rows.append(mk("MSAS", code, nom, theme, r, v, annee))
    if mode == "somme":   rows.append(mk("MSAS", code, nom, theme, "National", sum(d.values()), annee))

def extraire_msas(txt_path, annee):
    L = Path(txt_path).read_text(encoding="utf-8", errors="replace").splitlines()
    rows, notes = [], []
    def essayer(nom, fn):
        try: fn()
        except Exception as e: notes.append(f"{nom} : non extrait ({str(e)[:70]})")

    pop, naiss, pev = {}, {}, {}
    def t_pop():
        n = trouver_tableaux(L, r"population totale par sexe")[0]
        pop.update({r: v[2] for r, v in total_par_region(L, n, 3, lambda c, r: c[0] + c[1] == c[2]).items()})
        avec_national(rows, "msas_population", "Population totale", "Démographie", annee, {r: v for r, v in pop.items()})
    essayer("population", t_pop)
    def t_naiss():
        n = trouver_tableaux(L, r"population cible en santé maternelle")[0]
        d = total_par_region(L, n, 3, lambda c, r: not pop or 0.015 * pop[r] <= c[0] <= 0.06 * pop[r])
        naiss.update({r: v[0] for r, v in d.items()})
    essayer("naissances attendues", t_naiss)
    def t_pev():
        n = trouver_tableaux(L, r"population.? cible en santé infanto")[0]
        d = total_par_region(L, n, 13, lambda c, r: (not naiss or 0.8 * naiss[r] <= c[1] <= 1.25 * naiss[r]) and c[0] < c[1] < c[2])
        pev.update({r: v[1] for r, v in d.items()})
    essayer("population cible PEV", t_pev)

    def t_palu():
        n = trouver_tableaux(L, r"cas de paludisme")[0]
        ok = lambda c: (c[0] >= c[1] >= c[2] >= c[3] and c[3] >= c[5] and c[3] >= c[6] and c[3] >= c[7]
                        and 0.5 * c[3] <= c[4] <= 1.5 * c[3] and c[8] >= c[9] >= c[10])
        d = lignes_region(L, n, 11, ok, 100)
        if len(d) < 8: raise ValueError(f"{len(d)} régions seulement")
        for code, nom, i in (("msas_palu_confirmes", "Cas de paludisme confirmés", 3), ("msas_palu_graves", "Cas de paludisme grave", 7),
                             ("msas_palu_deces", "Décès liés au paludisme (tous âges)", 9)):
            avec_national(rows, code, nom, "Maladies", annee, {r: float(v[i]) for r, v in d.items()})
        if pop:
            tot = sum(v[3] for v in d.values())
            for r, v in d.items():
                if r in pop: rows.append(mk("MSAS", "msas_palu_incidence", "Cas confirmés de paludisme pour 1000 habitants (pour 1000)", "Maladies", r, round(v[3] / pop[r] * 1000, 2), annee))
            rows.append(mk("MSAS", "msas_palu_incidence", "Cas confirmés de paludisme pour 1000 habitants (pour 1000)", "Maladies", "National", round(tot / sum(pop.values()) * 1000, 2), annee))
    essayer("paludisme", t_palu)

    def t_vih():
        n = trouver_tableaux(L, r"dépistées et du taux de séropositivité")[0]
        dep, pos = {}, {}
        for l in L[n:n + 45]:
            m = re.match(r"\s*([A-Za-zéèô ]+?)\s+(\d+)\s+(\d+)\s+(\d+),(\d+)%", l)
            if m and norm_region(m.group(1)): dep[norm_region(m.group(1))] = int(m.group(2)); pos[norm_region(m.group(1))] = int(m.group(3))
        if len(dep) < 8: raise ValueError(f"{len(dep)} régions seulement")
        avec_national(rows, "msas_vih_depistes", "Personnes dépistées VIH", "Maladies", annee, {r: float(v) for r, v in dep.items()})
        avec_national(rows, "msas_vih_positifs", "Personnes séropositives (dépistage)", "Maladies", annee, {r: float(v) for r, v in pos.items()})
        nom = "Taux de séropositivité parmi les dépistés (%)"
        for r in dep: rows.append(mk("MSAS", "msas_vih_taux", nom, "Maladies", r, round(pos[r] / dep[r] * 100, 2), annee))
        rows.append(mk("MSAS", "msas_vih_taux", nom, "Maladies", "National", round(sum(pos.values()) / sum(dep.values()) * 100, 2), annee))
    essayer("VIH", t_vih)

    def t_deces_mat():
        n = trouver_tableaux(L, r"décès maternel.*par période")[0]
        d = lignes_region(L, n, 5, lambda c: c[1] + c[2] + c[3] == c[0], 50)
        if len(d) < 8: raise ValueError(f"{len(d)} régions seulement")
        dm = {r: float(v[0]) for r, v in d.items()}
        avec_national(rows, "msas_deces_maternels", "Décès maternels notifiés (structures de santé)", "Mortalité", annee, dm)
        if naiss:
            nom = "Décès maternels notifiés pour 100 000 naissances attendues (pour 100 000)"
            for r, v in dm.items():
                if r in naiss: rows.append(mk("MSAS", "msas_deces_mat_taux", nom, "Mortalité", r, round(v / naiss[r] * 1e5, 1), annee))
            rows.append(mk("MSAS", "msas_deces_mat_taux", nom, "Mortalité", "National", round(sum(dm.values()) / sum(naiss.values()) * 1e5, 1), annee))
    essayer("décès maternels", t_deces_mat)

    # --- Vaccination : doses (0-11 mois, garçons + filles) / population cible PEV 0-11 mois ---
    def doses(motif_table, mots, k, i0):
        for n in trouver_tableaux(L, r"0 à 11 mois vaccinés par antigène"):
            if re.search(mots, " ".join(L[n:n + 8])):
                d = lignes_region(L, n, k, lambda c: paires_ok(c), 110)
                if len(d) >= 8: return {r: v[i0] + v[i0 + 1] for r, v in d.items()}
        raise ValueError("tableau non trouvé")
    def t_vac():
        if not pev: raise ValueError("population cible PEV absente")
        specs = [("msas_couv_bcg", "Couverture vaccinale BCG, 0-11 mois (%)", r"\bBCG\b", 8, 0),
                 ("msas_couv_dtc3", "Couverture vaccinale DTC-HepB-Hib 3, 0-11 mois (%)", r"PENTA 3", 12, 8),
                 ("msas_couv_rougeole", "Couverture vaccinale rougeole-rubéole 1, 0-11 mois (%)", r"Rub[ée]ole", 18, 8)]
        for code, nom, mots, k, i0 in specs:
            try:
                d = doses(None, mots, k, i0)
                regs = [r for r in d if r in pev]
                for r in regs: rows.append(mk("MSAS", code, nom, "Vaccination", r, round(d[r] / pev[r] * 100, 1), annee))
                rows.append(mk("MSAS", code, nom, "Vaccination", "National", round(sum(d[r] for r in regs) / sum(pev[r] for r in regs) * 100, 1), annee))
            except Exception as e: notes.append(f"{code} : non extrait ({str(e)[:60]})")
        n = trouver_tableaux(L, r"0 à 23 mois vaccinés par sexe")[0]
        d = lignes_region(L, n, 8, lambda c: paires_ok(c), 70)
        nom = "Couverture vaccinale complète, 0-11 mois (%)"
        regs = [r for r in d if r in pev]
        for r in regs: rows.append(mk("MSAS", "msas_couv_complete", nom, "Vaccination", r, round((d[r][4] + d[r][5]) / pev[r] * 100, 1), annee))
        if regs: rows.append(mk("MSAS", "msas_couv_complete", nom, "Vaccination", "National",
                               round(sum(d[r][4] + d[r][5] for r in regs) / sum(pev[r] for r in regs) * 100, 1), annee))
    essayer("vaccination", t_vac)
    log.info("MSAS %s : %d lignes extraites%s", annee, len(rows), (" | " + " ; ".join(notes)) if notes else "")
    return pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)

EDS_T9 = [(0, "eds_cpn_qualifie", "Femmes ayant reçu des soins prénatals par un prestataire qualifié (%)", "Accès aux soins"),
          (1, "eds_cpn4", "Femmes ayant effectué 4 visites prénatales ou plus (%)", "Accès aux soins"),
          (4, "eds_accouch_assiste", "Naissances assistées par un prestataire qualifié (%)", "Accès aux soins"),
          (5, "eds_accouch_structure", "Accouchements en établissement de santé (%)", "Accès aux soins"),
          (6, "eds_postnatal_2j", "Femmes ayant reçu des soins postnatals dans les 2 jours (%)", "Accès aux soins")]
EDS_T10 = [(0, "eds_vac_bcg", "Enfants 12-23 mois vaccinés BCG (%)", "Vaccination"),
           (4, "eds_vac_dtc3", "Enfants 12-23 mois ayant reçu DTC-HepB-Hib 3 (%)", "Vaccination"),
           (15, "eds_vac_rougeole", "Enfants 12-23 mois vaccinés contre la rougeole (%)", "Vaccination"),
           (16, "eds_vac_complet_base", "Enfants 12-23 mois ayant reçu tous les antigènes de base (%)", "Vaccination"),
           (17, "eds_vac_complet_calendrier", "Enfants 12-23 mois complètement vaccinés selon le calendrier national (%)", "Vaccination"),
           (18, "eds_vac_aucun", "Enfants 12-23 mois n'ayant reçu aucun vaccin (%)", "Vaccination")]

def extraire_eds(pr152_txt, fr390_txt=None, annee=2023):
    PCT = re.compile(r"\d+,\d+")
    rows, notes = [], []
    L = Path(pr152_txt).read_text(encoding="utf-8", errors="replace").splitlines()
    noms = REGIONS + ["Urbain", "Rural", "Ensemble"]
    def titre(L_, debut):
        return next(n for n, l in enumerate(L_) if l.strip().startswith(debut) and "...." not in l)
    for debut, spec, att in (("Tableau 9 Indicateurs des soins", EDS_T9, 7), ("Tableau 10 Vaccination", EDS_T10, 19)):
        try:
            n0, d = titre(L, debut), {}
            for l in L[n0:n0 + 130]:
                m = re.match(r"\s*(Saint-Louis|[A-Za-zÀ-ÿ]+)\s", l)
                if m and m.group(1) in noms and m.group(1) not in d:
                    v = PCT.findall(l)
                    if len(v) >= att: d[m.group(1)] = [float(x.replace(",", ".")) for x in v]
            if sum(r in d for r in REGIONS) < 14: notes.append(f"{debut[:12]} : {sum(r in d for r in REGIONS)}/14 régions")
            for nom, v in d.items():
                reg = "National" if nom == "Ensemble" else nom
                for pos, code, ind, th in spec:
                    if 0 <= v[pos] <= 100: rows.append(mk("ANSD-EDS", code, ind, th, reg, v[pos], annee))
        except Exception as e: notes.append(f"{debut[:12]} : {str(e)[:60]}")
    try:   # mortalité nationale, 3 périodes de 5 ans (année = fin de période)
        n8 = titre(L, "Tableau 8 Quotient")
        per = {"0–4": annee, "5–9": annee - 5, "10–14": annee - 10}
        lib = ["néonatale", "post-néonatale", "infantile", "juvénile", "infanto-juvénile"]
        cod = ["neonatale", "post_neonatale", "infantile", "juvenile", "infanto_juvenile"]
        for l in L[n8:n8 + 25]:
            m = re.match(r"\s*(0–4|5–9|10–14)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", l)
            if m:
                for k in range(5): rows.append(mk("ANSD-EDS", f"eds_mort_{cod[k]}", f"Quotient de mortalité {lib[k]} (pour 1000)", "Mortalité", "National", float(m.group(2 + k)), per[m.group(1)]))
    except Exception as e: notes.append(f"Tableau 8 : {str(e)[:60]}")
    if fr390_txt and Path(fr390_txt).exists():     # mortalité par région (10 ans avant l'enquête), rapport complet
        try:
            L2 = Path(fr390_txt).read_text(encoding="utf-8", errors="replace").splitlines()
            n83 = titre(L2, "Tableau 8.3 Quotients")
            cod = ["neonatale", "post_neonatale", "infantile", "juvenile", "infanto_juvenile"]
            lib = ["néonatale", "post-néonatale", "infantile", "juvénile", "infanto-juvénile"]
            vus = set()
            for l in L2[n83 + 5:n83 + 70]:
                m = re.match(r"\s*(Saint-Louis|[A-Za-zÀ-ÿ]+)((?:\s+\(?\d+\)?){5})\s*$", l)
                if m and m.group(1) in REGIONS and m.group(1) not in vus:
                    vus.add(m.group(1)); vals = [float(x) for x in re.findall(r"\d+", m.group(2))]
                    for k in range(5): rows.append(mk("ANSD-EDS", f"eds_mort10_{cod[k]}", f"Quotient de mortalité {lib[k]}, 10 ans avant l'enquête (pour 1000)", "Mortalité", m.group(1), vals[k], annee))
            if len(vus) < 14: notes.append(f"Tableau 8.3 : {len(vus)}/14 régions")
        except Exception as e: notes.append(f"Tableau 8.3 : {str(e)[:60]}")
    log.info("EDS %s : %d lignes extraites%s", annee, len(rows), (" | " + " ; ".join(notes)) if notes else "")
    return pd.DataFrame(rows, columns=COLS)

# ============== 2bis. EXTRACTION GÉNÉRIQUE DES TABLEAUX RÉGIONAUX (annuaires 2006-2021) ==============
# Le texte de chaque page est lu en conservant la mise en page : une ligne de tableau commence par le nom
# d'une région ; les colonnes sont séparées par 2 espaces ou plus (un espace simple sépare les milliers).
# Chaque série retenue est contrôlée : somme des régions = total national publié (tolérance 0,5 %).
import unicodedata

def _cle(s):
    s = unicodedata.normalize("NFKD", str(s))
    return re.sub(r"[^a-z]", "", "".join(c for c in s if not unicodedata.combining(c)).lower())

_REG_CLE = {_cle(r): r for r in REGIONS}
_REG_CLE.update({"stlouis": "Saint-Louis", "tamba": "Tambacounda"})
_RE_TITRE = re.compile(r"Tableau[\s.:]*(\d+\s*[a-zA-Z]?)\s*[:.\-]?\s*(.+)", re.I)
_RE_NB = re.compile(r"^-?\d[\d\s]*(?:[.,]\d+)?\s*%?$")
_MILIEUX = {"total", "urbaine", "urbain", "rural", "rurale"}

ECART_CELLULE = 8.0   # points : un écart plus grand entre deux mots = nouvelle colonne (espace ordinaire ~2,4 à 3 pt, parfois 6 pt dans « 1 399 221 »)

def texte_layout(pdf):
    """Texte des pages reconstruit à partir de la POSITION des mots (pdfplumber), pages séparées par \\f.
    Indépendant de poppler / pdftotext (dont les versions Windows donnent des mises en page différentes) :
    deux mots séparés de plus de ECART_CELLULE points sont placés dans deux colonnes (séparées par 3 espaces)."""
    CACHE_DIR = PDF_DIR / "cache_texte"; CACHE_DIR.mkdir(exist_ok=True)
    cache = CACHE_DIR / f"{pdf.stem if not _annee(pdf.name) else 'annuaire_' + str(_annee(pdf.name))}.mots{int(ECART_CELLULE)}.txt"
    if cache.exists(): return cache.read_text(encoding="utf-8", errors="replace").split("\f")
    import pdfplumber
    pages = []
    with pdfplumber.open(pdf) as doc:
        for n, page in enumerate(doc.pages, start=1):
            pages.append(_page_vers_texte(page))
            if n % 100 == 0: log.info("   %s : %d pages lues", pdf.name[:30], n)
    cache.write_text("\f".join(pages), encoding="utf-8")
    return pages

def _page_vers_texte(page):
    """Une page pdfplumber -> texte (une ligne par ligne de tableau, colonnes séparées par 3 espaces)."""
    try: mots = page.extract_words(x_tolerance=1.5, y_tolerance=3)
    except Exception: mots = []
    mots.sort(key=lambda w: (w["top"], w["x0"]))
    lignes, cur = [], []
    for w in mots:
        if cur and abs(w["top"] - cur[0]["top"]) > 3: lignes.append(cur); cur = []
        cur.append(w)
    if cur: lignes.append(cur)
    out = []
    for l in lignes:
        l.sort(key=lambda w: w["x0"]); txt, prev = "", None
        for w in l:
            txt += (("   " if w["x0"] - prev["x1"] > ECART_CELLULE else " ") if prev else "") + w["text"]; prev = w
        out.append(txt)
    return "\n".join(out)

def _nombre(c):
    c = c.strip()
    if not c or not _RE_NB.match(c): return None
    try: return float(c.replace("%", "").replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except ValueError: return None

_NOMS_NAT = ("senegal", "total", "ensemblesenegal")
def _est_nom_region(c): return _cle(c) in _REG_CLE or _cle(c) in _NOMS_NAT

def _eclater_blocs(ligne):
    """Tableaux à deux blocs côte à côte (ex. décès maternels 2019 : « Dakar 76 370   Matam 43 222 ») : une ligne -> deux lignes."""
    cel = [c.strip() for c in re.split(r"\s{2,}|\t+", ligne.strip()) if c.strip()]
    for i in range(3, len(cel)):
        if _est_nom_region(cel[i]) and not _est_nom_region(cel[i - 1]) and _nombre(cel[i - 1]) is not None and _est_nom_region(cel[0]):
            return ["   ".join(cel[:i]), "   ".join(cel[i:])]
    return [ligne]

def _ligne(ligne):
    cel = [c.strip() for c in re.split(r"\s{2,}|\t+", ligne.strip()) if c.strip()]
    while len(cel) > 2 and re.fullmatch(r"\d{1,2}", cel[0]) and _est_nom_region(cel[1]): cel = cel[1:]     # chiffre parasite (numéro de page vertical)
    if len(cel) < 2: return None
    reste, milieu = cel[1:], None
    if reste and reste[0].lower() in _MILIEUX: milieu, reste = reste[0].lower(), reste[1:]
    vals = [_nombre(c) for c in reste]
    return (cel[0], milieu, vals) if any(v is not None for v in vals) else None

def lire_tableaux_regionaux(pages):
    """Toutes les lignes régionales / nationales : (tableau, titre, page, région, milieu, [valeurs])."""
    sortie, num, titre = [], "", ""
    def ajouter(p, reg, milieu, vals): sortie.append((num, titre, p, reg, milieu or "total", vals))
    for p, texte in enumerate(pages, start=1):
        courante, pendant = None, None
        for brut in (b2 for b1 in texte.splitlines() for b2 in _eclater_blocs(b1)):
            m = _RE_TITRE.search(brut)
            if m and not re.search(r"\.{4,}\s*\d+\s*$", brut):        # on ignore la liste des tableaux
                if pendant is not None: ajouter(p, "National", "total", pendant); pendant = None
                num, titre, courante = m.group(1).replace(" ", ""), m.group(2).strip(), None
                continue
            r = _ligne(brut)
            if r is None: continue
            lib, milieu, vals = r
            reg = _REG_CLE.get(_cle(lib))
            nat = _cle(lib) in ("senegal", "total", "ensemblesenegal")
            if pendant is not None:     # variante 2019-2021 : « Total » puis « Région  Urbaine » à la ligne suivante
                ajouter(p, reg if (reg and milieu) else "National", "total", pendant); pendant = None
            if lib.lower() in ("total", "pt"): pendant = vals; continue
            if reg: courante = reg; ajouter(p, reg, milieu, vals)
            elif nat: ajouter(p, "National", milieu, vals)
            elif lib.lower() in _MILIEUX and courante: ajouter(p, courante, lib.lower(), vals)
        if pendant is not None: ajouter(p, "National", "total", pendant)
    return sortie

# --- Séries retenues : (code, libellé, thème, [spécifications par année]) ---------------------------------------
def _spec(annees, regex, col, tableau=None, min_reg=14, additif=True, fusion=False):
    """annees : années où la spécification s'applique ; regex : titre du tableau ; col : colonne (1 = première valeur, -1 = dernière) ;
    tableau : numéro du tableau (évite les homonymes) ; additif=False pour les taux (pas de somme des régions) ;
    fusion=True si un même tableau est coupé en deux tableaux numérotés (même titre)."""
    return dict(annees=annees, regex=regex, col=col, tableau=tableau, min_reg=min_reg, additif=additif, fusion=fusion)

A16_23 = range(2016, 2024)      # 2022 et 2023 : tentés dès que les PDF sont déposés dans pdf_sources/ ; chargés après validation (VALIDEES)
A17_23 = range(2017, 2024)
A16_21 = A16_23                 # (nom conservé pour compatibilité)
_CPN = r"consultations pr[ée]natales (?:selon le rang|par rang)"
_VIH = r"personnes d[ée]pist[ée]es et du taux de s[ée]ropositivit[ée]"
_TBVIH = r"infection [àa] VIH chez les patients TB"
_COHORTE_TB = r"analyse de cohorte de malades.*pharmaco ?sensible"
MSAS_SERIES = [
    # --- démographie et populations cibles ---
    ("msas_population", "Population totale", "Démographie", [
        _spec(A16_23, r"population totale", 3, "1"),
        _spec([2009], r"Distribution de la population en 2009", 1, "2"),
        _spec([2010, 2011], r"Ratio population infrastructures", 1)]),
    ("msas_population_ancien_decoupage", "Population totale, ancien découpage en 11 à 12 régions (nombre)", "Démographie", [
        _spec([2006], r"Distribution de la population par R[ée]gion en", 1, "4", 11),
        _spec([2007], r"Distribution de la population par r[ée]gion en", 1, "1", 11),
        _spec([2008], r"Distribution de la population selon la r[ée]gion", 1, "1", 11)]),
    ("msas_naissances_attendues", "Naissances attendues (nombre)", "Démographie", [
        _spec([2017, 2018], r"population totale par sexe et populations? cibles? en sant[ée] maternelle", 4, "1"),
        _spec(range(2019, 2024), r"populations? cibles? en sant[ée] maternelle", 1, "2")]),
    # --- accouchements ---
    ("msas_accouch_structure", "Accouchements dans une structure de santé (nombre)", "Accès aux soins",
        [_spec(A16_23, r"accouchements selon le lieu", 1)]),
    ("msas_accouch_qualifie", "Accouchements effectués par un personnel qualifié (nombre)", "Accès aux soins",
        [_spec([2016, 2018, 2019, 2020, 2021, 2022, 2023], r"accouchements selon le lieu", 3),
         _spec([2017], r"accouchements selon le lieu", 4)]),     # 2017 : colonne supplémentaire (« autres lieux »)
    # --- consultations prénatales (CPN) : nombres par région ---
    ("msas_cpn_premier_contact", "Premier contact en CPN (nombre de femmes)", "Accès aux soins", [_spec(A17_23, _CPN, 1)]),
    ("msas_cpn1", "CPN1 (nombre de consultations)", "Accès aux soins", [_spec(A17_23, _CPN, 2)]),
    ("msas_cpn2", "CPN2 (nombre de consultations)", "Accès aux soins", [_spec(A17_23, _CPN, 3)]),
    ("msas_cpn3", "CPN3 (nombre de consultations)", "Accès aux soins", [_spec(A17_23, _CPN, 4)]),
    ("msas_cpn4", "CPN4 (nombre de consultations)", "Accès aux soins", [_spec(A17_23, _CPN, 5)]),
    ("msas_cpn4_complet", "Femmes enceintes ayant effectué complètement 4 CPN (nombre)", "Accès aux soins",
        [_spec([a for a in A17_23 if a != 2018], _CPN, 6)]),
    ("msas_cpn4_normes", "Femmes ayant effectué 4 CPN selon les normes (nombre)", "Accès aux soins",
        [_spec([2018], _CPN, 6), _spec([a for a in A17_23 if a != 2018], _CPN, 7)]),
    # --- paludisme ---
    ("msas_palu_suspects", "Cas suspects de paludisme (nombre)", "Maladies", [_spec(A17_23, r"cas de pal", 2)]),
    ("msas_palu_confirmes", "Cas de paludisme confirmés", "Maladies",
        [_spec([2017, 2019, 2020, 2021, 2022, 2023], r"cas de pal", 4), _spec([2018], r"cas de pal", 3)]),
    ("msas_palu_graves", "Cas de paludisme grave", "Maladies", [
        _spec([2018], r"cas de pal", 7), _spec([2019, 2020, 2021, 2022, 2023], r"cas de pal", 8)]),
    ("msas_palu_deces", "Décès liés au paludisme (tous âges)", "Maladies", [
        _spec([2017], r"principaux indicateurs du paludisme", 5, "90"), _spec([2018], r"cas de pal", 9),
        _spec([2019, 2020, 2021, 2022, 2023], r"cas de pal", 10)]),
    ("msas_palu_deces_u5", "Décès liés au paludisme chez les moins de 5 ans", "Maladies", [
        _spec([2017], r"principaux indicateurs du paludisme", 6, "90"), _spec([2018], r"cas de pal", 10),
        _spec([2019, 2020, 2021, 2022, 2023], r"cas de pal", 11)]),
    ("msas_tb_cas_tbvih", "Cas de TB détectés, toutes formes (tableau TB/VIH, par région)", "Tuberculose", [
        _spec([2017], _TBVIH, 1, "74"), _spec([2018], _TBVIH, 1, "237"), _spec([2020], _TBVIH, 1, "50"),
        _spec([2021], _TBVIH, 1, fusion=True)]),     # 2019 volontairement absent : le tableau 249 de l'annuaire 2019 reprend les valeurs 2018
    # --- VIH : personnes dépistées, séropositives, taux ---
    ("msas_vih_depistes", "Personnes dépistées VIH", "VIH", [_spec(A17_23, _VIH, 1, fusion=True)]),
    ("msas_vih_positifs", "Personnes séropositives au VIH parmi les dépistés", "VIH", [_spec(A17_23, _VIH, 2, fusion=True)]),
    ("msas_vih_taux", "Taux de séropositivité parmi les dépistés VIH (%)", "VIH", [_spec(A17_23, _VIH, 3, additif=False, fusion=True)]),
    # --- mortalité maternelle : décès maternels notifiés (1re colonne = total) ---
    ("msas_deces_maternels", "Décès maternels enregistrés", "Mortalité", [
        _spec([2017], r"d[ée]c[èe]s maternels selon la p[ée]riode", 1, "64"),
        _spec([2018], r"d[ée]c[èe]s selon la cause par r[ée]gion", 1, "229"),
        _spec([2019], r"d[ée]c[èe]s maternels et n[ée]onatals par r[ée]gion", 1, "243"),
        _spec([2020], r"d[ée]c[èe]s maternels par cause", 1, "137"),
        _spec([2021], r"d[ée]c[èe]s maternelle? par p[ée]riode", 1, "117"),
        _spec([2022, 2023], r"d[ée]c[èe]s maternel", 1)]),
    # --- tuberculose ---
    ("msas_tb_detectes", "Cas de tuberculose détectés (toutes formes)", "Tuberculose", [
        _spec([2019], r"tuberculose pharmaco sensible toutes formes", 2, "250"),
        _spec([2020], r"tuberculose pharmaco sensible toutes formes", 2, "51")]),
    ("msas_tb_cohorte_cas", "Cas de TB pharmaco-sensible de la cohorte analysée (nombre)", "Tuberculose", [
        _spec([2018], _COHORTE_TB, 1, "253"), _spec([2019], _COHORTE_TB, 1, "267"), _spec([2020], _COHORTE_TB, 1, "55")]),
    ("msas_tb_succes", "Taux de succès thérapeutique TB pharmaco-sensible, cohorte analysée (%)", "Tuberculose", [
        _spec([2018], _COHORTE_TB, 5, "253", additif=False), _spec([2019], _COHORTE_TB, 5, "267", additif=False),
        _spec([2020], _COHORTE_TB, 3, "55", additif=False)]),
]
TOLERANCE_SOMME = 0.005

def _valeur(vals, col):
    try: return vals[col - 1 if col > 0 else col]
    except IndexError: return None

def extraire_msas_generique(pdf, annee, lignes=None):
    """Retourne (lignes au format COLS, contrôles). Seules les séries qui passent le contrôle sont retournées :
    - séries additives : somme des régions = total national publié (tolérance 0,5 %), le total pouvant se trouver dans une autre
      colonne de la ligne « Sénégal » quand deux cellules ont été fusionnées à la lecture (cas du paludisme 2017) ;
    - taux (additif=False) : 14 régions lues et valeurs comprises entre 0 et 200."""
    lignes = lignes if lignes is not None else lire_tableaux_regionaux(texte_layout(pdf))
    rows, controles = [], []
    for code, nom, theme, specs in MSAS_SERIES:
        for sp in specs:
            if annee not in sp["annees"]: continue
            candidats = {}
            for num, titre, page, reg, milieu, vals in lignes:
                if milieu != "total" or not re.search(sp["regex"], titre, re.I): continue
                if sp["tableau"] and num != sp["tableau"]: continue
                v = _valeur(vals, sp["col"])
                if v is None: continue
                cle = ("*",) if sp["fusion"] else (num, titre)
                candidats.setdefault(cle, {}).setdefault(reg, (page, v, vals))
            meilleur = max(candidats.values(), key=lambda d: len([r for r in d if r != "National"]), default={})
            regs = {r: x for r, x in meilleur.items() if r != "National"}
            nat = meilleur.get("National")
            tot = nat[1] if nat else None
            ctrl = dict(source="MSAS", annee=annee, indicateur_code=code, nb_regions=len(regs),
                        somme_regions=sum(x[1] for x in regs.values()) if (regs and sp["additif"]) else None,
                        total_national=tot, ecart_pct=None, page=None)
            if len(regs) < sp["min_reg"]:
                ctrl["statut"] = f"rejeté : {len(regs)}/{sp['min_reg']} régions lues" if regs else "absent : tableau non trouvé"
            elif not sp["additif"]:
                if any(not 0 <= x[1] <= 200 for x in regs.values()): ctrl["statut"] = "rejeté : valeur hors de la plage 0-200"
                else: ctrl["statut"] = "accepté : taux publiés (non additifs)"
            else:
                som = ctrl["somme_regions"]
                longueurs = sorted(len(x[2]) for x in regs.values())
                fusion_nat = nat is not None and (len(nat[2]) < longueurs[len(longueurs) // 2] or any(x is not None and x > 1e11 for x in nat[2]))
                if fusion_nat:      # ligne « Sénégal » dont deux cellules ont fusionné (ex. « 12 149 509 2 035 693 ») : les positions sont décalées
                    proche = next((x for x in nat[2] if x is not None and x < 1e11 and abs(som - x) <= TOLERANCE_SOMME * abs(x) + 1), None)
                    if proche is None: ctrl["statut"] = "rejeté : ligne Sénégal à cellules fusionnées, somme non retrouvée"
                    else:
                        tot, ctrl["total_national"], ctrl["ecart_pct"] = som, proche, round(100 * (som - proche) / proche, 3)
                        ctrl["statut"] = "accepté : ligne Sénégal à cellules fusionnées ; total = somme des régions (recoupée avec une cellule du total publié)"
                elif tot is not None and tot:
                    ctrl["ecart_pct"] = round(100 * (som - tot) / tot, 3)
                    ok = abs(som - tot) <= TOLERANCE_SOMME * abs(tot) + 1
                    ctrl["statut"] = "accepté" if ok else "rejeté : somme des régions ≠ total national"
                    if not ok:      # cellules fusionnées dans la ligne « Sénégal » : le total publié est dans une autre colonne
                        alt = next((x for x in nat[2] if x is not None and abs(som - x) <= TOLERANCE_SOMME * abs(x) + 1), None)
                        if alt is not None:
                            tot, ctrl["total_national"], ctrl["ecart_pct"] = alt, alt, round(100 * (som - alt) / alt, 3)
                            ctrl["statut"] = "accepté : total national retrouvé dans une autre colonne de la ligne Sénégal (cellules fusionnées)"
                else:
                    ctrl["statut"] = "accepté : total national absent"
            if ctrl["statut"].startswith("accepté"):
                ctrl["page"] = min(x[0] for x in regs.values())
                for r, x in regs.items(): rows.append(mk("MSAS", code, nom, theme, r, x[1], annee))
                if len(regs) == 14:
                    if not sp["additif"]: valeur_nat = tot
                    else: valeur_nat = tot if tot is not None else ctrl["somme_regions"]
                    if valeur_nat is not None: rows.append(mk("MSAS", code, nom, theme, "National", valeur_nat, annee))
            controles.append(ctrl)
    return (pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)), controles


# Taux de couverture vaccinale DÉJÀ PUBLIÉS par région (tableau « Taux de couverture vaccinale par antigène (en %) par région »,
# présent dans les annuaires 2018 à 2020 notamment). Mêmes codes que l'extracteur 2021, qui recalcule le taux à partir des doses.
_COUV_PUBLIEE = [("msas_couv_bcg", "Couverture vaccinale BCG, 0-11 mois (%)", r"^BCG$"),
                 ("msas_couv_dtc3", "Couverture vaccinale DTC-HepB-Hib 3, 0-11 mois (%)", r"^Penta\W*3$"),
                 ("msas_couv_rougeole", "Couverture vaccinale rougeole-rubéole 1, 0-11 mois (%)", r"^RR\W*1$"),
                 ("msas_couv_penta1", "Couverture vaccinale Penta-1 (%)", r"^Penta\W*1$"),
                 ("msas_couv_rr2", "Couverture vaccinale RR-2 (%)", r"^RR\W*2$"),
                 ("msas_couv_vaa", "Couverture vaccinale VAA (%)", r"^VAA$"),
                 ("msas_couv_hepb24h", "Couverture vaccinale HepB0/24 h (%)", r"^HepB"),
                 ("msas_couv_vph1", "Couverture vaccinale VPH-1 (%)", r"^VPH\W*1$"),
                 ("msas_couv_vph2", "Couverture vaccinale VPH-2 (%)", r"^VPH\W*2$")]

def extraire_couverture_publiee(pdf, annee):
    """Retourne (DataFrame au format COLS, lignes de contrôle). Vide si l'annuaire n'a pas ce tableau.
    Contrôles : au moins 13 régions lues, une valeur par colonne d'en-tête, valeurs entre 0 et 200 %
    (au-delà de 100 %, c'est le dénominateur du MSAS qui est sous-estimé : la valeur est publiée telle quelle et signalée)."""
    vide = (pd.DataFrame(columns=COLS), [])
    page_trouvee, L, deb, entete = None, [], None, None
    for n, texte in enumerate(texte_layout(pdf), start=1):
        L = texte.splitlines()
        deb = next((i for i, l in enumerate(L) if re.search(r"Taux de couverture vaccinale par antig[èe]ne", l, re.I) and not re.search(r"\.{4,}", l)), None)
        if deb is None: continue
        entete = next((l for l in L[deb + 1:deb + 6] if re.search(r"penta", l, re.I)), None)
        if entete: page_trouvee = n; break
    if not entete: return vide
    colonnes = [c for c in re.split(r"\s{2,}", entete.strip()) if c][1:]          # sans la colonne « Régions »
    donnees = {}
    for l in L[deb + 1:]:
        if re.match(r"\s*Source", l): break
        l = re.sub(r"^\s*\d{1,2}\s{2,}(?=\D)", "", l)      # chiffre parasite (numéro de page écrit à la verticale) devant « Sénégal »
        r = _ligne(l)
        if not r: continue
        lib, _, vals = r
        reg = _REG_CLE.get(_cle(lib)) or ("National" if _cle(lib) in ("senegal", "total") else None)
        if reg and len(vals) == len(colonnes) and all(v is not None for v in vals): donnees[reg] = vals
    regs = {r: v for r, v in donnees.items() if r != "National"}
    rows, ctrl = [], []
    for code, nom, motif in _COUV_PUBLIEE:
        i = next((k for k, c in enumerate(colonnes) if re.match(motif, c, re.I)), None)
        if i is None: continue
        vals = {r: v[i] for r, v in regs.items()}
        nat = donnees["National"][i] if "National" in donnees else None
        c = dict(source="MSAS", annee=annee, indicateur_code=code, nb_regions=len(regs), somme_regions=None, total_national=nat,
                 ecart_pct=None, page=page_trouvee)
        if len(regs) < 13: c["statut"] = f"rejeté : {len(regs)}/14 régions lues"
        elif any(not 0 <= x <= 200 for x in vals.values()): c["statut"] = "rejeté : valeur hors de la plage 0-200 %"
        else:
            sup = sum(x > 100 for x in vals.values())
            c["statut"] = "accepté : taux publiés (non additifs)" + (f" ; {sup} régions > 100 % (dénominateur sous-estimé)" if sup else "")
            for r, x in vals.items(): rows.append(mk("MSAS", code, nom, "Vaccination", r, x, annee))
            if nat is not None: rows.append(mk("MSAS", code, nom, "Vaccination", "National", nat, annee))
        ctrl.append(c)
    return (pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)), ctrl


# ============== 2ter. EXTENSION 2017-2023 : couverture vaccinale (tous les cas), personnel, indicateurs dérivés ==============
# --- Couverture vaccinale : 4 sources possibles selon l'année, essayées dans cet ordre ---------------------------------------
#  (1) tableau « Taux de couverture vaccinale par antigène » avec en-têtes lisibles (2018, 2019)  -> extraire_couverture_publiee
#  (2) tableau PEV à colonnes fixes dont l'en-tête est pivoté dans le PDF (2017, tableau 92)      -> extraire_couverture_fixe
#  (3) doses 0-11 mois (garçons + filles) / population cible PEV 0-11 mois (2020, 2021, 2022, 2023) -> extraire_couverture_doses
#  (4) ancien extracteur texte (extraire_msas) : secours, seulement pour les codes qui manquent encore
NOM_BCG = "Couverture vaccinale BCG, 0-11 mois (%)"
NOM_DTC3 = "Couverture vaccinale DTC-HepB-Hib 3, 0-11 mois (%)"
NOM_RR1 = "Couverture vaccinale rougeole-rubéole 1, 0-11 mois (%)"
NOM_COMPLET = "Couverture vaccinale complète, 0-11 mois (%)"
# 2017 : colonnes du tableau 92 (page 274), relevées sur l'image du PDF : BCG=1, HepB0 ≤24h=2, HepB0 >24h=3, HepB0=4, VPO-0=5, VPO-1=6, VPO-2=7, VPO-3=8,
# DTC-HepB-Hib-1=9, -2=10, -3=11, PCV-13-1/2/3=12/13/14, Rota-1=15, Rota-2=16, RR-1=17, RR-2=18, VAA=19, Vit A 12-23 mois=20.
COUV_FIXE = {2017: dict(regex=r"Principaux indicateurs du PEV", tableau="92", nb_col=20, colonnes=[
    ("msas_couv_bcg", NOM_BCG, 1), ("msas_couv_hepb24h", "Couverture vaccinale HepB0/24 h (%)", 2),
    ("msas_couv_penta1", "Couverture vaccinale Penta-1 (%)", 9), ("msas_couv_dtc3", NOM_DTC3, 11),
    ("msas_couv_rougeole", NOM_RR1, 17), ("msas_couv_rr2", "Couverture vaccinale RR-2 (%)", 18), ("msas_couv_vaa", "Couverture vaccinale VAA (%)", 19)])}

def extraire_couverture_fixe(pdf, annee, lignes=None):
    cfg = COUV_FIXE.get(annee)
    vide = (pd.DataFrame(columns=COLS), [])
    if not cfg: return vide
    lignes = lignes if lignes is not None else lire_tableaux_regionaux(texte_layout(pdf))
    cand = {}
    for num, titre, page, reg, milieu, vals in lignes:
        if milieu == "total" and num == cfg["tableau"] and re.search(cfg["regex"], titre, re.I) and len(vals) >= cfg["nb_col"]:
            cand.setdefault(reg, (page, vals))
    regs = {r: v for r, v in cand.items() if r != "National"}
    rows, ctrl = [], []
    for code, nom, col in cfg["colonnes"]:
        c = dict(source="MSAS", annee=annee, indicateur_code=code, nb_regions=len(regs), somme_regions=None,
                 total_national=cand["National"][1][col - 1] if "National" in cand else None, ecart_pct=None,
                 page=min((p for p, _ in regs.values()), default=None))
        vals = {r: v[1][col - 1] for r, v in regs.items() if v[1][col - 1] is not None}
        if len(vals) < 14: c["statut"] = f"rejeté : {len(vals)}/14 régions lues"
        elif any(not 0 <= x <= 200 for x in vals.values()): c["statut"] = "rejeté : valeur hors de la plage 0-200 %"
        else:
            sup = sum(x > 100 for x in vals.values())
            c["statut"] = "accepté : taux publiés (non additifs), colonnes fixes" + (f" ; {sup} régions > 100 % (dénominateur sous-estimé)" if sup else "")
            for r, x in vals.items(): rows.append(mk("MSAS", code, nom, "Vaccination", r, x, annee))
            if c["total_national"] is not None: rows.append(mk("MSAS", code, nom, "Vaccination", "National", c["total_national"], annee))
        ctrl.append(c)
    return (pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)), ctrl

def _lignes_apres_entete(pages, motif_entete, k):
    """{région: valeurs} lues sous chaque occurrence d'un en-tête de tableau (jusqu'à la ligne « Source »), pages concaténées :
    un tableau qui continue sur la page suivante (en-tête répété) est donc lu en entier. k = nombre minimal de valeurs par ligne."""
    toutes = [l for p in pages for l in p.splitlines()]
    res, i = {}, 0
    while i < len(toutes):
        if re.search(motif_entete, toutes[i]):
            j = i + 1
            while j < len(toutes) and not re.match(r"\s*Source", toutes[j]):
                r = _ligne(toutes[j])
                if r:
                    lib, _, vals = r
                    reg = _REG_CLE.get(_cle(lib)) or ("National" if _cle(lib) == "senegal" else None)
                    if reg and reg not in res and len([v for v in vals if v is not None]) >= k - 1: res[reg] = vals
                j += 1
            i = j
        else: i += 1
    return res

def _pev_cible(lignes):
    """Population cible PEV 0-11 mois par région (tableau 2 ou 3 « populations cibles en santé infanto-juvénile », 2e colonne, ligne « Total »).
    Cas 2019 : le nom « Tambacounda » est écrit en lettres espacées dans le PDF ; sa ligne « PT » est alors rangée sous « National ». Elle n'est
    récupérée que si une seule région manque, si une seule ligne « National » est nettement plus petite que la vraie (le total Sénégal), et si
    la somme des 14 régions retombe sur ce total à 0,5 %."""
    d, nat = {}, []
    for num, titre, page, reg, milieu, vals in lignes:
        if milieu == "total" and num in ("2", "3") and re.search(r"populations? cibles? en sant[ée] infanto", titre, re.I) and len(vals) >= 2 and vals[1]:
            if reg != "National": d.setdefault(reg, vals[1])
            else: nat.append(vals[1])
    manq = [r for r in REGIONS if r not in d]
    if len(manq) == 1 and len(nat) >= 2:
        total = max(nat); petits = [x for x in nat if x < 0.5 * total]
        if len(petits) == 1 and abs(sum(d.values()) + petits[0] - total) <= 0.005 * total: d[manq[0]] = petits[0]
    return d

# (code, libellé, en-tête repérant le tableau, nb de valeurs minimal par ligne, indices (0 = 1re colonne) des doses garçons et filles 0-11 mois)
ANNEES_DOSES_0_23 = {2018}      # annuaire 2018 : tableau des doses « 0 à 23 mois » (pas de ligne 0-11 mois)
DOSES_0_11 = [("msas_couv_bcg", NOM_BCG, r"^\s*(?:R[ée]gions\s+)?BCG\s{2,}\S", 8, (0, 1), (0, 1), None),
              ("msas_couv_dtc3", NOM_DTC3, r"PENTA 1\s+PENTA 2\s+PENTA 3", 12, (8, 9), (4, 5), 6),
              ("msas_couv_rougeole", NOM_RR1, r"Rota 1\s+Rota 2\s+Rougeole Rub[ée]ole", 18, (8, 9), (4, 5), 10),
              ("msas_couv_complete", NOM_COMPLET, r"Enfants Vaccin[ée]s \(NEV\)", 8, (4, 5), None, None)]

def _doses_ligne(vals, k, idx, idx_big, nb_big):
    """Doses garçons/filles 0-11 mois d'une ligne. Ligne complète : positions fixes. Ligne à k-1 valeurs (une cellule vide dans une colonne
    « 12-23 mois », les positions sont décalées) : on repère les grandes valeurs (0-11 mois, > 10 % du maximum de la ligne) ; la ligne n'est
    retenue que si leur nombre est celui attendu."""
    v = [x for x in vals if x is not None]
    if len(v) >= k and all(vals[i] is not None for i in idx): return vals[idx[0]], vals[idx[1]], False
    if len(v) == k - 1 and idx_big is not None and nb_big:
        grandes = [x for x in v if x > 0.1 * max(v)]
        if len(grandes) == nb_big: return grandes[idx_big[0]], grandes[idx_big[1]], True
    return None

def extraire_couverture_doses(pages, annee, lignes):
    """Couverture = (doses garçons + filles, 0-11 mois) / population cible PEV 0-11 mois. National = somme des doses / somme des cibles."""
    vide = (pd.DataFrame(columns=COLS), [])
    pev = _pev_cible(lignes)
    if len(pev) < 14: return vide
    rows, ctrl = [], []
    for code, nom, motif, k, idx, idx_big, nb_big in DOSES_0_11:
        d = _lignes_apres_entete(pages, motif, k)
        if not d: continue      # tableau absent de cet annuaire
        dose, repares = {}, 0
        for r in pev:
            x = _doses_ligne(d[r], k, idx, idx_big, nb_big) if r in d else None
            if x: dose[r] = x[0] + x[1]; repares += x[2]
        regs = list(dose)
        c = dict(source="MSAS", annee=annee, indicateur_code=code, nb_regions=len(regs), somme_regions=None, total_national=None, ecart_pct=None, page=None)
        if len(regs) < 14: c["statut"] = f"rejeté : {len(regs)}/14 régions lues"
        else:
            taux = {r: round(dose[r] / pev[r] * 100, 1) for r in regs}
            nat = round(sum(dose.values()) / sum(pev[r] for r in regs) * 100, 1)
            if any(not 0 <= x <= 200 for x in taux.values()): c["statut"] = "rejeté : valeur hors de la plage 0-200 %"
            else:
                sup = sum(x > 100 for x in taux.values()); c["total_national"] = nat
                c["statut"] = ("accepté : doses 0-11 mois / population cible PEV 0-11 mois" + (f" ; {sup} régions > 100 % (dénominateur sous-estimé)" if sup else "")
                               + (f" ; {repares} ligne(s) à cellule vide lue(s) par repérage des grandes valeurs" if repares else "")
                               + (" ; ATTENTION : doses 0-23 mois (l'annuaire de cette année ne ventile pas par 0-11 mois)" if annee in ANNEES_DOSES_0_23 else ""))
                for r, x in taux.items(): rows.append(mk("MSAS", code, nom, "Vaccination", r, x, annee))
                rows.append(mk("MSAS", code, nom, "Vaccination", "National", nat, annee))
        ctrl.append(c)
    return (pd.DataFrame(rows, columns=COLS) if rows else pd.DataFrame(columns=COLS)), ctrl

# --- Personnel de santé : synthèse nationale par catégorie (annuaires qui publient le tableau « Synthèse du personnel de santé ») ---
def extraire_personnel_synthese(pages, annee):
    vide = (pd.DataFrame(columns=COLS), [])
    toutes = [l for p in pages for l in p.splitlines()]
    deb = next((n for n, l in enumerate(toutes) if re.search(r"Synth[èe]se du personnel de sant[ée]", l) and not re.search(r"\.{4,}|\s{3,}\d+\s*$", l)), None)
    if deb is None: return vide
    rows, prec = [], None
    suite = None
    for l in toutes[deb + 1:deb + 40]:
        if re.match(r"\s*Source", l): break
        cel = [c.strip() for c in re.split(r"\s{2,}|\t+", l.strip()) if c.strip()]
        if not cel: continue
        nums = [_nombre(c) for c in cel]
        if all(n is None for n in nums):
            if suite is not None and re.match(r"[a-zéèêô]", cel[0]): suite[0] += " " + cel[0]; suite = None     # 2e ligne d'un libellé coupé
            else: prec = cel[0]
            continue
        if nums[0] is not None:      # libellé coupé sur deux lignes : le libellé est la ligne précédente
            if prec is None or len([n for n in nums if n is not None]) < 2: continue
            lib, valeurs = prec, [n for n in nums if n is not None]
            rows.append([lib, valeurs[-1]]); suite = rows[-1]; prec = None
        else:
            valeurs = [n for n in nums[1:] if n is not None]
            if valeurs and nums[0] is None: rows.append([cel[0], valeurs[-1]]); suite = None
    out = []
    for lib, tot in rows:
        if re.match(r"Cat[ée]gories|Statut|Effectifs par r[ée]gion", lib, re.I): continue
        slug = "total" if re.match(r"Effectifs par employeur", lib, re.I) else re.sub(r"_+", "_", re.sub(r"[^a-z]+", "_", _cle_slug(lib))).strip("_")
        nom = "Personnel de santé du MSAS : effectif total" if slug == "total" else f"Personnel de santé du MSAS : {lib} (effectif)"
        out.append(mk("MSAS", f"msas_personnel_{slug}", nom, "Ressources humaines", "National", tot, annee))
    if not out: return vide
    ctrl = [dict(source="MSAS", annee=annee, indicateur_code="msas_personnel_*", nb_regions=0, somme_regions=sum(r["valeur"] for r in out if not r["indicateur_code"].endswith("_total")),
                 total_national=next((r["valeur"] for r in out if r["indicateur_code"].endswith("_total")), None), ecart_pct=None, page=None,
                 statut="accepté : synthèse nationale par catégorie (somme des catégories contrôlée avec le total)")]
    tot, som = ctrl[0]["total_national"], ctrl[0]["somme_regions"]
    if tot and abs(som - tot) > 0.005 * tot + 1: ctrl[0]["statut"] = "rejeté : somme des catégories ≠ total"; return vide[0], ctrl
    if tot: ctrl[0]["ecart_pct"] = round(100 * (som - tot) / tot, 3)
    return pd.DataFrame(out, columns=COLS), ctrl

def _cle_slug(s):
    s = unicodedata.normalize("NFKD", str(s))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()

# --- Indicateurs DÉRIVÉS : pourcentages rapportés aux naissances attendues, taux de mortalité maternelle, incidence palustre ---
DERIVES = [  # (code, libellé, thème, code du numérateur, code du dénominateur, multiplicateur, décimales)
    ("msas_accouch_qualifie_pct", "Accouchements assistés par du personnel qualifié rapportés aux naissances attendues (%) [dérivé MSAS]", "Accès aux soins",
     "msas_accouch_qualifie", "msas_naissances_attendues", 100, 1),
    ("msas_accouch_structure_pct", "Accouchements en structure de santé rapportés aux naissances attendues (%) [dérivé MSAS]", "Accès aux soins",
     "msas_accouch_structure", "msas_naissances_attendues", 100, 1),
    ("msas_cpn_contact_pct", "Premier contact en CPN rapporté aux naissances attendues (%) [dérivé MSAS]", "Accès aux soins",
     "msas_cpn_premier_contact", "msas_naissances_attendues", 100, 1),
    ("msas_cpn4_normes_pct", "Femmes ayant effectué 4 CPN selon les normes, rapportées aux naissances attendues (%) [dérivé MSAS]", "Accès aux soins",
     "msas_cpn4_normes", "msas_naissances_attendues", 100, 1),
    ("msas_ratio_qualifie_structure", "Part des accouchements en structure assistés par personnel qualifié (%)", "Accès aux soins",
     "msas_accouch_qualifie", "msas_accouch_structure", 100, 2),
    ("msas_deces_mat_taux", "Décès maternels notifiés pour 100 000 naissances attendues (pour 100 000)", "Mortalité",
     "msas_deces_maternels", "msas_naissances_attendues", 100000, 1),
    ("msas_palu_incidence", "Cas confirmés de paludisme pour 1000 habitants (pour 1000)", "Maladies",
     "msas_palu_confirmes", "msas_population", 1000, 2)]

def indicateurs_derives(df):
    """Lignes dérivées calculées sur les lignes extraites d'UNE année (même annuaire pour numérateur et dénominateur)."""
    if not len(df): return pd.DataFrame(columns=COLS)
    out = []
    for code, nom, theme, num, den, mult, nd in DERIVES:
        n, d = df[df.indicateur_code == num], df[df.indicateur_code == den]
        if not len(n) or not len(d): continue
        dd = dict(zip(zip(d.region, d.annee), d.valeur))
        for r, a, v in zip(n.region, n.annee, n.valeur):
            if (r, a) in dd and dd[(r, a)]: out.append(mk("MSAS", code, nom, theme, r, round(v / dd[(r, a)] * mult, nd), int(a)))
    return pd.DataFrame(out, columns=COLS) if out else pd.DataFrame(columns=COLS)

CONTROLE_CSV = DOSSIER / "controle_extraction_msas.csv"

def etape_extraire():
    MANUEL.mkdir(exist_ok=True)
    frames, controles = [], []
    for an, pdf in pdfs_annuaires().items():
        if ANNEES and an not in ANNEES: continue
        a_des_series = any(an in sp["annees"] for _, _, _, specs in MSAS_SERIES for sp in specs)
        if not a_des_series:
            controles.append(dict(source="MSAS", annee=an, indicateur_code="-", nb_regions=0, somme_regions=None, total_national=None,
                                  ecart_pct=None, page=None, statut="aucun tableau régional comparable (format de l'annuaire différent)"))
            log.info("MSAS %s : aucun tableau régional comparable", an); continue
        pages = texte_layout(pdf)
        lignes = lire_tableaux_regionaux(pages)
        gen, ctrl = extraire_msas_generique(pdf, an, lignes)
        # couverture vaccinale : 1) taux publiés lisibles  2) taux publiés à colonnes fixes  3) doses / population cible PEV
        pub, c_pub = extraire_couverture_publiee(pdf, an)
        fixe, c_fixe = extraire_couverture_fixe(pdf, an, lignes)
        doses, c_doses = extraire_couverture_doses(pages, an, lignes)
        deja = lambda *dfs: {c for d in dfs for c in d["indicateur_code"].unique()}
        fixe = fixe[~fixe["indicateur_code"].isin(deja(pub))]
        doses = doses[~doses["indicateur_code"].isin(deja(pub, fixe))]
        pers, c_pers = extraire_personnel_synthese(pages, an)
        ctrl = ctrl + c_pub + c_fixe + c_doses + c_pers
        lot = [x for x in (gen, pub, fixe, doses, pers) if len(x)]
        der = indicateurs_derives(pd.concat(lot, ignore_index=True)) if lot else pd.DataFrame(columns=COLS)
        if len(der): lot.append(der)
        # secours : l'ancien extracteur « texte » (conservé pour 2021) ne complète que les codes encore absents
        if pdf.with_suffix(".txt").exists() and not ANNEES_SANS_SECOURS:
            try:
                detail = extraire_msas(pdf.with_suffix(".txt"), an)
                detail = detail[~detail["indicateur_code"].isin(deja(*lot))] if lot else detail
                if len(detail): lot.append(detail); log.info("MSAS %s : %d lignes complétées par l'ancien extracteur (%s)", an, len(detail), ", ".join(sorted(deja(detail))))
            except Exception as e: log.warning("MSAS %s : ancien extracteur en échec (%s)", an, str(e)[:60])
        controles += ctrl
        log.info("MSAS %s : %d lignes (%s)", an, sum(len(x) for x in lot),
                 "; ".join(f"{c['indicateur_code']} {c['statut'].split(':')[0]}" for c in ctrl if not str(c["statut"]).startswith("accepté")) or "tout accepté")
        if an in VALIDEES: frames += lot
        elif lot:      # année non encore contrôlée à la main : rien n'entre dans le tableau de bord avant validation
            A_VALIDER.mkdir(parents=True, exist_ok=True)
            for (code, a2), g in pd.concat(lot, ignore_index=True).groupby(["indicateur_code", "annee"]):
                g.to_csv(A_VALIDER / f"{code}_{a2}.csv", index=False, encoding="utf-8")
            log.warning("MSAS %s : lignes extraites mises à part dans %s (non chargées). Comparez-les au PDF (colonne « page » de "
                        "controle_extraction_msas.csv), puis ajoutez %s à VALIDEES et relancez l'extraction.", an, A_VALIDER.name, an)
    pr, fr = PDF_DIR / "PR152.txt", PDF_DIR / "FR390.txt"
    if pr.exists() and not ANNEES: frames.append(extraire_eds(pr, fr if fr.exists() else None))
    frames = [f for f in frames if len(f)]
    if not frames and not controles: log.warning("Rien à extraire dans %s : placez les PDF « annuaire-ss-ANNEE.pdf ».", PDF_DIR); return
    # Les CSV sont écrits par (indicateur, année) : une extraction n'efface JAMAIS les autres années ni les séries
    # qui n'ont pas été relues (l'ancienne version supprimait tout le dossier à chaque lancement).
    dossier_extraits = MANUEL / "extraits_pdf"; dossier_extraits.mkdir(parents=True, exist_ok=True)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)
    for (code, an), g in df.groupby(["indicateur_code", "annee"]):
        g.to_csv(dossier_extraits / f"{code}_{an}.csv", index=False, encoding="utf-8")
    if controles:
        nouveau = pd.DataFrame(controles)
        ancien_c = pd.read_csv(CONTROLE_CSV) if CONTROLE_CSV.exists() else pd.DataFrame(columns=nouveau.columns)
        garder = ancien_c[~ancien_c["annee"].isin(nouveau["annee"].unique())] if len(ancien_c) else ancien_c
        pd.concat([garder, nouveau], ignore_index=True).sort_values(["annee", "indicateur_code"]).to_csv(CONTROLE_CSV, index=False, encoding="utf-8")
    log.info("Extraction terminée : %d lignes, %d indicateurs, années %s", len(df), df.indicateur_code.nunique() if len(df) else 0,
             sorted(df.annee.unique()) if len(df) else [])

# ============================ 2 bis. PERFORMANCE PAR RAPPORT AUX CIBLES (rapports de performance MSAS) ============================
COLS_PERF = ["annee", "indicateur_code", "indicateur", "theme", "unite", "sens", "realisation_precedente", "realisation", "cible",
             "mesure", "source_document", "page_pdf", "remarque"]

def statut_performance(realisation, cible, sens):
    """atteint : cible atteinte ou dépassée ; proche : au moins SEUIL_PROCHE (90 %) de la cible ; en retard : en dessous.
    sens = « hausse » (plus c'est haut, mieux c'est : couverture) ou « baisse » (plus c'est bas, mieux c'est : incidence)."""
    if pd.isna(realisation) or pd.isna(cible) or cible == 0: return "cible non disponible"
    if sens == "baisse": ratio = float("inf") if realisation <= 0 else cible / realisation
    else: ratio = realisation / cible
    return "atteint" if ratio >= 1 else ("proche" if ratio >= SEUIL_PROCHE else "en retard")

def lire_performance():
    """Lit donnees_performance/*.csv (valeurs relevées dans les rapports de performance MSAS 2017-2021, avec la page du PDF),
    calcule les écarts et le statut, écrit performance_cibles.csv. Retourne un DataFrame (vide si aucun fichier)."""
    fichiers = sorted(PERF_DIR.glob("*.csv")) if PERF_DIR.exists() else []
    if not fichiers:
        log.info("Aucun CSV dans %s : la page « Performance par rapport aux cibles » ne sera pas alimentée.", PERF_DIR.name); return pd.DataFrame()
    df = pd.concat([pd.read_csv(f) for f in fichiers], ignore_index=True)
    manque = set(COLS_PERF) - set(df.columns)
    if manque: raise SystemExit(f"{PERF_DIR.name} : colonnes manquantes : {sorted(manque)}")
    for c in ("annee", "realisation_precedente", "realisation", "cible", "page_pdf"): df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["annee", "realisation"]).copy(); df["annee"] = df["annee"].astype(int)
    df["ecart_realisation"] = (df["realisation"] - df["realisation_precedente"]).round(2)
    df["ecart_cible"] = (df["realisation"] - df["cible"]).round(2)
    df["statut"] = [statut_performance(r, c, sens) for r, c, sens in zip(df["realisation"], df["cible"], df["sens"])]
    df["source"] = "MSAS"
    for c in ("indicateur", "theme", "unite", "sens", "mesure", "source_document", "remarque", "statut"): df[c] = df[c].fillna("").astype(str)
    df = df.drop_duplicates(["annee", "indicateur_code"], keep="last").sort_values(["indicateur_code", "annee"]).reset_index(drop=True)
    df.to_csv(PERF_CSV, index=False, encoding="utf-8")
    log.info("Performance MSAS : %d lignes, années %s ; statuts : %s", len(df), sorted(df.annee.unique()), df.statut.value_counts().to_dict())
    return df

# ============================ 3. COLLECTE API ============================
HORS_LIGNE = False   # --hors-ligne : relit les fichiers bruts du dernier dossier zone_brute/ (aucun appel aux API)

def sauver_brut(df, nom):
    if HORS_LIGNE: return
    d = ZONE_BRUTE / AUJOURDHUI; d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / f"{nom}.csv", index=False, encoding="utf-8")

def brut_local(nom):
    """Dernier fichier brut enregistré pour cette source (utilisé en mode --hors-ligne)."""
    fichiers = sorted(ZONE_BRUTE.glob(f"*/{nom}.csv"))
    if not fichiers: raise FileNotFoundError(f"aucun fichier brut {nom}.csv dans {ZONE_BRUTE}")
    return pd.read_csv(fichiers[-1])

def get_json(url, **p):
    """GET JSON avec 3 tentatives (la connexion peut être coupée ou lente : erreurs 10054 / timeout)."""
    for essai in range(3):
        try:
            r = requests.get(url, params=p, headers=HEADERS, timeout=60); r.raise_for_status(); return r.json()
        except requests.RequestException:
            if essai == 2: raise
            time.sleep(3 * (essai + 1))

ECHECS = []   # sources impossibles à télécharger ET absentes du cache zone_brute/

def avec_repli(nom, recuperer):
    """Télécharge une source. Si le réseau échoue, reprend le dernier fichier brut déjà enregistré (zone_brute/) avec un
    avertissement, au lieu de perdre l'indicateur. Renvoie (données, vient_du_cache)."""
    if HORS_LIGNE: return brut_local(nom), True
    try: return recuperer(), False
    except Exception as e:
        try: df = brut_local(nom)
        except FileNotFoundError: raise e
        log.warning("%s : échec réseau (%s) -> dernier fichier brut de zone_brute/ utilisé", nom, type(e).__name__)
        return df, True

def collecter():
    parts = []
    def base(source, code, nom, th, annee, val, lo=None, hi=None, sexe="Total"):
        return pd.DataFrame({"source": source, "indicateur_code": code, "indicateur": nom, "theme": th,
                             "annee": pd.to_numeric(annee, errors="coerce"), "valeur": pd.to_numeric(val, errors="coerce"),
                             "valeur_min": pd.to_numeric(lo, errors="coerce") if lo is not None else None,
                             "valeur_max": pd.to_numeric(hi, errors="coerce") if hi is not None else None,
                             "sexe": sexe, "region": "National"})
    for code, (nom, th) in OMS.items():
        try:
            df, cache = avec_repli(f"oms_{code}", lambda: pd.DataFrame(get_json(f"https://ghoapi.azureedge.net/api/{code}", **{"$filter": f"SpatialDim eq '{PAYS}'"})["value"]))
            if df.empty: raise ValueError("aucune donnée Sénégal")
            if not cache: sauver_brut(df, f"oms_{code}")
            # Certains indicateurs OMS (ex. mortalité < 5 ans) existent par quintile de richesse : seule la ligne
            # « total » est conservée, sinon les quintiles étaient pris pour des doublons et une valeur au hasard était gardée.
            for dim in ("Dim2", "Dim3"):
                if dim in df and df[dim].nunique() > 1:
                    tot = df[dim].astype(str).str.endswith("_TOTL") | df[dim].astype(str).str.endswith("_BTSX")
                    if tot.any(): df = df[tot | df[dim].isna()]
            sexe = df["Dim1"].map({"SEX_BTSX": "Total", "SEX_MLE": "Homme", "SEX_FMLE": "Femme"}).fillna("Total") if "Dim1" in df else "Total"
            parts.append(base("OMS", code, nom, th, df["TimeDim"], df["NumericValue"], df.get("Low"), df.get("High"), sexe))
            log.info("OMS %s : %d lignes", code, len(df))
        except Exception as e: ECHECS.append(f"OMS {code}"); log.warning("OMS %s ignoré : %s", code, e)
    for code, (nom, th) in BANQUE_MONDIALE.items():
        try:
            def telecharger_bm():
                j = get_json(f"https://api.worldbank.org/v2/country/{PAYS}/indicator/{code}", format="json", per_page=200)
                return pd.DataFrame(j[1])[["date", "value"]] if len(j) > 1 and j[1] else pd.DataFrame()
            df, cache = avec_repli(f"bm_{code}", telecharger_bm)
            if df.empty: raise ValueError("aucune donnée Sénégal")
            if not cache: sauver_brut(df, f"bm_{code}")
            parts.append(base("Banque mondiale", "wb_" + code, nom, th, df["date"], df["value"]))
            log.info("Banque mondiale %s : %d lignes", code, len(df))
        except Exception as e: ECHECS.append(f"Banque mondiale {code}"); log.warning("Banque mondiale %s ignoré : %s", code, e)
    for slug, (nom, th) in OWID.items():
        try:
            def telecharger_owid():
                for essai in range(3):
                    try:
                        r = requests.get(f"https://ourworldindata.org/grapher/{slug}.csv", params={"country": f"~{PAYS}", "csvType": "full"}, headers=HEADERS, timeout=60)
                        r.raise_for_status(); return pd.read_csv(io.StringIO(r.text))
                    except requests.RequestException:
                        if essai == 2: raise
                        time.sleep(3 * (essai + 1))
            df, cache = avec_repli(f"owid_{slug}", telecharger_owid)
            if "Code" in df: df = df[df["Code"] == PAYS]
            if df.empty: raise ValueError("aucune ligne Sénégal")
            if not cache: sauver_brut(df, f"owid_{slug}")
            col = [c for c in df.columns if c not in ("Entity", "Code", "Year", "Day") and not c.lower().startswith(("upper", "lower"))][0]
            parts.append(base("Our World in Data", slug, nom, th, df["Year"], df[col]))
            log.info("OWID %s : %d lignes", slug, len(df))
        except Exception as e: ECHECS.append(f"OWID {slug}"); log.warning("OWID %s ignoré : %s", slug, e)
    return parts

def lire_manuels():
    """Lit les CSV déposés à la main (donnees_manuelles/*.csv, prioritaires car vérifiés) puis les CSV extraits des PDF
    (donnees_manuelles/extraits_pdf/). Une ligne extraite n'est gardée que si la même ligne (indicateur, année, région, sexe)
    n'existe pas déjà dans les CSV manuels : une extraction partielle ne peut donc jamais remplacer une donnée complète."""
    MANUEL.mkdir(exist_ok=True)
    def lire(f):
        df = pd.read_csv(f)
        if {"source", "indicateur", "theme", "annee", "valeur"} - set(df.columns):
            log.warning("%s ignoré : colonnes manquantes", f.name); return None
        for c in COLS:
            if c not in df: df[c] = None
        df["indicateur_code"] = df["indicateur_code"].fillna(f.stem)
        df["sexe"] = df["sexe"].fillna("Total"); df["region"] = df["region"].fillna("National")
        return df[COLS]
    cle = lambda d: list(zip(d["indicateur_code"], d["annee"].astype(int), d["region"], d["sexe"]))
    manuels, connus = [], set()
    for f in sorted(MANUEL.glob("*.csv")):
        if f.name.upper().startswith("TEMPLATE"): continue      # gabarit vide : pas une donnée
        df = lire(f)
        if df is not None: manuels.append(df); connus |= set(cle(df.dropna(subset=["annee"])))
    extraits, nb_ajoutees = [], 0
    for f in sorted((MANUEL / "extraits_pdf").glob("*.csv")):
        df = lire(f)
        if df is None: continue
        df = df.dropna(subset=["annee"]); nouveau = [k not in connus for k in cle(df)]
        if any(nouveau): extraits.append(df[nouveau]); nb_ajoutees += sum(nouveau)
    log.info("Données PDF/manuelles : %d CSV manuels + %d lignes extraites des PDF absentes des CSV manuels", len(manuels), nb_ajoutees)
    return manuels + extraits

# ============================ 4. QUALITÉ ============================
THEME_PAR_PREFIXE = (("msas_vih_", "VIH"), ("msas_tb_", "Tuberculose"), ("msas_personnel_", "Ressources humaines"))

def construire(parts):
    parts = [p.dropna(axis=1, how="all").reindex(columns=COLS) for p in parts if len(p)]
    if not parts: raise SystemExit("Aucune donnée : lancez les étapes telecharger/extraire/collecter.")
    df = pd.concat(parts, ignore_index=True)[COLS]
    for pref, th in THEME_PAR_PREFIXE:      # même code = même thème, quelle que soit l'année ou le fichier d'origine (manuel ou extrait)
        df.loc[df["indicateur_code"].astype(str).str.startswith(pref), "theme"] = th
    for c in ("annee", "valeur", "valeur_min", "valeur_max"): df[c] = pd.to_numeric(df[c], errors="coerce")
    return df

def controle_qualite(df):
    motif = pd.Series("", index=df.index)
    motif[df["valeur"].isna()] = "valeur manquante"
    motif[(motif == "") & df["annee"].isna()] = "année manquante"
    motif[(motif == "") & ~df["annee"].between(1950, 2035)] = "année hors plage"
    motif[(motif == "") & (df["valeur"] < 0)] = "valeur négative"
    pct = df["indicateur"].str.contains(r"\(%\)", regex=True, na=False)
    motif[(motif == "") & pct & (df["source"] == "ANSD-EDS") & (df["valeur"] > 100)] = "pourcentage > 100"
    bad = motif != ""
    rejets, ok = df[bad].assign(motif_rejet=motif[bad]), df[~bad].copy()
    dup = ok.duplicated(["source", "indicateur_code", "annee", "sexe", "region"], keep="last")
    rejets = pd.concat([rejets, ok[dup].assign(motif_rejet="doublon")])
    ok = ok[~dup].copy(); ok["annee"] = ok["annee"].astype(int)
    return ok.sort_values(["theme", "indicateur", "annee"]).reset_index(drop=True), rejets

# ============================ 5. BIGQUERY ============================
ISO = {"National": ("SEN", "pays", None), "Urbain": ("SEN-URBAIN", "milieu", "SEN"), "Rural": ("SEN-RURAL", "milieu", "SEN"),
       "Dakar": ("SN-DK", "région", "SEN"), "Diourbel": ("SN-DB", "région", "SEN"), "Fatick": ("SN-FK", "région", "SEN"),
       "Kaffrine": ("SN-KA", "région", "SEN"), "Kaolack": ("SN-KL", "région", "SEN"), "Kédougou": ("SN-KE", "région", "SEN"),
       "Kolda": ("SN-KD", "région", "SEN"), "Louga": ("SN-LG", "région", "SEN"), "Matam": ("SN-MT", "région", "SEN"),
       "Saint-Louis": ("SN-SL", "région", "SEN"), "Sédhiou": ("SN-SE", "région", "SEN"), "Tambacounda": ("SN-TC", "région", "SEN"),
       "Thiès": ("SN-TH", "région", "SEN"), "Ziguinchor": ("SN-ZG", "région", "SEN")}
SOURCES = {"OMS": ("https://www.who.int/data/gho", "CC BY-NC-SA 3.0 IGO"), "Banque mondiale": ("https://data.worldbank.org", "CC BY 4.0"),
           "Our World in Data": ("https://ourworldindata.org", "CC BY 4.0"),
           "MSAS": ("https://informationsanitaire.sec.gouv.sn", "Publication officielle (citer la source)"),
           "ANSD-EDS": ("https://dhsprogram.com", "Publication officielle ANSD / DHS Program (citer la source)")}

# Sources nationales (MSAS, ANSD-EDS) = sources principales ; OMS / Banque mondiale / OWID = sources complémentaires de comparaison.
PRIORITE_SOURCE = {"MSAS": (1, "nationale"), "ANSD-EDS": (1, "nationale"), "OMS": (2, "internationale"),
                   "Banque mondiale": (3, "internationale"), "Our World in Data": (3, "internationale")}
# Un même « concept » mesuré par plusieurs sources (équivalence APPROXIMATIVE : enquête, données de routine ou estimation modélisée).
CONCEPTS = {"mortalite_moins_5_ans": ["eds_mort_infanto_juvenile", "MDG_0000000007", "wb_SH.DYN.MORT"],
            "mortalite_infantile": ["eds_mort_infantile", "MDG_0000000001", "wb_SP.DYN.IMRT.IN"],
            "mortalite_neonatale": ["eds_mort_neonatale", "wb_SH.DYN.NMRT"],
            "accouchement_assiste": ["eds_accouch_assiste", "wb_SH.STA.BRTC.ZS"],
            "vaccination_dtc3": ["msas_couv_dtc3", "eds_vac_dtc3", "wb_SH.IMM.IDPT"],
            "vaccination_rougeole": ["msas_couv_rougeole", "eds_vac_rougeole", "WHS8_110", "wb_SH.IMM.MEAS"],
            "vaccination_bcg": ["msas_couv_bcg", "eds_vac_bcg", "WHS4_100"]}

def _sq(s): return "'" + str(s).replace("'", "\\'") + "'"
def sql_mart(P):
    st, M = f"`{P}.{DS_STAGING}.indicateurs_propres`", f"{P}.{DS_MART}"
    geo = ",\n".join(f"STRUCT({_sq(n)} AS nom, {_sq(c)} AS code_iso, {_sq(l)} AS niveau, " + (_sq(p) if p else "CAST(NULL AS STRING)") + " AS pays_parent)" for n, (c, l, p) in ISO.items())
    src = ",\n".join(f"STRUCT({_sq(n)} AS nom, {_sq(u)} AS url, {_sq(l)} AS licence, {PRIORITE_SOURCE.get(n, (9, 'autre'))[0]} AS priorite, "
                     f"{_sq(PRIORITE_SOURCE.get(n, (9, 'autre'))[1])} AS type_source)" for n, (u, l) in SOURCES.items())
    return {
    "dim_temps": f"SELECT DISTINCT annee AS id_temps, annee, CAST(FLOOR(annee/10)*10 AS INT64) AS decennie FROM {st}",
    "dim_geographie": f"""WITH ref AS (SELECT * FROM UNNEST([{geo}]))
        SELECT code_iso AS id_geographie, code_iso, nom, niveau, pays_parent FROM ref WHERE nom IN (SELECT DISTINCT region FROM {st})""",
    "dim_indicateur": f"""SELECT indicateur_code AS id_indicateur, indicateur_code AS code, ANY_VALUE(indicateur) AS libelle,
        ANY_VALUE(COALESCE(REGEXP_EXTRACT(indicateur, r'\\(([^()]*)\\)\\s*$'), 'valeur')) AS unite, ANY_VALUE(theme) AS categorie
        FROM {st} GROUP BY indicateur_code""",
    "dim_source": f"""WITH ref AS (SELECT * FROM UNNEST([{src}])), maj AS (SELECT source AS nom, MAX(date_chargement) AS d FROM {st} GROUP BY source)
        SELECT LOWER(REGEXP_REPLACE(m.nom, r'[^A-Za-z0-9]+', '_')) AS id_source, m.nom, r.url, r.licence, DATE(m.d) AS date_derniere_maj, r.priorite, r.type_source
        FROM maj m LEFT JOIN ref r USING (nom)""",
    "fait_indicateur": f"""SELECT p.annee AS id_temps, g.id_geographie, p.indicateur_code AS id_indicateur, s.id_source, p.sexe,
        p.valeur, p.valeur_min, p.valeur_max, CAST(NULL AS FLOAT64) AS cible, p.date_chargement
        FROM {st} p JOIN `{M}.dim_geographie` g ON g.nom = p.region JOIN `{M}.dim_source` s ON s.nom = p.source"""}

def sql_vues(P):
    M = f"{P}.{DS_MART}"
    v = {"v_indicateurs": f"""SELECT t.annee, g.nom AS region, g.niveau, g.code_iso, i.libelle AS indicateur, i.code AS code_indicateur,
            i.unite, i.categorie AS theme, s.nom AS source, f.sexe, f.valeur, f.valeur_min, f.valeur_max, f.cible, f.date_chargement,
            s.priorite AS priorite_source, s.type_source
            FROM `{M}.fait_indicateur` f JOIN `{M}.dim_temps` t ON t.id_temps = f.id_temps
            JOIN `{M}.dim_geographie` g ON g.id_geographie = f.id_geographie JOIN `{M}.dim_indicateur` i ON i.id_indicateur = f.id_indicateur
            JOIN `{M}.dim_source` s ON s.id_source = f.id_source""",
         "v_regions": f"SELECT * FROM `{M}.v_indicateurs` WHERE niveau = 'région'",
         "v_kpi_derniere_valeur": f"""SELECT * EXCEPT(rn) FROM (SELECT theme, indicateur, source, annee, valeur,
            LAG(valeur) OVER (PARTITION BY code_indicateur, source ORDER BY annee) AS valeur_precedente,
            ROW_NUMBER() OVER (PARTITION BY code_indicateur, source ORDER BY annee DESC) AS rn
            FROM `{M}.v_indicateurs` WHERE niveau = 'pays' AND sexe = 'Total') WHERE rn = 1""",
         "v_qualite_donnees": f"""SELECT source, theme, indicateur, MIN(annee) AS premiere_annee, MAX(annee) AS derniere_annee,
            COUNT(DISTINCT annee) AS nb_annees, EXTRACT(YEAR FROM CURRENT_DATE()) - MAX(annee) AS retard_annees
            FROM `{M}.v_indicateurs` GROUP BY source, theme, indicateur"""}
    if CONTROLE_CSV.exists():
        v["v_qualite_extraction"] = f"""SELECT c.annee, c.indicateur_code, ANY_VALUE(i.libelle) AS indicateur, c.nb_regions, c.somme_regions,
            c.total_national, c.ecart_pct, c.statut, c.page
            FROM `{PROJECT_ID}.{DS_STAGING}.controle_extraction_msas` c
            LEFT JOIN `{M}.dim_indicateur` i ON i.id_indicateur = c.indicateur_code
            GROUP BY c.annee, c.indicateur_code, c.nb_regions, c.somme_regions, c.total_national, c.ecart_pct, c.statut, c.page"""
    v["v_msas_regions"] = f"SELECT * FROM `{M}.v_indicateurs` WHERE source = 'MSAS' AND niveau = 'région'"
    v["v_sources"] = f"SELECT nom AS source, type_source, priorite, url, licence, date_derniere_maj FROM `{M}.dim_source`"      # BF16 : source + date de mise à jour
    CN = f"`{PROJECT_ID}.{DS_STAGING}.concepts_indicateurs`"
    v["v_comparaison_sources"] = (f"SELECT v.*, c.concept FROM `{M}.v_indicateurs` v JOIN {CN} c ON c.code_indicateur = v.code_indicateur")
    v["v_indicateurs_prioritaires"] = (f"SELECT * EXCEPT(p) FROM (SELECT v.*, c.concept, MIN(v.priorite_source) OVER (PARTITION BY c.concept) AS p "
                                       f"FROM `{M}.v_indicateurs` v JOIN {CN} c ON c.code_indicateur = v.code_indicateur) WHERE priorite_source = p")
    if PERF_CSV.exists():
        v["v_performance_cibles"] = (f"SELECT annee, indicateur_code, indicateur, theme, unite, sens, realisation_precedente, realisation, cible, ecart_realisation, "
                                     f"ecart_cible, statut, mesure, source_document, page_pdf, remarque FROM `{PROJECT_ID}.{DS_STAGING}.performance_cibles`")
    for nom, ths in (("v_dashboard_demographie", ("Démographie",)), ("v_dashboard_mortalite", ("Mortalité",)),
                     ("v_dashboard_maladies", ("Maladies", "VIH", "Tuberculose")),      # VIH et tuberculose ont leurs propres thèmes MSAS
                     ("v_dashboard_vaccination", ("Vaccination",)), ("v_dashboard_acces_soins", ("Accès aux soins",)),
                     ("v_dashboard_ressources_humaines", ("Ressources humaines",))):
        v[nom] = f"SELECT * FROM `{M}.v_indicateurs` WHERE theme IN ({', '.join(_sq(t) for t in ths)})"
    return v

def charger_bigquery(df, ok, rejets, perf=None):
    import pydata_google_auth
    from google.cloud import bigquery
    log.info("Connexion Google : une fenêtre de navigateur va s'ouvrir, acceptez l'accès.")
    cl = bigquery.Client(project=PROJECT_ID, location=LOCATION,
                         credentials=pydata_google_auth.get_user_credentials(["https://www.googleapis.com/auth/bigquery"]))
    for ds in (DS_RAW, DS_STAGING, DS_MART):
        d = bigquery.Dataset(f"{PROJECT_ID}.{ds}"); d.location = LOCATION; cl.create_dataset(d, exists_ok=True)
    now = pd.Timestamp.now(tz="UTC")
    def charger(d, ds, table):
        t = f"{PROJECT_ID}.{ds}.{table}"
        cl.load_table_from_dataframe(d.assign(date_chargement=now), t, job_config=bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE")).result()
        log.info("%s : %d lignes", t, cl.get_table(t).num_rows)
    charger(df, DS_RAW, "indicateurs_brut"); charger(ok, DS_STAGING, "indicateurs_propres")
    charger(pd.DataFrame([(c, k) for k, codes in CONCEPTS.items() for c in codes], columns=["code_indicateur", "concept"]), DS_STAGING, "concepts_indicateurs")
    if perf is not None and len(perf): charger(perf, DS_STAGING, "performance_cibles")      # page « Performance par rapport aux cibles »
    if CONTROLE_CSV.exists():     # résultat des contrôles de somme (hypothèse H4) : page « Méthodologie et qualité »
        ctrl = pd.read_csv(CONTROLE_CSV).astype({"annee": "int64", "nb_regions": "int64", "indicateur_code": "string", "statut": "string", "source": "string"})
        ctrl["page"] = pd.to_numeric(ctrl["page"], errors="coerce")
        charger(ctrl, DS_STAGING, "controle_extraction_msas")
    charger(rejets if len(rejets) else pd.DataFrame({**{c: pd.Series(dtype="object") for c in COLS}, "motif_rejet": pd.Series(dtype="object")}).astype(
        {"annee": "float64", "valeur": "float64", "valeur_min": "float64", "valeur_max": "float64"}), DS_STAGING, "rejets_qualite")
    for nom, sql in sql_mart(PROJECT_ID).items():
        try: cl.query(f"CREATE OR REPLACE TABLE `{PROJECT_ID}.{DS_MART}.{nom}` AS {sql}").result()
        except Exception as e:
            log.warning("Table %s refusée (%s) : création d'une vue", nom, str(e)[:80])
            cl.query(f"CREATE OR REPLACE VIEW `{PROJECT_ID}.{DS_MART}.{nom}` AS {sql}").result()
        log.info("mart.%s créé", nom)
    n = cl.query(f"SELECT COUNT(*) n FROM `{PROJECT_ID}.{DS_MART}.fait_indicateur`").result().to_dataframe().n[0]
    if n != len(ok): log.warning("fait_indicateur : %d lignes pour %d lignes propres (région/source non reconnue ?)", n, len(ok))
    for nom, sql in sql_vues(PROJECT_ID).items():
        cl.query(f"CREATE OR REPLACE VIEW `{PROJECT_ID}.{DS_MART}.{nom}` AS {sql}").result(); log.info("vue %s créée", nom)
    log.info("TERMINÉ. Looker Studio : BigQuery > %s > %s > v_*", PROJECT_ID, DS_MART)

# ============================ PROGRAMME PRINCIPAL ============================
if __name__ == "__main__":
    args = sys.argv[1:]
    if "--hors-ligne" in args: HORS_LIGNE = True
    if "--sans-ssl" in args:
        VERIFIER_SSL = False
        import urllib3; urllib3.disable_warnings()
        log.warning("Vérification SSL désactivée pour le portail MSAS (certificat expiré).")
    PERIODE = PERIODE_ETUDE
    if "--periode" in args:
        a, b = args[args.index("--periode") + 1].split("-"); PERIODE = (int(a), int(b))
    if "--toutes-annees" in args: PERIODE = None
    if "--annees" in args: ANNEES.update(int(x) for x in args[args.index("--annees") + 1].split(","))
    etapes = (args[args.index("--etapes") + 1].split(",") if "--etapes" in args else ["telecharger", "extraire", "performance", "collecter", "charger"])
    if "--lister" in args: etape_telecharger(lister=True); sys.exit(0)
    if "telecharger" in etapes: etape_telecharger()
    if "extraire" in etapes: etape_extraire()
    PERF = lire_performance() if ("performance" in etapes or "charger" in etapes) else pd.DataFrame()
    if "collecter" in etapes or "charger" in etapes:
        if "collecter" in etapes:
            df = construire(collecter() + lire_manuels())
            if PERIODE:      # --periode 2016-2023 : seules les années de la période d'étude sont conservées
                avant = len(df); df = df[df["annee"].between(*PERIODE)]
                log.info("Période d'étude %d-%d : %d lignes conservées, %d hors période écartées", *PERIODE, len(df), avant - len(df))
            ok, rejets = controle_qualite(df)
            ok.to_csv(SORTIE_CSV, index=False, encoding="utf-8"); rejets.to_csv(REJETS_CSV, index=False, encoding="utf-8")
        else:     # étape « charger » seule : on recharge les CSV déjà produits (avant : seules les données manuelles étaient chargées)
            if not SORTIE_CSV.exists(): raise SystemExit("indicateurs_sante.csv absent : lancez d'abord l'étape collecter.")
            ok = pd.read_csv(SORTIE_CSV); rejets = pd.read_csv(REJETS_CSV) if REJETS_CSV.exists() else ok.iloc[0:0]; df = ok
        sup = ok[(ok.source == "MSAS") & ok.indicateur.str.contains(r"\(%\)", regex=True) & (ok.valeur > 100)]
        if len(sup): log.warning("%d couvertures MSAS > 100 %% (valeur publiée, dénominateur sous-estimé) : à signaler dans le tableau de bord", len(sup))
        log.info("CSV : %d lignes valides, %d rejetées (%s), %d indicateurs, sources : %s", len(ok), len(rejets),
                 REJETS_CSV.name, ok.indicateur_code.nunique(), ", ".join(sorted(ok.source.unique())))
        if "charger" in etapes and "--csv" not in args:
            if ECHECS and "--forcer" not in args:
                raise SystemExit("Chargement BigQuery annulé : sources manquantes (réseau) : " + ", ".join(ECHECS) +
                                 "\nRelancez (ou utilisez --hors-ligne). --forcer charge quand même, au risque de retirer ces indicateurs du tableau de bord.")
            charger_bigquery(df, ok, rejets, PERF)