import csv
from datetime import datetime, timezone
from io import BytesIO
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from pyproj import Transformer
from shapely import transform
from shapely.geometry import Point, box, mapping

from ckanext.infoarbo import cours, terrain
from ckanext.infoarbo.local import creer_app


@pytest.fixture(autouse=True)
def simuler_osrm(monkeypatch):
    terrain.distance_osrm.cache_clear()
    monkeypatch.setenv("INFOARBO_OSRM_URL", "https://osrm.example")
    monkeypatch.setattr(terrain, "urlopen", lambda *args, **kwargs: BytesIO(b'{"code":"Ok","routes":[{"distance":12500}]}'))


@pytest.fixture
def portail_terrain(tmp_path):
    arbres = tmp_path / "arbres.csv"
    with arbres.open("w", encoding="utf-8", newline="") as fichier:
        champs = (*terrain.CHAMPS_ARBRE, "sha256", "capture", "latitude", "longitude")
        ecrivain = csv.DictWriter(fichier, champs)
        ecrivain.writeheader()
        for arbre in (
            {"numero": 42, "essence": "Érable argenté", "civique": "0012", "rue": "Rue de l’Église",
             "arrondissement": "Verdun", "type_releve": "R", "localisation": "Devant le 12", "dhp": "32",
             "releve": "2022-06-01", "stationnement_jour": "MA", "latitude": "45.4590", "longitude": "-73.5700",
             "distance_pave": "4.5", "distance_rue": "5.5"},
            {"numero": 42, "essence": "Chêne rouge", "parc": "Parc du quartier",
             "arrondissement": "Lachine", "type_releve": "H", "latitude": "45.44", "longitude": "-73.65"},
            {"numero": 75, "essence": "Orme d’Amérique", "civique": "16", "rue": "Rue de l’Église",
             "arrondissement": "Verdun"},
            {"numero": 91, "civique": "37", "rue": "Rue Saint-Hubert"},
            *({"numero": numero} for numero in range(4200, 4208)),
            {"numero": 4208, "arrondissement": "Lachine"},
            {"numero": 4209, "arrondissement": "Verdun"},
            *({"numero": 5000 + distance, "latitude": 45.49 + distance / 111_320, "longitude": -73.60}
              for distance in range(1, 28)),
            {"numero": 5051, "civique": "500", "rue": "avenue du Parc",
             "latitude": 45.49 + 51 / 111_320, "longitude": -73.60},
        ):
            ecrivain.writerow({"sha256": "a" * 64, "capture": "2026-12-07 20:24", **arbre})
    adresses = tmp_path / "adresses.csv"
    adresses.write_text(
        "ADDR_DE,ADDR_A,ORIENTATION,GENERIQUE,LIEN,SPECIFIQUE,LATITUDE,LONGITUDE\n"
        "12,12,X,rue,de l',Église,45.45905,-73.57002\n"
        "14,18,X,rue,de l',Église,45.4592,-73.57\n"
        "500,500,X,avenue,du,Parc,45.49,-73.60\n"
        "700,700,X,avenue,du,Parc,45.486,-73.595\n"
        "5085,5085,X,chemin,de la,Côte-Saint-Antoine,45.478894,-73.610623\n"
        "5085,5085,X,chemin,de la,Corniche,45.49,-73.62\n"
        + "".join(f"{numero},{numero},X,avenue,du,Parc,45.49,-73.60\n" for numero in (42, 420, 421, 422, 423)),
        encoding="utf-8",
    )
    resultats = tmp_path / "publication test"
    resultats.mkdir()
    index = resultats / terrain.INDEX_TERRAIN
    terrain.produire_index(arbres, adresses, index)
    return creer_app(resultats, tmp_path, tmp_path).test_client(), index


@pytest.mark.parametrize(("q", "attendus", "civique", "voisins", "arbre_auto"), (
    ("#00042", ["Érable argenté", "Chêne rouge"], None, [], None),
    ("12, rue de l'eglise, Montreal, QC", [], "12", ["Érable argenté"], "42"),
    ("14 Église", [], "14–18", ["Érable argenté"], "42"),
    ("16, rue de l’Église", ["Orme d’Amérique"], "14–18", ["Érable argenté"], "42"),
    ("15 Église", [], None, [], None),
    ("700 avenue du Parc", [], "700", [], None),
    ("Introuvable", [], None, [], None),
))
def test_recherche_terrain(portail_terrain, q, attendus, civique, voisins, arbre_auto):
    _, index = portail_terrain
    vue = terrain.rechercher(index, q, "")
    assert [arbre["essence"] for arbre in vue["arbres"]] == attendus
    assert (vue["lieu"] or {}).get("civique") == civique
    assert [arbre["essence"] for arbre in (vue["proximite"] or {}).get("arbres", [])] == voisins
    assert vue["arbre_auto"] == (arbre_auto is not None)
    assert (vue["arbre"] or {}).get("numero") == arbre_auto


@pytest.mark.parametrize("q", ("5085 cote", "5085 côte", "5085 chemin de la cote Sainte-Antoine",
                              "5085 chemin Sainte-Antoine"))
def test_recherche_civique_sans_nom_exact(portail_terrain, q):
    client, _ = portail_terrain
    parametres = {"q": q}
    page = client.get("/infoarbo/terrain", query_string=parametres).text
    adresse = "5085 chemin de la Côte-Saint-Antoine"
    assert adresse in page
    reperes = client.get("/infoarbo/cartes/reperes", query_string=parametres).json
    assert [repere["libelle"] for repere in reperes] == [adresse]


def test_recherche_civique_abregee_conserve_le_numero_et_les_choix(portail_terrain):
    _, index = portail_terrain
    vue = terrain.rechercher(index, "508 cote", "")
    assert not vue["adresses"]
    vue = terrain.rechercher(index, "5085 co", "")
    assert vue["lieu"] is None
    assert {lieu["rue"] for lieu in vue["adresses"]} == {"chemin de la Corniche", "chemin de la Côte-Saint-Antoine"}
    choix = next(lieu for lieu in vue["adresses"] if lieu["rue"] == "chemin de la Côte-Saint-Antoine")
    assert terrain.rechercher(index, "5085 co", f"adresse:{choix['id']}")["lieu"]["rue"] == choix["rue"]


def test_options_enregistrent_le_nom_officiel_d_une_adresse_abregee(portail_terrain):
    client, _ = portail_terrain
    parametres = {"periode": "10", "arbres_proches": "10"}
    refusee = client.post("/infoarbo/preferences", data={**parametres, "depart": "5085 co"})
    assert "correspond à une seule adresse municipale" in refusee.text
    acceptee = client.post("/infoarbo/preferences", data={**parametres, "depart": "5085 cote"}, follow_redirects=True)
    assert 'value="5085 chemin de la Côte-Saint-Antoine"' in acceptee.text


def test_carte_affiche_les_dix_arbres_les_plus_proches(portail_terrain):
    client, index = portail_terrain
    vue = terrain.rechercher(index, "500 avenue du Parc", "")
    proximite = vue["proximite"]
    numeros = range(5001, 5011)
    assert [int(arbre["numero"]) for arbre in proximite["arbres"]] == list(numeros)
    assert vue["arbre"]["numero"] == "5001" and vue["arbre_auto"]
    repere, *points = terrain.points_carte(vue)
    assert not repere["voisin"] and not repere["selectionne"] and repere["position"] == (45.49, -73.60)
    assert [point["selectionne"] for point in points] == [numero == 5001 for numero in numeros]
    assert [point["libelle"] for point in points] == [
        f"Arbre {'sélectionné' if numero == 5001 else 'recensé'} · nº {numero}" for numero in numeros
    ]
    assert [point["etiquette"] for point in points] == ["Sigle inconnu (DHP inconnu)"] * len(numeros)
    assert [point["selection"] for point in points] == [f"{vue['empreinte']}:{arbre['id']}" for arbre in proximite["arbres"]]
    (index.parent.parent / "liste-arrondissements.csv").write_text("Nom officiel,Acronyme\nLachine,LAC\n")
    transit = client.post("/infoarbo/terrain/camionnage", json={
        "latitude": 45.49, "longitude": -73.60, "gps": True,
    }).json["arbres"]
    assert [arbre["position"] for arbre in transit] == [list(point["position"]) for point in points]


def test_carte_affiche_une_correspondance_selectionnee_hors_du_rayon(portail_terrain):
    _, index = portail_terrain
    recherche = "500 avenue du Parc"
    vue = terrain.rechercher(index, recherche, "")
    arbre, = vue["arbres"]
    vue = terrain.rechercher(index, recherche, f"{vue['empreinte']}:{arbre['id']}")

    marqueur, = [point for point in terrain.points_carte(vue) if point["selectionne"]]
    assert marqueur["libelle"] == "Arbre sélectionné · 500 avenue du Parc · nº 5051"
    assert not marqueur["voisin"]


@pytest.mark.parametrize(("debut", "fin", "attendus"), (
    ("NOTRE-DAME-DE-GRÂCE AVENU", "MONKLAND AVENU", ["MONKLAND", "NOTRE-DAME-DE-GRÂCE"]),
    ("SHERBROOKE O RUE", "BELLECHASSE RUE DE (P.-A.-T.)", ["DE BELLECHASSE (P.-A.-T.)", "SHERBROOKE O"]),
    ("ÉGLISE RUE DE L’", "", ["DE L’ÉGLISE"]),
    ("", "", []),
))
def test_reperes_troncon(debut, fin, attendus):
    assert terrain.reperes_troncon({"rue_de": debut, "rue_a": fin}) == attendus


@pytest.mark.parametrize(("q", "valeurs"), (
    ("#0042", ["42", *(str(numero) for numero in range(4200, 4207))]),
    ("42", ["42 avenue du Parc", "420 avenue du Parc", "421 avenue du Parc", "422 avenue du Parc",
            "42", "4200", "4201", "4202"]),
    ("4201", ["4201"]),
    ("4", []),
    ("999999", []),
    ("12", ["12 rue de l'Église"]),
    ("37", ["37 Rue Saint-Hubert"]),
    ("0012, rue de l'egl", ["12 rue de l'Église"]),
    ("16 eGl", ["16 rue de l'Église"]),
    ("1 égl", ["12 rue de l'Église", "14 rue de l'Église", "16 Rue de l’Église"]),
    ("37 saint-hu", ["37 Rue Saint-Hubert"]),
    ("37 saint-hbret", ["37 Rue Saint-Hubert"]),
    ("Saint-Hubert", ["37 Rue Saint-Hubert"]),
    ("37 s", []),
))
def test_suggestions_terrain(portail_terrain, q, valeurs):
    client, _ = portail_terrain
    reponse = client.get("/infoarbo/terrain/suggestions", query_string={"q": q})
    assert reponse.status_code == 200
    assert [suggestion["valeur"] for suggestion in reponse.json] == valeurs
    for suggestion in reponse.json:
        resultat = client.get("/infoarbo/terrain", query_string={"q": suggestion["valeur"]})
        assert resultat.status_code == 200
        assert "Aucun arbre ni aucune adresse officielle" not in resultat.get_data(as_text=True)


@pytest.mark.parametrize(("q", "valeurs"), (
    ("42", ["42 avenue du Parc", "420 avenue du Parc", "421 avenue du Parc", "422 avenue du Parc", "423 avenue du Parc"]),
    ("#42", []),
    ("37 saint-hu", []),
    ("12 rue de l'ég", ["12 rue de l'Église"]),
    ("12 eglsie", ["12 rue de l'Église"]),
))
def test_suggestions_adresse_de_depart(portail_terrain, q, valeurs):
    client, _ = portail_terrain
    reponse = client.get("/infoarbo/terrain/suggestions", query_string={"q": q, "type": "adresse-officielle"})
    assert reponse.status_code == 200
    assert [suggestion["valeur"] for suggestion in reponse.json] == valeurs


@pytest.mark.parametrize(("q", "type_suggestion", "attendus"), (
    ("#42", "", ("42", "4209", "4200")),
    ("42", "", ("42", "4209", "42 avenue du Parc")),
    ("5085 co", "", ("5085 chemin de la Côte-Saint-Antoine", "5085 chemin de la Corniche")),
    ("5085 co", "adresse-officielle", ("5085 chemin de la Côte-Saint-Antoine", "5085 chemin de la Corniche")),
))
def test_suggestions_priorisent_l_arrondissement_prefere(portail_terrain, q, type_suggestion, attendus):
    client, index = portail_terrain
    donnees = index.parent.parent
    (donnees / "liste-arrondissements.csv").write_text("Nom officiel,Acronyme\nVerdun,VER\n", encoding="utf-8")
    (donnees / "quartierreferencehabitation.geojson").write_text(json.dumps({
        "features": [{"properties": {"nom_arr": "Verdun"},
                      "geometry": mapping(box(-73.612, 45.477, -73.610, 45.480))}],
    }), encoding="utf-8")
    reponse = client.post("/infoarbo/preferences", data={"depart": terrain.DEPART, "periode": "10", "arrondissement": "VER"})
    assert reponse.status_code == 303
    suggestions = client.get("/infoarbo/terrain/suggestions", query_string={"q": q, "type": type_suggestion}).json
    assert [suggestion["valeur"] for suggestion in suggestions[:len(attendus)]] == list(attendus)


def test_vue_de_terrain_et_liens(portail_terrain):
    client, _ = portail_terrain
    assert 'href="/infoarbo/terrain">Mode terrain' in client.get("/infoarbo/").get_data(as_text=True)
    resultats = client.get("/infoarbo/terrain", query_string={"q": "42"}).get_data(as_text=True)
    assert "Google Maps" not in resultats
    assert "Arbre de rue" in resultats and "Arbre hors rue" in resultats
    assert "(DHP - 32 cm)" in resultats
    assert resultats.count("(DHP -") == 1
    reponse = client.get("/infoarbo/terrain", query_string={"q": "42", "selection": f"{'a' * 64}:1"})
    assert reponse.status_code == 200
    for texte in ("Devant le 12", "Mardi", "45.459000, -73.570000", "12,5 km", "2022-06-01",
                  "origin=6960+avenue+Darlington", "map_action=pano"):
        assert texte in reponse.get_data(as_text=True)
    assert "Distance du pavé" not in reponse.text
    assert "Distance de la ligne de rue" not in reponse.text
    page = reponse.get_data(as_text=True)
    assert 'aria-label="Carte OpenStreetMap des résultats"' in page
    assert "Voir le point sur la carte" not in page
    assert "Estimer le coût" not in page
    parc = client.get("/infoarbo/terrain", query_string={"q": "42", "selection": f"{'a' * 64}:2"}).get_data(as_text=True)
    assert "Parc du quartier" in parc and "destination=45.440000%2C-73.650000" in parc
    assert client.get("/infoarbo/telecharger/.terrain.sqlite3").status_code == 404


@pytest.mark.parametrize(("fragment", "appel_osrm", "texte"), (
    ("resultats", False, "Devant le 12"),
    ("trajet", True, "12,5 km"),
))
def test_fragments_terrain(portail_terrain, monkeypatch, fragment, appel_osrm, texte):
    client, _ = portail_terrain
    destinations = []

    def mesurer(service, point):
        destinations.append(point)
        return "12,5"

    monkeypatch.setattr(terrain, "distance_routiere", mesurer)
    reponse = client.get("/infoarbo/terrain", query_string={"q": "42", "selection": f"{'a' * 64}:1", "fragment": fragment})
    assert reponse.status_code == 200
    html = reponse.get_data(as_text=True)
    assert texte in html
    assert "terrain-recherche" not in html
    assert destinations == ([(45.459, -73.57)] if appel_osrm else [])


@pytest.mark.parametrize(("lat", "lon", "adresse", "texte"), (
    (45.45905, -73.57002, "12 rue de l'Église", "Coordonnées de l’adresse · 45.459050, -73.570020"),
    (45.4592, -73.57, "14 rue de l'Église", "Arbre le plus proche du 14–18 rue de l&#39;Église"),
    (45.459, -73.57, None, "Coordonnées de l’arbre · 45.459000, -73.570000"),
    (45.44, -73.65, None, "Chêne rouge · nº 42"),
))
def test_position_terrain_retrouve_le_repere_le_plus_proche(portail_terrain, lat, lon, adresse, texte):
    client, _ = portail_terrain
    reponse = client.post("/infoarbo/terrain/position", json={"latitude": lat, "longitude": lon})
    assert reponse.status_code == 200
    url = urlsplit(reponse.json["url"])
    parametres = parse_qs(url.query)
    assert set(parametres) == ({"q", "selection"} if adresse else {"selection"})
    if adresse:
        assert parametres["q"] == [adresse]
        assert parametres["selection"][0].startswith("adresse:")
    else:
        assert parametres["selection"][0].startswith(f"{'a' * 64}:")
    html = client.get(url.path, query_string=url.query).get_data(as_text=True)
    assert texte in html


@pytest.mark.parametrize(("position", "statut"), (
    ({"latitude": 45.43, "longitude": -73.65}, 200),
    ({"latitude": 48.85, "longitude": 2.35}, 200),
    ({"latitude": 100, "longitude": -73.65}, 400),
    ({"latitude": "inconnue", "longitude": -73.65}, 400),
    ({"longitude": -73.65}, 400),
))
def test_position_terrain_sans_repere_ou_invalide(portail_terrain, position, statut):
    client, _ = portail_terrain
    reponse = client.post("/infoarbo/terrain/position", json=position)
    assert reponse.status_code == statut
    if statut == 200:
        assert reponse.json == {"url": None, "rayon": 300}


@pytest.mark.parametrize(("q", "nombre", "premier"), (
    ("#42", 2, [45.459, -73.57]),
    ("12 rue de l'Église", 1, [45.45905, -73.57002]),
    ("999999", 0, None),
))
def test_centrer_carte_par_adresse_ou_emplacement(portail_terrain, q, nombre, premier):
    client, _ = portail_terrain
    reperes = client.get("/infoarbo/cartes/reperes", query_string={"q": q}).json
    assert len(reperes) == nombre
    assert len({repere["id"] for repere in reperes}) == nombre
    if reperes:
        assert reperes[0]["position"] == premier
        assert reperes[0]["id"].startswith("adresse:") == (not reperes[0]["arbre"])


@pytest.mark.parametrize("q", ("", "#42"))
def test_centrer_carte_sur_le_repere_selectionne(portail_terrain, q):
    client, _ = portail_terrain
    reperes = client.get("/infoarbo/cartes/reperes", query_string={"q": "#42"}).json
    choisi = reperes[1]

    reponse = client.get("/infoarbo/cartes/reperes", query_string={"q": q, "selection": choisi["id"]})

    assert reponse.json == [choisi]


@pytest.mark.parametrize("reference", (4326, 2950))
def test_camionnage_verifie_le_polygone_et_suggere_une_adresse_interieure(portail_terrain, reference):
    client, index = portail_terrain
    secteur = box(-73.571, 45.458, -73.569, 45.460)
    projection = Transformer.from_crs(4326, reference, always_xy=True).transform
    fichier = index.parent.parent / "camion_zones.geojson"
    fichier.write_text(json.dumps({"type": "FeatureCollection",
                                  "crs": {"type": "name", "properties": {"name": f"EPSG:{reference}"}},
                                  "features": [{"type": "Feature", "geometry": mapping(transform(secteur, projection, interleaved=False))}]}))
    endpoint = "/infoarbo/terrain/camionnage"
    position = {"latitude": 45.459, "longitude": -73.57}
    assert client.post(endpoint, json=position).json["arbres"] == []
    resultat = client.post(endpoint, json={**position, "gps": True}).json
    assert resultat["camionnage"]["statut"] == "interdit"
    latitude, longitude = resultat["camionnage"]["adresse"]["position"]
    assert secteur.contains(Point(longitude, latitude))
    assert resultat["arbres"][0]["etiquette"].endswith("(32 cm)")
    assert client.post(endpoint, json={**position, "zone": 1}).json["camionnage"] == {
        "statut": "interdit", "zone": 1,
    }
    assert client.post(endpoint, json={**position, "longitude": -73.60}).json["camionnage"] == {
        "statut": "hors_zone",
    }
    fichier.write_text("source indisponible")
    assert client.post(endpoint, json=position).json["camionnage"] == {"statut": "indisponible"}


def test_options_appliquent_l_adresse_de_depart_au_calcul(portail_terrain, monkeypatch):
    client, index = portail_terrain
    (index.parent.parent / "liste-arrondissements.csv").write_text("Nom officiel,Acronyme\nVerdun,VER\n")
    appels = []
    monkeypatch.setattr(terrain, "distance_routiere", lambda service, cible, origine: appels.append((origine, cible)) or "2")
    reponse = client.post("/infoarbo/preferences", data={"depart": "12 rue de l'Église", "periode": "7", "arrondissement": "VER"})
    assert reponse.status_code == 303
    html = client.get("/infoarbo/terrain?q=75").text
    assert appels == [((45.45905, -73.57002), (45.4592, -73.57))]
    assert "origin=12+rue+de+l%27%C3%89glise" in html
    assert 'data-periode="7"' in html


@pytest.fixture
def cours_terrain(portail_terrain):
    client, index = portail_terrain
    donnees = index.parent.parent
    (donnees / "liste-arrondissements.csv").write_text("Nom officiel,Acronyme\nVerdun,VER\n", encoding="utf-8")
    (donnees / "cours-de-service.csv").write_text(
        "buildingid,arrondissement,nom,adresse_repere,latitude,longitude\n"
        "3237,VER,Ateliers municipaux de Verdun,,,\n"
        "3238,VER,Cour de test,131 rue de Test,45.45,-73.58\n"
        "3239,VER,Cour non répertoriée,,,\n", encoding="utf-8",
    )
    batiments = donnees / "batiments-municipaux.csv"
    batiments.write_text(
        "buildingid,buildingName,address\n"
        '3237,ATELIERS MUNICIPAUX,"16 Rue de l\'  Église (VRD) , Montréal"\n'
        '3238,GARAGE,"131 rue de Test, Montréal"\n'
        '3240,CASERNE,"14 rue de l\'Église, Montréal"\n', encoding="utf-8",
    )
    return client, index, batiments


def test_cours_relie_les_batiments_et_les_adresses(cours_terrain):
    _, index, batiments = cours_terrain
    chemins = {"donnees": batiments.parent, "references": batiments.parent}
    ateliers, repere = cours.charger_cours(chemins, index)
    assert (ateliers["adresse"], ateliers["position"], ateliers["indicatif"]) == (
        "16 rue de l'Église", (45.4592, -73.57), False,
    )
    assert (repere["adresse"], repere["position"], repere["indicatif"]) == (
        "131 rue de Test", (45.45, -73.58), True,
    )
    batiments.write_text(batiments.read_text().replace("131 rue de Test", "132 rue de Test"), encoding="utf-8")
    assert cours.charger_cours(chemins, index)[1]["position"] is None


@pytest.mark.parametrize("recherche", ("cou", "cour", "cours", "cours de service"))
def test_suggestions_de_cours_et_localisation(cours_terrain, recherche):
    client, _, _ = cours_terrain
    url = "/infoarbo/terrain/suggestions"
    suggestions = client.get(url, query_string={"q": recherche}).json
    nom = "Ateliers municipaux de Verdun"
    assert suggestions[0] == {"valeur": nom, "libelle": f"{nom} · 16 rue de l'Église"}
    assert all(suggestion["valeur"] != nom for suggestion in client.get(
        url, query_string={"q": recherche, "type": "adresse-officielle"},
    ).json)
    assert f'<h2 id="terrain-destination">\n            {nom}' in client.get(
        "/infoarbo/terrain", query_string={"q": nom},
    ).text
    [repere] = client.get("/infoarbo/cartes/reperes", query_string={"q": nom}).json
    assert (repere["id"], repere["position"], repere["arbre"]) == ("cour:3237", [45.4592, -73.57], False)


def test_options_utilisent_la_cour_comme_origine_et_retrouvent_l_adresse_saisie(cours_terrain, monkeypatch):
    client, _, batiments = cours_terrain
    appels = []
    monkeypatch.setattr(terrain, "distance_routiere", lambda service, cible, origine: appels.append(origine) or "2")
    assert client.get("/infoarbo/telecharger/batiments-municipaux.csv").data == batiments.read_bytes()
    options = {"depart": "12 rue de l'Église", "periode": "10"}
    assert client.post("/infoarbo/preferences", data=options).status_code == 303
    assert client.post("/infoarbo/preferences", data={"cour": "3240", "periode": "10"}).status_code == 200
    assert client.post("/infoarbo/preferences", data={"cour": "3237", "periode": "10"}).status_code == 303
    assert 'value="3237" selected' in client.get("/infoarbo/preferences").text
    q = {"q": "75"}
    assert "origin=16+rue+de+l%27%C3%89glise" in client.get("/infoarbo/terrain", query_string=q).text
    assert "16 rue de l'Église, Montréal, QC" in client.get(
        "/infoarbo/terrain", query_string={**q, "fragment": "trajet"},
    ).text.replace("&#39;", "'")
    assert client.post("/infoarbo/preferences", data={**options, "cour": ""}).status_code == 303
    assert "origin=12+rue+de+l%27%C3%89glise" in client.get("/infoarbo/terrain", query_string=q).text
    assert appels == [(45.4592, -73.57), (45.4592, -73.57), (45.45905, -73.57002)]


@pytest.mark.parametrize("nombre", (1, 16))
def test_option_nombre_arbres_limite_les_arbres_autour_du_repere(portail_terrain, nombre):
    client, index = portail_terrain
    reponse = client.post("/infoarbo/preferences", data={"depart": terrain.DEPART, "periode": "10", "arbres_proches": nombre})
    assert reponse.status_code == 303

    position = {"latitude": 45.49, "longitude": -73.60, "gps": True}
    transit = client.post("/infoarbo/terrain/camionnage", json=position).json["arbres"]
    assert [arbre["libelle"] for arbre in transit] == [f"Emplacement nº {n}" for n in range(5001, 5001 + nombre)]

    recherche = {"q": "500 avenue du Parc", "fragment": "resultats"}
    html = client.get("/infoarbo/terrain", query_string=recherche).text
    points = json.loads(re.search(r"data-points-terrain='([^']+)'", html)[1])
    assert [point["position"] for point in points if point["arbre"]] == [arbre["position"] for arbre in transit]

    with terrain.ouvrir_index(index) as base:
        identifiant = base.execute("SELECT rowid FROM arbres WHERE numero = '5020'").fetchone()[0]
    html = client.get("/infoarbo/terrain", query_string={**recherche, "selection": f"{'a' * 64}:{identifiant}"}).text
    points = json.loads(re.search(r"data-points-terrain='([^']+)'", html)[1])
    assert sum(point["arbre"] for point in points) == nombre
    selection, = [point for point in points if point["selectionne"]]
    assert selection["libelle"].endswith("nº 5020")


@pytest.mark.parametrize("valeur", ("0", "31", "1.5"))
def test_option_nombre_arbres_invalide(portail_terrain, valeur):
    client, _ = portail_terrain
    reponse = client.post("/infoarbo/preferences", data={"depart": terrain.DEPART, "periode": "10", "arbres_proches": valeur})
    assert reponse.status_code == 200
    assert "Choisis un nombre d’arbres entre 1 et 30." in reponse.text
    assert reponse.headers.get("Set-Cookie") is None


@pytest.mark.parametrize(("publie", "message"), (
    (True, "Aucun arbre ni aucune adresse officielle ne correspond"),
    (False, "La recherche sera disponible après la prochaine publication du relevé arboricole"),
))
def test_vue_terrain_sans_correspondance_ou_sans_publication(portail_terrain, publie, message):
    client, index = portail_terrain
    if not publie:
        index.unlink()
    reponse = client.get("/infoarbo/terrain", query_string={"q": "999999"})
    assert reponse.status_code == 200
    page = reponse.get_data(as_text=True)
    assert message in page
    assert 'name="q" type="search" value="999999"' in page
    assert "Google Maps" not in page
    if not publie:
        assert client.get("/infoarbo/terrain/suggestions?q=42").json == []


def test_distance_utilise_le_point_de_l_adresse_si_necessaire(portail_terrain, monkeypatch):
    client, _ = portail_terrain
    monkeypatch.setenv("INFOARBO_OSRM_URL", "https://osrm.example")
    requetes = []

    def repondre(requete, timeout):
        requetes.append(requete.full_url)
        return BytesIO(b'{"code":"Ok","routes":[{"distance":12560}]}')

    monkeypatch.setattr(terrain, "urlopen", repondre)
    page = client.get("/infoarbo/terrain", query_string={"q": "75"}).get_data(as_text=True)
    assert "Coordonnées de l’adresse" in page and "12,56 km" in page
    assert requetes == ["https://osrm.example/route/v1/driving/-73.632465,45.510334;-73.570000,45.459200?overview=false"]


def test_estimation_utilise_osrm_par_defaut(portail_terrain, monkeypatch, tmp_path):
    client, _ = portail_terrain
    monkeypatch.delenv("INFOARBO_OSRM_URL", raising=False)
    monkeypatch.setattr(terrain, "gettempdir", lambda: tmp_path)
    requetes = []

    def repondre(url):
        requetes.append(url)
        return {"code": "Ok", "routes": [{"distance": 12500}]}

    monkeypatch.setattr(terrain, "lire_json", repondre)
    reponse = client.get("/infoarbo/terrain", query_string={"q": "75"})
    assert reponse.status_code == 200
    page = reponse.get_data(as_text=True)
    assert "12,5 km" in page
    assert "Distance calculée par OSRM" in page
    assert client.get("/infoarbo/terrain", query_string={"q": "75"}).status_code == 200
    assert requetes == [terrain.OSRM_PUBLIC + "/route/v1/driving/-73.632465,45.510334;-73.570000,45.459200?overview=false"]


def test_osrm_public_limite_la_frequence(tmp_path, monkeypatch):
    monkeypatch.setattr(terrain, "gettempdir", lambda: tmp_path)
    monkeypatch.setattr(terrain, "monotonic", iter([10.0, 10.5, 11.0, 12.0]).__next__)
    attentes = []
    monkeypatch.setattr(terrain, "sleep", attentes.append)
    with terrain.limiter_osrm_public():
        pass
    with terrain.limiter_osrm_public():
        pass
    with terrain.limiter_osrm_public():
        pass
    assert attentes == [0.5]


@pytest.mark.parametrize("reponse_osrm", [None, b'{"code":"NoRoute","routes":[]}', b"reponse non JSON"])
def test_destination_reste_consultable_si_osrm_echoue(portail_terrain, monkeypatch, reponse_osrm):
    client, _ = portail_terrain
    monkeypatch.setenv("INFOARBO_OSRM_URL", "https://osrm.example")

    def simuler_osrm(requete, timeout):
        if reponse_osrm is None:
            raise TimeoutError
        return BytesIO(reponse_osrm)

    monkeypatch.setattr(terrain, "urlopen", simuler_osrm)
    reponse = client.get("/infoarbo/terrain", query_string={"q": "75"})
    assert reponse.status_code == 200
    page = reponse.get_data(as_text=True)
    assert "Distance routière indisponible" in page
    assert "Orme d’Amérique" in page and "Street View" in page


@pytest.mark.parametrize(("civique", "rue", "point", "destination"), (
    ("12", "Rue de l’Église", (45.459, -73.57), "12 Rue de l’Église, Montréal, QC"),
    ("12", "Rue de l’Église", None, "12 Rue de l’Église, Montréal, QC"),
    ("", "", (45.44, -73.65), "45.440000,-73.650000"),
    ("", "", None, None),
))
def test_liens_navigation_selon_la_localisation(civique, rue, point, destination):
    liens = terrain.liens_navigation({"civique": civique, "rue": rue, "coordonnees": point})
    if destination is None:
        assert liens == {}
    else:
        trajet = urlsplit(liens["trajet"])
        assert (trajet.scheme, trajet.netloc, trajet.path) == ("https", "www.google.com", "/maps/dir/")
        assert parse_qs(trajet.query) == {"api": ["1"], "origin": ["6960 avenue Darlington, Montréal, QC"],
                                          "destination": [destination], "travelmode": ["driving"]}
        assert ("panorama" in liens) == (point is not None)
        assert "point" not in liens


@pytest.mark.parametrize("civique_api,filtre", [("12", {"location": ["AR00000001-12"]}),
                                              ("573", {"q": ["Rue de l’Église"]})])
def test_lien_entraves_filtre_sur_l_adresse(portail_terrain, monkeypatch, civique_api, filtre):
    client, _ = portail_terrain

    def simuler_montreal(url):
        assert parse_qs(urlsplit(url).query) == {"q": ["12 Rue de l’Église"]}
        return {"items": [
            {"id": "AR00000002-12", "houseNumber": "12", "street": {"fullStreetName": {"nameFr": "Rue de l’Église"}},
             "coordinates": {"lat": 45.52, "lon": -73.50}},
            {"id": "AR00000001-12", "houseNumber": civique_api,
             "street": {"fullStreetName": {"nameFr": "Rue de l'Église"}},
             "coordinates": {"lat": 45.45905, "lon": -73.57002}},
        ]}

    monkeypatch.setattr(terrain, "lire_json", simuler_montreal)
    reponse = client.get("/infoarbo/terrain", query_string={"q": "42", "selection": f"{'a' * 64}:1", "action": "entraves"})
    assert reponse.status_code == 302
    destination = urlsplit(reponse.location)
    assert destination.netloc == "montreal.ca" and destination.path == "/entraves-travaux/entraves"
    assert parse_qs(destination.query) == {**filtre, "page": ["1"]}


@pytest.mark.parametrize(("plages", "attendus"), (
    ([("mon tue wed thu fri", "05:00", "13:00")], ["En semaine de 5 h 00 à 13 h 00"]),
    ([("mon tue wed thu fri sat sun", None, None)], ["Tous les jours toute la journée"]),
    ([("fri", "21:00", "05:30"), ("sat sun", None, None)],
     ["Vendredi de 21 h 00 à 5 h 30 le lendemain", "Fin de semaine toute la journée"]),
    ([("mon wed", "08:00", "17:30"), ("tue", "", "17:00")],
     ["Lundi et mercredi de 8 h 00 à 17 h 30", "Mardi · heures non précisées"]),
    ([], []),
))
def test_horaires_entrave(plages, attendus):
    ligne = {"duration_days_sat_active": "f", "duration_days_sat_all_day_round": "t"}
    for jours, debut, fin in plages:
        for jour in jours.split():
            prefixe = f"duration_days_{jour}_"
            ligne[prefixe + "active"] = "t"
            ligne[prefixe + "all_day_round"] = "t" if debut is None else "f"
            ligne[prefixe + "start_time"] = debut
            ligne[prefixe + "end_time"] = fin
    assert terrain.horaires_entrave(ligne) == attendus


@pytest.mark.parametrize("fichier_impacts", ("absent", "illisible", "présent"))
def test_entraves_proches_en_cours(tmp_path, fichier_impacts):
    chemin = tmp_path / terrain.FICHIER_ENTRAVES
    chemin.write_text(
        "id,latitude,longitude,occupancy_name,reason_category,permit_permit_id,duration_start_date,duration_end_date\n"
        "demande-1,45.459,-73.5701,Rue de l’Église,Excavation,OCC-1,2026-12-01T00:00:00Z,2026-12-15T00:00:00Z\n"
        "demande-2,45.459,-73.5701,Ancien permis,Excavation,OCC-2,2026-12-01T00:00:00Z,2026-12-07T00:00:00Z\n"
        "demande-3,45.49,-73.57,Trop loin,Excavation,OCC-3,2026-12-01T00:00:00Z,2026-12-17T00:00:00Z\n"
        "demande-4,45.459,-73.5701,Ligne tronquée,Excavation,OCC-4,2026-12-01T00:00:00Z\n",
        encoding="utf-8",
    )
    impacts = chemin.with_name(terrain.FICHIER_IMPACTS)
    attendus = []
    if fichier_impacts == "présent":
        impacts.write_text(
            "id_request,streetimpacttype,sidewalk_blockedtype,bikepath_blockedtype,name,fromname,toname\n"
            "demande-1,Rue barrée,Aucun impact / non applicable,,Rue de l’Église,Rue A,Rue B\n"
            "demande-1,Rue barrée,Aucun impact / non applicable,,Rue de l’Église,Rue A,Rue B\n"
            "demande-1,,Obstrué,Barrée,Rue de l’Église,Rue A,Rue B\n"
            "demande-1,Voie de stationnement obstruée,,,Rue B,Rue C,Rue D\n"
            "demande-1,Aucun impact / non applicable,,,Rue C,Rue D,Rue E\n"
            "demande-2,Rue barrée,,,Ancien permis,Rue A,Rue B\n"
            "OCC-1,Rue barrée,,,Autre demande,Rue A,Rue B\n",
            encoding="utf-8-sig",
        )
        attendus = [
            {"rue": "Rue de l’Église", "debut": "Rue A", "fin": "Rue B",
             "effets": [("Chaussée", "Rue barrée"), ("Trottoir", "Obstrué"), ("Voie cyclable", "Barrée")]},
            {"rue": "Rue B", "debut": "Rue C", "fin": "Rue D",
             "effets": [("Chaussée", "Voie de stationnement obstruée")]},
        ]
    elif fichier_impacts == "illisible":
        impacts.write_bytes(b"\xff")
    maintenant = datetime(2026, 12, 13, tzinfo=timezone.utc)
    travaux = terrain.entraves_proches(chemin, (45.459, -73.57), maintenant)
    assert travaux["entraves"] == [{"distance": 8, "rue": "Rue de l’Église", "motif": "Excavation",
                                   "permis": "OCC-1", "fin": "2026-12-14", "impacts": attendus, "horaires": [],
                                   "carte_permis": "https://services.montreal.ca/cartes/entraves/OCC-1"}]
