import csv
import json
from pathlib import Path
import shutil
from subprocess import run
import sys

from flask import Flask
from jinja2 import ChoiceLoader, DictLoader, FileSystemLoader
import pytest

from ckanext.infoarbo import cli, local, mises_a_jour, preferences, terrain
from ckanext.infoarbo.local import creer_app
from ckanext.infoarbo.apercu import LIGNES_APERCU
from ckanext.infoarbo.views import creer_routes


CAPTURE = f"arbres-publics-20261208T012435569188427Z-{'a' * 64}.csv"
PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def portail(tmp_path):
    resultats, donnees, references = (tmp_path / nom for nom in ("result", "data", "references"))
    for dossier in (resultats, donnees / "snapshots", references):
        dossier.mkdir(parents=True)
    return creer_app(resultats, donnees, references).test_client(), resultats, donnees, references


@pytest.mark.parametrize(("options", "hote", "tls"), (
    ([], "127.0.0.1", None),
    (["--host", "0.0.0.0"], "0.0.0.0", None),
    (["--certificat", "certificat local.pem", "--cle", "cle locale.pem"], "127.0.0.1",
     ("certificat local.pem", "cle locale.pem")),
))
def test_commande_site_transmet_l_hote_le_port_et_les_chemins(monkeypatch, options, hote, tls):
    dossiers, options_flask = [], []

    def creer_app_test(*args):
        dossiers.append(args)
        return Flask(__name__)

    monkeypatch.setattr(Flask, "run", lambda self, **kwargs: options_flask.append(kwargs))
    monkeypatch.setattr(local, "creer_app", creer_app_test)
    monkeypatch.setattr(sys, "argv", ["infoarbo", "site", "--port", "8080", "--publication", "exports",
                                      "--donnees", "sources", "--references", "ref", *options])

    cli.main()

    assert dossiers == [(Path("exports"), Path("sources"), Path("ref"))]
    assert options_flask == [{"host": hote, "port": 8080, "use_reloader": True, "ssl_context": tls}]


@pytest.mark.parametrize("option", ("--certificat", "--cle"))
def test_commande_site_demande_le_certificat_et_la_cle(monkeypatch, capsys, option):
    monkeypatch.setattr(sys, "argv", ["infoarbo", "site", option, "local.pem"])

    with pytest.raises(SystemExit) as erreur:
        cli.main()

    assert erreur.value.code == 2
    assert "Fournis --certificat et --cle ensemble." in capsys.readouterr().err


def test_accueil_et_catalogue_des_artefacts(portail):
    client, resultats, donnees, references = portail
    (resultats / "distribution-dhp.png").write_bytes(b"graphique")
    (resultats / "suivi-annuel-CDNNDG.png").write_bytes(b"graphique annuel")
    (resultats / "suivi-mensuel-CDNNDG.png").write_bytes(b"graphique mensuel")
    (resultats / "suivi-mensuel-PMR.png").write_bytes(b"graphique mensuel")
    (resultats / "indicateurs-mensuels.csv").write_text("Mois\n2026-12\n", encoding="utf-8")
    (resultats / "SigleNom-CDNNDG.xlsx").write_bytes(b"classeur")
    (resultats / "siglenom_with_count-CDNNDG.csv").write_text("Sigle,Count\nAC,19\n", encoding="utf-8")
    (resultats / "infoarbo.duckdb").write_bytes(b"base")
    (donnees / "snapshots" / CAPTURE).write_text("Sigle\nAC\n", encoding="utf-8")
    (donnees / "canopee-2019.zip").write_bytes(b"archive")
    (donnees / "liste-arrondissements.csv").write_text(
        '"Nom officiel","Acronyme"\n"Côte-des-Neiges–Notre-Dame-de-Grâce","CDNNDG"\n', encoding="utf-8-sig",
    )
    (references / "canopee-2019.csv").write_text("arrondissement,canopee_pct\n", encoding="utf-8")
    (resultats / "distribution-dhp-brouillon.png").write_bytes(b"brouillon")

    assert client.get("/").location == "/infoarbo/"
    accueil = client.get("/infoarbo/").get_data(as_text=True)
    assert "<title>Info Arbo Montréal</title>" in accueil
    assert 'class="ia-marque" href="/infoarbo/">Info Arbo Montréal</a>' in accueil
    assert "Les arbres publics de Montréal" in accueil
    assert "/infoarbo/image/distribution-dhp.png" in accueil
    assert ">Explorer la distribution</a>" in accueil
    assert "Capture du 2026-12-08 à 01:24:35 UTC" in accueil
    assert "infoarbo.duckdb" not in accueil
    ordre = [accueil.index(f'id="{slug}"') for slug in ("analyses", "essences", "sources", "suivi")]
    assert ordre == sorted(ordre)
    cdnndg = accueil.split('id="arrondissement-CDNNDG">', 1)[1].split("</article>", 1)[0]
    for texte in ("Côte-des-Neiges–Notre-Dame-de-Grâce", "Classeur SigleNom", "Essences de CDN–NDG et nombre d’arbres",
                  "Suivi annuel — CDNNDG", "Suivi mensuel — CDNNDG"):
        assert texte in cdnndg
    pmr = accueil.split('id="arrondissement-PMR">', 1)[1].split("</article>", 1)[0]
    assert "<h3>PMR</h3>" in pmr and "Suivi mensuel — PMR" in pmr
    assert accueil.index('id="suivi"') < accueil.index("Indicateurs mensuels") < accueil.index('id="arrondissement-CDNNDG"')
    assert 'href="/infoarbo/#arrondissement-CDNNDG"' in client.get("/infoarbo/ressources/SigleNom-CDNNDG.xlsx").get_data(as_text=True)
    assert client.get("/infoarbo/assets/infoarbo.css").mimetype == "text/css"

    index = client.get("/infoarbo/catalogue.json").json["ressources"]
    assert {fichier["nom"] for fichier in index} == {
        "distribution-dhp.png", "suivi-annuel-CDNNDG.png", "suivi-mensuel-CDNNDG.png", "suivi-mensuel-PMR.png",
        "indicateurs-mensuels.csv", "SigleNom-CDNNDG.xlsx", "siglenom_with_count-CDNNDG.csv", CAPTURE,
        "liste-arrondissements.csv", "canopee-2019.zip", "canopee-2019.csv",
    }
    for fichier in index:
        assert client.get(fichier["vue"]).status_code == 200
        reponse = client.get(fichier["telechargement"])
        assert reponse.status_code == 200
        assert "attachment;" in reponse.headers["Content-Disposition"]
        assert reponse.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize("chemin", ("/infoarbo/", "/infoarbo/terrain", "/infoarbo/preferences", "/infoarbo/mises-a-jour"))
def test_attribution_et_version_dans_le_pied_de_page(tmp_path, monkeypatch, chemin):
    version = "a1b2c3d4" * 5
    monkeypatch.setenv("INFOARBO_VERSION", version)
    client = creer_app(tmp_path, tmp_path, tmp_path).test_client()
    (tmp_path / "batiments-municipaux.csv").touch()
    monkeypatch.setenv("INFOARBO_VERSION", "b" * 40)
    reponse = client.get(chemin)
    assert reponse.status_code == 200
    page = reponse.get_data(as_text=True)
    entete = page.split("</header>", 1)[0]
    assert "donnees.montreal.ca" not in entete
    assert 'href="/infoarbo/mises-a-jour"' not in entete
    pied = page.split("</main>", 1)[1]
    assert 'aria-label="Données et code source"' in pied
    assert 'href="https://donnees.montreal.ca/">Données ouvertes de Montréal</a>' in pied
    assert 'href="https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr" rel="license">CC BY-NC-SA 4.0' in pied
    assert "Bâtiments municipaux" not in pied
    assert f'href="https://github.com/joroy/arboville/commit/{version}"' in pied
    assert f'title="Commit {version}"' in pied
    assert f'<code>{version[:8]}</code>' in pied
    assert 'href="/infoarbo/mises-a-jour" aria-label="Mises à jour des données"' in pied
    assert ('aria-current="page"' in pied) == (chemin == "/infoarbo/mises-a-jour")
    assert ('href="/infoarbo/catalogue.json">Catalogue en JSON</a>' in pied) == (chemin == "/infoarbo/")


def test_gabarit_herite_du_theme_actif():
    app = Flask(__name__)
    app.jinja_loader = ChoiceLoader([
        DictLoader({"page.html": (
            "<head>{% block styles %}<link href='/theme.css'>{% endblock %}</head>"
            "{% block header %}<header>Navigation du thème</header>{% endblock %}"
            "{% block primary_content %}{% endblock %}"
            "{% block footer %}<footer>Pied de page du thème</footer>{% endblock %}"
        )}),
        FileSystemLoader(PROJECT / "ckanext" / "infoarbo" / "templates"),
    ])
    app.register_blueprint(creer_routes(dict, cadre="page.html"))
    page = app.test_client().get("/infoarbo/").get_data(as_text=True)
    for texte in ("/theme.css", "/infoarbo/assets/infoarbo.css", "Navigation du thème",
                   'href="/infoarbo/preferences">Préférences', 'href="/infoarbo/a-propos">À propos',
                   'href="/infoarbo/mises-a-jour" aria-label="Mises à jour des données"',
                   "Les arbres publics de Montréal", 'rel="license">CC BY-NC-SA 4.0', "Pied de page du thème"):
        assert texte in page


def test_a_propos_presente_la_derniere_capture(portail):
    client, _, donnees, _ = portail
    (donnees / "snapshots" / CAPTURE).touch()
    page = client.get("/infoarbo/a-propos").text
    assert "<h1>À propos</h1>" in page
    assert f'href="/infoarbo/ressources/{CAPTURE}"' in page
    assert 'href="/infoarbo/#sources"' in page


def test_page_des_mises_a_jour_sans_synchronisation(portail):
    client, *_ = portail
    page = client.get("/infoarbo/mises-a-jour")
    assert page.status_code == 200
    assert "Aucune synchronisation enregistrée" in page.text
    assert "Relevé arboricole" in page.text


@pytest.mark.parametrize("details", (False, True))
def test_page_des_mises_a_jour_affiche_les_statistiques_a_la_demande(portail, details):
    client, _, donnees, _ = portail
    (donnees / mises_a_jour.DOSSIER).mkdir()
    source = donnees / "camion_zones.geojson"
    source.write_text('{"type":"FeatureCollection","features":[{}]}', encoding="utf-8")
    mises_a_jour.enregistrer(donnees, {source.name: "premiere"})
    source.write_text('{"type":"FeatureCollection","features":[{},{}]}', encoding="utf-8")
    mises_a_jour.enregistrer(donnees, {source.name: "deuxieme"})

    page = client.get("/infoarbo/mises-a-jour", query_string={"details": "1"} if details else None)
    assert page.status_code == 200
    assert "Zones de camionnage" in page.text
    assert "Dernière synchronisation réussie" in page.text
    assert '<time datetime=' in page.text
    assert ("entités géographiques" in page.text) == details
    assert ("(+1)" in page.text) == details
    assert ("Versions observées récemment" in page.text) == details


@pytest.mark.parametrize("methode", ("GET", "POST"))
def test_ancienne_route_options_redirige_vers_les_preferences(portail, methode):
    client, *_ = portail
    reponse = client.open("/infoarbo/options?enregistrees=1", method=methode)
    assert reponse.status_code == 308
    assert reponse.location == "/infoarbo/preferences?enregistrees=1"


@pytest.mark.parametrize("valeurs", ({}, {"fond_carte": "inconnu"}, {"fond_carte": ["osm-gris"]}))
def test_prefere_le_fond_standard_si_le_cookie_ne_contient_pas_un_choix_valide(portail, valeurs):
    client, *_ = portail
    client.set_cookie(preferences.COOKIE, json.dumps({"depart": terrain.DEPART, "periode": 15,
                                                       "arrondissement": "", **valeurs}))
    page = client.get("/infoarbo/preferences").text
    assert 'type="radio" name="fond_carte" value="osm" checked' in page
    assert 'id="options-periode" name="periode" value="15"' in page

    reponse = client.post("/infoarbo/preferences", data={"depart": terrain.DEPART, "periode": "15",
                                                         "fond_carte": "inconnu"})
    assert reponse.status_code == 200
    assert "Choisis un fond de carte dans la liste." in reponse.text


@pytest.mark.parametrize("acronyme", ["CDNNDG", "PMR"])
def test_catalogue_publie_les_exports_et_le_pdf_par_arrondissement(portail, acronyme):
    client, resultats, *_ = portail
    exports = resultats / "siglenom"
    exports.mkdir()
    suffixe = f"-{acronyme}"
    pdf = f"SigleNom{suffixe}.pdf"
    fichiers = {
        f"SigleNom{suffixe}.xlsx": b"classeur",
        f"siglenom{suffixe}.csv": b"Sigle\nAC\n",
        f"siglenom_with_count{suffixe}.csv": b"Sigle,count_star()\nAC,1\n",
        pdf: b"%PDF-1.7",
    }
    for nom, contenu in fichiers.items():
        (exports / nom).write_bytes(contenu)
    (exports / f"siglenom{suffixe}.pdf").write_bytes(b"non publie")
    (resultats / "SigleNom-CDNNDG.xlsx").write_bytes(b"ancienne version")
    (exports / "SigleNom.xlsx").write_bytes(b"ancienne version")

    accueil = client.get("/infoarbo/").get_data(as_text=True)
    section = accueil.split(f'id="arrondissement-{acronyme}">', 1)[1].split("</article>", 1)[0]
    assert {fichier["nom"] for fichier in client.get("/infoarbo/catalogue.json").json["ressources"]} == fichiers.keys()
    for nom, contenu in fichiers.items():
        assert f'href="/infoarbo/ressources/{nom}"' in section
        reponse = client.get(f"/infoarbo/telecharger/{nom}")
        assert reponse.data == contenu
        assert reponse.headers["Content-Disposition"].startswith("attachment;")
        if acronyme == "CDNNDG":
            ancien_nom = nom.replace(suffixe, "")
            ancien_lien = client.get(f"/infoarbo/telecharger/{ancien_nom}")
            assert ancien_lien.data == contenu
            assert f"filename={nom}" in ancien_lien.headers["Content-Disposition"]
    page_pdf = client.get(f"/infoarbo/ressources/{pdf}").get_data(as_text=True)
    imprimer = f'class="ia-bouton" href="/infoarbo/pdf/{pdf}">Ouvrir pour imprimer'
    telecharger = f'class="ia-bouton ia-bouton-secondaire" href="/infoarbo/telecharger/{pdf}">Télécharger le PDF'
    assert page_pdf.index(imprimer) < page_pdf.index(telecharger)
    reponse = client.get(f"/infoarbo/pdf/{pdf}")
    assert reponse.mimetype == "application/pdf"
    assert reponse.headers["Content-Disposition"].startswith("inline;")
    assert reponse.data == fichiers[pdf]
    assert client.get(f"/infoarbo/pdf/SigleNom{suffixe}.xlsx").status_code == 404


def test_apercu_csv_borne_et_echappe(portail):
    client, resultats, *_ = portail
    chemin = resultats / "statistiques-dhp.csv"
    with chemin.open("w", encoding="utf-8", newline="") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(["Arrondissement", "DHP moyen"])
        ecrivain.writerow(["<script>texte</script>", 27.5])
        ecrivain.writerows([f"Ligne {i}", 24] for i in range(1, LIGNES_APERCU))
        ecrivain.writerow(["Ligne hors aperçu", 25])

    reponse = client.get("/infoarbo/ressources/statistiques-dhp.csv")
    contenu = reponse.get_data(as_text=True)
    assert reponse.status_code == 200
    assert '>Arrondissement <span aria-hidden="true">↕</span></a>' in contenu
    assert "&lt;script&gt;texte&lt;/script&gt;" in contenu
    assert "Ligne hors aperçu" not in contenu
    assert "Lignes 1 à 20 sur 21" in contenu
    assert '?page=2#apercu-csv">Suivante' in contenu
    derniere = client.get("/infoarbo/ressources/statistiques-dhp.csv?page=2").get_data(as_text=True)
    assert "Lignes 21 à 21 sur 21" in derniere
    assert "Ligne hors aperçu" in derniere
    assert '?page=1#apercu-csv">Début' in derniere
    assert 'aria-disabled="true">Suivante' in derniere
    assert client.get("/infoarbo/telecharger/statistiques-dhp.csv").data == chemin.read_bytes()
    assert client.get("/infoarbo/image/statistiques-dhp.csv").status_code == 404


@pytest.mark.parametrize("nom", ["statistiques-dhp.csv", CAPTURE])
def test_recherche_dans_toutes_les_pages_et_navigation(portail, nom):
    client, resultats, donnees, _ = portail
    dossier = donnees / "snapshots" if nom == CAPTURE else resultats
    with (dossier / nom).open("w", newline="", encoding="utf-8-sig") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(["Nom français", "Arrondissement"])
        ecrivain.writerows([f"Orme {i:03d}", "Montréal"] for i in range(25))
        ecrivain.writerows([f"Érable {i:03d}", "Montréal"] for i in range(41))
        ecrivain.writerow(["Érable à Giguère,\nnom révisé", "Lachine"])

    url = f"/infoarbo/ressources/{nom}"
    recherche = {"q": "ERABLE montreal"}
    premiere = client.get(url, query_string=recherche).get_data(as_text=True)
    assert "Lignes 1 à 20 sur 41" in premiere
    assert "Érable 000" in premiere and "Orme 000" not in premiere
    assert '?page=3&amp;q=ERABLE+montreal#apercu-csv">Fin' in premiere

    milieu = client.get(url, query_string={**recherche, "page": 2}).get_data(as_text=True)
    assert "Lignes 21 à 40 sur 41" in milieu
    assert "Érable 020" in milieu and "Érable 040" not in milieu
    assert '?page=1&amp;q=ERABLE+montreal#apercu-csv">Précédente' in milieu
    assert 'type="hidden" name="q" value="ERABLE montreal"' in milieu

    hors_limite = client.get(url, query_string={**recherche, "page": 500}).get_data(as_text=True)
    assert "Lignes 41 à 41 sur 41" in hors_limite
    assert "Érable 040" in hors_limite and "Érable 039" not in hors_limite

    multiligne = client.get(url, query_string={"q": "giguere revise"}).get_data(as_text=True)
    assert "Lignes 1 à 1 sur 1" in multiligne
    assert "Érable à Giguère,\nnom révisé" in multiligne
    aucun = client.get(url, query_string={"q": "inexistant"}).get_data(as_text=True)
    assert "Aucune ligne ne correspond" in aucun
    assert "Effacer la recherche" in aucun


@pytest.mark.parametrize("page", ["0", "-4", "invalide"])
def test_numero_de_page_invalide_ramene_au_debut(portail, page):
    client, resultats, *_ = portail
    (resultats / "total-fiches.csv").write_text("nb_fiches\n19\n", encoding="utf-8")
    reponse = client.get("/infoarbo/ressources/total-fiches.csv", query_string={"page": page})
    assert reponse.status_code == 200
    assert "Lignes 1 à 1 sur 1" in reponse.get_data(as_text=True)


@pytest.mark.parametrize("nom, entete, libelle", [
    ("total-fiches.csv", "nb_fiches", "Nombre d’arbres"),
    ("statistiques-dhp.csv", "Fiches avec DHP valide", "Arbres avec DHP valide"),
])
def test_apercu_nomme_les_arbres_et_preserve_le_csv(portail, nom, entete, libelle):
    client, resultats, *_ = portail
    contenu = f"{entete}\n19\n".encode("utf-8")
    (resultats / nom).write_bytes(contenu)

    page = client.get(f"/infoarbo/ressources/{nom}").get_data(as_text=True)
    assert f'>{libelle} <span aria-hidden="true">↕</span></a>' in page
    assert client.get(f"/infoarbo/telecharger/{nom}").data == contenu


@pytest.mark.parametrize("ordre, premier, en_tete", [("asc", 1, "ascending"), ("desc", 24, "descending")])
def test_tri_csv_avant_pagination_et_apres_recherche(portail, ordre, premier, en_tete):
    client, resultats, *_ = portail
    chemin = resultats / "statistiques-dhp.csv"
    with chemin.open("w", encoding="utf-8", newline="") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(["Arrondissement", "DHP"])
        ecrivain.writerows((f"Arbre {i:02}", i) for i in (12, 9, *range(24, 12, -1), *range(1, 9), 10, 11))
        ecrivain.writerows([("Hors filtre", 200), ("Arbre sans mesure", "")])
    url = "/infoarbo/ressources/statistiques-dhp.csv"
    suite = {"q": "arbre", "tri": 1, "ordre": ordre}
    page = client.get(url, query_string=suite).get_data(as_text=True)
    assert f'<th scope="col" aria-sort="{en_tete}">' in page
    assert page.split("<tbody>", 1)[1].lstrip().startswith(f"<tr><td>Arbre {premier:02}</td>")
    assert "Arbre sans mesure" not in page and "Hors filtre" not in page
    assert f'?page=2&amp;q=arbre&amp;tri=1&amp;ordre={ordre}#apercu-csv">Suivante' in page
    assert 'name="tri" value="1"' in page and f'name="ordre" value="{ordre}"' in page
    derniere = client.get(url, query_string={**suite, "page": 2}).get_data(as_text=True)
    assert "Lignes 21 à 25 sur 25" in derniere
    assert derniere.split("</tbody>", 1)[0].rstrip().endswith("<tr><td>Arbre sans mesure</td><td></td></tr>")


def test_tri_csv_texte_ignore_les_accents_et_les_indices_invalides(portail):
    client, resultats, *_ = portail
    (resultats / "arbres-par-rue.csv").write_text("Rue\nVerdun\nÉrables\nahuntsic\n", encoding="utf-8")
    url = "/infoarbo/ressources/arbres-par-rue.csv"
    texte = client.get(url, query_string={"tri": 0}).get_data(as_text=True)
    assert texte.index("<td>ahuntsic</td>") < texte.index("<td>Érables</td>") < texte.index("<td>Verdun</td>")
    invalide = client.get(url, query_string={"tri": 999}).get_data(as_text=True)
    assert "aria-sort" not in invalide
    assert invalide.index("<td>Verdun</td>") < invalide.index("<td>Érables</td>")


def test_cartes_et_exports_accessibles_depuis_le_catalogue(portail):
    client, resultats, *_ = portail
    assert client.get("/infoarbo/cartes").status_code == 404
    (resultats / "carte-arbres.json").write_text("{}", encoding="utf-8")
    (resultats / "carte-canopee.json").write_text("{}", encoding="utf-8")
    (resultats / "diversite-par-arrondissement.csv").write_text("arrondissement,genres\nLachine,5\n", encoding="utf-8")
    accueil = client.get("/infoarbo/").get_data(as_text=True)
    assert 'href="/infoarbo/cartes">Cartes des arbres publics' in accueil
    page = client.get("/infoarbo/cartes").get_data(as_text=True)
    assert 'data-carte-arbres="/infoarbo/telecharger/carte-arbres.json"' in page
    assert 'data-carte-canopee="/infoarbo/telecharger/carte-canopee.json"' in page
    assert 'id="carte-osm-arbres" data-carte-osm' in page
    assert 'data-agrandir-carte aria-controls="carte-osm-arbres" aria-expanded="false"' in page
    assert 'aria-label="Agrandir la carte"' in page
    assert 'src="/infoarbo/assets/leaflet/leaflet.js"' in page
    assert 'src="/infoarbo/assets/leaflet/leaflet-rotate-0.3.0.js"' in page
    assert 'href="/infoarbo/assets/leaflet/leaflet.css"' in page
    assert client.get("/infoarbo/assets/leaflet/leaflet.js").status_code == 200
    assert client.get("/infoarbo/assets/leaflet/leaflet-rotate-0.3.0.js").status_code == 200
    assert client.get("/infoarbo/ressources/diversite-par-arrondissement.csv").status_code == 200


@pytest.mark.parametrize(("page", "ancre", "exports"), (
    ("cartes", "#analyses", {"carte-arbres.json": "{}"}),
    ("terrain", "", {}),
    ("diversite", "#analyses", {"diversite-par-arrondissement.csv": "capture_utc,arrondissement\n",
                                "composition-taxonomique.csv": "capture_utc,arrondissement,niveau\n"}),
    ("ressources/arbres-par-rue.csv", "#analyses", {"arbres-par-rue.csv": "Rue,Arbres\nVerdun,2\n"}),
))
def test_lien_retour_au_catalogue(portail, page, ancre, exports):
    client, resultats, *_ = portail
    for nom, contenu in exports.items():
        (resultats / nom).write_text(contenu, encoding="utf-8")

    reponse = client.get(f"/infoarbo/{page}")

    assert reponse.status_code == 200
    assert f'href="/infoarbo/{ancre}">Retour</a>' in reponse.get_data(as_text=True)


def test_diversite_requiert_les_deux_exports(portail):
    client, resultats, *_ = portail
    (resultats / "diversite-par-arrondissement.csv").write_text("capture_utc,arrondissement\n", encoding="utf-8")
    assert client.get("/infoarbo/diversite").status_code == 404
    assert 'href="/infoarbo/diversite"' not in client.get("/infoarbo/").get_data(as_text=True)

    (resultats / "composition-taxonomique.csv").write_text("capture_utc,arrondissement\n", encoding="utf-8")
    reponse = client.get("/infoarbo/diversite")
    assert reponse.status_code == 200
    assert "Aucune donnée de diversité disponible" in reponse.get_data(as_text=True)


@pytest.mark.parametrize("parametres, selection, indicateur, ordre, valeur", [
    ({}, "Lachine", "effective", ("Lachine", "Verdun"), "6,5"),
    ({"arrondissement": "Verdun", "mesure": "richesse"}, "Verdun", "richesse", ("Verdun", "Lachine"), "14"),
    ({"arrondissement": "Inconnu", "mesure": "autre"}, "Lachine", "effective", ("Lachine", "Verdun"), "6,5"),
])
def test_graphiques_de_diversite(portail, parametres, selection, indicateur, ordre, valeur):
    client, resultats, *_ = portail
    (resultats / "diversite-par-arrondissement.csv").write_text(
        "capture_utc,arrondissement,arbres_classes_genre,nombre_de_genres,diversite_genres,"
        "arbres_classes_essence,nombre_d_essences,diversite_essences\n"
        "recente,Lachine,100,9,3.2,80,9,6.5\n"
        "recente,Verdun,60,6,2.3,40,14,5.1\n", encoding="utf-8",
    )
    (resultats / "composition-taxonomique.csv").write_text(
        "capture_utc,arrondissement,niveau,rang,prefixe,nom_exemple,arbres\n"
        "ancienne,Lachine,Genre,1,XX,Autre capture,100\n"
        "recente,Lachine,Essence,1,ACSA,Érable argenté,40\n"
        "recente,Verdun,Genre,1,UL,Orme,15\n"
        + "".join(
            f"recente,Lachine,Genre,{rang},A{lettre},Genre {rang},{20 if rang == 1 else 10}\n"
            for rang, lettre in enumerate("BCDEFGHIJ", 1)
        ), encoding="utf-8",
    )

    accueil = client.get("/infoarbo/").get_data(as_text=True)
    assert 'href="/infoarbo/diversite">Diversité des genres et des essences' in accueil
    reponse = client.get("/infoarbo/diversite", query_string=parametres)
    assert reponse.status_code == 200
    page = reponse.get_data(as_text=True)
    composition, comparaison = page.split('id="comparaison"', 1)
    assert f'value="{selection}" selected' in composition
    assert f'name="mesure" value="{indicateur}"' in composition
    assert f'value="{indicateur}" selected' in comparaison
    assert f'name="arrondissement" value="{selection}"' in comparaison
    assert comparaison.index(f"<dt>{ordre[0]}</dt>") < comparaison.index(f"<dt>{ordre[1]}</dt>")
    assert f'class="ia-diversite-valeur">{valeur}</span>' in comparaison
    assert 'aria-label="Genres"' in comparaison and 'aria-label="Essences"' in comparaison
    assert "Autre capture" not in composition
    if selection == "Lachine":
        assert "Érable argenté" in composition and 'class="ia-diversite-valeur">50 %</span>' in composition
        assert "Autres catégories" in composition and 'class="ia-diversite-valeur">10 %</span>' in composition
        assert "Genre 8" in composition and "Genre 9" not in composition
        assert "Orme" not in composition
    else:
        assert "Orme" in composition and 'class="ia-diversite-valeur">25 %</span>' in composition
        assert "Érable argenté" not in composition


def test_image_diffusee_avec_requetes_conditionnelles(portail):
    client, resultats, *_ = portail
    (resultats / "distribution-dhp.png").write_bytes(b"123456")
    url = "/infoarbo/image/distribution-dhp.png"
    reponse = client.get(url)
    assert reponse.mimetype == "image/png"
    assert reponse.data == b"123456"
    assert reponse.headers["Content-Disposition"].startswith("inline;")
    assert client.get(url, headers={"If-None-Match": reponse.headers["ETag"]}).status_code == 304
    partielle = client.get(url, headers={"Range": "bytes=0-2"})
    assert partielle.status_code == 206
    assert partielle.data == b"123"


def test_joyplot_interactif_avec_un_graphique_de_reference(portail):
    client, resultats, *_ = portail
    (resultats / "distribution-dhp.png").write_bytes(b"graphique")
    url = "/infoarbo/ressources/distribution-dhp.png"
    reference = client.get(url).get_data(as_text=True)
    assert "data-joyplot" not in reference

    (resultats / "distribution-dhp.json").write_text("{}", encoding="utf-8")
    page = client.get(url).get_data(as_text=True)
    assert 'data-joyplot="/infoarbo/telecharger/distribution-dhp.json"' in page
    assert "DHP minimal (cm)" in page
    assert 'id="joyplot-minimum" type="number" min="0" step="any" value="0"' in page
    assert 'id="joyplot-maximum-curseur" type="range" min="1" max="100" step="1" value="100"' in page
    assert 'id="joyplot-maximum" type="number" min="1" max="100" step="any" value="100"' in page
    assert "DHP maximal (cm)" in page and "Tous les déciles" in page
    assert "Arbres retenus" in page
    assert 'aria-label="Distribution du DHP par arrondissement"' in page
    assert 'aria-label="Indicateurs par arrondissement"' in page
    assert "/infoarbo/image/distribution-dhp.png" in page
    titre_donnees = "Données de la distribution du DHP"
    accueil = client.get("/infoarbo/").get_data(as_text=True)
    assert f'href="/infoarbo/ressources/distribution-dhp.json">{titre_donnees}</a>' in accueil
    donnees = client.get("/infoarbo/ressources/distribution-dhp.json").get_data(as_text=True)
    assert f"<h1>{titre_donnees}</h1>" in donnees
    assert client.get("/infoarbo/telecharger/distribution-dhp.json").json == {}
    for module in ("joyplot.mjs", "joyplot-modele.mjs"):
        reponse = client.get(f"/infoarbo/assets/{module}")
        assert reponse.status_code == 200
        assert reponse.mimetype in {"text/javascript", "application/javascript"}


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js requis pour tester le calcul JavaScript")
@pytest.mark.parametrize("minimum, maximum, retenues, moyenne, grands, mediane", [
    (0, 5, 0, None, None, None),
    (0, 60, 4, 26.25, 25, 17.5),
    (0, 100, 7, 365 / 7, 400 / 7, 60),
    (0, 231, 10, 695.5 / 9, 70, 80),
    (25, 80, 4, 61.25, 75, 70),
    (25.5, 80, 3, 220 / 3, 100, 80),
    (10.5, 24.5, 0, None, None, None),
    (230.5, 231, 1, None, 100, 231),
])
def test_calcule_deciles_sur_mesures_brutes_et_filtrees(minimum, maximum, retenues, moyenne, grands, mediane):
    module = PROJECT / "ckanext" / "infoarbo" / "assets" / "joyplot-modele.mjs"
    script = """
        const { calculerProfil } = await import(process.argv[1]);
        const arrondissement = { nom: "CDN", canopee: 26.1, ecartees: 2,
            mesures: [[10, 2], [25, 1], [60, 1], [80, 2], [100, 1], [100.5, 1], [230, 1], [231, 1]] };
        const [minimum, maximum] = process.argv.slice(2).map(Number);
        const grille = [minimum, (minimum + maximum) / 2, maximum];
        const calculer = (lissage) => calculerProfil(arrondissement, minimum, maximum, lissage, grille);
        console.log(JSON.stringify([calculer(5), calculer(8)]));
    """
    resultat = run(["node", "--input-type=module", "-e", script, module.as_uri(), str(minimum), str(maximum)],
                   capture_output=True, text=True, timeout=10, check=True)
    profil, lisse = json.loads(resultat.stdout)
    assert profil["retenues"] == retenues
    assert profil["ecartees"] == 12 - retenues
    assert profil["moyenne"] == (pytest.approx(moyenne) if moyenne is not None else None)
    assert profil["grandsDhp"] == grands
    assert profil["deciles"][4] == mediane
    assert profil["deciles"] == lisse["deciles"]
    if maximum == 60:
        assert profil["deciles"] == pytest.approx([10, 10, 10, 13, 17.5, 22, 28.5, 39, 49.5])
    if retenues:
        assert profil["densite"] != lisse["densite"]
    else:
        assert profil["deciles"] == [None] * 9
        assert profil["densite"] == [0] * 3


@pytest.mark.parametrize("nom", ["../.env", "%2e%2e%2fREADME.md", "non-publie.csv", "SigleNom.xlsx"])
def test_refuse_les_fichiers_hors_catalogue_ou_absents(portail, nom):
    client, resultats, *_ = portail
    (resultats / "non-publie.csv").write_text("privé", encoding="utf-8")
    assert client.get(f"/infoarbo/telecharger/{nom}").status_code == 404


@pytest.mark.parametrize("route", ["ressources", "telecharger"])
def test_ne_publie_pas_la_base_des_captures(portail, route):
    client, resultats, *_ = portail
    (resultats / "infoarbo.duckdb").write_bytes(b"ancienne base de publication")
    assert client.get(f"/infoarbo/{route}/infoarbo.duckdb").status_code == 404


def test_ignore_les_liens_symboliques_et_supporte_un_site_vide(portail, tmp_path):
    client, resultats, donnees, _ = portail
    prive = tmp_path / "prive.csv"
    prive.write_text("privé", encoding="utf-8")
    (resultats / "statistiques-dhp.csv").symlink_to(prive)
    (donnees / "snapshots").rmdir()
    (donnees / "snapshots").symlink_to(tmp_path, target_is_directory=True)
    (tmp_path / CAPTURE).write_text("privé", encoding="utf-8")

    assert "Aucune ressource publiée" in client.get("/infoarbo/").get_data(as_text=True)
    assert client.get("/infoarbo/catalogue.json").json == {"ressources": []}
    assert client.get("/infoarbo/telecharger/statistiques-dhp.csv").status_code == 404
    assert client.get(f"/infoarbo/telecharger/{CAPTURE}").status_code == 404


def test_export_statistiques_csv_reutilise_les_indicateurs(tmp_path, monkeypatch):
    fichier = tmp_path / "arbres.csv"
    fichier.write_text(
        "ARROND,ARROND_NOM,Sigle,Essence_latin,Essence_fr,DHP\n"
        "24,Lachine,AC,Acer,Érable,30\n"
        "24,Lachine,AC,Acer,Érable,90\n"
        "24,Lachine,AC,Acer,Érable,240\n"
        "24,Lachine,AC,Acer,Érable,0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("INFOARBO_PUBLICATION_DEST", str(tmp_path))
    monkeypatch.setenv("INFOARBO_STAT_CSV", str(fichier))
    monkeypatch.setenv("DUCKDB_AGENT_MODE", "0")
    resultat = run(["duckdb", "-batch", "-bail", "-f", "publication.sql"], cwd=PROJECT,
                   capture_output=True, text=True, timeout=15)
    assert resultat.returncode == 0, resultat.stderr

    def lire(nom):
        with (tmp_path / nom).open(encoding="utf-8", newline="") as source:
            return list(csv.reader(source))

    assert lire("statistiques-dhp.csv")[1] == ["Lachine", "3", "60.0", "90.0", "66.7"]
    assert lire("dhp-et-canopee-2019.csv")[1] == ["Lachine", "13.1", "60.0", "66.7"]
    assert lire("couverture-canopee.csv")[1] == ["1 / 19"]
    assert lire("fiches-par-arrondissement.csv")[1] == ["24", "Lachine", "4"]
    assert lire("total-fiches.csv")[1] == ["4"]
    assert lire("essences.csv")[1] == ["24", "Lachine", "AC", "Acer", "Érable", "4"]
    assert "DHP" in {ligne[0] for ligne in lire("champs.csv")[1:]}
