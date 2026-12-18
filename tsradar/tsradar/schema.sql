BEGIN;

CREATE TABLE IF NOT EXISTS fichiers_audio (
    sha256 TEXT PRIMARY KEY,
    contenu BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    capture_utc TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES fichiers_audio (sha256),
    nom TEXT NOT NULL,
    type_audio TEXT NOT NULL,
    texte TEXT NOT NULL,
    UNIQUE (source, capture_utc, sha256)
);

CREATE INDEX IF NOT EXISTS captures_chronologie ON captures (capture_utc DESC, id DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS captures_fts USING fts5(
    texte, content='captures', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS captures_indexer AFTER INSERT ON captures BEGIN
    INSERT INTO captures_fts (rowid, texte) VALUES (new.id, new.texte);
END;

CREATE TABLE IF NOT EXISTS regles (
    id INTEGER PRIMARY KEY,
    expression TEXT NOT NULL,
    debut TEXT NOT NULL,
    fin TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    UNIQUE (expression, debut, fin)
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    capture_id INTEGER NOT NULL REFERENCES captures (id),
    regle_id INTEGER NOT NULL REFERENCES regles (id),
    UNIQUE (capture_id, regle_id)
);

CREATE TABLE IF NOT EXISTS livraisons_webhook (
    notification_id INTEGER PRIMARY KEY REFERENCES notifications (id),
    destination TEXT NOT NULL,
    cle TEXT NOT NULL UNIQUE DEFAULT (lower(hex(randomblob(16)))),
    prochain_essai REAL NOT NULL DEFAULT 0,
    envoyee_utc TEXT
);

CREATE INDEX IF NOT EXISTS livraisons_webhook_attente
    ON livraisons_webhook (destination, prochain_essai) WHERE envoyee_utc IS NULL;

COMMIT;