import argparse
import os
from pathlib import Path
import sqlite3

from .base import initialiser
from .captures import importer_capture


def main(argv=None):
    cli = argparse.ArgumentParser(description="Importer et consulter les captures de TSRadar.")
    cli.add_argument(
        "--base", type=Path, default=os.environ.get("TSRADAR_BASE", "data/tsradar.sqlite3"),
        help="base SQLite de TSRadar (variable TSRADAR_BASE ou data/tsradar.sqlite3)",
    )
    commandes = cli.add_subparsers(dest="commande", required=True)
    commandes.add_parser("init", help="initialiser la base locale")
    importer = commandes.add_parser("importer", help="importer un enregistrement terminé")
    importer.add_argument("audio", type=Path, help="fichier WAV, MP3 ou M4A")
    importer.add_argument("--source", required=True, help="nom de la source radio")
    importer.add_argument("--date", required=True, help="horodatage ISO 8601 avec décalage UTC")
    importer.add_argument("--transcription", type=Path, help="fichier texte UTF-8 à importer")
    importer.add_argument("--modele", default="base", help="modèle Whisper ou son chemin local")
    importer.add_argument("--langue", default="fr", help="langue audio (fr par défaut, auto pour détecter)")
    site = commandes.add_parser("site", help="démarrer l’aperçu web local")
    site.add_argument("--port", type=int, default=5001, choices=range(1, 65536), metavar="PORT")
    args = cli.parse_args(argv)

    try:
        initialiser(args.base)
        if args.commande == "init":
            print(f"Base initialisée dans {args.base}")
        if args.commande == "importer":
            identifiant, creee = importer_capture(
                args.base, args.audio, args.source, args.date, transcription=args.transcription,
                modele=args.modele, langue=None if args.langue == "auto" else args.langue,
            )
            statut = "importée" if creee else "déjà importée"
            print(f"Capture {identifiant} {statut}.")
        if args.commande == "site":
            from .web import creer_app

            creer_app(args.base).run(host="127.0.0.1", port=args.port)
    except (OSError, OverflowError, ValueError, sqlite3.Error) as erreur:
        cli.exit(1, f"tsradar — {erreur}\n")


if __name__ == "__main__":
    main()