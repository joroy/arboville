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
        db.execute("PRAGMA foreign_keys = OFF")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not any(colonne["name"] == "expression" for colonne in db.execute("PRAGMA table_info(notifications)")):
                migrer_regles(db)
            colonnes_sync = {colonne["name"] for colonne in db.execute("PRAGMA table_info(sources_sync)")}
            if "complet" not in colonnes_sync:
                db.execute("ALTER TABLE sources_sync ADD COLUMN complet INTEGER NOT NULL DEFAULT 1 CHECK (complet IN (0, 1))")
            if "verifiee_utc" not in colonnes_sync:
                db.execute("ALTER TABLE sources_sync ADD COLUMN verifiee_utc TEXT")
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                db.execute("INSERT INTO requetes_311_fts (requetes_311_fts) VALUES ('rebuild')")
                db.execute("PRAGMA user_version = 1")
            colonnes_311 = {colonne["name"] for colonne in db.execute("PRAGMA table_info(requetes_311)")}
            manquantes = {"adresse", "code_postal"} - colonnes_311
            for colonne in sorted(manquantes):
                db.execute(f"ALTER TABLE requetes_311 ADD COLUMN {colonne} TEXT NOT NULL DEFAULT ''")
            if manquantes:
                db.execute("UPDATE sources_sync SET version = NULL WHERE nom = 'requetes311'")
        db.execute("PRAGMA foreign_keys = ON")


def migrer_regles(db):
    db.execute("""
        CREATE TABLE nouvelles_regles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            expression TEXT NOT NULL,
            debut TEXT NOT NULL,
            fin TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            UNIQUE (expression, debut, fin)
        )
    """)
    db.execute("INSERT INTO nouvelles_regles SELECT id, expression, debut, fin, active FROM regles")
    db.execute("""
        CREATE TABLE nouvelles_notifications (
            id INTEGER PRIMARY KEY,
            capture_id INTEGER NOT NULL REFERENCES captures (id),
            regle_id INTEGER REFERENCES regles (id) ON DELETE SET NULL,
            expression TEXT NOT NULL,
            UNIQUE (capture_id, regle_id)
        )
    """)
    db.execute("""
        INSERT INTO nouvelles_notifications (id, capture_id, regle_id, expression)
        SELECT notifications.id, capture_id, regle_id, regles.expression
        FROM notifications LEFT JOIN regles ON regles.id = regle_id
    """)
    db.execute("DROP TABLE notifications")
    db.execute("DROP TABLE regles")
    db.execute("ALTER TABLE nouvelles_regles RENAME TO regles")
    db.execute("ALTER TABLE nouvelles_notifications RENAME TO notifications")
    db.execute("CREATE INDEX notifications_regle ON notifications (regle_id)")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise sqlite3.IntegrityError("La migration des règles a échoué au contrôle des références.")


def termes(texte):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", texte))


def expression_fts(texte):
    return '"' + " ".join(termes(texte)) + '"'


def heure_locale(instant_utc):
    return datetime.fromisoformat(instant_utc).astimezone(MONTREAL).strftime("%H:%M")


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
        heure = heure_locale(capture_utc)
        for regle in db.execute("SELECT * FROM regles WHERE active = 1"):
            if not heure_surveillee(heure, regle["debut"], regle["fin"]):
                continue
            db.execute(
                """
                INSERT INTO notifications (capture_id, regle_id, expression)
                SELECT rowid, ?, ? FROM captures_fts WHERE rowid = ? AND captures_fts MATCH ?
                """,
                (regle["id"], regle["expression"], capture_id, expression_fts(regle["expression"])),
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


def valider_regle(expression, debut, fin):
    expression = " ".join(unicodedata.normalize("NFC", expression).split())
    if not termes(expression):
        raise ValueError("Saisis un mot clé ou une expression.")
    if not heures_valides(debut, fin):
        raise ValueError("Saisis les deux heures au format HH:MM.")
    return expression, debut, fin


def ajouter_regle(db, expression, debut, fin):
    champs = valider_regle(expression, debut, fin)
    with db:
        db.execute(
            """
            INSERT INTO regles (expression, debut, fin) VALUES (?, ?, ?)
            ON CONFLICT (expression, debut, fin) DO NOTHING
            """,
            champs,
        )


def modifier_regle(db, identifiant, expression, debut, fin):
    champs = valider_regle(expression, debut, fin)
    try:
        with db:
            resultat = db.execute(
                "UPDATE regles SET expression = ?, debut = ?, fin = ? WHERE id = ?",
                (*champs, identifiant),
            )
            return resultat.rowcount == 1
    except sqlite3.IntegrityError as erreur:
        if erreur.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        raise ValueError("Une règle utilise déjà cette expression et ces heures.") from erreur