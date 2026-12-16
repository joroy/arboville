export function activerSuggestions(formulaire, valider = () => formulaire.requestSubmit()) {
    const champ = formulaire.querySelector("input[type=search]");
    const liste = formulaire.querySelector("[role=listbox]");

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

export function activerReperes(conteneur, afficher, historique = null) {
    const formulaire = conteneur.querySelector("form");
    const champ = formulaire.querySelector("input");
    const statut = conteneur.querySelector("[data-statut-repere]");
    const choix = conteneur.querySelector("[data-choix-reperes]");
    const bouton = conteneur.querySelector("[data-suivre-position]");
    const periode = Number(conteneur.dataset.periode) * 1000;
    let surveillance;
    let minuterie;
    let recherche;
    let dernierePosition;
    let positionAffichee;

    function arreter() {
        if (surveillance === undefined) return;
        navigator.geolocation.clearWatch(surveillance);
        clearInterval(minuterie);
        surveillance = undefined;
        bouton.setAttribute("aria-pressed", "false");
        bouton.textContent = "Ma position";
        dernierePosition = positionAffichee = undefined;
        statut.textContent = "";
    }

    function selectionner(repere) {
        arreter();
        choix.hidden = true;
        statut.textContent = repere.libelle;
        historique?.actualiserLien(repere.id);
        afficher(repere, false);
    }

    if (champ) {
        const fermerSuggestions = activerSuggestions(formulaire);

        async function rechercher(saisie, selection = null, adresse = null) {
            arreter();
            recherche?.abort();
            fermerSuggestions();
            choix.hidden = true;
            const sansDestination = !saisie && !selection;
            historique?.actualiserLien();
            historique?.reinitialiser(sansDestination);
            if (sansDestination) {
                statut.textContent = "";
                return;
            }

            const controleur = new AbortController();
            recherche = controleur;
            const url = new URL(formulaire.dataset.reperes, document.baseURI);
            if (saisie) url.searchParams.set("q", saisie);
            if (selection) url.searchParams.set("selection", selection);
            if (adresse) url.searchParams.set("adresse", adresse);
            statut.textContent = "Recherche du point de repère…";
            try {
                const reponse = await fetch(url, { signal: controleur.signal });
                if (!reponse.ok) throw new Error("Recherche indisponible");
                const reperes = await reponse.json();
                if (controleur.signal.aborted) return;
                const repereChoisi = reperes.find((repere) => repere.id === selection);
                if (repereChoisi || reperes.length === 1) {
                    selectionner(repereChoisi || reperes[0]);
                } else if (reperes.length) {
                    choix.replaceChildren(...reperes.map((repere) => {
                        const ligne = document.createElement("li");
                        const option = document.createElement("button");
                        option.type = "button";
                        option.textContent = repere.libelle;
                        option.addEventListener("click", () => {
                            if (historique) {
                                const url = new URL(location.href);
                                url.searchParams.set("selection", repere.id);
                                history.replaceState(history.state, "", url);
                            }
                            selectionner(repere);
                        });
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
        }

        formulaire.addEventListener("submit", (evenement) => {
            evenement.preventDefault();
            const saisie = champ.value.trim().slice(0, champ.maxLength);
            if (!saisie) return;

            if (historique) {
                const url = new URL(location.href);
                const memeRecherche = url.searchParams.get("q") === saisie;
                url.searchParams.set("q", saisie);
                url.searchParams.delete("selection");
                url.searchParams.delete("adresse");
                if (!memeRecherche) history.pushState(history.state, "", url);
                else if (url.href !== location.href) history.replaceState(history.state, "", url);
            }
            rechercher(saisie);
        });

        if (historique) {
            function restaurerRecherche() {
                const parametres = new URLSearchParams(location.search);
                champ.value = (parametres.get("q") ?? "").trim().slice(0, champ.maxLength);
                rechercher(champ.value, parametres.get("selection"), parametres.get("adresse"));
            }

            window.addEventListener("popstate", restaurerRecherche);
            window.addEventListener("pageshow", ({ persisted }) => {
                if (persisted) restaurerRecherche();
            });
            restaurerRecherche();
        }
    }

    function actualiserPosition() {
        if (!dernierePosition || dernierePosition === positionAffichee) return;
        positionAffichee = dernierePosition;
        statut.textContent = "Suivi GPS actif";
        afficher({ position: dernierePosition, libelle: "Votre position" }, true);
    }

    bouton.addEventListener("click", () => {
        if (surveillance !== undefined) {
            arreter();
            return;
        }
        if (!window.isSecureContext || !navigator.geolocation) {
            statut.textContent = "Ouvre le site en HTTPS ou sur localhost avec un navigateur qui permet la localisation.";
            return;
        }
        recherche?.abort();
        choix.hidden = true;
        bouton.setAttribute("aria-pressed", "true");
        bouton.textContent = "Arrêter le suivi GPS";
        statut.textContent = "Recherche de ta position…";
        surveillance = navigator.geolocation.watchPosition(({ coords }) => {
            if (surveillance === undefined) return;
            const { latitude, longitude } = coords;
            if (dernierePosition?.[0] === latitude && dernierePosition[1] === longitude) return;
            dernierePosition = [latitude, longitude];
            if (!positionAffichee) actualiserPosition();
        }, (erreur) => {
            if (surveillance === undefined) return;
            if (erreur.code === 1) {
                arreter();
                statut.textContent = "Autorise la localisation dans le navigateur, puis réessaie.";
            } else {
                statut.textContent = "En attente d’une position GPS…";
            }
        }, { enableHighAccuracy: true, timeout: 15000 });
        minuterie = setInterval(actualiserPosition, periode);
    });
    window.addEventListener("pagehide", arreter);
}
