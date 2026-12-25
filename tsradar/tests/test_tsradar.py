from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import re
import sqlite3
import sys
from threading import Barrier
from types import SimpleNamespace
import wave
from xml.etree import ElementTree as XML

import pytest

from tsradar import captures
from tsradar.base import ajouter_regle, connexion, heure_surveillee, initialiser
from tsradar.cli import main
from tsradar.web import creer_app


@pytest.fixture
def jeu(tmp_path):
    base = tmp_path / "test.sqlite3"
    initialiser(base)
    audio = tmp_path / "appel.wav"
    with wave.open(str(audio), "wb") as fichier:
        fichier.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        fichier.writeframes(b"\0\0" * 800)
    texte = tmp_path / "appel.txt"
    texte.write_text("Branche cassée près du chêne.", encoding="utf-8")
    return base, audio, texte


def test_import_par_la_cli(jeu, capsys):
    base, audio, texte = jeu
    args = ["--base", str(base), "importer", str(audio), "--source", "Élagage"]
    options = ["--transcription", str(texte)]
    main(args + ["--date", "2026-07-01T08:00:00-04:00"] + options)
    assert "Capture 1 importée" in capsys.readouterr().out
    texte.unlink()
    main(args + ["--date", "2026-07-01T12:00:00Z"] + options)
    assert "Capture 1 déjà importée" in capsys.readouterr().out
    texte.write_text("Observation suivante", encoding="utf-8")
    main(args + ["--date", "2026-07-01T12:01:00Z"] + options)
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM fichiers_audio").fetchone()[0] == 1
        lignes = db.execute("SELECT capture_utc, texte, sha256 FROM captures ORDER BY id").fetchall()
        assert [ligne["texte"] for ligne in lignes] == ["Branche cassée près du chêne.", "Observation suivante"]
        assert lignes[0]["capture_utc"] == "2026-07-01T12:00:00.000000+00:00"
        assert lignes[0]["sha256"] == sha256(audio.read_bytes()).hexdigest()


def test_site_recharge_le_code_le_schema_et_les_gabarits(jeu, monkeypatch):
    base, _, _ = jeu

    def lancer(app, *, host, port, debug, use_reloader, extra_files):
        assert (host, port) == ("0.0.0.0", 5001)
        assert use_reloader and app.jinja_env.auto_reload and not debug
        assert [chemin.name for chemin in extra_files] == ["schema.sql"]

    monkeypatch.setattr("flask.Flask.run", lancer)
    main(["--base", str(base), "site", "--reseau-local"])


@pytest.mark.parametrize("route,titre", [("/preferences", "Préférences"), ("/a-propos", "À propos")])
def test_menu_preferences_et_a_propos(jeu, route, titre):
    base, _, _ = jeu
    page = creer_app(base).test_client().get(route)
    assert page.status_code == 200
    assert f"<h1>{titre}</h1>" in page.text
    menu = page.text.split('<details class="menu-entete">', 1)[1].split("</details>", 1)[0]
    assert 'href="/preferences"' in menu
    assert 'href="/a-propos"' in menu
    assert f'href="{route}" aria-current="page">{titre}</a>' in menu


@pytest.mark.parametrize("date", ["2026-07-01T08:00:00", "impossible"])
def test_horodatage_invalide(jeu, date):
    base, audio, texte = jeu
    with pytest.raises(ValueError):
        captures.importer_capture(base, audio, "Élagage", date, transcription=texte)


def test_transcription_locale(jeu, monkeypatch):
    base, audio, _ = jeu

    class Whisper:
        def __init__(self, modele, *, device, compute_type):
            assert (modele, device, compute_type) == ("base", "cpu", "int8")

        def transcribe(self, contenu, *, language, vad_filter):
            assert isinstance(contenu, BytesIO)
            assert contenu.read() == audio.read_bytes()
            assert language == "fr" and vad_filter
            return iter([SimpleNamespace(text=" Branche"), SimpleNamespace(text=" cassée. ")]), None

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Whisper))
    assert captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z") == (1, True)
    with connexion(base) as db:
        assert db.execute("SELECT texte FROM captures").fetchone()[0] == "Branche cassée."


def test_decodage_whisper_si_installe(jeu):
    decodeur = pytest.importorskip("faster_whisper.audio")
    _, audio, _ = jeu
    assert len(decodeur.decode_audio(BytesIO(audio.read_bytes()))) == 1600


@pytest.mark.parametrize(
    "heure,debut,fin,attendu",
    [
        ("07:59", "08:00", "17:00", False),
        ("08:00", "08:00", "17:00", True),
        ("17:00", "08:00", "17:00", False),
        ("22:00", "22:00", "06:00", True),
        ("02:00", "22:00", "06:00", True),
        ("06:00", "22:00", "06:00", False),
        ("12:00", "07:00", "07:00", True),
    ],
)
def test_plages_horaires(heure, debut, fin, attendu):
    assert heure_surveillee(heure, debut, fin) == attendu


def test_import_concurrent(jeu, monkeypatch):
    base, audio, _ = jeu
    attente = Barrier(2, timeout=5)

    def transcrire(*_):
        attente.wait()
        return "Branche cassée."

    monkeypatch.setattr(captures, "transcrire_audio", transcrire)
    with connexion(base) as db:
        ajouter_regle(db, "branche cassee", "08:00", "09:00")

    def importer():
        return captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z")

    with ThreadPoolExecutor(2) as pool:
        premiers = [pool.submit(importer) for _ in range(2)]
        assert sorted(resultat.result() for resultat in premiers) == [(1, False), (1, True)]
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM captures").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1


def test_echec_de_notification_annule_import(jeu):
    base, audio, texte = jeu
    with connexion(base) as db:
        ajouter_regle(db, "chêne", "00:00", "00:00")
        db.executescript("""
            CREATE TRIGGER interrompre_import BEFORE INSERT ON notifications BEGIN
                SELECT RAISE(ABORT, 'simulation');
            END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="simulation"):
        captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)
    with connexion(base) as db:
        for table in ("fichiers_audio", "captures", "captures_fts", "notifications"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert db.execute("SELECT rowid FROM captures_fts WHERE captures_fts MATCH 'chêne'").fetchall() == []


@pytest.mark.parametrize(
    "filtres,attendu",
    [
        ({"q": "CHENE cassee", "source": "Élagage", "du": "2026-06-30", "au": "2026-06-30"}, True),
        ({"q": "chêne", "du": "2026-07-01"}, False),
        ({"source": "Autre"}, False),
        ({"q": '""*:'}, False),
    ],
)
def test_recherche_web(jeu, filtres, attendu):
    base, audio, texte = jeu
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T03:00:00Z", transcription=texte)
    client = creer_app(base).test_client()
    reponse = client.get("/captures", query_string=filtres)
    assert reponse.status_code == 200
    assert ("Branche cassée" in reponse.get_data(as_text=True)) == attendu


def test_capture_et_lecture_audio(jeu):
    base, audio, texte = jeu
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)
    client = creer_app(base).test_client()
    assert client.get("/captures/1").status_code == 200
    assert client.get("/captures/2").status_code == 404
    reponse = client.get("/captures/1/audio", headers={"Range": "bytes=0-3"})
    assert reponse.status_code == 206
    assert reponse.mimetype == "audio/wav"
    assert reponse.data == b"RIFF"


def test_regles_et_notifications_web(jeu):
    base, audio, texte = jeu
    client = creer_app(base).test_client()
    formulaire = client.get("/regles").get_data(as_text=True)
    jeton = re.search(r'name="csrf_token" value="([^"]+)"', formulaire)[1]
    donnees = {"expression": "branche cassee", "debut": "08:00", "fin": "09:00"}
    assert client.post("/regles", data=donnees).status_code == 400
    donnees["csrf_token"] = jeton
    assert client.post("/regles", data=dict(donnees, debut="24:00")).status_code == 400
    assert client.post("/regles", data=donnees).status_code == 303
    assert client.post("/regles", data=donnees).status_code == 303
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T13:00:00Z", transcription=texte)
    assert client.post("/regles/1", data={"csrf_token": jeton, "active": "0"}).status_code == 303
    captures.importer_capture(base, audio, "Élagage", "2026-07-02T12:30:00Z", transcription=texte)
    assert client.post("/regles/1", data={"csrf_token": jeton, "active": "1"}).status_code == 303
    captures.importer_capture(base, audio, "Élagage", "2026-07-02T12:30:00Z", transcription=texte)
    journal = client.get("/journal").get_data(as_text=True)
    assert journal.count('id="notification-1">branche cassee<') == 1
    assert 'href="/captures/1"' in journal
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM regles").fetchone()[0] == 1


def test_journal_regroupe_et_pagine_les_communications(jeu, monkeypatch):
    base, audio, texte = jeu
    monkeypatch.setattr("tsradar.web.JOURNAL_PAR_PAGE", 1)
    with connexion(base) as db:
        ajouter_regle(db, "branche cassée", "00:00", "00:00")
        ajouter_regle(db, "chêne", "00:00", "00:00")

    captures.importer_capture(base, audio, "Parcs", "2026-07-01T13:00:00Z", transcription=texte)
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)
    texte.write_text("Aucun événement.", encoding="utf-8")
    captures.importer_capture(base, audio, "Voirie", "2026-07-01T14:00:00Z", transcription=texte)

    client = creer_app(base).test_client()
    redirection = client.get("/notifications?page=2")
    assert redirection.status_code == 308 and redirection.location == "/journal?page=2"
    journal = client.get("/journal").get_data(as_text=True)
    assert "<h1>Journal</h1>" in journal
    assert '<a href="/journal" aria-current="page">Journal</a>' in journal
    assert 'href="https://donnees.montreal.ca/">' in journal
    tableau = re.search(r"<tbody>(.*?)</tbody>", journal, re.S)[1]
    assert tableau.count("<tr>") == 1
    assert 'href="/captures/1"' in tableau
    assert '2026-07-01T13:00:00.000000+00:00' in tableau and 'colonne-source' not in journal
    assert 'id="notification-1">branche cassée<' in tableau
    assert 'id="notification-2">chêne<' in tableau
    assert 'href="/journal?page=2" data-journal-action="suivante">Page suivante</a>' in journal
    assert "Page 1 sur 2 · 2 événements" in journal

    suite = client.get("/journal?page=2").get_data(as_text=True)
    assert 'href="/captures/2"' in suite and 'href="/captures/1"' not in suite
    assert '2026-07-01T12:00:00.000000+00:00' in suite and "Page suivante" not in suite
    hors_limites = client.get("/journal?page=3")
    assert hors_limites.status_code == 302 and hors_limites.location == "/journal?page=2"
    assert client.get("/journal?page=0").status_code == 400


def test_journal_types_et_filtrage_par_regle(jeu):
    base, audio, texte = jeu
    with connexion(base) as db:
        ajouter_regle(db, "branche cassée", "08:00", "12:00")
        ajouter_regle(db, "aqueduc", "00:00", "00:00")
        ajouter_regle(db, "chantier", "00:00", "00:00")
        with db:
            db.execute("UPDATE regles SET active = 0 WHERE expression = 'chantier'")
            db.executemany(
                "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
                " VALUES (?, ?, ?, ?, 'CDN–NDG', 'Ouverte')",
                [
                    ("101", "2026-07-01T13:01:00.000000+00:00", "Aqueduc", "Fuite d’eau"),
                    ("102", "2026-07-01T13:10:00.000000+00:00", "Voirie", "BRANCHE CASSEE"),
                    ("103", "2026-07-01T16:00:00.000000+00:00", "Voirie", "Branche cassée hors plage"),
                    ("104", "2026-07-01T13:02:00.000000+00:00", "Voirie", "Chantier inactif"),
                ],
            )
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T13:00:00Z", transcription=texte)
    captures.importer_capture(base, audio, "Parcs", "2026-07-01T15:00:00Z", transcription=texte)
    client = creer_app(base).test_client()

    journal = client.get("/journal").get_data(as_text=True)
    lignes = re.findall(r"<td>(Radio|311|Fusion)</td>", journal)
    assert lignes == ["Radio", "311", "Fusion"]
    assert journal.count("<td>102</td>") == 1
    assert "<td>101</td>" in journal
    assert "<td>103</td>" not in journal and "<td>104</td>" not in journal

    filtre = client.get("/journal", query_string={"regle": "aqueduc"}).get_data(as_text=True)
    assert re.findall(r"<td>(Radio|311|Fusion)</td>", filtre) == ["311"]
    assert "Fuite d’eau" in filtre and "<td>102</td>" not in filtre

    sans_filtre = client.get("/journal", query_string={"toutes_311": "1", "regle": "aqueduc"}).get_data(as_text=True)
    assert 'role="switch" aria-checked="false"' in sans_filtre
    assert re.findall(r"<td>(Radio|311|Fusion)</td>", sans_filtre) == ["311"] * 4
    assert all(sans_filtre.count(f"<td>{numero}</td>") == 1 for numero in ("101", "102", "103", "104"))
    assert '<th scope="col">Règles</th>' not in sans_filtre
    retour = client.get("/journal").get_data(as_text=True)
    assert 'role="switch" aria-checked="true"' in retour
    assert re.findall(r"<td>(Radio|311|Fusion)</td>", retour) == lignes

    client.set_cookie("tsradar_delta_311", "5")
    journal = client.get("/journal").get_data(as_text=True)
    assert re.findall(r"<td>(Radio|311|Fusion)</td>", journal) == ["Radio", "311", "311", "Radio"]


def test_journal_affiche_et_pagine_toutes_les_requetes_sans_regle(jeu, monkeypatch):
    base, _, _ = jeu
    monkeypatch.setattr("tsradar.web.JOURNAL_PAR_PAGE", 1)
    with connexion(base) as db, db:
        db.executemany(
            "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
            " VALUES (?, ?, 'Voirie', ?, '', '')",
            [
                ("201", "2026-07-01T13:00:00.000000+00:00", "Signalement de la veille"),
                ("202", "2026-07-02T13:00:00.000000+00:00", "Dernier signalement"),
            ],
        )
    client = creer_app(base).test_client()
    premiere = client.get("/journal").get_data(as_text=True)
    assert 'role="switch" aria-checked="false"' in premiere
    assert 'name="toutes_311" value="0"' in premiere
    journal = client.get("/journal?toutes_311=0").get_data(as_text=True)
    assert 'role="switch" aria-checked="true"' in journal
    assert 'name="toutes_311" value="1"' in journal
    assert "Aucun événement à afficher." in journal

    assert "<td>202</td>" in premiere and "<td>201</td>" not in premiere
    assert '<td>311</td>' in premiere
    assert 'href="/journal?page=2&amp;toutes_311=1" data-journal-action="suivante">Page suivante</a>' in premiere
    suivante = client.get("/journal?page=2&toutes_311=1").get_data(as_text=True)
    assert "<td>201</td>" in suivante and "<td>202</td>" not in suivante
    assert 'href="/journal?page=1&amp;toutes_311=1" data-journal-action="precedente">Page précédente</a>' in suivante


@pytest.mark.parametrize("toutes_311", [False, True])
def test_journal_trie_les_colonnes_avant_la_pagination(jeu, monkeypatch, toutes_311):
    base, _, _ = jeu
    monkeypatch.setattr("tsradar.web.JOURNAL_PAR_PAGE", 1)
    with connexion(base) as db:
        ajouter_regle(db, "voirie", "00:00", "00:00")
        with db:
            db.executemany(
                "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
                " VALUES (?, ?, 'Voirie', ?, ?, ?)",
                [
                    ("301", "2026-07-01T13:00:00.000000+00:00", "Travaux de voirie", "Verdun", "En cours"),
                    ("302", "2026-07-02T13:00:00.000000+00:00", "Inspection de voirie", "CDN–NDG", "Terminée"),
                ],
            )
    client = creer_app(base).test_client()
    parametres = {"toutes_311": "1"} if toutes_311 else {"regle": "voirie"}
    for tri, sens, premier, second in [
        ("date", "asc", "301", "302"),
        ("evenement", "asc", "302", "301"),
        ("arrondissement", "desc", "301", "302"),
        ("statut", "desc", "302", "301"),
        ("numero", "desc", "302", "301"),
    ]:
        premiere = client.get("/journal", query_string=dict(parametres, tri=tri, sens=sens)).text
        assert f"<td>{premier}</td>" in premiere and f"<td>{second}</td>" not in premiere
        assert f'class="colonne-{tri}" scope="col" aria-sort="' in premiere
        assert "Date et heure" in premiere and "Statut 311" in premiere
        suivante = re.search(r'href="([^"]+)" data-journal-action="suivante"', premiere)[1].replace("&amp;", "&")
        assert f"tri={tri}" in suivante or tri == "date"
        assert "toutes_311=1" in suivante if toutes_311 else "regle=voirie" in suivante
        assert f"<td>{second}</td>" in client.get(suivante).text
    assert client.get("/journal?tri=inconnu").status_code == 400


@pytest.mark.parametrize("toutes_311", [False, True])
def test_journal_combine_les_filtres_de_colonnes(jeu, monkeypatch, toutes_311):
    base, _, _ = jeu
    monkeypatch.setattr("tsradar.web.JOURNAL_PAR_PAGE", 1)
    with connexion(base) as db:
        ajouter_regle(db, "voirie", "00:00", "00:00")
        with db:
            db.executemany(
                "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
                " VALUES (?, ?, 'Voirie', ?, ?, ?)",
                [
                    ("301", "2026-07-04T03:59:59.000000+00:00", "Élagage", "Verdun", "Terminée"),
                    ("302", "2026-07-03T04:00:00.000000+00:00", "ÉLAGAGE", "Verdun", "Terminée"),
                    ("303", "2026-07-04T04:00:00.000000+00:00", "Élagage", "Verdun", "Terminée"),
                    ("304", "2026-07-03T15:00:00.000000+00:00", "Élagage", "Lachine", "Terminée"),
                    ("305", "2026-07-03T15:00:00.000000+00:00", "Élagage", "Verdun", "Prise en charge"),
                    ("306", "2026-07-03T15:00:00.000000+00:00", "Déneigement", "Verdun", "Terminée"),
                    ("401", "2026-07-03T15:00:00.000000+00:00", "Élagage", "Verdun", "Terminée"),
                ],
            )
    client = creer_app(base).test_client()
    parametres = {
        "type": "311", "du": "2026-07-03", "au": "2026-07-03", "evenement": "elagage",
        "numero": "30", "arrondissement": "Verdun", "statut": "Terminée", "tri": "date", "sens": "asc",
    }
    parametres.update({"toutes_311": "1"} if toutes_311 else {"regle": "voirie"})
    page = client.get("/journal", query_string=parametres)
    assert page.status_code == 200
    assert "Page 1 sur 2 · 2 événements" in page.text and "<td>302</td>" in page.text
    suivante = re.search(r'href="([^"]+)" data-journal-action="suivante"', page.text)[1].replace("&amp;", "&")
    assert "arrondissement=Verdun" in suivante and "evenement=elagage" in suivante
    assert "<td>301</td>" in client.get(suivante).text
    vide = client.get("/journal", query_string=dict(parametres, evenement="sans correspondance")).text
    assert "Aucun événement à afficher." in vide
    entete = re.search(r"<thead>(.*?)</thead>", vide, re.S)[1]
    filtres = re.search(r'<tr class="filtres-colonnes-journal">(.*?)</tr>', entete, re.S)[1]
    assert filtres.count("<td>") == entete.count('scope="col"')
    champs = ["du", "au", "evenement", "numero", "adresse", "code_postal", "arrondissement", "statut"]
    assert re.findall(r'name="([^"]+)"', filtres) == (champs if toutes_311 else ["type", *champs])
    assert client.get("/journal?du=2026-07-04&au=2026-07-03").status_code == 400


def test_arrondissement_prefere_est_preselectionne_et_peut_etre_ecarte(jeu):
    base, _, _ = jeu
    with connexion(base) as db, db:
        db.executemany(
            "INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut)"
            " VALUES (?, '2026-07-03T14:00:00.000000+00:00', 'Voirie', '', ?, '')",
            [("101", "Côte-des-Neiges-Notre-Dame-de-Grâce"), ("202", "Verdun")],
        )
    app = creer_app(base)
    client = app.test_client()
    pref = client.get("/preferences").text
    jeton = re.search(r'name="csrf_token" value="([^"]+)"', pref)[1]
    nom = "Côte-des-Neiges–Notre-Dame-de-Grâce"
    donnees = {"delta_311": "15", "arrondissement": nom, "csrf_token": jeton}
    assert client.post("/preferences", data=dict(donnees, arrondissement="Inventé")).status_code == 400
    assert client.post("/preferences", data=donnees).status_code == 303
    assert f'value="{nom}" selected' in client.get("/preferences").text
    journal = client.get("/journal?toutes_311=1").text
    assert f'value="{nom}" selected' in journal
    assert "<td>101</td>" in journal and "<td>202</td>" not in journal
    assert "<td>202</td>" in client.get("/journal?toutes_311=1&arrondissement=").text
    assert "<td>202</td>" in app.test_client().get("/journal?toutes_311=1").text


@pytest.mark.parametrize("toutes_311", [False, True])
def test_journal_localisation_et_lien_google_maps(jeu, toutes_311):
    base, _, _ = jeu
    with connexion(base) as db:
        ajouter_regle(db, "voirie", "00:00", "00:00")
        with db:
            db.executemany("""
                INSERT INTO requetes_311 (numero, creation_utc, nature, sujet, arrondissement, statut, adresse, code_postal)
                VALUES (?, '2026-07-03T14:00:00.000000+00:00', 'Voirie', '', 'Verdun', '', ?, ?)
            """, [("101", "Rue de l’Église", "H4G 2N6"), ("202", "Rue Hickson", "")])
    client = creer_app(base).test_client()
    parametres = {"toutes_311": "1"} if toutes_311 else {"regle": "voirie"}
    page = client.get("/journal", query_string=parametres).text
    assert 'class="colonne-adresse"' in page and 'class="colonne-code_postal"' in page
    assert page.count("https://www.google.com/maps/search/") == 1
    assert 'href="https://www.google.com/maps/search/?api=1&amp;query=H4G+2N6%2C+Canada"' in page
    assert "Rue de l’Église" in page and "Rue Hickson" in page

    filtre = client.get("/journal", query_string=dict(
        parametres, adresse="eglise", code_postal="h4g2n6", tri="code_postal", sens="asc",
    )).text
    assert "<td>101</td>" in filtre and "<td>202</td>" not in filtre
    assert 'class="colonne-code_postal" scope="col" aria-sort="ascending"' in filtre


def test_modifier_et_supprimer_une_regle(jeu):
    base, audio, texte = jeu
    with connexion(base) as db:
        ajouter_regle(db, "branche cassée", "08:00", "09:00")
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)

    client = creer_app(base).test_client()
    liste = client.get("/regles").get_data(as_text=True)
    assert re.search(r'href="/regles/1"\s+aria-label="Modifier"', liste)
    assert re.search(r'href="/regles/1\?action=supprimer"\s+aria-label="Supprimer"', liste)
    assert 'aria-label="Désactiver"' in liste
    jeton = re.search(r'name="csrf_token" value="([^"]+)"', liste)[1]
    edition = client.get("/regles/1").get_data(as_text=True)
    assert 'name="expression" value="branche cassée"' in edition
    assert 'name="debut" value="08:00"' in edition
    assert 'name="fin" value="09:00"' in edition
    assert client.post("/regles/1", data={"active": "0", "csrf_token": jeton}).status_code == 303
    donnees = {"action": "modifier", "expression": "  chêne ", "debut": "09:00", "fin": "10:00"}
    assert client.post("/regles/1", data=donnees).status_code == 400
    for _ in range(2):
        reponse = client.post("/regles/1", data=dict(donnees, csrf_token=jeton))
        assert reponse.status_code == 303 and reponse.location == "/regles"
    liste = client.get("/regles").get_data(as_text=True)
    assert "Inactive" in liste
    assert 'aria-label="Activer"' in liste
    assert client.post("/regles/1", data={"active": "1", "csrf_token": jeton}).status_code == 303

    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:30:00Z", transcription=texte)
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T13:30:00Z", transcription=texte)
    confirmation = client.get("/regles/1?action=supprimer").get_data(as_text=True)
    assert "Confirmer la suppression" in confirmation
    assert client.get("/regles/1").status_code == 200
    assert client.post("/regles/1", data={"action": "supprimer"}).status_code == 400
    suppression = {"action": "supprimer", "csrf_token": jeton}
    assert client.post("/regles/1", data=suppression).status_code == 303
    assert client.get("/regles/1").status_code == 404
    assert "Aucune règle de surveillance." in client.get("/regles").get_data(as_text=True)
    assert 'role="switch" aria-checked="false"' in client.get("/journal").text
    historique = client.get("/journal?toutes_311=0").text
    assert '<td>Radio</td>' in historique and 'name="toutes_311" value="0"' in historique

    captures.importer_capture(base, audio, "Élagage", "2026-07-01T13:45:00Z", transcription=texte)
    with connexion(base) as db:
        lignes = db.execute("SELECT capture_id, expression, regle_id FROM notifications ORDER BY id").fetchall()
        assert [tuple(ligne) for ligne in lignes] == [(1, "branche cassée", None), (3, "chêne", None)]
        ajouter_regle(db, "chêne", "09:00", "10:00")
    assert client.post("/regles/1", data=suppression).status_code == 303
    assert client.get("/regles/2").status_code == 200
    journal = client.get("/journal").get_data(as_text=True)
    assert "branche cassée" in journal and "chêne" in journal
    flux = XML.fromstring(client.get("/notifications/rss").data)
    assert [item.findtext("title") for item in flux.findall("channel/item")] == ["chêne", "branche cassée"]


@pytest.mark.parametrize(
    "champs,message",
    [
        ({"expression": "..."}, "Saisis un mot clé ou une expression."),
        ({"debut": "24:00"}, "Saisis les deux heures au format HH:MM."),
        ({"expression": "  Parcs "}, "Une règle utilise déjà cette expression et ces heures."),
    ],
)
def test_modification_invalide_conserve_la_regle(jeu, champs, message):
    base, _, _ = jeu
    with connexion(base) as db:
        ajouter_regle(db, "Travaux", "08:00", "09:00")
        ajouter_regle(db, "Parcs", "08:00", "09:00")
    client = creer_app(base).test_client()
    formulaire = client.get("/regles/1").get_data(as_text=True)
    jeton = re.search(r'name="csrf_token" value="([^"]+)"', formulaire)[1]
    donnees = {
        "action": "modifier", "csrf_token": jeton, "expression": "Voirie", "debut": "08:00", "fin": "09:00",
    }
    reponse = client.post("/regles/1", data=donnees | champs)
    assert reponse.status_code == 400
    assert message in reponse.get_data(as_text=True)
    with connexion(base) as db:
        ligne = db.execute("SELECT expression, debut, fin, active FROM regles WHERE id = 1").fetchone()
        assert tuple(ligne) == ("Travaux", "08:00", "09:00", 1)


def test_migration_conserve_notifications_et_livraisons(jeu):
    base, audio, texte = jeu
    captures.importer_capture(base, audio, "Élagage", "2026-07-01T12:00:00Z", transcription=texte)
    with connexion(base) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.executescript("""
            DROP TABLE notifications;
            DROP TABLE regles;
            CREATE TABLE regles (
                id INTEGER PRIMARY KEY,
                expression TEXT NOT NULL,
                debut TEXT NOT NULL,
                fin TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                UNIQUE (expression, debut, fin)
            );
            CREATE TABLE notifications (
                id INTEGER PRIMARY KEY,
                capture_id INTEGER NOT NULL REFERENCES captures (id),
                regle_id INTEGER NOT NULL REFERENCES regles (id),
                UNIQUE (capture_id, regle_id)
            );
            INSERT INTO regles VALUES (5, 'branche cassée', '08:00', '09:00', 0);
            INSERT INTO notifications VALUES (7, 1, 5);
            INSERT INTO livraisons_webhook (notification_id, destination, cle) VALUES (7, 'test', 'ancienne-cle');
        """)
    for _ in range(2):
        initialiser(base)
    with connexion(base) as db, db:
        regle = db.execute("SELECT id, expression, active FROM regles").fetchone()
        assert tuple(regle) == (5, "branche cassée", 0)
        notification = db.execute("SELECT id, capture_id, regle_id, expression FROM notifications").fetchone()
        assert tuple(notification) == (7, 1, 5, "branche cassée")
        db.execute("DELETE FROM regles WHERE id = 5")
        assert db.execute("SELECT regle_id FROM notifications WHERE id = 7").fetchone()[0] is None
        assert db.execute("SELECT cle FROM livraisons_webhook WHERE notification_id = 7").fetchone()[0] == "ancienne-cle"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with connexion(base) as db:
        ajouter_regle(db, "branche cassée", "08:00", "09:00")
        assert db.execute("SELECT id FROM regles").fetchone()[0] == 6


@pytest.mark.parametrize(
    "reseau_local,origine,statut",
    [
        (False, "http://localhost:5001", 200),
        (False, "http://192.168.1.42:5001", 400),
        (True, "http://localhost:5001", 200),
        (True, "http://192.168.1.42:5001", 200),
        (True, "http://autre.example:5001", 400),
    ],
)
def test_acces_apercu_et_flux_rss(jeu, reseau_local, origine, statut):
    base, _, _ = jeu
    client = creer_app(base, reseau_local=reseau_local).test_client()
    assert client.get("/captures", base_url=origine).status_code == statut
    flux = client.get("/notifications/rss", base_url=origine)
    assert flux.status_code == statut
    if statut == 200:
        assert XML.fromstring(flux.data).findtext("channel/link") == f"{origine}/journal"


def test_flux_rss_vide_et_decouverte(jeu):
    base, _, _ = jeu
    client = creer_app(base).test_client()
    journal = client.get("/journal").get_data(as_text=True)
    assert 'rel="alternate" type="application/rss+xml"' in journal
    assert 'href="/notifications/rss"' in journal
    assert "Flux RSS" in journal
    flux = client.get("/notifications/rss")
    assert flux.status_code == 200
    assert flux.mimetype == "application/rss+xml"
    racine = XML.fromstring(flux.data)
    assert racine.tag == "rss" and racine.get("version") == "2.0"
    canal = racine.find("channel")
    assert canal.findtext("link") == "http://localhost/journal"
    assert canal.find("{http://www.w3.org/2005/Atom}link").get("href") == "http://localhost/notifications/rss"
    assert canal.findall("item") == []


def test_flux_rss_identifie_chaque_notification_et_signale_les_imports(jeu):
    base, audio, texte = jeu
    with connexion(base) as db:
        ajouter_regle(db, "branche & cassée", "00:00", "00:00")
        ajouter_regle(db, "chêne", "00:00", "00:00")
    origine = "http://127.0.0.1:5001"
    client = creer_app(base).test_client()
    source = "Élagage & <Nord>\x01"
    date = "2026-07-01T12:00:00Z"
    captures.importer_capture(base, audio, source, date, transcription=texte)
    captures.importer_capture(base, audio, source, date, transcription=texte)
    premier_flux = client.get("/notifications/rss", base_url=origine)
    entrees = XML.fromstring(premier_flux.data).findall("channel/item")
    assert {item.findtext("title") for item in entrees} == {"branche & cassée", "chêne"}
    assert {item.findtext("link") for item in entrees} == {f"{origine}/captures/1"}
    identifiants = [item.findtext("guid") for item in entrees]
    assert identifiants == [
        f"{origine}/notifications#notification-2",
        f"{origine}/notifications#notification-1",
    ]
    assert "Élagage &amp; &lt;Nord&gt; · Capture du 2026-07-01 08:00:00 EDT" == entrees[0].findtext("description")

    captures.importer_capture(base, audio, "Parcs", "2026-06-30T12:00:00Z", transcription=texte)
    nouveau_flux = client.get("/notifications/rss", base_url=origine)
    entrees = XML.fromstring(nouveau_flux.data).findall("channel/item")
    assert [item.findtext("link") for item in entrees[:2]] == [f"{origine}/captures/2"] * 2
    assert [item.findtext("guid") for item in entrees[2:]] == identifiants