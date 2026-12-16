import { activerAgrandissementCarte, ajouterFondOpenStreetMap, ZOOM_MAX } from "./carte-osm.mjs";

function placerEtiquettes(carte, etiquettes, points) {
    const L = window.L;
    const taille = carte.getSize();
    const cadre = L.bounds([6, 6], [taille.x - 6, taille.y - 24]);
    const zones = points.map(({ position }) => {
        const pixel = carte.latLngToContainerPoint(position);
        return L.bounds(pixel.subtract([10, 10]), pixel.add([10, 10]));
    });
    zones.push(L.bounds([0, 0], [44, 78])); // Contrôle du zoom.
    const pas = 8;

    for (const { position, etiquette, trait } of etiquettes) {
        const ancre = carte.latLngToContainerPoint(position);
        const element = etiquette.getElement();
        const visible = carte.getBounds().contains(position);
        element.style.visibility = visible ? "" : "hidden";
        trait.setStyle({ opacity: visible ? 0.85 : 0 });
        if (!visible) continue;

        const demi = L.point(element.offsetWidth / 2 + 2, element.offsetHeight / 2 + 2);
        const min = cadre.min.add(demi);
        const max = cadre.max.subtract(demi);
        const rectangle = (centre) => L.bounds(centre.subtract(demi), centre.add(demi));
        let centre = L.point(
            Math.max(min.x, Math.min(ancre.x, max.x)),
            Math.max(min.y, Math.min(ancre.y, max.y)),
        );
        let distanceMin = Infinity;
        for (let y = min.y; y <= max.y; y += pas) {
            for (let x = min.x; x <= max.x; x += pas) {
                const distance = (x - ancre.x) ** 2 + (y - ancre.y) ** 2;
                if (distance >= distanceMin) continue;
                const candidat = L.point(x, y);
                const zone = rectangle(candidat);
                if (zones.some((reserve) => reserve.intersects(zone))) continue;
                centre = candidat;
                distanceMin = distance;
            }
        }
        zones.push(rectangle(centre));
        const destination = carte.containerPointToLatLng(centre);
        etiquette.setLatLng(destination);
        trait.setLatLngs([position, destination]);
    }
}

function styleRepere({ selectionne, voisin }) {
    return selectionne ? { radius: 9, fillColor: "#005eb8" }
        : { radius: voisin ? 6 : 8, fillColor: voisin ? "#146051" : "#a6192e" };
}

function memesPositions(anciens, nouveaux) {
    return anciens.length === nouveaux.length && anciens.every(({ position }, index) =>
        position.every((valeur, axe) => valeur === nouveaux[index].position[axe]));
}

export function preparerCarteTerrain(conteneur, indicationTuiles) {
    const L = window.L;
    const panneau = conteneur.closest("[data-panneau-carte]");
    const afficherArbres = panneau.querySelector("[data-afficher-arbres]");
    let carte;
    let couches;
    let carteVide = false;
    let source = [];
    let points = [];
    const reperes = [];
    const etiquettes = [];
    const placer = () => placerEtiquettes(carte, etiquettes, points);

    activerAgrandissementCarte(panneau);
    new ResizeObserver(() => carte?.invalidateSize()).observe(conteneur);
    afficherArbres.addEventListener("change", () => actualiser(source, true, carteVide));

    function actualiser(nouveauxPoints, suivi = false, montrerCarteVide = false) {
        const memeCadrage = memesPositions(source, nouveauxPoints);
        source = nouveauxPoints;
        carteVide = montrerCarteVide;
        panneau.hidden = source.length === 0 && !carteVide;
        if (panneau.hidden) {
            carte?.remove();
            carte = null;
            indicationTuiles.hidden = true;
            points = [];
            reperes.length = 0;
            etiquettes.length = 0;
            return;
        }

        const nouvelleCarte = !carte;
        if (nouvelleCarte) {
            carte = L.map(conteneur, { maxZoom: ZOOM_MAX, zoomControl: false, zoomAnimation: false });
            couches = L.layerGroup().addTo(carte);
            L.control.zoom({ zoomInTitle: "Zoom avant", zoomOutTitle: "Zoom arrière" }).addTo(carte);
            ajouterFondOpenStreetMap(carte, indicationTuiles);
            carte.on("moveend resize", placer);
            carte.on("zoomstart", () => conteneur.classList.add("ia-carte-zoom-en-cours"));
            carte.on("zoomend", () => {
                placer();
                conteneur.classList.remove("ia-carte-zoom-en-cours");
            });
        }

        const visibles = afficherArbres.checked ? source : source.filter(({ arbre }) => !arbre);
        const memesReperes = memeCadrage && memesPositions(points, visibles) && points.every(({ url, voisin }, index) =>
            url === visibles[index].url && voisin === visibles[index].voisin);
        points = visibles;
        if (memesReperes && !nouvelleCarte) {
            for (const [index, point] of points.entries()) {
                const { marqueur, lien, trait, texte } = reperes[index];
                const style = styleRepere(point);
                marqueur.setRadius(style.radius).setStyle({ fillColor: style.fillColor });
                texte.textContent = point.libelle;
                if (lien) {
                    lien.textContent = point.etiquette;
                    if (point.selectionne) lien.setAttribute("aria-current", "true");
                    else lien.removeAttribute("aria-current");
                    trait.setStyle({ color: style.fillColor });
                }
                if (point.selectionne) marqueur.bringToFront();
            }
            placer();
            return carte;
        }

        for (const { etiquette } of etiquettes) etiquette.getElement().hidden = true;
        couches.clearLayers();
        reperes.length = 0;
        etiquettes.length = 0;
        if (nouvelleCarte || (!memeCadrage && !suivi)) {
            if (source.length === 0) {
                carte.setView([45.51, -73.62], 12);
            } else if (source.length === 1) {
                carte.setView(source[0].position, 19);
            } else {
                carte.fitBounds(source.map(({ position }) => position), { padding: [24, 24] });
            }
        }

        let marqueurSelectionne;
        for (const point of points) {
            const { position, libelle, voisin, selectionne, etiquette: texteEtiquette, url } = point;
            const style = styleRepere(point);
            const marqueur = L.circleMarker(position, { ...style, color: "#fff", weight: 2, fillOpacity: 1 }).addTo(couches);
            const repere = { marqueur, texte: document.createElement(!voisin && url ? "a" : "span") };
            repere.texte.textContent = libelle;
            reperes.push(repere);
            if (voisin) {
                const lien = document.createElement("a");
                lien.href = url;
                lien.dataset.selectionTerrain = "";
                lien.textContent = texteEtiquette;
                if (selectionne) lien.setAttribute("aria-current", "true");
                L.DomEvent.disableClickPropagation(lien);
                const etiquette = L.tooltip({ direction: "center", permanent: true, interactive: true, className: "ia-terrain-etiquette" })
                    .setContent(lien).setLatLng(position).addTo(couches);
                etiquette.getElement().removeAttribute("role");
                const trait = L.polyline([position, position], { color: style.fillColor, weight: 1, interactive: false })
                    .addTo(couches).bringToBack();
                etiquettes.push({ position, etiquette, trait });
                repere.lien = lien;
                repere.trait = trait;
                marqueur.bindTooltip(repere.texte, { direction: "top", offset: [0, -8] });
            } else {
                if (url) repere.texte.href = url;
                marqueur.bindPopup(repere.texte);
            }
            if (selectionne) marqueurSelectionne = marqueur;
        }
        if (marqueurSelectionne) marqueurSelectionne.bringToFront();
        placer();
        return carte;
    }

    return actualiser;
}
