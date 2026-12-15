"""Move measurement notes into the notes table."""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0009_measurement_notes_to_notes_table"
down_revision: str | None = "0008_fertilizer_default_target_pairs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO notes (aquarium_id, timestamp, category, content) "
            "SELECT aquarium_id, timestamp, NULL, note "
            "FROM measurements "
            "WHERE note IS NOT NULL AND TRIM(note) != ''"
        )
    )
    with op.batch_alter_table("measurements") as batch_op:
        batch_op.drop_column("note")


def downgrade() -> None:
    with op.batch_alter_table("measurements") as batch_op:
        batch_op.add_column(sa.Column("note", sa.Text(), nullable=True))
