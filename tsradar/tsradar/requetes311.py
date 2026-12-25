from calendar import monthrange
import csv
from datetime import UTC, date, datetime, time, timedelta
from http.client import HTTPException
import json
import re
from urllib.request import Request, urlopen

from .base import MONTREAL, connexion


PORTAIL = "https://donnees.montreal.ca/api/3/action"
RESSOURCE = "2cfa0e06-9be4-49a6-b7f1-ee9f2363a872"
CHAMP_DATE = "DDS_DATE_CREATION"
CHAMPS_RUE = ("RUE", "RUE_INTERSECTION1", "RUE_INTERSECTION2")
CHAMPS = (
    "ID_UNIQUE", CHAMP_DATE, "NATURE", "ACTI_NOM", "ARRONDISSEMENT_GEO", "ARRONDISSEMENT", "DERNIER_STATUT",
    *CHAMPS_RUE, "LIN_CODE_POSTAL",
)
TAILLE_PAGE = 20_000
JOURS_REPRIS = 2
DELTA_PAR_DEFAUT = 15
DELTA_MAX = 7 * 24 * 60


def bornes_un_mois(jour):
    annee, mois = divmod(jour.year * 12 + jour.month - 2, 12)
    mois += 1
    debut = date(annee, mois, min(jour.day, monthrange(annee, mois)[1]))
    return debut, jour + timedelta(days=1)


def lire_portail(action, *, parametres=None):
    # Le portail reçoit la requête de lecture SQL dans le corps JSON.
    requete = Request(
        f"{PORTAIL}/{action}",
        data=json.dumps(parametres).encode() if parametres is not None else None,
        headers={"Content-Type": "application/json"} if parametres is not None else {},
    )
    try:
        with urlopen(requete, timeout=60) as reponse:
            resultat = json.load(reponse)
    except (OSError, HTTPException, ValueError) as erreur:
        raise ValueError(f"Impossible de lire le portail 311 ({action}) : {erreur}") from erreur
    if not isinstance(resultat, dict) or not resultat.get("success") or "result" not in resultat:
        raise ValueError(f"Réponse inattendue du portail 311 ({action}).")
    return resultat["result"]


def version_portail():
    ressource = lire_portail(f"resource_show?id={RESSOURCE}")
    modifiee = ressource.get("last_modified")
    return f"{modifiee}/{ressource.get('size')}" if modifiee else None


def lignes_portail(debut, fin):
    colonnes = ", ".join(f'"{champ}"' for champ in CHAMPS)
    dernier_id = 0
    while True:
        sql = f"""
            SELECT _id, {colonnes} FROM "{RESSOURCE}"
            WHERE _id > {dernier_id}
              AND "{CHAMP_DATE}" >= '{debut.isoformat()}'
              AND "{CHAMP_DATE}" < '{fin.isoformat()}'
            ORDER BY _id
            LIMIT {TAILLE_PAGE}
        """
        lignes = lire_portail("datastore_search_sql", parametres={"sql": sql})["records"]
        if not lignes:
            return
        for ligne in lignes:
            identifiant = int(ligne["_id"])
            if identifiant <= dernier_id:
                raise ValueError("La pagination du portail 311 n’a pas avancé.")
            dernier_id = identifiant
            yield ligne


def lignes_csv(chemin):
    try:
        with chemin.open(encoding="utf-8-sig", newline="") as fichier:
            lecteur = csv.DictReader(fichier, strict=True)
            if CHAMP_DATE not in (lecteur.fieldnames or []):
                raise ValueError(f"Le CSV 311 doit contenir la colonne {CHAMP_DATE}.")
            for ligne in lecteur:
                if None in ligne or None in ligne.values():
                    raise ValueError(f"Ligne {lecteur.line_num} incomplète ou mal formée dans le CSV 311.")
                yield ligne
    except csv.Error as erreur:
        raise ValueError(f"CSV 311 illisible : {erreur}") from erreur


def normaliser_code_postal(valeur):
    code = "".join(valeur.upper().split())
    if not re.fullmatch(r"[A-Z][0-9][A-Z](?:[0-9][A-Z][0-9])?", code):
        return ""
    return f"{code[:3]} {code[3:]}" if len(code) == 6 else code


def lignes_retenues(lignes, debut, fin):
    for ligne in lignes:
        valeur = (ligne[CHAMP_DATE] or "").strip()
        if not valeur:
            continue
        try:
            creation = datetime.fromisoformat(valeur)
        except ValueError as erreur:
            raise ValueError(f"Date de création 311 invalide : {valeur}") from erreur
        if creation.tzinfo is None:
            creation = creation.replace(tzinfo=MONTREAL)
        if debut <= creation.astimezone(MONTREAL).date() < fin:
            rues = ((ligne.get(champ) or "").strip() for champ in CHAMPS_RUE)
            adresse = " / ".join(dict.fromkeys(rue for rue in rues if rue))
            yield (
                ligne.get("ID_UNIQUE") or "", creation.astimezone(UTC).isoformat(timespec="microseconds"),
                ligne.get("NATURE") or "", ligne.get("ACTI_NOM") or "",
                ligne.get("ARRONDISSEMENT_GEO") or ligne.get("ARRONDISSEMENT") or "",
                ligne.get("DERNIER_STATUT") or "",
                adresse, normaliser_code_postal(ligne.get("LIN_CODE_POSTAL") or ""),
            )


def actualisation_311(db):
    return db.execute("SELECT * FROM sources_sync WHERE nom = 'requetes311'").fetchone()


def nombre_requetes(db):
    return db.execute("SELECT count(*) FROM requetes_311").fetchone()[0]


def minuit_utc(jour):
    return datetime.combine(jour, time.min, MONTREAL).astimezone(UTC).isoformat(timespec="microseconds")


def verifier_lot_311(db, version, date_sync, debut=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        courant = actualisation_311(db)
        if not courant or courant["version"] != version or courant["synchronisee_utc"] > date_sync:
            return
        if debut is not None and courant["debut"] < debut.isoformat():
            db.execute("DELETE FROM requetes_311 WHERE creation_utc < ?", (minuit_utc(debut),))
            db.execute("UPDATE sources_sync SET debut = ? WHERE nom = 'requetes311'", (debut.isoformat(),))
        db.execute("""
            UPDATE sources_sync SET verifiee_utc = ?
            WHERE nom = 'requetes311' AND (verifiee_utc IS NULL OR verifiee_utc < ?)
        """, (date_sync, date_sync))


def synchroniser_requetes(base, *, fichier=None, quotidien=False, maintenant=None):
    instant = maintenant if maintenant is not None else datetime.now(UTC)
    date_sync = instant.astimezone(UTC).isoformat(timespec="microseconds")
    debut, fin = bornes_un_mois(instant.astimezone(MONTREAL).date())
    periode = (debut.isoformat(), fin.isoformat())
    version = version_portail() if fichier is None else None
    colonnes = "numero, creation_utc, nature, sujet, arrondissement, statut, adresse, code_postal"

    with connexion(base) as db:
        precedent = actualisation_311(db)
        if precedent and precedent["synchronisee_utc"] > date_sync:
            return nombre_requetes(db)
        if version and precedent and version == precedent["version"]:
            periode_complete = precedent["complet"] and periode == (precedent["debut"], precedent["fin"])
            if quotidien or periode_complete:
                verifier_lot_311(db, version, date_sync, debut if quotidien else None)
                return nombre_requetes(db)

        debut_collecte = debut
        if quotidien and fichier is None and precedent and precedent["version"]:
            derniere_fin = date.fromisoformat(precedent["fin"])
            # Relire les deux derniers jours couverts pour les publications tardives.
            debut_collecte = max(debut, derniere_fin - timedelta(days=JOURS_REPRIS))
        complet = debut_collecte == debut

        # La collecte alimente une table temporaire sans verrouiller la base des captures.
        db.execute(f"CREATE TEMP TABLE import_311 AS SELECT {colonnes} FROM requetes_311 WHERE 0")
        lignes = lignes_portail(debut_collecte, fin) if fichier is None else lignes_csv(fichier)
        with db:
            db.executemany("INSERT INTO import_311 VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes_retenues(lignes, debut_collecte, fin))
        if version and version != version_portail():
            raise ValueError("La publication du 311 a changé pendant la lecture. Relance la synchronisation.")

        with db:
            db.execute("BEGIN IMMEDIATE")
            precedent = actualisation_311(db)
            if precedent is None or precedent["synchronisee_utc"] <= date_sync:
                if complet:
                    db.execute("DELETE FROM requetes_311")
                else:
                    db.execute(
                        "DELETE FROM requetes_311 WHERE creation_utc < ? OR creation_utc >= ?",
                        (minuit_utc(debut), minuit_utc(debut_collecte)),
                    )
                db.execute(f"INSERT INTO requetes_311 ({colonnes}) SELECT {colonnes} FROM import_311 ORDER BY rowid")
                db.execute("""
                    INSERT INTO sources_sync (nom, version, debut, fin, synchronisee_utc, verifiee_utc, complet)
                    VALUES ('requetes311', ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(nom) DO UPDATE SET version = excluded.version, debut = excluded.debut,
                        fin = excluded.fin, synchronisee_utc = excluded.synchronisee_utc, complet = excluded.complet,
                        verifiee_utc = max(COALESCE(sources_sync.verifiee_utc, ''), excluded.verifiee_utc)
                """, (version, *periode, date_sync, date_sync, complet))
        return nombre_requetes(db)


def rapprocher_requete(db, capture_utc, delta_minutes):
    capture = datetime.fromisoformat(capture_utc).astimezone(UTC)
    delta = timedelta(minutes=delta_minutes)
    debut = (capture - delta).isoformat(timespec="microseconds")
    fin = (capture + delta).isoformat(timespec="microseconds")
    centre = capture.isoformat(timespec="microseconds")
    lignes = db.execute("""
        WITH avant AS (
            SELECT * FROM requetes_311 WHERE creation_utc BETWEEN ? AND ?
            ORDER BY creation_utc DESC, id DESC LIMIT 1
        ), apres AS (
            SELECT * FROM requetes_311 WHERE creation_utc > ? AND creation_utc <= ?
            ORDER BY creation_utc, id LIMIT 1
        )
        SELECT * FROM avant UNION ALL SELECT * FROM apres
    """, (debut, centre, centre, fin)).fetchall()
    if not lignes:
        return None
    candidats = [(ligne, (datetime.fromisoformat(ligne["creation_utc"]) - capture).total_seconds()) for ligne in lignes]
    return min(candidats, key=lambda candidat: (abs(candidat[1]), candidat[1]))