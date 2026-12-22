import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


DOSSIER = ".mises-a-jour"
JOURNAL = "sources.json"
TITRES = {
    "arbres-publics.csv": "Relevé arboricole",
    "adresses.csv": "Adresses ponctuelles",
    "liste-arrondissements.csv": "Liste des arrondissements",
    "quartierreferencehabitation.geojson": "Limites des quartiers",
    "canopee-2019.zip": "Canopée 2019",
    "batiments-municipaux.csv": "Bâtiments municipaux",
    "entraves-travaux-en-cours.csv": "Entraves et travaux en cours",
    "impacts-entraves-travaux-en-cours.csv": "Impacts des entraves et travaux",
    "camion_zones.geojson": "Zones de camionnage",
}


def lire(donnees):
    if donnees is not None:
        try:
            return json.loads((Path(donnees) / DOSSIER / JOURNAL).read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
    return {"sources": {}, "historique": []}


def compter(chemin):
    try:
        if chemin.suffix == ".csv":
            with chemin.open(encoding="utf-8-sig", newline="") as fichier:
                lignes = csv.reader(fichier, strict=True)
                next(lignes, None)
                return sum(bool(ligne) for ligne in lignes), "lignes de données"
        if chemin.suffix == ".geojson":
            contenu = json.loads(chemin.read_bytes())
            if isinstance(contenu, dict) and isinstance(contenu.get("features"), list):
                return len(contenu["features"]), "entités géographiques"
        if chemin.suffix == ".zip":
            with ZipFile(chemin) as archive:
                return sum(not membre.is_dir() for membre in archive.infolist()), "fichiers archivés"
    except (BadZipFile, UnicodeError, ValueError, csv.Error):
        pass
    return None, None


def enregistrer(donnees, empreintes):
    """Actualise le journal sous le verrou du dossier de suivi."""
    journal = lire(donnees)
    maintenant = datetime.now(timezone.utc).isoformat()
    for nom, empreinte in empreintes.items():
        precedente = journal["sources"].get(nom, {})
        if precedente.get("empreinte") == empreinte:
            precedente["verification"] = maintenant
            continue

        chemin = donnees / nom
        nombre, unite = compter(chemin)
        ancien_nombre = precedente.get("nombre")
        ecart = nombre - ancien_nombre if nombre is not None and ancien_nombre is not None else None
        version = {"nom": nom, "version": maintenant, "verification": maintenant, "empreinte": empreinte,
                   "octets": chemin.stat().st_size, "nombre": nombre, "unite": unite, "ecart": ecart,
                   "premiere": not precedente}
        journal["sources"][nom] = version
        journal["historique"].insert(0, version)

    journal["historique"] = journal["historique"][:30]
    dossier = donnees / DOSSIER
    with TemporaryDirectory(dir=dossier) as travail:
        temporaire = Path(travail) / JOURNAL
        temporaire.write_text(json.dumps(journal, ensure_ascii=False) + "\n", encoding="utf-8")
        temporaire.replace(dossier / JOURNAL)
