import csv
from math import ceil, isfinite


NIVEAUX = (
    ("Genre", "Genres", "arbres_classes_genre"),
    ("Essence", "Essences", "arbres_classes_essence"),
)
MESURES = {
    "effective": ("Diversité effective", "diversite_genres", "diversite_essences", 10),
    "richesse": ("Nombre de catégories distinctes", "nombre_de_genres", "nombre_d_essences", 50),
}


def lire_tableau(chemin):
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def nombre(valeur):
    return f"{valeur:,.2f}".rstrip("0").rstrip(".").replace(",", "\u202f").replace(".", ",")


def barre(valeur, maximum):
    return {"largeur": 100 * valeur / maximum if valeur is not None else 0,
            "libelle": nombre(valeur) if valeur is not None else "—"}


def preparer_graphiques(synthese, composition, arrondissement, mesure):
    releve = {ligne["arrondissement"]: ligne for ligne in lire_tableau(synthese)}
    if not releve:
        return None

    arrondissements = sorted(releve, key=str.casefold)
    if arrondissement not in releve:
        arrondissement = arrondissements[0]
    if mesure not in MESURES:
        mesure = "effective"
    courant = releve[arrondissement]

    groupes = {niveau: [] for niveau, _, _ in NIVEAUX}
    for ligne in lire_tableau(composition):
        if (ligne["arrondissement"] == arrondissement and ligne["capture_utc"] == courant["capture_utc"]
                and ligne["niveau"] in groupes):
            groupes[ligne["niveau"]].append(ligne)

    panneaux = []
    for niveau, titre, denominateur in NIVEAUX:
        total = int(courant[denominateur])
        categories = sorted(groupes[niveau], key=lambda ligne: int(ligne["rang"]))
        visibles = categories[:8]
        parts = [(ligne["prefixe"], ligne["nom_exemple"], int(ligne["arbres"])) for ligne in visibles]
        if len(categories) > len(visibles):
            parts.append(("", "Autres catégories", sum(int(ligne["arbres"]) for ligne in categories[len(visibles):])))
        panneaux.append({
            "titre": titre,
            "classe": niveau.lower(),
            "arbres": nombre(total),
            "categories": [
                {"code": code, "nom": nom, **barre(compte * 100 / total, 100)} for code, nom, compte in parts
            ] if total else [],
        })

    _, champ_genres, champ_essences, pas = MESURES[mesure]
    valeurs = []
    for nom in arrondissements:
        ligne = releve[nom]
        indices = [float(ligne[champ]) if ligne[champ] else None for champ in (champ_genres, champ_essences)]
        if any(valeur is not None and (not isfinite(valeur) or valeur < 0) for valeur in indices):
            raise ValueError("Valeur de diversité invalide.")
        valeurs.append((nom, *indices))
    valeurs.sort(key=lambda ligne: ligne[2] if ligne[2] is not None else -1, reverse=True)
    plus_grand_indice = max((valeur for _, *indices in valeurs for valeur in indices if valeur is not None), default=0)
    maximum = max(pas, ceil(plus_grand_indice / pas) * pas)
    comparaison = [(nom, barre(genre, maximum), barre(essence, maximum)) for nom, genre, essence in valeurs]
    return {
        "arrondissement": arrondissement, "arrondissements": arrondissements, "panneaux": panneaux,
        "mesure": mesure, "mesures": {cle: details[0] for cle, details in MESURES.items()},
        "comparaison": comparaison, "maximum": maximum,
    }
