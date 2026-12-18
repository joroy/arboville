from contextlib import contextmanager
from datetime import UTC
from email import policy
from email.parser import BytesParser
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tsradar import diffusion, sdrtrunk, surveillance
from tsradar.base import ajouter_regle, connexion, initialiser
from tsradar.cli import main


@pytest.fixture
def collecte(tmp_path):
    config = tmp_path / "collecte.toml"
    config.write_text(
        """
        [[sources]]
        nom = "Équipe de test"
        prefixe = "Essai_Atelier_TRAFFIC"
        destinations = ["7000"]
        debut = "22:00"
        fin = "06:00"
        """, encoding="utf-8",
    )
    base = tmp_path / "tsradar.sqlite3"
    initialiser(base)
    with connexion(base) as db:
        ajouter_regle(db, "branche cassée", "00:00", "00:00")
    dossier = tmp_path / "recordings"
    dossier.mkdir()
    return base, config, dossier


@pytest.mark.parametrize(
    "nom,attendu",
    [
        ("20261219_040000_Essai_Atelier_TRAFFIC__TO_7000_FROM_100.wav", "2026-12-19T04:00:00+00:00"),
        ("20261219_040000Essai_Atelier_TRAFFIC__TO_7000_FROM_100_V2.mp3", "2026-12-19T04:00:00+00:00"),
        ("20261219_110000_Essai_Atelier_TRAFFIC__TO_7000.mp3", None),
        ("20261219_040000_Essai_Atelier_TRAFFIC__TO_70001.mp3", None),
        ("20261219_040000_Essai_Atelier_TRAFFIC2__TO_7000.mp3", None),
        ("capture-de-test.wav", None),
    ],
)
def test_selection_sdrtrunk(collecte, nom, attendu):
    _, config, _ = collecte
    selection = surveillance.selectionner_capture(Path(nom), surveillance.charger_sources(config), UTC)
    assert selection == (("Équipe de test", attendu) if attendu is not None else None)


def test_selection_refuse_une_heure_locale_ambigue(collecte):
    _, config, _ = collecte
    audio = Path("20261101_011500_Essai_Atelier_TRAFFIC__TO_7000.wav")
    with pytest.raises(ValueError, match="Heure ambiguë"):
        surveillance.selectionner_capture(audio, surveillance.charger_sources(config), ZoneInfo("America/Toronto"))


def test_import_automatique_et_livraison_a_la_relance(collecte, monkeypatch):
    base, config, dossier = collecte
    audio = dossier / "20261219_040000_Essai_Atelier_TRAFFIC__TO_7000_FROM_100.wav"
    audio.write_bytes(b"audio synthetique")
    appels = []
    transcriptions = []
    echec = True

    def transcrire(contenu):
        transcriptions.append(contenu)
        return "Branche cassée"

    @contextmanager
    def poster(url, contenu, entetes):
        assert url == "https://exemple.invalid/notifications"
        appels.append((json.loads(contenu), entetes["Idempotency-Key"]))
        if echec:
            raise OSError
        yield SimpleNamespace(status=204)

    monkeypatch.setattr(surveillance, "Transcripteur", lambda *_: transcrire)
    monkeypatch.setattr(diffusion, "poster", poster)
    monkeypatch.setenv("TSRADAR_WEBHOOK_URL", "https://exemple.invalid/notifications")
    args = [
        "--base", str(base), "surveiller", "--config", str(config), "--dossier", str(dossier),
        "--stabilite", "30", "--une-fois",
    ]
    main(args)
    assert not transcriptions
    ancien = time.time() - 60
    os.utime(audio, (ancien, ancien))
    main(args)
    assert len(appels) == 1
    main(args)
    assert len(appels) == 1
    with connexion(base) as db, db:
        assert db.execute("SELECT count(*) FROM captures").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
        assert db.execute("SELECT envoyee_utc FROM livraisons_webhook").fetchone()[0] is None
        db.execute("UPDATE livraisons_webhook SET prochain_essai = 0")
    echec = False
    main(args)
    main(args)
    assert transcriptions == [b"audio synthetique"]
    charge, cle = appels[0]
    assert appels == [(charge, cle), (charge, cle)]
    assert charge == {
        "id": cle, "capture_id": 1, "source": "Équipe de test",
        "capture_utc": "2026-12-19T04:00:00.000000+00:00", "expression": "branche cassée",
    }
    with connexion(base) as db:
        assert db.execute("SELECT envoyee_utc FROM livraisons_webhook").fetchone()[0] is not None


def test_ignore_un_enregistrement_modifie_et_un_lien(collecte):
    _, _, dossier = collecte
    audio = dossier / "capture.wav"
    audio.write_bytes(b"premier bloc")
    avant = surveillance.signature(audio)
    audio.write_bytes(b"premier bloc et suite")
    with pytest.raises(surveillance.CaptureEnCours):
        surveillance.lire_capture(audio, avant)
    lien = dossier / "lien.wav"
    lien.symlink_to(audio)
    assert surveillance.signature(lien) is None


def test_une_seule_surveillance_par_base(collecte):
    base, _, _ = collecte
    with surveillance.verrou_collecte(base):
        with pytest.raises(ValueError, match="déjà active"):
            with surveillance.verrou_collecte(base):
                pytest.fail("Le second processus a obtenu le verrou.")
    with surveillance.verrou_collecte(base):
        pass


def test_lanceur_avec_profil_isole(tmp_path, monkeypatch):
    executable = tmp_path / "bin" / "sdr-trunk"
    executable.parent.mkdir()
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o700)
    profil = tmp_path / "profil de test"
    monkeypatch.setenv("TSRADAR_SDRTRUNK", str(executable))
    monkeypatch.setenv("TSRADAR_PROFIL_SDRTRUNK", str(profil))
    monkeypatch.setenv("JAVA_TOOL_OPTIONS", "-Xmx1g")

    def execve(chemin, commande, env):
        assert chemin == str(executable) and commande == [str(executable)]
        assert env["JAVA_TOOL_OPTIONS"] == (
            f'-Xmx1g -Duser.home="{profil}" -Djava.util.prefs.userRoot="{profil}" '
            "-Duser.timezone=UTC -Djava.awt.headless=true"
        )

    monkeypatch.setattr(sdrtrunk.os, "execve", execve)
    main(["sdrtrunk", "--sans-interface"])
    assert profil.is_dir()
    assert sdrtrunk.dossier_enregistrements() == profil / "SDRTrunk" / "recordings"


@pytest.mark.parametrize("corps,valide", [(b"OK\n", True), (b"ERROR", False)])
def test_broadcastify_poste_uniquement_le_test_d_identifiants(monkeypatch, corps, valide):
    @contextmanager
    def poster(url, contenu, entetes):
        assert url == "https://api.broadcastify.com/call-upload"
        multipart = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {entetes['Content-Type']}\r\n\r\n".encode() + contenu
        )
        champs = {
            part.get_param("name", header="Content-Disposition"): part.get_content()
            for part in multipart.iter_parts()
        }
        assert champs == {"systemId": "42", "apiKey": "cle-synthetique", "test": "1"}
        yield SimpleNamespace(status=200, read=lambda _: corps)

    monkeypatch.setattr(diffusion, "poster", poster)
    if valide:
        diffusion.verifier_broadcastify("42", "cle-synthetique")
    else:
        with pytest.raises(ValueError, match="refusé"):
            diffusion.verifier_broadcastify("42", "cle-synthetique")