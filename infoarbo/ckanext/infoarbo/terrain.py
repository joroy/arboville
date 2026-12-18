from contextlib import closing, contextmanager, nullcontext
import csv
from datetime import datetime, timezone
from difflib import SequenceMatcher
from fcntl import LOCK_EX, LOCK_NB, flock
from functools import lru_cache
from itertools import chain
import json
from math import cos, hypot, isfinite, radians
import os
from pathlib import Path
import re
import sqlite3
from tempfile import gettempdir
from time import monotonic, sleep
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from shapely import intersects_xy, make_valid, prepare, union_all
from shapely.errors import ShapelyError
from shapely.geometry import shape

from .apercu import normaliser


INDEX_TERRAIN = ".terrain.sqlite3"
FICHIER_ENTRAVES = "entraves-travaux-en-cours.csv"
FICHIER_IMPACTS = "impacts-entraves-travaux-en-cours.csv"
JOURS_ENTRAVES = (
    ("mon", "lundi"), ("tue", "mardi"), ("wed", "mercredi"), ("thu", "jeudi"),
    ("fri", "vendredi"), ("sat", "samedi"), ("sun", "dimanche"),
)
CHAMPS_IMPACTS = (
    ("streetimpacttype", "Chaussée"),
    ("sidewalk_blockedtype", "Trottoir"),
    ("backsidewalk_blockedtype", "Autre trottoir"),
    ("bikepath_blockedtype", "Voie cyclable"),
    ("reservedlane_blockedtype", "Voie réservée"),
    ("stmimpact_blockedtype", "STM"),
    ("otherproviderimpact_blockedtype", "Autre transporteur"),
)
MONTREAL = ZoneInfo("America/Toronto")
DEPART = "6960 avenue Darlington, Montréal, QC"
COORDONNEES_DEPART = (45.510334, -73.632465)
OSRM_PUBLIC = "https://routing.openstreetmap.de/routed-car"
SITE_ENTRAVES = "https://montreal.ca/entraves-travaux"
RAYON_ARBRES = 50
ARBRES_PROCHES_PAR_DEFAUT = 10
RAYON_POSITION = 300
RAYON_ENTRAVES = 300
MAX_RESULTATS = 24
MAX_SUGGESTIONS = 8
CHAMPS_ARBRE = (
    "numero", "type_releve", "arrondissement", "rue", "civique", "cote", "emplacement", "localisation", "repere",
    "rue_de", "rue_a", "parc", "code_parc", "secteur", "sigle", "essence", "latin", "dhp", "releve", "plantation", "distance_pave",
    "distance_rue", "stationnement_jour", "stationnement_heure", "remarquable",
)
GENERIQUE = re.compile(
    r"^(?:rue|avenue|ave?|boulevard|boul|blvd|chemin|ch|place|pl|croissant|cres|allee|route|"
    r"autoroute|terrasse|carre|montee|impasse|cours|promenade|ruelle|square) "
)
SUFFIXE_VOIE_TRONCON = re.compile(
    r"\s+(?:rue|avenue?|boule(?:vard)?|chemin?|place|ruelle?|terra(?:sse)?|autor(?:oute)?)"
    r"(?:\s+(de la|de l['’]|de|du|des|d['’]|l['’]))?(\s+\([^()]+\))?$",
    re.IGNORECASE,
)
PARTICULE = re.compile(r"^(?:de la |de l |de |du |des |d |l )")
VILLE = re.compile(r"\s+montreal(?:\s+(?:qc|quebec|canada))*$")
ORIENTATIONS = {"e": "est", "o": "ouest", "w": "ouest", "n": "nord", "s": "sud"}
NUMERO_EMPLACEMENT = re.compile(r"#?\s*([0-9]{1,18})")
ADRESSE_CIVIQUE = re.compile(r"([0-9]{1,7}[a-zA-Z]?)[\s,]+(.+)")
CIVIQUE_OFFICIEL = """
    cle_debut = :numero OR cle_fin = :numero
    OR (:rang BETWEEN debut AND fin AND debut % 2 = fin % 2 AND debut % 2 = :rang % 2)
"""


def cle_civique(texte):
    return texte.strip().lstrip("0").casefold()


def cle_rue_complete(texte):
    nettoye = " ".join(re.findall(r"[a-z0-9]+", normaliser(texte)))
    return VILLE.sub("", nettoye)


def cle_rue(texte):
    nettoye = cle_rue_complete(texte)
    nettoye = PARTICULE.sub("", GENERIQUE.sub("", nettoye))
    nom, _, fin = nettoye.rpartition(" ")
    return f"{nom} {ORIENTATIONS[fin]}" if nom and fin in ORIENTATIONS else nettoye


def reperes_troncon(arbre):
    rues = []
    for nom in (arbre["rue_de"], arbre["rue_a"]):
        suffixe = SUFFIXE_VOIE_TRONCON.search(nom)
        if suffixe:
            particule, repere = suffixe.groups(default="")
            if particule and not particule.endswith(("'", "’")):
                particule += " "
            nom = f"{particule}{nom[:suffixe.start()]}{repere}"
        if nom and nom not in rues:
            rues.append(nom)
    return sorted(rues, key=str.casefold)


def coordonnees(latitude, longitude):
    try:
        lat, lon = float(latitude), float(longitude)
    except (ValueError, TypeError):
        return None
    if 44 <= lat <= 47 and -75 <= lon <= -72:
        return lat, lon
    return None


def rang_civique(numero):
    correspondance = re.match(r"[0-9]{1,7}", numero)
    return int(correspondance[0]) if correspondance else None


def lire_adresses(chemin):
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        for ligne in csv.DictReader(source):
            numero = ligne["ADDR_DE"].strip()
            fin = ligne["ADDR_A"].strip()
            orientation = ORIENTATIONS.get(ligne["ORIENTATION"].casefold(), "")
            generique = ligne["GENERIQUE"].strip()
            lien, nom = ligne["LIEN"].strip(), ligne["SPECIFIQUE"].strip()
            nom = lien + ("" if lien.endswith("'") or not lien else " ") + nom
            rue = " ".join(partie for partie in (generique, nom, orientation) if partie)
            point = coordonnees(ligne["LATITUDE"], ligne["LONGITUDE"])
            if point and numero and nom:
                debut_rang, fin_rang = rang_civique(numero), rang_civique(fin)
                yield (cle_rue(rue), cle_civique(numero), cle_civique(fin), debut_rang, fin_rang,
                       numero if not fin or fin == numero else f"{numero}–{fin}", rue, *point)


def produire_index(arbres, adresses, chemin):
    colonnes = ", ".join(CHAMPS_ARBRE)
    with closing(sqlite3.connect(chemin)) as base, base:
        base.executescript(f"""
            CREATE TABLE metadonnees (empreinte TEXT, capture TEXT);
            CREATE TABLE arbres ({colonnes}, cle_rue TEXT, cle_civique TEXT, latitude REAL, longitude REAL);
            CREATE TABLE adresses (
                cle_rue TEXT, cle_debut TEXT, cle_fin TEXT, debut INTEGER, fin INTEGER,
                civique TEXT, rue TEXT, latitude REAL, longitude REAL
            );
        """)
        with arbres.open(encoding="utf-8", newline="") as source:
            lecteur = csv.DictReader(source)
            premiere = next(lecteur)

            def lignes():
                for ligne in chain((premiere,), lecteur):
                    arbre = [ligne[champ].strip() for champ in CHAMPS_ARBRE]
                    point = coordonnees(ligne["latitude"], ligne["longitude"]) or (None, None)
                    yield (*arbre, cle_rue(ligne["rue"]), cle_civique(ligne["civique"]), *point)

            base.execute("INSERT INTO metadonnees VALUES (?, ?)", (premiere["sha256"], premiere["capture"]))
            base.executemany(f"INSERT INTO arbres VALUES ({', '.join('?' for _ in range(len(CHAMPS_ARBRE) + 4))})",
                             lignes())
        if adresses.is_file():
            base.executemany("INSERT INTO adresses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", lire_adresses(adresses))
        base.execute("CREATE INDEX arbres_numero ON arbres (numero)")
        base.execute("CREATE INDEX arbres_adresse ON arbres (cle_rue, cle_civique)")
        base.execute("CREATE INDEX arbres_civique ON arbres (cle_civique, rue, cle_rue)")
        base.execute("CREATE INDEX arbres_latitude ON arbres (latitude)")
        base.execute("CREATE INDEX adresses_rue ON adresses (cle_rue)")
        base.execute("CREATE INDEX adresses_civique ON adresses (cle_debut, rue, cle_rue)")
        base.execute("CREATE INDEX adresses_latitude ON adresses (latitude)")


def ouvrir_index(chemin):
    base = sqlite3.connect(chemin.resolve().as_uri() + "?mode=ro", uri=True)
    base.row_factory = sqlite3.Row
    return closing(base)


def adresses_exactes(base, numero, rue, adresse_prioritaire=None):
    return adresses_civiques(base, cle_civique(numero), "cle_rue = :rue", {"rue": cle_rue(rue)}, adresse_prioritaire)


def adresses_civiques(base, numero, filtre_rue, parametres, adresse_prioritaire):
    return base.execute(f"""
        SELECT rowid AS id, civique, rue, latitude, longitude FROM adresses
        WHERE ({filtre_rue}) AND ({CIVIQUE_OFFICIEL})
        ORDER BY (rowid IS NOT :priorite), rue, civique, id LIMIT :limite
    """, {**parametres, "numero": numero, "rang": rang_civique(numero) if numero.isdecimal() else None,
          "limite": MAX_RESULTATS, "priorite": adresse_prioritaire}).fetchall()


def suggerer_emplacements(base, prefixe):
    return base.execute("""
        SELECT numero AS valeur, MAX(est_prefere(arrondissement)) AS prefere FROM arbres
        WHERE numero >= ? AND numero < ?
        GROUP BY numero ORDER BY prefere DESC, numero LIMIT ?
    """, (prefixe, prefixe + "\uffff", MAX_SUGGESTIONS)).fetchall()


def suggerer_adresses(base, numero, rue, limite, *, officielles_seulement=False, rue_exacte=False):
    filtre_rue = "cle_rue >= :rue AND cle_rue < :fin_rue" if rue else "cle_rue <> ''"
    if rue_exacte:
        filtre_rue = "cle_rue = :rue"
    filtre_civique = "cle_debut <> '' AND cle_debut >= :numero AND cle_debut < :fin_numero"
    civique = "cle_debut"
    if rue and numero:
        filtre_civique = f"({filtre_civique}) OR ({CIVIQUE_OFFICIEL})"
        civique = f"CASE WHEN {CIVIQUE_OFFICIEL} THEN :numero ELSE cle_debut END"

    return base.execute(f"""
        WITH officielles AS (
            SELECT {civique} AS numero, rue, cle_rue, MAX(est_prefere(longitude, latitude)) AS prefere
            FROM adresses WHERE {filtre_rue} AND ({filtre_civique})
            GROUP BY numero, rue, cle_rue
        ), propositions AS (
            SELECT numero, rue, 0 AS source, prefere FROM officielles
            UNION ALL
            SELECT arbre.cle_civique, arbre.rue, 1, MAX(est_prefere(arbre.arrondissement))
            FROM arbres AS arbre
            WHERE NOT :officielles_seulement AND {filtre_rue}
                AND arbre.cle_civique <> '' AND arbre.cle_civique >= :numero AND arbre.cle_civique < :fin_numero
                AND NOT EXISTS (
                    SELECT 1 FROM officielles
                    WHERE officielles.numero = arbre.cle_civique AND officielles.cle_rue = arbre.cle_rue
                )
            GROUP BY arbre.cle_civique, arbre.rue
        )
        SELECT numero || ' ' || rue AS valeur, prefere FROM propositions
        ORDER BY prefere DESC, numero <> :numero, source, length(numero), numero, rue LIMIT :limite
    """, {"rue": rue, "fin_rue": rue + "\uffff", "numero": numero, "fin_numero": numero + "\uffff",
          "rang": rang_civique(numero) if numero.isdecimal() else None, "limite": limite,
          "officielles_seulement": officielles_seulement}).fetchall()


@lru_cache(maxsize=8)
def lire_limites_arrondissement(chemin, modification, taille, arrondissement):
    source = json.loads(chemin.read_text(encoding="utf-8-sig"))
    geometrie = union_all([
        make_valid(shape(feature["geometry"])) for feature in source["features"]
        if feature["properties"].get("nom_arr")
        and cle_arrondissement(feature["properties"]["nom_arr"]) == arrondissement
    ])
    prepare(geometrie)
    return geometrie


def limites_arrondissement(chemin, arrondissement):
    if chemin is not None:
        try:
            statut = chemin.stat()
            return lire_limites_arrondissement(chemin, statut.st_mtime_ns, statut.st_size, arrondissement)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ShapelyError):
            pass
    return None


def formater_suggestions(adresses, emplacements=()):
    suggestions = []
    for prefere in (True, False):
        places = MAX_SUGGESTIONS - len(suggestions)
        adresses_groupe = [ligne["valeur"] for ligne in adresses if bool(ligne["prefere"]) == prefere]
        emplacements_groupe = [ligne["valeur"] for ligne in emplacements if bool(ligne["prefere"]) == prefere]
        # Garde des places pour les deux types quand ils se trouvent dans le même groupe.
        adresses_groupe = adresses_groupe[:places - min(len(emplacements_groupe), places // 2)]
        suggestions.extend({"valeur": adresse, "libelle": adresse} for adresse in adresses_groupe)
        suggestions.extend({"valeur": numero, "libelle": f"Emplacement nº {numero}"}
                           for numero in emplacements_groupe[:MAX_SUGGESTIONS - len(suggestions)])
    return suggestions


@lru_cache(maxsize=8)
def cles_rues(chemin, identite, officielles_seulement):
    with ouvrir_index(chemin) as base:
        requete = "SELECT DISTINCT cle_rue FROM adresses WHERE cle_rue <> ''"
        if not officielles_seulement:
            requete += " UNION SELECT DISTINCT cle_rue FROM arbres WHERE cle_rue <> ''"
        return tuple(ligne[0] for ligne in base.execute(requete))


def rues_approximatives(chemin, rue, officielles_seulement):
    statut = chemin.stat()
    identite = (statut.st_ino, statut.st_mtime_ns, statut.st_size)
    correspondances = []
    for cle in cles_rues(chemin, identite, officielles_seulement):
        if len(cle) < len(rue) - 1 or cle.startswith(rue):
            continue
        fragments = [cle[mot.start():] for mot in re.finditer(r"\S+", cle)]
        scores = (SequenceMatcher(None, rue, fragment[:len(rue) + ecart]).ratio()
                  for fragment in fragments if len(fragment) >= len(rue) - 1 for ecart in (-1, 0, 1))
        score = max(scores, default=0)
        if score >= 0.8:
            correspondances.append((score, cle))
    return [cle for _, cle in sorted(correspondances, key=lambda paire: (-paire[0], paire[1]))[:MAX_SUGGESTIONS]]


def rechercher_civique(chemin, base, numero, rue, adresse_prioritaire=None, *, officielles_seulement=False):
    numero, cle = cle_civique(numero), cle_rue(rue)

    def correspondances(filtre_rue, parametres):
        adresses = adresses_civiques(base, numero, filtre_rue, parametres, adresse_prioritaire)
        arbres = []
        if not officielles_seulement:
            arbres = base.execute(f"""
                SELECT rowid AS id, * FROM arbres
                WHERE ({filtre_rue}) AND cle_civique = :numero ORDER BY id LIMIT :limite
            """, {**parametres, "numero": numero, "limite": MAX_RESULTATS + 1}).fetchall()
        return arbres, adresses

    if not numero or not cle:
        return [], []
    arbres, adresses = correspondances("cle_rue = :rue", {"rue": cle})
    if arbres or adresses or len(cle) < 2:
        return arbres, adresses
    arbres, adresses = correspondances("cle_rue >= :rue AND cle_rue < :fin_rue", {"rue": cle, "fin_rue": cle + "\uffff"})
    if arbres or adresses or len(cle) < 4:
        return arbres, adresses

    cles = rues_approximatives(chemin, cle, officielles_seulement)
    if not cles:
        return [], []
    parametres = {f"rue{i}": candidate for i, candidate in enumerate(cles)}
    variables = ", ".join(f":{nom}" for nom in parametres)
    return correspondances(f"cle_rue IN ({variables})", parametres)


def suggerer(chemin, recherche, *, officielles_seulement=False, arrondissement_prefere="", quartiers=None):
    emplacement = NUMERO_EMPLACEMENT.fullmatch(recherche)
    if len(recherche) < 2:
        return []
    prefere = cle_arrondissement(arrondissement_prefere)
    limites = limites_arrondissement(quartiers, prefere)
    with ouvrir_index(chemin) as base:
        base.create_function("est_prefere", 1, lambda nom: bool(prefere and cle_arrondissement(nom) == prefere))
        base.create_function("est_prefere", 2, lambda lon, lat: limites is not None and bool(intersects_xy(limites, lon, lat)))
        if emplacement and len(emplacement[1]) >= 2:
            numero = str(int(emplacement[1]))
            emplacements = [] if officielles_seulement else suggerer_emplacements(base, numero)
            adresses = []
            if not recherche.startswith("#") and len(numero) <= 7:
                adresses = suggerer_adresses(base, numero, "", MAX_SUGGESTIONS, officielles_seulement=officielles_seulement)
            return formater_suggestions(adresses, emplacements)

        adresse = ADRESSE_CIVIQUE.fullmatch(recherche)
        numero, rue = (cle_civique(adresse[1]), cle_rue(adresse[2])) if adresse else ("", cle_rue(recherche))
        if (adresse and not numero) or recherche.startswith("#") or len(rue) < 2 or not re.search("[a-z]", rue):
            return []
        options = suggerer_adresses(base, numero, rue, MAX_SUGGESTIONS, officielles_seulement=officielles_seulement)
        if not options and len(rue) >= 4:
            for cle in rues_approximatives(chemin, rue, officielles_seulement):
                options.extend(suggerer_adresses(base, numero, cle, MAX_SUGGESTIONS,
                                                 officielles_seulement=officielles_seulement, rue_exacte=True))
        return formater_suggestions(options)


def facteur_longitude(latitude):
    return 111_320 * cos(radians(latitude))


def distance_metres(point, lat, lon):
    return hypot(111_320 * (point[0] - lat), facteur_longitude(point[0]) * (point[1] - lon))


def bornes_proximite(point, rayon):
    lat, lon = point
    delta_lat = rayon / 111_320
    delta_lon = rayon / facteur_longitude(lat)
    return lat - delta_lat, lat + delta_lat, lon - delta_lon, lon + delta_lon


def reference_position(chemin, point):
    if not coordonnees(*point):
        return None
    bornes = bornes_proximite(point, RAYON_POSITION)
    with ouvrir_index(chemin) as base:
        candidats = base.execute("""
            SELECT rowid AS id, civique, rue, latitude, longitude, 0 AS priorite FROM adresses
            WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?
            UNION ALL
            SELECT rowid, '', '', latitude, longitude, 1 FROM arbres
            WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?
        """, (*bornes, *bornes))
        reperes = ((distance_metres(point, ligne["latitude"], ligne["longitude"]), ligne["priorite"], ligne["id"], ligne)
                   for ligne in candidats)
        plus_proche = min(reperes, key=lambda candidat: candidat[:3], default=None)
        if plus_proche is None or plus_proche[0] > RAYON_POSITION:
            return None

        _, priorite, identifiant, ligne = plus_proche
        if priorite == 0:
            debut = ligne["civique"].split("–", 1)[0]
            return {"q": f"{debut} {ligne['rue']}", "selection": f"adresse:{identifiant}"}
        empreinte = base.execute("SELECT empreinte FROM metadonnees").fetchone()["empreinte"]
        return {"selection": f"{empreinte}:{identifiant}"}


def arbres_voisins(base, point):
    candidats = base.execute("""
        SELECT rowid AS id, * FROM arbres
        WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?
    """, bornes_proximite(point, RAYON_ARBRES))
    voisins = []
    for ligne in candidats:
        distance = distance_metres(point, ligne["latitude"], ligne["longitude"])
        if distance < RAYON_ARBRES:
            voisins.append((distance, dict(ligne)))
    voisins.sort(key=lambda paire: (paire[0], paire[1]["id"]))
    return [{**arbre, "distance": int(distance)} for distance, arbre in voisins]


def rechercher(chemin, recherche, selection, adresse_id=None, *, nombre_arbres=ARBRES_PROCHES_PAR_DEFAUT, cour=None):
    with ouvrir_index(chemin) as base:
        meta = base.execute("SELECT empreinte, capture FROM metadonnees").fetchone()
        arbres, adresses, voisins = [], [], []
        correspondance = NUMERO_EMPLACEMENT.fullmatch(recherche)
        selection_directe = re.fullmatch(rf"{re.escape(meta['empreinte'])}:([0-9]+)", selection) if not recherche else None
        if selection_directe:
            arbres = base.execute("SELECT rowid AS id, * FROM arbres WHERE rowid = ?", (selection_directe[1],)).fetchall()
        elif correspondance:
            arbres = base.execute("""
                SELECT rowid AS id, * FROM arbres WHERE numero = ? ORDER BY id LIMIT ?
            """, (str(int(correspondance[1])), MAX_RESULTATS + 1)).fetchall()
        else:
            adresse = ADRESSE_CIVIQUE.fullmatch(recherche)
            if adresse:
                choix_adresse = re.fullmatch(r"adresse:([0-9]{1,19})", selection)
                arbres, adresses = rechercher_civique(chemin, base, *adresse.groups(),
                                                       choix_adresse[1] if choix_adresse else adresse_id)
        adresse_choisie = next((adresse for adresse in adresses if f"adresse:{adresse['id']}" == selection), None)
        adresse_reference = adresse_choisie or next((adresse for adresse in adresses if adresse["id"] == adresse_id), None)
        if cour:
            civique, _, rue = cour["adresse"].partition(" ")
            lat, lon = cour["position"] or (None, None)
            adresse_reference = {"id": None, "civique": civique, "rue": rue, "latitude": lat, "longitude": lon,
                                 "cour": cour["nom"], "indicatif": cour["indicatif"], "arrondissement": cour["arrondissement"]}
        elif adresse_reference is None and len(adresses) == 1:
            adresse_reference = adresses[0]
        if adresse_reference is not None:
            adresse_reference = dict(adresse_reference)
            point = coordonnees(adresse_reference["latitude"], adresse_reference["longitude"])
            if point:
                voisins = arbres_voisins(base, point)

        ids_voisins = {arbre["id"] for arbre in voisins}
        arbres_exacts = [dict(arbre) for arbre in arbres[:MAX_RESULTATS]]
        arbres_directs = [arbre for arbre in arbres_exacts if arbre["id"] not in ids_voisins]
        arbre_choisi = next((arbre for arbre in chain(voisins, arbres_directs)
                             if f"{meta['empreinte']}:{arbre['id']}" == selection), None)
        arbre_auto = arbre_choisi is None and bool(voisins)
        if arbre_auto:
            arbre_choisi = voisins[0]
        elif arbre_choisi is None and len(arbres) == 1 and len(adresses) <= 1 and adresse_choisie is None:
            arbre_choisi = arbres_exacts[0]

        lieu = arbre_choisi
        if adresse_reference and (arbre_auto or arbre_choisi is None):
            lieu = dict(adresse_reference)
        if lieu:
            point = coordonnees(lieu["latitude"], lieu["longitude"])
            if point is None and lieu["rue"] and lieu["civique"]:
                reperes = adresses_exactes(base, lieu["civique"], lieu["rue"])
                if len(reperes) == 1:
                    point = reperes[0]["latitude"], reperes[0]["longitude"]
                    lieu["coordonnees_adresse"] = True
            lieu["coordonnees"] = point

        proximite = {"adresse": adresse_reference, "arbres": voisins[:nombre_arbres]} if voisins else None

        return {"capture": meta["capture"], "empreinte": meta["empreinte"],
                "adresse_voisine": adresse_reference["id"] if adresse_reference else None,
                "lieu": lieu, "arbre": arbre_choisi, "arbre_auto": arbre_auto, "arbres": arbres_directs,
                "adresses": [dict(adresse) for adresse in adresses],
                "proximite": proximite, "limite": len(arbres) > MAX_RESULTATS}


def resoudre_adresse_depart(chemin, adresse):
    correspondance = ADRESSE_CIVIQUE.fullmatch(adresse)
    if chemin and correspondance:
        numero, rue = correspondance.groups()
        with ouvrir_index(chemin) as base:
            _, adresses = rechercher_civique(chemin, base, numero, rue, officielles_seulement=True)
        cle = cle_rue_complete(rue)
        correspondances = [lieu for lieu in adresses if cle_rue_complete(lieu["rue"]) == cle]
        candidats = correspondances or adresses
        points = {(lieu["latitude"], lieu["longitude"]) for lieu in candidats}
        if len(points) == 1:
            return f"{cle_civique(numero)} {candidats[0]['rue']}", points.pop()
    return None


def identifiant_repere(vue, lieu):
    return f"{vue['empreinte']}:{lieu['id']}" if "numero" in lieu else f"adresse:{lieu['id']}"


def reperes_carte(chemin, recherche, selection="", adresse_id=None):
    vue = rechercher(chemin, recherche, selection, adresse_id)
    candidats = [*vue["adresses"], *vue["arbres"]]
    lieu = vue["lieu"]
    if lieu and (not vue["adresses"] or identifiant_repere(vue, lieu) == selection):
        candidats = [lieu]
    reperes = []
    correspondances_adresse = []
    cle_recherche = normaliser(recherche)
    for lieu in candidats:
        position = lieu.get("coordonnees") or coordonnees(lieu["latitude"], lieu["longitude"])
        if position is None:
            continue
        adresse = " ".join(partie for partie in (lieu["civique"], lieu["rue"]) if partie)
        arbre = "numero" in lieu
        if arbre:
            nom = lieu["essence"] or lieu["latin"] or "Arbre recensé"
            libelle = " · ".join(filter(None, (nom, f"nº {lieu['numero']}" if lieu["numero"] else "",
                                                adresse or lieu["parc"], lieu["arrondissement"])))
        else:
            libelle = adresse
        repere = {"id": identifiant_repere(vue, lieu), "position": position, "libelle": libelle, "arbre": arbre}
        reperes.append(repere)
        if not arbre and normaliser(libelle) == cle_recherche:
            correspondances_adresse.append(repere)
    return correspondances_adresse or reperes


def cle_arrondissement(nom):
    return re.sub(r"[\W_]", "", normaliser(nom))


def liens_navigation(lieu, depart=DEPART):
    if not lieu:
        return {}
    point = lieu["coordonnees"]
    adresse = f"{lieu['civique']} {lieu['rue']}, Montréal, QC" if lieu["civique"] and lieu["rue"] else None
    if not point and not adresse:
        return {}
    destination = adresse or f"{point[0]:.6f},{point[1]:.6f}"
    cartes = "https://www.google.com/maps/"
    resultat = {"trajet": cartes + "dir/?" + urlencode({
        "api": 1, "origin": depart, "destination": destination, "travelmode": "driving",
    })}
    if point:
        repere = f"{point[0]:.6f},{point[1]:.6f}"
        resultat["panorama"] = cartes + "@?" + urlencode({"api": 1, "map_action": "pano", "viewpoint": repere})
    return resultat


def points_carte(vue, nombre_arbres=ARBRES_PROCHES_PAR_DEFAUT):
    if not vue:
        return []
    lieu, proximite, arbre = vue["lieu"], vue["proximite"], vue["arbre"]
    id_selection = arbre["id"] if arbre and (proximite or vue["adresse_voisine"] is not None) else None
    if proximite:
        voisins = proximite["arbres"][:nombre_arbres]
        if (arbre and arbre.get("coordonnees") and not arbre.get("coordonnees_adresse")
                and all(voisin["id"] != arbre["id"] for voisin in voisins)):
            voisins = [*voisins[:nombre_arbres - 1], arbre]
        lieux = [proximite["adresse"], *voisins]
    else:
        lieux = [lieu] if lieu else [*vue["adresses"], *vue["arbres"]]
    points = []
    arbres_affiches = 0
    for entree in lieux:
        point = entree.get("coordonnees") or coordonnees(entree["latitude"], entree["longitude"])
        if point:
            est_un_arbre = "numero" in entree
            if est_un_arbre and arbres_affiches >= nombre_arbres:
                continue
            arbres_affiches += est_un_arbre
            selectionne = est_un_arbre and entree["id"] == id_selection and not entree.get("coordonnees_adresse")
            adresse = " ".join(partie for partie in (entree["civique"], entree["rue"]) if partie)
            libelle = entree.get("cour") or adresse or entree.get("parc")
            if selectionne:
                libelle = f"Arbre sélectionné · {libelle}" if libelle else "Arbre sélectionné"
            elif not libelle:
                libelle = "Arbre recensé"
            if entree.get("numero"):
                libelle += f" · nº {entree['numero']}"
            voisin = "distance" in entree
            marqueur = {"position": point, "libelle": libelle, "arbre": est_un_arbre,
                        "voisin": voisin, "selectionne": selectionne}
            if voisin:
                marqueur["etiquette"] = etiquette_arbre(entree)
                marqueur["selection"] = f"{vue['empreinte']}:{entree['id']}"
            points.append(marqueur)
    return points


def etiquette_arbre(arbre):
    sigle = arbre["sigle"].upper()[:4] or "Sigle inconnu"
    dhp = arbre["dhp"].removesuffix(".0").replace(".", ",")
    return f"{sigle} ({dhp + ' cm' if dhp else 'DHP inconnu'})"


def lire_json(url):
    requete = Request(url, headers={"User-Agent": "InfoArbo/1.0 (+https://github.com/joroy/arboville)",
                                    "Accept": "application/json"})
    with urlopen(requete, timeout=3) as reponse:
        return json.loads(reponse.read(64 * 1024))


def lieu_municipal(lieu):
    civique = re.match(r"[0-9]{1,7}[a-zA-Z]?", lieu["civique"])
    rue, point = lieu["rue"], lieu["coordonnees"]
    if not civique or not rue:
        return None
    numero = cle_civique(civique[0]) or civique[0]
    try:
        reponse = lire_json(SITE_ENTRAVES + "/api/suggestions?" + urlencode({"q": f"{numero} {rue}"}))
        candidats = {}
        for entree in reponse["items"]:
            identifiant = entree["id"]
            voie = entree["street"]["fullStreetName"]["nameFr"]
            if (cle_civique(entree["houseNumber"]) != cle_civique(numero)
                    or cle_rue(voie) != cle_rue(rue) or entree.get("local")
                    or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", identifiant)):
                continue
            position = entree["coordinates"]
            coord = coordonnees(position["lat"], position["lon"])
            if coord:
                candidats[identifiant] = distance_metres(point, *coord) if point else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not candidats or (not point and len(candidats) != 1):
        return None
    identifiant = min(candidats, key=candidats.get)
    return identifiant if candidats[identifiant] <= RAYON_ENTRAVES else None


def lien_entraves(lieu):
    identifiant = lieu_municipal(lieu)
    mot_cle = lieu["rue"] or lieu.get("parc")
    parametres = {"location": identifiant} if identifiant else {"q": mot_cle} if mot_cle else {}
    return SITE_ENTRAVES + "/entraves?" + urlencode({**parametres, "page": 1})


def lire_impacts(chemin, demandes):
    impacts = {demande: {} for demande in demandes}
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        for ligne in csv.DictReader(source):
            demande = (ligne.get("id_request") or "").strip()
            if demande not in impacts:
                continue
            effets = []
            for champ, libelle in CHAMPS_IMPACTS:
                valeur = (ligne.get(champ) or "").strip()
                if valeur and valeur.casefold() != "aucun impact / non applicable":
                    effets.append((libelle, valeur))
            if effets:
                troncon = tuple((ligne.get(champ) or "").strip() for champ in ("name", "fromname", "toname"))
                impacts[demande].setdefault(troncon, {}).update(dict.fromkeys(effets))
    return {
        demande: [{"rue": rue, "debut": debut, "fin": fin, "effets": list(effets)}
                  for (rue, debut, fin), effets in troncons.items()]
        for demande, troncons in impacts.items()
    }


def horaires_entrave(ligne):
    groupes = {}
    for code, jour in JOURS_ENTRAVES:
        prefixe = f"duration_days_{code}_"
        if ligne.get(prefixe + "active") != "t":
            continue
        if ligne.get(prefixe + "all_day_round") == "t":
            plage = "toute la journée"
        else:
            try:
                debut = datetime.strptime(ligne.get(prefixe + "start_time") or "", "%H:%M")
                fin = datetime.strptime(ligne.get(prefixe + "end_time") or "", "%H:%M")
            except ValueError:
                plage = "· heures non précisées"
            else:
                plage = f"de {debut.hour} h {debut.minute:02d} à {fin.hour} h {fin.minute:02d}"
                if fin < debut:
                    plage += " le lendemain"
        groupes.setdefault(plage, []).append(jour)

    semaine = tuple(jour for _, jour in JOURS_ENTRAVES)
    noms = {semaine: "Tous les jours", semaine[:5]: "En semaine", semaine[5:]: "Fin de semaine"}
    horaires = []
    for plage, jours in groupes.items():
        libelle = noms.get(tuple(jours)) or " et ".join(filter(None, (", ".join(jours[:-1]), jours[-1]))).capitalize()
        horaires.append(f"{libelle} {plage}")
    return horaires


def entraves_proches(chemin, point, maintenant=None):
    if not chemin or not point or not chemin.is_file():
        return None
    maintenant = maintenant or datetime.now(timezone.utc)
    entraves = []
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        date_source = datetime.fromtimestamp(chemin.stat().st_mtime, MONTREAL)
        for ligne in csv.DictReader(source):
            coord = coordonnees(ligne["latitude"], ligne["longitude"])
            if not coord:
                continue
            distance = distance_metres(point, *coord)
            if distance > RAYON_ENTRAVES:
                continue
            try:
                debut = datetime.fromisoformat((ligne["duration_start_date"] or "").replace("Z", "+00:00"))
                fin = datetime.fromisoformat((ligne["duration_end_date"] or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            if debut.tzinfo is not None and fin.tzinfo is not None and debut <= maintenant <= fin:
                permis = (ligne["permit_permit_id"] or "").strip()
                carte_permis = f"https://services.montreal.ca/cartes/entraves/{quote(permis, safe='')}" if permis else None
                entraves.append({"id": (ligne.get("id") or "").strip(),
                                 "distance": round(distance), "rue": ligne["occupancy_name"],
                                 "motif": ligne["reason_category"], "permis": permis, "carte_permis": carte_permis,
                                 "horaires": horaires_entrave(ligne),
                                 "fin": fin.astimezone(MONTREAL).strftime("%Y-%m-%d")})
    entraves.sort(key=lambda entree: entree["distance"])
    proches = entraves[:8]
    demandes = {entree["id"] for entree in proches if entree["id"]}
    impacts = {}
    if demandes:
        try:
            impacts = lire_impacts(chemin.with_name(FICHIER_IMPACTS), demandes)
        except (OSError, UnicodeError, csv.Error):
            pass
    for entree in proches:
        entree["impacts"] = impacts.get(entree.pop("id"), [])
    return {"date": date_source.strftime("%Y-%m-%d %H:%M"), "entraves": proches}


@contextmanager
def limiter_osrm_public():
    chemin = Path(gettempdir()) / f"infoarbo-osrm-{os.getuid()}.lock"
    descripteur = os.open(chemin, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descripteur, "r+", encoding="ascii") as verrou:
        flock(verrou, LOCK_EX | LOCK_NB)
        precedent = verrou.read(32)
        maintenant = monotonic()
        if precedent and 0 <= maintenant - float(precedent) < 1:
            sleep(1 - (maintenant - float(precedent)))
            maintenant = monotonic()
        verrou.seek(0)
        verrou.write(str(maintenant))
        verrou.truncate()
        verrou.flush()
        yield


def distance_routiere(service, point, origine=COORDONNEES_DEPART):
    return distance_osrm(service.rstrip("/"), point, int(monotonic() // 900), origine)


@lru_cache(maxsize=256)
def distance_osrm(service, point, _periode, origine=COORDONNEES_DEPART):
    lat, lon = origine
    dest_lat, dest_lon = point
    trajet = f"{lon:.6f},{lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
    with limiter_osrm_public() if service == OSRM_PUBLIC else nullcontext():
        resultat = lire_json(f"{service}/route/v1/driving/{trajet}?overview=false")
    distance = float(resultat["routes"][0]["distance"])
    if resultat["code"] != "Ok" or not isfinite(distance) or distance < 0:
        raise ValueError("Distance routière indisponible.")
    return f"{distance / 1000:.2f}".rstrip("0").rstrip(".").replace(".", ",")
