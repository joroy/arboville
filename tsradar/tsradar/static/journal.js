let chargement;

async function actualiserJournal(url, action, ajouterHistorique = true, pagination = false) {
    chargement?.abort();
    const controle = new AbortController();
    chargement = controle;
    const vue = document.querySelector("#vue-journal");
    vue.setAttribute("aria-busy", "true");

    try {
        const reponse = await fetch(url, { signal: controle.signal });
        if (!reponse.ok) {
            throw new Error("Le Journal n’a pas pu être chargé.");
        }
        const page = new DOMParser().parseFromString(await reponse.text(), "text/html");
        const resultat = page.querySelector("#vue-journal");
        if (!resultat) {
            throw new Error("Le Journal est absent de la réponse.");
        }
        controle.signal.throwIfAborted();
        const defilement = vue.querySelector(".panneau-tableau")?.scrollLeft ?? 0;
        vue.replaceWith(resultat);
        const tableau = resultat.querySelector(".panneau-tableau");
        if (tableau) {
            tableau.scrollLeft = defilement;
        }
        if (ajouterHistorique) {
            history.pushState(null, "", reponse.url);
        }
        const contenu = resultat.querySelector("#resultats-journal");
        if (pagination) {
            contenu.scrollIntoView({ block: "start" });
        }
        const element = action && resultat.querySelector(`[data-journal-action="${CSS.escape(action)}"]`);
        (element?.matches("form") ? element.querySelector("button") : element || contenu).focus({ preventScroll: true });
    } catch (erreur) {
        if (!controle.signal.aborted) {
            window.location.assign(url);
        }
    } finally {
        if (chargement === controle) {
            vue.removeAttribute("aria-busy");
            chargement = undefined;
        }
    }
}

document.addEventListener("click", (evenement) => {
    const lien = evenement.target.closest("a[data-journal-action]");
    if (!lien || evenement.defaultPrevented || evenement.button !== 0
        || evenement.ctrlKey || evenement.metaKey || evenement.shiftKey || evenement.altKey) {
        return;
    }
    evenement.preventDefault();
    actualiserJournal(lien.href, lien.dataset.journalAction, true, Boolean(lien.closest(".pagination")));
});

document.addEventListener("submit", (evenement) => {
    const formulaire = evenement.target;
    if (!formulaire.matches("form[data-journal-action]")) {
        return;
    }
    evenement.preventDefault();
    const url = new URL(formulaire.action);
    url.search = new URLSearchParams(new FormData(formulaire));
    actualiserJournal(url, formulaire.dataset.journalAction);
});

window.addEventListener("popstate", () => actualiserJournal(window.location.href, null, false));