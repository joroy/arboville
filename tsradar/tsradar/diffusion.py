from datetime import UTC, datetime
from hashlib import sha256
from http.client import HTTPException
import json
import logging
from secrets import token_hex
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .base import connexion


LOGGER = logging.getLogger(__name__)
BROADCASTIFY = "https://api.broadcastify.com/call-upload"


class SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def poster(url, contenu, entetes):
    requete = Request(url, data=contenu, headers=entetes, method="POST")
    return build_opener(SansRedirection()).open(requete, timeout=5)


def destination_webhook(url):
    adresse = urlsplit(url)
    if adresse.scheme not in ("http", "https") or not adresse.hostname or adresse.username is not None:
        raise ValueError("TSRADAR_WEBHOOK_URL doit être une URL HTTP ou HTTPS.")
    return sha256(url.encode()).hexdigest()


def envoyer_notifications(base, url, destination):
    with connexion(base) as db:
        livraisons = db.execute(
            """
            SELECT livraisons_webhook.cle, captures.id AS capture_id, source, capture_utc, expression
            FROM livraisons_webhook
            JOIN notifications ON notifications.id = notification_id
            JOIN captures ON captures.id = notifications.capture_id
            JOIN regles ON regles.id = notifications.regle_id
            WHERE destination = ? AND envoyee_utc IS NULL AND prochain_essai <= ?
            ORDER BY prochain_essai, notification_id
            LIMIT 20
            """,
            (destination, time.time()),
        ).fetchall()
        for livraison in livraisons:
            donnees = dict(livraison)
            cle = donnees.pop("cle")
            donnees["id"] = cle
            try:
                with poster(
                    url, json.dumps(donnees, ensure_ascii=False).encode(),
                    {"Content-Type": "application/json", "Idempotency-Key": cle},
                ) as reponse:
                    if not 200 <= reponse.status < 300:
                        raise OSError(f"HTTP {reponse.status}")
            except (HTTPException, OSError, ValueError):
                LOGGER.warning("Échec du webhook pour la notification %s. Nouvel essai dans une minute.", cle)
                with db:
                    db.execute(
                        "UPDATE livraisons_webhook SET prochain_essai = ? WHERE cle = ?",
                        (time.time() + 60, cle),
                    )
                break
            with db:
                db.execute(
                    "UPDATE livraisons_webhook SET envoyee_utc = ? WHERE cle = ?",
                    (datetime.now(UTC).isoformat(), cle),
                )


def verifier_broadcastify(systeme, cle):
    if not systeme.isascii() or not systeme.isdecimal() or int(systeme) < 1 or not cle or any(
        caractere.isspace() for caractere in cle
    ):
        raise ValueError("Renseigne TSRADAR_BROADCASTIFY_SYSTEM_ID et TSRADAR_BROADCASTIFY_API_KEY.")
    champs = {"systemId": systeme, "apiKey": cle, "test": "1"}
    separateur = token_hex(16)
    contenu = "".join(
        f'--{separateur}\r\nContent-Disposition: form-data; name="{champ}"\r\n\r\n{valeur}\r\n'
        for champ, valeur in champs.items()
    ) + f"--{separateur}--\r\n"
    entetes = {"Content-Type": f"multipart/form-data; boundary={separateur}"}
    try:
        with poster(BROADCASTIFY, contenu.encode(), entetes) as reponse:
            valide = reponse.status == 200 and reponse.read(128).strip() == b"OK"
    except (HTTPException, OSError) as erreur:
        raise ValueError("La vérification Broadcastify Calls a échoué à la connexion ou à la requête.") from erreur
    if not valide:
        raise ValueError("Broadcastify Calls a refusé les identifiants ou la configuration du nœud.")