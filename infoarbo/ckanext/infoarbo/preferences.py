import json

from .terrain import ARBRES_PROCHES_PAR_DEFAUT, DEPART

COOKIE = "infoarbo_options"
PERIODE_PAR_DEFAUT = 10
PERIODE_MAX = 300
ARBRES_PROCHES_MAX = 30


def lire(cookie, arrondissements):
    try:
        donnees = json.loads(cookie)
        depart = donnees["depart"].strip()
        periode = donnees["periode"]
        arrondissement = donnees["arrondissement"]
        arbres_proches = donnees.get("arbres_proches", ARBRES_PROCHES_PAR_DEFAUT)
        cour = donnees.get("cour", "")
        if type(periode) is not int or not 1 <= periode <= PERIODE_MAX or not depart or len(depart) > 150:
            raise ValueError
        if type(arbres_proches) is not int or not 1 <= arbres_proches <= ARBRES_PROCHES_MAX:
            arbres_proches = ARBRES_PROCHES_PAR_DEFAUT
        return {"depart": depart, "periode": periode, "arbres_proches": arbres_proches,
                "arrondissement": arrondissement if arrondissement in arrondissements else "",
                "cour": cour if isinstance(cour, str) else "",
                "afficher_cours": donnees.get("afficher_cours") is not False}
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"depart": DEPART, "periode": PERIODE_PAR_DEFAUT, "arbres_proches": ARBRES_PROCHES_PAR_DEFAUT,
                "arrondissement": "", "cour": "", "afficher_cours": True}
