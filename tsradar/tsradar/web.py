from datetime import UTC, date, datetime, time, timedelta
from hmac import compare_digest
from html import escape
from io import BytesIO
from ipaddress import AddressValueError, IPv4Address
from pathlib import Path
import re
from secrets import token_hex
import subprocess
from urllib.parse import urlencode
from xml.etree import ElementTree as XML

from flask import Flask, Response, abort, redirect, render_template, request, send_file, session, url_for

from .arrondissements import ARRONDISSEMENTS, nom_arrondissement
from .base import MONTREAL, ajouter_regle, connexion, modifier_regle, rechercher
from .journal import (
    COLONNES_JOURNAL, FILTRES_COLONNES, lire_filtres_journal, lire_journal, lire_requetes_311, options_colonnes,
)
from .requetes311 import DELTA_MAX, DELTA_PAR_DEFAUT, actualisation_311, rapprocher_requete


CAPTURES_PAR_PAGE = 20
JOURNAL_PAR_PAGE = 50
COOKIE_DELTA = "tsradar_delta_311"
COOKIE_ARRONDISSEMENT = "tsradar_arrondissement"


def borne_utc(valeur, lendemain=False):
    if not valeur:
        return None
    jour = date.fromisoformat(valeur) + timedelta(days=int(lendemain))
    return datetime.combine(jour, time.min, MONTREAL).astimezone(UTC).isoformat(timespec="microseconds")


def texte_xml(valeur):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", valeur)


def version_git():
    projet = Path(__file__).resolve().parents[1]
    if not (projet / "pyproject.toml").is_file():
        return ""
    try:
        return subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=projet,
            capture_output=True, text=True, check=True, timeout=2,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def creer_app(base, *, reseau_local=False):
    app = Flask(__name__)
    hotes_locaux = ("127.0.0.1", "localhost")
    app.config.update(
        SECRET_KEY=token_hex(32),
        SESSION_COOKIE_SAMESITE="Strict",
        TRUSTED_HOSTS=None if reseau_local else hotes_locaux,
        TEMPLATES_AUTO_RELOAD=True,
    )
    app.jinja_env.globals["version_git"] = version_git()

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

    @app.template_filter("lien_code_postal")
    def lien_code_postal(code_postal):
        return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": f"{code_postal}, Canada"})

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

    def lire_page():
        page = request.args.get("page", 1, type=int)
        if not 1 <= page <= 2**31:
            abort(400, "Numéro de page invalide.")
        return page

    def delta_311():
        valeur = request.cookies.get(COOKIE_DELTA, type=int)
        return valeur if valeur is not None and 0 <= valeur <= DELTA_MAX else DELTA_PAR_DEFAUT

    def arrondissement_prefere():
        nom = request.cookies.get(COOKIE_ARRONDISSEMENT, "")
        return nom if nom in ARRONDISSEMENTS else ""

    @app.get("/a-propos")
    def a_propos():
        return render_template("a_propos.html")

    @app.get("/mises-a-jour")
    def mises_a_jour():
        with connexion(base) as db, db:
            db.execute("BEGIN")
            etat_311 = actualisation_311(db)
            nombre_311, derniere_311 = db.execute("SELECT count(*), max(creation_utc) FROM requetes_311").fetchone()
            nombre_radio, derniere_radio = db.execute("SELECT count(*), max(capture_utc) FROM captures").fetchone()
        return render_template(
            "mises_a_jour.html", etat_311=etat_311,
            nombre_311=nombre_311, derniere_311=derniere_311, nombre_radio=nombre_radio, derniere_radio=derniere_radio,
        )

    @app.route("/preferences", methods=["GET", "POST"])
    def preferences():
        if request.method == "GET":
            return render_template(
                "preferences.html", delta=delta_311(), delta_max=DELTA_MAX,
                arrondissement=arrondissement_prefere(), arrondissements=ARRONDISSEMENTS,
                enregistrees=request.args.get("enregistrees") == "1",
            )
        delta = request.form.get("delta_311", type=int)
        arrondissement = request.form.get("arrondissement", arrondissement_prefere())
        erreur = None
        if delta is None or not 0 <= delta <= DELTA_MAX:
            erreur = f"Indique un nombre entier de minutes entre 0 et {DELTA_MAX}."
        elif arrondissement and arrondissement not in ARRONDISSEMENTS:
            erreur = "Choisis un arrondissement dans la liste."
        if erreur:
            return render_template(
                "preferences.html", delta=request.form.get("delta_311", ""),
                delta_max=DELTA_MAX, erreur=erreur,
                arrondissement=arrondissement, arrondissements=ARRONDISSEMENTS,
            ), 400
        reponse = redirect(url_for("preferences", enregistrees=1), code=303)
        for cookie, valeur in ((COOKIE_DELTA, str(delta)), (COOKIE_ARRONDISSEMENT, arrondissement)):
            reponse.set_cookie(
                cookie, valeur, max_age=365 * 24 * 60 * 60,
                httponly=True, samesite="Strict", secure=request.is_secure,
            )
        return reponse

    @app.get("/captures")
    def captures():
        filtres = {
            champ: request.args.get(champ, "").strip()
            for champ in ("q", "source", "du", "au")
        }
        page = lire_page()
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
        delta = delta_311()
        with connexion(base) as db:
            ligne = db.execute("SELECT * FROM captures WHERE id = ?", (identifiant,)).fetchone()
            if ligne is None:
                abort(404)
            actualisation = actualisation_311(db)
            correspondance = rapprocher_requete(db, ligne["capture_utc"], delta) if actualisation else None
        return render_template(
            "capture.html", capture=ligne, correspondance=correspondance, actualisation=actualisation, delta=delta,
        )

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

    def champs_regle():
        return (request.form.get(cle, "") for cle in ("expression", "debut", "fin"))

    def lire_regle(db, identifiant):
        ligne = db.execute("SELECT * FROM regles WHERE id = ?", (identifiant,)).fetchone()
        if ligne is None:
            abort(404)
        return ligne

    def afficher_regles(db, *, erreur=None, selection=None, confirmer=False):
        lignes = db.execute("SELECT * FROM regles ORDER BY expression, debut, fin").fetchall()
        return render_template(
            "regles.html", regles=lignes, erreur=erreur, selection=selection, confirmer=confirmer,
        ), 400 if erreur else 200

    @app.route("/regles", methods=["GET", "POST"])
    def regles():
        with connexion(base) as db:
            if request.method == "GET":
                return afficher_regles(db)
            try:
                ajouter_regle(db, *champs_regle())
            except ValueError as erreur:
                return afficher_regles(db, erreur=str(erreur))
        return redirect(url_for("regles"), code=303)

    @app.route("/regles/<int(min=1, max=9223372036854775807):identifiant>", methods=["GET", "POST"])
    def regle(identifiant):
        with connexion(base) as db:
            if request.method == "GET":
                return afficher_regles(
                    db, selection=lire_regle(db, identifiant), confirmer=request.args.get("action") == "supprimer",
                )
            action = request.form.get("action")
            if action == "supprimer":
                with db:
                    db.execute("DELETE FROM regles WHERE id = ?", (identifiant,))
            elif action == "modifier":
                try:
                    if not modifier_regle(db, identifiant, *champs_regle()):
                        abort(404)
                except ValueError as erreur:
                    return afficher_regles(db, erreur=str(erreur), selection=lire_regle(db, identifiant))
            else:
                active = request.form.get("active")
                if action is not None or active not in {"0", "1"}:
                    abort(400, "État de surveillance invalide.")
                with db:
                    resultat = db.execute("UPDATE regles SET active = ? WHERE id = ?", (active, identifiant))
                    if resultat.rowcount == 0:
                        abort(404)
        return redirect(url_for("regles"), code=303)

    def lire_notifications():
        with connexion(base) as db:
            return db.execute(
                """
                SELECT notifications.id, captures.id AS capture_id, capture_utc, source, notifications.expression
                FROM notifications
                JOIN captures ON captures.id = notifications.capture_id
                ORDER BY notifications.id DESC
                LIMIT 50
                """
            ).fetchall()

    @app.get("/notifications")
    def ancien_journal():
        return redirect(
            url_for(
                "journal", page=request.args.get("page"), regle=request.args.get("regle"),
                toutes_311=request.args.get("toutes_311"), tri=request.args.get("tri"), sens=request.args.get("sens"),
                **{champ: request.args.get(champ) for champ in FILTRES_COLONNES},
            ),
            code=308,
        )

    @app.get("/journal")
    def journal():
        page = lire_page()
        mode = request.args.get("toutes_311")
        tri = request.args.get("tri", "date")
        if tri == "source":
            tri = "date"
        sens = request.args.get("sens", "desc")
        if tri not in COLONNES_JOURNAL or sens not in {"asc", "desc"}:
            abort(400, "Tri du Journal invalide.")
        colonnes_filtrees = {champ: request.args.get(champ, "").strip() for champ in FILTRES_COLONNES}
        if "arrondissement" not in request.args:
            colonnes_filtrees["arrondissement"] = arrondissement_prefere()
        colonnes_filtrees["arrondissement"] = nom_arrondissement(colonnes_filtrees["arrondissement"])
        erreur = None
        try:
            debut, fin = borne_utc(colonnes_filtrees["du"]), borne_utc(colonnes_filtrees["au"], lendemain=True)
            if debut and fin and debut >= fin:
                raise ValueError
        except (OverflowError, ValueError):
            erreur = "Choisis une plage de dates valide."
            debut = fin = None
        pagination = {
            "tri": tri, "sens": sens, "limite": JOURNAL_PAR_PAGE, "decalage": (page - 1) * JOURNAL_PAR_PAGE,
            "filtres": colonnes_filtrees, "bornes": (debut, fin),
        }
        with connexion(base) as db, db:
            db.execute("BEGIN")
            if mode is None:
                toutes_311 = not db.execute("SELECT EXISTS (SELECT 1 FROM regles)").fetchone()[0]
            else:
                toutes_311 = mode == "1"
            regle = "" if toutes_311 else request.args.get("regle", "")
            types = ("311",) if toutes_311 else ("311", "Radio", "Fusion")
            if colonnes_filtrees["type"] not in types:
                colonnes_filtrees["type"] = ""
            arrondissements, statuts = options_colonnes(db)
            filtres = () if toutes_311 else lire_filtres_journal(db)
            if erreur:
                occurrences, total = [], 0
            elif toutes_311:
                occurrences, total = lire_requetes_311(db, **pagination)
            else:
                occurrences, total = lire_journal(db, delta=delta_311(), regle=regle, **pagination)
        vue = {
            "regle": regle or None, "toutes_311": 1 if toutes_311 else (0 if mode == "0" else None),
            "tri": tri if tri != "date" else None, "sens": sens if sens != "desc" else None,
            **{champ: valeur or None for champ, valeur in colonnes_filtrees.items()},
        }
        if "arrondissement" in request.args:
            vue["arrondissement"] = colonnes_filtrees["arrondissement"]
        pages = max(1, (total + JOURNAL_PAR_PAGE - 1) // JOURNAL_PAR_PAGE)
        if not erreur and page > pages:
            return redirect(url_for("journal", page=pages, **vue))
        return render_template(
            "journal.html", occurrences=occurrences, filtres=filtres, regle=regle, colonnes=COLONNES_JOURNAL,
            page=page, pages=pages, total=total, toutes_311=toutes_311, tri=tri, sens=sens, vue=vue,
            colonnes_filtrees=colonnes_filtrees, champs_filtrables=FILTRES_COLONNES,
            arrondissements=arrondissements, statuts=statuts, types=types, erreur=erreur,
        ), 400 if erreur else 200

    @app.get("/notifications/rss")
    def notifications_rss():
        flux = XML.Element("rss", {"version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom"})
        canal = XML.SubElement(flux, "channel")
        journal = url_for("journal", _external=True)
        anciens_identifiants = url_for("ancien_journal", _external=True)
        XML.SubElement(canal, "title").text = "Notifications · TSRadar"
        XML.SubElement(canal, "link").text = journal
        XML.SubElement(canal, "description").text = "Correspondances des règles de surveillance de TSRadar."
        XML.SubElement(canal, "language").text = "fr-ca"
        XML.SubElement(canal, "atom:link", {
            "href": url_for("notifications_rss", _external=True),
            "rel": "self",
            "type": "application/rss+xml",
        })
        for notification in lire_notifications():
            entree = XML.SubElement(canal, "item")
            XML.SubElement(entree, "title").text = texte_xml(notification["expression"])
            XML.SubElement(entree, "link").text = url_for(
                "capture", identifiant=notification["capture_id"], _external=True,
            )
            XML.SubElement(entree, "guid", isPermaLink="false").text = (
                f"{anciens_identifiants}#notification-{notification['id']}"
            )
            source = texte_xml(notification["source"])
            heure = heure_montreal(notification["capture_utc"])
            XML.SubElement(entree, "description").text = escape(f"{source} · Capture du {heure}")
        return Response(XML.tostring(flux, encoding="utf-8", xml_declaration=True), mimetype="application/rss+xml")

    return app