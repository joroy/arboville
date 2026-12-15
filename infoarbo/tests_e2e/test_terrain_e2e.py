from base64 import b64decode
import csv
import hashlib
from pathlib import Path
import subprocess
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
import pytest
from werkzeug.serving import make_server

from ckanext.infoarbo import terrain
from ckanext.infoarbo.local import creer_app


PROJET = Path(__file__).resolve().parents[1]
RUE_LONGUE = "CHARLES‑DE‑SALABERRY‑ET‑LOUIS‑HIPPOLYTE‑LA‑FONTAINE"
COLONNES_MUNICIPALES = (
    "INV_TYPE EMP_NO ARROND ARROND_NOM Rue Rue_cote No_civique Emplacement "
    "Sigle Essence_latin Essence_fr Essence_ang DHP Date_Releve Date_Plantation "
    "LOCALISATION Localisation_code CODE_PARC NOM_PARC Rue_de Rue_a Distance_pave "
    "Distance_ligne_rue Stationnement_jour Stationnement_heure District "
    "Arbre_remarquable Code_secteur Nom_secteur Coord_X Coord_Y Longitude Latitude"
).split()


@pytest.fixture(scope="session")
def base_url(tmp_path_factory):
    travail = tmp_path_factory.mktemp("site-terrain")
    donnees = travail / "data"
    captures = donnees / "snapshots"
    captures.mkdir(parents=True)
    resultats = travail / "publication"
    releve = donnees / "arbres-publics.csv"
    with releve.open("w", encoding="utf-8", newline="") as fichier:
        ecrivain = csv.DictWriter(fichier, COLONNES_MUNICIPALES)
        ecrivain.writeheader()
        ecrivain.writerows((
            {"EMP_NO": 42, "ARROND": 27, "ARROND_NOM": "Verdun", "INV_TYPE": "R", "Rue": "Rue de l’Église",
             "No_civique": "12", "LOCALISATION": "Devant le 12", "Sigle": "ACSA", "Essence_fr": "Érable argenté",
             "Essence_latin": "Acer saccharinum", "DHP": 32, "Date_Releve": "2022-06-01",
             "Rue_de": f"{RUE_LONGUE} AVENUE", "Rue_a": "MONKLAND AVENU",
             "Longitude": -73.57, "Latitude": 45.459},
            {"EMP_NO": 42, "ARROND": 24, "ARROND_NOM": "Lachine", "INV_TYPE": "H", "NOM_PARC": "Parc du quartier",
             "Sigle": "QURU", "Essence_fr": "Chêne rouge", "Essence_latin": "Quercus rubra",
             "DHP": 44, "Longitude": -73.65, "Latitude": 45.44},
            *({"EMP_NO": 500 + distance, "ARROND": 27, "ARROND_NOM": "Verdun", "INV_TYPE": "R",
               "Sigle": "ACSA", "Essence_fr": "Érable argenté", "Essence_latin": "Acer saccharinum", "DHP": 31,
               "Longitude": -73.57002, "Latitude": 45.4593 + distance / 111_320}
              for distance in (*range(35, 46), 51)),
        ))
    contenu = releve.read_bytes()
    empreinte = hashlib.sha256(contenu).hexdigest()
    (captures / f"arbres-publics-20261208T012435000000000Z-{empreinte}.csv").write_bytes(contenu)
    (donnees / "liste-arrondissements.csv").write_text(
        "Nom officiel,Acronyme\nVerdun,VER\nLachine,LAC\n", encoding="utf-8",
    )
    (donnees / "adresses.csv").write_text(
        "ADDR_DE,ADDR_A,ORIENTATION,GENERIQUE,LIEN,SPECIFIQUE,LATITUDE,LONGITUDE\n"
        "12,12,X,rue,de l',Église,45.4590,-73.57002\n"
        "14,14,X,rue,de l',Église,45.4593,-73.57002\n"
        "14,14,X,place,de l',Église,45.496,-73.611\n"
        "42,42,X,avenue,du,Parc,45.49,-73.60\n",
        encoding="utf-8",
    )
    (donnees / "entraves-travaux-en-cours.csv").write_text(
        "id,latitude,longitude,occupancy_name,reason_category,permit_permit_id,duration_start_date,duration_end_date\n"
        "demande-test,45.4593,-73.57003,Rue de l’Église,Excavation,OCC-TEST,2020-01-01T00:00:00Z,2099-01-01T00:00:00Z\n",
        encoding="utf-8",
    )
    (donnees / "impacts-entraves-travaux-en-cours.csv").write_text(
        "id_request,streetimpacttype,sidewalk_blockedtype,bikepath_blockedtype,name,fromname,toname\n"
        "demande-test,Voie de stationnement obstruée,Aucun impact / non applicable,Barrée,"
        "Rue de l’Église,rue A,rue B\n",
        encoding="utf-8",
    )
    publication = subprocess.run(
        ["just", "--set", "DATA_DIR", str(donnees), "--set", "PUBLICATION_DIR", str(resultats), "publier"],
        cwd=PROJET, capture_output=True, text=True, timeout=60,
    )
    assert publication.returncode == 0, publication.stdout + publication.stderr

    serveur = make_server("127.0.0.1", 0, creer_app(resultats, donnees, PROJET / "references"), threaded=True)
    fil = Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        yield f"http://127.0.0.1:{serveur.server_port}"
    finally:
        serveur.shutdown()
        fil.join(timeout=5)
        serveur.server_close()


@pytest.fixture(autouse=True)
def simuler_services_osm(page, monkeypatch):
    terrain.distance_osrm.cache_clear()
    monkeypatch.setenv("INFOARBO_OSRM_URL", "https://osrm.example")
    monkeypatch.setattr(terrain, "lire_json", lambda url: {"code": "Ok", "routes": [{"distance": 12500}]})
    tuile = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/kgAAAAASUVORK5CYII=")
    page.context.route("https://tile.openstreetmap.org/**", lambda route: route.fulfill(
        content_type="image/png", body=tuile,
    ))


@pytest.mark.parametrize("largeur", (390, 1280), ids=("mobile", "ordinateur"))
def test_selection_et_preparation_du_trajet(page, largeur):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto("/infoarbo/")
    page.get_by_role("link", name="Mode terrain").click()
    page.get_by_role("combobox", name="Adresse ou numéro d’emplacement").fill("42")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("link", name="Chêne rouge · nº 42")).to_be_visible()
    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    expect(carte.locator("path.leaflet-interactive")).to_have_count(2)
    page.get_by_role("link", name="Érable argenté · nº 42").click()

    expect(page.get_by_role("heading", name="Érable argenté · nº 42")).to_be_visible()
    expect(page.get_by_text("Devant le 12", exact=True)).to_be_visible()
    intersection = page.get_by_text(f"{RUE_LONGUE}/MONKLAND", exact=True)
    expect(page.get_by_text("Intersection", exact=True)).to_be_visible()
    expect(intersection).to_be_visible()
    assert intersection.evaluate("element => element.offsetHeight > parseFloat(getComputedStyle(element).lineHeight)")
    assert intersection.evaluate("element => element.scrollWidth === element.clientWidth")
    expect(page.get_by_text("Capture arboricole du 2026-12-07 20:24, heure de Montréal.")).to_be_visible()
    expect(carte.locator("path.leaflet-interactive")).to_have_count(1)
    expect(carte.locator("img.leaflet-tile-loaded[src*='/19/']").first).to_be_visible()
    expect(carte.get_by_role("link", name="Contributeurs d’OpenStreetMap")).to_be_visible()

    lien = page.get_by_role("link", name="Voir dans Street View")
    expect(lien).to_have_class("ia-bouton ia-bouton-secondaire")
    panorama = urlsplit(lien.get_attribute("href"))
    assert panorama.netloc == "www.google.com"
    assert parse_qs(panorama.query)["viewpoint"] == ["45.459000,-73.570000"]

    page.context.route("https://www.google.com/maps/**", lambda route: route.fulfill(
        content_type="text/plain; charset=utf-8", body="Itinéraire de test",
    ))
    with page.expect_popup() as ouverture:
        page.get_by_role("link", name="Itinéraire Google Maps").click()
    trajet = ouverture.value
    expect(trajet.get_by_text("Itinéraire de test")).to_be_visible()
    parametres = parse_qs(urlsplit(trajet.url).query)
    assert parametres["origin"] == ["6960 avenue Darlington, Montréal, QC"]
    assert parametres["destination"] == ["12 Rue de l’Église, Montréal, QC"]
    assert parametres["travelmode"] == ["driving"]
    trajet.close()

    expect(page.get_by_role("region", name="Distance routière estimée")).to_contain_text("12,5 km à l’aller")
    expect(page.get_by_role("button", name="Estimer le coût")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") == largeur


def test_adresse_officielle_avec_arbre_voisin_et_entrave(page, monkeypatch):
    page.goto("/infoarbo/terrain")
    page.get_by_role("combobox", name="Adresse ou numéro d’emplacement").fill("14 rue de l'eglise, Montreal")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("link", name="14 place de l'Église")).to_be_visible()
    page.get_by_role("link", name="14 rue de l'Église").click()
    expect(page.get_by_role("heading", name="Arbres à proximité")).to_be_visible()
    expect(page.get_by_role("heading", name="Érable argenté · nº 42")).to_be_visible()
    expect(page.get_by_text("Arbre le plus proche du 14 rue de l'Église · 33 m")).to_be_visible()
    expect(page.get_by_text("Acer saccharinum", exact=True)).to_be_visible()
    expect(page.get_by_text("ACSA", exact=True)).to_be_visible()
    expect(page.get_by_text("Coordonnées de l’adresse · 45.459300, -73.570020")).to_be_visible()
    acces = page.get_by_role("region", name="Accès au site")
    expect(acces.get_by_text("Permis OCC-TEST", exact=False)).to_be_visible()
    expect(acces.get_by_text("entre rue A et rue B", exact=False)).to_be_visible()
    expect(acces.get_by_text("Chaussée · Voie de stationnement obstruée", exact=True)).to_be_visible()
    expect(acces.get_by_text("Voie cyclable · Barrée", exact=True)).to_be_visible()
    expect(acces.get_by_text("Aucun impact / non applicable")).to_have_count(0)
    expect(page.get_by_role("link", name="Vérifier le réseau de camionnage")).to_have_count(0)
    proches = page.get_by_role("region", name="Arbres à proximité")
    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    expect(proches.get_by_role("listitem")).to_have_count(2)
    expect(proches.get_by_text("Page 1 sur 5 · 10 arbres")).to_be_visible()
    expect(proches.get_by_text("La liste est limitée", exact=False)).to_have_count(0)
    expect(proches.get_by_role("listitem").first).to_contain_text("(DHP - 32 cm)")
    expect(carte.locator("path.leaflet-interactive")).to_have_count(3)
    arbre_sur_carte = carte.locator('path[fill="#005eb8"]')
    expect(arbre_sur_carte).to_have_count(1)
    expect(carte.locator('path[fill="#a6192e"]')).to_have_count(1)
    expect(carte.locator('path[fill="#146051"]')).to_have_count(1)
    expect(proches.get_by_role("link", name="Érable argenté · nº 42")).to_have_attribute("aria-current", "true")
    expect(carte.locator("img.leaflet-tile-loaded[src*='/19/']").first).to_be_visible()
    expect(carte.get_by_role("button", name="Zoom avant")).to_have_attribute("aria-disabled", "true")
    carte.get_by_role("button", name="Zoom arrière").click()
    expect(carte.locator("img.leaflet-tile-loaded[src*='/18/']").first).to_be_visible()
    expect(carte.locator(".leaflet-zoom-anim")).to_have_count(0)
    proches.get_by_role("link", name="Suivante").click()
    expect(proches.get_by_text("Page 2 sur 5 · 10 arbres")).to_be_visible()
    expect(proches.get_by_role("link", name="Érable argenté · nº 536")).to_be_visible()
    proches.get_by_role("link", name="Fin").click()
    expect(proches.get_by_text("Page 5 sur 5 · 10 arbres")).to_be_visible()
    expect(proches.get_by_role("listitem")).to_have_count(2)
    expect(proches.get_by_role("link", name="Érable argenté · nº 542")).to_be_visible()
    expect(proches.get_by_role("link", name="Érable argenté · nº 543")).to_be_visible()
    expect(proches.get_by_role("link", name="Suivante")).to_have_count(0)
    expect(carte.locator("path.leaflet-interactive")).to_have_count(3)
    expect(arbre_sur_carte).to_have_count(0)
    assert "543" in carte.get_attribute("data-points-terrain")
    proches.get_by_role("link", name="Début").click()
    expect(proches.get_by_text("Page 1 sur 5 · 10 arbres")).to_be_visible()

    def simuler_montreal(url):
        assert parse_qs(urlsplit(url).query) == {"q": ["14 rue de l'Église"]}
        return {"items": [{"id": "AR00000001-14", "houseNumber": "14",
                           "street": {"fullStreetName": {"nameFr": "rue de l’Église"}},
                           "coordinates": {"lat": 45.4593, "lon": -73.57002}}]}

    lien = page.get_by_role("link", name="Consulter les entraves et travaux")
    expect(lien).to_be_visible()
    with monkeypatch.context() as contexte:
        contexte.setattr(terrain, "lire_json", simuler_montreal)
        redirection = page.request.get(lien.get_attribute("href"), max_redirects=0)
    assert redirection.status == 302
    destination = urlsplit(redirection.headers["location"])
    assert destination.netloc == "montreal.ca"
    assert parse_qs(destination.query) == {"location": ["AR00000001-14"], "page": ["1"]}

    proches.get_by_role("link", name="Érable argenté · nº 535").click()
    expect(page.get_by_role("heading", name="Érable argenté · nº 535")).to_be_visible()
    expect(page.get_by_text("Coordonnées de l’arbre · 45.459614, -73.570020")).to_be_visible()
    expect(proches.get_by_role("link", name="Érable argenté · nº 535")).to_have_attribute("aria-current", "true")
    expect(carte.locator("path.leaflet-interactive")).to_have_count(3)
    expect(arbre_sur_carte).to_have_count(1)
    arbre_sur_carte.click()
    expect(carte.get_by_text("Arbre sélectionné · nº 535", exact=True)).to_be_visible()
    page.get_by_role("combobox", name="Adresse ou numéro d’emplacement").fill("999999")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("status")).to_have_text("Aucun arbre ni aucune adresse officielle ne correspond à la recherche.")


def test_distance_openstreetmap_affichee_des_la_recherche(page, monkeypatch, tmp_path):
    monkeypatch.delenv("INFOARBO_OSRM_URL", raising=False)
    monkeypatch.setattr(terrain, "gettempdir", lambda: tmp_path)

    def simuler_osrm(url):
        assert url.startswith(terrain.OSRM_PUBLIC + "/route/v1/driving/")
        return {"code": "Ok", "routes": [{"distance": 12500}]}

    monkeypatch.setattr(terrain, "lire_json", simuler_osrm)
    page.goto("/infoarbo/terrain?q=12+rue+de+l%27eglise")
    trajet = page.get_by_role("region", name="Distance routière estimée")
    expect(trajet).to_contain_text("12,5 km à l’aller")
    expect(trajet.get_by_role("button")).to_have_count(0)


def test_suggestion_emplacement_au_clavier(page):
    page.goto("/infoarbo/terrain")
    champ = page.get_by_role("combobox", name="Adresse ou numéro d’emplacement")
    champ.fill("#0042")
    option = page.get_by_role("option", name="Emplacement nº 42")
    expect(option).to_be_visible()
    champ.press("Escape")
    expect(option).to_be_hidden()
    expect(champ).to_have_value("#0042")

    champ.fill("42")
    expect(page.get_by_role("option")).to_have_text(["42 avenue du Parc", "Emplacement nº 42"])
    champ.press("ArrowDown")
    expect(page.get_by_role("option", name="42 avenue du Parc")).to_have_attribute("aria-selected", "true")
    champ.press("ArrowDown")
    expect(option).to_have_attribute("aria-selected", "true")
    champ.press("Enter")
    expect(page.get_by_role("link", name="Érable argenté · nº 42")).to_be_visible()
    expect(page.get_by_role("link", name="Chêne rouge · nº 42")).to_be_visible()


@pytest.mark.browser_context_args(viewport={"width": 390, "height": 860}, has_touch=True)
def test_suggestion_adresse_sur_mobile(page):
    page.goto("/infoarbo/terrain")
    champ = page.get_by_role("combobox", name="Adresse ou numéro d’emplacement")
    champ.fill("14 rue de l'egl")
    option = page.get_by_role("option", name="14 rue de l'Église")
    expect(option).to_be_visible()
    option.tap()
    expect(champ).to_have_value("14 rue de l'Église")
    expect(page.get_by_role("link", name="14 rue de l'Église")).to_be_visible()
