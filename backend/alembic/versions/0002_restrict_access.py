"""restrict access

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# No policy is created for these, so only the backend can reach them.
BACKEND_ONLY_TABLES = ("alembic_version", "source_documents", "document_chunks")

# Which rows a signed-in user may read. (SELECT auth.uid()) runs once per query, not per row.
READ_OWN_ROWS = {
    "users": "id = (SELECT auth.uid())",
    "chat_threads": "user_id = (SELECT auth.uid())",
    "chat_messages": """EXISTS (
        SELECT 1 FROM public.chat_threads
        WHERE chat_threads.id = chat_messages.thread_id
          AND chat_threads.user_id = (SELECT auth.uid())
    )""",
    "message_citations": """EXISTS (
        SELECT 1 FROM public.chat_messages
        JOIN public.chat_threads ON chat_threads.id = chat_messages.thread_id
        WHERE chat_messages.id = message_citations.message_id
          AND chat_threads.user_id = (SELECT auth.uid())
    )""",
}


def upgrade() -> None:
    """Upgrade schema."""
    for table in (*BACKEND_ONLY_TABLES, *READ_OWN_ROWS):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        # Supabase grants every privilege on new tables to these roles by default.
        op.execute(f"REVOKE ALL ON public.{table} FROM anon, authenticated")

    # Read only: the backend does all writes with the service role, which bypasses RLS.
    for table, condition in READ_OWN_ROWS.items():
        op.execute(f"GRANT SELECT ON public.{table} TO authenticated")
        op.execute(
            f"CREATE POLICY read_own ON public.{table} "
            f"FOR SELECT TO authenticated USING ({condition})"
        )


def downgrade() -> None:
    """Downgrade schema."""
    # RLS stays on and the default grants stay revoked, so undoing this never exposes data.
    for table in READ_OWN_ROWS:
        op.execute(f"DROP POLICY read_own ON public.{table}")
        op.execute(f"REVOKE SELECT ON public.{table} FROM authenticated")
