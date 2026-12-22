from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from zipfile import ZipFile

import matplotlib.pyplot as plt
from matplotlib.colors import to_hex
import numpy as np
from openpyxl import load_workbook
import pytest

from ckanext.infoarbo import terrain
from graphiques import draw_arbres_recenses, draw_dhp, read_latest_capture, smooth_dhp
import siglenom


PROJECT = Path(__file__).resolve().parents[1]
COLUMNS = (
    "INV_TYPE EMP_NO ARROND ARROND_NOM Rue Rue_cote No_civique Emplacement "
    "Sigle Essence_latin Essence_fr Essence_ang DHP Date_Releve Date_Plantation "
    "LOCALISATION Localisation_code CODE_PARC NOM_PARC Rue_de Rue_a Distance_pave "
    "Distance_ligne_rue Stationnement_jour Stationnement_heure District "
    "Arbre_remarquable Code_secteur Nom_secteur Coord_X Coord_Y Longitude Latitude"
).split()


def inventory_csv(*rows, columns=COLUMNS):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({"ARROND": 7, "ARROND_NOM": "CDN", "EMP_NO": 1, **row})
    return output.getvalue().encode("utf-8")


@pytest.mark.parametrize("configuration_xdg", [False, True])
def test_commandes_systemd(tmp_path, monkeypatch, configuration_xdg):
    projet = tmp_path / "clone 100% InfoArbo"
    shutil.copytree(PROJECT / "systemd", projet / "systemd")
    shutil.copyfile(PROJECT / "justfile", projet / "justfile")
    monkeypatch.setenv("HOME", str(tmp_path))
    configuration = tmp_path / ("configuration" if configuration_xdg else ".config")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    if configuration_xdg:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(configuration))

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    systemctl = bin_dir / "systemctl"
    systemctl.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> systemctl.log\n', encoding="utf-8")
    systemctl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    for _ in range(2):
        subprocess.run(["just", "installer-sync-systemd"], cwd=projet, check=True, timeout=10)
    subprocess.run(["just", "list-systemd"], cwd=projet, check=True, timeout=10)

    destination = configuration / "systemd" / "user"
    for source in (projet / "systemd").glob("infoarbo-*"):
        assert (destination / source.name).read_bytes() == source.read_bytes()
    parametres = destination / "infoarbo-sync@.service.d" / "projet.conf"
    assert parametres.read_text(encoding="utf-8").splitlines() == [
        "[Service]", f"WorkingDirectory={str(projet).replace('%', '%%')}",
    ]
    assert (projet / "systemctl.log").read_text(encoding="utf-8").splitlines() == [
        "--user daemon-reload",
        "--user enable --now infoarbo-daily.timer infoarbo-monthly.timer",
    ] * 2 + ["--user list-timers infoarbo-*"]


class TestInfoArbo:
    @pytest.fixture(autouse=True)
    def workspace(self, tmp_path):
        self.root = tmp_path
        for filename in ("justfile", "schema.sql", "ingest.sql", "ckanext/infoarbo/__init__.py",
                         "ckanext/infoarbo/cli.py", "ckanext/infoarbo/operations.py", "ckanext/infoarbo/cartographie.py",
                         "ckanext/infoarbo/terrain.py", "ckanext/infoarbo/apercu.py", "ckanext/infoarbo/mises_a_jour.py"):
            destination = self.root / filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / filename, destination)

        self.snapshots = self.root / "data" / "snapshots"
        self.snapshots.mkdir(parents=True)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.env = os.environ.copy()
        self.env.pop("CODEX_CI", None)
        self.env.update(
            DUCKDB_AGENT_MODE="0",
            MPLBACKEND="Agg",
            PATH=f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
            XDG_RUNTIME_DIR=str(self.root),
        )
        self.database = self.root / "verification.duckdb"

    def command(self, *args, succeeds=True):
        result = subprocess.run(
            args, cwd=self.root, env=self.env, text=True, capture_output=True,
            timeout=30,
        )
        if succeeds:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0, result.stdout
        return result

    def query(self, sql):
        result = self.command(
            "duckdb", "-batch", "-csv", "-noheader", "-nullvalue", "",
            str(self.database), "-c", sql,
        )
        return list(csv.reader(io.StringIO(result.stdout)))

    def archive(self, date, content, expected_hash=None):
        checksum = expected_hash or hashlib.sha256(content).hexdigest()
        path = self.snapshots / f"arbres-publics-{date}Z-{checksum}.csv"
        path.write_bytes(content)
        return path

    def ingest(self, succeeds=True):
        return self.command("just", "ingest", str(self.database), succeeds=succeeds)

    def executable(self, name, script):
        path = self.bin_dir / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)

    def substitute_wget(self, content, exit_code=0, sources=None):
        fichiers = {"arbres-publics.csv": content, "canopee-2019.zip": "archive simulée".encode(), **(sources or {})}
        telechargements = self.root / "sources-distantes"
        telechargements.mkdir(exist_ok=True)
        for nom, donnees in fichiers.items():
            (telechargements / nom).write_bytes(donnees)
        (self.root / "urls.txt").write_text(
            "".join(f"https://example.invalid/{nom}\n" for nom in fichiers)
        )
        self.executable(
            "wget",
            "#!/bin/bash\n"
            "set -eu\n"
            'test "$1 $2 $3 $5 $6" = "-nv -N -P -i -"\n'
            'mkdir -p "$4"\n'
            'fichier=""\n'
            'while IFS= read -r url; do\n'
            '    fichier=${url##*/}\n'
            '    printf "%s\\n" "$fichier" >> telechargements.log\n'
            '    cp -- "sources-distantes/$fichier" "$4/$fichier"\n'
            'done\n'
            'test -n "$fichier"\n'
            f"exit {exit_code}\n",
        )

    def substitute_libreoffice(self):
        self.executable("libreoffice", (
            "#!/usr/bin/env python3\n"
            "from pathlib import Path\n"
            "import sys\n"
            "from openpyxl import load_workbook\n"
            "assert sys.argv[1].startswith('-env:UserInstallation=file:')\n"
            "assert sys.argv[2:6] == ['--headless', '--convert-to', 'pdf:calc_pdf_Export', '--outdir']\n"
            "for chemin in map(Path, sys.argv[7:]):\n"
            "    classeur = load_workbook(chemin)\n"
            "    assert classeur.sheetnames == ['siglenomprint']\n"
            "    assert classeur.active.page_setup.orientation == 'landscape'\n"
            "    assert str(classeur.active.page_setup.paperSize) == str(classeur.active.PAPERSIZE_A4)\n"
            "    assert classeur.active.oddHeader.center.text\n"
            "    (Path(sys.argv[6]) / chemin.with_suffix('.pdf').name).write_bytes(b'%PDF-1.7')\n"
        ))

    def preparer_publication(self):
        for nom in ("graphiques.py", "suivi.py", "suivi.sql", "siglenom.py", "publication.sql", "statistiques.sql", "analyses.sql"):
            shutil.copyfile(PROJECT / nom, self.root / nom)
        shutil.copytree(PROJECT / "references", self.root / "references")
        self.executable("python3", f'#!/bin/bash\nexec {shlex.quote(sys.executable)} "$@"\n')
        self.substitute_libreoffice()

    def test_installe_les_dependances_manquantes_et_peut_rejouer(self):
        shutil.copyfile(PROJECT / "deps.sh", self.root / "deps.sh")
        just = shutil.which("just")
        for name in ("bash", "wget", "awk", "flock", "sha256sum", "mkdir"):
            (self.bin_dir / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(self.bin_dir)
        self.executable("sudo", '#!/bin/bash\nexec "$@"\n')
        self.executable("apt-get", (
            '#!/bin/bash\nset -eu\nprintf "%s\\n" "$*" >> apt.log\n'
            'if [[ "$1" == install ]]; then\n'
            '    for outil in libreoffice localc openssl; do /bin/ln -s /bin/true "bin/$outil"; done\n'
            'fi\n'
        ))
        self.executable("python3", (
            '#!/bin/bash\nset -eu\n[[ "$*" == "-m venv venv" ]] || exit 1\n'
            'mkdir -p venv/bin\n/bin/cp bin/python-venv venv/bin/python3\n'
        ))
        self.executable("python-venv", (
            '#!/bin/bash\nset -eu\n[[ "$*" != "-m pip --version" ]] || exit 0\n'
            'printf "%s\\n" "$*" >> pip.log\n'
            'if [[ "$*" == "-m pip install duckdb-cli" ]]; then /bin/ln -s /bin/true venv/bin/duckdb; fi\n'
        ))

        for _ in range(2):
            self.command(just, "deps", "données locales", "résultats locaux")
        assert (self.root / "données locales").is_dir()
        assert (self.root / "résultats locaux").is_dir()
        update, install = (self.root / "apt.log").read_text().splitlines()
        assert update == "update"
        assert install.split()[:5] == ["install", "-y", "libreoffice-calc", "openssl", "python3-venv"]
        installation_python = (
            "-m pip install matplotlib numpy openpyxl Flask>=2.2,<4 pytest "
            "ruff>=0.17,<0.18 shapely>=2.1,<3 pyproj>=3,<4 ijson>=3,<4 -e ."
        )
        assert (self.root / "pip.log").read_text().splitlines() == [
            installation_python,
            "-m pip install duckdb-cli",
            installation_python,
        ]

    def test_synchronise_les_deux_sources(self):
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        self.command("just", "sync")
        assert (self.root / "data" / "arbres-publics.csv").read_bytes() == content
        assert (self.root / "data" / "canopee-2019.zip").read_text() == "archive simulée"
        journal = json.loads((self.root / "data" / ".mises-a-jour" / "sources.json").read_text())
        assert set(journal["sources"]) == {"arbres-publics.csv", "canopee-2019.zip"}

    def test_synchronise_une_seule_source_par_nom(self):
        self.substitute_wget(inventory_csv({"DHP": 10}))
        destination = self.root / "sources isolées"
        self.command("just", "sync", str(destination), "canopee-2019.zip")
        assert {path.name for path in destination.iterdir()} == {"canopee-2019.zip", ".mises-a-jour"}
        self.command("just", "sync", str(destination), "inconnu.csv", succeeds=False)

    def test_sync_daily_actualise_les_travaux_et_le_camionnage(self):
        travaux = {"entraves-travaux-en-cours.csv": b"permis\n1\n",
                   "impacts-entraves-travaux-en-cours.csv": b"permis,impact\n1,voie\n",
                   "camion_zones.geojson": b'{"type":"FeatureCollection","features":[]}'}
        self.substitute_wget(inventory_csv({"DHP": 10}), sources=travaux)
        donnees = self.root / "data"
        releve = donnees / "arbres-publics.csv"
        releve.write_bytes(inventory_csv({"DHP": 20}))

        self.command("just", "sync-daily")

        assert (self.root / "telechargements.log").read_text().splitlines() == list(travaux)
        assert {nom: (donnees / nom).read_bytes() for nom in travaux} == travaux
        assert releve.read_bytes() == inventory_csv({"DHP": 20})
        assert not list(self.snapshots.iterdir())
        assert not (donnees / "infoarbo.duckdb").exists()
        assert not (self.root / "result").exists()

    def test_sync_suit_les_verifications_et_les_changements_de_contenu(self):
        nom = "entraves-travaux-en-cours.csv"
        chemin = self.root / "data" / ".mises-a-jour" / "sources.json"
        commande = ("just", "sync", "data", nom)

        def synchroniser(contenu, code=0):
            self.substitute_wget(b"", exit_code=code, sources={nom: contenu})
            self.command(*commande, succeeds=not code)
            return json.loads(chemin.read_text())

        contenu = b'permis,description\n1,"voie\nfermee"\n'
        initial = synchroniser(contenu)
        identique = synchroniser(contenu)
        modification = synchroniser(contenu + b"2,trottoir\n")
        echec = synchroniser(contenu, code=1)

        assert initial["sources"][nom]["nombre"] == 1
        assert identique["sources"][nom]["version"] == initial["sources"][nom]["version"]
        assert identique["sources"][nom]["verification"] > initial["sources"][nom]["verification"]
        assert len(identique["historique"]) == 1
        assert modification["sources"][nom]["ecart"] == 1
        assert [entree["nombre"] for entree in modification["historique"]] == [2, 1]
        assert echec == modification

    def test_sync_monthly_s_arrete_si_le_releve_est_invalide(self):
        self.substitute_wget(b"EMP_NO,DHP\n42,30\n")
        releve = self.root / "data" / "arbres-publics.csv"
        contenu = inventory_csv({"DHP": 20})
        releve.write_bytes(contenu)

        self.command("just", "sync-monthly", succeeds=False)

        assert (self.root / "telechargements.log").read_text().splitlines() == ["arbres-publics.csv"]
        assert releve.read_bytes() == contenu
        assert not list(self.snapshots.iterdir())
        assert not (releve.parent / "infoarbo.duckdb").exists()
        assert not (self.root / "result").exists()

    @pytest.mark.parametrize("capture_creee", (True, False), ids=("apres-capture", "avant-capture"))
    def test_sync_monthly_retry_reprend_le_cycle_interrompu(self, capture_creee):
        contenu = inventory_csv({"DHP": 30})
        ancienne = self.archive("20240101T120000000000000", inventory_csv({"DHP": 20}))
        date = "20240201T120000000000000Z"

        if capture_creee:
            self.substitute_wget(contenu)
            initiale = self.command("just", "sync-monthly", date, succeeds=False)
            capture, = self.snapshots.glob(f"arbres-publics-{date}-*.csv")
            assert capture.name in initiale.stdout
            autre = self.archive("20240301T120000000000000", inventory_csv({"DHP": 40}))
        else:
            self.substitute_wget(contenu, exit_code=1)
            self.command("just", "sync-monthly", succeeds=False)
            assert set(self.snapshots.glob("*.csv")) == {ancienne}
            self.substitute_wget(contenu)

        reprise = self.command("just", "sync-monthly-retry", succeeds=False)
        archives = set(self.snapshots.glob("*.csv"))
        if capture_creee:
            assert capture.name in reprise.stdout
            assert archives == {ancienne, capture, autre}
            assert (self.root / "telechargements.log").read_text().splitlines().count("arbres-publics.csv") == 1
        else:
            nouvelle, = archives - {ancienne}
            assert nouvelle.name in reprise.stdout
            assert nouvelle.read_bytes() == contenu

    def test_sync_monthly_retry_signale_qu_il_n_y_a_rien_a_reprendre(self):
        reprise = self.command("just", "sync-monthly-retry", succeeds=False)
        assert "Aucune capture à reprendre" in reprise.stderr
        assert not list(self.snapshots.glob("*.csv"))

    def test_archive_deux_captures_horodatees(self):
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        for _ in range(2):
            self.command("just", "snapshot")

        archives = sorted(self.snapshots.iterdir())
        assert len(archives) == 2
        checksum = hashlib.sha256(content).hexdigest()
        for archive in archives:
            assert re.search(rf"^arbres-publics-[0-9]{{8}}T[0-9]{{15}}Z-{checksum}\.csv$", archive.name)
            assert archive.read_bytes() == content
        self.ingest()
        assert self.query("SELECT count(*) FROM captures") == [["2"]]
        assert self.query("SELECT count(*) FROM inventaire") == [["1"]]

    def test_snapshot_rejoue_le_meme_horodatage_meme_en_parallele(self):
        captured_at = "20240101T120000000000000Z"
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(self.command, "just", "snapshot", captured_at)
            second = workers.submit(self.command, "just", "snapshot", captured_at)
            path = first.result().stdout.strip()
            assert second.result().stdout.strip() == path

        archive = self.root / path
        assert list(self.snapshots.iterdir()) == [archive]
        assert archive.read_bytes() == content

        self.substitute_wget(inventory_csv({"DHP": 20}))
        retry = self.command("just", "snapshot", captured_at)
        assert retry.stdout.strip() == path
        assert (self.root / "telechargements.log").read_text().splitlines() == ["arbres-publics.csv"]
        assert archive.read_bytes() == content

        archive.write_bytes(inventory_csv({"DHP": 20}))
        retry = self.command("just", "snapshot", captured_at, succeeds=False)
        assert "Empreinte SHA-256 invalide" in retry.stderr
        assert list(self.snapshots.iterdir()) == [archive]

    def test_snapshot_reessaie_apres_un_echec_avec_le_meme_horodatage(self):
        captured_at = "20240101T120000123456789Z"
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content, exit_code=4)
        self.command("just", "snapshot", captured_at, succeeds=False)
        assert list(self.snapshots.iterdir()) == []

        self.substitute_wget(content)
        self.command("just", "snapshot", captured_at)
        self.ingest()
        assert self.query("SELECT timezone('UTC', capture_utc), nb_lignes FROM captures") == [
            ["2024-01-01 12:00:00.123456", "1"],
        ]

    def test_snapshot_utilise_les_chemins_configures(self):
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        (self.root / "urls.txt").rename(self.root / "sources locales.txt")
        resultat = self.command("just", "--set", "DATA_DIR", "données d'essai", "--set", "URLS", "sources locales.txt",
                                "snapshot", "20240101T120000000000000Z")
        path = Path(resultat.stdout.strip())
        assert path.parent == Path("données d'essai/snapshots")
        assert (self.root / path).read_bytes() == content

    @pytest.mark.parametrize(
        "content, exit_code",
        [
            pytest.param(b"DHP\n5\n", 0, id="schema_inattendu"),
            pytest.param(inventory_csv(), 0, id="csv_vide"),
            pytest.param(inventory_csv({"DHP": 5}), 4, id="echec_telechargement"),
        ],
    )
    def test_snapshot_echoue_sans_laisser_de_fichier(self, content, exit_code):
        valid = inventory_csv({"DHP": 5})
        previous = self.archive("20240101T120000000000000", valid)
        self.substitute_wget(content, exit_code)
        self.command("just", "snapshot", succeeds=False)
        assert list(self.snapshots.iterdir()) == [previous]
        assert previous.read_bytes() == valid

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(inventory_csv({"DHP": 5}, columns=COLUMNS[:-1]), id="colonne_absente"),
            pytest.param(inventory_csv({"DHP": 5}, {"Date_Releve": "impossible"}), id="date_invalide"),
            pytest.param(inventory_csv({"DHP": 5}, {"Coord_X": "invalide"}), id="nombre_invalide"),
            pytest.param(inventory_csv({"DHP": 5}) + b"1,2,3\n", id="ligne_tronquee"),
        ],
    )
    def test_snapshot_rejette_un_schema_incomplet_et_des_valeurs_invalides(self, content):
        self.substitute_wget(content)
        self.command("just", "snapshot", succeeds=False)
        assert list(self.snapshots.iterdir()) == []

    def test_ingestion_deduplique_le_contenu_et_preserve_les_captures(self):
        content = inventory_csv({"DHP": 5}, {"DHP": 8})
        paths = [
            self.archive("20240101T120000000000000", content),
            self.archive("20240102T120000000000000", content),
        ]
        checksum = hashlib.sha256(content).hexdigest()
        expected_captures = [
            [str(path.relative_to(self.root)), f"2024-01-0{day}", checksum, "2"]
            for day, path in enumerate(paths, start=1)
        ]
        for _ in range(2):
            self.ingest()
            assert self.query(
                "SELECT chemin, timezone('UTC', capture_utc)::DATE, sha256, nb_lignes "
                "FROM captures ORDER BY chemin"
            ) == expected_captures
            assert self.query("SELECT count(*) FROM inventaire") == [["2"]]

    @pytest.mark.parametrize(
        "content, checksum, message",
        [
            pytest.param(inventory_csv({"DHP": 5}), "0" * 64, "Empreinte SHA-256 invalide", id="sha256"),
            pytest.param(b"DHP\n5\n", None, "Schéma CSV inattendu", id="schema"),
            pytest.param(inventory_csv({"DHP": 5}, {"DHP": "invalide"}), None, "invalide", id="dhp"),
            pytest.param(inventory_csv(), None, None, id="csv_vide"),
            pytest.param(inventory_csv({"DHP": 5}) + b"1,2,3\n", None, None, id="ligne_tronquee"),
        ],
    )
    def test_ingestion_rejette_une_archive_invalide_sans_import_partiel(self, content, checksum, message):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 8}))
        self.ingest()
        self.archive("20240102T120000000000000", content, checksum)
        result = self.ingest(succeeds=False)
        if message:
            assert message in result.stderr
        assert self.query("SELECT nb_lignes FROM captures") == [["1"]]
        assert self.query("SELECT DHP FROM inventaire") == [["8.0"]]

    def test_ingestion_rejette_une_archive_deja_importee_puis_modifiee(self):
        previous = self.archive("20240101T120000000000000", inventory_csv({"DHP": 8}))
        self.ingest()
        previous.write_bytes(inventory_csv({"DHP": 10}))
        assert "Empreinte SHA-256 invalide" in self.ingest(succeeds=False).stderr
        assert self.query("SELECT nb_lignes FROM captures") == [["1"]]
        assert self.query("SELECT DHP FROM inventaire") == [["8.0"]]

    def test_ingestion_conserve_les_lignes_du_releve_par_capture(self):
        original = {"DHP": 5, "No_civique": "0012"}
        revised = {"DHP": 8, "No_civique": "0012"}
        first = self.archive("20240101T120000000000000", inventory_csv(original))
        self.ingest()
        second = self.archive("20240102T120000000000000", inventory_csv(revised, revised))
        self.ingest()

        assert self.query(
            "SELECT chemin, nb_lignes, count(inventaire.sha256) "
            "FROM captures LEFT JOIN inventaire USING (sha256) "
            "GROUP BY chemin, nb_lignes ORDER BY chemin"
        ) == [
            [str(first.relative_to(self.root)), "1", "1"],
            [str(second.relative_to(self.root)), "2", "2"],
        ]
        assert self.query("SELECT EMP_NO, No_civique, DHP FROM inventaire ORDER BY DHP") == [
            ["1", "0012", "5.0"],
            ["1", "0012", "8.0"],
            ["1", "0012", "8.0"],
        ]

    def test_arbres_recenses_par_mois_derniere_capture_et_lacune(self):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 5}))
        self.archive("20240201T020000000000000", inventory_csv({"DHP": 5}, {"DHP": 8}))
        self.archive("20240301T120000000000000", inventory_csv({"DHP": 5}))
        self.ingest()
        assert self.query(
            "SELECT mois, timezone('UTC', capture_utc)::DATE, nb_arbres "
            "FROM effectifs_mensuels WHERE ARROND = 7 ORDER BY mois"
        ) == [
            ["2024-01-01", "2024-02-01", "2"],
            ["2024-02-01", "", ""],
            ["2024-03-01", "2024-03-01", "1"],
        ]

    def test_bilan_annuel_compare_les_derniers_comptages(self):
        for date, count in (
            ("20231231T120000000000000", 1),
            ("20240101T120000000000000", 2),
            ("20250101T020000000000000", 3),
            ("20260101T120000000000000", 4),
        ):
            self.archive(date, inventory_csv(*([{"DHP": 5}] * count)))
        self.ingest()
        assert self.query(
            "SELECT annee, timezone('UTC', capture_utc)::DATE, nb_arbres, "
            "timezone('UTC', capture_precedente_utc)::DATE, nb_arbres_precedent, ecart "
            "FROM bilan_annuel WHERE ARROND = 7 ORDER BY annee"
        ) == [
            ["2023", "2023-12-31", "1", "", "", ""],
            ["2024", "2025-01-01", "3", "2023-12-31", "1", "2"],
            ["2025", "", "", "2025-01-01", "3", ""],
            ["2026", "2026-01-01", "4", "", "", ""],
        ]

    def test_suivi_des_indicateurs_mensuels_et_annuels(self):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 80}))
        self.archive("20240201T020000000000000", inventory_csv(
            {"DHP": 30}, {"DHP": 60}, {"DHP": 231}, {"DHP": 0},
        ))
        self.archive("20240301T120000000000000", inventory_csv(
            {"ARROND_NOM": "Nom révisé", "DHP": 70},
            {"ARROND": 8, "ARROND_NOM": "Autre", "DHP": 0},
        ))
        self.archive("20260101T120000000000000", inventory_csv(
            {"ARROND_NOM": "Cote-des-Neiges - Notre-Dame-de-Grace", "DHP": 10},
        ))
        self.ingest()
        shutil.copyfile(PROJECT / "suivi.sql", self.root / "suivi.sql")
        result = self.command("just", "suivi", str(self.database), succeeds=False)
        assert "just sync data liste-arrondissements.csv" in result.stderr
        (self.root / "data" / "liste-arrondissements.csv").write_text(
            '"Nom officiel","Acronyme","No-arro-élection"\n'
            '"Côte-des-Neiges–Notre-Dame-de-Grâce","CDNNDG",3\n'
            '"Montréal-Nord","MN",8\n',
            encoding="utf-8",
        )
        self.command("just", "suivi", str(self.database))

        output = self.root / "result"
        exports = (output / "indicateurs-mensuels.csv", output / "indicateurs-annuels.csv")
        original_exports = [file.read_bytes() for file in exports]
        self.command("just", "suivi", str(self.database))
        assert [file.read_bytes() for file in exports] == original_exports
        with (output / "indicateurs-mensuels.csv").open(encoding="utf-8", newline="") as file:
            monthly = {(row["mois"], row["ARROND"]): row for row in csv.DictReader(file)}
        january = monthly["2024-01-01", "7"]
        assert january["acronyme"] == "CDNNDG"
        assert january["capture_utc"].startswith("2024-02-01 02:00")
        assert january["nb_arbres"] == "4"
        assert january["dhp_retenus"] == "3"
        assert float(january["dhp_moyen"]) == 45
        assert float(january["dhp_median"]) == 60
        assert float(january["dhp_60_pct"]) == pytest.approx(200 / 3)
        assert monthly["2024-02-01", "7"]["capture_utc"] == ""
        assert monthly["2024-02-01", "7"]["nb_arbres"] == ""
        assert monthly["2024-03-01", "7"]["nb_arbres"] == "1"
        assert monthly["2024-03-01", "8"]["dhp_retenus"] == "0"
        assert monthly["2024-03-01", "8"]["dhp_60_pct"] == ""
        assert monthly["2024-03-01", "8"]["acronyme"] == ""

        with (output / "indicateurs-annuels.csv").open(encoding="utf-8", newline="") as file:
            yearly = {row["annee"]: row for row in csv.DictReader(file) if row["ARROND"] == "7"}
        assert yearly["2024"]["mois_reference"] == "2024-03-01"
        assert yearly["2024"]["acronyme"] == "CDNNDG"
        assert yearly["2024"]["mois_observes"] == "2"
        assert float(yearly["2024"]["dhp_moyen"]) == 70
        assert yearly["2025"]["mois_reference"] == ""
        assert yearly["2025"]["mois_observes"] == "0"
        assert yearly["2025"]["dhp_moyen"] == ""
        assert yearly["2026"]["mois_observes"] == "1"
        assert float(yearly["2026"]["dhp_60_pct"]) == 0

        for acronym, period in (("cdnndg", "mensuel"), ("CDNNDG", "annuel")):
            self.command(sys.executable, str(PROJECT / "suivi.py"), acronym, period, str(output))
            with (output / f"suivi-{period}-CDNNDG.png").open("rb") as image:
                assert image.read(8) == b"\x89PNG\r\n\x1a\n"
        result = self.command(
            sys.executable, str(PROJECT / "suivi.py"), "7", "mensuel", str(output), succeeds=False,
        )
        assert "Aucun indicateur pour l’acronyme « 7 »" in result.stderr

    def test_distributions_dhp_bornes_et_valeurs_ecartees(self):
        rows = [{"DHP": dhp} for dhp in (4.99, 5, 9.99, 10, None, 0, -1, "NaN", "inf")]
        rows.append({"ARROND": 8, "ARROND_NOM": "Autre", "DHP": 0})
        self.archive("20240101T120000000000000", inventory_csv(*rows))
        self.ingest()
        assert self.query(
            "SELECT ARROND, dhp_min, dhp_max, nb_arbres, dhp_retenus, dhp_ecartes "
            "FROM distributions_dhp ORDER BY ARROND, dhp_min"
        ) == [
            ["7", "0.0", "5.0", "1", "4", "5"],
            ["7", "5.0", "10.0", "2", "4", "5"],
            ["7", "10.0", "15.0", "1", "4", "5"],
            ["8", "", "", "0", "0", "1"],
        ]

    def test_graphiques_de_la_derniere_capture(self, request):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 15}))
        self.archive(
            "20240201T020000000000000",
            inventory_csv(
                {"DHP": 5},
                {"DHP": 20},
                {"DHP": 0},
                {"DHP": 155},
                {"DHP": 155},
                {"DHP": 230},
                {"DHP": 231},
                {"ARROND": 8, "ARROND_NOM": "Autre", "DHP": 0},
                {"ARROND": 9, "ARROND_NOM": "Cote-des-Neiges - Notre-Dame-de-Grace", "DHP": 60},
            ),
        )
        self.ingest()
        capture = read_latest_capture(self.database)
        assert capture["date_capture"] == "2024-01-31 à 21:00:00"
        assert [row["nb_fiches"] for row in capture["arbres_recenses"]] == [7, 1, 1]
        figure = draw_arbres_recenses(capture["arbres_recenses"], capture["date_capture"])
        request.addfinalizer(lambda: plt.close(figure))
        assert figure.axes[0].get_title(loc="left").startswith("Arbres recensés par arrondissement\n")
        assert figure.axes[0].get_xlabel() == "Nombre d’arbres recensés"
        borough_rows = [row for row in capture["distributions"] if row["arrond"] == 7]
        assert [(row["debut"], row["nb_fiches"]) for row in borough_rows] == [
            (5, 1), (20, 1), (155, 2), (230, 2),
        ]
        assert {row["dhp_moyen"] for row in borough_rows} == {113}
        assert [row["dhp_60_pct"] for row in borough_rows] == pytest.approx([100 * 4 / 6] * 4)
        joyplot = draw_dhp(capture["distributions"], capture["date_capture"], 5)
        request.addfinalizer(lambda: plt.close(joyplot))
        axis = joyplot.axes[0]
        assert axis.get_xlim() == (0, 100)
        assert len(axis.images) == 2
        for image in axis.images:
            assert to_hex(image.to_rgba(0)) == "#097d6c"
            assert to_hex(image.to_rgba(100)) == "#763e91"
        assert all(image.get_clim() == (0, 100) for image in axis.images)
        assert to_hex(axis.lines[0].get_color()) == "#212529"
        stats_axis, colorbar = joyplot.axes[1:]
        assert colorbar.get_ylabel() == "DHP (cm)"
        assert colorbar.get_ylim() == axis.get_xlim()
        assert stats_axis.get_ylim() == axis.get_ylim()
        assert [text.get_text() for text in stats_axis.texts] == [
            "DHP\n≥ 60 cm", "66,7\u202f%", "100,0\u202f%", "—",
            "Canopée\n2019", "—", "26,1\u202f%", "—",
        ]
        mean_markers = next(item for item in axis.collections if item.get_label() == "DHP moyen")
        np.testing.assert_allclose(mean_markers.get_offsets()[:, 0], [60])
        assert "Moyenne 113,0 cm hors cadre" in axis.get_yticklabels()[0].get_text()
        assert "4 mesures à partir de 100 cm" in joyplot.texts[0].get_text()
        assert axis.get_yticks().tolist() == [2, 1, 0]
        assert axis.get_yticklabels()[-1].get_text().splitlines()[0] == "Autre"
        ticks = axis.get_xticks()
        np.testing.assert_array_equal(ticks[(ticks >= 0) & (ticks <= 100)], np.arange(0, 101, 10))

        destination = self.root / "graphiques"
        self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(destination),
            "--lissage", "8",
        )
        for name in ("arbres-recenses-par-arrondissement.png", "distribution-dhp.png"):
            with (destination / name).open("rb") as image:
                assert image.read(8) == b"\x89PNG\r\n\x1a\n"
        interactif = json.loads((destination / "distribution-dhp.json").read_text(encoding="utf-8"))
        assert interactif["capture"] == capture["date_capture"]
        assert interactif["maximum_initial"] == 100
        assert interactif["lissage_initial"] == 8
        secteurs = {arrondissement["nom"]: arrondissement for arrondissement in interactif["arrondissements"]}
        assert secteurs["CDN"]["mesures"] == [[5, 1], [20, 1], [155, 2], [230, 1], [231, 1]]
        assert secteurs["CDN"]["ecartees"] == 1
        assert secteurs["Autre"]["mesures"] == []

    def test_graphiques_signale_une_base_sans_capture(self):
        self.ingest()
        destination = self.root / "graphiques"
        result = self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(destination),
            succeeds=False,
        )
        assert "La base ne contient aucune capture" in result.stderr
        assert not destination.exists()

    def test_lissage_etale_les_pics_et_conserve_la_masse(self):
        grid = np.linspace(0, 100, 401)
        bins = [
            {"debut": 0, "fin": 5, "nb_fiches": 1, "retenus": 4},
            {"debut": 20, "fin": 25, "nb_fiches": 3, "retenus": 4},
        ]
        narrow = smooth_dhp(bins, grid, 3)
        wide = smooth_dhp(bins, grid, 8)

        assert wide.max() < narrow.max()
        for density in (narrow, wide):
            integral = np.sum((density[:-1] + density[1:]) / 2 * np.diff(grid))
            assert integral == pytest.approx(100, abs=5e-6, rel=0)
        np.testing.assert_array_equal(smooth_dhp([{"debut": None}], grid, 5), np.zeros_like(grid))

    def test_graphiques_refuse_un_lissage_invalide(self):
        result = self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(self.root),
            "--lissage", "0", succeeds=False,
        )
        assert "--lissage attend une largeur finie" in result.stderr

    def test_requetes_du_csv_local(self):
        oak = {"Sigle": "QU", "Essence_latin": "Quercus", "Essence_fr": "Chêne"}
        maple = {"Sigle": "AC", "Essence_latin": "Acer", "Essence_fr": "Érable",
                 "ARROND": 8, "ARROND_NOM": "Autre"}
        (self.root / "data" / "arbres-publics.csv").write_bytes(
            inventory_csv(oak, oak, maple)
        )

        assert "EMP_NO" in self.command("just", "list-champs").stdout
        for label in ("CDN", "Autre"):
            assert label in self.command("just", "list-arrond").stdout
        by_borough = self.command("just", "count-arbres-par-arrond").stdout
        assert re.search(r"CDN\s*│\s*2", by_borough)
        assert re.search(r"Autre\s*│\s*1", by_borough)
        assert re.search(r"│\s*3\s*│", self.command("just", "count-arbres").stdout)
        assert "Chêne" in self.command("just", "list-essence", "7").stdout
        export = self.command("just", "list-essence-csv", "7").stdout
        assert list(csv.reader(io.StringIO(export))) == [
            ["Sigle", "Essence_latin", "Essence_fr", "count_star()"],
            ["QU", "Quercus", "Chêne", "2"],
        ]

    def test_statistiques_dhp_et_rapprochement_canopee(self):
        shutil.copyfile(PROJECT / "basic_stat.sql", self.root / "basic_stat.sql")
        shutil.copyfile(PROJECT / "statistiques.sql", self.root / "statistiques.sql")
        shutil.copytree(PROJECT / "references", self.root / "references")
        cdn = "Cote-des-Neiges - Notre-Dame-de-Grace"
        source = self.root / "relevé d'essai.csv"
        source.write_bytes(inventory_csv(
            *({"ARROND_NOM": cdn, "DHP": dhp}
              for dhp in (10, 20, 60, 230, 231, 0, -1, None, "NaN", "inf", "-inf")),
            {"ARROND_NOM": "Lachine", "DHP": 24},
            {"ARROND_NOM": "Autre", "DHP": 70},
            {"ARROND_NOM": "Verdun", "DHP": 0},
            {"ARROND_NOM": "", "DHP": 120},
        ))

        report = self.command("just", "basic_stat", str(source)).stdout
        assert "Arbres avec DHP valide" in report
        stats, comparison = report.split("Comparaison avec la canopée de 2019")
        assert re.search(rf"{cdn}\s*│\s*5\s*│\s*80\.0\s*│\s*60\.0\s*│\s*60\.0", stats)
        assert re.search(rf"{cdn}\s*│\s*26\.1\s*│\s*80\.0\s*│\s*60\.0", comparison)
        assert re.search(r"Lachine\s*│\s*13\.1\s*│\s*24\.0\s*│\s*0\.0", comparison)
        assert stats.index(cdn) < stats.index("Autre") < stats.index("Lachine")
        assert "Verdun" not in report
        assert "Autre" not in comparison
        assert "2 / 19" in comparison

    def test_export_siglenom_produit_le_repertoire_cdnndg_et_le_classeur_pour_l_envoi(self):
        essences = [
            ("ZE", "Zelkova", "Zelkova du Japon"),
            ("AB", "Abies", "Sapin"),
            ("TI", "Tilia", "Tilleul"),
            ("AC", "Acer", "Érable"),
            ("UL", "Ulmus", "Orme"),
            ("PI", "Picea", "Épicéa"),
            ("QU", "Quercus", "Chêne, rouge"),
        ]
        arrondissement = "Côte-des-Neiges–Notre-Dame-de-Grâce"
        (self.root / "data" / "liste-arrondissements.csv").write_text(
            f"Nom officiel,Acronyme\n{arrondissement},CDNNDG\n", encoding="utf-8-sig",
        )
        (self.root / "data" / "arbres-publics.csv").write_bytes(inventory_csv(
            *({"ARROND_NOM": arrondissement, "Sigle": sigle, "Essence_latin": latin, "Essence_fr": francais}
              for index, (sigle, latin, francais) in enumerate(essences)
              for _ in range(len(essences) - index)),
            {"Sigle": "EX", "ARROND": 8, "ARROND_NOM": "Autre"},
        ))
        result_dir = self.root / "result" / "siglenom"
        shutil.copyfile(PROJECT / "siglenom.py", self.root / "siglenom.py")
        self.executable("python3", f'#!/bin/bash\nexec {shlex.quote(sys.executable)} "$@"\n')
        self.substitute_libreoffice()
        sans_classeur = self.command("just", "send-siglenom", "lecteur@example.net", succeeds=False)
        assert "Classeur introuvable. Lance just siglenom." in sans_classeur.stderr
        self.command("just", "siglenom", "2")
        with (result_dir / "siglenom_with_count-CDNNDG.csv").open(newline="", encoding="utf-8") as output:
            titres, *lignes = list(csv.reader(output))
        assert titres == ["Sigle", "Essence_latin", "Essence_fr", "count_star()"]
        assert [tuple(ligne[:3]) for ligne in lignes] == essences
        assert [int(ligne[3]) for ligne in lignes] == list(range(7, 0, -1))
        with (result_dir / "siglenom-CDNNDG.csv").open(newline="", encoding="utf-8") as output:
            assert list(csv.reader(output)) == [titres[:3], *(list(essence) for essence in essences)]

        workbook = load_workbook(result_dir / "SigleNom-CDNNDG.xlsx")
        assert workbook.sheetnames == ["siglenom", "siglenomprint"]
        assert list(workbook["siglenom"].values)[1:] == sorted(essences, key=lambda essence: essence[1])
        assert all(cell.font.color.rgb == "FFFFFFFF" for cell in workbook["siglenom"][1])
        printable = workbook["siglenomprint"]
        assert printable.page_setup.orientation == "landscape"
        assert printable.sheet_properties.pageSetUpPr.fitToPage is True
        assert (printable.page_setup.fitToWidth, printable.page_setup.fitToHeight) == (1, 1)
        marges = printable.page_margins
        assert (marges.left, marges.right, marges.top, marges.bottom) == (0.25, 0.25, 0.40, 0.25)
        assert printable.oddHeader.center.text == arrondissement
        for col, expected in ((1, ["AB", "ZE"]), (5, ["AC", "TI"]), (9, ["PI", "UL"])):
            assert all(printable.cell(1, c).font.color.rgb == "FFFFFFFF" for c in range(col, col + 3))
            assert [printable.cell(row, col).value for row in (2, 3)] == expected
        workbook.close()
        assert (result_dir / "SigleNom-CDNNDG.pdf").read_bytes() == b"%PDF-1.7"
        envoi = self.command("just", "--dry-run", "send-siglenom", "lecteur@example.net")
        assert "result/siglenom/SigleNom-CDNNDG.xlsx" in envoi.stderr

        fichiers = {path.name: path.read_bytes() for path in result_dir.iterdir()}
        self.command("just", "siglenom", "0", succeeds=False)
        assert {path.name: path.read_bytes() for path in result_dir.iterdir()} == fichiers

    def test_siglenom_produit_quatre_exports_par_arrondissement(self):
        shutil.copyfile(PROJECT / "siglenom.py", self.root / "siglenom.py")
        self.executable("python3", f'#!/bin/bash\nexec {shlex.quote(sys.executable)} "$@"\n')
        self.substitute_libreoffice()
        (self.root / "data" / "liste-arrondissements.csv").write_text(
            "Nom officiel,Acronyme\nCôte-des-Neiges–Notre-Dame-de-Grâce,CDNNDG\nLachine,LAC\nAnjou,ANJ\n",
            encoding="utf-8-sig",
        )
        releve = self.root / "data" / "arbres-publics.csv"
        ac = {"ARROND_NOM": "Cote-des-Neiges - Notre-Dame-de-Grace", "Sigle": "AC", "Essence_latin": "Acer"}
        qu = {"ARROND": 24, "ARROND_NOM": "Lachine", "Sigle": "QU", "Essence_latin": "Quercus"}
        releve.write_bytes(inventory_csv(ac, qu, qu, *({**ac, "Sigle": f"AC{i:03d}"} for i in range(195))))
        dossier = self.root / "result" / "siglenom"

        for _ in range(2):
            self.command("just", "siglenom")
            assert {p.name for p in dossier.iterdir()} == {
                "siglenom-CDNNDG.csv", "siglenom_with_count-CDNNDG.csv", "SigleNom-CDNNDG.xlsx", "SigleNom-CDNNDG.pdf",
                "siglenom-LAC.csv", "siglenom_with_count-LAC.csv", "SigleNom-LAC.xlsx", "SigleNom-LAC.pdf",
            }
        with (dossier / "siglenom_with_count-LAC.csv").open(encoding="utf-8", newline="") as fichier:
            assert list(csv.reader(fichier))[1:] == [["QU", "Quercus", "", "2"]]
        with (dossier / "siglenom-LAC.csv").open(encoding="utf-8", newline="") as fichier:
            assert list(csv.reader(fichier))[1:] == [["QU", "Quercus", ""]]
        classeur = load_workbook(dossier / "SigleNom-LAC.xlsx")
        assert classeur.sheetnames == ["siglenom", "siglenomprint"]
        assert classeur["siglenomprint"]["A2"].value == "QU"
        classeur.close()

        classeur = load_workbook(dossier / "SigleNom-CDNNDG.xlsx")
        assert classeur["siglenom"].max_row == 197
        imprimable = classeur["siglenomprint"]
        assert imprimable.max_row == 66
        for colonne in (1, 5, 9):
            assert all(imprimable.cell(ligne, colonne).value for ligne in range(2, 67))
        classeur.close()

        releve.write_bytes(inventory_csv(ac))
        self.command("just", "siglenom")
        assert not (dossier / "SigleNom-LAC.pdf").exists()
        exports = {p.name: p.read_bytes() for p in dossier.iterdir()}
        releve.write_bytes(inventory_csv(qu))
        self.executable("libreoffice", "#!/bin/bash\nexit 1\n")
        self.command("just", "siglenom", succeeds=False)
        assert {p.name: p.read_bytes() for p in dossier.iterdir()} == exports

    def test_publier_avec_des_dossiers_configures(self):
        self.preparer_publication()

        contenu = inventory_csv({"ARROND": 24, "ARROND_NOM": "Lachine", "Sigle": "ACSAQ", "DHP": 30,
                                 "Essence_latin": "Acer saccharum", "Essence_fr": "Érable à sucre",
                                 "Date_Plantation": "2004-06-10", "Arbre_remarquable": "O", "NOM_PARC": "LaSalle",
                                 "Rue": "Saint-Joseph", "No_civique": "0012", "Longitude": -73.67, "Latitude": 45.43})
        self.archive("20231201T120000000000000", inventory_csv(
            {"ARROND": 24, "ARROND_NOM": "Lachine", "EMP_NO": 718, "Sigle": "QURU", "DHP": 60},
        ))
        capture = self.archive("20240101T120000000000000", contenu)
        donnees = self.root / "données locales"
        (self.root / "data").rename(donnees)
        (donnees / "arbres-publics.csv").write_bytes(contenu)
        (donnees / "liste-arrondissements.csv").write_text("Nom officiel,Acronyme\nLachine,LAC\n", encoding="utf-8")
        (donnees / "adresses.csv").write_text(
            "ADDR_DE,ADDR_A,ORIENTATION,GENERIQUE,LIEN,SPECIFIQUE,LATITUDE,LONGITUDE\n"
            "12,12,X,boulevard,,Saint-Joseph,45.43001,-73.67\n", encoding="utf-8",
        )
        destination = self.root / "publication locale"
        commande = ("just", "--set", "DATA_DIR", str(donnees), "--set", "PUBLICATION_DIR", str(destination), "publier")

        self.command(*commande)
        pdf = destination / "siglenom" / "SigleNom-LAC.pdf"
        assert pdf.read_bytes() == b"%PDF-1.7"
        assert (destination / "distribution-dhp.json").is_file()
        assert (destination / "suivi-mensuel-LAC.png").is_file()
        assert (destination / "diversite-par-arrondissement.csv").is_file()
        carte = json.loads((destination / "carte-arbres.json").read_text(encoding="utf-8"))
        assert carte["points"] == [[-73.67, 45.43, 0, 0, 0, 30, 2004, 1, 0, 0, "0012"]]
        assert carte["taxons"] == [["ACSAQ", "Acer saccharum", "Érable à sucre"]]
        assert carte["parcs"] == ["LaSalle"]
        index = destination / terrain.INDEX_TERRAIN
        vue = terrain.rechercher(index, "12 Saint-Joseph", "")
        assert vue["capture"] == "2024-01-01 07:00"
        assert [arbre["essence"] for arbre in vue["proximite"]["arbres"]] == ["Érable à sucre"]
        assert vue["adresses"][0]["rue"] == "boulevard Saint-Joseph"
        assert not terrain.rechercher(index, "718", "")["arbres"]
        assert not (destination / ".arbres-terrain.csv").exists()
        assert not (destination / "infoarbo.duckdb").exists()

        self.command(*commande)
        index_republie = terrain.rechercher(index, "12 Saint-Joseph", "")
        assert index_republie["proximite"] == vue["proximite"]
        assert index_republie["adresses"] == vue["adresses"]
        index_valide = index.read_bytes()
        (donnees / "snapshots" / capture.name).write_text("capture modifiée", encoding="utf-8")
        self.command(*commande, succeeds=False)
        assert index.read_bytes() == index_valide
        assert pdf.read_bytes() == b"%PDF-1.7"
        assert list(destination.glob(".publication.*")) == []

    def test_sync_monthly_ingere_et_publie_la_derniere_capture_meme_apres_une_relance(self):
        self.preparer_publication()
        ancienne_date = "20231201T120000000000000"
        actuelle_date = "20240101T120000000000000"
        ancienne = inventory_csv({"ARROND": 24, "ARROND_NOM": "Lachine", "DHP": 60, "Sigle": "QURU"})
        contenu = inventory_csv({"ARROND": 24, "ARROND_NOM": "Lachine", "DHP": 30, "Sigle": "ACSA",
                                 "Essence_latin": "Acer saccharum", "Essence_fr": "Érable à sucre",
                                 "Longitude": -73.67, "Latitude": 45.43})
        archive = self.archive(ancienne_date, ancienne)
        donnees = self.root / "data"
        releve = donnees / "arbres-publics.csv"
        releve.write_bytes(ancienne)
        canopee = io.BytesIO()
        geometrie = {"type": "Polygon", "coordinates": [[
            [-73.68, 45.42], [-73.66, 45.42], [-73.66, 45.44], [-73.68, 45.44], [-73.68, 45.42],
        ]]}
        quartiers = {"type": "FeatureCollection", "features": [{
            "type": "Feature", "geometry": geometrie, "properties": {
                "no_qr": "1", "nom_qr": "Quartier A", "nom_arr": "Lachine", "nom_mun": "Montréal",
            },
        }]}
        with ZipFile(canopee, "w") as fichier:
            fichier.writestr("canopee-2019.geojson", json.dumps(quartiers))
        referentiels = {"canopee-2019.zip": canopee.getvalue(),
                        "liste-arrondissements.csv": b"Nom officiel,Acronyme\nLachine,LAC\n",
                        "quartierreferencehabitation.geojson": json.dumps(quartiers).encode(),
                        "adresses.csv": (b"ADDR_DE,ADDR_A,ORIENTATION,GENERIQUE,LIEN,SPECIFIQUE,LATITUDE,LONGITUDE\n"
                                         b"12,12,X,boulevard,,Saint-Joseph,45.43001,-73.67\n"),
                        "batiments-municipaux.csv": b"buildingid,address\n3434,12 boulevard Saint-Joseph\n"}
        self.substitute_wget(contenu, sources={**referentiels, "entraves-travaux-en-cours.csv": b"permis\n"})
        self.database = donnees / "infoarbo.duckdb"
        destination = self.root / "publication locale"
        commande = ("just", "--set", "PUBLICATION_DIR", str(destination), "sync-monthly")

        self.command(*commande, f"{actuelle_date}Z")
        reprise = self.command("just", "--set", "PUBLICATION_DIR", str(destination), "sync-montly-retry")
        assert f"arbres-publics-{actuelle_date}Z-" in reprise.stdout
        self.command(*commande, f"{ancienne_date}Z")

        telechargements = (self.root / "telechargements.log").read_text().splitlines()
        assert telechargements == ["arbres-publics.csv"] + list(referentiels) * 3
        assert (donnees / "batiments-municipaux.csv").read_bytes() == referentiels["batiments-municipaux.csv"]
        assert releve.read_bytes() == contenu
        assert archive.read_bytes() == ancienne
        archives = sorted(self.snapshots.glob("arbres-publics-*.csv"))
        assert len(archives) == 2
        assert not (donnees / ".sync-monthly" / "horodatage").exists()
        journal = json.loads((donnees / ".mises-a-jour" / "sources.json").read_text())
        assert journal["sources"]["arbres-publics.csv"]["nombre"] == 1
        assert set(journal["sources"]) == {"arbres-publics.csv", *referentiels}
        assert len(journal["historique"]) == 6
        assert archives[-1].read_bytes() == contenu
        assert self.query("SELECT count(*) FROM captures") == [["2"]]
        assert self.query("SELECT DHP FROM inventaire ORDER BY DHP") == [["30.0"], ["60.0"]]
        assert (destination / "canopee-par-quartier.csv").is_file()
        with (destination / "essences.csv").open(encoding="utf-8", newline="") as fichier:
            [essence] = csv.DictReader(fichier)
        assert essence["Sigle"] == "ACSA"
        assert (destination / "siglenom" / "SigleNom-LAC.pdf").is_file()
        carte = json.loads((destination / "carte-arbres.json").read_text())
        assert [point[5] for point in carte["points"]] == [30]

    def test_analyses_distinguent_genre_essence_et_conservent_les_lacunes(self):
        def releve(*arbres):
            return inventory_csv(*({"ARROND": 24, "ARROND_NOM": "Lachine", "Code_secteur": 12, "Rue": "Saint-Joseph",
                                     "Longitude": -73.67, "Latitude": 45.43, **arbre} for arbre in arbres))

        actuel = releve(
            {"Sigle": " acsask ", "DHP": 90, "Date_Plantation": "2020-04-03"},
            {"Sigle": "ACSA01", "DHP": 30, "Date_Plantation": "2017-01-01"},
            {"Sigle": "ACRU", "DHP": 45, "Date_Plantation": "2010-01-01"},
            {"Sigle": "QURU", "DHP": 100, "Date_Plantation": "2000-01-01"},
            {"Sigle": "QU", "DHP": 80, "Date_Plantation": "2025-01-01"},
            {},
        )
        self.archive("20240101T120000000000000", releve({"Sigle": "ACSA"}, {"Sigle": "ACSA"}))
        self.archive("20240201T120000000000000", actuel)
        self.archive("20240401T120000000000000", actuel)
        self.ingest()
        self.env["INFOARBO_ANALYSES_DEST"] = str(self.root)
        self.command("duckdb", "-readonly", "-batch", "-bail", str(self.database), "-f", str(PROJECT / "analyses.sql"))

        def lire(nom):
            with (self.root / nom).open(encoding="utf-8", newline="") as source:
                return list(csv.DictReader(source))

        [diversite] = lire("diversite-par-arrondissement.csv")
        assert [diversite[c] for c in ("arbres_classes_genre", "nombre_de_genres", "diversite_genres")] == ["5", "2", "1.96"]
        assert [diversite[c] for c in ("arbres_classes_essence", "nombre_d_essences", "diversite_essences")] == ["4", "3", "2.83"]
        [cohorte] = lire("cohortes-plantation.csv")
        assert [cohorte[f"plantes_depuis_{annees}_ans"] for annees in (5, 10, 20)] == ["1", "2", "3"]
        assert cohorte["dates_manquantes"] == cohorte["dates_posterieures_a_la_capture"] == "1"
        assert lire("arbres-par-rue.csv")[0]["grands_arbres"] == "3"
        journal = {ligne["mois"]: ligne for ligne in lire("changements-mensuels.csv")}
        assert journal["2024-02-01"]["variation_arbres"] == "4"
        assert journal["2024-03-01"]["comparaison"] == "Capture manquante"
        assert not journal["2024-04-01"]["variation_arbres"]
        variations = lire("changements-essences-mensuels.csv")
        assert {ligne["essence"]: ligne["variation_arbres"] for ligne in variations} == {"ACRU": "1", "QURU": "1"}


@pytest.mark.parametrize(("nom", "attendu"), (
    ("Quercus\n  rubra", "Quercus rubra"),
    ("0123456789012345678901234567890123", "0123456789012345678901234567890123"),
    ("012345678901234567890123456789012345", "012345678901234567890123456789012…"),
))
def test_siglenom_place_les_noms_sur_une_ligne(nom, attendu):
    essence = ("QURU", nom, nom)
    classeur = siglenom.creer_classeur([essence], [(*essence, 2)], 58)
    for feuille in classeur:
        for cellule in (feuille["B2"], feuille["C2"]):
            assert cellule.value == attendu
            assert cellule.alignment.wrap_text is False
            assert cellule.alignment.shrink_to_fit is True
    classeur.close()


@pytest.mark.parametrize("port", [587, 465])
def test_envoi_siglenom_joint_le_classeur_apres_tls(tmp_path, monkeypatch, port):
    chemin = tmp_path / "SigleNom-CDNNDG.xlsx"
    chemin.write_bytes(b"classeur de test")
    appels = []

    class SMTP:
        def __init__(self, hote, port, *, timeout, **options):
            appels.append((hote, port, timeout, "context" in options))

        def __enter__(self):
            return self

        def __exit__(self, *exception):
            pass

        def starttls(self, *, context):
            appels.append("STARTTLS")

        def login(self, utilisateur, mot_de_passe):
            appels.append((utilisateur, mot_de_passe))

        def send_message(self, message):
            appels.append(message)

    monkeypatch.setattr(siglenom.smtplib, "SMTP", SMTP)
    monkeypatch.setattr(siglenom.smtplib, "SMTP_SSL", SMTP)
    siglenom.envoyer_classeur(chemin, "lecteur@example.net", {
        "INFOARBO_SMTP_HOST": "smtp.example.net",
        "INFOARBO_SMTP_PORT": str(port),
        "INFOARBO_SMTP_FROM": "infoarbo@example.net",
        "INFOARBO_SMTP_USER": "utilisateur",
        "INFOARBO_SMTP_PASSWORD": "secret de test",
    })
    assert appels[:-1] == [
        ("smtp.example.net", port, 30, port == 465),
        *(["STARTTLS"] if port == 587 else []),
        ("utilisateur", "secret de test"),
    ]
    message = appels[-1]
    assert message["To"] == "lecteur@example.net"
    assert message["From"] == "infoarbo@example.net"
    piece_jointe, = message.iter_attachments()
    assert piece_jointe.get_filename() == "SigleNom-CDNNDG.xlsx"
    assert piece_jointe.get_content_type() == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert piece_jointe.get_payload(decode=True) == chemin.read_bytes()
