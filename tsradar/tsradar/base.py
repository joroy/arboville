from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import re
import sqlite3
import unicodedata
from zoneinfo import ZoneInfo


MONTREAL = ZoneInfo("America/Toronto")


@contextmanager
def connexion(chemin):
    db = sqlite3.connect(chemin)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        yield db
    finally:
        db.close()


def initialiser(chemin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with connexion(chemin) as db:
        db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


def termes(texte):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", texte))


def capture_existante(db, source, capture_utc, sha256):
    ligne = db.execute(
        "SELECT id FROM captures WHERE source = ? AND capture_utc = ? AND sha256 = ?",
        (source, capture_utc, sha256),
    ).fetchone()
    return ligne["id"] if ligne else None


def heure_surveillee(heure, debut, fin):
    if debut < fin:
        return debut <= heure < fin
    return heure >= debut or heure < fin


def heures_valides(debut, fin):
    return all(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", heure) for heure in (debut, fin))


def enregistrer_capture(db, *, source, capture_utc, sha256, nom, type_audio, texte, contenu, webhook=None):
    with db:
        db.execute(
            "INSERT INTO fichiers_audio VALUES (?, ?) ON CONFLICT (sha256) DO NOTHING",
            (sha256, contenu),
        )
        capture = db.execute(
            """
            INSERT INTO captures (source, capture_utc, sha256, nom, type_audio, texte)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (source, capture_utc, sha256) DO NOTHING
            RETURNING id
            """,
            (source, capture_utc, sha256, nom, type_audio, texte),
        ).fetchone()
        if capture is None:
            return capture_existante(db, source, capture_utc, sha256), False

        capture_id = capture["id"]
        heure = datetime.fromisoformat(capture_utc).astimezone(MONTREAL).strftime("%H:%M")
        for regle in db.execute("SELECT * FROM regles WHERE active = 1"):
            if not heure_surveillee(heure, regle["debut"], regle["fin"]):
                continue
            expression = '"' + " ".join(termes(regle["expression"])) + '"'
            db.execute(
                """
                INSERT INTO notifications (capture_id, regle_id)
                SELECT rowid, ? FROM captures_fts WHERE rowid = ? AND captures_fts MATCH ?
                """,
                (regle["id"], capture_id, expression),
            )
        if webhook is not None:
            db.execute(
                """
                INSERT INTO livraisons_webhook (notification_id, destination)
                SELECT id, ? FROM notifications WHERE capture_id = ?
                """,
                (webhook, capture_id),
            )
        return capture_id, True


def rechercher(db, texte, source, debut, fin, limite, decalage):
    conditions = []
    valeurs = []
    jointure = ""
    if texte:
        mots = termes(texte)
        if not mots:
            return []
        jointure = "JOIN captures_fts ON captures_fts.rowid = captures.id"
        conditions.append("captures_fts MATCH ?")
        valeurs.append(" AND ".join(f'"{mot}"' for mot in mots))
    for condition, valeur in (
        ("source = ?", source),
        ("capture_utc >= ?", debut),
        ("capture_utc < ?", fin),
    ):
        if valeur:
            conditions.append(condition)
            valeurs.append(valeur)
    filtre = "WHERE " + " AND ".join(conditions) if conditions else ""
    return db.execute(
        f"""
        SELECT id, source, capture_utc, nom, captures.texte FROM captures
        {jointure} {filtre}
        ORDER BY capture_utc DESC, id DESC
        LIMIT ? OFFSET ?
        """,
        (*valeurs, limite, decalage),
    ).fetchall()


def ajouter_regle(db, expression, debut, fin):
    expression = " ".join(unicodedata.normalize("NFC", expression).split())
    if not termes(expression):
        raise ValueError("Saisis un mot clé ou une expression.")
    if not heures_valides(debut, fin):
        raise ValueError("Saisis les deux heures au format HH:MM.")
    with db:
        db.execute(
            """
            INSERT INTO regles (expression, debut, fin) VALUES (?, ?, ?)
            ON CONFLICT (expression, debut, fin) DO NOTHING
            """,
            (expression, debut, fin),
        )