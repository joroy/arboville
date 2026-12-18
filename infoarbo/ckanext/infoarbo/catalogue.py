import csv
from dataclasses import dataclass
import os
from pathlib import Path
import re


SECTIONS = {
    "analyses": "Graphiques et statistiques",
    "essences": "Répertoire des essences",
    "sources": "Données sources et captures",
    "suivi": "Suivi dans le temps",
}

MIMES = {
    "csv": "text/csv; charset=utf-8",
    "geojson": "application/geo+json",
    "json": "application/json",
    "pdf": "application/pdf",
    "png": "image/png",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "zip": "application/zip",
}
SUIVI = re.compile(r"suivi-(mensuel|annuel)-([A-Z]+)\.png")
SIGLENOM = re.compile(r"(SigleNom|siglenom|siglenom_with_count)-([A-Z]+)\.(xlsx|csv|pdf)")
CAPTURE = re.compile(r"arbres-publics-(\d{8}T\d{15}Z)-[0-9a-f]{64}\.csv")
TITRES_SIGLENOM = {
    ("SigleNom", "xlsx"): "Classeur SigleNom",
    ("siglenom", "csv"): "Sigles et noms des essences",
    ("siglenom_with_count", "csv"): "Essences et nombre d’arbres",
    ("SigleNom", "pdf"): "Répertoire imprimable des essences",
}
ANCIENS_NOMS_CDNNDG = {
    f"{prefixe}.{extension}": f"{prefixe}-CDNNDG.{extension}"
    for prefixe, extension in TITRES_SIGLENOM
}
TITRES_CDNNDG = {
    "siglenom": "Sigles et noms des essences de CDN–NDG",
    "siglenom_with_count": "Essences de CDN–NDG et nombre d’arbres",
}


@dataclass(frozen=True)
class Fichier:
    section: str
    dossier: str
    nom: str
    titre: str
    description: str = ""
    acronyme: str | None = None

    @property
    def format(self):
        return self.nom.rsplit(".", 1)[1]


FICHIERS = (
    Fichier("analyses", "resultats", "distribution-dhp.png", "Distribution du DHP par arrondissement",
            "Compare les diamètres, le DHP moyen, la part d’au moins 60 cm et la canopée de 2019."),
    Fichier("analyses", "resultats", "distribution-dhp.json", "Données de la distribution du DHP",
            "Nombre d’arbres pour chaque diamètre mesuré et chaque arrondissement."),
    Fichier("analyses", "resultats", "arbres-recenses-par-arrondissement.png",
            "Arbres recensés par arrondissement"),
    Fichier("analyses", "resultats", "statistiques-dhp.csv", "Statistiques de DHP par arrondissement",
            "Moyenne, médiane et part des DHP d’au moins 60 cm dans le relevé synchronisé."),
    Fichier("analyses", "resultats", "dhp-et-canopee-2019.csv", "DHP et canopée de 2019",
            "L’indice de canopée couvre les arbres publics et privés de l’arrondissement."),
    Fichier("analyses", "resultats", "couverture-canopee.csv", "Couverture du rapprochement avec la canopée"),
    Fichier("analyses", "resultats", "fiches-par-arrondissement.csv", "Nombre d’arbres par arrondissement"),
    Fichier("analyses", "resultats", "total-fiches.csv", "Nombre total d’arbres"),
    Fichier("analyses", "resultats", "diversite-par-arrondissement.csv", "Diversité des genres et des essences par arrondissement",
            "Richesse, diversité effective et part des trois catégories dominantes, calculées à partir des préfixes des sigles."),
    Fichier("analyses", "resultats", "composition-taxonomique.csv", "Composition par genre et par essence",
            "Fréquence et rang de chaque préfixe par arrondissement."),
    Fichier("analyses", "resultats", "cohortes-plantation.csv", "Cohortes de plantation par arrondissement",
            "Arbres plantés depuis 5, 10 et 20 ans et proportion de dates manquantes."),
    Fichier("analyses", "resultats", "arbres-par-rue.csv", "Arbres et grands diamètres par rue",
            "Comptes du relevé par rue et par arrondissement. Les grands arbres ont un DHP d’au moins 60 cm."),
    Fichier("analyses", "resultats", "canopee-par-quartier.csv", "Canopée de 2019 et grands arbres par quartier",
            "Couverture de canopée publique et privée et densité de grands arbres publics dans la capture."),
    Fichier("analyses", "resultats", "carte-arbres.json", "Données de la carte des arbres par rue"),
    Fichier("analyses", "resultats", "carte-canopee.json", "Données géographiques de la canopée par quartier"),
    Fichier("suivi", "resultats", "indicateurs-mensuels.csv", "Indicateurs mensuels"),
    Fichier("suivi", "resultats", "indicateurs-annuels.csv", "Indicateurs annuels"),
    Fichier("suivi", "resultats", "changements-mensuels.csv", "Journal mensuel des changements par secteur",
            "Compare les agrégats du relevé entre deux mois civils consécutifs."),
    Fichier("suivi", "resultats", "changements-essences-mensuels.csv", "Variations mensuelles par essence et secteur",
            "Variations du nombre d’arbres par préfixe d’essence dans les secteurs comparables."),
    Fichier("essences", "resultats", "essences.csv", "Essences par arrondissement"),
    Fichier("sources", "donnees", "arbres-publics.csv", "Relevé arboricole municipal"),
    Fichier("sources", "donnees", "liste-arrondissements.csv", "Référentiel municipal des arrondissements"),
    Fichier("sources", "donnees", "batiments-municipaux.csv", "Bâtiments municipaux",
            "Source de la Ville de Montréal sous licence CC BY 4.0."),
    Fichier("sources", "donnees", "canopee-2019.zip", "Géométries de la canopée de 2019"),
    Fichier("sources", "donnees", "quartierreferencehabitation.geojson", "Limites des quartiers de référence en habitation"),
    Fichier("sources", "references", "canopee-2019.csv", "Indices de canopée de 2019 par arrondissement"),
    Fichier("sources", "resultats", "champs.csv", "Schéma du relevé arboricole"),
)


def repertoire_essences(resultats):
    dossier = Path(resultats) / "siglenom"
    if dossier.is_dir() and not dossier.is_symlink():
        emplacement = "siglenom"
        try:
            noms = sorted(chemin.name for chemin in dossier.iterdir())
        except OSError:
            return []
    else:
        emplacement = "resultats"
        noms = ANCIENS_NOMS_CDNNDG.values()

    fichiers = []
    for nom in noms:
        match = SIGLENOM.fullmatch(nom)
        if not match:
            continue
        prefixe, acronyme, format_fichier = match.groups()
        titre = TITRES_SIGLENOM.get((prefixe, format_fichier))
        if titre is None:
            continue
        if acronyme == "CDNNDG":
            titre = TITRES_CDNNDG.get(prefixe, titre)
        else:
            titre = f"{titre} — {acronyme}"
        fichiers.append(Fichier("essences", emplacement, nom, titre, acronyme=acronyme))
    return fichiers


def catalogue(dossiers):
    """Retourne les fichiers publics présents, dans l’ordre des rubriques."""
    fichiers = list(FICHIERS)
    if resultats := dossiers.get("resultats"):
        fichiers.extend(repertoire_essences(resultats))
        for chemin in sorted(Path(resultats).glob("suivi-*.png")):
            if match := SUIVI.fullmatch(chemin.name):
                periode, acronyme = match.groups()
                fichiers.append(Fichier("suivi", "resultats", chemin.name, f"Suivi {periode} — {acronyme}",
                                        acronyme=acronyme))
    if donnees := dossiers.get("donnees"):
        for chemin in sorted((Path(donnees) / "snapshots").glob("arbres-publics-*.csv"), reverse=True):
            if match := CAPTURE.fullmatch(chemin.name):
                date = match[1]
                titre = f"Capture du {date[:4]}-{date[4:6]}-{date[6:8]} à {date[9:11]}:{date[11:13]}:{date[13:15]} UTC"
                fichiers.append(Fichier("sources", "captures", chemin.name, titre))

    ressources = {}
    for fichier in fichiers:
        emplacement, sous_dossier = {"captures": ("donnees", "snapshots"), "siglenom": ("resultats", "siglenom")}.get(
            fichier.dossier, (fichier.dossier, ""),
        )
        racine = dossiers.get(emplacement)
        if not racine:
            continue
        racine = Path(racine).resolve()
        parent = racine / sous_dossier
        chemin = parent / fichier.nom
        try:
            if (not parent.is_symlink() and not chemin.is_symlink()
                    and chemin.is_file() and os.access(chemin, os.R_OK)):
                ressources[fichier.nom] = (fichier, chemin)
        except OSError:
            continue
    return ressources


def noms_arrondissements(chemin):
    try:
        with chemin.open(encoding="utf-8-sig", newline="") as source:
            noms = {}
            for ligne in csv.DictReader(source):
                acronyme = (ligne.get("Acronyme") or "").strip().upper()
                nom = (ligne.get("Nom officiel") or "").strip()
                if acronyme and nom:
                    noms[acronyme] = nom
            return noms
    except (OSError, UnicodeError, csv.Error):
        return {}
