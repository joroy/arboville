from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile


FICHIER_QUARTIERS = "quartierreferencehabitation.geojson"
FICHIER_CANOPEE = "canopee-2019.zip"
CHAMPS_QUARTIERS = (
    "code_quartier", "quartier", "arrondissement", "annee_canopee", "capture_utc", "superficie_km2",
    "canopee_pct", "arbres_geolocalises", "dhp_renseignes", "grands_arbres", "grands_arbres_km2",
)


def lire_points(chemin):
    arrondissements, rues, essences = {}, {}, {}
    parcs, taxons = {}, {}
    noms_essences = defaultdict(Counter)
    points = []
    capture = None
    with chemin.open(encoding="utf-8", newline="") as source:
        lecteur = csv.reader(source)
        next(lecteur, None)
        for ligne in lecteur:
            (lon, lat, arrondissement, rue, essence, dhp, capture, essence_fr,
             sigle, latin, annee, remarquable, parc, numero) = ligne
            if essence_fr:
                noms_essences[essence][essence_fr] += 1
            taxon = (sigle, latin, essence_fr)
            points.append([
                float(lon), float(lat),
                arrondissements.setdefault(arrondissement, len(arrondissements)),
                rues.setdefault(rue, len(rues)), essences.setdefault(essence, len(essences)),
                float(dhp) if dhp else None,
                int(annee) if annee else None, int(remarquable) if remarquable else None,
                taxons.setdefault(taxon, len(taxons)), parcs.setdefault(parc, len(parcs)) if parc else None,
                numero or None,
            ])
    etiquettes = []
    for code in essences:
        nom = min(noms_essences[code], key=lambda nom: (-noms_essences[code][nom], nom), default="")
        etiquettes.append([code, nom])
    return {"capture": capture, "arrondissements": list(arrondissements), "rues": list(rues),
            "essences": etiquettes, "parcs": list(parcs), "taxons": list(taxons), "points": points}


def calculer_surfaces_canopee(archive, geometries):
    import ijson
    import numpy as np
    import shapely
    from shapely.geometry import shape

    index = shapely.STRtree(geometries)
    morceaux = defaultdict(list)

    def intersecter(lot):
        canopee = np.asarray(lot, dtype=object)
        invalides = ~shapely.is_valid(canopee)
        canopee[invalides] = shapely.make_valid(canopee[invalides])
        sources, cibles = index.query(canopee, predicate="intersects")
        for source, cible in zip(sources, cibles):
            morceaux[cible].append(shapely.intersection(canopee[source], geometries[cible]))

    with ZipFile(archive) as zip_canopee, zip_canopee.open("canopee-2019.geojson") as source:
        lot = []
        total = 0
        for entree in ijson.items(source, "features.item.geometry", use_float=True):
            if entree is not None:
                lot.append(shape(entree))
                total += 1
            if len(lot) >= 1024:
                intersecter(lot)
                lot.clear()
        if lot:
            intersecter(lot)
        if not total:
            raise ValueError("L’archive de canopée ne contient aucune géométrie.")
    return [shapely.union_all(morceaux[indice]).area if indice in morceaux else 0 for indice in range(len(geometries))]


def surfaces_canopee(archive, quartiers, geometries, cache):
    from .operations import empreinte_fichier

    if not archive.is_file():
        return [None] * len(geometries)
    empreintes = [empreinte_fichier(archive), empreinte_fichier(quartiers)]
    if cache.is_file():
        try:
            memo = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(memo, dict) and memo.get("empreintes") == empreintes and len(memo["surfaces"]) == len(geometries):
                return memo["surfaces"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    surfaces = calculer_surfaces_canopee(archive, geometries)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache.parent, delete=False) as fichier:
        temporaire = Path(fichier.name)
        try:
            json.dump({"empreintes": empreintes, "surfaces": surfaces}, fichier)
            fichier.close()
            temporaire.replace(cache)
        finally:
            temporaire.unlink(missing_ok=True)
    return surfaces


def analyser_quartiers(chemin, archive, cache, arbres):
    import numpy as np
    from pyproj import Transformer
    import shapely
    from shapely.geometry import mapping, shape

    projection = Transformer.from_crs(4326, 2950, always_xy=True).transform
    inverse = Transformer.from_crs(2950, 4326, always_xy=True).transform
    source = json.loads(chemin.read_text(encoding="utf-8-sig"))
    quartiers = []
    for feature in source["features"]:
        proprietes = {nom.lower(): valeur for nom, valeur in feature["properties"].items()}
        if proprietes.get("nom_mun") == "Montréal":
            quartiers.append({**feature, "properties": proprietes})
    quartiers.sort(key=lambda f: str(f["properties"]["no_qr"]))
    if not quartiers:
        raise ValueError("Les limites fournies ne contiennent aucun quartier de Montréal.")
    geographie = np.asarray([shapely.make_valid(shape(q["geometry"])) for q in quartiers], dtype=object)
    compte = np.zeros((3, len(quartiers)), dtype=int)
    if arbres["points"]:
        coordonnees = np.asarray([p[:2] for p in arbres["points"]])
        diametres = np.asarray([p[5] if p[5] is not None else np.nan for p in arbres["points"]])
        points, indices = shapely.STRtree(geographie).query(shapely.points(coordonnees), predicate="covered_by")
        ordre = np.lexsort((indices, points))
        _, premier = np.unique(points[ordre], return_index=True)
        points, indices = points[ordre[premier]], indices[ordre[premier]]
        compte[0] = np.bincount(indices, minlength=len(quartiers))
        compte[1] = np.bincount(indices[np.isfinite(diametres[points])], minlength=len(quartiers))
        compte[2] = np.bincount(indices[diametres[points] >= 60], minlength=len(quartiers))

    geometries = shapely.transform(geographie, projection, interleaved=False)
    if not all(geo.area > 0 for geo in geometries):
        raise ValueError("Les limites de quartier doivent décrire des superficies positives.")
    couvertures = surfaces_canopee(archive, chemin, geometries, cache)
    fond = shapely.transform(shapely.simplify(geometries, 8), inverse, interleaved=False)
    features = []
    for quartier, geo, contour, mesure, nombres in zip(quartiers, geometries, fond, couvertures, compte.T):
        proprietes = quartier["properties"]
        superficie = geo.area
        localises, dhp, grands = map(int, nombres)
        stats = dict(zip(CHAMPS_QUARTIERS, (
            proprietes["no_qr"], proprietes["nom_qr"], proprietes["nom_arr"], 2019 if mesure is not None else None,
            arbres["capture"], round(superficie / 1e6, 3),
            round(100 * mesure / superficie, 2) if mesure is not None else None,
            localises, dhp, grands if dhp else None, round(grands * 1e6 / superficie, 1) if dhp else None,
        )))
        features.append({"type": "Feature", "properties": stats, "geometry": mapping(contour)})
    return {"type": "FeatureCollection", "features": features}


def produire_cartes(donnees, destination):
    source_points = destination / ".points.csv"
    arbres = lire_points(source_points)
    source_points.unlink()

    limites = donnees / FICHIER_QUARTIERS
    if limites.is_file():
        quartiers = analyser_quartiers(limites, donnees / FICHIER_CANOPEE,
                                      destination.parent / ".canopee-quartiers-cache.json", arbres)
        (destination / "carte-canopee.json").write_text(json.dumps(quartiers, ensure_ascii=False, separators=(",", ":")),
                                                       encoding="utf-8")
        with (destination / "canopee-par-quartier.csv").open("w", encoding="utf-8", newline="") as fichier:
            ecrivain = csv.DictWriter(fichier, CHAMPS_QUARTIERS)
            ecrivain.writeheader()
            ecrivain.writerows(q["properties"] for q in quartiers["features"])
    for point in arbres["points"]:
        point[0], point[1] = round(point[0], 5), round(point[1], 5)
    (destination / "carte-arbres.json").write_text(json.dumps(arbres, ensure_ascii=False, separators=(",", ":")),
                                                  encoding="utf-8")
