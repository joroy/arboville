from functools import lru_cache
import unicodedata

from .base import termes


# Référentiel officiel de la Ville de Montréal.
ARRONDISSEMENTS = (
    "Ahuntsic-Cartierville",
    "Anjou",
    "Côte-des-Neiges–Notre-Dame-de-Grâce",
    "Lachine",
    "LaSalle",
    "Le Plateau-Mont-Royal",
    "Le Sud-Ouest",
    "L’Île-Bizard–Sainte-Geneviève",
    "Mercier–Hochelaga-Maisonneuve",
    "Montréal-Nord",
    "Outremont",
    "Pierrefonds-Roxboro",
    "Rivière-des-Prairies–Pointe-aux-Trembles",
    "Rosemont–La Petite-Patrie",
    "Saint-Laurent",
    "Saint-Léonard",
    "Verdun",
    "Ville-Marie",
    "Villeray–Saint-Michel–Parc-Extension",
)


def texte_sans_accents(texte):
    return "".join(c for c in unicodedata.normalize("NFD", texte.casefold()) if not unicodedata.combining(c))


@lru_cache(maxsize=128)
def cle_arrondissement(nom):
    cle = " ".join(termes(texte_sans_accents(nom)))
    return "cote des neiges notre dame de grace" if cle == "cdn ndg" else cle


NOMS_OFFICIELS = {cle_arrondissement(nom): nom for nom in ARRONDISSEMENTS}


def nom_arrondissement(nom):
    return NOMS_OFFICIELS.get(cle_arrondissement(nom), nom)