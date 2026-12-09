SET TimeZone = 'UTC';

CREATE TEMP MACRO cle_arrondissement(nom) AS
    regexp_replace(lower(strip_accents(nom)), '[^a-z0-9]', '', 'g');

CREATE TEMP TABLE arrondissements_officiels (
    cle VARCHAR PRIMARY KEY,
    acronyme VARCHAR NOT NULL UNIQUE CHECK (regexp_full_match(acronyme, '[A-Z]+'))
);

INSERT INTO arrondissements_officiels
SELECT cle_arrondissement("Nom officiel"), upper(trim("Acronyme"))
FROM read_csv(getenv('INFOARBO_SUIVI_ARROS'), header = true, delim = ',', all_varchar = true);

COPY (
    SELECT indicateurs_mensuels.*, acronyme
    FROM indicateurs_mensuels
    LEFT JOIN arrondissements_officiels ON cle_arrondissement(ARROND_NOM) = cle
    ORDER BY mois, ARROND_NOM, ARROND
) TO (getenv('INFOARBO_SUIVI_DEST') || '/indicateurs-mensuels.csv') (FORMAT CSV, HEADER);

COPY (
    SELECT indicateurs_annuels.*, acronyme
    FROM indicateurs_annuels
    LEFT JOIN arrondissements_officiels ON cle_arrondissement(ARROND_NOM) = cle
    ORDER BY annee, ARROND_NOM, ARROND
) TO (getenv('INFOARBO_SUIVI_DEST') || '/indicateurs-annuels.csv') (FORMAT CSV, HEADER);
