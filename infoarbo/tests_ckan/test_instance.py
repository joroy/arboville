"""Tests HTTP d’un catalogue publié via CKAN ou l’aperçu Flask."""
import json
import os
from urllib.parse import urljoin
from urllib.request import Request, urlopen

import pytest


@pytest.mark.skipif(not os.getenv("INFOARBO_CKAN_URL"), reason="URL du catalogue à fournir via just test-ckan")
def test_catalogue_ckan():
    racine = os.environ["INFOARBO_CKAN_URL"].rstrip("/") + "/"
    with urlopen(urljoin(racine, "infoarbo/"), timeout=15) as page:
        assert page.status == 200
        assert "Les arbres publics de Montréal" in page.read().decode()
    for route, texte in (
        ("infoarbo/diversite", "Comparaison entre arrondissements"),
        ("infoarbo/cartes", "Cartes des arbres publics"),
        ("infoarbo/terrain", "Adresse ou numéro d’emplacement"),
    ):
        with urlopen(urljoin(racine, route), timeout=15) as page:
            assert page.status == 200
            assert texte in page.read().decode()
    with urlopen(urljoin(racine, "infoarbo/catalogue.json"), timeout=15) as index:
        fichiers = {item["nom"]: item for item in json.load(index)["ressources"]}
    for nom, type_mime in (
        ("distribution-dhp.png", "image/png"),
        ("statistiques-dhp.csv", "text/csv"),
        ("indicateurs-mensuels.csv", "text/csv"),
        ("SigleNom-CDNNDG.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("SigleNom-CDNNDG.pdf", "application/pdf"),
    ):
        chemin = fichiers[nom]["telechargement"]
        assert chemin.startswith("/") and not chemin.startswith("//")
        requete = Request(urljoin(racine, chemin), method="HEAD")
        with urlopen(requete, timeout=15) as fichier:
            assert fichier.status == 200
            assert fichier.headers.get_content_type() == type_mime
            assert fichier.headers["Content-Disposition"].startswith("attachment;")
