from collections import deque
import csv
from dataclasses import dataclass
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

    @property
    def debut(self):
        return (self.page - 1) * LIGNES_APERCU + 1

    @property
    def fin(self):
        return self.debut + len(self.lignes) - 1


def normaliser(texte):
    return ACCENTS.sub("", normalize("NFD", texte.casefold()))


def lire_apercu(chemin, page, recherche):
    termes = normaliser(recherche).split()
    debut = (page - 1) * LIGNES_APERCU
    lignes = []
    dernieres = deque(maxlen=LIGNES_APERCU)
    total = 0
    with chemin.open(encoding="utf-8-sig", newline="") as source:
        lecteur = csv.reader(source)
        entete = next(lecteur, [])
        for ligne in lecteur:
            if not ligne:
                continue
            if termes:
                texte = normaliser(" ".join(ligne))
                if not all(terme in texte for terme in termes):
                    continue
            if debut <= total < debut + LIGNES_APERCU:
                lignes.append(ligne)
            dernieres.append(ligne)
            total += 1

    pages = max(1, (total + LIGNES_APERCU - 1) // LIGNES_APERCU)
    if page > pages:
        page = pages
        taille_derniere = total - (pages - 1) * LIGNES_APERCU
        lignes = list(dernieres)[-taille_derniere:]
    return ApercuCSV(entete, lignes, page, pages, total)
