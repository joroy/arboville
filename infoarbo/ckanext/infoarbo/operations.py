from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from filecmp import cmp
from fcntl import LOCK_EX, flock
import hashlib
import os
from pathlib import Path
import re
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

from . import mises_a_jour


HORODATAGE = re.compile(r"[0-9]{8}T[0-9]{15}Z")


@contextmanager
def verrouiller(dossier):
    dossier.mkdir(parents=True, exist_ok=True)
    descripteur = os.open(dossier, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flock(descripteur, LOCK_EX)
        yield
    finally:
        os.close(descripteur)


def lancer_just(*recette, **variables):
    commande = ["just"]
    for nom, valeur in variables.items():
        commande.extend(("--set", nom, str(valeur)))
    subprocess.run([*commande, *recette], check=True)


def environnement_outils(**variables):
    chemin = os.pathsep.join((os.environ.get("PATH", os.defpath), str(Path(sys.executable).parent)))
    return {**os.environ, "PATH": chemin, **variables}


def horodatage_utc():
    secondes, nanosecondes = divmod(time.time_ns(), 10**9)
    date = datetime.fromtimestamp(secondes, tz=timezone.utc)
    return f"{date:%Y%m%dT%H%M%S}{nanosecondes:09d}Z"


def empreinte_fichier(chemin):
    empreinte = hashlib.sha256()
    with chemin.open("rb") as fichier:
        for bloc in iter(lambda: fichier.read(1024 * 1024), b""):
            empreinte.update(bloc)
    return empreinte.hexdigest()


def synchroniser_sources(donnees, urls, fichier="", *, suivre=True):
    if not urls.is_file():
        print(f"Aucun fichier {urls} trouvé, rien à télécharger")
        return

    sources = {}
    for url in urls.read_text(encoding="utf-8").splitlines():
        url = url.strip()
        if url and not url.startswith("#"):
            nom = Path(urlsplit(url).path).name
            if not fichier or nom == fichier:
                sources[nom] = url
    if not sources:
        raise ValueError(f"Aucune source correspondante dans {urls} : {fichier}")

    with ExitStack() as travail:
        if suivre:
            travail.enter_context(verrouiller(donnees / mises_a_jour.DOSSIER))
        subprocess.run(["wget", "-nv", "-N", "-P", donnees, "-i", "-"],
                       input="\n".join(sources.values()) + "\n", encoding="utf-8", check=True)
        if suivre:
            mises_a_jour.enregistrer(donnees, {nom: empreinte_fichier(donnees / nom) for nom in sources})


def valider_capture(source, capture_utc, empreinte):
    chemin_sql = str(source).replace("'", "''")
    sql = (
        Path("schema.sql").read_text(encoding="utf-8")
        + f"\nSET VARIABLE archive = '{chemin_sql}';\n"
        + f"SET VARIABLE capture_utc = '{capture_utc}';\n"
        + f"SET VARIABLE checksum = '{empreinte}';\n"
        + Path("ingest.sql").read_text(encoding="utf-8")
    )
    subprocess.run(["duckdb", "-batch", "-bail"], input=sql, encoding="utf-8",
                   stdout=subprocess.DEVNULL, env=environnement_outils(), check=True)


def prendre_capture(donnees, urls, capture_utc, *, avant_archivage=None):
    if capture_utc and not HORODATAGE.fullmatch(capture_utc):
        raise ValueError(f"Horodatage UTC invalide : {capture_utc}")

    archives = donnees / "snapshots"
    with verrouiller(archives), ExitStack() as travail:
        existantes = list(archives.glob(f"arbres-publics-{capture_utc}-*.csv")) if capture_utc else []
        if len(existantes) > 1:
            raise ValueError(f"Plusieurs archives portent le même horodatage UTC : {capture_utc}")
        if existantes:
            source = existantes[0]
        else:
            temporaire = Path(travail.enter_context(TemporaryDirectory(prefix=".arbres-publics.", dir=archives)))
            synchroniser_sources(temporaire, urls, "arbres-publics.csv", suivre=False)
            source = temporaire / "arbres-publics.csv"
            capture_utc = capture_utc or horodatage_utc()

        empreinte = empreinte_fichier(source)
        archive = archives / f"arbres-publics-{capture_utc}-{empreinte}.csv"
        if existantes and source != archive:
            raise ValueError(f"Empreinte SHA-256 invalide : {source}")
        valider_capture(source, capture_utc, empreinte)
        if avant_archivage is not None:
            avant_archivage(capture_utc)
        if not existantes:
            archive.hardlink_to(source)
        return archive


def synchroniser_mensuel(donnees, urls, destination, capture_utc, *, reprendre=False):
    archives = donnees / "snapshots"
    suivi = donnees / ".sync-monthly"
    horodatage = suivi / "horodatage"

    def enregistrer_horodatage(valeur):
        with TemporaryDirectory(dir=suivi) as dossier:
            temporaire = Path(dossier) / horodatage.name
            temporaire.write_text(valeur + "\n", encoding="utf-8")
            temporaire.replace(horodatage)

    with verrouiller(suivi):
        if reprendre:
            if horodatage.is_file():
                capture_utc = horodatage.read_text(encoding="utf-8").strip()
            else:
                nom_archive = re.compile(rf"arbres-publics-({HORODATAGE.pattern})-[0-9a-f]{{64}}\.csv")
                capture_utc = max((match[1] for chemin in archives.glob("arbres-publics-*.csv")
                                   if (match := nom_archive.fullmatch(chemin.name))), default=None)
                if capture_utc is None:
                    raise ValueError("Aucune capture à reprendre. Lance d’abord just sync-monthly.")
        if capture_utc and not HORODATAGE.fullmatch(capture_utc):
            raise ValueError(f"Horodatage UTC invalide : {capture_utc}")

        enregistrer_horodatage(capture_utc)
        archive = prendre_capture(donnees, urls, capture_utc, avant_archivage=enregistrer_horodatage)
        print(archive, flush=True)

        with verrouiller(archives):
            for fichier in ("canopee-2019.zip", "liste-arrondissements.csv", "quartierreferencehabitation.geojson",
                            "adresses.csv", "batiments-municipaux.csv"):
                synchroniser_sources(donnees, urls, fichier)
            lancer_just("ingest", DATA_DIR=donnees)

            derniere_capture = max(archives.glob("arbres-publics-*.csv"))
            releve = donnees / "arbres-publics.csv"
            with verrouiller(donnees / mises_a_jour.DOSSIER):
                if not releve.is_file() or not cmp(derniere_capture, releve, shallow=False):
                    with TemporaryDirectory(prefix=".releve.", dir=donnees) as dossier:
                        temporaire = Path(dossier) / releve.name
                        copyfile(derniere_capture, temporaire)
                        temporaire.replace(releve)
                print(publier_catalogue(donnees, destination))
                mises_a_jour.enregistrer(donnees, {releve.name: derniere_capture.stem.rsplit("-", 1)[-1]})
        horodatage.unlink()


def publier_catalogue(donnees, destination):
    from .cartographie import produire_cartes
    from .terrain import INDEX_TERRAIN, produire_index

    with verrouiller(destination), TemporaryDirectory(prefix=".publication.", dir=destination) as dossier:
        temporaire = Path(dossier)
        base = temporaire / "infoarbo.duckdb"
        lancer_just("ingest", base, DATA_DIR=donnees)
        lancer_just("graphiques", base, temporaire)
        lancer_just("suivi", base, temporaire, DATA_DIR=donnees)
        for periode in ("mensuel", "annuel"):
            subprocess.run([sys.executable, "suivi.py", periode, temporaire],
                           env=environnement_outils(MPLBACKEND="Agg"), check=True)
        lancer_just("siglenom", DATA_DIR=donnees, RESULT_DIR=temporaire)
        subprocess.run(
            ["duckdb", "-batch", "-bail", "-f", "publication.sql"],
            env=environnement_outils(INFOARBO_STAT_CSV=str(donnees / "arbres-publics.csv"),
                                      INFOARBO_PUBLICATION_DEST=str(temporaire)),
            check=True,
        )
        subprocess.run(["duckdb", "-readonly", "-batch", "-bail", "-f", "analyses.sql", base],
                       env=environnement_outils(INFOARBO_ANALYSES_DEST=str(temporaire)), check=True)
        produire_cartes(donnees, temporaire)
        arbres_terrain = temporaire / ".arbres-terrain.csv"
        produire_index(arbres_terrain, donnees / "adresses.csv", temporaire / INDEX_TERRAIN)
        arbres_terrain.unlink()
        for fichier in temporaire.iterdir():
            if fichier.suffix in {".csv", ".json", ".png"}:
                fichier.replace(destination / fichier.name)
        subprocess.run([sys.executable, "siglenom.py", "installer", temporaire / "siglenom", destination / "siglenom"],
                       check=True)
        (temporaire / INDEX_TERRAIN).replace(destination / INDEX_TERRAIN)
    return destination
