import { calculerProfil } from "./joyplot-modele.mjs";

const entier = new Intl.NumberFormat("fr-CA");
const decimal = new Intl.NumberFormat("fr-CA", { maximumFractionDigits: 2 });
const palette = ["#097D6C", "#58B684", "#B38ACB", "#763E91"];
const positionCouleur = [0, 0.25, 0.45, 1];
const valeur = (nombre) => nombre === null ? "—" : decimal.format(nombre);
const pourcentage = (nombre) => nombre === null ? "—" : `${valeur(nombre)} %`;

function dessiner(canvas, largeur, profils, grille, deciles) {
    const margeGauche = 255;
    const droite = largeur - 145;
    const sommet = 68;
    const interligne = 43;
    const bas = sommet + (profils.length - 1) * interligne;
    const hauteur = bas + 66;
    const pixel = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = largeur * pixel;
    canvas.height = hauteur * pixel;
    canvas.style.width = `${largeur}px`;
    canvas.style.height = `${hauteur}px`;
    const ctx = canvas.getContext("2d");
    ctx.scale(pixel, pixel);
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, largeur, hauteur);

    const minimum = grille[0];
    const maximum = grille.at(-1);
    const etendue = maximum - minimum;
    const position = (dhp) => (dhp - minimum) / etendue;
    const x = (dhp) => margeGauche + (droite - margeGauche) * position(dhp);
    const base = (index) => sommet + index * interligne;
    const pic = Math.max(...profils.map((profil) => Math.max(...profil.densite))) || 1;
    const pas = etendue <= 20 ? 5 : 10 * Math.ceil(etendue / 160);
    const graduations = [minimum];
    const margeGraduation = etendue * 0.04;
    for (let dhp = Math.ceil(minimum / pas) * pas; dhp < maximum; dhp += pas) {
        if (dhp - minimum > margeGraduation && maximum - dhp > margeGraduation) graduations.push(dhp);
    }
    graduations.push(maximum);
    const couleur = ctx.createLinearGradient(margeGauche, 0, droite, 0);
    palette.forEach((teinte, index) => couleur.addColorStop(positionCouleur[index], teinte));

    ctx.fillStyle = "#f8f9fa";
    ctx.fillRect(margeGauche, 10, droite - margeGauche, bas + 13);
    ctx.font = "12px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.strokeStyle = "#d6dadd";
    ctx.fillStyle = "#242225";
    for (const dhp of graduations) {
        ctx.beginPath();
        ctx.moveTo(x(dhp), 10);
        ctx.lineTo(x(dhp), bas + 14);
        ctx.stroke();
        ctx.fillText(decimal.format(dhp), x(dhp), bas + 30);
    }

    for (const [i, profil] of profils.entries()) {
        const y = base(i);
        ctx.strokeStyle = "#d6dadd";
        ctx.beginPath();
        ctx.moveTo(margeGauche, y);
        ctx.lineTo(droite, y);
        ctx.stroke();

        if (!profil.retenues) continue;
        ctx.beginPath();
        ctx.moveTo(margeGauche, y);
        grille.forEach((dhp, j) => ctx.lineTo(x(dhp), y - 58 * profil.densite[j] / pic));
        ctx.lineTo(droite, y);
        ctx.closePath();
        ctx.fillStyle = couleur;
        ctx.fill();
        ctx.strokeStyle = "#40464a";
        ctx.stroke();
    }

    ctx.font = "600 12px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillStyle = "#242225";
    ctx.fillText("DHP", droite + 45, 27);
    ctx.fillText("≥ 60 cm", droite + 45, 44);
    ctx.fillText("Canopée", droite + 107, 27);
    ctx.fillText("2019", droite + 107, 44);
    ctx.fillText("Diamètre à hauteur de poitrine (cm)", (margeGauche + droite) / 2, hauteur - 14);

    for (const [i, profil] of profils.entries()) {
        const y = base(i);
        ctx.fillStyle = "#242225";
        ctx.textAlign = "right";
        ctx.font = "600 12px system-ui, sans-serif";
        ctx.fillText(profil.nom, margeGauche - 10, y - 6, margeGauche - 20);
        ctx.font = "11px system-ui, sans-serif";
        ctx.fillText(`${entier.format(profil.retenues)} retenus · ${entier.format(profil.ecartees)} écartés`,
            margeGauche - 10, y + 10);
        ctx.textAlign = "center";
        ctx.fillText(pourcentage(profil.grandsDhp), droite + 45, y + 3);
        ctx.fillText(pourcentage(profil.canopee), droite + 107, y + 3);

        profil.deciles.forEach((dhp, j) => {
            if (dhp === null || (deciles !== "tous" && deciles !== String(j + 1))) return;
            ctx.beginPath();
            ctx.moveTo(x(dhp), y - (j === 4 ? 5 : 2));
            ctx.lineTo(x(dhp), y + 7);
            ctx.lineWidth = j === 4 ? 2.5 : 1.25;
            ctx.strokeStyle = "#242225";
            ctx.stroke();
        });
        ctx.lineWidth = 1;
        if (profil.moyenne === null) continue;
        const indice = position(profil.moyenne) * (grille.length - 1);
        const proche = Math.floor(indice);
        const densite = profil.densite[proche] + (indice - proche) *
            ((profil.densite[proche + 1] ?? profil.densite[proche]) - profil.densite[proche]);
        const milieuX = x(profil.moyenne);
        const milieuY = y - 58 * densite / pic;
        ctx.beginPath();
        ctx.moveTo(milieuX, milieuY - 5);
        ctx.lineTo(milieuX + 5, milieuY);
        ctx.lineTo(milieuX, milieuY + 5);
        ctx.lineTo(milieuX - 5, milieuY);
        ctx.closePath();
        ctx.fillStyle = "#fff";
        ctx.fill();
        ctx.strokeStyle = "#242225";
        ctx.stroke();
    }
}

function afficherIndicateurs(tableau, profils) {
    const lignes = profils.map((profil) => {
        const ligne = document.createElement("tr");
        const nom = document.createElement("th");
        nom.scope = "row";
        nom.textContent = profil.nom;
        ligne.append(nom);
        for (const texte of [
            entier.format(profil.retenues), valeur(profil.moyenne), valeur(profil.grandsDhp),
            valeur(profil.canopee), ...profil.deciles.map(valeur),
        ]) {
            ligne.insertCell().textContent = texte;
        }
        return ligne;
    });
    tableau.replaceChildren(...lignes);
}

async function ouvrirJoyplot(section) {
    const statut = section.querySelector(".ia-joyplot-statut");
    const interfaceJoyplot = section.querySelector(".ia-joyplot-interface");
    const reference = section.querySelector(".ia-joyplot-reference");
    statut.hidden = false;
    statut.textContent = "Chargement de la distribution du DHP…";

    try {
        const reponse = await fetch(section.dataset.joyplot);
        if (!reponse.ok) throw new Error(`HTTP ${reponse.status}`);
        const donnees = await reponse.json();
        if (!donnees.arrondissements.length) throw new Error("Aucun arrondissement");
        const formulaire = section.querySelector("form");
        const minimum = formulaire.querySelector("#joyplot-minimum");
        const maximum = formulaire.querySelector("#joyplot-maximum");
        const lissage = formulaire.querySelector("#joyplot-lissage");
        const deciles = formulaire.querySelector("#joyplot-deciles");
        const erreur = section.querySelector(".ia-joyplot-erreur");
        const observables = donnees.arrondissements.map((ligne) => ligne.mesures.at(-1)?.[0] || 0);
        const maximumObserve = Math.max(donnees.maximum_initial, Math.ceil(Math.max(...observables)));

        let demande;
        let profils;
        let grille;
        const cadre = section.querySelector(".ia-joyplot-graphe");
        const canvas = cadre.querySelector("canvas");
        const tableau = section.querySelector("tbody");
        const afficher = () => {
            const largeur = Math.max(910, cadre.clientWidth);
            dessiner(canvas, largeur, profils, grille, deciles.value);
        };
        const actualiser = () => {
            cancelAnimationFrame(demande);
            demande = requestAnimationFrame(() => {
                if (!minimum.checkValidity() || !maximum.checkValidity() || !lissage.checkValidity()) return;
                const borneMin = minimum.valueAsNumber;
                const borneMax = maximum.valueAsNumber;
                const etendue = borneMax - borneMin;
                erreur.hidden = etendue > 0;
                if (!erreur.hidden) return;
                const largeurNoyau = lissage.valueAsNumber;
                const pas = Math.min(600, Math.ceil(etendue / 0.25));
                grille = Array.from({ length: pas + 1 }, (_, i) => i === pas ? borneMax : borneMin + i * etendue / pas);
                profils = donnees.arrondissements.map((ligne) => calculerProfil(ligne, borneMin, borneMax, largeurNoyau, grille));
                profils.sort((a, b) => (b.moyenne ?? -1) - (a.moyenne ?? -1) || a.nom.localeCompare(b.nom, "fr"));
                const retenues = profils.reduce((somme, profil) => somme + profil.retenues, 0);
                const ecartees = profils.reduce((somme, profil) => somme + profil.ecartees, 0);
                statut.textContent = `Capture du ${donnees.capture} (Montréal) · ${entier.format(retenues)} arbres retenus · ${entier.format(ecartees)} écartés`;
                afficher();
                afficherIndicateurs(tableau, profils);
            });
        };

        function relier(champ, plafond, initial) {
            const curseur = formulaire.querySelector(`#${champ.id}-curseur`);
            for (const controle of [curseur, champ]) {
                controle.max = plafond;
                controle.defaultValue = initial;
                controle.value = initial;
            }
            curseur.addEventListener("input", () => {
                champ.value = curseur.value;
                actualiser();
            });
            champ.addEventListener("input", () => {
                if (champ.checkValidity()) {
                    curseur.value = champ.value;
                    actualiser();
                }
            });
            champ.addEventListener("change", () => {
                if (!champ.checkValidity()) champ.value = curseur.value;
                actualiser();
            });
        }

        relier(minimum, maximumObserve, 0);
        relier(maximum, maximumObserve, donnees.maximum_initial);
        relier(lissage, Math.max(20, Math.ceil(donnees.lissage_initial)), donnees.lissage_initial);
        deciles.addEventListener("change", () => {
            if (profils) afficher();
        });
        formulaire.addEventListener("submit", (evenement) => evenement.preventDefault());
        formulaire.addEventListener("reset", actualiser);
        new ResizeObserver(() => {
            if (profils) afficher();
        }).observe(cadre);

        interfaceJoyplot.hidden = false;
        reference.hidden = true;
        actualiser();
    } catch {
        statut.textContent = "La distribution interactive est indisponible. Le graphique de référence est affiché ci-dessous.";
    }
}

const section = document.querySelector("[data-joyplot]");
if (section) ouvrirJoyplot(section);
