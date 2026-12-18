import { activerSuggestions } from "./recherche-terrain.mjs";

const formulaire = document.querySelector(".ia-options[data-suggestions]");
const cour = formulaire.querySelector("[name=cour]");
const depart = formulaire.querySelector("[name=depart]");
const fermerSuggestions = activerSuggestions(formulaire, () => {});

function actualiserAdresse() {
    fermerSuggestions();
    depart.disabled = cour.value !== "";
    depart.required = !depart.disabled;
}

cour.addEventListener("change", actualiserAdresse);
actualiserAdresse();
