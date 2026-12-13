import csv

from flask import Blueprint, abort, jsonify, render_template, request, send_file, url_for

from .apercu import lire_apercu
from .catalogue import ANCIENS_NOMS_CDNNDG, MIMES, SECTIONS, catalogue, noms_arrondissements


def creer_routes(dossiers, rendu=render_template, lien=url_for, cadre="infoarbo/local.html"):
    routes = Blueprint("infoarbo", __name__, url_prefix="/infoarbo",
                       static_folder="assets", static_url_path="/assets")

    def ressource(nom):
        entree = catalogue(dossiers()).get(ANCIENS_NOMS_CDNNDG.get(nom, nom))
        if entree is None:
            abort(404)
        return entree

    def servir(fichier, chemin, *, telecharger):
        try:
            reponse = send_file(chemin, mimetype=MIMES[fichier.format], as_attachment=telecharger,
                                download_name=fichier.nom, conditional=True, max_age=0)
        except (FileNotFoundError, PermissionError):
            abort(404)
        reponse.headers["X-Content-Type-Options"] = "nosniff"
        return reponse

    @routes.get("/")
    def accueil():
        ressources = catalogue(dossiers())
        par_section = {slug: [] for slug in SECTIONS}
        par_arrondissement = {}
        for fichier, _ in ressources.values():
            if fichier.acronyme:
                par_arrondissement.setdefault(fichier.acronyme, []).append(fichier)
            else:
                par_section[fichier.section].append(fichier)

        referentiel = ressources.get("liste-arrondissements.csv")
        noms = noms_arrondissements(referentiel[1]) if referentiel else {}
        arrondissements = sorted(
            ((acronyme, noms.get(acronyme, acronyme), fichiers) for acronyme, fichiers in par_arrondissement.items()),
            key=lambda groupe: groupe[1].casefold(),
        )
        sections = [(slug, titre, par_section[slug]) for slug, titre in SECTIONS.items()]
        joyplot = ressources.get("distribution-dhp.png")
        return rendu("infoarbo/accueil.html", cadre=cadre, lien=lien, titre="InfoArbo",
                     sections=sections, arrondissements=arrondissements,
                     joyplot=joyplot[0] if joyplot else None, cartes_disponibles="carte-arbres.json" in ressources)

    @routes.get("/cartes")
    def cartes():
        ressources = catalogue(dossiers())
        if "carte-arbres.json" not in ressources:
            abort(404)
        return rendu("infoarbo/cartes.html", cadre=cadre, lien=lien, titre="Cartes des arbres publics",
                     canopee_disponible="carte-canopee.json" in ressources)

    @routes.get("/ressources/<nom>")
    def consulter(nom):
        fichier, chemin = ressource(nom)
        apercu = None
        recherche = ""
        joyplot_interactif = nom == "distribution-dhp.png" and "distribution-dhp.json" in catalogue(dossiers())
        if fichier.format == "csv":
            page = max(1, request.args.get("page", 1, type=int))
            recherche = request.args.get("q", "").strip()[:200]
            try:
                apercu = lire_apercu(chemin, page, recherche, request.args.get("tri", type=int), request.args.get("ordre"))
            except (FileNotFoundError, PermissionError):
                abort(404)
            except (UnicodeError, csv.Error):
                pass
        return rendu("infoarbo/ressource.html", cadre=cadre, lien=lien, titre=fichier.titre,
                     fichier=fichier, apercu=apercu, recherche=recherche, joyplot_interactif=joyplot_interactif)

    @routes.get("/telecharger/<nom>")
    def telecharger(nom):
        fichier, chemin = ressource(nom)
        return servir(fichier, chemin, telecharger=True)

    @routes.get("/image/<nom>")
    def image(nom):
        fichier, chemin = ressource(nom)
        if fichier.format != "png":
            abort(404)
        return servir(fichier, chemin, telecharger=False)

    @routes.get("/pdf/<nom>")
    def pdf(nom):
        fichier, chemin = ressource(nom)
        if fichier.format != "pdf":
            abort(404)
        return servir(fichier, chemin, telecharger=False)

    @routes.get("/catalogue.json")
    def inventaire():
        return jsonify(ressources=[
            {
                "nom": nom, "titre": fichier.titre, "section": fichier.section,
                "format": fichier.format, "description": fichier.description,
                "vue": lien("infoarbo.consulter", nom=nom),
                "telechargement": lien("infoarbo.telecharger", nom=nom),
            }
            for nom, (fichier, _) in catalogue(dossiers()).items()
        ])

    return routes
