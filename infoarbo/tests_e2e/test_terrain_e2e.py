from base64 import b64decode
import csv
import hashlib
import json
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
             "Localisation_code": "CODE-RELEVE", "Stationnement_jour": "MA", "Stationnement_heure": "08:30-11:30",
             "Rue_de": f"{RUE_LONGUE} AVENUE", "Rue_a": "MONKLAND AVENU",
             "Distance_pave": 4.5, "Distance_ligne_rue": 5.5, "Longitude": -73.57, "Latitude": 45.459},
            {"EMP_NO": 42, "ARROND": 24, "ARROND_NOM": "Lachine", "INV_TYPE": "H", "NOM_PARC": "Parc du quartier",
             "Sigle": "QURU", "Essence_fr": "Chêne rouge", "Essence_latin": "Quercus rubra",
             "DHP": 44, "Longitude": -73.65, "Latitude": 45.44},
            *({"EMP_NO": 500 + distance, "ARROND": 27, "ARROND_NOM": "Verdun", "INV_TYPE": "R",
               "Sigle": "ACSAXX", "Essence_fr": "Érable argenté", "Essence_latin": "Acer saccharinum", "DHP": distance,
               "NOM_PARC": "Parc Wilson" if distance == 51 else "",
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
        "20,20,X,rue,des,Ateliers,45.4593,-73.56915\n"
        "42,42,X,avenue,du,Parc,45.49,-73.60\n"
        "5085,5085,X,chemin,de la,Côte-Saint-Antoine,45.478894,-73.610623\n",
        encoding="utf-8",
    )
    (donnees / "batiments-municipaux.csv").write_text(
        'buildingid,buildingName,address\n3237,ATELIERS MUNICIPAUX,"20 Rue des Ateliers, Montréal"\n',
        encoding="utf-8",
    )
    (donnees / "camion_zones.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {
            "type": "Polygon", "coordinates": [[[-73.571, 45.458], [-73.569, 45.458],
                                                 [-73.569, 45.460], [-73.571, 45.460], [-73.571, 45.458]]],
        }}],
    }), encoding="utf-8")
    (donnees / "quartierreferencehabitation.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [{"type": "Feature", "properties": {
            "no_qr": "1", "nom_qr": "Quartier A", "nom_mun": "Montréal", "nom_arr": "Verdun",
        }, "geometry": {"type": "Polygon", "coordinates": [[
            [-73.58, 45.45], [-73.56, 45.45], [-73.56, 45.47], [-73.58, 45.47], [-73.58, 45.45],
        ]]}}],
    }), encoding="utf-8")
    entrave = {"id": "demande-test", "latitude": 45.4593, "longitude": -73.57003,
               "occupancy_name": "Rue de l’Église", "reason_category": "Excavation",
               "permit_permit_id": "OCC-2612BO08486405", "duration_start_date": "2020-01-01T00:00:00Z",
               "duration_end_date": "2099-01-01T00:00:00Z"}
    for jour in ("mon", "tue", "wed", "thu", "fri"):
        prefixe = f"duration_days_{jour}_"
        entrave.update({prefixe + "active": "t", prefixe + "all_day_round": "f",
                        prefixe + "start_time": "05:00", prefixe + "end_time": "13:00"})
    with (donnees / "entraves-travaux-en-cours.csv").open("w", encoding="utf-8", newline="") as fichier:
        ecrivain = csv.DictWriter(fichier, list(entrave))
        ecrivain.writeheader()
        ecrivain.writerow(entrave)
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
    for motif in ("https://tile.openstreetmap.org/**", "https://tile.opentopomap.org/**",
                  "https://tiles.maps.eox.at/**", "https://*.tile-cyclosm.openstreetmap.fr/**",
                  "https://ws.mapserver.transports.gouv.qc.ca/swtq?*"):
        page.context.route(motif, lambda route: route.fulfill(content_type="image/png", body=tuile))


@pytest.mark.parametrize("largeur", (390, 1280), ids=("mobile", "ordinateur"))
def test_selection_et_preparation_du_trajet(page, largeur):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto("/infoarbo/")
    page.get_by_role("link", name="Mode terrain").click()
    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("42")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("link", name="Chêne rouge · nº 42")).to_be_visible()
    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    expect(carte.locator("path.leaflet-interactive")).to_have_count(2)
    carte.evaluate("element => element.dataset.testSelection = 'même carte'")
    page.get_by_role("link", name="Érable argenté · nº 42").click()

    expect(page.get_by_role("heading", name="Érable argenté · nº 42")).to_be_visible()
    expect(carte).to_have_attribute("data-test-selection", "même carte")
    expect(page.get_by_text("Devant le 12", exact=True)).to_be_visible()
    details = page.locator(".ia-terrain-details")
    expect(details.get_by_text("Nom français", exact=True)).to_be_visible()
    expect(details.get_by_text("Érable argenté", exact=True)).to_be_visible()
    expect(details.get_by_text("Code de localisation", exact=True)).to_have_count(0)
    expect(details.get_by_text("Distance du pavé", exact=True)).to_have_count(0)
    expect(details.get_by_text("Distance de la ligne de rue", exact=True)).to_have_count(0)
    expect(details.get_by_text("Interdiction de stationnement au relevé", exact=True)).to_be_visible()
    expect(details.get_by_text("Mardi · 08:30-11:30", exact=True)).to_be_visible()
    intersection = page.get_by_text(f"{RUE_LONGUE}/MONKLAND", exact=True)
    expect(page.get_by_text("Intersection", exact=True)).to_be_visible()
    expect(intersection).to_be_visible()
    assert intersection.evaluate("element => element.offsetHeight > parseFloat(getComputedStyle(element).lineHeight)")
    assert intersection.evaluate("element => element.scrollWidth === element.clientWidth")
    expect(page.get_by_text("Capture arboricole du 2026-12-07 20:24, heure de Montréal.")).to_be_visible()
    expect(carte.locator("path.leaflet-interactive")).to_have_count(1)
    expect(carte.locator("img.leaflet-tile-loaded[src*='/19/']").first).to_be_visible()
    expect(carte.get_by_role("link", name="Contributeurs d’OpenStreetMap")).to_be_visible()

    lien = page.get_by_role("link", name="Street View")
    expect(lien).to_have_class("ia-bouton ia-bouton-secondaire")
    panorama = urlsplit(lien.get_attribute("href"))
    assert panorama.netloc == "www.google.com"
    assert parse_qs(panorama.query)["viewpoint"] == ["45.459000,-73.570000"]

    page.context.route("https://www.google.com/maps/**", lambda route: route.fulfill(
        content_type="text/plain; charset=utf-8", body="Itinéraire de test",
    ))
    with page.expect_popup() as ouverture:
        page.get_by_role("link", name="Google Maps").click()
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


@pytest.mark.parametrize("largeur", (390, 1280), ids=("mobile", "ordinateur"))
def test_adresse_officielle_avec_arbre_voisin_et_entrave(page, largeur):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto("/infoarbo/terrain")
    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("14 rue de l'eglise, Montreal")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("link", name="14 place de l'Église")).to_be_visible()
    page.get_by_role("link", name="14 rue de l'Église").click()
    expect(page.get_by_role("heading", name="Arbres à proximité")).to_have_count(0)
    expect(page.get_by_role("heading", name="Érable argenté · nº 42")).to_be_visible()
    expect(page.get_by_text("Arbre le plus proche du 14 rue de l'Église · 33 m")).to_be_visible()
    expect(page.get_by_text("Acer saccharinum", exact=True)).to_be_visible()
    expect(page.get_by_text("ACSA", exact=True)).to_be_visible()
    expect(page.get_by_text("Coordonnées de l’adresse · 45.459300, -73.570020")).to_be_visible()
    acces = page.get_by_role("region", name="Accès au site")
    permis = acces.get_by_role("link", name="Permis OCC-2612BO08486405", exact=True)
    url_permis = "https://services.montreal.ca/cartes/entraves/OCC-2612BO08486405"
    expect(permis).to_have_attribute("href", url_permis)
    page.context.route(url_permis, lambda route: route.fulfill(content_type="text/plain", body="Carte du permis"))
    with page.expect_popup() as ouverture:
        permis.click()
    carte_permis = ouverture.value
    expect(carte_permis).to_have_url(url_permis)
    carte_permis.close()
    expect(acces.get_by_text("entre rue A et rue B", exact=False)).to_be_visible()
    expect(acces.get_by_text("Chaussée – Voie de stationnement obstruée", exact=True)).to_be_visible()
    expect(acces.get_by_text("Voie cyclable – Barrée", exact=True)).to_be_visible()
    expect(acces.get_by_text("En semaine de 5 h 00 à 13 h 00", exact=False)).to_be_visible()
    expect(acces.get_by_role("link", name="Consulter les entraves et travaux")).to_have_count(0)
    expect(acces.get_by_text("Sur place, vérifiez", exact=False)).to_have_count(0)
    expect(acces.get_by_text("Aucun impact / non applicable")).to_have_count(0)
    expect(page.get_by_role("link", name="Vérifier le réseau de camionnage")).to_have_count(0)
    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    etiquettes = carte.locator(".ia-terrain-etiquette a")
    expect(etiquettes).to_have_count(10)
    expect(carte.locator("path.leaflet-interactive")).to_have_count(11)
    arbre_sur_carte = carte.locator('path[fill="#005eb8"]')
    expect(arbre_sur_carte).to_have_count(1)
    adresse_sur_carte = carte.locator('path[fill="#a6192e"]')
    expect(adresse_sur_carte).to_have_count(1)
    expect(carte.locator('path[fill="#146051"]')).to_have_count(9)
    premier = carte.get_by_role("link", name="ACSA (32 cm)", exact=True)
    dernier = carte.get_by_role("link", name="ACSA (43 cm)", exact=True)
    expect(premier).to_have_attribute("aria-current", "true")
    expect(dernier).to_be_visible()
    expect(carte.get_by_role("link", name="ACSA (44 cm)", exact=True)).to_have_count(0)
    expect(carte.get_by_role("link", name="nº 42", exact=False)).to_have_count(0)
    arbre_sur_carte.hover()
    expect(carte.get_by_role("tooltip")).to_contain_text("nº 42")
    expect(carte.locator("img.leaflet-tile-loaded").first).to_be_visible()
    assert etiquettes.evaluate_all("""liens => {
        const rectangles = liens.map(lien => lien.getBoundingClientRect());
        return rectangles.every((a, index) => rectangles.slice(index + 1).every(b =>
            a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
    }""")

    carte.click(position={"x": 12, "y": 100})
    expect(etiquettes.filter(visible=True)).to_have_count(10)
    expect(premier).to_have_attribute("aria-current", "true")

    source_tuile = carte.locator("img.leaflet-tile-loaded").first.get_attribute("src")
    zoom_initial = int(urlsplit(source_tuile).path.split("/")[1])
    carte.get_by_role("button", name="Zoom arrière").click()
    expect(carte.locator(".leaflet-zoom-anim")).to_have_count(0)
    tuiles_zoom = carte.locator(f"img.leaflet-tile-loaded[src*='/{zoom_initial - 1}/']")
    tuile = tuiles_zoom.first.element_handle()
    assert tuile is not None
    url_initiale = page.url
    url_arbre = dernier.evaluate("lien => lien.href")
    requetes_trajet = []
    motif_trajet = "**/terrain?*fragment=trajet"
    page.route(motif_trajet, requetes_trajet.append)
    with page.expect_request(motif_trajet):
        dernier.click()
        expect(page.get_by_role("heading", name="Érable argenté · nº 543")).to_be_visible()
    expect(page).to_have_url(url_arbre)
    expect(page.get_by_text("Coordonnées de l’arbre · 45.459686, -73.570020")).to_be_visible()
    expect(dernier).to_have_attribute("aria-current", "true")
    expect(carte.locator("path.leaflet-interactive")).to_have_count(11)
    expect(arbre_sur_carte).to_have_count(1)
    expect(page.get_by_text("Calcul de la distance…")).to_be_visible()
    assert tuile.evaluate("element => element.isConnected")
    requetes_trajet[0].continue_()
    page.unroute(motif_trajet)
    expect(page.get_by_role("region", name="Distance routière estimée")).to_contain_text("12,5 km")

    page.go_back()
    expect(page).to_have_url(url_initiale)
    expect(premier).to_have_attribute("aria-current", "true")
    page.go_forward()
    expect(page).to_have_url(url_arbre)
    expect(dernier).to_have_attribute("aria-current", "true")
    assert tuile.evaluate("element => element.isConnected")

    adresse_sur_carte.click()
    carte.get_by_role("link", name="14 rue de l'Église", exact=True).click()
    expect(premier).to_have_attribute("aria-current", "true")
    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("999999")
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


def test_transit_sans_autorisation_gps_permet_la_recherche_manuelle(page):
    page.add_init_script("""navigator.geolocation.watchPosition = (succes, erreur) => {
        setTimeout(() => erreur({code: 1}), 0);
        return 1;
    };""")
    page.goto("/infoarbo/terrain")
    expect(page.get_by_role("button", name="Votre position", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Mode transit", exact=True).click()
    expect(page.locator("[data-statut-gps]")).to_contain_text("Autorise la localisation")
    page.get_by_role("combobox").fill("42")
    page.get_by_role("button", name="Rechercher").click()
    expect(page.get_by_role("link", name="Chêne rouge · nº 42")).to_be_visible()


def test_transit_suit_le_gps_et_accepte_une_destination(page):
    page.set_viewport_size({"width": 390, "height": 860})
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 45.4593, "longitude": -73.57002})
    page.goto("/infoarbo/")
    page.get_by_label("Menu InfoArbo", exact=True).first.click()
    page.get_by_role("link", name="Préférences", exact=True).click()
    depart = page.get_by_role("combobox", name="Adresse de départ en mode terrain")
    depart.fill("14 rue de l'eglsie")
    page.get_by_role("option", name="14 rue de l'Église", exact=True).click()
    expect(depart).to_have_value("14 rue de l'Église")
    page.get_by_label("Période de mise à jour GPS (secondes)").fill("1")
    page.get_by_label("Nombre maximal d’arbres sur la carte du mode terrain").fill("3")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_have_text("Préférences enregistrées.")
    page.get_by_role("link", name="Mode terrain", exact=True).click()
    transit = page.get_by_role("button", name="Mode transit", exact=True)
    statut = page.locator("[data-camionnage]")
    adresse = page.locator("[data-adresse-indicative]")
    transit.click()
    expect(transit).to_have_attribute("aria-pressed", "true")
    expect(statut).to_contain_text("Votre position · Zone interdite au transit des camions")
    assert parse_qs(urlsplit(page.url).query) == {"camionnage": ["1"]}
    expect(adresse).to_be_visible()
    indication = adresse.text_content()
    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    expect(carte.get_by_role("link", name="ACSA (32 cm)")).to_be_visible()
    expect(carte.locator(".ia-terrain-etiquette a")).to_have_count(3)

    with page.expect_response(lambda reponse: reponse.url.endswith("/terrain/camionnage")
                              and reponse.request.post_data_json["longitude"] == -73.57003):
        page.context.set_geolocation({"latitude": 45.4593, "longitude": -73.57003})
    expect(adresse).to_have_text(indication)
    page.context.set_geolocation({"latitude": 45.44, "longitude": -73.65})
    expect(statut).to_contain_text("Hors des zones d’interdiction cartographiées")
    expect(adresse).to_be_hidden()
    expect(carte.get_by_role("link", name="QURU (44 cm)")).to_be_visible()

    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("14 rue de l’ég")
    page.get_by_role("option", name="14 rue de l'Église").click()
    page.get_by_role("link", name="14 rue de l'Église", exact=True).click()
    expect(statut).to_contain_text("Destination · Zone interdite")
    expect(adresse).to_be_visible()
    expect(carte.locator(".ia-terrain-etiquette a")).to_have_count(3)
    expect(page.get_by_role("region", name="Distance routière estimée")).to_contain_text("14 rue de l'Église")
    expect(page.get_by_role("button", name="Suivre ma position")).to_have_attribute("aria-pressed", "false")


@pytest.mark.parametrize("recherche", ("", "?q=12+rue+de+l%27%C3%89glise"), ids=("carte-vide", "destination"))
def test_transit_centre_la_carte_sur_le_gps_sans_arbre(page, recherche):
    position = {"latitude": 45.50, "longitude": -73.60}
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation(position)
    requetes_gps = []

    def retenir_requete_gps(route):
        if route.request.post_data_json["gps"]:
            requetes_gps.append(route)
        else:
            route.continue_()

    motif = "**/terrain/camionnage"
    page.route(motif, retenir_requete_gps)
    page.goto(f"/infoarbo/terrain{recherche}")
    with page.expect_request(lambda requete: requete.url.endswith("/terrain/camionnage") and requete.post_data_json["gps"]):
        page.get_by_role("button", name="Mode transit", exact=True).click()

    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    repere = carte.locator('path[fill="#a6192e"]')
    expect(repere).to_be_visible()
    expect(carte.locator(".ia-terrain-etiquette")).to_have_count(0)
    cadre, point = carte.bounding_box(), repere.bounding_box()
    for axe, dimension in (("x", "width"), ("y", "height")):
        assert point[axe] + point[dimension] / 2 == pytest.approx(cadre[axe] + cadre[dimension] / 2, abs=2)

    route_gps, = requetes_gps
    assert {cle: route_gps.request.post_data_json[cle] for cle in position} == position
    with page.expect_response(motif) as reponse:
        route_gps.continue_()
    assert reponse.value.json()["arbres"] == []
    expect(page.locator("[data-camionnage]")).to_contain_text("Votre position")
    expect(repere).to_be_visible()


def test_transit_restaure_la_recherche_dans_l_historique(page):
    page.goto("/infoarbo/transit?q=12+rue+de+l%27%C3%89glise")
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
    rechercher = page.get_by_role("button", name="Rechercher")
    statut = page.locator("[data-camionnage]")
    adresse = "12 rue de l'Église"
    arbre = page.get_by_role("heading", name="Chêne rouge · nº 42")

    expect(champ).to_have_value(adresse)
    expect(statut).to_contain_text("Destination · Zone interdite")
    assert urlsplit(page.url).path == "/infoarbo/terrain"
    assert parse_qs(urlsplit(page.url).query) == {"q": [adresse], "camionnage": ["1"]}

    champ.fill("#42")
    rechercher.click()
    page.get_by_role("link", name="Chêne rouge · nº 42").click()
    expect(arbre).to_be_visible()
    destination = page.url

    page.go_back()
    expect(champ).to_have_value("#42")
    expect(page.get_by_role("heading", name="Carte des résultats")).to_be_visible()
    page.go_back()
    expect(champ).to_have_value(adresse)
    expect(statut).to_contain_text("Destination · Zone interdite")

    page.go_forward()
    page.go_forward()
    expect(page).to_have_url(destination)
    expect(arbre).to_be_visible()
    page.reload()
    expect(arbre).to_be_visible()
    transit = page.get_by_role("button", name="Mode transit", exact=True)
    expect(transit).to_have_attribute("aria-pressed", "true")
    expect(transit.get_by_text("actif ✓")).to_be_visible()


def test_bouton_transit_conserve_la_destination_si_le_gps_est_refuse(page):
    page.add_init_script("""navigator.geolocation.watchPosition = (succes, erreur) => {
        setTimeout(() => erreur({code: 1}), 0);
        return 1;
    };""")
    q = "14 rue de l'Église"
    page.goto("/infoarbo/terrain?q=14+rue+de+l%27%C3%89glise")
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
    page.get_by_role("link", name=q, exact=True).click()
    page.get_by_role("link", name="ACSA (35 cm)", exact=True).click()
    arbre = page.get_by_role("heading", name="Érable argenté · nº 535")
    expect(arbre).to_be_visible()
    parametres = parse_qs(urlsplit(page.url).query)

    transit = page.get_by_role("button", name="Mode transit", exact=True)
    etat = transit.get_by_text("actif ✓")
    expect(etat).to_be_hidden()
    expect(transit).to_have_css("background-color", "rgb(255, 255, 255)")
    transit.click()
    expect(etat).to_be_visible()
    expect(transit).to_have_css("background-color", "rgb(0, 94, 184)")
    expect(champ).to_have_value(q)
    expect(arbre).to_be_visible()
    expect(page.locator("[data-statut-gps]")).to_contain_text("Autorise la localisation")
    expect(page.locator("[data-camionnage]")).to_contain_text("Destination · Zone interdite")
    assert parse_qs(urlsplit(page.url).query) == {**parametres, "camionnage": ["1"]}

    transit.click()
    expect(etat).to_be_hidden()
    expect(transit).to_have_css("background-color", "rgb(255, 255, 255)")
    expect(arbre).to_be_visible()
    assert parse_qs(urlsplit(page.url).query) == parametres


def test_carte_propose_les_rues_et_filtre_apres_selection(page):
    page.goto("/infoarbo/cartes")
    page.get_by_label("Minimum", exact=True).fill("")
    lieu = page.get_by_role("combobox", name="Rue ou parc")
    lieu.fill("eglise")
    proposition = page.get_by_role("option", name="Rue de l’Église", exact=True)
    expect(proposition).to_be_visible()
    lieu.press("ArrowDown")
    lieu.press("Enter")
    expect(lieu).to_have_value("Rue de l’Église")
    expect(page.locator("#arbres-par-rue [role=status]").first).to_contain_text("1 arbres affichés")


@pytest.mark.parametrize(("mode", "champ", "saisie", "attendus"), (
    ("terrain", "Adresse, numéro d’emplacement ou cour de service", "42", ["Emplacement nº 42", "42 avenue du Parc"]),
    ("cartes", "Adresse, numéro d’emplacement ou cour de service", "14 egl", ["14 rue de l'Église", "14 place de l'Église"]),
    ("cartes", "Rue ou parc", "parc", ["Parc Wilson", "Parc du quartier"]),
))
def test_autocompletion_priorise_l_arrondissement_prefere(page, mode, champ, saisie, attendus):
    page.goto("/infoarbo/preferences")
    page.get_by_label("Arrondissement préféré").select_option("VER")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_have_text("Préférences enregistrées.")

    page.goto(f"/infoarbo/{mode}")
    recherche = page.get_by_role("combobox", name=champ)
    recherche.fill(saisie)
    liste = recherche.get_attribute("aria-controls")
    expect(page.locator(f"#{liste}").get_by_role("option")).to_have_text(attendus)


def test_champ_rue_ou_parc_aligne_avec_les_selecteurs(page):
    page.set_viewport_size({"width": 1280, "height": 860})
    page.goto("/infoarbo/cartes")
    controles = page.locator("#arbres-par-rue .ia-carte-controles")
    lieu = controles.get_by_role("combobox", name="Rue ou parc")
    expect(lieu).to_be_visible()
    champ = lieu.bounding_box()
    for nom in ("Arrondissement", "Essence", "Arbres remarquables"):
        selecteur = controles.get_by_role("combobox", name=nom).bounding_box()
        assert champ["y"] == pytest.approx(selecteur["y"], abs=1)
        assert champ["height"] == pytest.approx(selecteur["height"], abs=1)


def test_choisir_une_cour_de_service_comme_adresse_de_depart(page):
    page.goto("/infoarbo/preferences")
    cour = page.get_by_label("Cour de service comme point de départ")
    adresse = page.get_by_label("Adresse de départ en mode terrain")
    expect(adresse).to_be_enabled()
    cour.select_option("3237")
    expect(adresse).to_be_disabled()
    page.get_by_role("button", name="Enregistrer").click()
    expect(cour).to_have_value("3237")
    page.goto("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise")
    expect(page.get_by_role("region", name="Distance routière estimée")).to_contain_text("20 rue des Ateliers")
    trajet = page.get_by_role("link", name="Google Maps")
    assert parse_qs(urlsplit(trajet.get_attribute("href")).query)["origin"] == ["20 rue des Ateliers, Montréal, QC"]


@pytest.mark.parametrize(("chemin", "section"), (
    ("/infoarbo/cartes", "#arbres-par-rue"),
    ("/infoarbo/cartes", "#canopee-par-quartier"),
    ("/infoarbo/terrain?q=20+rue+des+Ateliers", "#destination"),
    ("/infoarbo/terrain?q=20+rue+des+Ateliers&camionnage=1", "#destination"),
), ids=("arbres", "canopee", "terrain", "transit"))
def test_carte_applique_la_preference_d_affichage_des_cours(page, chemin, section):
    page.goto(chemin)
    zone = page.locator(section)
    afficher = page.get_by_role("checkbox", name="Afficher les cours de service")
    expect(afficher).to_have_count(0)
    marqueur = zone.get_by_role("button", name="Ateliers municipaux de Verdun · Verdun")
    expect(marqueur).to_be_visible()
    expect(marqueur).to_have_css("display", "grid")
    if section != "#canopee-par-quartier":
        zone.get_by_role("checkbox", name="Afficher les arbres").uncheck()
        expect(marqueur).to_be_visible()
    marqueur.click()
    expect(zone.get_by_text("Verdun · 20 rue des Ateliers", exact=True)).to_be_visible()

    page.goto("/infoarbo/preferences")
    expect(afficher).to_be_checked()
    afficher.uncheck()
    page.get_by_role("button", name="Enregistrer").click()
    expect(afficher).not_to_be_checked()
    page.goto(chemin)
    expect(zone.locator("[data-agrandir-carte]")).to_be_visible()
    expect(marqueur).to_have_count(0)
    expect(afficher).to_have_count(0)

    page.goto("/infoarbo/preferences")
    expect(afficher).not_to_be_checked()
    afficher.check()
    page.get_by_role("button", name="Enregistrer").click()
    page.goto(chemin)
    expect(marqueur).to_be_visible()


@pytest.mark.parametrize("mode", ("terrain", "cartes"))
def test_suggestion_de_cour_ouvre_le_bon_endroit(page, mode):
    page.goto("/infoarbo/preferences")
    page.get_by_role("checkbox", name="Afficher les cours de service").uncheck()
    page.get_by_role("button", name="Enregistrer").click()
    page.goto(f"/infoarbo/{mode}")
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
    champ.fill("cours")
    page.get_by_role("option", name="Ateliers municipaux de Verdun · 20 rue des Ateliers").click()
    if mode == "terrain":
        expect(page.get_by_role("heading", name="Ateliers municipaux de Verdun", exact=True)).to_be_visible()
    else:
        expect(page.locator("[data-statut-repere]")).to_have_text("Ateliers municipaux de Verdun · 20 rue des Ateliers")


@pytest.mark.parametrize("evenement", ("visibilitychange", "pageshow"))
def test_annotations_restaurent_l_affichage_sans_repositionner_au_retour(page, evenement):
    page.set_viewport_size({"width": 390, "height": 860})
    page.goto("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise")
    carte = page.locator("#carte-terrain")
    annotation = carte.get_by_role("link", name="ACSA (32 cm)")
    expect(annotation).to_be_visible()
    carte.evaluate("""element => {
        window.placements = 0;
        const placer = L.Tooltip.prototype.setLatLng;
        L.Tooltip.prototype.setLatLng = function (position) {
            if (this.options.permanent) window.placements++;
            return placer.call(this, position);
        };
        element.classList.add('ia-carte-zoom-en-cours');
    }""")
    expect(annotation).to_be_hidden()
    page.evaluate("""type => {
        if (type === 'pageshow') window.dispatchEvent(new PageTransitionEvent(type, {persisted: true}));
        else document.dispatchEvent(new Event(type));
    }""", evenement)
    expect(annotation).to_be_visible()
    assert page.evaluate("window.placements") == 0


@pytest.mark.parametrize("mode", ("terrain", "cartes"))
def test_recherche_adresse_abregee_sans_choisir_de_suggestion(page, mode):
    page.goto(f"/infoarbo/{mode}")
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
    champ.fill("5085 cote")
    champ.press("Enter")
    adresse = "5085 chemin de la Côte-Saint-Antoine"
    if mode == "terrain":
        expect(page.get_by_role("heading", name=adresse, exact=True)).to_be_visible()
    else:
        expect(page.locator("[data-statut-repere]")).to_have_text(adresse)


@pytest.mark.parametrize("page_interne", ("terrain", "transit", "cartes"))
def test_menu_accessible_dans_l_entete(page, page_interne):
    page.goto(f"/infoarbo/{page_interne}")
    entete = page.locator("header.ia-entete")
    menu = entete.get_by_label("Menu InfoArbo", exact=True).first
    preferences = entete.get_by_role("link", name="Préférences", exact=True)
    expect(preferences).to_be_hidden()
    menu.press("Enter")
    expect(preferences).to_be_visible()
    entete.get_by_role("link", name="À propos", exact=True).click()
    expect(page.get_by_role("heading", name="À propos", exact=True)).to_be_visible()


@pytest.mark.parametrize(("mode", "carte_id"), (
    ("terrain", "carte-terrain"), ("cartes", "carte-osm-arbres"),
))
def test_zoom_openstreetmap_a_la_molette(page, mode, carte_id):
    url = f"/infoarbo/{mode}"
    if mode != "cartes":
        url += "?q=12+rue+de+l%27%C3%89glise"
    page.goto(url)
    carte = page.locator(f"#{carte_id}")
    tuile = carte.locator("img.leaflet-tile-loaded[src^='https://tile.openstreetmap.org/']").first
    expect(tuile).to_be_attached()
    niveau = int(tuile.get_attribute("src").split("/")[3])
    carte.hover()
    with page.expect_request(lambda requete: requete.url.startswith("https://tile.openstreetmap.org/")
                             and int(requete.url.split("/")[3]) < niveau):
        page.mouse.wheel(0, 1000)


def ecarter_deux_doigts(page, carte):
    position = carte.bounding_box()
    x = position["x"] + position["width"] / 2
    y = position["y"] + position["height"] / 2
    session = page.context.new_cdp_session(page)
    for evenement, ecart in (("touchStart", 35), ("touchMove", 75)):
        session.send("Input.dispatchTouchEvent", {"type": evenement, "touchPoints": [
            {"x": x - ecart, "y": y, "id": 1}, {"x": x + ecart, "y": y, "id": 2},
        ]})
    session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.browser_context_args(viewport={"width": 390, "height": 860}, has_touch=True)
@pytest.mark.only_browser("chromium")
def test_zoom_openstreetmap_au_pincement(page):
    page.goto("/infoarbo/terrain?camionnage=1")
    carte = page.locator("#carte-terrain")
    expect(carte.locator("img.leaflet-tile-loaded[src^='https://tile.openstreetmap.org/12/']").first).to_be_attached()
    carte.scroll_into_view_if_needed()
    with page.expect_request(lambda requete: requete.url.startswith("https://tile.openstreetmap.org/")
                             and int(requete.url.split("/")[3]) > 12):
        ecarter_deux_doigts(page, carte)


@pytest.mark.browser_context_args(viewport={"width": 390, "height": 860}, has_touch=True)
@pytest.mark.only_browser("chromium")
@pytest.mark.parametrize("geste", ("molette", "pincement"))
def test_zoom_canopee_sans_bouton(page, geste):
    page.goto("/infoarbo/cartes")
    selecteur = "#canopee-par-quartier canvas"
    carte = page.locator(selecteur)
    expect(carte).to_be_visible()
    carte.scroll_into_view_if_needed()
    page.wait_for_function("s => document.querySelector(s).width > 300", arg=selecteur)
    image = carte.evaluate("canvas => canvas.toDataURL()")

    if geste == "molette":
        page.locator("#carte-canopee").get_by_role("button", name="Ateliers municipaux de Verdun · Verdun").hover()
        page.mouse.wheel(0, -180)
    else:
        ecarter_deux_doigts(page, carte)

    page.wait_for_function("([s, image]) => document.querySelector(s).toDataURL() !== image", arg=[selecteur, image])


@pytest.mark.parametrize("reseau_disponible", (True, False))
def test_transit_affiche_le_reseau_filaire(page, reseau_disponible):
    service = "https://ws.mapserver.transports.gouv.qc.ca/swtq?*"
    if not reseau_disponible:
        page.route(service, lambda route: route.fulfill(status=503))
    with page.expect_request(service) as requete:
        page.goto("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise&camionnage=1")
    parametres = parse_qs(urlsplit(requete.value.url).query)
    assert parametres["layers"] == ["aq_camion"]
    assert parametres["crs"] == ["EPSG:3857"]

    carte = page.get_by_role("region", name="Carte OpenStreetMap des résultats")
    tuiles = carte.locator(".leaflet-reseau-camionnage-pane img.leaflet-tile-loaded")
    indication = page.locator("[data-statut-reseau]")
    legende = page.get_by_role("group", name="Légende du réseau de camionnage")
    expect(page.locator("[data-camionnage]")).to_contain_text("Destination · Zone interdite")
    expect(legende.get_by_text("Interdit en tout temps", exact=True)).to_be_visible()
    expect(carte.locator(".leaflet-zones-camionnage-pane")).to_have_count(0)
    if reseau_disponible:
        expect(tuiles.first).to_be_visible()
        expect(indication).to_be_hidden()
        with page.expect_request(service) as apres_zoom:
            carte.get_by_role("button", name="Zoom arrière").click()
        assert parse_qs(urlsplit(apres_zoom.value.url).query)["bbox"] != parametres["bbox"]
    else:
        expect(indication).to_be_visible()

    page.get_by_role("button", name="Mode transit", exact=True).click()
    expect(tuiles).to_have_count(0)
    expect(legende).to_be_hidden()
    expect(indication).to_be_hidden()
    expect(carte).to_be_visible()


@pytest.mark.parametrize("largeur", (390, 1280))
@pytest.mark.parametrize(("mode", "identifiant"), (
    ("terrain", "carte-terrain"), ("cartes", "carte-osm-arbres"),
))
def test_agrandir_et_masquer_les_arbres(page, mode, identifiant, largeur):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto(f"/infoarbo/{mode}")
    if mode == "cartes":
        page.get_by_label("Minimum", exact=True).fill("")
    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("12 rue de l'Église")
    page.get_by_role("button", name="Rechercher" if mode == "terrain" else "Centrer", exact=True).click()
    carte = page.locator(f"#{identifiant}")
    expect(carte).to_be_visible()
    zoom = carte.get_by_role("button", name="Zoom arrière")
    expect(zoom).to_be_enabled()
    if mode == "cartes":
        arbres = carte.locator("canvas.ia-osm-points")
    else:
        arbres = carte.get_by_role("link", name="ACSA (32 cm)")
        repere = carte.locator('path.leaflet-interactive[fill="#a6192e"]')
        traits = carte.locator(".leaflet-overlay-pane path:not(.leaflet-interactive)")
        expect(repere).to_be_visible()
        expect(traits.first).to_be_attached()
    expect(arbres).to_be_visible()

    bouton = page.locator(f'button[data-agrandir-carte][aria-controls="{identifiant}"]')
    expect(bouton).to_be_visible()
    cadre = carte.bounding_box()
    position = bouton.bounding_box()
    assert 0 <= cadre["x"] + cadre["width"] - position["x"] - position["width"] < 32
    assert 0 <= position["y"] - cadre["y"] < 32
    bouton.click()
    expect(bouton).to_have_attribute("aria-label", "Réduire la carte")
    expect(bouton).to_have_attribute("aria-expanded", "true")
    assert carte.bounding_box()["height"] > cadre["height"]
    bouton.click()
    expect(bouton).to_have_attribute("aria-label", "Agrandir la carte")
    expect(bouton).to_have_attribute("aria-expanded", "false")
    assert carte.bounding_box()["height"] == pytest.approx(cadre["height"])

    filtre = page.get_by_role("checkbox", name="Afficher les arbres")
    filtre.uncheck()
    expect(arbres).to_be_hidden()
    expect(zoom).to_be_visible()
    if mode != "cartes":
        expect(repere).to_be_visible()
        expect(traits).to_have_count(0)
    filtre.check()
    expect(arbres).to_be_visible()

    if mode == "terrain":
        page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("#42")
        page.get_by_role("button", name="Rechercher").click()
        page.get_by_role("link", name="Chêne rouge · nº 42").click()
        expect(page.get_by_role("heading", name="Chêne rouge · nº 42")).to_be_visible()
        expect(repere).to_be_visible()
        filtre.uncheck()
        expect(repere).to_have_count(0)
        expect(carte).to_be_visible()


@pytest.mark.parametrize("largeur", (390, 1280), ids=("mobile", "ordinateur"))
def test_alignement_des_fonds_de_carte_dans_les_preferences(page, largeur):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto("/infoarbo/preferences")
    fonds = page.get_by_role("group", name="Fond de carte", exact=True)
    mesures = fonds.get_by_role("radio").evaluate_all("""radios => radios.map(radio => {
        const bouton = radio.getBoundingClientRect();
        const carte = radio.closest('label').getBoundingClientRect();
        return {
            largeur: bouton.width, hauteur: bouton.height,
            retrait: bouton.left - carte.left,
            centrage: bouton.top + bouton.height / 2 - carte.top - carte.height / 2,
        };
    })""")
    assert mesures
    for bouton in mesures:
        assert 0 < bouton["largeur"] <= 20
        assert bouton["hauteur"] == pytest.approx(bouton["largeur"], abs=1)
        assert 0 < bouton["retrait"] <= 20
        assert bouton["retrait"] == pytest.approx(mesures[0]["retrait"], abs=1)
        assert bouton["centrage"] == pytest.approx(0, abs=1)


@pytest.mark.parametrize(("chemin", "identifiant"), (
    ("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise", "carte-terrain"),
    ("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise&camionnage=1", "carte-terrain"),
    ("/infoarbo/cartes", "carte-osm-arbres"),
), ids=("terrain", "transit", "arbres"))
@pytest.mark.parametrize(("choix", "motif", "credit"), (
    ("OpenStreetMap en niveaux de gris", 'src*="tile.openstreetmap.org/"', None),
    ("OpenTopoMap (relief)", 'src*="tile.opentopomap.org/"', "OpenTopoMap"),
    ("Satellite (Sentinel-2)", 'src*="tiles.maps.eox.at/"', "Sentinel-2 cloudless"),
    ("CyclOSM (vélo)", 'src*=".tile-cyclosm.openstreetmap.fr/"', "CyclOSM"),
))
def test_fond_de_carte_choisi_dans_les_preferences(page, chemin, identifiant, choix, motif, credit):
    page.goto("/infoarbo/preferences")
    expect(page.get_by_role("radio", name="OpenStreetMap standard")).to_be_checked()
    fond = page.get_by_role("radio", name=choix)
    fond.check()
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_have_text("Préférences enregistrées.")
    expect(fond).to_be_checked()

    page.goto(chemin)
    carte = page.locator(f"#{identifiant}")
    expect(carte.locator(f"img.leaflet-tile-loaded[{motif}]").first).to_be_visible()
    expect(carte.get_by_role("link", name="Contributeurs d’OpenStreetMap")).to_be_visible()
    if credit:
        expect(carte.get_by_role("link", name=credit, exact=True)).to_be_visible()
    else:
        expect(carte.locator(".ia-fond-carte-gris")).to_have_css("filter", "grayscale(1)")


def angle_fond(fond):
    return fond.evaluate("""element => {
        const matrice = new DOMMatrix(getComputedStyle(element).transform);
        return Math.atan2(matrice.b, matrice.a) * 180 / Math.PI;
    }""")


@pytest.mark.parametrize(("chemin", "identifiant"), (
    ("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise", "carte-terrain"),
    ("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise&camionnage=1", "carte-terrain"),
    ("/infoarbo/cartes", "carte-osm-arbres"),
), ids=("terrain", "transit", "arbres"))
def test_rotation_leaflet_par_pas_et_retour_au_nord(page, chemin, identifiant):
    page.goto(chemin)
    carte = page.locator(f"#{identifiant}")
    fond = carte.locator(".leaflet-rotate-pane")
    droite = page.locator(f'[data-rotation-carte="55"][aria-controls="{identifiant}"]')
    gauche = page.locator(f'[data-rotation-carte="-30"][aria-controls="{identifiant}"]')
    nord = page.locator(f'[data-rotation-carte="0"][aria-controls="{identifiant}"]')

    expect(fond.locator(".leaflet-tile-loaded").first).to_be_attached()
    if "camionnage=1" in chemin:
        expect(fond.locator(".leaflet-reseau-camionnage-pane img").first).to_be_attached()
    for commande, angle in (
        (droite, 55), (droite, 145), (gauche, 55), (gauche, -35), (nord, 0),
        (gauche, -30), (gauche, -120), (gauche, 150), (gauche, 60), (gauche, -30), (droite, 60), (nord, 0),
    ):
        commande.click()
        assert angle_fond(fond) == pytest.approx(angle, abs=0.01)
        expect(droite).to_have_attribute("aria-label", f"Tourner de {90 if angle else 55}° à droite")
        expect(gauche).to_have_attribute("aria-label", f"Tourner de {90 if angle else 30}° à gauche")


def test_rotation_terrain_garde_le_trait_et_l_etiquette_sur_l_arbre(page):
    page.set_viewport_size({"width": 390, "height": 860})
    page.goto("/infoarbo/terrain?q=12+rue+de+l%27%C3%89glise")
    carte = page.locator("#carte-terrain")
    etiquette = carte.get_by_role("link", name="ACSA (32 cm)")
    expect(etiquette).to_be_visible()
    page.get_by_role("button", name="Tourner de 55° à droite").click()
    carte.get_by_role("button", name="Zoom arrière").click()
    expect(etiquette).to_be_visible()
    assert carte.evaluate("""element => {
        const trait = element.querySelector('.leaflet-overlay-pane path:not(.leaflet-interactive)');
        const arbre = element.querySelector('path[fill="#005eb8"]');
        const etiquette = element.querySelector('.ia-terrain-etiquette');
        const matrice = trait.getScreenCTM();
        const debut = trait.getPointAtLength(0).matrixTransform(matrice);
        const fin = trait.getPointAtLength(trait.getTotalLength()).matrixTransform(matrice);
        const centre = (repere) => {
            const r = repere.getBoundingClientRect();
            return [r.x + r.width / 2, r.y + r.height / 2];
        };
        const distance = ({x, y}, [cx, cy]) => Math.hypot(x - cx, y - cy);
        return distance(debut, centre(arbre)) < 2 && distance(fin, centre(etiquette)) < 3 &&
            getComputedStyle(etiquette.closest('.leaflet-norotate-pane')).transform === 'none';
    }""")
    etiquette.click()
    expect(page.get_by_role("heading", name="Érable argenté · nº 42")).to_be_visible()
    assert angle_fond(carte.locator(".leaflet-rotate-pane")) == pytest.approx(55, abs=0.01)


def test_rotation_canopee_redessine_le_fond_ainsi_que_les_reperes(page):
    page.goto("/infoarbo/cartes")
    section = page.locator("#canopee-par-quartier")
    canvas = section.locator("canvas")
    cour = section.get_by_role("button", name="Ateliers municipaux de Verdun · Verdun")
    expect(cour).to_be_visible()
    image = canvas.evaluate("canvas => canvas.toDataURL()")
    position = cour.evaluate("element => [element.offsetLeft, element.offsetTop]")
    section.get_by_role("button", name="Tourner de 55° à droite").click()
    expect(section.get_by_role("button", name="Tourner de 90° à droite")).to_be_visible()
    page.wait_for_function("image => document.querySelector('#carte-canopee-graphique').toDataURL() !== image", arg=image)
    assert cour.evaluate("element => [element.offsetLeft, element.offsetTop]") != position
    cour.click()
    expect(section.get_by_text("Verdun · 20 rue des Ateliers", exact=True)).to_be_visible()
    section.get_by_role("button", name="Revenir au nord").click()
    page.wait_for_function("image => document.querySelector('#carte-canopee-graphique').toDataURL() === image", arg=image)
    assert cour.evaluate("element => [element.offsetLeft, element.offsetTop]") == position


def test_carte_des_arbres_recentree_et_alignee_au_zoom_maximal(page):
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 45.459, "longitude": -73.57})
    page.goto("/infoarbo/cartes")
    page.get_by_label("Minimum", exact=True).fill("")
    page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service").fill("#42")
    page.get_by_role("option", name="Emplacement nº 42").click()
    page.get_by_role("button", name="Chêne rouge · nº 42 · Parc du quartier · Lachine").click()
    carte = page.get_by_role("region", name="OpenStreetMap et localisation des arbres publics")
    zoom = carte.get_by_role("button", name="Zoom avant")
    for _ in range(3):
        zoom.click()
    expect(zoom).to_have_attribute("aria-disabled", "true")
    expect(carte.locator("img.leaflet-tile-loaded[src*='/19/']").first).to_be_visible()
    points = carte.locator("canvas.ia-osm-points")
    expect(points).to_be_visible()
    assert points.evaluate("""canvas => canvas.getContext('2d')
        .getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data[3] > 0""")
    with page.expect_request("https://tile.openstreetmap.org/**"):
        page.get_by_role("button", name="Ma position").click()
    expect(page.get_by_text("Suivi GPS actif")).to_be_visible()
    expect(zoom).to_have_attribute("aria-disabled", "true")
    page.get_by_role("button", name="Arrêter le suivi GPS").click()
    expect(page.get_by_role("button", name="Ma position")).to_have_attribute("aria-pressed", "false")
    page.locator('[data-rotation-carte="55"][aria-controls="carte-osm-arbres"]').click()
    dimensions = carte.bounding_box()
    carte.click(position={"x": dimensions["width"] / 2, "y": dimensions["height"] / 2})
    expect(carte.locator(".leaflet-popup")).to_contain_text("Érable argenté")
    cadrer = page.get_by_role("button", name="Cadrer les résultats")
    expect(cadrer.locator("svg")).to_be_visible()
    expect(cadrer).to_have_text("")
    cadrer.click()
    expect(zoom).not_to_have_attribute("aria-disabled", "true")


def test_suggestion_emplacement_au_clavier(page):
    page.goto("/infoarbo/terrain")
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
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
    champ = page.get_by_role("combobox", name="Adresse, numéro d’emplacement ou cour de service")
    champ.fill("14 rue de l'egl")
    option = page.get_by_role("option", name="14 rue de l'Église")
    expect(option).to_be_visible()
    option.tap()
    expect(champ).to_have_value("14 rue de l'Église")
    expect(page.get_by_role("link", name="14 rue de l'Église")).to_be_visible()


@pytest.mark.parametrize(("largeur", "une_ligne"), ((390, False), (1280, True)), ids=("mobile", "ordinateur"))
def test_pied_de_page_compact_et_centre(page, largeur, une_ligne):
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto("/infoarbo/")
    pied = page.get_by_role("contentinfo", name="Données et code source")
    attribution, liens = pied.locator("p").all()
    expect(attribution).to_have_css("text-align", "center")
    expect(liens.get_by_role("link", name="Catalogue en JSON")).to_be_visible()
    expect(liens.get_by_role("link", name="sur GitHub")).to_be_visible()

    position = pied.bounding_box()
    assert position["x"] + position["width"] / 2 == pytest.approx(largeur / 2, abs=1)
    assert position["height"] <= (56 if une_ligne else 81)
    credit, raccourcis = (element.bounding_box() for element in (attribution, liens))
    if une_ligne:
        assert credit["y"] + credit["height"] / 2 == pytest.approx(raccourcis["y"] + raccourcis["height"] / 2, abs=1)
        assert (credit["x"] + raccourcis["x"] + raccourcis["width"]) / 2 == pytest.approx(largeur / 2, abs=1)
    else:
        assert credit["y"] < raccourcis["y"]
        for element in (credit, raccourcis):
            assert element["x"] + element["width"] / 2 == pytest.approx(largeur / 2, abs=1)

    mises_a_jour = liens.get_by_role("link", name="Mises à jour des données")
    mises_a_jour.click()
    expect(page.get_by_role("heading", name="Mises à jour des données")).to_be_visible()
    expect(mises_a_jour).to_have_attribute("aria-current", "page")
