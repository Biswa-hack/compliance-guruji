-- PostgreSQL Row-Level Security (RLS) policies for strict multi-tenant isolation.
-- Run after initial table creation when deploying with PostgreSQL 16.
-- Application middleware sets:
--   SET LOCAL app.current_tenant_id = '<tenant_id>';
--   SET LOCAL app.is_super_admin = 'true' | 'false';

DO $$
DECLARE
    tbl TEXT;
    tenant_tables TEXT[] := ARRAY[
        'groups',
        'companies',
        'branches',
        'user_invitations',
        'tenant_compliance_subscriptions',
        'compliance_tasks',
        'task_assignments',
        'task_documents',
        'email_logs',
        'auditor_passes',
        'tenant_services',
        'rpt_entity_profiles',
        'rpt_related_parties',
        'rpt_approval_levels',
        'rpt_approvals',
        'rpt_approval_steps',
        'rpt_actual_transactions',
        'rpt_non_compliances',
        'rpt_disclosures',
        'rpt_documents'
    ];
BEGIN
    FOREACH tbl IN ARRAY tenant_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation_policy ON %I;', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_isolation_policy ON %I
             USING (
                 current_setting(''app.is_super_admin'', true) = ''true''
                 OR tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::INTEGER
             )
             WITH CHECK (
                 current_setting(''app.is_super_admin'', true) = ''true''
                 OR tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::INTEGER
             );',
            tbl
        );
    END LOOP;
END $$;

-- Mixed global + tenant tables (NULL tenant_id indicates global/system record)
ALTER TABLE compliance_categories ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS category_isolation_policy ON compliance_categories;
CREATE POLICY category_isolation_policy ON compliance_categories
    USING (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id IS NULL
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    )
    WITH CHECK (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    );

ALTER TABLE compliances ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS compliance_isolation_policy ON compliances;
CREATE POLICY compliance_isolation_policy ON compliances
    USING (
        current_setting('app.is_super_admin', true) = 'true'
        OR is_system = TRUE
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    )
    WITH CHECK (
        current_setting('app.is_super_admin', true) = 'true'
        OR (is_system = FALSE AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER)
    );

ALTER TABLE holidays ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS holiday_isolation_policy ON holidays;
CREATE POLICY holiday_isolation_policy ON holidays
    USING (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id IS NULL
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    )
    WITH CHECK (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    );

ALTER TABLE rpt_categories ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rpt_category_isolation_policy ON rpt_categories;
CREATE POLICY rpt_category_isolation_policy ON rpt_categories
    USING (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id IS NULL
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    )
    WITH CHECK (
        current_setting('app.is_super_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::INTEGER
    );

-- =============================================================================
-- Tamper-Evident Append-Only Audit Trail & No-Delete Enforcement Triggers
-- =============================================================================

CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Audit logs are immutable and cannot be modified or deleted.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();

CREATE OR REPLACE FUNCTION prevent_hard_delete()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Records in table % cannot be deleted; hide or archive them instead.', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE
    tbl TEXT;
    protected_tables TEXT[] := ARRAY[
        'tenants', 'users', 'user_invitations', 'password_reset_tokens',
        'groups', 'companies', 'branches',
        'compliance_categories', 'compliances', 'tenant_compliance_subscriptions',
        'compliance_tasks', 'task_assignments', 'task_documents',
        'email_logs', 'holidays', 'auditor_passes',
        'platform_services', 'tenant_services',
        'rpt_entity_profiles', 'rpt_categories', 'related_parties',
        'rpt_approval_levels', 'rpt_approvals', 'rpt_approval_steps',
        'rpt_actual_transactions', 'rpt_non_compliances', 'rpt_disclosures', 'rpt_documents',
        'consultancy_settings', 'consultancy_categories', 'consultancy_services',
        'consultancy_coupons', 'consultancy_orders', 'consultancy_order_items', 'consultancy_order_events'
    ];
BEGIN
    FOREACH tbl IN ARRAY protected_tables LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_%I_no_delete ON %I;', tbl, tbl);
        EXECUTE format(
            'CREATE TRIGGER trg_%I_no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_hard_delete();',
            tbl, tbl
        );
    END LOOP;
END $$;
