CREATE TEMP MACRO cle_arrondissement(nom) AS
    regexp_replace(lower(strip_accents(nom)), '[^a-z0-9]', '', 'g');

CREATE TEMP TABLE stats_dhp AS
SELECT cle_arrondissement(ARROND_NOM) AS cle,
       min(trim(ARROND_NOM)) AS arrondissement,
       count(*) AS nb_fiches,
       avg(DHP) FILTER (WHERE DHP <= 230) AS dhp_moyen,
       median(DHP) AS dhp_median,
       100.0 * count(*) FILTER (WHERE DHP >= 60) / count(*) AS dhp_60_pct
FROM read_csv(getenv('INFOARBO_STAT_CSV'), header = true, delim = ',',
              types = {'ARROND_NOM': 'VARCHAR', 'DHP': 'DOUBLE'})
WHERE isfinite(DHP) AND DHP > 0 AND cle_arrondissement(ARROND_NOM) <> ''
GROUP BY cle;

CREATE TEMP TABLE canopee_2019 AS
SELECT cle_arrondissement(arrondissement) AS cle, canopee_pct
FROM read_csv('references/canopee-2019.csv', header = true, delim = ',',
              columns = {'arrondissement': 'VARCHAR', 'canopee_pct': 'DECIMAL(4,1)'});

CREATE TEMP VIEW rapport_dhp AS
SELECT arrondissement AS "Arrondissement",
       nb_fiches AS "Fiches avec DHP valide",
       round(dhp_moyen, 1)::DECIMAL(12,1) AS "DHP moyen (cm)",
       dhp_median AS "DHP médian (cm)",
       round(dhp_60_pct, 1)::DECIMAL(4,1) AS "DHP ≥ 60 cm (%)"
FROM stats_dhp
ORDER BY dhp_moyen DESC, arrondissement;

CREATE TEMP VIEW rapport_canopee AS
SELECT stats_dhp.arrondissement AS "Arrondissement",
       canopee_pct AS "Canopée 2019 (%)",
       round(dhp_moyen, 1)::DECIMAL(12,1) AS "DHP moyen (cm)",
       round(dhp_60_pct, 1)::DECIMAL(4,1) AS "DHP ≥ 60 cm (%)"
FROM stats_dhp
JOIN canopee_2019 USING (cle)
ORDER BY dhp_moyen DESC, stats_dhp.arrondissement;

CREATE TEMP VIEW couverture_canopee AS
SELECT concat((SELECT count(*) FROM stats_dhp JOIN canopee_2019 USING (cle)),
              ' / ', (SELECT count(*) FROM canopee_2019)) AS "Arrondissements couverts";
