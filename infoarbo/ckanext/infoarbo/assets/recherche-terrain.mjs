export function activerSuggestions(conteneur, valider = () => conteneur.requestSubmit(), proposer) {
    const champ = conteneur.querySelector("input[type=search]");
    const liste = conteneur.querySelector("[role=listbox]");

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
        valider();
    }

    async function afficherSuggestions(saisie) {
        const controleur = new AbortController();
        requete = controleur;
        try {
            let suggestions;
            if (proposer) {
                suggestions = proposer(saisie);
            } else {
                const url = new URL(conteneur.dataset.suggestions, document.baseURI);
                url.searchParams.set("q", saisie);
                const reponse = await fetch(url, { signal: controleur.signal });
                if (!reponse.ok) return;
                suggestions = await reponse.json();
            }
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
    return fermerSuggestions;
}

export async function envoyerPosition(url, donnees, signal) {
    const headers = { "Content-Type": "application/json" };
    const jeton = document.querySelector('meta[name="_csrf_token"], meta[name="csrf-token"]')?.content;
    if (jeton) headers["X-CSRFToken"] = jeton;
    const reponse = await fetch(url, { method: "POST", headers, body: JSON.stringify(donnees), signal });
    if (!reponse.ok) throw new Error("Recherche de position indisponible");
    return reponse.json();
}

export function suivrePosition(periode, afficher, signaler) {
    if (!window.isSecureContext || !navigator.geolocation) {
        signaler("Ouvre le site en HTTPS ou sur localhost avec un navigateur qui permet la localisation.", true);
        return null;
    }
    let active = true;
    let dernierePosition;
    let positionAffichee;

    function actualiser() {
        if (!active || !dernierePosition || dernierePosition === positionAffichee) return;
        positionAffichee = dernierePosition;
        afficher(dernierePosition);
    }

    const surveillance = navigator.geolocation.watchPosition(({ coords }) => {
        if (!active) return;
        const { latitude, longitude } = coords;
        if (dernierePosition?.[0] === latitude && dernierePosition[1] === longitude) return;
        dernierePosition = [latitude, longitude];
        if (!positionAffichee) actualiser();
    }, (erreur) => {
        if (!active) return;
        if (erreur.code === 1) signaler("Autorise la localisation dans le navigateur, puis réessaie.", true);
        else signaler("En attente d’une position GPS…", false);
    }, { enableHighAccuracy: true, timeout: 15000 });
    const minuterie = setInterval(actualiser, periode * 1000);

    return () => {
        active = false;
        navigator.geolocation.clearWatch(surveillance);
        clearInterval(minuterie);
    };
}

export function activerReperes(conteneur, afficher) {
    const formulaire = conteneur.querySelector("form");
    const champ = formulaire.querySelector("input");
    const statut = conteneur.querySelector("[data-statut-repere]");
    const choix = conteneur.querySelector("[data-choix-reperes]");
    const bouton = conteneur.querySelector("[data-suivre-position]");
    let surveillance;
    let recherche;

    function arreter() {
        if (!surveillance) return;
        surveillance();
        surveillance = null;
        bouton.setAttribute("aria-pressed", "false");
        bouton.textContent = "Ma position";
        statut.textContent = "";
    }

    function selectionner(repere) {
        arreter();
        choix.hidden = true;
        statut.textContent = repere.libelle;
        afficher(repere);
    }

    if (champ) {
        const fermerSuggestions = activerSuggestions(formulaire);
        formulaire.addEventListener("submit", async (evenement) => {
            evenement.preventDefault();
            const saisie = champ.value.trim();
            if (!saisie) return;
            arreter();
            recherche?.abort();
            fermerSuggestions();
            choix.hidden = true;

            const controleur = new AbortController();
            recherche = controleur;
            const url = new URL(formulaire.dataset.reperes, document.baseURI);
            url.searchParams.set("q", saisie);
            statut.textContent = "Recherche du point de repère…";
            try {
                const reponse = await fetch(url, { signal: controleur.signal });
                if (!reponse.ok) throw new Error("Recherche indisponible");
                const reperes = await reponse.json();
                if (controleur.signal.aborted) return;
                if (reperes.length === 1) {
                    selectionner(reperes[0]);
                } else if (reperes.length) {
                    choix.replaceChildren(...reperes.map((repere) => {
                        const ligne = document.createElement("li");
                        const option = document.createElement("button");
                        option.type = "button";
                        option.textContent = repere.libelle;
                        option.addEventListener("click", () => selectionner(repere));
                        ligne.append(option);
                        return ligne;
                    }));
                    statut.textContent = "Choisis un résultat.";
                    choix.hidden = false;
                } else {
                    statut.textContent = "Aucune adresse ni aucun arbre localisé ne correspond à la recherche.";
                }
            } catch {
                if (!controleur.signal.aborted) statut.textContent = "Recherche indisponible. Réessaie.";
            }
        });
    }

    bouton.addEventListener("click", () => {
        if (surveillance) {
            arreter();
            return;
        }
        recherche?.abort();
        choix.hidden = true;
        statut.textContent = "Recherche de ta position…";
        surveillance = suivrePosition(Number(conteneur.dataset.periode), (position) => {
            statut.textContent = "Suivi GPS actif";
            afficher({ position, libelle: "Votre position" });
        }, (message, definitif) => {
            if (definitif) arreter();
            statut.textContent = message;
        });
        if (surveillance) {
            bouton.setAttribute("aria-pressed", "true");
            bouton.textContent = "Arrêter le suivi GPS";
        }
    });
    window.addEventListener("pagehide", arreter);
}
