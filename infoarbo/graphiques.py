import argparse
from itertools import groupby
import json
import math
import os
from pathlib import Path
import subprocess

import matplotlib.pyplot as plt
from matplotlib.cm import ScalarMappable
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.ticker import FuncFormatter, MaxNLocator, MultipleLocator
import numpy as np


DHP_DISPLAY_LIMIT = 150
DHP_STEP = 0.25
CANOPEE_CSV = Path(__file__).resolve().parent / "references" / "canopee-2019.csv"
DHP_COLORMAP = LinearSegmentedColormap.from_list(
    "dhp-vert-mauve",
    [(0.0, "#097D6C"), (0.25, "#58B684"), (0.45, "#B38ACB"), (1.0, "#763E91")],
)

LATEST_CAPTURE_SQL = """
CREATE TEMP MACRO cle_arrondissement(nom) AS
    regexp_replace(lower(strip_accents(nom)), '[^a-z0-9]', '', 'g');

WITH derniere_capture AS (
    SELECT chemin, capture_utc, sha256
    FROM captures
    ORDER BY capture_utc DESC, chemin DESC
    LIMIT 1
), stats_dhp AS (
    SELECT ARROND AS code, ARROND_NOM AS nom,
           avg(DHP) FILTER (WHERE DHP <= 230) AS dhp_moyen,
           100.0 * count(*) FILTER (WHERE DHP >= 60) / count(*) AS dhp_60_pct
    FROM inventaire
    JOIN derniere_capture USING (sha256)
    WHERE isfinite(DHP) AND DHP > 0
    GROUP BY ARROND, ARROND_NOM
), frequences_dhp AS (
    SELECT ARROND, ARROND_NOM, DHP, count(*) AS nb_fiches
    FROM inventaire
    JOIN derniere_capture USING (sha256)
    WHERE isfinite(DHP) AND DHP > 0
    GROUP BY ARROND, ARROND_NOM, DHP
), mesures_dhp AS (
    SELECT ARROND, ARROND_NOM, list([DHP, nb_fiches] ORDER BY DHP) AS mesures
    FROM frequences_dhp GROUP BY ARROND, ARROND_NOM
), canopee_2019 AS (
    SELECT cle_arrondissement(arrondissement) AS cle, canopee_pct
    FROM read_csv(getenv('INFOARBO_CANOPEE_CSV'), header = true, delim = ',',
                  columns = {'arrondissement': 'VARCHAR', 'canopee_pct': 'DECIMAL(4,1)'})
)
SELECT
    strftime(timezone('America/Toronto', capture_utc), '%Y-%m-%d à %H:%M:%S') AS date_capture,
    (
        SELECT list(
            {'arrond': ARROND, 'nom': ARROND_NOM, 'nb_fiches': nb_arbres}
            ORDER BY nb_arbres DESC, ARROND_NOM, ARROND
        )
        FROM effectifs_mensuels
        WHERE capture_utc = derniere_capture.capture_utc AND nb_arbres > 0
    ) AS arbres_recenses,
    (
        SELECT list(
            {'arrond': ARROND, 'nom': ARROND_NOM, 'debut': dhp_min, 'fin': dhp_max,
             'nb_fiches': nb_arbres, 'retenus': dhp_retenus::BIGINT,
             'ecartes': dhp_ecartes::BIGINT, 'dhp_moyen': dhp_moyen,
             'dhp_60_pct': dhp_60_pct, 'canopee_pct': canopee_pct}
            ORDER BY dhp_moyen DESC NULLS LAST, ARROND_NOM, ARROND, dhp_min
        )
        FROM distributions_dhp
        LEFT JOIN stats_dhp ON code IS NOT DISTINCT FROM ARROND
            AND stats_dhp.nom IS NOT DISTINCT FROM ARROND_NOM
        LEFT JOIN canopee_2019 ON cle = cle_arrondissement(ARROND_NOM)
        WHERE chemin = derniere_capture.chemin
    ) AS distributions,
    (
        SELECT list({'arrond': ARROND, 'nom': ARROND_NOM, 'mesures': mesures} ORDER BY ARROND, ARROND_NOM)
        FROM mesures_dhp
    ) AS mesures
FROM derniere_capture;
"""


def read_latest_capture(database):
    result = subprocess.run(
        ["duckdb", "-batch", "-bail", "-readonly", "-json", str(database),
         "-c", LATEST_CAPTURE_SQL],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "INFOARBO_CANOPEE_CSV": str(CANOPEE_CSV)},
    )
    captures = json.loads(result.stdout or "[]")
    if not captures:
        raise ValueError("La base ne contient aucune capture. Lance just ingest.")
    return captures[0]


def borough_label(arrond, nom):
    if nom:
        return nom
    return f"Arrondissement {arrond}" if arrond is not None else "Arrondissement inconnu"


def donnees_joyplot(capture, lissage):
    mesures = {(ligne["arrond"], ligne["nom"]): ligne["mesures"] for ligne in capture["mesures"] or []}
    arrondissements = []
    for (arrond, nom), lignes in groupby(capture["distributions"] or [], key=lambda ligne: (ligne["arrond"], ligne["nom"])):
        compte = next(lignes)
        arrondissements.append({
            "nom": borough_label(arrond, nom),
            "canopee": compte["canopee_pct"],
            "ecartees": compte["ecartes"],
            "mesures": [[dhp, int(nb)] for dhp, nb in mesures.get((arrond, nom), [])],
        })
    return {"capture": capture["date_capture"], "maximum_initial": DHP_DISPLAY_LIMIT,
            "lissage_initial": lissage, "arrondissements": arrondissements}


def format_count(count):
    return f"{count:,.0f}".replace(",", "\u202f")


def smooth_dhp(rows, grid, bandwidth):
    """Estime une densité en %/cm à partir des centres et des comptes par classe."""
    bins = [row for row in rows if row["debut"] is not None]
    if not bins:
        return np.zeros_like(grid, dtype=float)

    centers = np.array([(row["debut"] + row["fin"]) / 2 for row in bins])
    weights = np.array([row["nb_fiches"] for row in bins]) / bins[0]["retenus"]
    points = grid[:, None]
    # Le miroir à zéro conserve la masse des mesures proches de la borne physique.
    kernels = np.exp(-0.5 * ((points - centers) / bandwidth) ** 2)
    kernels += np.exp(-0.5 * ((points + centers) / bandwidth) ** 2)
    return (kernels @ weights) * (100 / math.sqrt(2 * math.pi)) / bandwidth


def draw_arbres_recenses(rows, date_capture):
    figure, axis = plt.subplots(figsize=(11, max(4, 0.4 * len(rows) + 2)), layout="constrained")
    labels = [borough_label(row["arrond"], row["nom"]) for row in rows]
    counts = [row["nb_fiches"] for row in rows]
    positions = range(len(rows))
    bars = axis.barh(positions, counts, color="#268478")
    axis.set_yticks(positions, labels)
    axis.bar_label(bars, labels=[format_count(count) for count in counts], padding=5)
    axis.invert_yaxis()
    axis.set_xlim(0, max(counts) * 1.17)
    axis.xaxis.set_major_formatter(FuncFormatter(lambda count, _: format_count(count)))
    axis.set_xlabel("Nombre d’arbres recensés")
    axis.set_title(
        f"Arbres recensés par arrondissement\nCapture du {date_capture} (Montréal)",
        loc="left",
    )
    axis.set_axisbelow(True)
    axis.grid(axis="x", alpha=0.2)
    axis.spines[["top", "right"]].set_visible(False)
    return figure


def draw_dhp(rows, date_capture, bandwidth):
    max_dhp = max((row["fin"] or 0 for row in rows), default=0)
    right = min(DHP_DISPLAY_LIMIT, max(5, max_dhp + 3 * bandwidth))
    grid = np.linspace(0, right, math.ceil(right / DHP_STEP) + 1)
    profiles = []
    for (arrond, nom), borough_rows in groupby(rows, key=lambda row: (row["arrond"], row["nom"])):
        borough_rows = list(borough_rows)
        counts = borough_rows[0]
        label = (
            f"{borough_label(arrond, nom)}\n"
            f"Retenues {format_count(counts['retenus'])} · écartées {format_count(counts['ecartes'])}"
        )
        mean = counts["dhp_moyen"]
        if mean is not None and mean > right:
            label += f"\nMoyenne {mean:.1f} cm hors cadre".replace(".", ",")
        profiles.append((label, smooth_dhp(borough_rows, grid, bandwidth), counts))

    figure, (axis, stats_axis) = plt.subplots(
        ncols=2, width_ratios=(8, 1.8), sharey=True,
        figsize=(14, max(4, 0.47 * len(profiles) + 2)), layout="constrained",
    )
    figure.set_facecolor("#FFFFFF")
    axis.set_facecolor("#F8F9FA")
    peak = max((density.max() for _, density, _ in profiles), default=0) or 1
    ridge_height = 1.7
    positions = range(len(profiles) - 1, -1, -1)
    color_scale = Normalize(vmin=0, vmax=right)
    gradient = grid[None, :]
    half_step = (grid[1] - grid[0]) / 2
    mean_points = []
    for index, (position, (_, density, counts)) in enumerate(zip(positions, profiles)):
        relative_heights = density / peak
        if not density.any():
            continue
        curve = position + ridge_height * relative_heights
        area = axis.fill_between(grid, position, curve, color="none")
        fill = axis.imshow(
            gradient, aspect="auto", origin="lower", cmap=DHP_COLORMAP, norm=color_scale,
            extent=(-half_step, right + half_step, position, position + ridge_height),
            zorder=2 + 2 * index,
        )
        fill.set_clip_path(area.get_paths()[0], axis.transData)
        outline = np.where(relative_heights > 0.0005, curve, np.nan)
        axis.plot(grid, outline, color="#212529", linewidth=1, zorder=3 + 2 * index)
        mean = counts["dhp_moyen"]
        if mean is not None and mean <= right:
            mean_points.append((mean, np.interp(mean, grid, curve)))

    if mean_points:
        means_x, means_y = zip(*mean_points)
        axis.scatter(
            means_x, means_y, marker="D", s=36, facecolors="#FFFFFF",
            edgecolors="#212529", linewidths=1.2, zorder=2 * len(profiles) + 3,
            label="DHP moyen",
        )
        axis.legend(loc="upper right")

    axis.set_yticks(positions, [label for label, _, _ in profiles])
    axis.tick_params(colors="#212529")
    axis.tick_params(axis="x", labelsize=9)
    axis.tick_params(axis="y", length=0, labelsize=9, pad=7)
    axis.set_xlim(0, right)
    axis.xaxis.set_major_locator(MultipleLocator(10))
    axis.set_ylim(-0.4, len(profiles) + ridge_height - 0.65)
    axis.set_xlabel("Diamètre à hauteur de poitrine (cm)", color="#212529")
    axis.set_title(
        f"Distribution du DHP par arrondissement\nCapture du {date_capture} (Montréal)",
        loc="left", color="#212529",
    )
    axis.set_axisbelow(True)
    axis.grid(color="#CED4DA", linewidth=0.7)
    axis.spines[["top", "right", "left"]].set_visible(False)
    axis.spines["bottom"].set_color("#637381")
    colorbar = figure.colorbar(
        ScalarMappable(norm=color_scale, cmap=DHP_COLORMAP), ax=axis,
        label="DHP (cm)", fraction=0.035, pad=0.025,
        ticks=MaxNLocator(nbins=6, integer=True),
    )
    colorbar.ax.tick_params(labelsize=9, colors="#212529")
    stats_axis.set_axis_off()
    for x, heading, field in (
        (0.25, "DHP\n≥ 60 cm", "dhp_60_pct"),
        (0.75, "Canopée\n2019", "canopee_pct"),
    ):
        stats_axis.text(
            x, 0.98, heading, transform=stats_axis.transAxes, ha="center", va="top",
            fontsize=9, weight="bold", color="#212529",
        )
        for position, (_, _, counts) in zip(positions, profiles):
            value = counts[field]
            label = "—" if value is None else f"{value:.1f}\u202f%".replace(".", ",")
            stats_axis.text(
                x, position, label, transform=stats_axis.get_yaxis_transform(),
                ha="center", va="center", fontsize=9, color="#212529",
            )
    footer = (
        "Répartition des diamètres · L’aire sous la courbe indique la proportion d’arbres"
        f" · Lissage de {bandwidth:g} cm"
    )
    if max_dhp > DHP_DISPLAY_LIMIT:
        outside = sum(row["nb_fiches"] for row in rows if (row["debut"] or 0) >= DHP_DISPLAY_LIMIT)
        footer += f"\n{format_count(outside)} mesures à partir de {DHP_DISPLAY_LIMIT} cm hors cadre, incluses dans les pourcentages"
    figure.text(0.99, 0.01, footer, ha="right", va="bottom", fontsize=9, color="#637381")
    figure.get_layout_engine().set(rect=(0, 0.07, 1, 0.93))
    return figure


def main():
    parser = argparse.ArgumentParser(description="Trace les graphiques de la dernière capture.")
    parser.add_argument("database", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--lissage", type=float, default=5, help="largeur du lissage gaussien en cm")
    args = parser.parse_args()
    if not math.isfinite(args.lissage) or args.lissage < DHP_STEP:
        parser.error(f"--lissage attend une largeur finie d’au moins {DHP_STEP:g} cm")
    if not args.database.is_file():
        parser.exit(1, f"Base DuckDB introuvable : {args.database}. Lance just ingest.\n")
    try:
        capture = read_latest_capture(args.database)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except subprocess.CalledProcessError as error:
        parser.exit(1, error.stderr)

    args.destination.mkdir(parents=True, exist_ok=True)
    date = capture["date_capture"]
    for figure, filename in (
        (draw_arbres_recenses(capture["arbres_recenses"], date), "arbres-recenses-par-arrondissement.png"),
        (draw_dhp(capture["distributions"], date, args.lissage), "distribution-dhp.png"),
    ):
        output = args.destination / filename
        figure.savefig(output, dpi=200)
        plt.close(figure)
        print(output)
    donnees = args.destination / "distribution-dhp.json"
    donnees.write_text(json.dumps(donnees_joyplot(capture, args.lissage), ensure_ascii=False,
                                   separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    print(donnees)


if __name__ == "__main__":
    main()
