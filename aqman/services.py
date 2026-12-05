from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from sqlalchemy.orm import Session, sessionmaker

from aqman import repositories
from aqman.images import ImageValidationError, create_thumbnail
from aqman.logger import get_logger
from aqman.models import (
    DEFAULT_TARGET_INCREASE_PPM,
    Aquarium,
    Fertilizer,
    FertilizerApplication,
    Measurement,
    Note,
    Parameter,
    WaterChange,
    WaterSource,
)
from aqman.validation import finite_number, positive_finite_number

logger = get_logger(__name__)

MAX_AQUARIUM_NAME_LENGTH = 120
MAX_PARAMETER_NAME_LENGTH = 80
MAX_PARAMETER_UNIT_LENGTH = 30
MAX_FERTILIZER_NAME_LENGTH = 120
MAX_NOTE_LENGTH = 10000


class ValidationError(ValueError):
    pass


class NotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class DashboardAquarium:
    aquarium: Aquarium
    last_measurement_at: datetime | None


@dataclass(frozen=True)
class DailyAquariumHistory:
    day: date
    measurements: dict[int, tuple[Measurement, ...]]
    water_changes: tuple[WaterChange, ...]
    notes: tuple[Note, ...]
    fertilizer_applications: tuple[FertilizerApplication, ...]


def _found[T](entity: T | None, message: str) -> T:
    if entity is None:
        raise NotFoundError(message)
    return entity


def _require_aquarium(session: Session, aquarium_id: int) -> Aquarium:
    return _found(repositories.get_aquarium(session, aquarium_id), "Aquarium not found.")


def _require_application(
    session: Session,
    aquarium_id: int,
    application_id: int,
) -> FertilizerApplication:
    return _found(
        repositories.get_fertilizer_application(session, aquarium_id, application_id),
        "Fertilizer application not found.",
    )


def _require_measurement(
    session: Session,
    aquarium_id: int,
    measurement_id: int,
) -> Measurement:
    return _found(
        repositories.get_measurement(session, aquarium_id, measurement_id),
        "Measurement not found.",
    )


def _require_note(session: Session, aquarium_id: int, note_id: int) -> Note:
    return _found(repositories.get_note(session, aquarium_id, note_id), "Note not found.")


def _require_water_change(
    session: Session,
    aquarium_id: int,
    water_change_id: int,
) -> WaterChange:
    return _found(
        repositories.get_water_change(session, aquarium_id, water_change_id),
        "Water change not found.",
    )


def _clean_optional_text(value: str | None) -> str | None:
    cleaned = value.strip() if value is not None else ""
    return cleaned or None


def _required_text(value: str, label: str, maximum: int) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValidationError(f"{label} is required.")
    if len(cleaned) > maximum:
        raise ValidationError(f"{label} must be at most {maximum} characters.")
    return cleaned


def _optional_text(value: str | None, label: str, maximum: int) -> str | None:
    cleaned = _clean_optional_text(value)
    if cleaned is not None and len(cleaned) > maximum:
        raise ValidationError(f"{label} must be at most {maximum} characters.")
    return cleaned


def _validated_number(
    check: Callable[[float, str], float],
    value: float,
    label: str,
) -> float:
    try:
        return check(value, label)
    except ValueError as error:
        raise ValidationError(str(error)) from error


def _positive_number(value: float, label: str) -> float:
    return _validated_number(positive_finite_number, value, label)


def _finite_number(value: float, label: str) -> float:
    return _validated_number(finite_number, value, label)


def _optional_finite_number(value: float | None, label: str) -> float | None:
    return None if value is None else _finite_number(value, label)


def _parameter_chart_scale(
    minimum: float | None,
    maximum: float | None,
) -> tuple[float | None, float | None]:
    clean_minimum = _optional_finite_number(minimum, "Chart scale minimum")
    clean_maximum = _optional_finite_number(maximum, "Chart scale maximum")
    if (
        clean_minimum is not None
        and clean_maximum is not None
        and clean_minimum >= clean_maximum
    ):
        raise ValidationError("Chart scale minimum must be less than maximum.")
    return clean_minimum, clean_maximum


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("Date and time must include a time zone.")
    return value.astimezone(timezone.utc)


def _utc_range(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    clean_start = _utc_datetime(start)
    clean_end = _utc_datetime(end)
    if clean_start > clean_end:
        raise ValidationError("Start date must not be after end date.")
    return clean_start, clean_end


def _local_day_start(day: date) -> datetime:
    return datetime.combine(day, time.min).astimezone()


def _group_by_day[T: (Measurement, WaterChange, Note, FertilizerApplication)](
    records: Iterable[T],
) -> dict[date, list[T]]:
    grouped: dict[date, list[T]] = {}
    for record in sorted(records, key=lambda item: (item.timestamp, item.id)):
        grouped.setdefault(record.timestamp.astimezone().date(), []).append(record)
    return grouped


def _group_by_parameter(measurements: Iterable[Measurement]) -> dict[int, list[Measurement]]:
    grouped: dict[int, list[Measurement]] = {}
    for measurement in measurements:
        grouped.setdefault(measurement.parameter_id, []).append(measurement)
    return grouped


def _clean_application_fields(
    timestamp: datetime,
    actual_dose_ml: float,
    notes: str | None,
) -> tuple[datetime, float, str | None]:
    return (
        _utc_datetime(timestamp),
        _positive_number(actual_dose_ml, "Actual fertilizer dose"),
        _optional_text(notes, "Fertilizer notes", MAX_NOTE_LENGTH),
    )


def _aquarium_thumbnail(data: bytes | None) -> bytes | None:
    if data is None:
        return None
    try:
        return create_thumbnail(data)
    except ImageValidationError as error:
        raise ValidationError(str(error)) from error


class AquariumService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_aquariums(self, *, active_only: bool = False) -> list[Aquarium]:
        with self._session_factory() as session:
            return repositories.list_aquariums(session, active_only=active_only)

    def get_aquarium(self, aquarium_id: int) -> Aquarium:
        with self._session_factory() as session:
            return _require_aquarium(session, aquarium_id)

    def dashboard(self) -> list[DashboardAquarium]:
        with self._session_factory() as session:
            rows = repositories.list_dashboard_aquariums(session)
            return [
                DashboardAquarium(aquarium=aquarium, last_measurement_at=timestamp)
                for aquarium, timestamp in rows
            ]

    def create_aquarium(
        self,
        name: str,
        volume_liters: float,
        description: str | None,
        thumbnail_data: bytes | None = None,
    ) -> Aquarium:
        clean_name = _required_text(name, "Aquarium name", MAX_AQUARIUM_NAME_LENGTH)
        volume = _positive_number(volume_liters, "Aquarium volume")
        clean_description = _clean_optional_text(description)
        thumbnail = _aquarium_thumbnail(thumbnail_data)
        with self._session_factory.begin() as session:
            aquarium = repositories.add_aquarium(
                session,
                name=clean_name,
                volume_liters=volume,
                description=clean_description,
                thumbnail_data=thumbnail,
            )
        logger.info("Created aquarium id=%s", aquarium.id)
        return aquarium

    def update_aquarium(
        self,
        aquarium_id: int,
        name: str,
        volume_liters: float,
        description: str | None,
        thumbnail_data: bytes | None = None,
        clear_thumbnail: bool = False,
    ) -> Aquarium:
        clean_name = _required_text(name, "Aquarium name", MAX_AQUARIUM_NAME_LENGTH)
        volume = _positive_number(volume_liters, "Aquarium volume")
        clean_description = _clean_optional_text(description)
        thumbnail = _aquarium_thumbnail(thumbnail_data)
        with self._session_factory.begin() as session:
            aquarium = _require_aquarium(session, aquarium_id)
            aquarium.name = clean_name
            aquarium.volume_liters = volume
            aquarium.description = clean_description
            if thumbnail is not None:
                aquarium.thumbnail_data = thumbnail
            elif clear_thumbnail:
                aquarium.thumbnail_data = None
            session.flush()
        logger.info("Updated aquarium id=%s", aquarium_id)
        return aquarium

    def set_active(self, aquarium_id: int, active: bool) -> Aquarium:
        with self._session_factory.begin() as session:
            aquarium = _require_aquarium(session, aquarium_id)
            aquarium.active = active
        logger.info("Updated aquarium id=%s active=%s", aquarium_id, active)
        return aquarium


class ParameterService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_parameters(self) -> list[Parameter]:
        with self._session_factory() as session:
            return repositories.list_parameters(session)

    def create_parameter(
        self,
        name: str,
        unit: str,
        description: str | None,
        chart_min_value: float | None = None,
        chart_max_value: float | None = None,
    ) -> Parameter:
        clean_name = _required_text(name, "Parameter name", MAX_PARAMETER_NAME_LENGTH)
        clean_unit = _required_text(unit, "Unit", MAX_PARAMETER_UNIT_LENGTH)
        clean_description = _clean_optional_text(description)
        clean_chart_min, clean_chart_max = _parameter_chart_scale(
            chart_min_value,
            chart_max_value,
        )
        with self._session_factory.begin() as session:
            parameter = repositories.add_parameter(
                session,
                name=clean_name,
                unit=clean_unit,
                description=clean_description,
                chart_min_value=clean_chart_min,
                chart_max_value=clean_chart_max,
            )
        logger.info("Created parameter id=%s", parameter.id)
        return parameter

    def update_parameter(
        self,
        parameter_id: int,
        name: str,
        unit: str,
        description: str | None,
        chart_min_value: float | None = None,
        chart_max_value: float | None = None,
    ) -> Parameter:
        clean_name = _required_text(name, "Parameter name", MAX_PARAMETER_NAME_LENGTH)
        clean_unit = _required_text(unit, "Unit", MAX_PARAMETER_UNIT_LENGTH)
        clean_description = _clean_optional_text(description)
        clean_chart_min, clean_chart_max = _parameter_chart_scale(
            chart_min_value,
            chart_max_value,
        )
        with self._session_factory.begin() as session:
            parameter = _found(
                repositories.get_parameter(session, parameter_id),
                "Parameter not found.",
            )
            parameter.name = clean_name
            parameter.unit = clean_unit
            parameter.description = clean_description
            parameter.chart_min_value = clean_chart_min
            parameter.chart_max_value = clean_chart_max
            session.flush()
        logger.info("Updated parameter id=%s", parameter_id)
        return parameter

    def delete_parameter(self, parameter_id: int) -> None:
        with self._session_factory.begin() as session:
            parameter = _found(
                repositories.get_parameter(session, parameter_id),
                "Parameter not found.",
            )
            if repositories.parameter_has_references(session, parameter_id):
                raise ValidationError(
                    "Parameter is used by measurements or fertilizer effects."
                )
            repositories.delete_parameter(session, parameter)
        logger.info("Deleted parameter id=%s", parameter_id)


class FertilizerService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_fertilizers(self) -> list[Fertilizer]:
        with self._session_factory() as session:
            return repositories.list_fertilizers(session)

    def get_fertilizer(self, fertilizer_id: int) -> Fertilizer:
        with self._session_factory() as session:
            return _found(
                repositories.get_fertilizer(session, fertilizer_id),
                "Fertilizer not found.",
            )

    def list_effect_parameters(self) -> list[Parameter]:
        with self._session_factory() as session:
            return [
                parameter
                for parameter in repositories.list_parameters(session)
                if parameter.unit.strip().casefold() in {"mg/l", "ppm"}
            ]

    def create_fertilizer(
        self,
        name: str,
        dose_ml_per_100l: float,
        effects: Sequence[tuple[int, float]],
        default_targets: Sequence[tuple[int, float]] | None = None,
    ) -> Fertilizer:
        clean_name = _required_text(name, "Fertilizer name", MAX_FERTILIZER_NAME_LENGTH)
        dose = _positive_number(dose_ml_per_100l, "Base dose")
        with self._session_factory.begin() as session:
            self._validate_unique_name(session, clean_name)
            clean_effects = self._validate_effects(session, effects)
            clean_default_targets = (
                [(clean_effects[0][0], DEFAULT_TARGET_INCREASE_PPM)]
                if default_targets is None
                else self._validate_default_targets(
                    session,
                    default_targets,
                    {parameter_id for parameter_id, _ in clean_effects},
                )
            )
            fertilizer = repositories.add_fertilizer(
                session,
                name=clean_name,
                dose_ml_per_100l=dose,
                effects=clean_effects,
                default_targets=clean_default_targets,
            )
            fertilizer = _found(
                repositories.get_fertilizer(session, fertilizer.id),
                "Fertilizer not found.",
            )
        logger.info("Created fertilizer id=%s", fertilizer.id)
        return fertilizer

    def update_fertilizer(
        self,
        fertilizer_id: int,
        name: str,
        dose_ml_per_100l: float,
        effects: Sequence[tuple[int, float]],
        default_targets: Sequence[tuple[int, float]] | None = None,
    ) -> Fertilizer:
        clean_name = _required_text(name, "Fertilizer name", MAX_FERTILIZER_NAME_LENGTH)
        dose = _positive_number(dose_ml_per_100l, "Base dose")
        with self._session_factory.begin() as session:
            fertilizer = _found(
                repositories.get_fertilizer(session, fertilizer_id),
                "Fertilizer not found.",
            )
            clean_effects = self._validate_effects(session, effects)
            clean_default_targets = (
                [
                    (effect.parameter_id, effect.default_target_increase_ppm)
                    for effect in fertilizer.effects
                    if effect.default_target_increase_ppm is not None
                    and effect.parameter_id
                    in {parameter_id for parameter_id, _ in clean_effects}
                ]
                if default_targets is None
                else self._validate_default_targets(
                    session,
                    default_targets,
                    {parameter_id for parameter_id, _ in clean_effects},
                )
            )
            self._validate_unique_name(session, clean_name, exclude_id=fertilizer_id)
            fertilizer = repositories.update_fertilizer(
                session,
                fertilizer,
                name=clean_name,
                dose_ml_per_100l=dose,
                effects=clean_effects,
                default_targets=clean_default_targets,
            )
            fertilizer = _found(
                repositories.get_fertilizer(session, fertilizer.id),
                "Fertilizer not found.",
            )
        logger.info("Updated fertilizer id=%s", fertilizer_id)
        return fertilizer

    def delete_fertilizer(self, fertilizer_id: int) -> None:
        with self._session_factory.begin() as session:
            fertilizer = _found(
                repositories.get_fertilizer(session, fertilizer_id),
                "Fertilizer not found.",
            )
            if repositories.fertilizer_has_applications(session, fertilizer_id):
                raise ValidationError("Fertilizer has application history.")
            session.delete(fertilizer)
        logger.info("Deleted fertilizer id=%s", fertilizer_id)

    def _validate_unique_name(
        self,
        session: Session,
        name: str,
        *,
        exclude_id: int | None = None,
    ) -> None:
        normalized_name = name.casefold()
        if any(
            fertilizer_id != exclude_id
            and existing_name.casefold() == normalized_name
            for fertilizer_id, existing_name in repositories.list_fertilizer_names(session)
        ):
            raise ValidationError("A fertilizer with this name already exists.")

    def _validate_effects(
        self,
        session: Session,
        effects: Sequence[tuple[int, float]],
    ) -> list[tuple[int, float]]:
        if not effects:
            raise ValidationError("At least one fertilizer effect is required.")

        normalized_effects: list[tuple[int, float]] = []
        seen_parameter_ids: set[int] = set()
        for parameter_id, ppm_per_dose in effects:
            if not isinstance(parameter_id, int) or isinstance(parameter_id, bool):
                raise ValidationError("Select a water parameter for every fertilizer effect.")
            if parameter_id <= 0:
                raise ValidationError("Select a valid water parameter for every fertilizer effect.")
            if parameter_id in seen_parameter_ids:
                raise ValidationError("A fertilizer cannot have duplicate effects.")
            seen_parameter_ids.add(parameter_id)
            normalized_effects.append(
                (parameter_id, _positive_number(ppm_per_dose, "Fertilizer effect"))
            )

        parameters = repositories.get_parameters_by_ids(session, seen_parameter_ids)
        parameters_by_id = {parameter.id: parameter for parameter in parameters}
        if len(parameters_by_id) != len(seen_parameter_ids):
            raise ValidationError("A selected water parameter was not found.")

        seen_compounds: set[str] = set()
        for parameter in parameters:
            if parameter.unit.strip().casefold() not in {"mg/l", "ppm"}:
                raise ValidationError("Fertilizer effects require a parameter in mg/L or ppm.")
            compound = parameter.name.strip().casefold()
            if compound in seen_compounds:
                raise ValidationError("A fertilizer cannot have multiple effects for the same compound.")
            seen_compounds.add(compound)

        return normalized_effects

    def _validate_default_targets(
        self,
        session: Session,
        default_targets: Sequence[tuple[int, float]],
        effect_parameter_ids: set[int],
    ) -> list[tuple[int, float]]:
        normalized_targets: list[tuple[int, float]] = []
        seen_parameter_ids: set[int] = set()
        for parameter_id, target_increase in default_targets:
            if not isinstance(parameter_id, int) or isinstance(parameter_id, bool):
                raise ValidationError(
                    "Select a water parameter for every fertilizer default target."
                )
            if parameter_id <= 0 or parameter_id not in effect_parameter_ids:
                raise ValidationError(
                    "Fertilizer default targets must reference fertilizer effects."
                )
            if parameter_id in seen_parameter_ids:
                raise ValidationError(
                    "A fertilizer cannot have duplicate default targets for a parameter."
                )
            seen_parameter_ids.add(parameter_id)
            normalized_targets.append(
                (
                    parameter_id,
                    _positive_number(target_increase, "Default target increase"),
                )
            )

        parameters = repositories.get_parameters_by_ids(session, seen_parameter_ids)
        if len(parameters) != len(seen_parameter_ids):
            raise ValidationError("A selected water parameter was not found.")
        return normalized_targets


class RecordService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_measurement(self, aquarium_id: int, measurement_id: int) -> Measurement:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return _found(
                repositories.get_measurement(session, aquarium_id, measurement_id),
                "Measurement not found.",
            )

    def measurements(self, aquarium_id: int) -> list[Measurement]:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_measurements(session, aquarium_id)

    def measured_parameters(self, aquarium_id: int) -> list[Parameter]:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_measured_parameters(session, aquarium_id)

    def measurements_in_range(
        self,
        aquarium_id: int,
        parameter_id: int,
        start: datetime,
        end: datetime,
    ) -> list[Measurement]:
        clean_start, clean_end = _utc_range(start, end)
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            _found(repositories.get_parameter(session, parameter_id), "Parameter not found.")
            return repositories.list_measurements_in_range(
                session,
                aquarium_id,
                parameter_id,
                clean_start,
                clean_end,
            )

    def daily_history(
        self,
        aquarium_id: int,
        since: date | None = None,
    ) -> list[DailyAquariumHistory]:
        start = _local_day_start(since) if since is not None else None
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            measurements_by_day = {
                day: _group_by_parameter(measurements)
                for day, measurements in _group_by_day(
                    repositories.list_measurements(session, aquarium_id, start=start)
                ).items()
            }
            water_changes_by_day = _group_by_day(
                repositories.list_water_changes(session, aquarium_id, start=start)
            )
            notes_by_day = _group_by_day(
                repositories.list_notes(session, aquarium_id, start=start)
            )
            applications_by_day = _group_by_day(
                repositories.list_fertilizer_applications(
                    session,
                    aquarium_id,
                    start=start,
                )
            )

            days = (
                measurements_by_day.keys()
                | water_changes_by_day.keys()
                | notes_by_day.keys()
                | applications_by_day.keys()
            )
            return [
                DailyAquariumHistory(
                    day=day,
                    measurements={
                        parameter_id: tuple(values)
                        for parameter_id, values in measurements_by_day.get(day, {}).items()
                    },
                    water_changes=tuple(water_changes_by_day.get(day, ())),
                    notes=tuple(notes_by_day.get(day, ())),
                    fertilizer_applications=tuple(applications_by_day.get(day, ())),
                )
                for day in sorted(days, reverse=True)
            ]

    def add_fertilizer_application(
        self,
        aquarium_id: int,
        timestamp: datetime,
        fertilizer_id: int,
        actual_dose_ml: float,
        notes: str | None,
    ) -> FertilizerApplication:
        clean_timestamp, actual_dose, clean_notes = _clean_application_fields(
            timestamp,
            actual_dose_ml,
            notes,
        )
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            _found(
                repositories.get_fertilizer(session, fertilizer_id),
                "Selected fertilizer not found.",
            )
            application = repositories.add_fertilizer_application(
                session,
                aquarium_id=aquarium_id,
                timestamp=clean_timestamp,
                fertilizer_id=fertilizer_id,
                actual_dose_ml=actual_dose,
                notes=clean_notes,
            )
            application = _require_application(session, aquarium_id, application.id)
        logger.info(
            "Recorded fertilizer application id=%s aquarium_id=%s fertilizer_id=%s",
            application.id,
            aquarium_id,
            fertilizer_id,
        )
        return application

    def get_fertilizer_application(
        self,
        aquarium_id: int,
        application_id: int,
    ) -> FertilizerApplication:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return _require_application(session, aquarium_id, application_id)

    def update_fertilizer_application(
        self,
        aquarium_id: int,
        application_id: int,
        timestamp: datetime,
        fertilizer_id: int,
        actual_dose_ml: float,
        notes: str | None,
    ) -> FertilizerApplication:
        clean_timestamp, actual_dose, clean_notes = _clean_application_fields(
            timestamp,
            actual_dose_ml,
            notes,
        )
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            application = _require_application(session, aquarium_id, application_id)
            fertilizer = _found(
                repositories.get_fertilizer(session, fertilizer_id),
                "Selected fertilizer not found.",
            )
            application.timestamp = clean_timestamp
            application.fertilizer = fertilizer
            application.actual_dose_ml = actual_dose
            application.notes = clean_notes
            session.flush()
            application = _require_application(session, aquarium_id, application_id)
        logger.info(
            "Updated fertilizer application id=%s aquarium_id=%s fertilizer_id=%s",
            application_id,
            aquarium_id,
            fertilizer_id,
        )
        return application

    def delete_fertilizer_application(self, aquarium_id: int, application_id: int) -> None:
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            application = _require_application(session, aquarium_id, application_id)
            repositories.delete_fertilizer_application(session, application)
        logger.info(
            "Deleted fertilizer application id=%s aquarium_id=%s",
            application_id,
            aquarium_id,
        )

    def fertilizer_applications(self, aquarium_id: int) -> list[FertilizerApplication]:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_fertilizer_applications(session, aquarium_id)

    def fertilizer_applications_in_range(
        self,
        aquarium_id: int,
        start: datetime,
        end: datetime,
    ) -> list[FertilizerApplication]:
        clean_start, clean_end = _utc_range(start, end)
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_fertilizer_applications_in_range(
                session,
                aquarium_id,
                clean_start,
                clean_end,
            )

    def record_measurement(
        self,
        aquarium_id: int,
        timestamp: datetime,
        parameter_id: int,
        value: float,
        note: str | None,
    ) -> Measurement:
        clean_timestamp = _utc_datetime(timestamp)
        clean_value = _finite_number(value, "Measurement value")
        clean_note = _clean_optional_text(note)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            _found(
                repositories.get_parameter(session, parameter_id),
                "Selected parameter not found.",
            )
            measurement = repositories.add_measurement(
                session,
                aquarium_id=aquarium_id,
                timestamp=clean_timestamp,
                parameter_id=parameter_id,
                value=clean_value,
                note=clean_note,
            )
        logger.info(
            "Recorded measurement id=%s aquarium_id=%s parameter_id=%s",
            measurement.id,
            aquarium_id,
            parameter_id,
        )
        return measurement

    def update_measurement(
        self,
        aquarium_id: int,
        measurement_id: int,
        timestamp: datetime,
        parameter_id: int,
        value: float,
        note: str | None,
    ) -> Measurement:
        clean_timestamp = _utc_datetime(timestamp)
        clean_value = _finite_number(value, "Measurement value")
        clean_note = _clean_optional_text(note)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            measurement = _require_measurement(session, aquarium_id, measurement_id)
            parameter = _found(
                repositories.get_parameter(session, parameter_id),
                "Selected parameter not found.",
            )
            measurement.timestamp = clean_timestamp
            measurement.parameter = parameter
            measurement.value = clean_value
            measurement.note = clean_note
            session.flush()
        logger.info(
            "Updated measurement id=%s aquarium_id=%s parameter_id=%s",
            measurement_id,
            aquarium_id,
            parameter_id,
        )
        return measurement

    def delete_measurement(self, aquarium_id: int, measurement_id: int) -> None:
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            measurement = _require_measurement(session, aquarium_id, measurement_id)
            repositories.delete_measurement(session, measurement)
        logger.info(
            "Deleted measurement id=%s aquarium_id=%s",
            measurement_id,
            aquarium_id,
        )

    def add_note(
        self,
        aquarium_id: int,
        timestamp: datetime,
        category: str | None,
        content: str,
    ) -> Note:
        clean_timestamp = _utc_datetime(timestamp)
        clean_category = _clean_optional_text(category)
        clean_content = _required_text(content, "Note content", MAX_NOTE_LENGTH)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            note = repositories.add_note(
                session,
                aquarium_id=aquarium_id,
                timestamp=clean_timestamp,
                category=clean_category,
                content=clean_content,
            )
        logger.info("Added note id=%s aquarium_id=%s", note.id, aquarium_id)
        return note

    def get_note(self, aquarium_id: int, note_id: int) -> Note:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return _require_note(session, aquarium_id, note_id)

    def update_note(
        self,
        aquarium_id: int,
        note_id: int,
        timestamp: datetime,
        category: str | None,
        content: str,
    ) -> Note:
        clean_timestamp = _utc_datetime(timestamp)
        clean_category = _clean_optional_text(category)
        clean_content = _required_text(content, "Note content", MAX_NOTE_LENGTH)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            note = _require_note(session, aquarium_id, note_id)
            note.timestamp = clean_timestamp
            note.category = clean_category
            note.content = clean_content
            session.flush()
        logger.info("Updated note id=%s aquarium_id=%s", note_id, aquarium_id)
        return note

    def delete_note(self, aquarium_id: int, note_id: int) -> None:
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            note = _require_note(session, aquarium_id, note_id)
            repositories.delete_note(session, note)
        logger.info("Deleted note id=%s aquarium_id=%s", note_id, aquarium_id)

    def notes(self, aquarium_id: int) -> list[Note]:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_notes(session, aquarium_id)

    def add_water_change(
        self,
        aquarium_id: int,
        timestamp: datetime,
        source: WaterSource,
        volume_liters: float,
        description: str | None,
    ) -> WaterChange:
        clean_timestamp = _utc_datetime(timestamp)
        volume = _positive_number(volume_liters, "Water-change volume")
        clean_description = _clean_optional_text(description)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            water_change = repositories.add_water_change(
                session,
                aquarium_id=aquarium_id,
                timestamp=clean_timestamp,
                source=source,
                volume_liters=volume,
                description=clean_description,
            )
        logger.info(
            "Added water change id=%s aquarium_id=%s source=%s",
            water_change.id,
            aquarium_id,
            source.value,
        )
        return water_change

    def get_water_change(self, aquarium_id: int, water_change_id: int) -> WaterChange:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return _require_water_change(session, aquarium_id, water_change_id)

    def update_water_change(
        self,
        aquarium_id: int,
        water_change_id: int,
        timestamp: datetime,
        source: WaterSource,
        volume_liters: float,
        description: str | None,
    ) -> WaterChange:
        clean_timestamp = _utc_datetime(timestamp)
        volume = _positive_number(volume_liters, "Water-change volume")
        clean_description = _clean_optional_text(description)
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            water_change = _require_water_change(session, aquarium_id, water_change_id)
            water_change.timestamp = clean_timestamp
            water_change.source = source
            water_change.volume_liters = volume
            water_change.description = clean_description
            session.flush()
        logger.info("Updated water change id=%s aquarium_id=%s", water_change_id, aquarium_id)
        return water_change

    def delete_water_change(self, aquarium_id: int, water_change_id: int) -> None:
        with self._session_factory.begin() as session:
            _require_aquarium(session, aquarium_id)
            water_change = _require_water_change(session, aquarium_id, water_change_id)
            repositories.delete_water_change(session, water_change)
        logger.info(
            "Deleted water change id=%s aquarium_id=%s",
            water_change_id,
            aquarium_id,
        )

    def water_changes(self, aquarium_id: int) -> list[WaterChange]:
        with self._session_factory() as session:
            _require_aquarium(session, aquarium_id)
            return repositories.list_water_changes(session, aquarium_id)
