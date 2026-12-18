from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import fcntl
import logging
import re
import sqlite3
from stat import S_ISREG
import time
import tomllib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .base import MONTREAL, heure_surveillee, heures_valides
from .captures import TYPES_AUDIO, Transcripteur, importer_audio
from .diffusion import destination_webhook, envoyer_notifications


LOGGER = logging.getLogger(__name__)
NOM_CAPTURE = re.compile(r"([0-9]{8}_[0-9]{6})_?(.+)")
SEP_SOURCE = re.compile(r"_TO_|_FROM_|_TONES(?:_|$)|_V[0-9]+$")
DESTINATION = re.compile(r"_TO_(.+?)(?=_FROM_|_TONES(?:_|$)|_V[0-9]+$|$)")


@dataclass(frozen=True)
class Source:
    nom: str
    prefixe: str
    destinations: frozenset[str]
    debut: str
    fin: str


def charger_sources(config):
    with config.open("rb") as fichier:
        entrees = tomllib.load(fichier).get("sources")
    if not isinstance(entrees, list) or not entrees:
        raise ValueError("Ajoute au moins une section [[sources]] dans la configuration de collecte.")
    sources = []
    for numero, entree in enumerate(entrees, start=1):
        if not isinstance(entree, dict) or entree.keys() - {"nom", "prefixe", "destinations", "debut", "fin"}:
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
        if not all(isinstance(v, str) for v in (debut, fin)) or not heures_valides(debut, fin):
            raise ValueError(f"Utilise le format HH:MM pour les heures de la source {numero}.")
        sources.append(
            Source(nom.strip(), prefixe.strip(), frozenset(v.strip() for v in destinations), debut, fin)
        )
    return sources


def selectionner_capture(audio, sources, fuseau):
    match = NOM_CAPTURE.fullmatch(audio.stem)
    if match is None:
        return None
    date, suffixe = match.groups()
    prefixe = SEP_SOURCE.split(suffixe, maxsplit=1)[0].rstrip("_")
    destination = DESTINATION.search(suffixe)
    identifiant = destination[1] if destination else None
    candidates = [
        source for source in sources
        if source.prefixe == prefixe and (not source.destinations or identifiant in source.destinations)
    ]
    if not candidates:
        return None
    date_locale = datetime.strptime(date, "%Y%m%d_%H%M%S").replace(tzinfo=fuseau)
    if date_locale.utcoffset() != date_locale.replace(fold=1).utcoffset():
        raise ValueError("Heure ambiguë ou inexistante. Importe ce fichier avec un décalage UTC explicite.")
    date_utc = date_locale.astimezone(UTC)
    heure_montreal = date_utc.astimezone(MONTREAL).strftime("%H:%M")
    for source in candidates:
        if heure_surveillee(heure_montreal, source.debut, source.fin):
            return source.nom, date_utc.isoformat()
    return None


def signature(fichier):
    etat = fichier.stat(follow_symlinks=False)
    if S_ISREG(etat.st_mode) and etat.st_size:
        return etat.st_dev, etat.st_ino, etat.st_size, etat.st_mtime_ns, etat.st_ctime_ns
    return None


class CaptureEnCours(OSError):
    pass


def lire_capture(audio, initiale):
    contenu = audio.read_bytes()
    if signature(audio) != initiale or len(contenu) != initiale[2]:
        raise CaptureEnCours
    return contenu


def collecter(base, dossier, sources, fuseau, stabilite, transcrire, webhook, memoire):
    a_jour = {}
    erreurs = 0
    for audio in sorted(dossier.iterdir()):
        if audio.suffix.lower() not in TYPES_AUDIO:
            continue
        try:
            etat = signature(audio)
        except FileNotFoundError:
            continue
        except OSError as erreur:
            LOGGER.error("Impossible de lire %s. %s", audio.name, erreur)
            erreurs += 1
            continue
        if etat is None or time.time_ns() - etat[3] < stabilite * 1_000_000_000:
            continue
        precedent = memoire.get(audio)
        if precedent and precedent[0] == etat and precedent[1] > time.monotonic():
            a_jour[audio] = precedent
            continue
        try:
            selection = selectionner_capture(audio, sources, fuseau)
            if selection is not None:
                nom, date = selection
                identifiant, creee = importer_audio(
                    base, audio, nom, date, lambda: lire_capture(audio, etat), transcrire, webhook=webhook,
                )
                if creee:
                    LOGGER.info("Capture %s importée depuis %s.", identifiant, nom)
        except (CaptureEnCours, FileNotFoundError):
            continue
        except (ValueError, OSError, OverflowError, sqlite3.Error) as erreur:
            LOGGER.error("Impossible d’importer %s. %s", audio.name, erreur)
            erreurs += 1
            a_jour[audio] = (etat, time.monotonic() + 60)
        else:
            a_jour[audio] = (etat, float("inf"))
    return a_jour, erreurs


@contextmanager
def verrou_collecte(base):
    base = base.resolve()
    verrou = base.with_name(base.name + ".surveillance.lock")
    with verrou.open("a") as fichier:
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as erreur:
            raise ValueError("Une surveillance est déjà active pour cette base.") from erreur
        yield


def surveiller(base, args):
    sources = charger_sources(args.config)
    try:
        fuseau = ZoneInfo(args.fuseau)
    except (ValueError, ZoneInfoNotFoundError) as erreur:
        raise ValueError("Indique un fuseau IANA valide pour les horodatages du récepteur.") from erreur
    webhook = destination_webhook(args.webhook_url) if args.webhook_url else None
    transcrire = Transcripteur(args.modele, None if args.langue == "auto" else args.langue)
    memoire = {}
    args.dossier.mkdir(parents=True, exist_ok=True, mode=0o700)
    with verrou_collecte(base):
        LOGGER.info("Surveillance du dossier %s.", args.dossier.resolve())
        while True:
            memoire, erreurs = collecter(
                base, args.dossier, sources, fuseau, args.stabilite, transcrire, webhook, memoire,
            )
            if webhook is not None:
                envoyer_notifications(base, args.webhook_url, webhook)
            if args.une_fois:
                if erreurs:
                    raise ValueError(f"{erreurs} capture(s) à reprendre.")
                return
            time.sleep(args.intervalle)