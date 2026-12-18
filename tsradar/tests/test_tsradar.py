from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import re
import sqlite3
import sys
from threading import Barrier
from types import SimpleNamespace
import wave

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
    journal = client.get("/notifications").get_data(as_text=True)
    assert journal.count("branche cassee") == 1
    assert 'href="/captures/1"' in journal
    with connexion(base) as db:
        assert db.execute("SELECT count(*) FROM regles").fetchone()[0] == 1