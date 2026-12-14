BEGIN;
ALTER TABLE vk_promo.promotion_requests
    ADD COLUMN starts_at timestamptz,
    ADD COLUMN ends_at timestamptz,
    ADD COLUMN authority_confirmed boolean,
    ADD COLUMN comment text,
    ADD CONSTRAINT accepted_request_payload CHECK (
        (starts_at IS NULL AND ends_at IS NULL AND authority_confirmed IS NULL AND comment IS NULL)
        OR
        (starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at
         AND authority_confirmed IS TRUE AND (comment IS NULL OR char_length(comment) BETWEEN 1 AND 500))
    );

-- Existing rows remain distinguishable and are never backfilled with guessed data.
ALTER POLICY writer_insert_requests ON vk_promo.promotion_requests
    WITH CHECK (
        created_by = NULLIF(current_setting('vk_promo.actor_id', true), '')::uuid
        AND status = 'awaiting_payment' AND version = 1
        AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND authority_confirmed IS TRUE
        AND EXISTS (SELECT 1 FROM vk_promo.workspace_members m
                    WHERE m.workspace_id = promotion_requests.workspace_id AND m.role IN ('owner', 'manager'))
    );
GRANT INSERT (starts_at, ends_at, authority_confirmed, comment)
    ON vk_promo.promotion_requests TO vk_promo_runtime;
COMMIT;
