import json
from pathlib import Path
import shutil
from subprocess import run
from zipfile import ZipFile

from pyproj import Transformer
import pytest
from shapely import transform
from shapely.geometry import box, mapping

from ckanext.infoarbo.cartographie import analyser_quartiers


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js requis pour tester les filtres de la carte")
@pytest.mark.parametrize("filtres, attendus", [
    ({}, [0, 1, 2, 3]),
    ({"arrondissement": 0, "essence": 1}, [1]),
    ({"lieu": "ermitage"}, [2]),
    ({"lieu": "cote"}, [0, 2]),
    ({"dhpMin": 20, "dhpMax": 40, "anneeMin": 2004, "anneeMax": 2004}, [0, 1]),
    ({"remarquable": "0"}, [1]),
    ({"remarquable": "1"}, [0, 2]),
    ({"remarquable": "inconnu"}, [3]),
])
def test_filtre_openstreetmap(filtres, attendus):
    module = Path(__file__).resolve().parents[1] / "ckanext/infoarbo/assets/carte-osm.mjs"
    script = """
        const { preparerFiltreArbres } = await import(process.argv[1]);
        const filtrer = preparerFiltreArbres({ rues: ["Côte-Sainte-Catherine", "Laval"], parcs: ["L’Érmitage"], points: [
            [0, 0, 0, 0, 0, 20, 2004, 1], [1, 0, 0, 1, 1, 40, 2004, 0],
            [2, 0, 1, 0, 0, 80, 1990, 1, 0, 0], [3, 0, 1, 1, 1, null]
        ] });
        const defaults = { arrondissement: null, essence: null, lieu: "", dhpMin: null, dhpMax: null,
                           anneeMin: null, anneeMax: null, remarquable: "" };
        console.log(JSON.stringify(filtrer({ ...defaults, ...JSON.parse(process.argv[2]) }).map(p => p[0])));
    """
    reponse = run(["node", "--input-type=module", "-e", script, module.as_uri(), json.dumps(filtres)],
                  capture_output=True, text=True, check=True, timeout=10)
    assert json.loads(reponse.stdout) == attendus


@pytest.mark.parametrize("archive_presente", [True, False])
def test_canopee_geometrique_et_densite_par_quartier(tmp_path, archive_presente):
    vers_wgs = Transformer.from_crs(2950, 4326, always_xy=True).transform
    x, y = 300_000, 5_040_000
    quartier = box(x, y, x + 1000, y + 1000)
    limites = tmp_path / "quartiers.geojson"
    limites.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": mapping(transform(quartier, vers_wgs, interleaved=False)),
        "properties": {"no_qr": "1", "nom_qr": "Quartier A", "nom_mun": "Montréal", "nom_arr": "Lachine"},
    }]}), encoding="utf-8")

    archive = tmp_path / "canopee-2019.zip"
    if archive_presente:
        # L’intersection coupe la géométrie au bord et la fusion retire le recouvrement.
        canopee = mapping(box(x - 500, y, x + 500, y + 1000))
        with ZipFile(archive, "w") as fichier:
            fichier.writestr("canopee-2019.geojson", json.dumps({"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": canopee}, {"type": "Feature", "geometry": canopee},
            ]}))
    releve = {"capture": "2024-01-01T12:00:00Z", "points": [
        [*vers_wgs(x + 100, y + 100), 0, 0, 0, 60],
        [*vers_wgs(x + 200, y + 200), 0, 0, 0, None],
        [*vers_wgs(x + 1100, y), 0, 0, 0, 90],
    ]}
    cache = tmp_path / "canopee.json"

    [feature] = analyser_quartiers(limites, archive, cache, releve)["features"]
    stats = feature["properties"]
    assert stats["superficie_km2"] == 1
    assert stats["canopee_pct"] == (50 if archive_presente else None)
    assert stats["arbres_geolocalises"] == 2
    assert stats["dhp_renseignes"] == stats["grands_arbres"] == stats["grands_arbres_km2"] == 1
    assert cache.is_file() == archive_presente
