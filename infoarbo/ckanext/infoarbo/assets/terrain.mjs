import { preparerCarteTerrain } from "./carte-terrain.mjs";
import { activerSuggestions, envoyerPosition } from "./recherche-terrain.mjs";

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
    const actualiserCarte = preparerCarteTerrain(conteneurCarte, contenu.querySelector("[data-statut-tuiles]"));
    actualiserCarte(JSON.parse(conteneurCarte.dataset.pointsTerrain));

    const destination = contenu.querySelector("#destination");
    const lienTransit = document.querySelector("[data-mode-transit]");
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
            lienTransit.href = resultats.querySelector("[data-terrain-contenu]").dataset.lienTransit;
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

            const { url, rayon } = await envoyerPosition(boutonPosition.dataset.positionTerrain, { latitude, longitude });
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
