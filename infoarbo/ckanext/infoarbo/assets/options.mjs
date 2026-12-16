import { activerSuggestions } from "./recherche-terrain.mjs";

const formulaire = document.querySelector(".ia-options[data-suggestions]");
activerSuggestions(formulaire, () => {});
