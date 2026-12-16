from functools import lru_cache
import json
from random import randrange

from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from shapely import make_valid, prepare, transform
from shapely.errors import ShapelyError
from shapely.geometry import Point, mapping, shape

FICHIER_ZONES = "camion_zones.geojson"


def parties_polygone(geometrie):
    if geometrie.geom_type == "Polygon" and not geometrie.is_empty:
        yield geometrie
    elif geometrie.geom_type in ("MultiPolygon", "GeometryCollection"):
        for partie in geometrie.geoms:
            yield from parties_polygone(partie)


def charger_zones(chemin):
    if chemin is None:
        return ()
    try:
        statut = chemin.stat()
        return lire_zones(chemin, statut.st_mtime_ns, statut.st_size)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ProjError, ShapelyError):
        return ()


@lru_cache(maxsize=4)
def lire_zones(chemin, modification, taille):
    source = json.loads(chemin.read_text(encoding="utf-8-sig"))
    crs = source.get("crs") or {}
    reference = crs.get("properties", {}).get("name", "EPSG:4326")
    transformer = Transformer.from_crs(CRS.from_user_input(reference), 4326, always_xy=True)
    zones = []
    for feature in source["features"]:
        geometrie = transform(shape(feature["geometry"]), transformer.transform, interleaved=False)
        for polygone in parties_polygone(make_valid(geometrie)):
            ouest, sud, est, nord = polygone.bounds
            if not (-75 <= ouest <= est <= -72 and 44 <= sud <= nord <= 47):
                raise ValueError("Coordonnées des zones de camionnage hors de Montréal.")
            prepare(polygone)
            zones.append(polygone)
    return tuple(zones)


def geojson(zones):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": i, "geometry": mapping(zone), "properties": {}}
        for i, zone in enumerate(zones, start=1)
    ]}


def indication(base, zones, position, zone_precedente):
    if not zones:
        return {"statut": "indisponible"}
    lat, lon = position
    point = Point(lon, lat)
    for identifiant, zone in enumerate(zones, start=1):
        if zone.covers(point):
            resultat = {"statut": "interdit", "zone": identifiant}
            if identifiant != zone_precedente:
                resultat["adresse"] = adresse_aleatoire(base, zone)
            return resultat
    return {"statut": "hors_zone"}


def adresse_aleatoire(base, zone):
    ouest, sud, est, nord = zone.bounds
    candidats = base.execute("""
        SELECT civique, rue, latitude, longitude FROM adresses
        WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?
    """, (sud, nord, ouest, est))
    adresse = None
    nombre = 0
    for ligne in candidats:
        if zone.contains(Point(ligne["longitude"], ligne["latitude"])):
            nombre += 1
            if randrange(nombre) == 0:
                adresse = {"libelle": f"{ligne['civique']} {ligne['rue']}",
                           "position": (ligne["latitude"], ligne["longitude"])}
    return adresse
