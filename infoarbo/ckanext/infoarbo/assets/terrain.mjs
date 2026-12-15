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

const conteneurCarte = document.querySelector("[data-points-terrain]");
if (conteneurCarte && window.L) {
    const L = window.L;
    const points = JSON.parse(conteneurCarte.dataset.pointsTerrain);
    const carte = L.map(conteneurCarte, { maxZoom: 19, scrollWheelZoom: false, zoomControl: false });
    if (points.length === 1 || points.some(({ voisin }) => voisin)) {
        carte.setView(points[0].position, carte.getMaxZoom());
    } else {
        carte.fitBounds(points.map(({ position }) => position), { padding: [24, 24] });
    }
    L.control.zoom({ zoomInTitle: "Zoom avant", zoomOutTitle: "Zoom arrière" }).addTo(carte);
    ajouterFondOpenStreetMap(carte, document.querySelector("[data-statut-tuiles]"));

    let marqueurSelectionne;
    for (const { position, libelle, voisin, selectionne } of points) {
        const texte = document.createElement("span");
        texte.textContent = libelle;
        const style = selectionne ? { radius: 9, fillColor: "#005eb8" }
            : { radius: voisin ? 6 : 8, fillColor: voisin ? "#146051" : "#a6192e" };
        const marqueur = L.circleMarker(position, { ...style, color: "#fff", weight: 2, fillOpacity: 1 })
            .bindPopup(texte).addTo(carte);
        if (selectionne) marqueurSelectionne = marqueur;
    }
    if (marqueurSelectionne) {
        marqueurSelectionne.bringToFront();
        carte.panInside(marqueurSelectionne.getLatLng(), { padding: [12, 12], animate: false });
    }
}
