import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
import re

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, PercentFormatter


def draw_history(rows, period):
    if period == "mensuel":
        dates = [date.fromisoformat(row["mois"]) for row in rows]
        step = max(1, (len(dates) + 8) // 9)
        locator = FixedLocator(mdates.date2num(dates[::step]))
        formatter = mdates.DateFormatter("%Y-%m")
        margin = timedelta(days=16)
    else:
        dates = [date(int(row["annee"]), 1, 1) for row in rows]
        locator = mdates.YearLocator(base=max(1, (dates[-1].year - dates[0].year + 8) // 9))
        formatter = mdates.DateFormatter("%Y")
        margin = timedelta(days=180)

    figure, axes = plt.subplots(2, 2, sharex=True, figsize=(10, 6), layout="constrained")
    figure.suptitle(f"Suivi {period} · {rows[0]['acronyme']} · {rows[0]['ARROND_NOM']}")
    for axis, (field, title) in zip(axes.flat, (
        ("nb_arbres", "Arbres recensés"),
        ("dhp_moyen", "DHP moyen (cm)"),
        ("dhp_median", "DHP médian (cm)"),
        ("dhp_60_pct", "DHP ≥ 60 cm"),
    )):
        values = [float(row[field]) if row[field] else float("nan") for row in rows]
        axis.plot(dates, values, color="#097D6C", marker="o", markersize=4)
        axis.set_title(title, loc="left")
        axis.grid(alpha=0.3)
        axis.tick_params(axis="x", labelsize=8)
        axis.spines[["top", "right"]].set_visible(False)
    axes[1, 1].yaxis.set_major_formatter(PercentFormatter(xmax=100))
    axes[0, 0].xaxis.set_major_locator(locator)
    axes[0, 0].xaxis.set_major_formatter(formatter)
    axes[0, 0].set_xlim(dates[0] - margin, dates[-1] + margin)
    return figure


def main():
    parser = argparse.ArgumentParser(description="Trace l’évolution des indicateurs d’un arrondissement.")
    parser.add_argument("acronyme", nargs="?", type=str.upper, help="sans acronyme, trace tous les arrondissements")
    parser.add_argument("periode", choices=("mensuel", "annuel"))
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()

    source = args.destination / f"indicateurs-{args.periode}s.csv"
    series = {}
    with source.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            acronyme = row["acronyme"]
            if acronyme and re.fullmatch(r"[A-Z]+", acronyme) and args.acronyme in (None, acronyme):
                series.setdefault(acronyme, []).append(row)
    if args.acronyme and not series:
        parser.exit(1, f"Aucun indicateur pour l’acronyme « {args.acronyme} ».\n")

    for acronyme, rows in series.items():
        figure = draw_history(rows, args.periode)
        output = args.destination / f"suivi-{args.periode}-{acronyme}.png"
        figure.savefig(output, dpi=200)
        plt.close(figure)
        print(output)


if __name__ == "__main__":
    main()
