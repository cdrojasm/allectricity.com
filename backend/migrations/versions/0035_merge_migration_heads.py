"""Merge the malware-scan and device-management migration branches."""

revision = "0035_merge_heads"
down_revision = ("0034_file_upload_malware_scan", "devices_0001")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
