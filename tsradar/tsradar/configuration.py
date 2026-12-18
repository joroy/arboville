from dataclasses import dataclass
import re
import tomllib

from .base import heures_valides


@dataclass(frozen=True)
class Source:
    nom: str
    prefixe: str
    destinations: frozenset[str]
    plages_talkgroups: tuple[tuple[int, int], ...]
    debut: str
    fin: str

    def accepte(self, destination):
        if not self.destinations and not self.plages_talkgroups:
            return True
        if destination in self.destinations:
            return True
        identifiant = re.fullmatch(r"0*([0-9]{1,5})", destination or "")
        if identifiant:
            talkgroup = int(identifiant[1])
            return any(debut <= talkgroup <= fin for debut, fin in self.plages_talkgroups)
        return False


def talkgroup_valide(valeur):
    return type(valeur) is int and 1 <= valeur <= 65535


def lire_plages_talkgroups(entree, numero):
    talkgroups = entree.get("talkgroups", [])
    plages = entree.get("plages_talkgroups", [])
    if not isinstance(talkgroups, list) or not all(talkgroup_valide(valeur) for valeur in talkgroups):
        raise ValueError(f"Les talkgroups de la source {numero} doivent être des entiers de 1 à 65535.")
    if not isinstance(plages, list) or not all(
        isinstance(plage, list) and len(plage) == 2
        and all(talkgroup_valide(valeur) for valeur in plage) and plage[0] <= plage[1]
        for plage in plages
    ):
        raise ValueError(f"Indique les plages de talkgroups de la source {numero} sous la forme [[début, fin]].")
    return tuple((valeur, valeur) for valeur in talkgroups) + tuple((debut, fin) for debut, fin in plages)


def lire_sources(configuration):
    entrees = configuration.get("sources")
    if not isinstance(entrees, list) or not entrees:
        raise ValueError("Ajoute au moins une section [[sources]] dans la configuration de collecte.")
    sources = []
    champs = {"nom", "prefixe", "destinations", "talkgroups", "plages_talkgroups", "debut", "fin"}
    for numero, entree in enumerate(entrees, start=1):
        if not isinstance(entree, dict) or entree.keys() - champs:
            raise ValueError(f"Champs inconnus dans la source {numero}.")
        nom, prefixe = (entree.get(cle, "") for cle in ("nom", "prefixe"))
        destinations = entree.get("destinations", [])
        debut, fin = (entree.get(cle, "00:00") for cle in ("debut", "fin"))
        if not all(isinstance(v, str) and v.strip() for v in (nom, prefixe)):
            raise ValueError(f"Renseigne le nom et le préfixe de la source {numero}.")
        if not isinstance(destinations, list) or not all(
            isinstance(v, str) and v.strip() for v in destinations
        ):
            raise ValueError(f"Les destinations de la source {numero} doivent être des chaînes.")
        plages = lire_plages_talkgroups(entree, numero)
        if not (destinations or plages) and {"talkgroups", "plages_talkgroups"} & entree.keys():
            raise ValueError(f"Ajoute au moins un talkgroup ou une plage dans la source {numero}.")
        if not all(isinstance(v, str) for v in (debut, fin)) or not heures_valides(debut, fin):
            raise ValueError(f"Utilise le format HH:MM pour les heures de la source {numero}.")
        sources.append(Source(
            nom.strip(), prefixe.strip(), frozenset(v.strip() for v in destinations), plages, debut, fin,
        ))
    return sources


def charger_configuration(chemin):
    with chemin.open("rb") as fichier:
        return tomllib.load(fichier)