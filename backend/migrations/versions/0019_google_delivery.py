"""Bind Google identities and reserve one delivery per draft without backfill."""
from alembic import op
import sqlalchemy as sa

revision = "0019_google_delivery"
down_revision = "0018_task_completion_events"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("gmail_refresh_encrypted", sa.String(2048)))
    op.add_column("users", sa.Column("google_sub", sa.String(255)))
    op.create_unique_constraint("uq_users_google_sub", "users", ["google_sub"])
    op.add_column("followups", sa.Column("delivery_attempt", sa.Uuid()))
    op.create_unique_constraint("uq_followups_delivery_attempt", "followups", ["delivery_attempt"])
    op.add_column("followups", sa.Column("provider_message_id", sa.Text()))


def downgrade():
    op.drop_column("followups", "provider_message_id")
    op.drop_column("followups", "delivery_attempt")
    op.drop_column("users", "gmail_refresh_encrypted")
    op.drop_column("users", "google_sub")
