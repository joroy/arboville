import csv
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from flask import Blueprint, abort, jsonify, redirect, render_template, request, send_file, url_for

from .apercu import lire_apercu
from .cartographie import FICHIER_QUARTIERS
from .catalogue import ANCIENS_NOMS_CDNNDG, CAPTURE, MIMES, SECTIONS, catalogue, noms_arrondissements
from .cours import charger_cours, suggerer_cours, trouver_cour
from .diversite import preparer_graphiques
from . import DHP_DISPLAY_LIMIT, camionnage, mises_a_jour, preferences, terrain


FICHIERS_DIVERSITE = ("diversite-par-arrondissement.csv", "composition-taxonomique.csv")


def version_execution():
    version = os.getenv("INFOARBO_VERSION", "").strip()
    projet = Path(__file__).resolve().parents[2]
    if version or not (projet / "pyproject.toml").is_file():
        return version
    try:
        return subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=projet,
                              capture_output=True, text=True, check=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def creer_routes(dossiers, rendu=render_template, lien=url_for, cadre="infoarbo/local.html"):
    routes = Blueprint("infoarbo", __name__, url_prefix="/infoarbo",
                       static_folder="assets", static_url_path="/assets")
    version = version_execution()

    def page(gabarit, **contexte):
        return rendu(gabarit, version_git=version, **contexte)

    def ressource(nom):
        entree = catalogue(dossiers()).get(ANCIENS_NOMS_CDNNDG.get(nom, nom))
        if entree is None:
            abort(404)
        return entree

    def arrondissements_officiels():
        donnees = dossiers().get("donnees")
        return noms_arrondissements(Path(donnees) / "liste-arrondissements.csv") if donnees else {}

    def options_terrain(arrondissements=None):
        if arrondissements is None:
            arrondissements = arrondissements_officiels()
        return preferences.lire(request.cookies.get(preferences.COOKIE, ""), arrondissements)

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
        return page("infoarbo/accueil.html", cadre=cadre, lien=lien,
                     sections=sections, arrondissements=arrondissements,
                     joyplot=joyplot[0] if joyplot else None, cartes_disponibles="carte-arbres.json" in ressources,
                     diversite_disponible=all(nom in ressources for nom in FICHIERS_DIVERSITE))

    @routes.get("/diversite")
    def diversite():
        ressources = catalogue(dossiers())
        try:
            synthese, composition = (ressources[nom][1] for nom in FICHIERS_DIVERSITE)
            noms = arrondissements_officiels()
            prefere = noms.get(options_terrain(noms)["arrondissement"], "")
            arrondissement = request.args.get("arrondissement")
            if arrondissement is None and prefere:
                with synthese.open(encoding="utf-8-sig", newline="") as fichier:
                    cle = terrain.cle_arrondissement(prefere)
                    arrondissement = next((ligne["arrondissement"] for ligne in csv.DictReader(fichier)
                                           if terrain.cle_arrondissement(ligne["arrondissement"]) == cle), None)
            graphiques = preparer_graphiques(synthese, composition, arrondissement,
                                            request.args.get("mesure"))
        except (OSError, UnicodeError, csv.Error, KeyError, ValueError):
            abort(404)
        return page("infoarbo/diversite.html", cadre=cadre, lien=lien, titre="Diversité des genres et des essences",
                     graphiques=graphiques)

    @routes.get("/cartes")
    def cartes():
        chemins = dossiers()
        ressources = catalogue(chemins)
        if "carte-arbres.json" not in ressources:
            abort(404)
        noms = arrondissements_officiels()
        options = options_terrain(noms)
        index = index_terrain(chemins)
        return page("infoarbo/cartes.html", cadre=cadre, lien=lien, titre="Cartes des arbres publics",
                     canopee_disponible="carte-canopee.json" in ressources, options=options,
                     recherche_disponible=index is not None, cours=charger_cours(chemins, index),
                     fond_carte=preferences.FONDS_CARTE[options["fond_carte"]],
                     arrondissement_prefere=noms.get(options["arrondissement"], ""))

    def index_terrain(chemins):
        resultats = chemins.get("resultats")
        index = Path(resultats) / terrain.INDEX_TERRAIN if resultats else None
        return index if index is not None and index.is_file() else None

    @routes.get("/a-propos")
    def a_propos():
        ressources = catalogue(dossiers())
        nom = max((nom for nom in ressources if CAPTURE.fullmatch(nom)), default=None)
        return page("infoarbo/a_propos.html", cadre=cadre, lien=lien, titre="À propos",
                    capture=ressources[nom][0] if nom else None)

    @routes.get("/mises-a-jour")
    def voir_mises_a_jour():
        journal = mises_a_jour.lire(dossiers().get("donnees"))
        sources = journal["sources"]
        titres = {**mises_a_jour.TITRES, **{nom: nom for nom in sources if nom not in mises_a_jour.TITRES}}

        def date_locale(iso):
            return datetime.fromisoformat(iso).astimezone(terrain.MONTREAL).strftime("%Y-%m-%d à %H h %M")

        return page("infoarbo/mises_a_jour.html", cadre=cadre, lien=lien, titre="Mises à jour des données",
                    titres=titres, sources=sources, historique=journal["historique"], date_locale=date_locale,
                    details=request.args.get("details") == "1")

    @routes.route("/options", methods=["GET", "POST"])
    def anciennes_options():
        return redirect(lien("infoarbo.configurer_preferences", enregistrees=request.args.get("enregistrees")), code=308)

    @routes.route("/preferences", methods=["GET", "POST"])
    def configurer_preferences():
        chemins = dossiers()
        index = index_terrain(chemins)
        cours = charger_cours(chemins, index)
        noms = arrondissements_officiels()
        options = options_terrain(noms)
        erreur = ""
        if request.method == "POST":
            cour = request.form.get("cour", "")
            depart = options["depart"] if cour else request.form.get("depart", "").strip()
            periode = request.form.get("periode", type=int)
            arrondissement = request.form.get("arrondissement", "")
            arbres_proches = (request.form.get("arbres_proches", type=int) if "arbres_proches" in request.form
                             else options["arbres_proches"])
            choix_cours = request.form.getlist("afficher_cours")
            fond_carte = request.form.get("fond_carte", options["fond_carte"])
            options = {"depart": depart, "cour": cour, "periode": periode, "arrondissement": arrondissement,
                       "arbres_proches": arbres_proches, "fond_carte": fond_carte,
                       "afficher_cours": "1" in choix_cours if choix_cours else options["afficher_cours"]}
            adresse = (terrain.resoudre_adresse_depart(index, depart)
                       if not cour and depart != terrain.DEPART and 0 < len(depart) <= 150 else None)
            if cour and not any(site["id"] == cour for site in cours):
                erreur = "Choisis une cour de service dans la liste."
            elif not cour and depart != terrain.DEPART and not adresse:
                erreur = "Indique une adresse civique de départ qui correspond à une seule adresse municipale."
            elif periode is None or not 1 <= periode <= preferences.PERIODE_MAX:
                erreur = f"Choisis une période entre 1 et {preferences.PERIODE_MAX} secondes."
            elif arbres_proches is None or not 1 <= arbres_proches <= preferences.ARBRES_PROCHES_MAX:
                erreur = f"Choisis un nombre d’arbres entre 1 et {preferences.ARBRES_PROCHES_MAX}."
            elif arrondissement and arrondissement not in noms:
                erreur = "Choisis un arrondissement dans la liste."
            elif fond_carte not in preferences.FONDS_CARTE:
                erreur = "Choisis un fond de carte dans la liste."
            else:
                if adresse:
                    options["depart"] = adresse[0]
                reponse = redirect(lien("infoarbo.configurer_preferences", enregistrees=1), code=303)
                reponse.set_cookie(preferences.COOKIE, json.dumps(options), max_age=365 * 24 * 3600,
                                   httponly=True, samesite="Lax", secure=request.is_secure)
                return reponse
        return page("infoarbo/options.html", cadre=cadre, lien=lien, titre="Préférences", options=options,
                     erreur=erreur, enregistrees=request.args.get("enregistrees") == "1",
                     arrondissements=noms, cours=cours, fonds_carte=preferences.FONDS_CARTE,
                     periode_max=preferences.PERIODE_MAX,
                     arbres_proches_max=preferences.ARBRES_PROCHES_MAX)

    @routes.get("/cartes/reperes")
    def reperes_carte():
        chemins = dossiers()
        index = index_terrain(chemins)
        recherche = request.args.get("q", "").strip()[:150]
        selection = request.args.get("selection", "")[:85]
        if recherche and (cour := trouver_cour(charger_cours(chemins, index), recherche)):
            return jsonify([{"id": f"cour:{cour['id']}", "position": cour["position"],
                             "libelle": f"{cour['nom']} · {cour['adresse']}", "arbre": False}] if cour["position"] else [])
        try:
            return jsonify(terrain.reperes_carte(index, recherche, selection, request.args.get("adresse", type=int))
                           if index and (recherche or selection) else [])
        except sqlite3.Error:
            abort(503)

    def zones_camionnage(chemins):
        donnees = chemins.get("donnees")
        return camionnage.charger_zones(Path(donnees) / camionnage.FICHIER_ZONES if donnees else None)

    @routes.get("/transit")
    def mode_transit():
        return redirect(lien("infoarbo.mode_terrain", q=request.args.get("q", "").strip()[:150] or None,
                             selection=request.args.get("selection", "")[:85] or None,
                             adresse=request.args.get("adresse", type=int), camionnage=1))

    def lire_position():
        position = request.get_json(silent=True)
        if not isinstance(position, dict):
            abort(400)
        lat, lon = position.get("latitude"), position.get("longitude")
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not (-90 <= lat <= 90 and -180 <= lon <= 180)):
            abort(400)
        return position, (lat, lon)

    @routes.post("/terrain/camionnage")
    def position_camionnage():
        parametres, point = lire_position()
        chemins = dossiers()
        index = index_terrain(chemins)
        if not index:
            abort(503)
        if not terrain.coordonnees(*point):
            return jsonify(arbres=[], camionnage={"statut": "hors_zone"})
        nombre_arbres = options_terrain()["arbres_proches"]
        try:
            with terrain.ouvrir_index(index) as base:
                empreinte = base.execute("SELECT empreinte FROM metadonnees").fetchone()["empreinte"]
                voisins = terrain.arbres_voisins(base, point)[:nombre_arbres] if parametres.get("gps") is True else []
                arbres = [{"position": (arbre["latitude"], arbre["longitude"]), "arbre": True, "voisin": True,
                           "libelle": f"Emplacement nº {arbre['numero']}" if arbre["numero"] else "Arbre recensé",
                           "etiquette": terrain.etiquette_arbre(arbre),
                           "url": lien("infoarbo.mode_terrain", selection=f"{empreinte}:{arbre['id']}", camionnage=1) + "#destination"}
                          for arbre in voisins]
                indication = camionnage.indication(base, zones_camionnage(chemins), point, parametres.get("zone"))
        except sqlite3.Error:
            abort(503)
        return jsonify(arbres=arbres, camionnage=indication)

    @routes.get("/terrain/suggestions")
    def suggestions_terrain():
        chemins = dossiers()
        index = index_terrain(chemins)
        if index is None:
            return jsonify([])
        recherche = request.args.get("q", "").strip()[:150]
        officielles = request.args.get("type") == "adresse-officielle"
        noms = arrondissements_officiels()
        prefere = noms.get(options_terrain(noms)["arrondissement"], "")
        donnees = chemins.get("donnees")
        quartiers = Path(donnees) / FICHIER_QUARTIERS if donnees and prefere else None
        try:
            cours = [] if officielles else suggerer_cours(charger_cours(chemins, index), recherche, prefere)
            suggestions = terrain.suggerer(index, recherche, officielles_seulement=officielles,
                                           arrondissement_prefere=prefere, quartiers=quartiers)
            return jsonify((cours + suggestions)[:terrain.MAX_SUGGESTIONS])
        except sqlite3.Error:
            abort(503)

    @routes.post("/terrain/position")
    def position_terrain():
        _, point = lire_position()
        index = index_terrain(dossiers())
        if index is None:
            abort(503)
        try:
            reference = terrain.reference_position(index, point)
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
        camionnage_actif = 1 if request.args.get("camionnage") == "1" else None
        options = options_terrain()
        nombre_arbres = options["arbres_proches"]
        cours = charger_cours(chemins, index)
        cour_destination = trouver_cour(cours, recherche) if recherche else None
        vue = None
        if disponible and (recherche or selection):
            try:
                vue = terrain.rechercher(index, recherche, selection, request.args.get("adresse", type=int),
                                         nombre_arbres=nombre_arbres, cour=cour_destination)
            except sqlite3.Error:
                abort(503)

        lieu = vue["lieu"] if vue else None
        action = request.args.get("action")
        if action == "entraves" and lieu:
            return redirect(terrain.lien_entraves(lieu))

        point = lieu["coordonnees"] if lieu else None
        cour = next((site for site in cours if site["id"] == options["cour"]), None)
        depart = f"{cour['adresse']}, Montréal, QC" if cour else options["depart"]
        distance = None
        if point and fragment != "resultats":
            service = os.getenv("INFOARBO_OSRM_URL") or terrain.OSRM_PUBLIC
            try:
                if cour:
                    if cour["position"]:
                        distance = terrain.distance_routiere(service, point, cour["position"])
                elif depart == terrain.DEPART:
                    distance = terrain.distance_routiere(service, point)
                else:
                    adresse = terrain.resoudre_adresse_depart(index, depart)
                    if adresse:
                        distance = terrain.distance_routiere(service, point, adresse[1])
            except (OSError, ValueError, KeyError, TypeError, IndexError, sqlite3.Error):
                pass
        if fragment == "trajet":
            return page("infoarbo/terrain_trajet.html", vue=vue, depart=depart, cour=cour, distance=distance)

        liens = terrain.liens_navigation(lieu, depart)
        donnees = chemins.get("donnees")
        travaux = None
        if point and donnees:
            try:
                travaux = terrain.entraves_proches(Path(donnees) / terrain.FICHIER_ENTRAVES, point)
            except (OSError, UnicodeError, csv.Error, KeyError):
                pass

        arbre = vue["arbre"] if vue else None
        points_carte = terrain.points_carte(vue, nombre_arbres)
        for marqueur in points_carte:
            if marqueur["voisin"]:
                marqueur["url"] = lien("infoarbo.mode_terrain", q=recherche, selection=marqueur.pop("selection"),
                                       adresse=vue["adresse_voisine"], camionnage=camionnage_actif) + "#destination"
        if vue and vue["proximite"]:
            adresse_voisine = vue["adresse_voisine"]
            points_carte[0]["url"] = lien("infoarbo.mode_terrain", q=recherche,
                                         selection=f"adresse:{adresse_voisine}" if adresse_voisine is not None else None,
                                         camionnage=camionnage_actif) + "#destination"
        gabarit = "terrain_resultats.html" if fragment == "resultats" else "terrain.html"
        return page(f"infoarbo/{gabarit}", cadre=cadre, lien=lien, titre="Mode terrain",
                     recherche=recherche, disponible=disponible, vue=vue, liens=liens, periode=options["periode"],
                     camionnage_actif=camionnage_actif, position_destination=point,
                     points_carte=points_carte, cours=cours, afficher_cours=options["afficher_cours"],
                     fond_carte=preferences.FONDS_CARTE[options["fond_carte"]],
                     reperes_troncon=terrain.reperes_troncon(arbre) if arbre else (),
                     travaux=travaux, depart=depart, cour=cour, distance=distance, trajet_en_cours=fragment == "resultats",
                     rayon_entraves=terrain.RAYON_ENTRAVES)

    @routes.get("/ressources/<nom>")
    def consulter(nom):
        fichier, chemin = ressource(nom)
        apercu = None
        recherche = ""
        joyplot_interactif = nom == "distribution-dhp.png" and "distribution-dhp.json" in catalogue(dossiers())
        if fichier.format == "csv":
            numero_page = max(1, request.args.get("page", 1, type=int))
            recherche = request.args.get("q", "").strip()[:200]
            try:
                apercu = lire_apercu(chemin, numero_page, recherche, request.args.get("tri", type=int), request.args.get("ordre"))
            except (FileNotFoundError, PermissionError):
                abort(404)
            except (UnicodeError, csv.Error):
                pass
        return page("infoarbo/ressource.html", cadre=cadre, lien=lien, titre=fichier.titre,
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
