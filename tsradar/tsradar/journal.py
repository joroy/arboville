from datetime import datetime, timedelta

from .arrondissements import ARRONDISSEMENTS, cle_arrondissement, nom_arrondissement, texte_sans_accents
from .base import expression_fts, heure_locale, heure_surveillee


COLONNES_JOURNAL = {
    "type": "Type",
    "date": "Date et heure",
    "evenement": "Événement",
    "numero": "Nº 311",
    "adresse": "Adresse",
    "code_postal": "Code postal",
    "arrondissement": "Arrondissement",
    "statut": "Statut 311",
}

TRIS_JOURNAL = {
    "type": "type",
    "date": "instant",
    "evenement": "titre COLLATE NOCASE",
    "numero": "NULLIF(numero, '') COLLATE NOCASE",
    "adresse": "NULLIF(adresse, '') COLLATE NOCASE",
    "code_postal": "NULLIF(code_postal, '') COLLATE NOCASE",
    "arrondissement": "NULLIF(arrondissement, '') COLLATE NOCASE",
    "statut": "NULLIF(statut, '') COLLATE NOCASE",
}

FILTRES_COLONNES = ("type", "du", "au", "evenement", "numero", "adresse", "code_postal", "arrondissement", "statut")


def options_colonnes(db):
    noms = {nom_arrondissement(ligne[0]) for ligne in db.execute(
        "SELECT DISTINCT arrondissement FROM requetes_311 WHERE arrondissement <> ''"
    )}
    statuts = [ligne[0] for ligne in db.execute("SELECT DISTINCT statut FROM requetes_311 WHERE statut <> '' ORDER BY statut")]
    return sorted(noms.union(ARRONDISSEMENTS), key=texte_sans_accents), statuts


def filtre_colonnes(db, filtres, bornes):
    db.create_function("sans_accents", 1, texte_sans_accents, deterministic=True)
    db.create_function("cle_arrondissement", 1, cle_arrondissement, deterministic=True)
    clauses = {
        "type": "e.type = :type",
        "du": "e.instant >= :du",
        "au": "e.instant < :au",
        "evenement": (
            "(instr(sans_accents(e.titre), :evenement) > 0 "
            "OR instr(sans_accents(coalesce(e.sujet, '')), :evenement) > 0 "
            "OR instr(sans_accents(coalesce(e.nature, '')), :evenement) > 0)"
        ),
        "numero": "instr(sans_accents(coalesce(e.numero, '')), :numero) > 0",
        "adresse": "instr(sans_accents(coalesce(e.adresse, '')), :adresse) > 0",
        "code_postal": "instr(replace(coalesce(e.code_postal, ''), ' ', ''), :code_postal) > 0",
        "arrondissement": "cle_arrondissement(coalesce(e.arrondissement, '')) = :arrondissement",
        "statut": "e.statut = :statut",
    }
    valeurs = {
        **filtres, "du": bornes[0], "au": bornes[1], "evenement": texte_sans_accents(filtres["evenement"]),
        "numero": texte_sans_accents(filtres["numero"]), "arrondissement": cle_arrondissement(filtres["arrondissement"]),
        "adresse": texte_sans_accents(filtres["adresse"]), "code_postal": "".join(filtres["code_postal"].upper().split()),
    }
    selection = [clauses[champ] for champ in FILTRES_COLONNES if filtres[champ]]
    return "".join(f" AND {clause}" for clause in selection), valeurs


def ordre_journal(tri, sens):
    direction = "ASC" if sens == "asc" else "DESC"
    if tri == "date":
        return f"instant {direction}, capture_id {direction}, requete_id {direction}"
    return f"{TRIS_JOURNAL[tri]} {direction} NULLS LAST, instant DESC, capture_id DESC, requete_id DESC"


def correspondances_311(db):
    db.create_function("heure_locale", 1, heure_locale, deterministic=True)
    db.create_function("heure_surveillee", 3, heure_surveillee, deterministic=True)
    db.execute("""
        CREATE TEMP TABLE correspondances_311 (
            requete_id INTEGER NOT NULL,
            regle_id INTEGER NOT NULL,
            expression TEXT NOT NULL,
            PRIMARY KEY (requete_id, regle_id)
        ) WITHOUT ROWID
    """)
    regles = db.execute("SELECT id, expression, debut, fin FROM regles WHERE active = 1").fetchall()
    for regle in regles:
        db.execute("""
            INSERT INTO correspondances_311 (requete_id, regle_id, expression)
            SELECT r.id, ?, ? FROM requetes_311_fts JOIN requetes_311 r ON r.id = requetes_311_fts.rowid
            WHERE requetes_311_fts MATCH ?
              AND heure_surveillee(heure_locale(r.creation_utc), ?, ?)
        """, (regle["id"], regle["expression"], expression_fts(regle["expression"]), regle["debut"], regle["fin"]))


def decaler_utc(instant, minutes):
    if instant is None:
        return None
    return (datetime.fromisoformat(instant) + timedelta(minutes=minutes)).isoformat(timespec="microseconds")


def distance_utc(premier, second):
    return abs((datetime.fromisoformat(premier) - datetime.fromisoformat(second)).total_seconds())


def rapprocher_occurrences(db, delta):
    db.create_function("decaler_utc", 2, decaler_utc, deterministic=True)
    db.create_function("distance_utc", 2, distance_utc, deterministic=True)
    db.execute("CREATE TEMP TABLE fusions (capture_id INTEGER PRIMARY KEY, requete_id INTEGER NOT NULL)")
    db.execute("CREATE INDEX temp.fusions_requete ON fusions (requete_id)")
    db.execute("""
        WITH periode AS (
            SELECT min(r.creation_utc) AS debut, max(r.creation_utc) AS fin
            FROM correspondances_311 m JOIN requetes_311 r ON r.id = m.requete_id
        ), radios AS (
            SELECT c.id, c.capture_utc FROM captures c, periode
            WHERE c.capture_utc BETWEEN decaler_utc(periode.debut, -:delta) AND decaler_utc(periode.fin, :delta)
              AND periode.debut IS NOT NULL
              AND EXISTS (SELECT 1 FROM notifications n WHERE n.capture_id = c.id AND n.regle_id IS NOT NULL)
        ), candidats AS MATERIALIZED (
            SELECT radios.id, (
                SELECT id FROM (
                    SELECT r.id, r.creation_utc, distance_utc(r.creation_utc, radios.capture_utc) AS distance
                    FROM requetes_311 r
                    WHERE r.creation_utc BETWEEN decaler_utc(radios.capture_utc, -:delta)
                                             AND decaler_utc(radios.capture_utc, :delta)
                      AND EXISTS (
                          SELECT 1 FROM notifications n
                          JOIN correspondances_311 m ON m.requete_id = r.id
                              AND m.regle_id = n.regle_id AND m.expression = n.expression
                          WHERE n.capture_id = radios.id
                      )
                    ORDER BY distance, r.creation_utc, r.id LIMIT 1
                )
            ) AS requete_id
            FROM radios
        )
        INSERT INTO fusions (capture_id, requete_id)
        SELECT id, requete_id FROM candidats WHERE requete_id IS NOT NULL
    """, {"delta": delta})


def regles_occurrence(db, capture_id, requete_id):
    return db.execute("""
        SELECT id AS notification_id, expression FROM notifications WHERE capture_id = :capture
        UNION ALL
        SELECT DISTINCT NULL, expression FROM correspondances_311 m
        WHERE requete_id = :requete AND NOT EXISTS (
            SELECT 1 FROM notifications n WHERE n.capture_id = :capture AND n.expression = m.expression
        )
        ORDER BY notification_id, expression
    """, {"capture": capture_id, "requete": requete_id}).fetchall()


def lire_requetes_311(db, *, filtres, bornes, tri, sens, limite, decalage):
    filtre, valeurs = filtre_colonnes(db, filtres, bornes)
    requetes = f"""
        FROM (
            SELECT '311' AS type, NULL AS capture_id, id AS requete_id, creation_utc AS instant,
                   COALESCE(NULLIF(sujet, ''), NULLIF(nature, ''), 'Requête 311') AS titre,
                   sujet, nature, numero, adresse, code_postal, arrondissement, statut, creation_utc
            FROM requetes_311
        ) e WHERE 1 {filtre}
    """
    total = db.execute(f"SELECT count(*) {requetes}", valeurs).fetchone()[0]
    lignes = db.execute(f"""
        SELECT e.* {requetes}
        ORDER BY {ordre_journal(tri, sens)}
        LIMIT :limite OFFSET :decalage
    """, dict(valeurs, limite=limite, decalage=decalage))
    return [(requete, ()) for requete in lignes], total


def lire_journal(db, *, delta, regle, filtres, bornes, tri, sens, limite, decalage):
    correspondances_311(db)
    rapprocher_occurrences(db, delta)
    evenements = """
        WITH evenements AS (
            SELECT CASE WHEN f.requete_id IS NULL THEN 'Radio' ELSE 'Fusion' END AS type,
                   c.id AS capture_id, f.requete_id, c.capture_utc AS instant, c.nom
            FROM captures c LEFT JOIN fusions f ON f.capture_id = c.id
            WHERE EXISTS (SELECT 1 FROM notifications n WHERE n.capture_id = c.id)
            UNION ALL
            SELECT '311', NULL, r.id, r.creation_utc, NULL
            FROM requetes_311 r
            WHERE EXISTS (SELECT 1 FROM correspondances_311 m WHERE m.requete_id = r.id)
              AND NOT EXISTS (SELECT 1 FROM fusions f WHERE f.requete_id = r.id)
        ), details AS (
            SELECT e.*, r.numero, r.nature, r.sujet, r.adresse, r.code_postal, r.arrondissement, r.statut, r.creation_utc,
                   COALESCE(e.nom, NULLIF(r.sujet, ''), NULLIF(r.nature, ''), 'Requête 311') AS titre
            FROM evenements e LEFT JOIN requetes_311 r ON r.id = e.requete_id
        )
    """
    filtre, valeurs = filtre_colonnes(db, filtres, bornes)
    selection = f"""
        FROM details e
        WHERE (:regle = ''
            OR EXISTS (SELECT 1 FROM notifications n WHERE n.capture_id = e.capture_id AND n.expression = :regle)
            OR EXISTS (SELECT 1 FROM correspondances_311 m WHERE m.requete_id = e.requete_id AND m.expression = :regle))
        {filtre}
    """
    valeurs["regle"] = regle
    total = db.execute(f"{evenements} SELECT count(*) {selection}", valeurs).fetchone()[0]
    occurrences = db.execute(f"""
        {evenements}
        SELECT e.* {selection}
        ORDER BY {ordre_journal(tri, sens)}
        LIMIT :limite OFFSET :decalage
    """, dict(valeurs, limite=limite, decalage=decalage)).fetchall()
    return [(evenement, regles_occurrence(db, evenement["capture_id"], evenement["requete_id"]))
            for evenement in occurrences], total


def lire_filtres_journal(db):
    return db.execute("""
        SELECT expression FROM regles WHERE active = 1
        UNION SELECT expression FROM notifications
        ORDER BY expression COLLATE NOCASE
    """).fetchall()