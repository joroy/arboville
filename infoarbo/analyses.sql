SET TimeZone = 'UTC';

CREATE TEMP VIEW derniere_capture AS
SELECT sha256, capture_utc, timezone('America/Toronto', capture_utc)::DATE AS jour
FROM captures ORDER BY capture_utc DESC, chemin DESC LIMIT 1;

COPY (
    SELECT sha256, strftime(timezone('America/Toronto', capture_utc), '%Y-%m-%d %H:%M') AS capture,
           EMP_NO AS numero, INV_TYPE AS type_releve, ARROND_NOM AS arrondissement, Rue AS rue, No_civique AS civique,
           Rue_cote AS cote, Emplacement AS emplacement, LOCALISATION AS localisation, Localisation_code AS repere,
           Rue_de AS rue_de, Rue_a AS rue_a, NOM_PARC AS parc, CODE_PARC AS code_parc, Nom_secteur AS secteur,
           Sigle AS sigle, Essence_fr AS essence, Essence_latin AS latin,
           CASE WHEN isfinite(DHP) AND DHP > 0 THEN DHP END AS dhp,
           Date_Releve::DATE AS releve, Date_Plantation::DATE AS plantation,
           Distance_pave AS distance_pave, Distance_ligne_rue AS distance_rue,
           Stationnement_jour AS stationnement_jour, Stationnement_heure AS stationnement_heure,
           Arbre_remarquable AS remarquable, Longitude AS longitude, Latitude AS latitude
    FROM inventaire JOIN derniere_capture USING (sha256)
    ORDER BY ARROND, EMP_NO, Rue, No_civique, Latitude, Longitude, Sigle, Date_Releve, LOCALISATION
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/.arbres-terrain.csv') (HEADER, FORMAT CSV);

CREATE TEMP VIEW arbres_actuels AS
SELECT capture_utc, jour, trim(ARROND_NOM) AS arrondissement,
       upper(trim(Sigle)) AS code, nullif(trim(Essence_fr), '') AS essence_fr,
       nullif(trim(Essence_latin), '') AS essence_latine,
       nullif(split_part(trim(Essence_latin), ' ', 1), '') AS genre_latin,
       nullif(trim(Rue), '') AS rue, Longitude, Latitude, Date_Plantation::DATE AS plantation,
       nullif(trim(No_civique), '') AS numero, nullif(trim(NOM_PARC), '') AS parc,
       CASE upper(trim(Arbre_remarquable)) WHEN 'O' THEN 1 WHEN 'N' THEN 0 END AS remarquable,
       CASE WHEN isfinite(DHP) AND DHP > 0 THEN DHP END AS diametre
FROM inventaire JOIN derniere_capture USING (sha256)
WHERE nullif(trim(ARROND_NOM), '') IS NOT NULL;

CREATE TEMP TABLE composition_taxonomique AS
WITH comptes AS (
    SELECT capture_utc, arrondissement, niveau, left(code, lettres) AS prefixe,
           count(*) AS arbres, min(CASE WHEN niveau = 'Genre' THEN genre_latin ELSE essence_fr END) AS nom_exemple
    FROM arbres_actuels
    CROSS JOIN (VALUES ('Genre', 2), ('Essence', 4)) AS niveaux(niveau, lettres)
    WHERE regexp_full_match(left(code, lettres), repeat('[A-Z]', lettres))
    GROUP BY capture_utc, arrondissement, niveau, prefixe
)
SELECT *, arbres::DOUBLE / sum(arbres) OVER repartition AS proportion,
       row_number() OVER (PARTITION BY arrondissement, niveau ORDER BY arbres DESC, prefixe) AS rang
FROM comptes WINDOW repartition AS (PARTITION BY arrondissement, niveau);

COPY (
    WITH total AS (
        SELECT capture_utc, arrondissement, count(*) AS arbres_recenses
        FROM arbres_actuels GROUP BY ALL
    ), diversite AS (
        SELECT arrondissement, niveau, sum(arbres)::BIGINT AS arbres_classes,
               count(*) AS richesse, round(exp(-sum(proportion * ln(proportion))), 2) AS diversite_effective,
               round(100 * sum(proportion) FILTER (WHERE rang <= 3), 2) AS part_trois_dominants_pct
        FROM composition_taxonomique GROUP BY ALL
    )
    SELECT total.capture_utc, total.arrondissement, arbres_recenses,
           coalesce(genres.arbres_classes, 0) AS arbres_classes_genre,
           coalesce(genres.richesse, 0) AS nombre_de_genres, genres.diversite_effective AS diversite_genres,
           genres.part_trois_dominants_pct AS part_trois_genres_pct,
           coalesce(essences.arbres_classes, 0) AS arbres_classes_essence,
           coalesce(essences.richesse, 0) AS nombre_d_essences, essences.diversite_effective AS diversite_essences,
           essences.part_trois_dominants_pct AS part_trois_essences_pct
    FROM total LEFT JOIN diversite AS genres ON total.arrondissement = genres.arrondissement AND genres.niveau = 'Genre'
    LEFT JOIN diversite AS essences ON total.arrondissement = essences.arrondissement AND essences.niveau = 'Essence'
    ORDER BY total.arrondissement
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/diversite-par-arrondissement.csv') (HEADER, FORMAT CSV);

COPY (
    SELECT capture_utc, arrondissement, niveau, rang, prefixe, nom_exemple, arbres, round(100 * proportion, 2) AS part_pct
    FROM composition_taxonomique ORDER BY arrondissement, niveau, rang
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/composition-taxonomique.csv') (HEADER, FORMAT CSV);

COPY (
    SELECT capture_utc, arrondissement, count(*) AS arbres_recenses,
           count(*) FILTER (plantation BETWEEN jour - INTERVAL '5 years' AND jour) AS plantes_depuis_5_ans,
           count(*) FILTER (plantation BETWEEN jour - INTERVAL '10 years' AND jour) AS plantes_depuis_10_ans,
           count(*) FILTER (plantation BETWEEN jour - INTERVAL '20 years' AND jour) AS plantes_depuis_20_ans,
           count(plantation) FILTER (plantation <= jour) AS dates_renseignees,
           count(*) FILTER (plantation IS NULL) AS dates_manquantes,
           round(100.0 * count(*) FILTER (plantation IS NULL) / count(*), 2) AS dates_manquantes_pct,
           count(*) FILTER (plantation > jour) AS dates_posterieures_a_la_capture
    FROM arbres_actuels GROUP BY ALL ORDER BY arrondissement
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/cohortes-plantation.csv') (HEADER, FORMAT CSV);

COPY (
    SELECT capture_utc, arrondissement, rue, count(*) AS arbres_recenses, count(diametre) AS dhp_renseignes,
           count(*) FILTER (diametre >= 60) AS grands_arbres, round(avg(diametre) FILTER (diametre <= 230), 1) AS dhp_moyen_cm
    FROM arbres_actuels WHERE rue IS NOT NULL GROUP BY ALL ORDER BY grands_arbres DESC, arrondissement, rue
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/arbres-par-rue.csv') (HEADER, FORMAT CSV);

COPY (
    SELECT Longitude, Latitude, arrondissement, coalesce(rue, '') AS rue,
           CASE WHEN regexp_full_match(left(code, 4), '[A-Z]{4}') THEN left(code, 4) ELSE '' END AS essence,
           diametre, strftime(capture_utc, '%Y-%m-%dT%H:%M:%SZ') AS capture_utc, essence_fr,
           coalesce(code, '') AS sigle, essence_latine, CASE WHEN plantation <= jour THEN year(plantation) END AS plante_en,
           remarquable, parc, numero
    FROM arbres_actuels
    WHERE Longitude BETWEEN -74 AND -73 AND Latitude BETWEEN 45.35 AND 45.8
    ORDER BY arrondissement, rue, essence, Longitude, Latitude, diametre
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/.points.csv') (HEADER, FORMAT CSV);

CREATE TEMP VIEW observations_secteurs AS
SELECT sha256, ARROND AS code_arrondissement, ARROND_NOM AS arrondissement,
       coalesce(Code_secteur::VARCHAR, nullif(trim(Nom_secteur), ''), '') AS secteur,
       nullif(trim(Nom_secteur), '') AS nom_secteur,
       CASE WHEN regexp_full_match(left(upper(trim(Sigle)), 4), '[A-Z]{4}') THEN left(upper(trim(Sigle)), 4) END AS essence,
       CASE WHEN isfinite(DHP) AND DHP > 0 THEN DHP END AS diametre
FROM inventaire SEMI JOIN captures_mensuelles USING (sha256)
WHERE nullif(trim(ARROND_NOM), '') IS NOT NULL;

CREATE TEMP TABLE secteurs_mensuels AS
WITH mesures AS (
    SELECT sha256, code_arrondissement, CASE WHEN code_arrondissement IS NULL THEN arrondissement END AS nom_sans_code,
           secteur, max(arrondissement) AS arrondissement, max(nom_secteur) AS nom_secteur,
           count(*) AS arbres, count(DISTINCT essence) AS essences, count(diametre) AS dhp_renseignes,
           count(*) FILTER (diametre >= 60) AS grands_arbres,
           avg(diametre) FILTER (diametre <= 230) AS dhp_moyen_cm
    FROM observations_secteurs GROUP BY sha256, code_arrondissement, nom_sans_code, secteur
)
SELECT mois, capture_utc, mesures.* FROM mesures JOIN captures_mensuelles USING (sha256);

COPY (
    SELECT coalesce(c.mois, p.mois + INTERVAL '1 month')::DATE AS mois,
           calendrier.capture_utc, ancien_calendrier.capture_utc AS capture_precedente_utc,
           coalesce(c.arrondissement, p.arrondissement) AS arrondissement,
           coalesce(c.secteur, p.secteur) AS code_secteur, coalesce(c.nom_secteur, p.nom_secteur) AS secteur,
           CASE WHEN calendrier.capture_utc IS NULL THEN 'Capture manquante'
                WHEN ancien_calendrier.capture_utc IS NULL THEN 'Sans capture le mois précédent'
                WHEN c.mois IS NULL THEN 'Secteur absent du relevé courant'
                WHEN p.mois IS NULL THEN 'Secteur absent du relevé précédent'
                ELSE 'Comparable' END AS comparaison,
           c.arbres AS arbres_recenses, c.arbres - p.arbres AS variation_arbres,
           c.essences, c.essences - p.essences AS variation_essences,
           c.dhp_renseignes, c.grands_arbres, c.grands_arbres - p.grands_arbres AS variation_grands_arbres,
           round(c.dhp_moyen_cm, 2) AS dhp_moyen_cm, round(c.dhp_moyen_cm - p.dhp_moyen_cm, 2) AS variation_dhp_moyen_cm
    FROM secteurs_mensuels c FULL OUTER JOIN secteurs_mensuels p
        ON c.mois = p.mois + INTERVAL '1 month'
        AND c.code_arrondissement IS NOT DISTINCT FROM p.code_arrondissement
        AND c.nom_sans_code IS NOT DISTINCT FROM p.nom_sans_code AND c.secteur = p.secteur
    JOIN captures_mensuelles calendrier ON calendrier.mois = coalesce(c.mois, p.mois + INTERVAL '1 month')
    LEFT JOIN captures_mensuelles ancien_calendrier ON ancien_calendrier.mois = calendrier.mois - INTERVAL '1 month'
    ORDER BY mois DESC, arrondissement, code_secteur
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/changements-mensuels.csv') (HEADER, FORMAT CSV);

COPY (
    WITH comptes AS (
        SELECT sha256, code_arrondissement, CASE WHEN code_arrondissement IS NULL THEN arrondissement END AS nom_sans_code,
               secteur, essence, count(*) AS arbres
        FROM observations_secteurs WHERE essence IS NOT NULL GROUP BY ALL
    ), mensuels AS (
        SELECT mois, comptes.* FROM comptes JOIN captures_mensuelles USING (sha256)
    ), variations AS (
        SELECT coalesce(c.mois, p.mois + INTERVAL '1 month')::DATE AS mois,
               coalesce(c.code_arrondissement, p.code_arrondissement) AS code_arrondissement,
               coalesce(c.nom_sans_code, p.nom_sans_code) AS nom_sans_code,
               coalesce(c.secteur, p.secteur) AS secteur, coalesce(c.essence, p.essence) AS essence,
               coalesce(p.arbres, 0) AS arbres_precedents, coalesce(c.arbres, 0) AS arbres_actuels
        FROM mensuels c FULL OUTER JOIN mensuels p ON c.mois = p.mois + INTERVAL '1 month'
            AND c.code_arrondissement IS NOT DISTINCT FROM p.code_arrondissement
            AND c.nom_sans_code IS NOT DISTINCT FROM p.nom_sans_code AND c.secteur = p.secteur AND c.essence = p.essence
    )
    SELECT v.mois, c.capture_utc, p.capture_utc AS capture_precedente_utc, c.arrondissement,
           v.secteur AS code_secteur, coalesce(c.nom_secteur, p.nom_secteur) AS secteur, v.essence,
           arbres_precedents, arbres_actuels, arbres_actuels - arbres_precedents AS variation_arbres
    FROM variations v JOIN secteurs_mensuels c ON v.mois = c.mois
        AND v.code_arrondissement IS NOT DISTINCT FROM c.code_arrondissement
        AND v.nom_sans_code IS NOT DISTINCT FROM c.nom_sans_code AND v.secteur = c.secteur
    JOIN secteurs_mensuels p ON v.mois = p.mois + INTERVAL '1 month'
        AND v.code_arrondissement IS NOT DISTINCT FROM p.code_arrondissement
        AND v.nom_sans_code IS NOT DISTINCT FROM p.nom_sans_code AND v.secteur = p.secteur
    WHERE arbres_actuels <> arbres_precedents
    ORDER BY mois DESC, arrondissement, code_secteur, abs(variation_arbres) DESC, essence
) TO (getenv('INFOARBO_ANALYSES_DEST') || '/changements-essences-mensuels.csv') (HEADER, FORMAT CSV);
