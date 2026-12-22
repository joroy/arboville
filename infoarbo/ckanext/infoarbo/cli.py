import argparse
from pathlib import Path
import subprocess

from .operations import prendre_capture, publier_catalogue, synchroniser_mensuel, synchroniser_sources


def main():
    parser = argparse.ArgumentParser(prog="infoarbo", description="Capture et publie le relevé arboricole de Montréal.")
    commandes = parser.add_subparsers(dest="commande", required=True)

    snapshot = commandes.add_parser("snapshot", help="Archive une capture horodatée du relevé.")
    sync = commandes.add_parser("sync", help="Synchronise les fichiers sources et enregistre leur état.")
    sync.add_argument("fichier", nargs="?", default="", help="Nom du fichier à synchroniser.")
    sync.add_argument("--urls", type=Path, default=Path("urls.txt"))
    mensuel = commandes.add_parser("sync-monthly", help="Actualise le relevé et republie le catalogue.")
    mensuel.add_argument("--reprise", action="store_true", help="Reprend le dernier horodatage disponible.")
    for commande in (snapshot, mensuel):
        commande.add_argument("capture_utc", nargs="?", default="", help="Horodatage UTC à rejouer.")
        commande.add_argument("--urls", type=Path, default=Path("urls.txt"))

    publier = commandes.add_parser("publier", help="Génère les résultats du catalogue.")
    site = commandes.add_parser("site", help="Lance l’aperçu local du catalogue.")
    site.add_argument("--host", dest="hote", default="127.0.0.1", help="Adresse d’écoute du serveur.")
    site.add_argument("--port", type=int, default=5000)
    site.add_argument("--references", type=Path, default=Path("references"))
    site.add_argument("--certificat", help="Certificat TLS au format PEM.")
    site.add_argument("--cle", help="Clé privée du certificat TLS au format PEM.")
    for commande in (mensuel, publier, site):
        commande.add_argument("--publication", type=Path, default=Path("result/publication"))
    for commande in (snapshot, sync, mensuel, publier, site):
        commande.add_argument("--donnees", type=Path, default=Path("data"))
    args = parser.parse_args()

    try:
        if args.commande == "snapshot":
            print(prendre_capture(args.donnees, args.urls, args.capture_utc))
        elif args.commande == "sync":
            synchroniser_sources(args.donnees, args.urls, args.fichier)
        elif args.commande == "sync-monthly":
            if args.reprise and args.capture_utc:
                mensuel.error("Choisis --reprise ou un horodatage explicite.")
            synchroniser_mensuel(args.donnees, args.urls, args.publication, args.capture_utc, reprendre=args.reprise)
        elif args.commande == "publier":
            print(publier_catalogue(args.donnees, args.publication))
        else:
            from .local import servir_apercu

            if bool(args.certificat) != bool(args.cle):
                site.error("Fournis --certificat et --cle ensemble.")
            tls = (args.certificat, args.cle) if args.certificat else None
            servir_apercu(args.publication, args.donnees, args.references, args.port, hote=args.hote, tls=tls)
    except (OSError, ValueError, subprocess.CalledProcessError) as erreur:
        parser.exit(1, f"{erreur}\n")


if __name__ == "__main__":
    main()
