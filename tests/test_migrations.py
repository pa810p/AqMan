from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from aqman.migrations import upgrade_database


def _alembic_config(database_url: str, project_root: Path) -> Config:
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def test_measurement_session_data_migrates_to_direct_measurements(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'legacy.sqlite3'}"
    project_root = Path(__file__).resolve().parents[1]
    config = _alembic_config(database_url, project_root)
    command.upgrade(config, "0002_aquarium_thumbnail")

    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO aquariums (id, name, volume_liters, created_at, active)
                VALUES (1, 'Test', 40, '2026-10-30 08:00:00.000000', 1)
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO parameters (id, name, unit)
                VALUES (1, 'pH', '—'), (2, 'NO3', 'mg/L')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO measurement_sessions (id, aquarium_id, timestamp, general_note)
                VALUES (1, 1, '2026-10-30 10:00:00.000000', 'Shared note')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO measurements (id, session_id, parameter_id, value, note)
                VALUES
                    (1, 1, 1, 7.1, 'First reading'),
                    (2, 1, 2, 12.5, NULL)
                """
            )
        )
    engine.dispose()

    upgrade_database(database_url, project_root)

    engine = create_engine(database_url)
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    measurement_columns = {column["name"] for column in inspector.get_columns("measurements")}
    application_foreign_keys = {
        tuple(foreign_key["constrained_columns"]): foreign_key["options"]
        for foreign_key in inspector.get_foreign_keys("fertilizer_applications")
    }
    with engine.connect() as connection:
        measurements = connection.execute(
            text(
                """
                SELECT aquarium_id, timestamp, parameter_id, value
                FROM measurements
                ORDER BY id
                """
            )
        ).all()
        notes = connection.execute(text("SELECT content FROM notes ORDER BY id")).scalars().all()
    engine.dispose()

    assert "measurement_sessions" not in table_names
    assert "fertilizer_applications" in table_names
    assert application_foreign_keys[("aquarium_id",)]["ondelete"] == "CASCADE"
    assert application_foreign_keys[("fertilizer_id",)]["ondelete"] == "RESTRICT"
    assert {"aquarium_id", "timestamp"} <= measurement_columns
    assert "session_id" not in measurement_columns
    assert "note" not in measurement_columns
    assert [row[0] for row in measurements] == [1, 1]
    assert all(row[1].startswith("2026-10-30 10:00:00") for row in measurements)
    assert [(row[2], row[3]) for row in measurements] == [
        (1, 7.1),
        (2, 12.5),
    ]
    assert notes == ["Shared note", "First reading"]

    command.downgrade(config, "0002_aquarium_thumbnail")

    engine = create_engine(database_url)
    downgraded_tables = set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        downgraded_measurements = connection.execute(
            text("SELECT session_id FROM measurements ORDER BY id")
        ).scalars().all()
    engine.dispose()

    assert "measurement_sessions" in downgraded_tables
    assert "fertilizer_applications" not in downgraded_tables
    assert len(downgraded_measurements) == 2
    assert len(set(downgraded_measurements)) == 2


def test_fertilizer_default_target_pair_migration_backfills_existing_effects(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'fertilizer-default-target.sqlite3'}"
    project_root = Path(__file__).resolve().parents[1]
    config = _alembic_config(database_url, project_root)
    command.upgrade(config, "0005_fertilizer_applications")

    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO parameters (id, name, unit, description)
                VALUES (1, 'NO3', 'mg/L', 'Nitrate')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO fertilizers (name, dose_ml_per_100l)
                VALUES ('Existing fertilizer', 10)
                """
            )
        )
        fertilizer_id = connection.execute(
            text("SELECT id FROM fertilizers WHERE name = 'Existing fertilizer'")
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO fertilizer_effects
                    (fertilizer_id, parameter_id, ppm_per_dose)
                VALUES (:fertilizer_id, 1, 10)
                """
            ),
            {"fertilizer_id": fertilizer_id},
        )
    engine.dispose()

    upgrade_database(database_url, project_root)

    engine = create_engine(database_url)
    with engine.connect() as connection:
        target = connection.execute(
            text(
                """
                SELECT default_target_increase_ppm
                FROM fertilizer_effects
                WHERE fertilizer_id = (
                    SELECT id FROM fertilizers WHERE name = 'Existing fertilizer'
                )
                """
            )
        ).scalar_one()
    engine.dispose()

    assert target == 5.0


def test_parameter_chart_scale_migration_keeps_existing_parameters_unbounded(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'parameter-chart-scale.sqlite3'}"
    project_root = Path(__file__).resolve().parents[1]
    config = _alembic_config(database_url, project_root)
    command.upgrade(config, "0006_fertilizer_default_target")

    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO parameters (id, name, unit, description)
                VALUES (1, 'NO3', 'mg/L', 'Nitrate')
                """
            )
        )
    engine.dispose()

    upgrade_database(database_url, project_root)

    engine = create_engine(database_url)
    with engine.connect() as connection:
        bounds = connection.execute(
            text(
                """
                SELECT chart_min_value, chart_max_value
                FROM parameters
                WHERE id = 1
                """
            )
        ).one()
    engine.dispose()

    assert bounds == (None, None)

    command.downgrade(config, "0006_fertilizer_default_target")

    engine = create_engine(database_url)
    parameter_columns = {
        column["name"] for column in inspect(engine).get_columns("parameters")
    }
    engine.dispose()

    assert "chart_min_value" not in parameter_columns
    assert "chart_max_value" not in parameter_columns


def test_parameter_chart_scale_migration_rejects_reversed_bounds(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'parameter-chart-scale-check.sqlite3'}"
    project_root = Path(__file__).resolve().parents[1]
    config = _alembic_config(database_url, project_root)
    command.upgrade(config, "head")

    engine = create_engine(database_url)
    with pytest.raises(IntegrityError, match="ck_parameters_chart_scale_order"):
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO parameters (
                        name, unit, chart_min_value, chart_max_value
                    )
                    VALUES ('Invalid', 'unit', 10, 5)
                    """
                )
            )
    engine.dispose()
