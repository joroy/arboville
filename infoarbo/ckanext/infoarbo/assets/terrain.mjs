import { preparerCarteTerrain } from "./carte-terrain.mjs";
import { activerSuggestions } from "./recherche-terrain.mjs";
import { preparerCamionnage } from "./camionnage.mjs";

const formulaire = document.querySelector(".ia-terrain-recherche[data-suggestions]");
const champ = formulaire.querySelector("#terrain-recherche");
const fermerSuggestions = activerSuggestions(formulaire);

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
    const cours = JSON.parse(formulaire.closest("[data-cours-service]").dataset.coursService);
    const actualiserCarte = preparerCarteTerrain(conteneurCarte, contenu.querySelector("[data-statut-tuiles]"), cours);
    const destination = contenu.querySelector("#destination");
    const boutonTransit = document.querySelector("[data-mode-transit]");
    const etatTransit = boutonTransit.querySelector("[data-etat-transit]");
    const trajet = contenu.querySelector('[data-terrain-zone="trajet"]');
    const message = document.querySelector("[data-terrain-message]");
    const zones = contenu.querySelectorAll("[data-terrain-zone]");
    const parametres = new URLSearchParams(location.search);
    let rechercheAffichee = parametres.get("q") || "";
    let transitActif = parametres.get("camionnage") === "1";
    let destinationVisible = !destination.hidden;
    let points = JSON.parse(conteneurCarte.dataset.pointsTerrain);
    let position = JSON.parse(contenu.dataset.positionDestination);
    let carte;
    let requeteSelection;
    let requeteTrajet;

    function dessinerDestination() {
        carte = actualiserCarte(points, false, transitActif);
        return carte;
    }

    const configurerCamionnage = preparerCamionnage(contenu.querySelector("[data-camionnage-panneau]"),
        (positionGps, arbres, premierPoint) => {
            actualiserCarte([{ position: positionGps, libelle: "Votre position" }, ...arbres], true, true);
            if (premierPoint !== undefined) {
                carte.setView(positionGps, premierPoint ? 19 : carte.getZoom(), { animate: false });
            }
        }, dessinerDestination);

    function actualiserVue(suivre = false) {
        destination.hidden = !destinationVisible && !transitActif;
        destination.querySelector('[data-terrain-zone="destination"]').hidden = !destinationVisible;
        boutonTransit.setAttribute("aria-pressed", String(transitActif));
        etatTransit.hidden = !transitActif;
        dessinerDestination();
        configurerCamionnage(transitActif ? carte : null, position, suivre);
    }

    function urlDuMode(href) {
        const url = new URL(href, document.baseURI);
        if (transitActif !== (url.searchParams.get("camionnage") === "1")) {
            if (transitActif) url.searchParams.set("camionnage", "1");
            else url.searchParams.delete("camionnage");
        }
        return url.href;
    }

    boutonTransit.hidden = false;
    boutonTransit.addEventListener("click", () => {
        requeteSelection?.abort();
        contenu.removeAttribute("aria-busy");
        transitActif = !transitActif;
        history.replaceState(history.state, "", urlDuMode(location.href));
        actualiserVue(transitActif);
    });
    actualiserVue(transitActif && !position);

    function afficherMessage(texte) {
        message.textContent = texte;
        message.hidden = false;
    }

    async function afficherSelection(url, { ajouterHistorique = false, montrerDestination = false } = {}) {
        requeteSelection?.abort();
        const controleur = new AbortController();
        requeteSelection = controleur;
        const { signal } = controleur;
        message.hidden = true;
        contenu.setAttribute("aria-busy", "true");

        try {
            const resultats = await chargerFragment(url, "resultats", signal);
            if (signal.aborted) return;
            points = JSON.parse(resultats.querySelector("[data-points-terrain]").dataset.pointsTerrain);
            position = JSON.parse(resultats.querySelector("[data-terrain-contenu]").dataset.positionDestination);
            const lienActif = document.activeElement?.closest("[data-selection-terrain]")?.href;
            requeteTrajet?.abort();
            for (const zone of zones) {
                const nouvelle = resultats.querySelector(`[data-terrain-zone="${zone.dataset.terrainZone}"]`);
                zone.replaceChildren(...nouvelle.childNodes);
            }
            destinationVisible = !resultats.querySelector("#destination").hidden;
            const parametres = new URL(url).searchParams;
            transitActif = parametres.get("camionnage") === "1";
            actualiserVue();
            const recherche = parametres.get("q") || "";
            if (recherche !== rechercheAffichee) {
                champ.value = recherche;
                fermerSuggestions();
                rechercheAffichee = recherche;
            }
            if (ajouterHistorique && url !== location.href) history.pushState(null, "", url);

            if (montrerDestination && destinationVisible) {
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

    formulaire.addEventListener("submit", (evenement) => {
        if (!transitActif) return;
        evenement.preventDefault();
        const url = new URL(formulaire.action);
        url.searchParams.set("q", champ.value.trim());
        afficherSelection(urlDuMode(url), { ajouterHistorique: true, montrerDestination: true });
    });
    contenu.addEventListener("click", (evenement) => {
        const lien = evenement.target.closest("[data-selection-terrain]");
        if (!lien || evenement.defaultPrevented || evenement.button !== 0
            || evenement.metaKey || evenement.ctrlKey || evenement.shiftKey || evenement.altKey) return;
        evenement.preventDefault();
        afficherSelection(urlDuMode(lien.href), { ajouterHistorique: true, montrerDestination: !conteneurCarte.contains(lien) });
    });
    window.addEventListener("popstate", () => afficherSelection(location.href));
}
