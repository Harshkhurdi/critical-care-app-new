"""Add tender_bid_tracking table for operator bid pipeline management."""

from alembic import op

revision = "0041_bid_pipeline_tracking"
down_revision = "0040_captcha_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE tender_bid_tracking (
            tender_id uuid PRIMARY KEY REFERENCES tenders(id) ON DELETE CASCADE,
            pipeline_stage text NOT NULL DEFAULT 'none'
                CHECK (pipeline_stage IN (
                    'none',
                    'shortlisted',
                    'preparing_docs',
                    'submitted',
                    'won',
                    'lost',
                    'no_bid'
                )),
            emd_amount_inr numeric(14, 2) CHECK (emd_amount_inr IS NULL OR emd_amount_inr >= 0),
            emd_exempt boolean NOT NULL DEFAULT false,
            estimated_value_inr numeric(14, 2) CHECK (estimated_value_inr IS NULL OR estimated_value_inr >= 0),
            quoted_value_inr numeric(14, 2) CHECK (quoted_value_inr IS NULL OR quoted_value_inr >= 0),
            pre_bid_meeting_at timestamptz,
            pre_bid_location text,
            assigned_owner text,
            internal_notes text,
            costing_notes text,
            checklist_json jsonb NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(checklist_json) = 'object'),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE INDEX idx_tender_bid_tracking_stage
            ON tender_bid_tracking(pipeline_stage);

        CREATE INDEX idx_tender_bid_tracking_pre_bid
            ON tender_bid_tracking(pre_bid_meeting_at)
            WHERE pre_bid_meeting_at IS NOT NULL;
        """
    )


def downgrade():
    op.execute("DROP TABLE IF EXISTS tender_bid_tracking;")
