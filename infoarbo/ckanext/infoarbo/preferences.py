import json

from .terrain import ARBRES_PROCHES_PAR_DEFAUT, DEPART

COOKIE = "infoarbo_options"
PERIODE_PAR_DEFAUT = 10
PERIODE_MAX = 300
ARBRES_PROCHES_MAX = 30
FOND_CARTE_PAR_DEFAUT = "osm"
TUILES_OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
FONDS_CARTE = {
    "osm": {"nom": "OpenStreetMap standard", "url": TUILES_OSM, "zoom_natif": 19},
    "osm-gris": {"nom": "OpenStreetMap en niveaux de gris", "url": TUILES_OSM, "zoom_natif": 19,
                 "classe": "ia-fond-carte-gris"},
    "opentopomap": {"nom": "OpenTopoMap (relief)", "url": "https://tile.opentopomap.org/{z}/{x}/{y}.png",
                    "zoom_natif": 17, "credit": 'SRTM · © <a href="https://opentopomap.org/">OpenTopoMap</a> '
                    '(<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC BY-SA 3.0</a>)'},
}


def lire(cookie, arrondissements):
    try:
        donnees = json.loads(cookie)
        depart = donnees["depart"].strip()
        periode = donnees["periode"]
        arrondissement = donnees["arrondissement"]
        arbres_proches = donnees.get("arbres_proches", ARBRES_PROCHES_PAR_DEFAUT)
        cour = donnees.get("cour", "")
        fond_carte = donnees.get("fond_carte")
        if type(periode) is not int or not 1 <= periode <= PERIODE_MAX or not depart or len(depart) > 150:
            raise ValueError
        if type(arbres_proches) is not int or not 1 <= arbres_proches <= ARBRES_PROCHES_MAX:
            arbres_proches = ARBRES_PROCHES_PAR_DEFAUT
        if not isinstance(fond_carte, str) or fond_carte not in FONDS_CARTE:
            fond_carte = FOND_CARTE_PAR_DEFAUT
        return {"depart": depart, "periode": periode, "arbres_proches": arbres_proches,
                "arrondissement": arrondissement if arrondissement in arrondissements else "",
                "cour": cour if isinstance(cour, str) else "",
                "afficher_cours": donnees.get("afficher_cours") is not False, "fond_carte": fond_carte}
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"depart": DEPART, "periode": PERIODE_PAR_DEFAUT, "arbres_proches": ARBRES_PROCHES_PAR_DEFAUT,
                "arrondissement": "", "cour": "", "afficher_cours": True, "fond_carte": FOND_CARTE_PAR_DEFAUT}
