"""Record transitions into done from this revision onward."""
from alembic import op
import sqlalchemy as sa

revision = "0018_task_completion_events"
down_revision = "0017_participant_identity_policy"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "task_completion_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_task_completion_time", "task_completion_events", ["completed_at", "task_id"])
    # PostgreSQL compares the actual locked row versions, even on concurrent PATCHes.
    op.execute("""
        CREATE FUNCTION public.record_task_completion() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO public.task_completion_events (task_id, completed_at)
            VALUES (NEW.id, clock_timestamp());
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER task_entered_done AFTER UPDATE OF status ON public.tasks
        FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status AND NEW.status = 'done')
        EXECUTE FUNCTION public.record_task_completion()
    """)


def downgrade():
    op.execute("DROP TRIGGER task_entered_done ON public.tasks")
    op.execute("DROP FUNCTION public.record_task_completion()")
    op.drop_table("task_completion_events")
