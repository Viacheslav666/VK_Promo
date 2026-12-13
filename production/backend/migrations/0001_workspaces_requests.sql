-- Apply once to a new database with a separate migration owner authorized to
-- create a cluster role. No password, user, public network or provider setup.
BEGIN;

CREATE ROLE vk_promo_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
CREATE SCHEMA vk_promo;
REVOKE ALL ON SCHEMA vk_promo FROM PUBLIC;
GRANT USAGE ON SCHEMA vk_promo TO vk_promo_runtime;

CREATE TABLE vk_promo.workspaces (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 160)
);

CREATE TABLE vk_promo.workspace_members (
    workspace_id uuid NOT NULL REFERENCES vk_promo.workspaces(id),
    user_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('owner', 'manager', 'viewer')),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE UNIQUE INDEX one_workspace_owner ON vk_promo.workspace_members(workspace_id) WHERE role = 'owner';

CREATE TABLE vk_promo.promotion_requests (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES vk_promo.workspaces(id),
    created_by uuid NOT NULL,
    canonical_post_id text NOT NULL CHECK (canonical_post_id ~ '^wall-[1-9][0-9]{0,18}_[1-9][0-9]{0,18}$'),
    budget_minor integer NOT NULL CHECK (budget_minor BETWEEN 10000 AND 10000000),
    currency text NOT NULL DEFAULT 'RUB' CHECK (currency = 'RUB'),
    status text NOT NULL DEFAULT 'awaiting_payment' CHECK (status IN (
        'awaiting_payment', 'submitted', 'reviewing', 'approved', 'launching', 'active',
        'stop_requested', 'reconciling', 'needs_review', 'completed', 'canceled', 'rejected'
    )),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (workspace_id, id)
);
CREATE UNIQUE INDEX one_open_request_per_workspace_post
    ON vk_promo.promotion_requests(workspace_id, canonical_post_id)
    WHERE status NOT IN ('completed', 'canceled', 'rejected');

CREATE TABLE vk_promo.request_idempotency (
    workspace_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    key text NOT NULL CHECK (key ~ '^[A-Za-z0-9_.:-]{16,128}$'),
    request_hash text NOT NULL CHECK (request_hash ~ '^[a-f0-9]{64}$'),
    request_id uuid NOT NULL,
    response jsonb NOT NULL CHECK (jsonb_typeof(response) = 'object'),
    PRIMARY KEY (workspace_id, actor_id, key),
    FOREIGN KEY (workspace_id, request_id) REFERENCES vk_promo.promotion_requests(workspace_id, id)
);

CREATE TABLE vk_promo.request_events (
    workspace_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_version integer NOT NULL CHECK (request_version >= 1),
    actor_id uuid NOT NULL,
    event_type text NOT NULL,
    to_status text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (workspace_id, request_id, request_version),
    FOREIGN KEY (workspace_id, request_id) REFERENCES vk_promo.promotion_requests(workspace_id, id)
);

ALTER TABLE vk_promo.request_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.request_events FORCE ROW LEVEL SECURITY;

ALTER TABLE vk_promo.workspace_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.workspace_members FORCE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.promotion_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.promotion_requests FORCE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.request_idempotency ENABLE ROW LEVEL SECURITY;
ALTER TABLE vk_promo.request_idempotency FORCE ROW LEVEL SECURITY;

CREATE POLICY own_membership ON vk_promo.workspace_members FOR SELECT TO vk_promo_runtime
    USING (
        workspace_id = NULLIF(current_setting('vk_promo.workspace_id', true), '')::uuid
        AND user_id = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
    );

CREATE POLICY member_read_requests ON vk_promo.promotion_requests FOR SELECT TO vk_promo_runtime
    USING (
        EXISTS (SELECT 1 FROM vk_promo.workspace_members m WHERE m.workspace_id = promotion_requests.workspace_id)
    );

CREATE POLICY writer_insert_requests ON vk_promo.promotion_requests FOR INSERT TO vk_promo_runtime
    WITH CHECK (
        created_by = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
        AND status = 'awaiting_payment' AND version = 1
        AND EXISTS (SELECT 1 FROM vk_promo.workspace_members m
                    WHERE m.workspace_id = promotion_requests.workspace_id AND m.role IN ('owner', 'manager'))
    );

CREATE POLICY writer_read_idempotency ON vk_promo.request_idempotency FOR SELECT TO vk_promo_runtime
    USING (
        actor_id = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
        AND EXISTS (SELECT 1 FROM vk_promo.workspace_members m
                    WHERE m.workspace_id = request_idempotency.workspace_id AND m.role IN ('owner', 'manager'))
    );

CREATE POLICY writer_insert_idempotency ON vk_promo.request_idempotency FOR INSERT TO vk_promo_runtime
    WITH CHECK (
        actor_id = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
        AND EXISTS (SELECT 1 FROM vk_promo.workspace_members m
                    WHERE m.workspace_id = request_idempotency.workspace_id AND m.role IN ('owner', 'manager'))
    );

CREATE POLICY member_read_request_events ON vk_promo.request_events FOR SELECT TO vk_promo_runtime
    USING (
        EXISTS (SELECT 1 FROM vk_promo.workspace_members m WHERE m.workspace_id = request_events.workspace_id)
    );

CREATE POLICY writer_insert_initial_event ON vk_promo.request_events FOR INSERT TO vk_promo_runtime
    WITH CHECK (
        actor_id = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
        AND request_version = 1 AND event_type = 'created' AND to_status = 'awaiting_payment'
        AND EXISTS (SELECT 1 FROM vk_promo.workspace_members m
                    WHERE m.workspace_id = request_events.workspace_id AND m.role IN ('owner', 'manager'))
        AND EXISTS (SELECT 1 FROM vk_promo.promotion_requests r
                    WHERE r.workspace_id = request_events.workspace_id AND r.id = request_events.request_id
                      AND r.created_by = request_events.actor_id AND r.created_at = request_events.created_at)
    );

CREATE FUNCTION vk_promo.record_request_created() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, pg_temp
    AS $$
BEGIN
    INSERT INTO vk_promo.request_events
        (workspace_id, request_id, request_version, actor_id, event_type, to_status, created_at)
        VALUES (NEW.workspace_id, NEW.id, NEW.version, NEW.created_by, 'created', NEW.status, NEW.created_at);
    RETURN NULL;
END;
$$;
REVOKE EXECUTE ON FUNCTION vk_promo.record_request_created() FROM PUBLIC;
CREATE TRIGGER record_request_created
    AFTER INSERT ON vk_promo.promotion_requests
    FOR EACH ROW EXECUTE FUNCTION vk_promo.record_request_created();

GRANT SELECT, INSERT ON vk_promo.request_events TO vk_promo_runtime;
GRANT SELECT ON vk_promo.workspace_members TO vk_promo_runtime;
GRANT SELECT ON vk_promo.promotion_requests TO vk_promo_runtime;
GRANT INSERT (id, workspace_id, created_by, canonical_post_id, budget_minor) ON vk_promo.promotion_requests TO vk_promo_runtime;
GRANT SELECT, INSERT ON vk_promo.request_idempotency TO vk_promo_runtime;
COMMIT;
