import csv
from functools import lru_cache
from pathlib import Path
import re
import sqlite3

from .catalogue import noms_arrondissements
from .terrain import cle_arrondissement, cle_rue_complete, coordonnees, resoudre_adresse_depart


def charger_cours(chemins, index):
    donnees, references = chemins.get("donnees"), chemins.get("references")
    if not donnees or not references:
        return ()
    immeubles = Path(donnees) / "batiments-municipaux.csv"
    sites = Path(references) / "cours-de-service.csv"
    arrondissements = Path(donnees) / "liste-arrondissements.csv"
    try:
        # Le CSV des bâtiments et l’index des adresses peuvent être remplacés séparément.
        fichiers = (immeubles, sites, arrondissements, index)
        statuts = (fichier.stat() if fichier is not None and fichier.is_file() else None for fichier in fichiers)
        revisions = tuple((statut.st_ino, statut.st_size, statut.st_mtime_ns) if statut else None for statut in statuts)
        if not all(revisions[:2]):
            return ()
        return lire_cours(immeubles, sites, arrondissements, index, revisions)
    except (OSError, UnicodeError, csv.Error, sqlite3.Error, KeyError):
        return ()


@lru_cache(maxsize=4)
def lire_cours(immeubles, sites, arrondissements, index, revisions):
    with sites.open(encoding="utf-8-sig", newline="") as fichier:
        reperes = {ligne["buildingid"]: ligne for ligne in csv.DictReader(fichier)}
    noms = noms_arrondissements(arrondissements)
    cours = {}
    with immeubles.open(encoding="utf-8-sig", newline="") as fichier:
        for ligne in csv.DictReader(fichier):
            identifiant = ligne["buildingid"]
            site = reperes.get(identifiant)
            if site is None or identifiant in cours:
                continue
            # Certains libellés comportent des espaces doubles ou un code de secteur entre parenthèses.
            adresse = " ".join(ligne["address"].partition(",")[0].split())
            adresse = re.sub(r"\s*\([A-Z]{3}\)|(?<=['’]) +", "", adresse)
            if not adresse:
                continue
            officielle = resoudre_adresse_depart(index, adresse)
            repere = (coordonnees(site["latitude"], site["longitude"])
                      if cle_rue_complete(adresse) == cle_rue_complete(site["adresse_repere"]) else None)
            code = site["arrondissement"]
            cours[identifiant] = {"id": identifiant, "nom": site["nom"], "arrondissement": noms.get(code, code),
                                 "adresse": officielle[0] if officielle else adresse,
                                 "position": officielle[1] if officielle else repere,
                                 "indicatif": not officielle and repere is not None}
    return tuple(sorted(cours.values(), key=lambda site: (cle_rue_complete(site["arrondissement"]),
                                                           cle_rue_complete(site["nom"]))))


def trouver_cour(cours, recherche):
    cle = cle_rue_complete(recherche)
    return next((site for site in cours if cle_rue_complete(site["nom"]) == cle), None)


def suggerer_cours(cours, recherche, arrondissement):
    cle = cle_rue_complete(recherche)
    if len(cle) < 3:
        return []
    prefixe = re.fullmatch(r"(?:cou|cour|cours)(?: de services?)?(?: (.+))?", cle)
    if prefixe:
        terme = prefixe[1] or ""
        sites = [site for site in cours if terme in cle_rue_complete(f"{site['nom']} {site['arrondissement']}")]
    else:
        sites = [site for site in cours if cle_rue_complete(site["nom"]).startswith(cle)]
    prefere = cle_arrondissement(arrondissement)
    sites.sort(key=lambda site: cle_arrondissement(site["arrondissement"]) != prefere)
    return [{"valeur": site["nom"], "libelle": f"{site['nom']} · {site['adresse']}"} for site in sites]
