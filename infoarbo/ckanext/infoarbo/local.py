import argparse
from pathlib import Path

from flask import Flask, redirect, url_for

from .views import creer_routes


def creer_app(resultats, donnees, references):
    app = Flask(__name__)
    dossiers = {"resultats": resultats, "donnees": donnees, "references": references}
    app.register_blueprint(creer_routes(lambda: dossiers))

    @app.get("/")
    def index():
        return redirect(url_for("infoarbo.accueil"))

    return app


def servir_apercu(resultats, donnees, references, port, *, hote="127.0.0.1", tls=None):
    app = creer_app(resultats, donnees, references)
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.run(host=hote, port=port, use_reloader=True, ssl_context=tls)


def main():
    parser = argparse.ArgumentParser(description="Aperçu local du catalogue InfoArbo.")
    parser.add_argument("resultats", type=Path)
    parser.add_argument("donnees", type=Path)
    parser.add_argument("references", type=Path)
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    servir_apercu(args.resultats, args.donnees, args.references, args.port)


if __name__ == "__main__":
    main()
