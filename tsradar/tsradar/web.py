from datetime import UTC, date, datetime, time, timedelta
from hmac import compare_digest
from html import escape
from io import BytesIO
from ipaddress import AddressValueError, IPv4Address
import re
from secrets import token_hex
from xml.etree import ElementTree as XML

from flask import Flask, Response, abort, redirect, render_template, request, send_file, session, url_for

from .base import MONTREAL, ajouter_regle, connexion, rechercher


CAPTURES_PAR_PAGE = 20


def borne_utc(valeur, lendemain=False):
    if not valeur:
        return None
    jour = date.fromisoformat(valeur) + timedelta(days=int(lendemain))
    return datetime.combine(jour, time.min, MONTREAL).astimezone(UTC).isoformat(timespec="microseconds")


def texte_xml(valeur):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", valeur)


def creer_app(base, *, reseau_local=False):
    app = Flask(__name__)
    hotes_locaux = ("127.0.0.1", "localhost")
    app.config.update(
        SECRET_KEY=token_hex(32),
        SESSION_COOKIE_SAMESITE="Strict",
        TRUSTED_HOSTS=None if reseau_local else hotes_locaux,
    )

    if reseau_local:
        @app.before_request
        def verifier_hote():
            hote = request.host.partition(":")[0]
            if hote not in hotes_locaux:
                try:
                    IPv4Address(hote)
                except AddressValueError:
                    abort(400, "Utilise l’adresse IPv4 du serveur.")

    @app.template_filter("heure_montreal")
    def heure_montreal(capture_utc):
        return datetime.fromisoformat(capture_utc).astimezone(MONTREAL).strftime("%Y-%m-%d %H:%M:%S %Z")

    @app.context_processor
    def jeton_formulaire():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = token_hex(32)
            return session["csrf_token"]

        return {"csrf_token": csrf_token}

    @app.before_request
    def verifier_formulaire():
        if request.method == "POST":
            attendu = session.get("csrf_token")
            fourni = request.form.get("csrf_token", "")
            if not attendu or not compare_digest(attendu.encode(), fourni.encode()):
                abort(400, "Le formulaire a expiré. Recharge la page.")

    @app.after_request
    def cache_local(reponse):
        reponse.headers["Cache-Control"] = "no-store"
        return reponse

    @app.get("/")
    def accueil():
        return redirect(url_for("captures"))

    @app.get("/captures")
    def captures():
        filtres = {
            champ: request.args.get(champ, "").strip()
            for champ in ("q", "source", "du", "au")
        }
        page = request.args.get("page", 1, type=int)
        if not 1 <= page <= 2**31:
            abort(400, "Numéro de page invalide.")
        erreur = None
        lignes = []
        with connexion(base) as db:
            sources = db.execute("SELECT DISTINCT source FROM captures ORDER BY source").fetchall()
            try:
                debut = borne_utc(filtres["du"])
                fin = borne_utc(filtres["au"], lendemain=True)
                if debut and fin and debut >= fin:
                    raise ValueError
            except (OverflowError, ValueError):
                erreur = "Choisis une plage de dates valide."
            else:
                lignes = rechercher(
                    db, filtres["q"], filtres["source"], debut, fin,
                    CAPTURES_PAR_PAGE + 1, (page - 1) * CAPTURES_PAR_PAGE,
                )
        return render_template(
            "captures.html", captures=lignes[:CAPTURES_PAR_PAGE], sources=sources,
            filtres=filtres, page=page, suite=len(lignes) > CAPTURES_PAR_PAGE, erreur=erreur,
        ), 400 if erreur else 200

    @app.get("/captures/<int(min=1, max=9223372036854775807):identifiant>")
    def capture(identifiant):
        with connexion(base) as db:
            ligne = db.execute("SELECT * FROM captures WHERE id = ?", (identifiant,)).fetchone()
        if ligne is None:
            abort(404)
        return render_template("capture.html", capture=ligne)

    @app.get("/captures/<int(min=1, max=9223372036854775807):identifiant>/audio")
    def audio(identifiant):
        with connexion(base) as db:
            capture_audio = db.execute(
                """
                SELECT contenu, type_audio FROM captures JOIN fichiers_audio USING (sha256)
                WHERE captures.id = ?
                """,
                (identifiant,),
            ).fetchone()
        if capture_audio is None:
            abort(404)
        return send_file(BytesIO(capture_audio["contenu"]), mimetype=capture_audio["type_audio"])

    @app.route("/regles", methods=["GET", "POST"])
    def regles():
        erreur = None
        with connexion(base) as db:
            if request.method == "POST":
                try:
                    ajouter_regle(db, *(request.form.get(cle, "") for cle in ("expression", "debut", "fin")))
                except ValueError as exception:
                    erreur = str(exception)
                else:
                    return redirect(url_for("regles"), code=303)
            lignes = db.execute("SELECT * FROM regles ORDER BY expression, debut, fin").fetchall()
        return render_template("regles.html", regles=lignes, erreur=erreur), 400 if erreur else 200

    @app.post("/regles/<int(min=1, max=9223372036854775807):identifiant>")
    def regle(identifiant):
        active = request.form.get("active")
        if active not in {"0", "1"}:
            abort(400, "État de surveillance invalide.")
        with connexion(base) as db, db:
            resultat = db.execute("UPDATE regles SET active = ? WHERE id = ?", (active, identifiant))
            if resultat.rowcount == 0:
                abort(404)
        return redirect(url_for("regles"), code=303)

    def lire_notifications(*, par_import=False):
        ordre = "notifications.id DESC" if par_import else "capture_utc DESC, notifications.id DESC"
        with connexion(base) as db:
            return db.execute(
                f"""
                SELECT notifications.id, captures.id AS capture_id, capture_utc, source, expression
                FROM notifications
                JOIN captures ON captures.id = notifications.capture_id
                JOIN regles ON regles.id = notifications.regle_id
                ORDER BY {ordre}
                LIMIT 50
                """
            ).fetchall()

    @app.get("/notifications")
    def notifications():
        return render_template("notifications.html", notifications=lire_notifications())

    @app.get("/notifications/rss")
    def notifications_rss():
        flux = XML.Element("rss", {"version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom"})
        canal = XML.SubElement(flux, "channel")
        journal = url_for("notifications", _external=True)
        XML.SubElement(canal, "title").text = "Notifications · TSRadar"
        XML.SubElement(canal, "link").text = journal
        XML.SubElement(canal, "description").text = "Correspondances des règles de surveillance de TSRadar."
        XML.SubElement(canal, "language").text = "fr-ca"
        XML.SubElement(canal, "atom:link", {
            "href": url_for("notifications_rss", _external=True),
            "rel": "self",
            "type": "application/rss+xml",
        })
        for notification in lire_notifications(par_import=True):
            entree = XML.SubElement(canal, "item")
            XML.SubElement(entree, "title").text = texte_xml(notification["expression"])
            XML.SubElement(entree, "link").text = url_for(
                "capture", identifiant=notification["capture_id"], _external=True,
            )
            XML.SubElement(entree, "guid", isPermaLink="false").text = f"{journal}#notification-{notification['id']}"
            source = texte_xml(notification["source"])
            heure = heure_montreal(notification["capture_utc"])
            XML.SubElement(entree, "description").text = escape(f"{source} · Capture du {heure}")
        return Response(XML.tostring(flux, encoding="utf-8", xml_declaration=True), mimetype="application/rss+xml")

    return app