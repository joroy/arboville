BEGIN TRANSACTION;

CREATE TABLE IF NOT EXISTS captures (
    chemin VARCHAR PRIMARY KEY,
    capture_utc TIMESTAMPTZ NOT NULL,
    sha256 VARCHAR NOT NULL,
    nb_lignes BIGINT NOT NULL CHECK (nb_lignes > 0)
);

CREATE TABLE IF NOT EXISTS inventaire (
    sha256 VARCHAR NOT NULL,
    INV_TYPE VARCHAR,
    EMP_NO BIGINT,
    ARROND BIGINT,
    ARROND_NOM VARCHAR,
    Rue VARCHAR,
    Rue_cote VARCHAR,
    No_civique VARCHAR,
    Emplacement VARCHAR,
    Sigle VARCHAR,
    Essence_latin VARCHAR,
    Essence_fr VARCHAR,
    Essence_ang VARCHAR,
    DHP DOUBLE,
    Date_Releve TIMESTAMP,
    Date_Plantation TIMESTAMP,
    LOCALISATION VARCHAR,
    Localisation_code VARCHAR,
    CODE_PARC VARCHAR,
    NOM_PARC VARCHAR,
    Rue_de VARCHAR,
    Rue_a VARCHAR,
    Distance_pave VARCHAR,
    Distance_ligne_rue VARCHAR,
    Stationnement_jour VARCHAR,
    Stationnement_heure VARCHAR,
    District VARCHAR,
    Arbre_remarquable VARCHAR,
    Code_secteur BIGINT,
    Nom_secteur VARCHAR,
    Coord_X DOUBLE,
    Coord_Y DOUBLE,
    Longitude DOUBLE,
    Latitude DOUBLE
);

CREATE OR REPLACE VIEW captures_mensuelles AS
WITH captures_par_mois AS (
    SELECT date_trunc('month', timezone('America/Toronto', capture_utc)) AS mois,
           chemin, capture_utc, sha256
    FROM captures
    QUALIFY row_number() OVER (
        PARTITION BY mois ORDER BY capture_utc DESC, chemin DESC
    ) = 1
), calendrier AS (
    SELECT unnest(generate_series(min(mois), max(mois), INTERVAL '1 month')) AS mois
    FROM captures_par_mois
)
SELECT calendrier.mois::DATE AS mois, capture_utc, chemin, sha256
FROM calendrier
LEFT JOIN captures_par_mois USING (mois);

CREATE OR REPLACE VIEW effectifs_mensuels AS
WITH effectifs AS (
    SELECT sha256, ARROND, ARROND_NOM, count(*) AS nb_arbres
    FROM inventaire
    GROUP BY sha256, ARROND, ARROND_NOM
), arrondissements AS (
    SELECT DISTINCT ARROND, ARROND_NOM FROM effectifs
)
SELECT captures_mensuelles.mois, captures_mensuelles.capture_utc,
       arrondissements.ARROND, arrondissements.ARROND_NOM,
       CASE WHEN captures_mensuelles.capture_utc IS NOT NULL
            THEN coalesce(effectifs.nb_arbres, 0) END AS nb_arbres
FROM captures_mensuelles
CROSS JOIN arrondissements
LEFT JOIN effectifs ON effectifs.sha256 = captures_mensuelles.sha256
    AND effectifs.ARROND IS NOT DISTINCT FROM arrondissements.ARROND
    AND effectifs.ARROND_NOM IS NOT DISTINCT FROM arrondissements.ARROND_NOM;

CREATE OR REPLACE VIEW bilan_annuel AS
WITH derniers_effectifs AS (
    SELECT year(mois) AS annee, capture_utc, ARROND, ARROND_NOM, nb_arbres
    FROM effectifs_mensuels
    QUALIFY row_number() OVER (
        PARTITION BY annee, ARROND, ARROND_NOM
        ORDER BY capture_utc DESC NULLS LAST, mois DESC
    ) = 1
)
SELECT courant.annee, courant.ARROND, courant.ARROND_NOM, courant.capture_utc,
       courant.nb_arbres, precedent.capture_utc AS capture_precedente_utc,
       precedent.nb_arbres AS nb_arbres_precedent,
       courant.nb_arbres - precedent.nb_arbres AS ecart
FROM derniers_effectifs AS courant
LEFT JOIN derniers_effectifs AS precedent ON precedent.annee = courant.annee - 1
    AND precedent.ARROND IS NOT DISTINCT FROM courant.ARROND
    AND precedent.ARROND_NOM IS NOT DISTINCT FROM courant.ARROND_NOM;

CREATE OR REPLACE VIEW indicateurs_mensuels AS
WITH statistiques AS (
    SELECT sha256, ARROND, CASE WHEN ARROND IS NULL THEN ARROND_NOM END AS nom_sans_code,
           max(ARROND_NOM) AS ARROND_NOM, count(*) AS nb_arbres,
           count(dhp_valide) AS dhp_retenus,
           avg(dhp_valide) FILTER (WHERE dhp_valide <= 230) AS dhp_moyen,
           median(dhp_valide) AS dhp_median,
           100.0 * count(*) FILTER (WHERE dhp_valide >= 60) / nullif(count(dhp_valide), 0) AS dhp_60_pct
    FROM (
        SELECT sha256, ARROND, ARROND_NOM,
               CASE WHEN isfinite(DHP) AND DHP > 0 THEN DHP END AS dhp_valide
        FROM inventaire
        SEMI JOIN captures_mensuelles USING (sha256)
    )
    GROUP BY sha256, ARROND, nom_sans_code
), arrondissements AS (
    SELECT ARROND, nom_sans_code,
           arg_max(ARROND_NOM, capture_utc ORDER BY chemin DESC) AS ARROND_NOM
    FROM statistiques
    JOIN captures_mensuelles USING (sha256)
    GROUP BY ARROND, nom_sans_code
)
SELECT mois, capture_utc, arrondissements.ARROND, arrondissements.ARROND_NOM,
       nb_arbres, dhp_retenus, dhp_moyen, dhp_median, dhp_60_pct
FROM captures_mensuelles
CROSS JOIN arrondissements
LEFT JOIN statistiques ON statistiques.sha256 = captures_mensuelles.sha256
    AND statistiques.ARROND IS NOT DISTINCT FROM arrondissements.ARROND
    AND statistiques.nom_sans_code IS NOT DISTINCT FROM arrondissements.nom_sans_code;

CREATE OR REPLACE VIEW indicateurs_annuels AS
SELECT year(mois) AS annee, CASE WHEN capture_utc IS NOT NULL THEN mois END AS mois_reference,
       capture_utc, ARROND, ARROND_NOM,
       count(nb_arbres) OVER arrondissement_annee AS mois_observes,
       nb_arbres, dhp_retenus, dhp_moyen, dhp_median, dhp_60_pct
FROM indicateurs_mensuels
WINDOW arrondissement_annee AS (PARTITION BY year(mois), ARROND, ARROND_NOM)
QUALIFY row_number() OVER (arrondissement_annee ORDER BY capture_utc DESC NULLS LAST, mois DESC) = 1;

CREATE OR REPLACE VIEW distributions_dhp AS
WITH mesures AS (
    SELECT sha256, ARROND, ARROND_NOM,
           CASE WHEN isfinite(DHP) AND DHP > 0 THEN floor(DHP / 5) * 5 END AS dhp_min
    FROM inventaire
), classes AS (
    SELECT sha256, ARROND, ARROND_NOM, dhp_min, count(*) AS effectif
    FROM mesures
    GROUP BY sha256, ARROND, ARROND_NOM, dhp_min
), distributions AS (
    SELECT *,
           coalesce(sum(effectif) FILTER (WHERE dhp_min IS NOT NULL) OVER groupe, 0) AS dhp_retenus,
           coalesce(sum(effectif) FILTER (WHERE dhp_min IS NULL) OVER groupe, 0) AS dhp_ecartes
    FROM classes
    WINDOW groupe AS (PARTITION BY sha256, ARROND, ARROND_NOM)
)
SELECT captures.chemin, captures.capture_utc, ARROND, ARROND_NOM,
       dhp_min, dhp_min + 5 AS dhp_max,
       CASE WHEN dhp_min IS NOT NULL THEN effectif ELSE 0 END AS nb_arbres,
       dhp_retenus, dhp_ecartes
FROM captures
JOIN distributions USING (sha256)
WHERE dhp_min IS NOT NULL OR dhp_retenus = 0;

COMMIT;
