"""Add interactive CAPTCHA session bootstrap & retry columns to scan_assistance."""

from alembic import op

revision = "0040_captcha_sessions"
down_revision = "0039_rate_contracts_schedule"  # Chained onto Agent 1's 0039_rate_contracts_and_schedule.py
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        ALTER TABLE scan_assistance
            ADD COLUMN session_state text NOT NULL DEFAULT 'open'
                CHECK (session_state IN (
                    'open',
                    'bootstrapping',
                    'awaiting_captcha',
                    'retrying',
                    'resolved',
                    'retry_failed',
                    'captcha_rejected',
                    'browser_unavailable'
                )),
            ADD COLUMN session_message text,
            ADD COLUMN session_updated_at timestamptz,
            ADD COLUMN entry_url text,
            ADD COLUMN target_context jsonb NOT NULL DEFAULT '{}'::jsonb;

        UPDATE scan_assistance a
        SET
            entry_url = CASE a.source_key
                WHEN 'punjab-eproc' THEN 'https://eproc.punjab.gov.in/'
                WHEN 'uttarakhand-etenders' THEN 'https://uktenders.gov.in/'
                WHEN 'defence-eproc' THEN 'https://defproc.gov.in/nicgep/app'
                WHEN 'cppp' THEN 'https://eprocure.gov.in/eprocure/app'
                WHEN 'cppp-epublish' THEN 'https://eprocure.gov.in/epublish/app'
                WHEN 'hp-etenders' THEN 'https://hptenders.gov.in/nicgep/app'
                WHEN 'haryana-etenders' THEN 'https://etenders.hry.nic.in/nicgep/app'
                WHEN 'jk-etenders' THEN 'https://jktenders.gov.in/nicgep/app'
                WHEN 'chandigarh-etenders' THEN 'https://etenders.chd.nic.in/nicgep/app'
                ELSE split_part(coalesce(s.url, p.url, ''), '?', 1)
            END,
            target_context = CASE
                WHEN a.target_context = '{}'::jsonb THEN
                    jsonb_strip_nulls(jsonb_build_object(
                        'page_key', a.page_key,
                        'page_number', p.page_number,
                        'target_kind', CASE
                            WHEN a.page_key LIKE 'organisation:%' THEN 'organisation'
                            WHEN a.page_key LIKE 'closing-today:%' THEN 'closing_today'
                            WHEN a.page_key LIKE 'closing-week:%' THEN 'closing_week'
                            WHEN a.page_key = 'latest-home' THEN 'latest_home'
                            ELSE 'search'
                        END,
                        'organisation_key', CASE
                            WHEN a.page_key LIKE 'organisation:%' THEN substr(a.page_key, 14)
                            ELSE NULL
                        END,
                        'description', a.reason
                    ))
                ELSE a.target_context
            END,
            session_state = CASE WHEN a.status = 'resolved' THEN 'resolved' ELSE a.session_state END,
            session_updated_at = COALESCE(a.session_updated_at, a.updated_at)
        FROM scan_pages p
        JOIN sources s ON s.key = p.source_key
        WHERE p.scan_id = a.scan_id
          AND p.source_key = a.source_key
          AND p.page_key = a.page_key;
        """
    )


def downgrade():
    op.execute(
        """
        ALTER TABLE scan_assistance
            DROP COLUMN IF EXISTS target_context,
            DROP COLUMN IF EXISTS entry_url,
            DROP COLUMN IF EXISTS session_updated_at,
            DROP COLUMN IF EXISTS session_message,
            DROP COLUMN IF EXISTS session_state;
        """
    )
