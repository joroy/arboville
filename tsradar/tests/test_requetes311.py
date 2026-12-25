from datetime import UTC, date, datetime
import re

import pytest

from tsradar import requetes311
from tsradar.base import connexion, enregistrer_capture, initialiser
from tsradar.web import creer_app


MAINTENANT = datetime(2026, 12, 22, 17, tzinfo=UTC)


@pytest.mark.parametrize(
    "jour,debut,fin",
    [
        (date(2026, 12, 22), date(2026, 11, 22), date(2026, 12, 23)),
        (date(2024, 3, 31), date(2024, 2, 29), date(2024, 4, 1)),
        (date(2026, 1, 31), date(2025, 12, 31), date(2026, 2, 1)),
    ],
)
def test_bornes_un_mois_civil(jour, debut, fin):
    assert requetes311.bornes_un_mois(jour) == (debut, fin)


def test_sync_csv_filtre_et_remplace_le_lot_seulement_sil_est_complet(tmp_path):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    fichier = tmp_path / "source.csv"
    fichier.write_text(
        'ID_UNIQUE,DDS_DATE_CREATION,ACTI_NOM,RUE,RUE_INTERSECTION1,RUE_INTERSECTION2,LIN_CODE_POSTAL\n'
        '1,2026-11-21T23:59:59,Trop tôt,,,,\n'
        '2,2026-11-22T00:00:00,"Voirie, secteur ouest",Rue de Verdun,Rue de Verdun,Rue Hickson,h4g1k4\n'
        ',2026-12-22T23:59:59,Requête sans numéro,,,,\n'
        '4,2026-12-23T00:00:00,Trop tard,,,,\n'
        '5,,Sans date,,,,\n',
        encoding="utf-8-sig",
    )
    for _ in range(2):
        assert requetes311.synchroniser_requetes(base, fichier=fichier, maintenant=MAINTENANT) == 2
    with connexion(base) as db:
        lignes = db.execute(
            "SELECT numero, creation_utc, sujet, adresse, code_postal FROM requetes_311 ORDER BY id"
        ).fetchall()
        assert [tuple(ligne) for ligne in lignes] == [
            ("2", "2026-11-22T05:00:00.000000+00:00", "Voirie, secteur ouest", "Rue de Verdun / Rue Hickson", "H4G 1K4"),
            ("", "2026-12-23T04:59:59.000000+00:00", "Requête sans numéro", "", ""),
        ]
    fichier.write_text("ID_UNIQUE,DDS_DATE_CREATION,ACTI_NOM\n6,2026-12-22T10:15:00\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Ligne 2"):
        requetes311.synchroniser_requetes(base, fichier=fichier, maintenant=MAINTENANT)
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM requetes_311").fetchone()[0] == 2
    fichier.write_text("ID_UNIQUE,DDS_DATE_CREATION\n6,2026-12-22T10:15:00\n", encoding="utf-8")
    assert requetes311.synchroniser_requetes(base, fichier=fichier, maintenant=MAINTENANT) == 1
    with connexion(base) as db:
        assert db.execute("SELECT numero FROM requetes_311").fetchone()[0] == "6"


def test_indexer_les_requetes_existantes_et_les_actualisations(tmp_path):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    with connexion(base) as db, db:
        db.execute(
            "INSERT INTO requetes_311 (id, numero, creation_utc, nature, sujet, arrondissement, statut)"
            " VALUES (1, '', '2026-12-22T14:00:00Z', '', 'Élagage', '', '')"
        )
        db.execute("DROP TABLE requetes_311_fts")
        db.execute("PRAGMA user_version = 0")
    for _ in range(2):
        initialiser(base)
    with connexion(base) as db, db:
        assert db.execute("SELECT rowid FROM requetes_311_fts WHERE requetes_311_fts MATCH 'elagage'").fetchone()[0] == 1
        db.execute("UPDATE requetes_311 SET sujet = 'Aqueduc' WHERE id = 1")
        assert db.execute("SELECT rowid FROM requetes_311_fts WHERE requetes_311_fts MATCH 'elagage'").fetchone() is None
        assert db.execute("SELECT rowid FROM requetes_311_fts WHERE requetes_311_fts MATCH 'aqueduc'").fetchone()[0] == 1
        db.execute("DELETE FROM requetes_311")
        assert db.execute("SELECT rowid FROM requetes_311_fts WHERE requetes_311_fts MATCH 'aqueduc'").fetchone() is None


def test_migration_adresse_311_preserve_le_lot_et_demande_une_actualisation(tmp_path):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    with connexion(base) as db, db:
        db.execute("ALTER TABLE requetes_311 DROP COLUMN adresse")
        db.execute("ALTER TABLE requetes_311 DROP COLUMN code_postal")
        db.execute("INSERT INTO requetes_311 VALUES (1, '1', '2026-12-22T14:00:00Z', '', 'Élagage', '', '')")
        db.execute("""
            INSERT INTO sources_sync (nom, version, debut, fin, synchronisee_utc)
            VALUES ('requetes311', 'version précédente', '2026-11-22', '2026-12-23', '2026-12-22T12:00:00Z')
        """)
    for _ in range(2):
        initialiser(base)
    with connexion(base) as db:
        assert tuple(db.execute("SELECT numero, adresse, code_postal FROM requetes_311").fetchone()) == ("1", "", "")
        assert requetes311.actualisation_311(db)["version"] is None


def test_mises_a_jour_affiche_le_lot_existant_apres_migration(tmp_path):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    client = creer_app(base).test_client()
    page = client.get("/mises-a-jour")
    assert page.status_code == 200
    assert "Aucune synchronisation enregistrée" in page.text
    assert "Aucune requête" in page.text
    assert "Aucune capture" in page.text

    with connexion(base) as db, db:
        db.execute("ALTER TABLE sources_sync DROP COLUMN verifiee_utc")
        db.execute("""
            INSERT INTO sources_sync (nom, version, debut, fin, synchronisee_utc)
            VALUES ('requetes311', '2026-12-22T11:30:00/100', '2026-11-22', '2026-12-23', '2026-12-22T17:00:00Z')
        """)
        db.execute("""
            INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)
            VALUES ('12', '2026-12-21T14:00:00Z', '', '', '', '')
        """)
        enregistrer_capture(
            db, source="Voirie", capture_utc="2026-12-22T15:00:00Z",
            sha256="synthetique", nom="radio.wav", type_audio="audio/wav", texte="Travaux", contenu=b"audio",
        )
    for _ in range(2):
        initialiser(base)

    page = client.get("/mises-a-jour")
    assert page.status_code == 200
    assert "2026-12-22 12:00:00 EST" in page.text
    assert "Version importée du portail" not in page.text
    assert "2026-12-21 09:00:00 EST" in page.text
    assert "2026-12-22 10:00:00 EST" in page.text
    assert page.text.count("1 en base") == 2


@pytest.mark.parametrize("version", ["a23456789babcdef0123456789abcdef01234567", ""])
def test_liens_du_pied_de_page_du_journal(tmp_path, monkeypatch, version):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    monkeypatch.setattr("tsradar.web.version_git", lambda: version)
    page = creer_app(base).test_client().get("/journal").text
    contenu, pied = page.split("<footer", 1)
    assert 'href="/mises-a-jour"' not in contenu
    assert pied.count('href="/mises-a-jour"') == 1
    assert 'aria-label="Mises à jour des données"' in pied
    destination = f"/commit/{version}" if version else "/tree/main/tsradar"
    assert f'href="https://github.com/joroy/arboville{destination}"' in pied
    if version:
        assert f"<code>{version[:8]}</code>" in pied


def test_sync_portail_filtre_avant_transfert_et_reutilise_la_version(tmp_path, monkeypatch):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    requetes = []
    version = "1"
    pages = [
        [{"_id": 12, "DDS_DATE_CREATION": "2026-11-22T00:00:00", "ID_UNIQUE": None}],
        [{"_id": 54, "DDS_DATE_CREATION": "2026-12-22T10:15:00", "ID_UNIQUE": "12"}],
        [],
    ]

    def lire_portail(action, *, parametres=None):
        if action.startswith("resource_show?"):
            return {"last_modified": version, "size": 100}
        assert action == "datastore_search_sql"
        requetes.append(parametres["sql"])
        return {"records": pages.pop(0)}

    monkeypatch.setattr(requetes311, "lire_portail", lire_portail)
    verification = MAINTENANT.replace(hour=18)
    for instant in (MAINTENANT, verification, MAINTENANT):
        assert requetes311.synchroniser_requetes(base, maintenant=instant) == 2
    assert len(requetes) == 3
    for sql, curseur in zip(requetes, (0, 12, 54), strict=True):
        assert f"WHERE _id > {curseur}" in sql
        assert '"DDS_DATE_CREATION" >= \'2026-11-22\'' in sql
        assert '"DDS_DATE_CREATION" < \'2026-12-23\'' in sql

    # Une publication modifiée pendant la collecte ne remplace pas le lot en cours.
    versions = iter(("2", "3"))
    monkeypatch.setattr(requetes311, "version_portail", lambda: next(versions))
    pages.append([])
    with pytest.raises(ValueError, match="publication du 311 a changé"):
        requetes311.synchroniser_requetes(base, maintenant=verification.replace(hour=19))
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM requetes_311").fetchone()[0] == 2
        etat = requetes311.actualisation_311(db)
        assert etat["synchronisee_utc"] == MAINTENANT.isoformat(timespec="microseconds")
        assert etat["verifiee_utc"] == verification.isoformat(timespec="microseconds")
    page = creer_app(base).test_client().get("/mises-a-jour")
    assert page.status_code == 200
    assert "2026-12-22 13:00:00 EST" in page.text
    assert "Dernier import le" in page.text and "2026-12-22 12:00:00 EST" in page.text


def test_sync_quotidienne_rattrape_les_jours_manques_et_conserve_un_mois(tmp_path, monkeypatch):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    requetes = []
    version = "1"
    lignes = [
        {requetes311.CHAMP_DATE: "2026-11-22T08:00:00", "ACTI_NOM": "Requête expirée"},
        {requetes311.CHAMP_DATE: "2026-11-25T00:00:00", "ACTI_NOM": "Borne de rétention"},
        {requetes311.CHAMP_DATE: "2026-12-20T23:59:59", "ACTI_NOM": "Requête hors reprise"},
        {requetes311.CHAMP_DATE: "2026-12-22T08:00:00", "ACTI_NOM": "Requête initiale"},
    ]

    def lignes_portail(debut, fin):
        requetes.append((debut, fin))
        return iter(lignes)

    monkeypatch.setattr(requetes311, "version_portail", lambda: version)
    monkeypatch.setattr(requetes311, "lignes_portail", lignes_portail)

    assert requetes311.synchroniser_requetes(base, quotidien=True, maintenant=MAINTENANT) == 4
    avant = MAINTENANT.replace(day=24)
    assert requetes311.synchroniser_requetes(base, quotidien=True, maintenant=avant) == 3
    assert requetes == [(date(2026, 11, 22), date(2026, 12, 23))]
    with connexion(base) as db:
        etat = requetes311.actualisation_311(db)
        assert etat["fin"] == "2026-12-23"
        assert etat["verifiee_utc"] == avant.isoformat(timespec="microseconds")

    version = "2"
    lignes = [
        {requetes311.CHAMP_DATE: "2026-12-21T00:00:00", "ACTI_NOM": "Publication tardive"},
        {requetes311.CHAMP_DATE: "2026-12-22T08:00:00", "ACTI_NOM": "Requête corrigée"},
        {requetes311.CHAMP_DATE: "2026-12-24T23:59:59", "ACTI_NOM": "Jour manqué"},
        {requetes311.CHAMP_DATE: "2026-12-25T08:00:00", "ACTI_NOM": "Nouvelle requête"},
    ]
    apres = MAINTENANT.replace(day=25)
    for _ in range(2):
        assert requetes311.synchroniser_requetes(base, quotidien=True, maintenant=apres) == 6
    assert requetes == [(date(2026, 11, 22), date(2026, 12, 23)), (date(2026, 12, 21), date(2026, 12, 26))]
    with connexion(base) as db:
        assert [ligne["sujet"] for ligne in db.execute("SELECT sujet FROM requetes_311 ORDER BY creation_utc")] == [
            "Borne de rétention", "Requête hors reprise", "Publication tardive",
            "Requête corrigée", "Jour manqué", "Nouvelle requête",
        ]
        etat = requetes311.actualisation_311(db)
        assert (etat["debut"], etat["fin"], etat["complet"]) == ("2026-11-25", "2026-12-26", 0)

    lignes.append({requetes311.CHAMP_DATE: "2026-12-19T10:00:00", "ACTI_NOM": "Correction ancienne"})
    requetes311.synchroniser_requetes(base, maintenant=apres)
    assert requetes[-1] == (date(2026, 11, 25), date(2026, 12, 26))
    with connexion(base) as db:
        assert requetes311.actualisation_311(db)["complet"] == 1
        assert db.execute("SELECT sujet FROM requetes_311 WHERE sujet = 'Correction ancienne'").fetchone() is not None


@pytest.mark.parametrize("delta,numero", [(0, None), (4, None), (5, "avant"), (15, "avant")])
def test_rapprochement_311_fenetre_inclusive_et_egalite(tmp_path, delta, numero):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    with connexion(base) as db, db:
        db.executemany(
            "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
            " VALUES (?, ?, '', '', '', '')",
            [("avant", "2026-07-01T12:55:00.000000+00:00"), ("apres", "2026-07-01T13:05:00.000000+00:00")],
        )
        resultat = requetes311.rapprocher_requete(db, "2026-07-01T09:00:00-04:00", delta)
    if numero is None:
        assert resultat is None
    else:
        assert resultat[0]["numero"] == numero
        assert resultat[1] == -300


def test_preference_311_change_le_rapprochement_par_navigateur(tmp_path):
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    with connexion(base) as db:
        enregistrer_capture(
            db, source="Voirie", capture_utc="2026-12-22T15:00:00.000000+00:00",
            sha256="synthetique", nom="radio.wav", type_audio="audio/wav", texte="Travaux", contenu=b"audio",
        )
    client = creer_app(base).test_client()
    fiche = client.get("/captures/1").get_data(as_text=True)
    assert "Les requêtes 311 seront disponibles après" in fiche

    fichier = tmp_path / "source.csv"
    fichier.write_text(
        "ID_UNIQUE,DDS_DATE_CREATION,ACTI_NOM\n12,2026-12-22T10:23:00,Réparation du trottoir\n"
        "13,2026-12-22T09:35:00,Autre intervention\n",
        encoding="utf-8",
    )
    requetes311.synchroniser_requetes(base, fichier=fichier, maintenant=MAINTENANT)
    fiche = client.get("/captures/1").get_data(as_text=True)
    assert "±15 min" in fiche and "Aucune requête créée" in fiche
    formulaire = client.get("/preferences").get_data(as_text=True)
    jeton = re.search(r'name="csrf_token" value="([^"]+)"', formulaire)[1]
    assert client.post("/preferences", data={"delta_311": "30"}).status_code == 400
    assert client.post("/preferences", data={"delta_311": "-1", "csrf_token": jeton}).status_code == 400
    resultat = client.post("/preferences", data={"delta_311": "30", "csrf_token": jeton}, follow_redirects=True)
    assert "Préférences enregistrées." in resultat.get_data(as_text=True)
    fiche = client.get("/captures/1").get_data(as_text=True)
    assert "±30 min" in fiche and "Réparation du trottoir" in fiche
    assert "23 min 0 s" in fiche and "après la capture" in fiche
    assert "Autre intervention" not in fiche
    assert "±15 min" in creer_app(base).test_client().get("/captures/1").get_data(as_text=True)