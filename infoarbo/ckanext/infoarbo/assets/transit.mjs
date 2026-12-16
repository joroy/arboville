import { preparerCarteTerrain } from "./carte-terrain.mjs";
import { activerReperes, envoyerPosition } from "./recherche-terrain.mjs";

const SERVICE_CAMIONNAGE = "https://ws.mapserver.transports.gouv.qc.ca/swtq";
const CENTRE_INITIAL = [45.51, -73.62];

function ajouterReseauCamionnage(carte, section) {
    const afficher = section.querySelector("[data-afficher-reseau]");
    const legende = section.querySelector("[data-legende-reseau]");
    const indication = section.querySelector("[data-statut-reseau]");
    const panneau = carte.createPane("reseau-camionnage");
    panneau.style.zIndex = 300;
    panneau.style.pointerEvents = "none";
    const reseau = window.L.tileLayer.wms(SERVICE_CAMIONNAGE, {
        layers: "aq_camion", version: "1.3.0", format: "image/png", transparent: true,
        pane: "reseau-camionnage", maxZoom: carte.getMaxZoom(), noWrap: true, updateWhenIdle: true,
        attribution: '<a href="https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage">Réseau de camionnage · MTMD</a>',
    });
    reseau.on("loading", () => { indication.hidden = true; });
    reseau.on("tileerror", () => { indication.hidden = !afficher.checked; });

    function actualiser() {
        legende.hidden = !afficher.checked;
        indication.hidden = true;
        if (afficher.checked) reseau.addTo(carte);
        else reseau.remove();
    }

    afficher.addEventListener("change", actualiser);
    actualiser();
}

const section = document.querySelector("[data-transit]");
if (section && window.L) {
    const conteneur = section.querySelector("[data-transit-carte]");
    const lienTerrain = document.querySelector("[data-mode-terrain]");
    const statut = section.querySelector("[data-camionnage]");
    const suggestion = section.querySelector("[data-adresse-indicative]");
    const dessiner = preparerCarteTerrain(conteneur, section.querySelector("[data-statut-tuiles]"), CENTRE_INITIAL);
    const carte = dessiner([]);
    ajouterReseauCamionnage(carte, section);
    const styleZone = { stroke: false, fillColor: "#a6192e", fillOpacity: 0.10 };
    carte.createPane("zones-camionnage").style.zIndex = 250;
    const zones = window.L.geoJSON(null, { pane: "zones-camionnage", interactive: false, style: styleZone });
    const afficherZones = section.querySelector("[data-afficher-zones]");
    function actualiserVisibiliteZones() {
        if (afficherZones.checked) zones.addTo(carte);
        else zones.remove();
    }
    afficherZones.addEventListener("change", actualiserVisibiliteZones);
    actualiserVisibiliteZones();
    const adresseIndicative = window.L.circleMarker([0, 0], {
        radius: 7, color: "#fff", weight: 2, fillColor: "#805500", fillOpacity: 1,
    });
    let selection;
    let positionAffichee = false;
    let zone;
    let requete;
    const consigneInitiale = statut.textContent;

    fetch(section.dataset.zones).then((reponse) => {
        if (!reponse.ok) throw new Error("Zones indisponibles");
        return reponse.json();
    }).then((geojson) => {
        zones.addData(geojson);
        actualiserZone(zone);
    }).catch(() => {
        if (!selection) statut.textContent = "Couche des zones de camionnage indisponible.";
    });

    function actualiserZone(courante) {
        zones.eachLayer((calque) => calque.setStyle({
            ...styleZone,
            fillOpacity: calque.feature.id === courante ? 0.23 : styleZone.fillOpacity,
        }));
    }

    function reinitialiser(recentrer) {
        requete?.abort();
        selection = zone = undefined;
        positionAffichee = false;
        actualiserZone(zone);
        adresseIndicative.remove();
        suggestion.hidden = true;
        statut.textContent = consigneInitiale;
        dessiner([], true);
        if (recentrer) carte.setView(CENTRE_INITIAL, 12, { animate: false });
    }

    async function afficher(repere, gps) {
        const premierPoint = !positionAffichee;
        requete?.abort();
        const controleur = new AbortController();
        requete = controleur;
        positionAffichee = true;
        const [latitude, longitude] = repere.position;
        carte.setView(repere.position, premierPoint || !gps ? 19 : carte.getZoom(), { animate: false });
        try {
            const resultat = await envoyerPosition(section.dataset.position, {
                latitude, longitude, zone,
            }, controleur.signal);
            if (controleur.signal.aborted) return;
            dessiner([repere, ...resultat.arbres], true);
            selection = resultat.camionnage;
            const texte = {
                interdit: "Zone interdite au transit des camions · livraison locale exceptée",
                hors_zone: "Hors des zones d’interdiction cartographiées",
                indisponible: "Données des zones de camionnage indisponibles",
            };
            const message = `${gps ? "Votre position" : "Destination"} · ${texte[selection.statut]}`;
            if (statut.textContent !== message) statut.textContent = message;
            if (zone !== selection.zone) {
                zone = selection.zone;
                actualiserZone(zone);
                suggestion.hidden = !selection.adresse;
                suggestion.textContent = selection.adresse ? `Adresse indicative dans la zone · ${selection.adresse.libelle}` : "";
                adresseIndicative.remove();
                if (selection.adresse) {
                    const texte = document.createElement("span");
                    texte.textContent = `Adresse indicative · ${selection.adresse.libelle}`;
                    adresseIndicative.setLatLng(selection.adresse.position).bindPopup(texte).addTo(carte);
                }
            }
        } catch {
            if (controleur.signal.aborted) return;
            dessiner([repere], true);
            statut.textContent = "Arbres et zones de camionnage indisponibles pour ce point.";
            zone = undefined;
            actualiserZone(zone);
            suggestion.hidden = true;
            adresseIndicative.remove();
        }
    }

    function actualiserLien(selection) {
        const parametres = new URLSearchParams(location.search);
        const destination = new URL(lienTerrain.href);
        for (const cle of ["q", "selection", "adresse"]) {
            const valeur = parametres.get(cle);
            if (valeur) destination.searchParams.set(cle, valeur);
            else destination.searchParams.delete(cle);
        }
        if (selection) destination.searchParams.set("selection", selection);
        lienTerrain.href = destination;
    }

    activerReperes(section.querySelector("[data-repere-carte]"), afficher, { reinitialiser, actualiserLien });
}
