import json

from .terrain import DEPART

COOKIE = "infoarbo_options"
PERIODE_PAR_DEFAUT = 10
PERIODE_MAX = 300


def lire(cookie, arrondissements):
    try:
        donnees = json.loads(cookie)
        depart = donnees["depart"].strip()
        periode = donnees["periode"]
        arrondissement = donnees["arrondissement"]
        if type(periode) is not int or not 1 <= periode <= PERIODE_MAX or not depart or len(depart) > 150:
            raise ValueError
        return {"depart": depart, "periode": periode,
                "arrondissement": arrondissement if arrondissement in arrondissements else ""}
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"depart": DEPART, "periode": PERIODE_PAR_DEFAUT, "arrondissement": ""}
