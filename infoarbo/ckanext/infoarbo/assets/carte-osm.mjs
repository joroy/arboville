import { annoterCoursLeaflet } from "./cours-carte.mjs";

export const normaliser = (texte) => texte.toLocaleLowerCase("fr-CA").normalize("NFD")
    .replace(/\p{M}/gu, "").replace(/[’‘]/g, "'").replace(/[‐‑–—]/g, "-");
const attributionOSM = '© <a href="https://www.openstreetmap.org/copyright">Contributeurs d’OpenStreetMap</a>';
export const ZOOM_MAX = 22;
export const ROTATION_LEAFLET = { rotate: true, dragRotate: false, preventPageGestures: false };

export function activerAgrandissementCarte(panneau) {
    const bouton = panneau.querySelector("[data-agrandir-carte]");
    bouton.addEventListener("click", () => {
        const agrandie = panneau.classList.toggle("ia-carte-panneau-agrandi");
        bouton.setAttribute("aria-expanded", String(agrandie));
        bouton.title = agrandie ? "Réduire la carte" : "Agrandir la carte";
        bouton.setAttribute("aria-label", bouton.title);
    });
}

export function activerRotationCarte(panneau, orienter) {
    const commandes = panneau.querySelector(".ia-carte-rotation");
    const boutons = commandes.querySelectorAll("[data-rotation-carte]");
    let angle = 0;
    const prochainPas = (bouton) => {
        const initial = Number(bouton.dataset.rotationCarte);
        return angle === 0 ? initial : Math.sign(initial) * 90;
    };
    for (const bouton of boutons) {
        bouton.addEventListener("click", () => {
            const pas = prochainPas(bouton);
            const suivant = pas ? (angle + pas + 360) % 360 : 0;
            if (suivant === angle) return;
            const precedent = angle;
            angle = suivant;
            commandes.style.setProperty("--orientation-carte", `${angle}deg`);
            for (const commande of boutons) {
                const increment = prochainPas(commande);
                if (!increment) continue;
                const sens = increment < 0 ? "gauche" : "droite";
                commande.title = `Tourner de ${Math.abs(increment)}° à ${sens}`;
                commande.setAttribute("aria-label", commande.title);
            }
            orienter(angle, precedent);
        });
    }
    return () => angle;
}

export function ajouterFondOpenStreetMap(carte, indicationTuiles) {
    const { url, zoom_natif: zoomNatif, classe = "", credit } = JSON.parse(carte.getContainer().dataset.fondCarte);
    const fond = window.L.tileLayer(url, {
        attribution: credit ? `${attributionOSM} · ${credit}` : attributionOSM,
        className: classe, referrerPolicy: "strict-origin-when-cross-origin", keepBuffer: 1, updateWhenIdle: true,
        maxNativeZoom: zoomNatif, maxZoom: ZOOM_MAX,
    });
    let tuilesRecues = false;
    fond.on("tileload", () => {
        tuilesRecues = true;
        indicationTuiles.hidden = true;
    });
    fond.on("tileerror", () => { indicationTuiles.hidden = tuilesRecues; });
    fond.addTo(carte);
}

function dansIntervalle(valeur, minimum, maximum) {
    return (minimum === null || (valeur != null && valeur >= minimum)) &&
        (maximum === null || (valeur != null && valeur <= maximum));
}

export function preparerFiltreArbres({ points, rues, parcs = [] }) {
    const nomsRues = rues.map(normaliser);
    const nomsParcs = parcs.map(normaliser);
    return ({ arrondissement, essence, lieu, dhpMin, dhpMax, anneeMin, anneeMax, remarquable }) => {
        const recherche = normaliser(lieu.trim());
        return points.filter(([, , a, r, e, dhp, annee, statut, , parc]) =>
            (arrondissement === null || arrondissement === a) &&
            (essence === null || essence === e) &&
            (!recherche || nomsRues[r]?.includes(recherche) || nomsParcs[parc]?.includes(recherche)) &&
            dansIntervalle(dhp, dhpMin, dhpMax) && dansIntervalle(annee, anneeMin, anneeMax) &&
            (remarquable === "" || (remarquable === "inconnu" ? statut == null : statut === Number(remarquable))));
    };
}

function couleurDhp(dhp) {
    if (dhp == null) return "#59656a";
    if (dhp >= 120) return "#512773";
    if (dhp >= 90) return "#775199";
    return dhp >= 60 ? "#146051" : "#288270";
}

function detailsArbre(point, donnees) {
    const [, , a, r, , dhp, annee, remarquable, taxon, parc, numero] = point;
    const [sigle, latin, francais] = donnees.taxons?.[taxon] || [];
    const contenu = document.createElement("div");
    const titre = document.createElement("strong");
    titre.textContent = francais || latin || "Arbre recensé";
    contenu.append(titre);
    const liste = document.createElement("dl");
    liste.className = "ia-detail-arbre";
    const position = [numero, donnees.rues[r]].filter(Boolean).join(" ");
    const nombres = new Intl.NumberFormat("fr-CA", { maximumFractionDigits: 2 });
    for (const [nom, valeur] of [
        ["Nom latin", latin], ["Sigle", sigle], ["Arrondissement", donnees.arrondissements[a]],
        ["Rue", position], ["Parc", donnees.parcs?.[parc]],
        ["DHP", dhp == null ? "Indisponible" : `${nombres.format(dhp)} cm`],
        ["Année de plantation", annee ?? "Non renseignée"],
        ["Arbre remarquable", remarquable == null ? "Non renseigné" : remarquable === 1 ? "Oui" : "Non"],
    ]) {
        if (valeur == null || valeur === "") continue;
        const terme = document.createElement("dt");
        const definition = document.createElement("dd");
        terme.textContent = nom;
        definition.textContent = valeur;
        liste.append(terme, definition);
    }
    contenu.append(liste);
    return contenu;
}

export function creerCarteOpenStreetMap(section, donnees, quartiers, limites, cours) {
    const L = window.L;
    const conteneur = section.querySelector("[data-carte-osm]");
    const indicationTuiles = section.querySelector("[data-statut-tuiles]");
    const carte = L.map(conteneur, { minZoom: 9, maxZoom: ZOOM_MAX, zoomControl: false,
                                   zoomAnimation: false, ...ROTATION_LEAFLET });
    const ajuster = ([ouest, sud, est, nord]) => {
        carte.fitBounds([[sud, ouest], [nord, est]], { padding: [24, 24], maxZoom: 17 });
    };
    ajuster(limites);
    L.control.zoom({ zoomInTitle: "Zoom avant", zoomOutTitle: "Zoom arrière" }).addTo(carte);
    L.control.scale({ imperial: false }).addTo(carte);
    ajouterFondOpenStreetMap(carte, indicationTuiles);
    annoterCoursLeaflet(carte, cours);
    if (quartiers.length) {
        L.geoJSON(quartiers, { interactive: false, style: { color: "#6a7f80", weight: 1, opacity: 0.55, fill: false } }).addTo(carte);
    }

    // Dessine les arbres en coordonnées écran dans le panneau non tourné.
    const panneauCarte = carte.getPane("mapPane");
    const calque = L.DomUtil.create("canvas", "ia-osm-points leaflet-zoom-hide", panneauCarte);
    calque.setAttribute("aria-hidden", "true");
    const contexte = calque.getContext("2d");
    let arbres = [];
    let arbresAffiches = true;
    let image;
    let zoomEnCours = false;

    function redessiner() {
        cancelAnimationFrame(image);
        image = requestAnimationFrame(() => {
            calque.hidden = zoomEnCours || !arbresAffiches;
            if (calque.hidden) return;
            const taille = carte.getSize();
            const pixels = Math.min(2, window.devicePixelRatio || 1);
            L.DomUtil.setPosition(calque, L.DomUtil.getPosition(panneauCarte).multiplyBy(-1));
            calque.style.width = `${taille.x}px`;
            calque.style.height = `${taille.y}px`;
            calque.width = taille.x * pixels;
            calque.height = taille.y * pixels;
            contexte.scale(pixels, pixels);
            const cadre = carte.getBounds().pad(0.02);
            const ouest = cadre.getWest(), est = cadre.getEast(), nord = cadre.getNorth(), sud = cadre.getSouth();
            const rayon = carte.getZoom() >= 16 ? 3.5 : carte.getZoom() >= 13 ? 2 : 1.15;
            contexte.globalAlpha = carte.getZoom() >= 16 ? 0.95 : 0.8;
            for (const [lon, lat, , , , dhp] of arbres) {
                if (lon < ouest || lon > est || lat < sud || lat > nord) continue;
                const { x, y } = carte.latLngToContainerPoint([lat, lon]);
                contexte.fillStyle = couleurDhp(dhp);
                contexte.beginPath();
                contexte.arc(x, y, rayon, 0, 2 * Math.PI);
                contexte.fill();
            }
        });
    }

    carte.on("zoomstart", () => {
        zoomEnCours = true;
        calque.hidden = true;
    });
    carte.on("zoomend", () => {
        zoomEnCours = false;
        redessiner();
    });
    carte.on("moveend resize rotate", redessiner);
    new ResizeObserver(() => carte.invalidateSize()).observe(conteneur);
    const panneau = conteneur.closest(".ia-carte-panneau");
    activerAgrandissementCarte(panneau);
    activerRotationCarte(panneau, (angle) => carte.setBearing(angle));
    carte.on("click", (event) => {
        if (!arbresAffiches) return;
        const rayon = 8;
        const cadre = L.latLngBounds([[-rayon, -rayon], [-rayon, rayon], [rayon, -rayon], [rayon, rayon]]
            .map((decalage) => carte.containerPointToLatLng(event.containerPoint.add(decalage))));
        let plusProche;
        let distanceMin = rayon ** 2;
        for (const point of arbres) {
            const [lon, lat] = point;
            if (!cadre.contains([lat, lon])) continue;
            const { x, y } = carte.latLngToContainerPoint([lat, lon]);
            const distance = (x - event.containerPoint.x) ** 2 + (y - event.containerPoint.y) ** 2;
            if (distance < distanceMin) {
                plusProche = point;
                distanceMin = distance;
            }
        }
        if (plusProche) {
            L.popup().setLatLng([plusProche[1], plusProche[0]])
                .setContent(detailsArbre(plusProche, donnees)).openOn(carte);
        }
    });

    const repere = L.circleMarker([0, 0], { radius: 8, color: "#fff", weight: 2, fillColor: "#005eb8", fillOpacity: 1 });
    let repereArbre = false;

    function actualiserRepere() {
        if (repereArbre && !arbresAffiches) repere.remove();
        else repere.addTo(carte);
    }

    return {
        ajuster,
        centrer(position, arbre) {
            repereArbre = arbre;
            repere.setLatLng(position);
            actualiserRepere();
            carte.setView(position, Math.max(19, carte.getZoom()), { animate: false });
        },
        afficher(points, visibles) {
            arbres = points;
            arbresAffiches = visibles;
            if (repereArbre) actualiserRepere();
            carte.closePopup();
            redessiner();
        },
    };
}
