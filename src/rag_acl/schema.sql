-- Esquema y políticas de acceso. Se aplica con el rol dueño; es idempotente.
-- La API se conecta como `rag_app`, que NO es dueño, ni superusuario, ni tiene BYPASSRLS.
-- La base no guarda personas: la identidad pertenece al proveedor de identidad (ver docs/adr/0006).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS unaccent;

-- Búsqueda de texto en español que ignora tildes.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'es_unaccent') THEN
        CREATE TEXT SEARCH CONFIGURATION es_unaccent (COPY = spanish);
        ALTER TEXT SEARCH CONFIGURATION es_unaccent
            ALTER MAPPING FOR hword, hword_part, word WITH unaccent, spanish_stem;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS documents (
    doc_id         text PRIMARY KEY,
    title          text NOT NULL,
    department     text NOT NULL,
    classification text NOT NULL CHECK (classification IN ('publico', 'interno', 'confidencial', 'restringido')),
    -- Sin roles no hay acceso: la base rechaza una lista vacía.
    allowed_roles  text[] NOT NULL CHECK (cardinality(allowed_roles) > 0),
    source_path    text NOT NULL,
    -- Huella de lo que se vectorizó: si no cambia, la sincronización no recalcula embeddings.
    content_hash   text NOT NULL,
    flags          text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id      text PRIMARY KEY,
    doc_id        text NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    ordinal       int NOT NULL,
    title         text NOT NULL,
    section       text NOT NULL,
    content       text NOT NULL,
    -- Copia de documents.allowed_roles mantenida por triggers (permite filtrar sin JOIN).
    allowed_roles text[] NOT NULL DEFAULT '{}',
    embedding     vector(384) NOT NULL,
    search        tsvector GENERATED ALWAYS AS
                  (to_tsvector('es_unaccent', title || ' ' || section || ' ' || content)) STORED
);

CREATE INDEX IF NOT EXISTS chunks_search_idx ON chunks USING gin (search);
CREATE INDEX IF NOT EXISTS chunks_roles_idx ON chunks USING gin (allowed_roles);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS audit_log (
    id            bigserial PRIMARY KEY,
    at            timestamptz NOT NULL DEFAULT now(),
    user_id       text NOT NULL,
    roles         text[] NOT NULL,
    channel       text NOT NULL,
    question      text NOT NULL,
    retrieved     text[] NOT NULL,
    cited         text[] NOT NULL,
    abstained     boolean NOT NULL,
    cached        boolean NOT NULL,
    provider      text NOT NULL,
    latency_ms    int NOT NULL,
    input_tokens  int NOT NULL,
    output_tokens int NOT NULL,
    cost_usd      numeric(12, 6) NOT NULL
);
-- `ask` (pregunta), `search` (fragmentos) o `list` (catálogo; en `retrieved` van ids de documento).
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS action text NOT NULL DEFAULT 'ask';
-- La petición falló después de recuperar: `retrieved` puede haber llegado al modelo igualmente.
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS failed boolean NOT NULL DEFAULT false;

-- Revocación inmediata: se rechazan los tokens emitidos antes de esta marca, aunque no hayan vencido.
CREATE TABLE IF NOT EXISTS token_revocations (
    identity       text PRIMARY KEY,
    revoked_before timestamptz NOT NULL
);

-- Versión del índice: cualquier cambio de contenido o de permisos invalida las cachés.
CREATE TABLE IF NOT EXISTS index_version (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    version  bigint NOT NULL
);
INSERT INTO index_version (version) VALUES (1) ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION bump_index_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE index_version SET version = version + 1;
    RETURN NULL;
END $$;

CREATE OR REPLACE TRIGGER documents_version_trg
    AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON documents
    FOR EACH STATEMENT EXECUTE FUNCTION bump_index_version();

CREATE OR REPLACE TRIGGER chunks_version_trg
    AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON chunks
    FOR EACH STATEMENT EXECUTE FUNCTION bump_index_version();

-- Los permisos de un fragmento siempre son los de su documento, escriba quien escriba.
CREATE OR REPLACE FUNCTION chunks_inherit_acl() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    SELECT allowed_roles INTO NEW.allowed_roles FROM documents WHERE doc_id = NEW.doc_id;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER chunks_inherit_acl_trg
    BEFORE INSERT OR UPDATE ON chunks
    FOR EACH ROW EXECUTE FUNCTION chunks_inherit_acl();

-- Revocar o conceder acceso surte efecto al instante, sin volver a generar embeddings.
CREATE OR REPLACE FUNCTION documents_propagate_acl() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE chunks SET allowed_roles = NEW.allowed_roles WHERE doc_id = NEW.doc_id;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER documents_propagate_acl_trg
    AFTER UPDATE OF allowed_roles ON documents
    FOR EACH ROW EXECUTE FUNCTION documents_propagate_acl();

-- La aplicación declara los roles del token ya verificado, solo durante la transacción.
-- Sin roles declarados la lista queda vacía y no se ve ninguna fila.
CREATE OR REPLACE FUNCTION rag_current_roles() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(string_to_array(nullif(current_setting('rag.roles', true), ''), ','), '{}'::text[])
$$;

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS documents_read ON documents;
CREATE POLICY documents_read ON documents FOR SELECT TO rag_app
    USING (allowed_roles && (SELECT rag_current_roles()));

DROP POLICY IF EXISTS chunks_read ON chunks;
CREATE POLICY chunks_read ON chunks FOR SELECT TO rag_app
    USING (allowed_roles && (SELECT rag_current_roles()));

-- Mínimo privilegio: solo lectura, y la auditoría es solo de escritura.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM rag_app;
GRANT USAGE ON SCHEMA public TO rag_app;
GRANT SELECT ON documents, chunks, token_revocations, index_version TO rag_app;
GRANT INSERT ON audit_log TO rag_app;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO rag_app;
