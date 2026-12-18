const libelleCour = (cour) => `${cour.nom} · ${cour.arrondissement}`;

function detailsCour(cour) {
    const titre = document.createElement("strong");
    titre.textContent = cour.nom;
    const adresse = document.createElement("div");
    adresse.textContent = `${cour.arrondissement} · ${cour.adresse}`;
    const details = document.createElement("div");
    details.append(titre, adresse);
    if (cour.indicatif) {
        const precision = document.createElement("small");
        precision.textContent = "Repère indicatif";
        details.append(precision);
    }
    return details;
}

export function annoterCoursLeaflet(carte, cours) {
    if (!cours.length) return;
    const L = window.L;
    const icone = L.divIcon({ className: "ia-cour-marqueur", html: "CS", iconSize: [26, 26],
                              iconAnchor: [13, 13], popupAnchor: [0, -12] });
    const marqueurs = cours.filter(({ position }) => position).map((cour) => {
        const titre = libelleCour(cour);
        const marqueur = L.marker(cour.position, { icon: icone, title: titre }).bindPopup(detailsCour(cour));
        marqueur.on("add", () => marqueur.getElement().setAttribute("aria-label", titre));
        return marqueur;
    });
    L.layerGroup(marqueurs).addTo(carte);
}

export function annoterCoursCanevas(section, cours) {
    if (!cours.length) return () => {};
    const calque = section.querySelector("[data-cours-canevas]");
    const details = document.createElement("div");
    details.className = "ia-cour-info";
    details.setAttribute("role", "status");
    details.hidden = true;
    const marqueurs = cours.filter(({ position }) => position).map((cour) => {
        const bouton = document.createElement("button");
        bouton.type = "button";
        bouton.className = "ia-cour-marqueur";
        bouton.textContent = "CS";
        bouton.hidden = true;
        bouton.title = libelleCour(cour);
        bouton.setAttribute("aria-label", bouton.title);
        bouton.addEventListener("click", () => {
            details.replaceChildren(detailsCour(cour));
            details.hidden = false;
        });
        calque.append(bouton);
        return { bouton, position: cour.position };
    });
    calque.append(details);
    section.querySelector("canvas").addEventListener("pointerdown", () => { details.hidden = true; });
    return (projeter) => {
        const largeur = calque.parentElement.clientWidth;
        const hauteur = calque.parentElement.clientHeight;
        for (const { bouton, position: [lat, lon] } of marqueurs) {
            const [x, y] = projeter(lon, lat);
            bouton.hidden = x < 13 || y < 13 || x > largeur - 13 || y > hauteur - 13;
            bouton.style.left = `${x}px`;
            bouton.style.top = `${y}px`;
        }
    };
}
