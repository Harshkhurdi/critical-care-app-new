"""Add HMSCL rate-contract table and comprehensive/regional scan schedule support."""

from alembic import op

revision = "0039_rate_contracts_schedule"
down_revision = "0038_phase12_new_sources"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE hmscl_rate_contracts (
            id text PRIMARY KEY,
            sr_no integer NOT NULL,
            item_name text NOT NULL,
            rc_number text NOT NULL,
            underlying_tender_ref text,
            underlying_tender_code text,
            rc_fiscal_year text,
            rc_revision_kind text,
            vendor text NOT NULL,
            approved_price double precision,
            approved_price_text text NOT NULL DEFAULT '',
            currency text NOT NULL DEFAULT 'INR',
            unit text,
            valid_from date,
            valid_to date,
            valid_from_text text NOT NULL DEFAULT '',
            valid_till_text text NOT NULL DEFAULT '',
            tracked_categories text[] NOT NULL DEFAULT ARRAY[]::text[],
            region_key text NOT NULL DEFAULT 'haryana',
            source_url text NOT NULL,
            fetched_at timestamp with time zone NOT NULL DEFAULT now(),
            CONSTRAINT hmscl_rate_contracts_url_check CHECK (source_url ~ '^https?://')
        );

        CREATE INDEX hmscl_rate_contracts_vendor_idx
            ON hmscl_rate_contracts (lower(vendor));

        CREATE INDEX hmscl_rate_contracts_valid_to_idx
            ON hmscl_rate_contracts (valid_to);

        ALTER TABLE local_scan_schedule
            DROP CONSTRAINT IF EXISTS local_scan_schedule_mode_check;

        ALTER TABLE local_scan_schedule
            ADD CONSTRAINT local_scan_schedule_mode_check
            CHECK (mode = ANY (ARRAY['quick'::text, 'deep'::text, 'comprehensive'::text]));

        ALTER TABLE local_scan_schedule
            ADD COLUMN regions text[];

        ALTER TABLE local_scan_schedule
            ADD CONSTRAINT local_scan_schedule_regions_check
            CHECK (
                regions IS NULL
                OR (
                    mode = 'comprehensive'::text
                    AND cardinality(regions) BETWEEN 1 AND 6
                    AND regions <@ ARRAY[
                        'punjab'::text,
                        'chandigarh'::text,
                        'himachal-pradesh'::text,
                        'jammu-and-kashmir'::text,
                        'haryana'::text,
                        'uttarakhand'::text
                    ]
                )
            );
        """
    )


def downgrade():
    op.execute(
        """
        ALTER TABLE local_scan_schedule
            DROP CONSTRAINT IF EXISTS local_scan_schedule_regions_check;

        UPDATE local_scan_schedule
        SET mode = 'deep', regions = NULL
        WHERE mode = 'comprehensive';

        ALTER TABLE local_scan_schedule
            DROP COLUMN IF EXISTS regions;

        ALTER TABLE local_scan_schedule
            DROP CONSTRAINT IF EXISTS local_scan_schedule_mode_check;

        ALTER TABLE local_scan_schedule
            ADD CONSTRAINT local_scan_schedule_mode_check
            CHECK (mode = ANY (ARRAY['quick'::text, 'deep'::text]));

        DROP TABLE IF EXISTS hmscl_rate_contracts;
        """
    )
