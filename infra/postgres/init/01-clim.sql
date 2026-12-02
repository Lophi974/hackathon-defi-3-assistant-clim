-- Base métier de l'assistant, à côté de la base interne de n8n.
-- Exécuté une seule fois, à la création du volume Postgres.
CREATE DATABASE clim;
\connect clim

-- Chaque phrase d'occupant passée au LLM, et l'intention qu'il en a tirée.
CREATE TABLE intentions (
    id          bigserial PRIMARY KEY,
    recu_le     timestamptz NOT NULL DEFAULT now(),
    run_id      text,
    scenario    text,
    minute      integer,
    heure       text,
    message_id  text,
    occupant    text,
    texte       text NOT NULL,
    contexte    jsonb,          -- ce que voyait le contrôleur (t_piece, occupants…)
    intention   jsonb NOT NULL, -- sortie normalisée du LLM
    modele      text,
    duree_ms    integer,
    erreur      text
);

-- Ce que le contrôleur a décidé, et ce qu'il a répondu.
CREATE TABLE decisions (
    id          bigserial PRIMARY KEY,
    recu_le     timestamptz NOT NULL DEFAULT now(),
    run_id      text,
    scenario    text,
    minute      integer,
    heure       text,
    message_id  text,
    occupant    text,
    marche      boolean,
    consigne    real,
    ventilation text,
    reponse     text,
    raison      text
);

CREATE INDEX ON intentions (run_id, minute);
CREATE INDEX ON decisions (run_id, minute);
