from contextlib import contextmanager
from datetime import UTC
from email import policy
from email.parser import BytesParser
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
from xml.etree import ElementTree as XML
from zoneinfo import ZoneInfo

import pytest

from tsradar import diffusion, sdrtrunk, surveillance
from tsradar.base import ajouter_regle, connexion, initialiser
from tsradar.cli import main
from tsradar.configuration import charger_configuration, lire_sources
from tsradar.playlist import TYPE_XML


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
    selection = surveillance.selectionner_capture(Path(nom), lire_sources(charger_configuration(config)), UTC)
    assert selection == (("Équipe de test", attendu) if attendu is not None else None)


def test_selection_refuse_une_heure_locale_ambigue(collecte):
    _, config, _ = collecte
    audio = Path("20261101_011500_Essai_Atelier_TRAFFIC__TO_7000.wav")
    with pytest.raises(ValueError, match="Heure ambiguë"):
        surveillance.selectionner_capture(
            audio, lire_sources(charger_configuration(config)), ZoneInfo("America/Toronto"),
        )


CONFIG_CDN_NDG = Path(__file__).resolve().parents[1] / "collecte.cdn-ndg.toml"


@pytest.mark.parametrize(
    "destination,libelle",
    [
        ("63319", None),
        ("63320", "CDN–NDG · Annonces"),
        ("063320", "CDN–NDG · Annonces"),
        ("63321", "CDN–NDG · Travaux publics"),
        ("63325", "CDN–NDG · Travaux publics"),
        ("63326", None),
        ("63160", None),
        (None, None),
    ],
)
def test_selection_cdn_ndg(destination, libelle):
    sources = lire_sources(charger_configuration(CONFIG_CDN_NDG))
    suffixe = f"_TO_{destination}_FROM_100" if destination else "_FROM_100"
    audio = Path(f"20261219_040000_SERAM_Travaux-Publics-Simulcast_T-CDN-NDG_{suffixe}.wav")
    selection = surveillance.selectionner_capture(audio, sources, UTC)
    assert selection == ((libelle, "2026-12-19T04:00:00+00:00") if libelle else None)
    autre_site = audio.with_name(audio.name.replace("Travaux-Publics-Simulcast", "Autre-Site"))
    assert surveillance.selectionner_capture(autre_site, sources, UTC) is None


@pytest.mark.parametrize(
    "filtres",
    [
        {"talkgroups": [True]},
        {"talkgroups": [65536]},
        {"talkgroups": []},
        {"plages_talkgroups": [[2, 1]]},
        {"plages_talkgroups": [[1, 2, 3]]},
        {"plages_talkgroups": ["1-3"]},
    ],
)
def test_refuse_des_talkgroups_invalides(filtres):
    with pytest.raises(ValueError, match="talkgroup"):
        lire_sources({"sources": [{"nom": "Essai", "prefixe": "Site", **filtres}]})


def test_union_des_talkgroups_et_des_destinations():
    source, = lire_sources({"sources": [{
        "nom": "Essai", "prefixe": "Site", "destinations": ["TACTIQUE"],
        "talkgroups": [10], "plages_talkgroups": [[20, 25], [22, 26]],
    }]})
    valeurs = ["TACTIQUE", "10", "19", "20", "24", "26", "27", None]
    assert [valeur for valeur in valeurs if source.accepte(valeur)] == ["TACTIQUE", "10", "20", "24", "26"]


def test_export_playlist_cdn_ndg(tmp_path):
    sortie = tmp_path / "playlist.xml"
    args = ["playlist-sdrtrunk", "--config", str(CONFIG_CDN_NDG), "--sortie", str(sortie)]
    main(args)
    initiale = sortie.stat().st_mtime_ns
    main(args)
    assert sortie.stat().st_mtime_ns == initiale

    playlist = XML.parse(sortie).getroot()
    canal, = playlist.findall("channel")
    assert canal.attrib == {
        "system": "SERAM", "site": "Travaux-Publics-Simulcast", "name": "CDN-NDG", "enabled": "false",
    }
    assert canal.findtext("alias_list_name") == "TSRadar"
    assert canal.find("decode_configuration").get("modulation") == "CQPSK"
    assert len(canal.findall("source_configuration/frequency")) == 11
    alias, = playlist.findall("alias[@list='TSRadar']")
    plage, recorder = alias.findall("id")
    assert plage.attrib == {TYPE_XML: "talkgroupRange", "protocol": "APCO25", "min": "63320", "max": "63325"}
    assert recorder.get(TYPE_XML) == "record"
    assert playlist.findall("stream") == []


def test_surveillance_du_profil_cdn_ndg(tmp_path, monkeypatch):
    base = tmp_path / "captures.sqlite3"
    dossier = tmp_path / "recordings"
    dossier.mkdir()
    for groupe in (63319, 63320, 63326):
        nom = f"20261219_040000_SERAM_Travaux-Publics-Simulcast_T-CDN-NDG__TO_{groupe}_FROM_100.wav"
        (dossier / nom).write_bytes(f"Audio synthétique {groupe}".encode())
    final = dossier / "20261219_040000_SERAM_Travaux-Publics-Simulcast_T-CDN-NDG__TO_63323_FROM_100.wav"
    temporaire = final.with_suffix(".wav.part")
    temporaire.write_bytes("Audio synthétique 63323".encode())
    monkeypatch.delenv("TSRADAR_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(surveillance, "Transcripteur", lambda *_: lambda contenu: contenu.decode())
    args = [
        "--base", str(base), "surveiller", "--config", str(CONFIG_CDN_NDG), "--dossier", str(dossier),
        "--stabilite", "0", "--une-fois",
    ]
    main(args)
    with connexion(base) as db:
        assert [capture["source"] for capture in db.execute("SELECT source FROM captures")] == ["CDN–NDG · Annonces"]
    temporaire.rename(final)
    main(args)
    main(args)
    with connexion(base) as db:
        captures = db.execute("SELECT source, texte FROM captures ORDER BY id").fetchall()
    assert [tuple(capture) for capture in captures] == [
        ("CDN–NDG · Annonces", "Audio synthétique 63320"),
        ("CDN–NDG · Travaux publics", "Audio synthétique 63323"),
    ]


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
        db.execute("UPDATE regles SET expression = 'Autre expression'")
        db.execute("DELETE FROM regles")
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


@pytest.mark.parametrize("avec_distribution", [True, False])
def test_lanceur_choisit_la_distribution_locale(tmp_path, monkeypatch, avec_distribution):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TSRADAR_SDRTRUNK", raising=False)
    bin_systeme = tmp_path / "bin"
    bin_systeme.mkdir()
    systeme = bin_systeme / "sdr-trunk"
    systeme.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(bin_systeme))
    local = tmp_path / "data" / "outils" / "sdrtrunk" / "bin" / "sdr-trunk"
    if avec_distribution:
        local.parent.mkdir(parents=True)
        local.touch(mode=0o700)
    appels = []
    monkeypatch.setattr(sdrtrunk.os, "execve", lambda chemin, *_: appels.append(chemin))

    main(["sdrtrunk"])

    assert appels == [str(local if avec_distribution else systeme)]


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