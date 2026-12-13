const LIMITE_DHP_MOYEN = 230;
const LARGEUR_CLASSE = 5;

function deciles(positions, total) {
    if (!total) return Array(9).fill(null);
    const valeurAuRang = (rang) => positions.find(([, cumul]) => cumul > rang)[0];
    return Array.from({ length: 9 }, (_, index) => {
        const rang = (total - 1) * ((index + 1) / 10);
        const inferieur = Math.floor(rang);
        const debut = valeurAuRang(inferieur);
        const fin = valeurAuRang(Math.ceil(rang));
        return debut + (fin - debut) * (rang - inferieur);
    });
}

export function calculerProfil(arrondissement, minimum, maximum, lissage, grille) {
    const classes = new Map();
    const positions = [];
    let retenues = 0;
    let ecartees = arrondissement.ecartees;
    let somme = 0;
    let nombrePourMoyenne = 0;
    let grandsDhp = 0;
    for (const [dhp, nombre] of arrondissement.mesures) {
        if (dhp < minimum || dhp > maximum) {
            ecartees += nombre;
            continue;
        }
        retenues += nombre;
        positions.push([dhp, retenues]);
        if (dhp <= LIMITE_DHP_MOYEN) {
            somme += dhp * nombre;
            nombrePourMoyenne += nombre;
        }
        if (dhp >= 60) grandsDhp += nombre;
        const borne = Math.floor(dhp / LARGEUR_CLASSE) * LARGEUR_CLASSE;
        classes.set(borne, (classes.get(borne) || 0) + nombre);
    }

    const gaussienne = (distance) => Math.exp(-0.5 * (distance / lissage) ** 2);
    const repartition = [...classes].map(([borne, nombre]) => [
        (Math.max(borne, minimum) + Math.min(borne + LARGEUR_CLASSE, maximum)) / 2,
        nombre / retenues,
    ]);
    const densite = grille.map((x) => repartition.reduce((total, [centre, poids]) => (
        total + poids * (gaussienne(x - centre) + gaussienne(x + centre))
    ), 0) * 100 / (Math.sqrt(2 * Math.PI) * lissage));

    return {
        nom: arrondissement.nom,
        retenues,
        ecartees,
        canopee: arrondissement.canopee,
        moyenne: nombrePourMoyenne ? somme / nombrePourMoyenne : null,
        grandsDhp: retenues ? grandsDhp * 100 / retenues : null,
        deciles: deciles(positions, retenues),
        densite,
    };
}
