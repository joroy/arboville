import { envoyerPosition, suivrePosition } from "./recherche-terrain.mjs";

const SERVICE_CAMIONNAGE = "https://ws.mapserver.transports.gouv.qc.ca/swtq";

export function preparerCamionnage(panneau, dessinerGps, dessinerDestination) {
    const L = window.L;
    const statut = panneau.querySelector("[data-camionnage]");
    const indicationReseau = panneau.querySelector("[data-statut-reseau]");
    const indicationGps = panneau.querySelector("[data-statut-gps]");
    const suggestion = panneau.querySelector("[data-adresse-indicative]");
    const boutonGps = panneau.querySelector("[data-suivre-transit]");
    const repere = L.circleMarker([0, 0], { radius: 7, color: "#fff", weight: 2, fillColor: "#805500", fillOpacity: 1 });
    let carte;
    let reseau;
    let destination;
    let zone;
    let requete;
    let surveillance;
    let premierPoint;
    let positionGps;
    let arbresGps = [];
    let reprendreGps = false;

    function actualiserReseau(nouvelleCarte) {
        if (carte === nouvelleCarte) return;
        reseau?.remove();
        indicationReseau.hidden = true;
        carte = nouvelleCarte;
        if (!carte) return;
        const calque = carte.getPane("reseau-camionnage") || carte.createPane("reseau-camionnage", carte.getPane("tilePane"));
        calque.style.zIndex = 300;
        calque.style.pointerEvents = "none";
        reseau = L.tileLayer.wms(SERVICE_CAMIONNAGE, {
            layers: "aq_camion", version: "1.3.0", format: "image/png", transparent: true,
            pane: "reseau-camionnage", maxZoom: carte.getMaxZoom(), noWrap: true, updateWhenIdle: true,
            attribution: '<a href="https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage">Réseau de camionnage · MTMD</a>',
        });
        reseau.on("loading", () => { indicationReseau.hidden = true; });
        reseau.on("tileerror", () => { indicationReseau.hidden = false; });
        reseau.addTo(carte);
    }

    function effacerZone() {
        requete?.abort();
        zone = undefined;
        repere.remove();
        suggestion.hidden = true;
    }

    function messageGps(message) {
        indicationGps.textContent = message;
        indicationGps.hidden = !message;
    }

    function arreterGps() {
        surveillance?.();
        surveillance = null;
        boutonGps.setAttribute("aria-pressed", "false");
        boutonGps.textContent = "Suivre ma position";
        messageGps("");
    }

    async function charger(position, gps = false) {
        requete?.abort();
        const controleur = new AbortController();
        requete = controleur;
        const [latitude, longitude] = position;
        if (gps) {
            positionGps = position;
            dessinerGps(position, arbresGps, premierPoint);
        }
        premierPoint = false;
        try {
            const resultat = await envoyerPosition(panneau.dataset.position, { latitude, longitude, zone, gps }, controleur.signal);
            if (controleur.signal.aborted) return;
            if (gps) {
                arbresGps = resultat.arbres;
                dessinerGps(position, arbresGps);
            }
            const indication = resultat.camionnage;
            const texte = {
                interdit: "Zone interdite au transit des camions · livraison locale exceptée",
                hors_zone: "Hors des zones d’interdiction cartographiées",
                indisponible: "Données des zones de camionnage indisponibles",
            };
            const message = `${gps ? "Votre position" : "Destination"} · ${texte[indication.statut]}`;
            if (statut.textContent !== message) statut.textContent = message;
            if (zone !== indication.zone) {
                zone = indication.zone;
                suggestion.hidden = !indication.adresse;
                repere.remove();
                if (indication.adresse) {
                    suggestion.textContent = `Adresse indicative dans la zone · ${indication.adresse.libelle}`;
                    const texte = document.createElement("span");
                    texte.textContent = suggestion.textContent;
                    repere.setLatLng(indication.adresse.position).bindPopup(texte).addTo(carte);
                }
            }
        } catch {
            if (controleur.signal.aborted) return;
            effacerZone();
            statut.textContent = "Renseignements sur le camionnage indisponibles pour ce point.";
        }
    }

    function demarrerGps(recentrer = true) {
        premierPoint = recentrer;
        messageGps("Recherche de ta position…");
        surveillance = suivrePosition(Number(panneau.dataset.periode), (position) => {
            messageGps("Suivi GPS actif");
            charger(position, true);
        }, (message, definitif) => {
            if (definitif) arreterGps();
            messageGps(message);
        });
        if (surveillance) {
            boutonGps.setAttribute("aria-pressed", "true");
            boutonGps.textContent = "Arrêter le suivi GPS";
        }
    }

    function configurer(nouvelleCarte, point, suivre = false) {
        arreterGps();
        effacerZone();
        positionGps = null;
        arbresGps = [];
        destination = point;
        panneau.hidden = !nouvelleCarte;
        actualiserReseau(nouvelleCarte);
        if (!carte) return;
        statut.textContent = "Choisis une destination ou active le suivi de ta position.";
        if (destination) charger(destination);
        if (suivre) demarrerGps();
    }

    boutonGps.addEventListener("click", () => {
        if (surveillance) {
            configurer(dessinerDestination(), destination);
        } else {
            demarrerGps();
        }
    });
    window.addEventListener("pagehide", () => {
        reprendreGps = Boolean(surveillance);
        arreterGps();
        requete?.abort();
    });
    window.addEventListener("pageshow", (evenement) => {
        if (!evenement.persisted || !reprendreGps || !carte) return;
        reprendreGps = false;
        demarrerGps(false);
        if (surveillance && positionGps) charger(positionGps, true);
    });
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && surveillance && positionGps) charger(positionGps, true);
    });

    return configurer;
}
