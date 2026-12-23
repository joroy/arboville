import argparse
import logging
import math
import os
from pathlib import Path
import sqlite3

from .base import initialiser
from .captures import importer_capture
from .requetes311 import synchroniser_requetes
from .sdrtrunk import dossier_enregistrements, lancer_sdrtrunk, profil_sdrtrunk


def options_transcription(commande):
    commande.add_argument("--modele", default="base", help="modèle Whisper ou son chemin local")
    commande.add_argument("--langue", default="fr", help="langue audio (fr par défaut, auto pour détecter)")


def main(argv=None):
    cli = argparse.ArgumentParser(description="Importer et consulter les captures de TSRadar.")
    cli.add_argument(
        "--base", type=Path, default=os.environ.get("TSRADAR_BASE", "data/tsradar.sqlite3"),
        help="base SQLite de TSRadar (variable TSRADAR_BASE ou data/tsradar.sqlite3)",
    )
    commandes = cli.add_subparsers(dest="commande", required=True)
    commandes.add_parser("init", help="initialiser la base locale")
    sync = commandes.add_parser("sync", help="synchroniser les sources de données")
    sync.add_argument("--fichier", type=Path, help="CSV des requêtes 311 à utiliser à la place du portail")
    commandes.add_parser("sync-daily", help="rattraper et actualiser les dernières requêtes 311")
    importer = commandes.add_parser("importer", help="importer un enregistrement terminé")
    importer.add_argument("audio", type=Path, help="fichier WAV, MP3 ou M4A")
    importer.add_argument("--source", required=True, help="nom de la source radio")
    importer.add_argument("--date", required=True, help="horodatage ISO 8601 avec décalage UTC")
    importer.add_argument("--transcription", type=Path, help="fichier texte UTF-8 à importer")
    options_transcription(importer)
    sdrtrunk = commandes.add_parser("sdrtrunk", help="lancer SDRTrunk avec le profil de TSRadar")
    sdrtrunk.add_argument(
        "--lanceur", default=os.environ.get("TSRADAR_SDRTRUNK"),
        help="exécutable SDRTrunk (ou variable TSRADAR_SDRTRUNK)",
    )
    sdrtrunk.add_argument("--profil", type=Path, default=profil_sdrtrunk(), help="répertoire du profil SDRTrunk")
    sdrtrunk.add_argument("--sans-interface", action="store_true", help="démarrer la liste configurée sans fenêtre")
    playlist = commandes.add_parser("playlist-sdrtrunk", help="exporter une liste de lecture P25 avec ses talkgroups")
    playlist.add_argument("--config", type=Path, default=Path("data/collecte.toml"), help="configuration de collecte")
    playlist.add_argument(
        "--sortie", type=Path, default=Path("data/tsradar-sdrtrunk.xml"), help="fichier de liste de lecture à générer",
    )
    surveillance = commandes.add_parser("surveiller", help="importer les captures terminées de SDRTrunk")
    surveillance.add_argument("--config", type=Path, default=Path("data/collecte.toml"), help="filtres de collecte")
    surveillance.add_argument("--dossier", type=Path, default=dossier_enregistrements(), help="dossier des enregistrements")
    surveillance.add_argument("--fuseau", default="UTC", help="fuseau des horodatages dans les noms")
    surveillance.add_argument("--intervalle", type=float, default=3, help="secondes entre les vérifications")
    surveillance.add_argument("--stabilite", type=float, default=5, help="secondes depuis la dernière écriture")
    surveillance.add_argument("--une-fois", action="store_true", help="effectuer une seule vérification")
    surveillance.set_defaults(webhook_url=os.environ.get("TSRADAR_WEBHOOK_URL", ""))
    options_transcription(surveillance)
    commandes.add_parser("broadcastify-verifier", help="vérifier les identifiants du nœud Broadcastify Calls")
    site = commandes.add_parser("site", help="démarrer l’aperçu web local")
    site.add_argument("--port", type=int, default=5001, choices=range(1, 65536), metavar="PORT")
    site.add_argument("--reseau-local", action="store_true", help="écouter sur toutes les interfaces IPv4")
    args = cli.parse_args(argv)

    try:
        if args.commande == "sdrtrunk":
            lancer_sdrtrunk(args.lanceur, args.profil, args.sans_interface)
            return
        if args.commande == "playlist-sdrtrunk":
            from .playlist import exporter_playlist

            exporter_playlist(args.config, args.sortie)
            print(f"Liste de lecture SDRTrunk prête dans {args.sortie.resolve()}.")
            return
        if args.commande == "broadcastify-verifier":
            from .diffusion import verifier_broadcastify

            verifier_broadcastify(
                os.environ.get("TSRADAR_BROADCASTIFY_SYSTEM_ID", ""),
                os.environ.get("TSRADAR_BROADCASTIFY_API_KEY", ""),
            )
            print("Identifiants Broadcastify Calls validés.")
            return
        initialiser(args.base)
        if args.commande == "init":
            print(f"Base initialisée dans {args.base}")
        if args.commande in {"sync", "sync-daily"}:
            nombre = synchroniser_requetes(
                args.base, fichier=getattr(args, "fichier", None), quotidien=args.commande == "sync-daily",
            )
            print(f"Requêtes 311 disponibles dans la base de TSRadar : {nombre}.")
        if args.commande == "importer":
            identifiant, creee = importer_capture(
                args.base, args.audio, args.source, args.date, transcription=args.transcription,
                modele=args.modele, langue=None if args.langue == "auto" else args.langue,
            )
            statut = "importée" if creee else "déjà importée"
            print(f"Capture {identifiant} {statut}.")
        if args.commande == "site":
            from .web import creer_app

            hote = "0.0.0.0" if args.reseau_local else "127.0.0.1"
            app = creer_app(args.base, reseau_local=args.reseau_local)
            app.run(
                host=hote, port=args.port, debug=False, use_reloader=True,
                extra_files=[Path(__file__).with_name("schema.sql")],
            )
        if args.commande == "surveiller":
            from .surveillance import surveiller

            if not math.isfinite(args.intervalle) or args.intervalle <= 0:
                raise ValueError("L’intervalle entre les vérifications doit être positif et fini.")
            if not math.isfinite(args.stabilite) or args.stabilite < 0:
                raise ValueError("Le délai de stabilisation doit être positif ou nul et fini.")
            logging.basicConfig(level=logging.INFO, format="%(message)s")
            surveiller(args.base, args)
    except KeyboardInterrupt:
        cli.exit(130)
    except (OSError, OverflowError, ValueError, sqlite3.Error) as erreur:
        cli.exit(1, f"tsradar — {erreur}\n")


if __name__ == "__main__":
    main()