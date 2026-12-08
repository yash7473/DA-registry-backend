-- Staff register: approval of a change to a staff member (AWE).
--
-- A change to a development agent is applied without an approval in the
-- registry, because DA Services approves it first (20_approval_stage.sql:
-- both stages of registry.change_request.da are skipped). No other system
-- approves a change to a staff member, so the Staff register has a policy of
-- its own, registry.change_request.staff, with two stages that are not
-- skipped: First approval, then Second approval, each completed by any one of
-- its approvers (mode 'any-n', one decision).
--
-- Two different people approve a change: Stage 1 = alex.carter, Stage 2 =
-- nina.patel. Unlike a registration (30_approver_rule.sql), admin is on
-- neither stage, so no one person can carry a change through alone. These two
-- are the platform's example users and make the workflow testable on a fresh
-- stack; they are not an environment's approvers. An environment's approvers
-- are configured in the AWE admin portal, and what is configured there is
-- kept: the two rules below are added only to a stage that has no approver
-- yet, and are never written again.
--
-- The policy also sets forbid_self_approval and forbid_repeat_approvers. With
-- user rules they do not bite in this AWE version (it compares an approver's
-- username with the requester's subject id and with the display name on a
-- decision), so the separate approvers above are what keeps it to two people.
--
-- Registering a staff member (web form or file import) still uses
-- registry.intake_form.da: the same two stages as a development agent.
-- The Staff register names this policy in meta_data/zz-staff/10_staff_register.sql.
-- Ids: policy ...4a40, stages ...4a41 / ...4a42, approver rules ...4a43 and ...4a45.
WITH v("id","policy_key","version","name","description","status","artifact_type",
       "created_by","forbid_self_approval","forbid_repeat_approvers") AS (VALUES
    ('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a40', 'registry.change_request.staff', 1, 'Approval of staff changes', NULL::text, 'active', 'registry.change_request', 'seed', TRUE, TRUE)
),
inserted AS (
    INSERT INTO "public"."approval_policy" (
        "id", "policy_key", "version", "name", "description", "status", "artifact_type",
        "created_by", "forbid_self_approval", "forbid_repeat_approvers", "created_at", "updated_at"
    )
    SELECT v."id", v."policy_key", v."version", v."name", v."description", v."status",
           v."artifact_type", v."created_by", v."forbid_self_approval",
           v."forbid_repeat_approvers", NOW(), NOW()
    FROM v
    ON CONFLICT DO NOTHING
)
UPDATE "public"."approval_policy" p
SET "name"                    = v."name",
    "description"             = v."description",
    "artifact_type"           = v."artifact_type",
    "forbid_self_approval"    = v."forbid_self_approval",
    "forbid_repeat_approvers" = v."forbid_repeat_approvers",
    "updated_at"              = NOW()
FROM v
WHERE p."id" = v."id"
  AND (p."name", p."description", p."artifact_type", p."forbid_self_approval", p."forbid_repeat_approvers")
      IS DISTINCT FROM
      (v."name", v."description", v."artifact_type", v."forbid_self_approval", v."forbid_repeat_approvers");

INSERT INTO "public"."approval_stage" (
    "id", "policy_id", "stage_order", "name", "mode", "mode_value", "sla_hours",
    "parallel_group", "skip_if", "on_empty", "on_breach", "escalation_rules_json",
    "created_at", "updated_at"
)
SELECT v."id", v."policy_id", v."stage_order"::int, v."name", v."mode",
       v."mode_value"::int, v."sla_hours"::int, v."parallel_group"::int,
       v."skip_if"::json, v."on_empty", v."on_breach",
       v."escalation_rules_json"::json, v."created_at"::timestamptz, v."updated_at"::timestamptz
FROM (VALUES
    ('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a41', '7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a40', 1, 'First approval', 'any-n', 1, NULL, NULL, 'null', 'block', NULL, 'null', NOW(), NOW()),
    ('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a42', '7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a40', 2, 'Second approval', 'any-n', 1, NULL, NULL, 'null', 'block', NULL, 'null', NOW(), NOW())
) AS v("id","policy_id","stage_order","name","mode","mode_value","sla_hours",
        "parallel_group","skip_if","on_empty","on_breach","escalation_rules_json",
        "created_at","updated_at")
WHERE EXISTS (SELECT 1 FROM "public"."approval_policy" p WHERE p.id = v."policy_id")
ON CONFLICT ("id") DO UPDATE SET
    "name"       = EXCLUDED."name",
    "mode"       = EXCLUDED."mode",
    "mode_value" = EXCLUDED."mode_value",
    "skip_if"    = EXCLUDED."skip_if",
    "updated_at" = NOW();

INSERT INTO "public"."approver_rule" (
    "id", "stage_id", "rule_type", "rule_value", "kind", "required", "created_at", "updated_at"
)
SELECT v."id", v."stage_id", v."rule_type", v."rule_value"::json, v."kind",
       v."required"::boolean, v."created_at"::timestamptz, v."updated_at"::timestamptz
FROM (VALUES
    ('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a43', '7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a41', 'user', '{"user_id": "alex.carter"}', 'approver', 'FALSE', NOW(), NOW()),
    ('7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a45', '7a2d3e9f-5b8c-4d4f-8e3a-9c6b2f8d4a42', 'user', '{"user_id": "nina.patel"}', 'approver', 'FALSE', NOW(), NOW())
) AS v("id","stage_id","rule_type","rule_value","kind","required","created_at","updated_at")
WHERE EXISTS (SELECT 1 FROM "public"."approval_stage" s WHERE s.id = v."stage_id")
  -- only a stage that has no approver yet: an environment's own approvers are not added to or replaced
  AND NOT EXISTS (SELECT 1 FROM "public"."approver_rule" r WHERE r."stage_id" = v."stage_id")
ON CONFLICT ("id") DO NOTHING;
