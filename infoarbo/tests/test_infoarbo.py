import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import matplotlib.pyplot as plt
import numpy as np

from graphiques import draw_arbres_recenses, read_latest_capture, smooth_dhp


PROJECT = Path(__file__).resolve().parents[1]
COLUMNS = (
    "INV_TYPE EMP_NO ARROND ARROND_NOM Rue Rue_cote No_civique Emplacement "
    "Sigle Essence_latin Essence_fr Essence_ang DHP Date_Releve Date_Plantation "
    "LOCALISATION Localisation_code CODE_PARC NOM_PARC Rue_de Rue_a Distance_pave "
    "Distance_ligne_rue Stationnement_jour Stationnement_heure District "
    "Arbre_remarquable Code_secteur Nom_secteur Coord_X Coord_Y Longitude Latitude"
).split()


def inventory_csv(*rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({"ARROND": 7, "ARROND_NOM": "CDN", "EMP_NO": 1, **row})
    return output.getvalue().encode("utf-8")


class InfoArboTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="infoarbo-test-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        for filename in ("justfile", "schema.sql", "ingest.sql"):
            shutil.copyfile(PROJECT / filename, self.root / filename)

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
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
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

    def substitute_wget(self, content, exit_code=0):
        source = self.root / "source.csv"
        source.write_bytes(content)
        (self.root / "urls.txt").write_text("https://example.invalid/arbres-publics.csv\n")
        self.executable(
            "wget",
            "#!/bin/bash\n"
            "set -eu\n"
            'test "$1 $2 $3 $5 $6" = "-nv -N -P -i urls.txt"\n'
            'mkdir -p "$4"\n'
            'cp source.csv "$4/arbres-publics.csv"\n'
            f"exit {exit_code}\n",
        )

    def test_synchronise_le_csv(self):
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        self.command("just", "sync")
        self.assertEqual((self.root / "data" / "arbres-publics.csv").read_bytes(), content)

    def test_archive_deux_captures_horodatees(self):
        content = inventory_csv({"DHP": 10})
        self.substitute_wget(content)
        for _ in range(2):
            self.command("just", "snapshot")

        archives = sorted(self.snapshots.iterdir())
        self.assertEqual(len(archives), 2)
        checksum = hashlib.sha256(content).hexdigest()
        for archive in archives:
            self.assertRegex(
                archive.name, rf"^arbres-publics-[0-9]{{8}}T[0-9]{{15}}Z-{checksum}\.csv$"
            )
            self.assertEqual(archive.read_bytes(), content)
        self.ingest()
        self.assertEqual(self.query("SELECT count(*) FROM captures"), [["2"]])
        self.assertEqual(self.query("SELECT count(*) FROM inventaire"), [["1"]])

    def test_snapshot_echoue_sans_laisser_de_fichier(self):
        for content, exit_code in (
            (b"DHP\n5\n", 0),
            (inventory_csv(), 0),
            (inventory_csv({"DHP": 5}), 4),
        ):
            with self.subTest(content=content[:20], exit_code=exit_code):
                self.substitute_wget(content, exit_code)
                self.command("just", "snapshot", succeeds=False)
                self.assertEqual(list(self.snapshots.iterdir()), [])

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
            self.assertEqual(
                self.query(
                    "SELECT chemin, timezone('UTC', capture_utc)::DATE, sha256, nb_lignes "
                    "FROM captures ORDER BY chemin"
                ),
                expected_captures,
            )
            self.assertEqual(self.query("SELECT count(*) FROM inventaire"), [["2"]])

    def test_ingestion_rejette_une_archive_invalide_sans_import_partiel(self):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 8}))
        self.ingest()
        for content, checksum, message in (
            (inventory_csv({"DHP": 5}), "0" * 64, "Empreinte SHA-256 invalide"),
            (b"DHP\n5\n", None, "Schéma CSV inattendu"),
            (inventory_csv({"DHP": 5}, {"DHP": "invalide"}), None, "invalide"),
        ):
            with self.subTest(message=message):
                invalid = self.archive("20240102T120000000000000", content, checksum)
                self.assertIn(message, self.ingest(succeeds=False).stderr)
                self.assertEqual(self.query("SELECT nb_lignes FROM captures"), [["1"]])
                self.assertEqual(self.query("SELECT DHP FROM inventaire"), [["8.0"]])
                invalid.unlink()

    def test_arbres_recenses_par_mois_derniere_capture_et_lacune(self):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 5}))
        self.archive("20240201T020000000000000", inventory_csv({"DHP": 5}, {"DHP": 8}))
        self.archive("20240301T120000000000000", inventory_csv({"DHP": 5}))
        self.ingest()
        self.assertEqual(
            self.query(
                "SELECT mois, timezone('UTC', capture_utc)::DATE, nb_arbres "
                "FROM effectifs_mensuels WHERE ARROND = 7 ORDER BY mois"
            ),
            [["2024-01-01", "2024-02-01", "2"], ["2024-02-01", "", ""],
             ["2024-03-01", "2024-03-01", "1"]],
        )

    def test_bilan_annuel_compare_les_derniers_comptages(self):
        for date, count in (
            ("20231231T120000000000000", 1),
            ("20240101T120000000000000", 2),
            ("20250101T020000000000000", 3),
            ("20260101T120000000000000", 4),
        ):
            self.archive(date, inventory_csv(*([{"DHP": 5}] * count)))
        self.ingest()
        self.assertEqual(
            self.query(
                "SELECT annee, timezone('UTC', capture_utc)::DATE, nb_arbres, "
                "timezone('UTC', capture_precedente_utc)::DATE, nb_arbres_precedent, ecart "
                "FROM bilan_annuel WHERE ARROND = 7 ORDER BY annee"
            ),
            [["2023", "2023-12-31", "1", "", "", ""],
             ["2024", "2025-01-01", "3", "2023-12-31", "1", "2"],
             ["2025", "", "", "2025-01-01", "3", ""],
             ["2026", "2026-01-01", "4", "", "", ""]],
        )

    def test_distributions_dhp_bornes_et_valeurs_ecartees(self):
        rows = [{"DHP": dhp} for dhp in (4.99, 5, 9.99, 10, None, 0, -1, "NaN", "inf")]
        rows.append({"ARROND": 8, "ARROND_NOM": "Autre", "DHP": 0})
        self.archive("20240101T120000000000000", inventory_csv(*rows))
        self.ingest()
        self.assertEqual(
            self.query(
                "SELECT ARROND, dhp_min, dhp_max, nb_arbres, dhp_retenus, dhp_ecartes "
                "FROM distributions_dhp ORDER BY ARROND, dhp_min"
            ),
            [["7", "0.0", "5.0", "1", "4", "5"],
             ["7", "5.0", "10.0", "2", "4", "5"],
             ["7", "10.0", "15.0", "1", "4", "5"],
             ["8", "", "", "0", "0", "1"]],
        )

    def test_graphiques_de_la_derniere_capture(self):
        self.archive("20240101T120000000000000", inventory_csv({"DHP": 15}))
        self.archive(
            "20240201T020000000000000",
            inventory_csv(
                {"DHP": 5},
                {"DHP": 20},
                {"DHP": 0},
                {"DHP": 155},
                {"DHP": 155},
                {"ARROND": 8, "ARROND_NOM": "Autre", "DHP": 0},
            ),
        )
        self.ingest()
        capture = read_latest_capture(self.database)
        self.assertEqual(capture["date_capture"], "2024-01-31 à 21:00:00")
        self.assertEqual([row["nb_fiches"] for row in capture["arbres_recenses"]], [5, 1])
        figure = draw_arbres_recenses(capture["arbres_recenses"], capture["date_capture"])
        self.addCleanup(plt.close, figure)
        self.assertTrue(figure.axes[0].get_title(loc="left").startswith("Arbres recensés par arrondissement\n"))
        self.assertEqual(figure.axes[0].get_xlabel(), "Nombre de fiches d’arbres")
        borough_rows = [row for row in capture["distributions"] if row["arrond"] == 7]
        self.assertEqual(
            [(row["debut"], row["nb_fiches"]) for row in borough_rows],
            [(5, 1), (20, 1), (155, 2)],
        )

        destination = self.root / "graphiques"
        self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(destination),
            "--lissage", "8",
        )
        for name in ("arbres-recenses-par-arrondissement.png", "distribution-dhp.png"):
            with (destination / name).open("rb") as image:
                self.assertEqual(image.read(8), b"\x89PNG\r\n\x1a\n")

    def test_graphiques_signale_une_base_sans_capture(self):
        self.ingest()
        destination = self.root / "graphiques"
        result = self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(destination),
            succeeds=False,
        )
        self.assertIn("La base ne contient aucune capture", result.stderr)
        self.assertFalse(destination.exists())

    def test_lissage_etale_les_pics_et_conserve_la_masse(self):
        grid = np.linspace(0, 100, 401)
        bins = [
            {"debut": 0, "fin": 5, "nb_fiches": 1, "retenus": 4},
            {"debut": 20, "fin": 25, "nb_fiches": 3, "retenus": 4},
        ]
        narrow = smooth_dhp(bins, grid, 3)
        wide = smooth_dhp(bins, grid, 8)

        self.assertLess(wide.max(), narrow.max())
        for density in (narrow, wide):
            integral = np.sum((density[:-1] + density[1:]) / 2 * np.diff(grid))
            self.assertAlmostEqual(integral, 100, places=5)
        np.testing.assert_array_equal(smooth_dhp([{"debut": None}], grid, 5), np.zeros_like(grid))

    def test_graphiques_refuse_un_lissage_invalide(self):
        result = self.command(
            sys.executable, str(PROJECT / "graphiques.py"), str(self.database), str(self.root),
            "--lissage", "0", succeeds=False,
        )
        self.assertIn("--lissage attend une largeur finie", result.stderr)

    def test_requetes_du_csv_local(self):
        oak = {"Sigle": "QU", "Essence_latin": "Quercus", "Essence_fr": "Chêne"}
        maple = {"Sigle": "AC", "Essence_latin": "Acer", "Essence_fr": "Érable",
                 "ARROND": 8, "ARROND_NOM": "Autre"}
        (self.root / "data" / "arbres-publics.csv").write_bytes(
            inventory_csv(oak, oak, maple)
        )

        self.assertIn("EMP_NO", self.command("just", "list-champs").stdout)
        for label in ("CDN", "Autre"):
            self.assertIn(label, self.command("just", "list-arrond").stdout)
        by_borough = self.command("just", "count-arbres-par-arrond").stdout
        self.assertRegex(by_borough, r"CDN\s*│\s*2")
        self.assertRegex(by_borough, r"Autre\s*│\s*1")
        self.assertRegex(self.command("just", "count-arbres").stdout, r"│\s*3\s*│")
        self.assertIn("Chêne", self.command("just", "list-essence", "7").stdout)
        export = self.command("just", "list-essence-csv", "7").stdout
        self.assertEqual(
            list(csv.reader(io.StringIO(export))),
            [["Sigle", "Essence_latin", "Essence_fr", "count_star()"],
             ["QU", "Quercus", "Chêne", "2"]],
        )

    def test_export_siglenom_produit_les_deux_csv(self):
        (self.root / "data" / "arbres-publics.csv").write_bytes(inventory_csv(
            {"Sigle": "QU", "Essence_latin": "Quercus", "Essence_fr": "Chêne, rouge"},
            {"Sigle": "AC", "ARROND": 8},
        ))
        result_dir = self.root / "result"
        result_dir.mkdir()
        self.executable(
            "csvcut",
            "#!/usr/bin/env python3\n"
            "import csv, sys\n"
            "assert sys.argv[1:3] == ['-c', '1-3']\n"
            "with open(sys.argv[3], newline='', encoding='utf-8') as source:\n"
            "    csv.writer(sys.stdout).writerows(row[:3] for row in csv.reader(source))\n",
        )
        self.command("just", "siglenom-cdn")
        for filename, expected in (
            ("siglenom_with_count.csv",
             [["Sigle", "Essence_latin", "Essence_fr", "count_star()"],
              ["QU", "Quercus", "Chêne, rouge", "1"]]),
            ("siglenom.csv",
             [["Sigle", "Essence_latin", "Essence_fr"], ["QU", "Quercus", "Chêne, rouge"]]),
        ):
            with (result_dir / filename).open(newline="", encoding="utf-8") as output:
                self.assertEqual(list(csv.reader(output)), expected)
