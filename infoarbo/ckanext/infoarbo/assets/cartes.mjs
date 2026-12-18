import { activerAgrandissementCarte, activerRotationCarte, creerCarteOpenStreetMap, normaliser, preparerFiltreArbres } from "./carte-osm.mjs";
import { annoterCoursCanevas } from "./cours-carte.mjs";
import { activerReperes, activerSuggestions } from "./recherche-terrain.mjs";

const nombre = new Intl.NumberFormat("fr-CA", { maximumFractionDigits: 1 });
const date = new Intl.DateTimeFormat("fr-CA", { dateStyle: "medium", timeZone: "America/Toronto" });
const texte = (valeur) => valeur === null ? "—" : nombre.format(valeur);
const valeurNumerique = (champ) => champ.value === "" ? null : Number(champ.value);
const OUEST = -74;
const NORD = 45.35;
const ECHELLE_LONGITUDE = Math.cos(45.5 * Math.PI / 180);

async function charger(url) {
    const reponse = await fetch(url);
    if (!reponse.ok) throw new Error(`HTTP ${reponse.status}`);
    return reponse.json();
}

function anneaux(geometrie) {
    if (geometrie.type === "Polygon") return geometrie.coordinates;
    if (geometrie.type === "MultiPolygon") return geometrie.coordinates.flat();
    if (geometrie.type === "GeometryCollection") return geometrie.geometries.flatMap(anneaux);
    return [];
}

function cadrage(points) {
    let ouest = Infinity, est = -Infinity, sud = Infinity, nord = -Infinity;
    for (const [longitude, latitude] of points) {
        ouest = Math.min(ouest, longitude);
        est = Math.max(est, longitude);
        sud = Math.min(sud, latitude);
        nord = Math.max(nord, latitude);
    }
    if (!Number.isFinite(ouest)) return [OUEST, NORD, -73.4, 45.7];
    return [ouest, sud, est, nord];
}

function vueCarte(section, limites, dessiner) {
    const canvas = section.querySelector("canvas");
    const panneau = canvas.closest(".ia-carte-panneau");
    activerAgrandissementCarte(panneau);
    const contexte = canvas.getContext("2d");
    let bornes = limites;
    let zoom = 1;
    let dx = 0, dy = 0;
    let angleCadrage = 0;
    const contacts = new Map();
    let prochaineImage;
    const lireAngle = activerRotationCarte(panneau, (angle, precedent) => {
        const ecart = (angle - precedent) * Math.PI / 180;
        const cos = Math.cos(ecart), sin = Math.sin(ecart);
        [dx, dy] = [dx * cos - dy * sin, dx * sin + dy * cos];
        rafraichir();
    });

    function rafraichir() {
        cancelAnimationFrame(prochaineImage);
        prochaineImage = requestAnimationFrame(() => {
            const { clientWidth: largeur, clientHeight: hauteur } = canvas;
            if (!largeur || !hauteur) return;
            const densite = Math.min(2, window.devicePixelRatio || 1);
            canvas.width = largeur * densite;
            canvas.height = hauteur * densite;
            contexte.scale(densite, densite);
            contexte.fillStyle = "#edf4f5";
            contexte.fillRect(0, 0, largeur, hauteur);
            const [ouest, sud, est, nord] = bornes;
            const largeurGeo = Math.max(est - ouest, 0.005) * ECHELLE_LONGITUDE;
            const hauteurGeo = Math.max(nord - sud, 0.005);
            const cosCadrage = Math.abs(Math.cos(angleCadrage)), sinCadrage = Math.abs(Math.sin(angleCadrage));
            const echelle = zoom * Math.min(
                (largeur - 32) / (largeurGeo * cosCadrage + hauteurGeo * sinCadrage),
                (hauteur - 46) / (largeurGeo * sinCadrage + hauteurGeo * cosCadrage),
            );
            const cx = (ouest + est) / 2, cy = (sud + nord) / 2;
            const angle = lireAngle() * Math.PI / 180;
            const cos = Math.cos(angle), sin = Math.sin(angle);
            dessiner(contexte, (lon, lat) => {
                const x = (lon - cx) * echelle * ECHELLE_LONGITUDE;
                const y = (cy - lat) * echelle;
                return [largeur / 2 + dx + x * cos - y * sin, hauteur / 2 + dy + x * sin + y * cos];
            });
        });
    }

    function ajuster(nouvellesBornes) {
        bornes = nouvellesBornes;
        angleCadrage = lireAngle() * Math.PI / 180;
        zoom = 1;
        dx = dy = 0;
        rafraichir();
    }

    function agrandir(facteur, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
        const nouveauZoom = Math.max(0.6, Math.min(120, zoom * facteur));
        const rapport = nouveauZoom / zoom;
        dx = dx * rapport + (x - canvas.clientWidth / 2) * (1 - rapport);
        dy = dy * rapport + (y - canvas.clientHeight / 2) * (1 - rapport);
        zoom = nouveauZoom;
        rafraichir();
    }

    function positionPointeur(event) {
        const cadre = canvas.getBoundingClientRect();
        return [event.clientX - cadre.left, event.clientY - cadre.top];
    }

    section.querySelectorAll("[data-zoom]").forEach((bouton) => {
        bouton.addEventListener("click", () => agrandir(Number(bouton.dataset.zoom)));
    });
    section.querySelector("[data-recentrer]").addEventListener("click", () => ajuster(limites));
    canvas.parentElement.addEventListener("wheel", (event) => {
        event.preventDefault();
        const unite = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.clientHeight : 1;
        agrandir(Math.exp(-event.deltaY * unite / 300), ...positionPointeur(event));
    }, { passive: false });
    canvas.addEventListener("pointerdown", (event) => {
        if (event.button !== 0 || contacts.size >= 2) return;
        contacts.set(event.pointerId, positionPointeur(event));
        canvas.focus({ preventScroll: true });
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => {
        const avant = contacts.get(event.pointerId);
        if (!avant) return;
        const [x, y] = positionPointeur(event);
        if (contacts.size === 2) {
            const [, [autreX, autreY]] = [...contacts].find(([id]) => id !== event.pointerId);
            const ecart = Math.hypot(avant[0] - autreX, avant[1] - autreY);
            dx += (x - avant[0]) / 2;
            dy += (y - avant[1]) / 2;
            agrandir(Math.hypot(x - autreX, y - autreY) / Math.max(1, ecart), (x + autreX) / 2, (y + autreY) / 2);
        } else {
            dx += x - avant[0];
            dy += y - avant[1];
            rafraichir();
        }
        contacts.set(event.pointerId, [x, y]);
    });
    canvas.addEventListener("lostpointercapture", (event) => contacts.delete(event.pointerId));
    canvas.addEventListener("keydown", (event) => {
        const pas = { ArrowLeft: [-45, 0], ArrowRight: [45, 0], ArrowUp: [0, -45], ArrowDown: [0, 45] }[event.key];
        if (!pas) return;
        event.preventDefault();
        dx += pas[0];
        dy += pas[1];
        rafraichir();
    });
    new ResizeObserver(rafraichir).observe(canvas);
    return { ajuster, rafraichir };
}

function peindreQuartier(contexte, projeter, feature, fond) {
    contexte.beginPath();
    for (const anneau of feature.anneaux) {
        if (!anneau.length) continue;
        contexte.moveTo(...projeter(...anneau[0]));
        for (const point of anneau.slice(1)) contexte.lineTo(...projeter(...point));
        contexte.closePath();
    }
    contexte.fillStyle = fond;
    contexte.fill("evenodd");
    contexte.strokeStyle = "#73888a";
    contexte.lineWidth = 0.65;
    contexte.stroke();
}

function option(select, identifiant, libelle) {
    select.add(new Option(libelle, identifiant));
}

function ajouterLigne(tableau, libelle, valeurs, action, arrondissement) {
    const ligne = tableau.insertRow();
    const premiere = document.createElement("th");
    premiere.scope = "row";
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.textContent = libelle;
    bouton.addEventListener("click", action);
    premiere.append(bouton);
    if (arrondissement) {
        const sousTitre = document.createElement("small");
        sousTitre.textContent = arrondissement;
        premiere.append(sousTitre);
    }
    ligne.append(premiere);
    for (const valeur of valeurs) ligne.insertCell().textContent = texte(valeur);
}

function completerCarteArbres(section, donnees, quartiers, cours) {
    const { points, arrondissements, rues, essences, capture } = donnees;
    const arrond = section.querySelector("[data-arrond]");
    const essence = section.querySelector("[data-essence]");
    const lieu = section.querySelector("[data-lieu]");
    const remarquable = section.querySelector("[data-remarquable]");
    const dhpMin = section.querySelector("[data-dhp-min]");
    const dhpMax = section.querySelector("[data-dhp-max]");
    const anneeMin = section.querySelector("[data-annee-min]");
    const anneeMax = section.querySelector("[data-annee-max]");
    const afficher = section.querySelector("[data-afficher-arbres]");
    const cadrer = section.querySelector("[data-recentrer-resultats]");
    const erreur = section.querySelector("[data-erreur-filtres]");
    const statut = section.querySelector(".ia-carte-statut");
    const tableau = section.querySelector("tbody");
    const dateCapture = capture ? `Capture du ${date.format(new Date(capture))} · ` : "";
    arrondissements.map((nom, i) => [nom, i]).sort((a, b) => a[0].localeCompare(b[0], "fr"))
        .forEach(([nom, i]) => option(arrond, i, nom));
    essences.map(([code, nom], i) => [code, nom, i]).filter(([code]) => code)
        .sort((a, b) => (a[1] || a[0]).localeCompare(b[1] || b[0], "fr"))
        .forEach(([code, nom, i]) => option(essence, i, nom ? `${nom} (${code})` : code));

    let retenus = [];
    let nombreRues = 0;
    const limites = cadrage(points);
    const filtrer = preparerFiltreArbres(donnees);
    section.querySelector(".ia-carte-interface").hidden = false;
    const vue = creerCarteOpenStreetMap(section, donnees, quartiers, limites, cours);
    activerReperes(section.querySelector("[data-repere-carte]"), ({ position, arbre }) => vue.centrer(position, arbre));
    const cle = (nom) => nom.toLowerCase().normalize("NFD").replace(/[^a-z0-9]/g, "");
    const prefere = cle(section.dataset.arrondissementPrefere || "");
    const indicePrefere = arrondissements.findIndex((nom) => cle(nom) === prefere);
    if (prefere && indicePrefere >= 0) arrond.value = String(indicePrefere);
    const seuils = [dhpMin, dhpMax, anneeMin, anneeMax];
    const parcs = donnees.parcs || [];
    const lieuxPreferes = new Set();
    if (indicePrefere >= 0) {
        for (const [, , a, r, , , , , , parc] of points) {
            if (a !== indicePrefere) continue;
            lieuxPreferes.add(rues[r]);
            lieuxPreferes.add(parcs[parc]);
        }
    }
    const lieux = [...new Set([...rues, ...parcs].filter(Boolean))]
        .sort((a, b) => lieuxPreferes.has(b) - lieuxPreferes.has(a) || a.localeCompare(b, "fr"))
        .map((nom) => ({ nom, cle: normaliser(nom) }));
    activerSuggestions(section.querySelector("[data-filtre-lieu]"), () => actualiser(true), (saisie) => {
        const cle = normaliser(saisie);
        return lieux.filter((lieu) => lieu.cle.includes(cle)).slice(0, 8)
            .map(({ nom }) => ({ valeur: nom, libelle: nom }));
    });

    function actualiserVisibilite() {
        vue.afficher(retenus, afficher.checked);
        const action = afficher.checked ? "arbres affichés" : "arbres correspondent aux filtres · couche masquée";
        statut.textContent = `${dateCapture}${nombre.format(retenus.length)} ${action}${nombreRues > 20 ? " · 20 premières rues au tableau" : ""}`;
    }

    function actualiser(recentrer) {
        const [minimum, maximum, anneeDebut, anneeFin] = seuils.map(valeurNumerique);
        const inverse = (minimum !== null && maximum !== null && minimum > maximum) ||
            (anneeDebut !== null && anneeFin !== null && anneeDebut > anneeFin);
        erreur.hidden = !(inverse || seuils.some((champ) => !champ.validity.valid));
        if (!erreur.hidden) {
            erreur.textContent = "Vérifie les bornes de DHP et les années de plantation. Le minimum doit être inférieur ou égal au maximum.";
            return;
        }
        retenus = filtrer({ arrondissement: valeurNumerique(arrond), essence: valeurNumerique(essence),
            lieu: lieu.value, dhpMin: minimum, dhpMax: maximum, anneeMin: anneeDebut, anneeMax: anneeFin,
            remarquable: remarquable.value });
        cadrer.disabled = retenus.length === 0;
        const parRue = new Map();
        for (const point of retenus) {
            const [, , a, r] = point;
            if (!rues[r]) continue;
            const identifiant = `${a}/${r}`;
            if (!parRue.has(identifiant)) parRue.set(identifiant, []);
            parRue.get(identifiant).push(point);
        }
        const lignes = [...parRue.values()].sort((a, b) => b.length - a.length || rues[a[0][3]].localeCompare(rues[b[0][3]], "fr"));
        tableau.replaceChildren();
        for (const groupe of lignes.slice(0, 20)) {
            const [, , a, r] = groupe[0];
            ajouterLigne(tableau, rues[r], [groupe.length], () => vue.ajuster(cadrage(groupe)), arrondissements[a]);
        }
        nombreRues = lignes.length;
        actualiserVisibilite();
        if (recentrer && retenus.length) vue.ajuster(cadrage(retenus));
    }

    arrond.addEventListener("change", () => actualiser(true));
    [lieu, essence, remarquable, ...seuils].forEach((champ) => champ.addEventListener("input", () => actualiser(false)));
    afficher.addEventListener("change", actualiserVisibilite);
    section.querySelector("[data-effacer-filtres]").addEventListener("click", () => {
        [arrond, essence, lieu, remarquable, ...seuils].forEach((champ) => { champ.value = ""; });
        afficher.checked = true;
        actualiser(true);
    });
    cadrer.addEventListener("click", () => vue.ajuster(cadrage(retenus)));
    actualiser(arrond.value !== "");
}

function completerCarteCanopee(section, quartiers, cours) {
    const canopee = section.querySelector("[data-canopee]");
    const densite = section.querySelector("[data-densite]");
    const statut = section.querySelector(".ia-carte-statut");
    const tableau = section.querySelector("tbody");
    const capture = quartiers[0]?.properties.capture_utc;
    const limite = cadrage(quartiers.flatMap((q) => q.anneaux.flat()));
    let retenus = new Set();
    const comparables = quartiers.filter(({ properties: p }) => p.canopee_pct !== null && p.grands_arbres_km2 !== null);
    const annoterCours = annoterCoursCanevas(section, cours);
    const vue = vueCarte(section, limite, (contexte, projeter) => {
        for (const quartier of quartiers) {
            const { canopee_pct, grands_arbres_km2 } = quartier.properties;
            const couleur = retenus.has(quartier) ? "#a71930" :
                canopee_pct === null || grands_arbres_km2 === null ? "#e0dfe2" : "#a8cebf";
            peindreQuartier(contexte, projeter, quartier, couleur);
        }
        annoterCours(projeter);
    });

    function actualiser() {
        if (!canopee.validity.valid || !densite.validity.valid) return;
        retenus = new Set(comparables.filter(({ properties: p }) =>
            p.canopee_pct <= canopee.valueAsNumber && p.grands_arbres_km2 <= densite.valueAsNumber));
        const dateCapture = capture ? `Arbres recensés le ${date.format(new Date(capture))} · ` : "";
        statut.textContent = `${dateCapture}${nombre.format(retenus.size)} quartiers sous les deux seuils sur ${nombre.format(comparables.length)} quartiers comparables`;
        const lignes = [...retenus].sort((a, b) => a.properties.canopee_pct - b.properties.canopee_pct);
        tableau.replaceChildren();
        for (const quartier of lignes) {
            const p = quartier.properties;
            ajouterLigne(tableau, p.quartier, [p.canopee_pct, p.grands_arbres_km2], () => vue.ajuster(cadrage(quartier.anneaux.flat())));
        }
        vue.rafraichir();
    }

    [canopee, densite].forEach((champ) => champ.addEventListener("input", actualiser));
    section.querySelector(".ia-carte-interface").hidden = false;
    actualiser();
}

async function ouvrirCartes() {
    const arbres = document.querySelector("[data-carte-arbres]");
    const canopee = document.querySelector("[data-carte-canopee]");
    const cours = JSON.parse(document.querySelector("[data-cours-service]").dataset.coursService);
    const fond = canopee ? charger(canopee.dataset.carteCanopee).then((donnees) =>
        donnees.features.map((feature) => ({ ...feature, anneaux: anneaux(feature.geometry) }))) : Promise.resolve([]);
    const signaler = (section) => { section.querySelector(".ia-carte-statut").textContent = "Cette carte est indisponible."; };
    if (arbres) {
        Promise.all([charger(arbres.dataset.carteArbres), fond.catch(() => [])])
            .then(([donnees, quartiers]) => completerCarteArbres(arbres, donnees, quartiers, cours))
            .catch(() => signaler(arbres));
    }
    if (canopee) fond.then((quartiers) => completerCarteCanopee(canopee, quartiers, cours)).catch(() => signaler(canopee));
}

ouvrirCartes();
