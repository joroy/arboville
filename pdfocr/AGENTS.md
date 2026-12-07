# pdfocr

- Dans les recettes Bash, mets les chemins entre guillemets pour accepter
  les noms de PDF qui contiennent des espaces.
- Conserve les PDF sources dans `data/` et écris les sorties dans `result/`,
  conformément au `justfile`.
- Pour valider une modification de la chaîne OCR, vérifie que le PDF de
  sortie s’ouvre et que le texte reconnu est sélectionnable.
