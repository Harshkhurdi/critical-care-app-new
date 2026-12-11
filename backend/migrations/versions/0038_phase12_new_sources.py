"""Register Phase 12 newly automated institutional sources and enable AIIMS Jammu."""

from alembic import op

revision = "0038_phase12_new_sources"
down_revision = "0037_hll_listing_verification"
branch_labels = None
depends_on = None

NEW_SOURCES = [
    (
        "hites",
        "HLL Infra Tech Services Limited (HITES)",
        None,
        "https://hllhites.com/tenders/",
        "partial",
        "Public HITES JSON tender API (api.hllhites.com) and first-party tender PDFs.",
    ),
    (
        "aims-mohali",
        "Dr. B.R. Ambedkar State Institute of Medical Sciences, Mohali",
        "punjab",
        "https://aimsmohali.punjab.gov.in/en/tenders/",
        "partial",
        "Public AIMS Mohali tender table and first-party PDF notices.",
    ),
    (
        "aimss",
        "Atal Institute of Medical Super Specialities, Chamiana",
        "himachal-pradesh",
        "https://aimsschamiana.edu.in/tender.php",
        "partial",
        "Public AIMSS Chamiana tender cards and first-party PDF notices.",
    ),
    (
        "rpgmc-tanda",
        "Dr. Rajendra Prasad Government Medical College, Tanda",
        "himachal-pradesh",
        "https://rpgmc.ac.in/tenders/",
        "partial",
        "Public RPGMC Tanda tender register and first-party PDF notices.",
    ),
    (
        "aiims-jammu",
        "AIIMS Jammu",
        "jammu-and-kashmir",
        "https://www.aiimsjammu.edu.in/tenders-new/",
        "partial",
        "Public AIIMS Jammu tenders, quotations, and archive register (robots-permitted).",
    ),
]


def upgrade():
    for key, name, region, url, status, detail in NEW_SOURCES:
        region_sql = f"'{region}'" if region else "NULL"
        op.execute(
            f"""
            INSERT INTO sources(key, name, region, url, status, detail)
            SELECT '{key}', '{name}', {region_sql}, '{url}', '{status}', '{detail}'
            WHERE EXISTS (SELECT 1 FROM sources)
            ON CONFLICT (key) DO UPDATE
            SET region = COALESCE(sources.region, EXCLUDED.region),
                url = EXCLUDED.url,
                status = EXCLUDED.status,
                detail = EXCLUDED.detail
            """
        )


def downgrade():
    op.execute(
        """
        UPDATE sources
        SET status = 'manual_only',
            detail = 'Dr. RPGMC Tanda reverted to manual_only by 0038 downgrade.'
        WHERE key = 'rpgmc-tanda';

        UPDATE sources
        SET status = 'disabled',
            detail = 'AIIMS Jammu institutional connector reverted to disabled by 0038 downgrade.'
        WHERE key = 'aiims-jammu';

        DELETE FROM sources s
        WHERE s.key IN ('hites', 'aims-mohali', 'aimss')
          AND NOT EXISTS (SELECT 1 FROM tenders t WHERE t.source_key = s.key)
          AND NOT EXISTS (SELECT 1 FROM source_observations o WHERE o.source_key = s.key)
          AND NOT EXISTS (SELECT 1 FROM scan_sources ss WHERE ss.source_key = s.key)
          AND NOT EXISTS (SELECT 1 FROM scan_events se WHERE se.source_key = s.key)
          AND NOT EXISTS (SELECT 1 FROM scan_pages sp WHERE sp.source_key = s.key)
          AND NOT EXISTS (SELECT 1 FROM scan_assistance sa WHERE sa.source_key = s.key);

        UPDATE sources
        SET status = 'manual_only',
            detail = 'Retained on 0038 downgrade because historical observations, scans, or tenders reference this source.'
        WHERE key IN ('hites', 'aims-mohali', 'aimss');
        """
    )
