"""Associate fertilizer default target increases with parameters."""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0008_fertilizer_default_target_pairs"
down_revision: str | None = "0007_parameter_chart_scale"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fertilizer_effects") as batch_op:
        batch_op.add_column(
            sa.Column("default_target_increase_ppm", sa.Float(), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_fertilizer_effects_default_target_positive",
            "default_target_increase_ppm IS NULL OR default_target_increase_ppm > 0",
        )
    op.execute(
        sa.text(
            "UPDATE fertilizer_effects "
            "SET default_target_increase_ppm = ("
            "SELECT default_target_increase_ppm FROM fertilizers "
            "WHERE fertilizers.id = fertilizer_effects.fertilizer_id"
            ")"
        )
    )
    op.drop_index("uq_fertilizers_name_lower", table_name="fertilizers")
    with op.batch_alter_table("fertilizers") as batch_op:
        batch_op.drop_column("default_target_increase_ppm")
    op.create_index(
        "uq_fertilizers_name_lower",
        "fertilizers",
        [sa.text("lower(name)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_fertilizers_name_lower", table_name="fertilizers")
    with op.batch_alter_table("fertilizers") as batch_op:
        batch_op.add_column(
            sa.Column(
                "default_target_increase_ppm",
                sa.Float(),
                server_default=sa.text("5.0"),
                nullable=False,
            )
        )
    op.create_index(
        "uq_fertilizers_name_lower",
        "fertilizers",
        [sa.text("lower(name)")],
        unique=True,
    )
    op.execute(
        sa.text(
            "UPDATE fertilizers "
            "SET default_target_increase_ppm = COALESCE(("
            "SELECT default_target_increase_ppm FROM fertilizer_effects "
            "WHERE fertilizer_effects.fertilizer_id = fertilizers.id "
            "AND fertilizer_effects.default_target_increase_ppm IS NOT NULL "
            "ORDER BY fertilizer_effects.id LIMIT 1"
            "), 5.0)"
        )
    )
    with op.batch_alter_table("fertilizer_effects") as batch_op:
        batch_op.drop_constraint(
            "ck_fertilizer_effects_default_target_positive",
            type_="check",
        )
        batch_op.drop_column("default_target_increase_ppm")
