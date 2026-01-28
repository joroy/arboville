import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import binom
import seaborn as sns


def compute_binomial(T, N, p_values):
    data = []
    for p in p_values:
        for d in range(1, N + 1):
            if d <= T:
                prob = 1.0
            else:
                prob = binom.cdf(T - 1, d - 1, p)
            data.append({'p': p, 'd': d, 'P(d)': prob})
    return data

def draw_ts_graph(T, N, p_ticks, p_estime, p_labels, p_colors):
    data_ticks = compute_binomial(T, N, p_ticks)
    df_ticks = pd.DataFrame(data_ticks)

    plt.figure(figsize=(12, 8))
    sns.set_style("whitegrid")

    sns.lineplot(data=df_ticks, x='d', y='P(d)', hue='p', 
                palette='viridis', marker='o', linewidth=2, markersize=6, alpha=0.7, legend="full")

    # données estimées
    data_estime = compute_binomial(T, N, p_estime)
    df_estime = pd.DataFrame(data_estime)

    for p_cur_estimate, p_label, p_color in zip(p_estime, p_labels, p_colors):
        emphasis_data = df_estime[df_estime['p'] == p_cur_estimate]
        plt.plot(emphasis_data['d'], emphasis_data['P(d)'], 
                color=p_color, linewidth=3, marker='D', markersize=8,
                markeredgecolor='black', markeredgewidth=1,
                label=f'{p_cur_estimate}({p_label})')

    plt.xlabel("Position $d$ dans la liste", fontsize=12)
    plt.ylabel("Probabilité d'être appelé", fontsize=12)
    plt.title(f"Probabilité d'être appelé pour $T={T}$, $N={N}$", fontsize=14)
    plt.xticks(range(1, N + 1))
    plt.yticks(np.arange(0, 1.1, 0.05))
    plt.legend(ncol=2, title='Valeur de p', loc='upper right', title_fontsize=12)
    plt.ylim(0, 1.04)

    plt.tight_layout()
    
    return plt

def save_ts_graph(plt_obj, filename="graphique.png", dpi=300, **save_kwargs):
    default_save_kwargs = {
        'bbox_inches': 'tight',
        'dpi': dpi,
        'format': 'png'
    }

    save_params = {**default_save_kwargs, **save_kwargs}
    
    plt_obj.savefig(filename, **save_params)
    print(f"Graphique sauvegardé sous : {filename}")


def create_and_save_ts_graph(T, N, p_ticks, p_estime, p_labels, p_colors, 
                            filename="graphique.png", dpi=300, **save_kwargs):
    plt_obj = draw_ts_graph(T, N, p_ticks, p_estime, p_labels, p_colors)
    save_ts_graph(plt_obj, filename, dpi, **save_kwargs)
    plt_obj.show()

# Option 1: Draw and save separately (more flexible)
plt_figure = draw_ts_graph(3, 20, [x / 10.0 for x in range(1, 10)], 
                          [0.279, 0.268, 0.249],
                          ["Temps 2x", "Temps 1.5x", "Lendemain de Kung-Fu"],
                          ['red', 'green', 'orange'])

save_ts_graph(plt_figure, filename="result/ts_3_20.png", dpi=600)
plt_figure.show()


plt_figure = draw_ts_graph(2, 20, [x / 10.0 for x in range(1, 10)], 
                        [0.279, 0.268, 0.249],
                        ["Temps 2x", "Temps 1.5x", "Lendemain de Kung-Fu"],
                        ['red', 'green', 'orange'])

save_ts_graph(plt_figure, filename="result/ts_2_20.png", dpi=600)
plt_figure.show()
