from collections import deque
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from unicodedata import normalize


LIGNES_APERCU = 20
ACCENTS = re.compile(r"[\u0300-\u036f]+")


@dataclass(frozen=True)
class ApercuCSV:
    entete: list[str]
    lignes: list[list[str]]
    page: int
    pages: int
    total: int
    tri: int | None = None
    ordre: str = "asc"

    @property
    def debut(self):
        return (self.page - 1) * LIGNES_APERCU + 1

    @property
    def fin(self):
        return self.debut + len(self.lignes) - 1


def normaliser(texte):
    return ACCENTS.sub("", normalize("NFD", texte.casefold()))


def ordre_des_lignes(valeurs, ordre):
    remplis = [(index, valeur) for index, valeur in valeurs if valeur]
    try:
        nombres = [(index, Decimal(valeur.replace(",", "."))) for index, valeur in remplis]
    except InvalidOperation:
        nombres = []
    if nombres and all(nombre.is_finite() for _, nombre in nombres):
        remplis = sorted(nombres, key=lambda entree: entree[1], reverse=ordre == "desc")
    else:
        remplis.sort(key=lambda entree: normaliser(entree[1]), reverse=ordre == "desc")
    return [index for index, _ in remplis] + [index for index, valeur in valeurs if not valeur]


def lire_apercu(chemin, page, recherche, tri=None, ordre="asc"):
    termes = normaliser(recherche).split()
    debut = (page - 1) * LIGNES_APERCU
    lignes = []
    dernieres = deque(maxlen=LIGNES_APERCU)
    total = 0
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        lecteur = csv.reader(source)
        entete = next(lecteur, [])
        tri = tri if tri is not None and 0 <= tri < len(entete) else None
        ordre = "desc" if ordre == "desc" else "asc"
        valeurs = []
        for index, ligne in enumerate(lecteur):
            if not ligne:
                continue
            if termes:
                texte = normaliser(" ".join(ligne))
                if not all(terme in texte for terme in termes):
                    continue
            if tri is not None:
                valeurs.append((index, ligne[tri].strip() if tri < len(ligne) else ""))
            elif debut <= total < debut + LIGNES_APERCU:
                lignes.append(ligne)
            if tri is None:
                dernieres.append(ligne)
            total += 1

        pages = max(1, (total + LIGNES_APERCU - 1) // LIGNES_APERCU)
        if tri is not None and total:
            page = min(page, pages)
            debut = (page - 1) * LIGNES_APERCU
            indices = ordre_des_lignes(valeurs, ordre)[debut:debut + LIGNES_APERCU]
            positions = set(indices)
            source.seek(0)
            lecteur = csv.reader(source)
            next(lecteur)
            trouvees = {}
            for index, ligne in enumerate(lecteur):
                if index in positions:
                    trouvees[index] = ligne
                    if len(trouvees) == len(positions):
                        break
            lignes = [trouvees[index] for index in indices]
        elif page > pages:
            page = pages
            taille_derniere = total - (pages - 1) * LIGNES_APERCU
            lignes = list(dernieres)[-taille_derniere:]
    return ApercuCSV(entete, lignes, page, pages, total, tri, ordre)
