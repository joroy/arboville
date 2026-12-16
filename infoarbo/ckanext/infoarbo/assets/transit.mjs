import { preparerCarteTerrain } from "./carte-terrain.mjs";
import { activerReperes, envoyerPosition } from "./recherche-terrain.mjs";

const section = document.querySelector("[data-transit]");
if (section && window.L) {
    const conteneur = section.querySelector("[data-transit-carte]");
    const arrondissement = section.querySelector("[data-transit-arrondissement]");
    const statut = section.querySelector("[data-camionnage]");
    const suggestion = section.querySelector("[data-adresse-indicative]");
    const dessiner = preparerCarteTerrain(conteneur, section.querySelector("[data-statut-tuiles]"), [45.51, -73.62]);
    const carte = dessiner([]);
    const couleur = "#a6192e";
    const styleZone = { color: couleur, weight: 1, fillOpacity: 0.17 };
    const zones = window.L.geoJSON(null, { interactive: false, style: styleZone }).addTo(carte);
    const adresseIndicative = window.L.circleMarker([0, 0], {
        radius: 7, color: "#fff", weight: 2, fillColor: "#805500", fillOpacity: 1,
    });
    let selection;
    let position;
    let zone;
    let requete;

    fetch(section.dataset.zones).then((reponse) => {
        if (!reponse.ok) throw new Error("Zones indisponibles");
        return reponse.json();
    }).then((geojson) => {
        zones.addData(geojson).bringToBack();
        actualiserZone(zone);
    }).catch(() => {
        if (!selection) statut.textContent = "Couche des zones de camionnage indisponible.";
    });

    function actualiserZone(courante) {
        zones.eachLayer((calque) => calque.setStyle({
            ...styleZone,
            fillOpacity: calque.feature.id === courante ? 0.32 : styleZone.fillOpacity,
        }));
    }

    async function afficher(repere, gps) {
        const premierPoint = !position;
        requete?.abort();
        const controleur = new AbortController();
        requete = controleur;
        position = { repere, gps };
        const [latitude, longitude] = repere.position;
        carte.setView(repere.position, premierPoint || !gps ? 19 : carte.getZoom(), { animate: false });
        try {
            const resultat = await envoyerPosition(section.dataset.position, {
                latitude, longitude, arrondissement: arrondissement.value, zone,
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

    activerReperes(section.querySelector("[data-repere-carte]"), afficher);
    arrondissement.addEventListener("change", () => {
        if (position) afficher(position.repere, position.gps);
    });
}
