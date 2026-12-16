import argparse
from pathlib import Path
import subprocess

from .operations import prendre_capture, publier_catalogue


def main():
    parser = argparse.ArgumentParser(prog="infoarbo", description="Capture et publie le relevé arboricole de Montréal.")
    commandes = parser.add_subparsers(dest="commande", required=True)

    snapshot = commandes.add_parser("snapshot", help="Archive une capture horodatée du relevé.")
    snapshot.add_argument("capture_utc", nargs="?", default="", help="Horodatage UTC à rejouer.")
    snapshot.add_argument("--urls", type=Path, default=Path("urls.txt"))

    publier = commandes.add_parser("publier", help="Génère les résultats du catalogue.")
    site = commandes.add_parser("site", help="Lance l’aperçu local du catalogue.")
    site.add_argument("--host", dest="hote", default="127.0.0.1", help="Adresse d’écoute du serveur.")
    site.add_argument("--port", type=int, default=5000)
    site.add_argument("--references", type=Path, default=Path("references"))
    site.add_argument("--certificat", help="Certificat TLS au format PEM.")
    site.add_argument("--cle", help="Clé privée du certificat TLS au format PEM.")
    for commande in (publier, site):
        commande.add_argument("--publication", type=Path, default=Path("result/publication"))
    for commande in (snapshot, publier, site):
        commande.add_argument("--donnees", type=Path, default=Path("data"))
    args = parser.parse_args()

    try:
        if args.commande == "snapshot":
            print(prendre_capture(args.donnees, args.urls, args.capture_utc))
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
