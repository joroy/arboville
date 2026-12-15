import csv
import os
from pathlib import Path
import sqlite3

from flask import Blueprint, abort, jsonify, redirect, render_template, request, send_file, url_for

from .apercu import lire_apercu
from .catalogue import ANCIENS_NOMS_CDNNDG, MIMES, SECTIONS, catalogue, noms_arrondissements
from .diversite import preparer_graphiques
from . import DHP_DISPLAY_LIMIT, terrain


FICHIERS_DIVERSITE = ("diversite-par-arrondissement.csv", "composition-taxonomique.csv")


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
        return rendu("infoarbo/accueil.html", cadre=cadre, lien=lien,
                     sections=sections, arrondissements=arrondissements,
                     joyplot=joyplot[0] if joyplot else None, cartes_disponibles="carte-arbres.json" in ressources,
                     diversite_disponible=all(nom in ressources for nom in FICHIERS_DIVERSITE))

    @routes.get("/diversite")
    def diversite():
        ressources = catalogue(dossiers())
        try:
            synthese, composition = (ressources[nom][1] for nom in FICHIERS_DIVERSITE)
            graphiques = preparer_graphiques(synthese, composition, request.args.get("arrondissement"),
                                            request.args.get("mesure"))
        except (OSError, UnicodeError, csv.Error, KeyError, ValueError):
            abort(404)
        return rendu("infoarbo/diversite.html", cadre=cadre, lien=lien, titre="Diversité des genres et des essences",
                     graphiques=graphiques)

    @routes.get("/cartes")
    def cartes():
        ressources = catalogue(dossiers())
        if "carte-arbres.json" not in ressources:
            abort(404)
        return rendu("infoarbo/cartes.html", cadre=cadre, lien=lien, titre="Cartes des arbres publics",
                     canopee_disponible="carte-canopee.json" in ressources)

    def index_terrain(chemins):
        resultats = chemins.get("resultats")
        index = Path(resultats) / terrain.INDEX_TERRAIN if resultats else None
        return index if index is not None and index.is_file() else None

    @routes.get("/terrain/suggestions")
    def suggestions_terrain():
        index = index_terrain(dossiers())
        recherche = request.args.get("q", "").strip()[:150]
        try:
            return jsonify(terrain.suggerer(index, recherche) if index is not None else [])
        except sqlite3.Error:
            abort(503)

    @routes.post("/terrain/position")
    def position_terrain():
        position = request.get_json(silent=True)
        if not isinstance(position, dict):
            abort(400)
        lat, lon = position.get("latitude"), position.get("longitude")
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not (-90 <= lat <= 90 and -180 <= lon <= 180)):
            abort(400)
        index = index_terrain(dossiers())
        if index is None:
            abort(503)
        try:
            reference = terrain.reference_position(index, (lat, lon))
        except sqlite3.Error:
            abort(503)
        url = lien("infoarbo.mode_terrain", **reference) + "#destination" if reference else None
        return jsonify(url=url, rayon=terrain.RAYON_POSITION)

    @routes.get("/terrain")
    def mode_terrain():
        fragment = request.args.get("fragment")
        chemins = dossiers()
        index = index_terrain(chemins)
        disponible = index is not None
        recherche = request.args.get("q", "").strip()[:150]
        selection = request.args.get("selection", "")[:85]
        vue = None
        if disponible and (recherche or selection):
            try:
                vue = terrain.rechercher(index, recherche, selection, request.args.get("adresse", type=int))
            except sqlite3.Error:
                abort(503)

        lieu = vue["lieu"] if vue else None
        action = request.args.get("action")
        if action == "entraves" and lieu:
            return redirect(terrain.lien_entraves(lieu))

        point = lieu["coordonnees"] if lieu else None
        distance = None
        if point and fragment != "resultats":
            service = os.getenv("INFOARBO_OSRM_URL") or terrain.OSRM_PUBLIC
            try:
                distance = terrain.distance_routiere(service, point)
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                pass
        if fragment == "trajet":
            return rendu("infoarbo/terrain_trajet.html", vue=vue, depart=terrain.DEPART, distance=distance)

        liens = terrain.liens_navigation(lieu)
        donnees = chemins.get("donnees")
        travaux = None
        if point and donnees:
            try:
                travaux = terrain.entraves_proches(Path(donnees) / terrain.FICHIER_ENTRAVES, point)
            except (OSError, UnicodeError, csv.Error, KeyError):
                pass

        arbre = vue["arbre"] if vue else None
        points_carte = terrain.points_carte(vue)
        for marqueur in points_carte:
            if marqueur["voisin"]:
                marqueur["url"] = lien("infoarbo.mode_terrain", q=recherche, selection=marqueur.pop("selection"),
                                       adresse=vue["adresse_voisine"]) + "#destination"
        if vue and vue["proximite"]:
            points_carte[0]["url"] = lien("infoarbo.mode_terrain", q=recherche,
                                         selection=f"adresse:{vue['adresse_voisine']}") + "#destination"
        gabarit = "terrain_resultats.html" if fragment == "resultats" else "terrain.html"
        return rendu(f"infoarbo/{gabarit}", cadre=cadre, lien=lien, titre="Mode terrain",
                     recherche=recherche, disponible=disponible, vue=vue, liens=liens,
                     points_carte=points_carte, reperes_troncon=terrain.reperes_troncon(arbre) if arbre else (),
                     travaux=travaux, depart=terrain.DEPART, distance=distance, trajet_en_cours=fragment == "resultats",
                     rayon_entraves=terrain.RAYON_ENTRAVES)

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
                     fichier=fichier, apercu=apercu, recherche=recherche, joyplot_interactif=joyplot_interactif,
                     dhp_maximal=DHP_DISPLAY_LIMIT)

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
