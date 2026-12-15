import { ajouterFondOpenStreetMap } from "./carte-osm.mjs";

const formulaire = document.querySelector(".ia-terrain-recherche[data-suggestions]");
const champ = formulaire.querySelector("#terrain-recherche");
const liste = formulaire.querySelector("#terrain-suggestions");

champ.setAttribute("role", "combobox");
champ.setAttribute("aria-autocomplete", "list");
champ.setAttribute("aria-controls", liste.id);
champ.setAttribute("aria-expanded", "false");

let delai;
let requete;
let selection = -1;

function fermerSuggestions() {
    clearTimeout(delai);
    requete?.abort();
    selection = -1;
    liste.replaceChildren();
    liste.hidden = true;
    champ.setAttribute("aria-expanded", "false");
    champ.removeAttribute("aria-activedescendant");
}

function choisir(option) {
    champ.value = option.dataset.valeur;
    fermerSuggestions();
    formulaire.requestSubmit();
}

async function afficherSuggestions(saisie) {
    const controleur = new AbortController();
    requete = controleur;
    const url = new URL(formulaire.dataset.suggestions, document.baseURI);
    url.searchParams.set("q", saisie);

    try {
        const reponse = await fetch(url, { signal: controleur.signal });
        if (!reponse.ok) return;
        const suggestions = await reponse.json();
        if (controleur.signal.aborted || suggestions.length === 0) return;

        const options = suggestions.map(({ valeur, libelle }, index) => {
            const option = document.createElement("li");
            option.id = `${liste.id}-${index}`;
            option.setAttribute("role", "option");
            option.setAttribute("aria-selected", "false");
            option.dataset.valeur = valeur;
            option.textContent = libelle;
            return option;
        });
        liste.replaceChildren(...options);
        liste.hidden = false;
        champ.setAttribute("aria-expanded", "true");
    } catch {
        // Le formulaire reste disponible si les suggestions sont indisponibles.
    }
}

function actualiserSuggestions(evenement) {
    fermerSuggestions();
    const saisie = champ.value.trim();
    if (!evenement.isComposing && saisie.length >= 2) {
        delai = setTimeout(() => afficherSuggestions(saisie), 180);
    }
}

champ.addEventListener("input", actualiserSuggestions);
champ.addEventListener("compositionend", actualiserSuggestions);
champ.addEventListener("blur", fermerSuggestions);

liste.addEventListener("mousedown", (evenement) => evenement.preventDefault());
liste.addEventListener("click", (evenement) => {
    const option = evenement.target.closest("[role=option]");
    if (option) choisir(option);
});

champ.addEventListener("keydown", (evenement) => {
    if (evenement.isComposing) return;
    if (evenement.key === "Escape") {
        if (!liste.hidden) evenement.preventDefault();
        fermerSuggestions();
        return;
    }
    if (liste.hidden) return;

    const options = liste.children;
    if (evenement.key === "Enter" && selection >= 0) {
        evenement.preventDefault();
        choisir(options[selection]);
    } else if (evenement.key === "ArrowDown" || evenement.key === "ArrowUp") {
        evenement.preventDefault();
        options[selection]?.setAttribute("aria-selected", "false");
        if (evenement.key === "ArrowDown") {
            selection = (selection + 1) % options.length;
        } else {
            selection = selection <= 0 ? options.length - 1 : selection - 1;
        }
        const option = options[selection];
        option.setAttribute("aria-selected", "true");
        champ.setAttribute("aria-activedescendant", option.id);
        option.scrollIntoView({ block: "nearest" });
    }
});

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

function preparerCarteTerrain(conteneur, indicationTuiles) {
    const L = window.L;
    let carte;
    let couches;
    let points = [];
    const reperes = [];
    const etiquettes = [];
    const placer = () => placerEtiquettes(carte, etiquettes, points);

    return (nouveauxPoints) => {
        conteneur.hidden = nouveauxPoints.length === 0;
        if (conteneur.hidden) {
            carte?.remove();
            carte = null;
            indicationTuiles.hidden = true;
            points = [];
            reperes.length = 0;
            etiquettes.length = 0;
            return;
        }

        if (!carte) {
            carte = L.map(conteneur, { maxZoom: 19, scrollWheelZoom: false, zoomControl: false });
            couches = L.layerGroup().addTo(carte);
            L.control.zoom({ zoomInTitle: "Zoom avant", zoomOutTitle: "Zoom arrière" }).addTo(carte);
            ajouterFondOpenStreetMap(carte, indicationTuiles);
            carte.on("moveend resize", placer);
        }

        const memeCadrage = points.length === nouveauxPoints.length && points.every(({ position }, index) =>
            position.every((valeur, axe) => valeur === nouveauxPoints[index].position[axe]));
        const memesReperes = memeCadrage && points.every(({ url, voisin }, index) =>
            url === nouveauxPoints[index].url && voisin === nouveauxPoints[index].voisin);
        points = nouveauxPoints;
        if (memesReperes) {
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
        if (!memeCadrage) {
            if (points.length === 1) {
                carte.setView(points[0].position, carte.getMaxZoom());
            } else {
                carte.fitBounds(points.map(({ position }) => position), { padding: [24, 24] });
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
    };
}

async function chargerFragment(url, nom, signal) {
    const requete = new URL(url);
    requete.hash = "";
    requete.searchParams.set("fragment", nom);
    const reponse = await fetch(requete, { signal, redirect: "error" });
    if (!reponse.ok) throw new Error("Résultats du mode terrain indisponibles");
    const gabarit = document.createElement("template");
    gabarit.innerHTML = await reponse.text();
    return gabarit.content;
}

const contenu = document.querySelector("[data-terrain-contenu]");
const conteneurCarte = contenu.querySelector("[data-points-terrain]");
if (conteneurCarte && window.L) {
    const actualiserCarte = preparerCarteTerrain(conteneurCarte, contenu.querySelector("[data-statut-tuiles]"));
    actualiserCarte(JSON.parse(conteneurCarte.dataset.pointsTerrain));

    const destination = contenu.querySelector("#destination");
    const trajet = contenu.querySelector('[data-terrain-zone="trajet"]');
    const message = document.querySelector("[data-terrain-message]");
    const zones = contenu.querySelectorAll("[data-terrain-zone]");
    let rechercheAffichee = new URL(location.href).searchParams.get("q") || "";
    let requeteSelection;
    let requeteTrajet;

    function afficherMessage(texte) {
        message.textContent = texte;
        message.hidden = false;
    }

    async function afficherSelection(url, { ajouterHistorique = false, montrerDestination = false, centrerCarte = false } = {}) {
        requeteSelection?.abort();
        const controleur = new AbortController();
        requeteSelection = controleur;
        const { signal } = controleur;
        message.hidden = true;
        contenu.setAttribute("aria-busy", "true");

        try {
            const resultats = await chargerFragment(url, "resultats", signal);
            if (signal.aborted) return;
            const donneesCarte = resultats.querySelector("[data-points-terrain]").dataset.pointsTerrain;
            const points = JSON.parse(donneesCarte);
            const lienActif = document.activeElement?.closest("[data-selection-terrain]")?.href;
            requeteTrajet?.abort();
            for (const zone of zones) {
                const nouvelle = resultats.querySelector(`[data-terrain-zone="${zone.dataset.terrainZone}"]`);
                zone.replaceChildren(...nouvelle.childNodes);
            }
            destination.hidden = resultats.querySelector("#destination").hidden;
            conteneurCarte.dataset.pointsTerrain = donneesCarte;
            const carte = actualiserCarte(points);
            if (centrerCarte && carte) carte.panTo(points[0].position, { animate: false });
            const recherche = new URL(url).searchParams.get("q") || "";
            if (recherche !== rechercheAffichee) {
                champ.value = recherche;
                fermerSuggestions();
                rechercheAffichee = recherche;
            }
            if (ajouterHistorique && url !== location.href) history.pushState(null, "", url);

            if (montrerDestination && !destination.hidden) {
                const titre = destination.querySelector("h2");
                titre.tabIndex = -1;
                titre.focus();
            } else if (lienActif) {
                [...contenu.querySelectorAll("[data-selection-terrain]")]
                    .find((lien) => lien.href === lienActif)?.focus({ preventScroll: true });
            }
        } catch {
            if (signal.aborted) return;
            if (!ajouterHistorique) {
                location.reload();
                return;
            }
            afficherMessage("Impossible d’actualiser le mode terrain. Réessaie.");
            return;
        } finally {
            if (!signal.aborted) contenu.removeAttribute("aria-busy");
        }

        const indicateurDistance = trajet.querySelector("[data-distance-en-cours]");
        if (!indicateurDistance) return;
        requeteTrajet = new AbortController();
        const signalTrajet = requeteTrajet.signal;
        try {
            const panneau = await chargerFragment(url, "trajet", signalTrajet);
            if (!signalTrajet.aborted) trajet.replaceChildren(panneau);
        } catch {
            if (!signalTrajet.aborted) indicateurDistance.textContent = "Distance routière indisponible pour cette destination.";
        }
    }

    const boutonPosition = formulaire.querySelector("[data-position-terrain]");
    boutonPosition.hidden = false;
    boutonPosition.addEventListener("click", async () => {
        if (!window.isSecureContext) {
            afficherMessage("Ouvre le site en HTTPS ou sur localhost pour utiliser la localisation.");
            return;
        }
        if (!navigator.geolocation) {
            afficherMessage("La localisation est indisponible dans ce navigateur.");
            return;
        }

        const selectionPrecedente = requeteSelection;
        boutonPosition.disabled = true;
        afficherMessage("Recherche de votre position…");
        try {
            const { coords: { latitude, longitude } } = await new Promise((resoudre, rejeter) => {
                navigator.geolocation.getCurrentPosition(resoudre, rejeter, { enableHighAccuracy: true, timeout: 10000 });
            });
            if (selectionPrecedente !== requeteSelection) return;

            const headers = { "Content-Type": "application/json" };
            const jeton = document.querySelector('meta[name="_csrf_token"], meta[name="csrf-token"]')?.content;
            if (jeton) headers["X-CSRFToken"] = jeton;
            const reponse = await fetch(boutonPosition.dataset.positionTerrain, {
                method: "POST", headers, body: JSON.stringify({ latitude, longitude }),
            });
            if (selectionPrecedente !== requeteSelection) return;
            if (!reponse.ok) throw new Error("Recherche par position indisponible");
            const { url, rayon } = await reponse.json();
            if (selectionPrecedente !== requeteSelection) return;
            if (!url) {
                afficherMessage(`Aucune adresse ni aucun arbre recensé à ${rayon} m ou moins de votre position.`);
                return;
            }
            afficherSelection(new URL(url, document.baseURI).href, {
                ajouterHistorique: true, montrerDestination: true, centrerCarte: true,
            });
        } catch (erreur) {
            if (selectionPrecedente !== requeteSelection) return;
            const erreurs = {
                1: "Autorise la localisation dans le navigateur, puis réessaie.",
                2: "L’appareil n’a pas pu déterminer votre position.",
                3: "Le navigateur a mis trop de temps à déterminer votre position. Réessaie.",
            };
            afficherMessage(erreurs[erreur.code] || "Impossible de chercher près de votre position. Réessaie.");
        } finally {
            boutonPosition.disabled = false;
        }
    });

    contenu.addEventListener("click", (evenement) => {
        const lien = evenement.target.closest("[data-selection-terrain]");
        if (!lien || evenement.defaultPrevented || evenement.button !== 0
            || evenement.metaKey || evenement.ctrlKey || evenement.shiftKey || evenement.altKey) return;
        evenement.preventDefault();
        afficherSelection(lien.href, { ajouterHistorique: true, montrerDestination: !conteneurCarte.contains(lien) });
    });
    window.addEventListener("popstate", () => afficherSelection(location.href));
}
