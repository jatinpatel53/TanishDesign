"""Lead management.

leads: an enquiry for a solar system, from first contact until it is won or lost. Numbered per
    organization (LD-0001). Holds what the person asked for (size, monthly bill, roof) so the
    first call is useful, the stage in the sales pipeline, who owns it, and when to follow up.
    A won lead can be converted: it then points at the customer, site and project made from it
    (composite foreign keys keep them inside the same organization).
lead_activities: the history of a lead: calls, WhatsApp messages, meetings, site visits and notes
    written by people, and stage, owner and follow-up changes recorded by the app. Append-only
    (trigger); they go when their lead is deleted.
lead_capture: one row per organization for its public enquiry form (/enquire/<form_key>). The key
    is a public identifier, not a secret: rotating it retires old links.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-03
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE leads (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            number INTEGER NOT NULL CHECK (number > 0),
            name TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            company TEXT CHECK (length(company) <= 200),
            phone TEXT CHECK (length(phone) <= 40),
            email CITEXT CHECK (length(email) <= 320),
            address TEXT CHECK (length(address) <= 500),
            city TEXT CHECK (length(city) <= 100),
            region TEXT CHECK (length(region) <= 100),
            postal_code TEXT CHECK (length(postal_code) <= 20),
            customer_type TEXT NOT NULL DEFAULT 'residential'
                CHECK (customer_type IN
                    ('residential','commercial','industrial','institutional','government')),
            source TEXT NOT NULL DEFAULT 'other'
                CHECK (source IN ('web_form','website','referral','walk_in','phone_call',
                    'whatsapp','social_media','advertisement','exhibition','partner',
                    'existing_customer','other')),
            source_detail TEXT CHECK (length(source_detail) <= 200),
            system_type TEXT CHECK (system_type IN ('grid_tied','hybrid','off_grid')),
            capacity_kwp NUMERIC(12,3) CHECK (capacity_kwp > 0),
            monthly_bill NUMERIC(14,2) CHECK (monthly_bill >= 0),
            monthly_consumption_kwh NUMERIC(14,3) CHECK (monthly_consumption_kwh >= 0),
            roof_type TEXT CHECK (roof_type IN
                ('rcc_flat','metal_sheet','tiled','asbestos','ground','carport','other')),
            estimated_value NUMERIC(14,2) CHECK (estimated_value >= 0),
            requirement TEXT CHECK (length(requirement) <= 4000),
            stage TEXT NOT NULL DEFAULT 'new'
                CHECK (stage IN ('new','contacted','site_visit','proposal','negotiation',
                    'won','lost')),
            priority TEXT NOT NULL DEFAULT 'warm' CHECK (priority IN ('hot','warm','cold')),
            lost_reason TEXT CHECK (length(lost_reason) <= 500),
            assigned_to UUID REFERENCES users(id) ON DELETE RESTRICT,
            next_follow_up_at TIMESTAMPTZ,
            last_contacted_at TIMESTAMPTZ,
            closed_at TIMESTAMPTZ,
            customer_id UUID,
            site_id UUID,
            project_id UUID,
            converted_at TIMESTAMPTZ,
            source_ip INET,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            CONSTRAINT uq_leads_number UNIQUE (organization_id, number),
            CONSTRAINT ck_leads_lost_reason CHECK (stage <> 'lost' OR lost_reason IS NOT NULL),
            CONSTRAINT ck_leads_closed CHECK ((stage IN ('won','lost')) = (closed_at IS NOT NULL)),
            CONSTRAINT ck_leads_converted CHECK ((customer_id IS NULL) = (converted_at IS NULL)),
            FOREIGN KEY (customer_id, organization_id)
                REFERENCES customers(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (site_id, organization_id)
                REFERENCES sites(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT
        );
        CREATE INDEX ix_leads_org_stage ON leads(organization_id, stage, number DESC);
        CREATE INDEX ix_leads_org_follow_up ON leads(organization_id, next_follow_up_at)
            WHERE stage NOT IN ('won','lost');
        CREATE INDEX ix_leads_org_assigned ON leads(organization_id, assigned_to);
        CREATE INDEX ix_leads_org_phone ON leads(organization_id, phone);
        CREATE INDEX ix_leads_org_email ON leads(organization_id, email);
        CREATE INDEX ix_leads_web_form_ip ON leads(source_ip, created_at)
            WHERE source_ip IS NOT NULL;
        CREATE TRIGGER trg_leads_updated BEFORE UPDATE ON leads
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE lead_activities (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            lead_id UUID NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN
                ('note','call','whatsapp','email','meeting','site_visit',
                 'created','enquired_again','stage_changed','assigned','follow_up_set',
                 'converted')),
            body TEXT CHECK (length(body) <= 4000),
            details JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            FOREIGN KEY (lead_id, organization_id)
                REFERENCES leads(id, organization_id) ON DELETE CASCADE
        );
        CREATE INDEX ix_lead_activities_lead ON lead_activities(lead_id, created_at DESC);

        CREATE FUNCTION guard_lead_activity() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'lead activities never change'
                USING ERRCODE = 'check_violation';
        END $$;
        CREATE TRIGGER trg_guard_lead_activity BEFORE UPDATE ON lead_activities
            FOR EACH ROW EXECUTE FUNCTION guard_lead_activity();

        CREATE TABLE lead_capture (
            organization_id UUID PRIMARY KEY REFERENCES organizations(id) ON DELETE RESTRICT,
            form_key TEXT NOT NULL UNIQUE CHECK (form_key ~ '^[A-Za-z0-9_-]{16,64}$'),
            enabled BOOLEAN NOT NULL DEFAULT false,
            intro TEXT CHECK (length(intro) <= 1000),
            assign_to UUID REFERENCES users(id) ON DELETE RESTRICT,
            updated_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TRIGGER trg_lead_capture_updated BEFORE UPDATE ON lead_capture
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE lead_capture;
        DROP TABLE lead_activities;
        DROP FUNCTION guard_lead_activity();
        DROP TABLE leads;
        """
    )
