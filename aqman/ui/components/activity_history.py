from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from nicegui import ui

from aqman.config import (
    DEFAULT_ACTIVITY_HISTORY_PAGE_SIZE,
    DEFAULT_ACTIVITY_HISTORY_RANGE_DAYS,
)
from aqman.models import FertilizerApplication, Measurement, WaterChange, WaterSource
from aqman.services import (
    DailyAquariumHistory,
    NotFoundError,
    RecordService,
    ValidationError,
)
from aqman.ui.components.translated_component import TranslatedComponent
from aqman.ui.components.record_edit_dialogs import RecordEditDialogs


class ActivityHistory(TranslatedComponent):
    def __init__(
        self,
        record_service: RecordService,
        aquarium_id_provider: Callable[[], int],
        language: str,
        water_source_labels: dict[WaterSource, str],
        edit_dialogs_provider: Callable[[], RecordEditDialogs],
        on_error: Callable[[Exception], None],
        page_size: int = DEFAULT_ACTIVITY_HISTORY_PAGE_SIZE,
        range_days: int = DEFAULT_ACTIVITY_HISTORY_RANGE_DAYS,
    ) -> None:
        self._record_service = record_service
        self._aquarium_id_provider = aquarium_id_provider
        self._language = language
        self._water_source_labels = water_source_labels
        self._edit_dialogs_provider = edit_dialogs_provider
        self._on_error = on_error
        self._page_size = page_size
        self._range_days = range_days

        with ui.card().classes("w-full col-span-2"):
            ui.label(self._t("activity_history")).classes("text-h6")
            self._container = ui.column().classes("w-full")

    def refresh(self) -> None:
        self._container.clear()
        with self._container:
            try:
                aquarium_id = self._aquarium_id_provider()
            except ValidationError:
                ui.label(self._t("empty_history"))
                return

            range_start = (
                datetime.now().astimezone() - timedelta(days=self._range_days)
            ).date()
            daily_history = self._record_service.daily_history(
                aquarium_id,
                since=range_start,
            )
            if not daily_history:
                has_older_history = bool(self._record_service.daily_history(aquarium_id))
                ui.label(
                    self._t("empty_history_range", days=self._range_days)
                    if has_older_history
                    else self._t("empty_history")
                )
                return

            columns, parameter_ids, fertilizer_ids = self._history_columns(
                daily_history
            )
            rows = [
                self._history_row(day, parameter_ids, fertilizer_ids)
                for day in daily_history
            ]
            history_table = ui.table(
                columns=columns,
                rows=rows,
                row_key="id",
                pagination=self._page_size,
            ).classes("w-full")
            history_table.add_slot(
                "body-cell",
                self._copy_row_context_menu(
                    """
                    <q-td :props="props">{{ props.value }}
                        __CONTEXT_MENU__
                    </q-td>
                    """
                ),
            )
            self._add_measurement_slots(history_table, parameter_ids)
            self._add_fertilizer_slots(history_table, fertilizer_ids)
            self._add_record_slots(history_table)
            self._connect_edit_handlers(history_table)

    def _history_columns(
        self,
        daily_history: list[DailyAquariumHistory],
    ) -> tuple[list[dict[str, str]], list[int], list[int]]:
        parameter_details = {
            parameter_id: (
                measurements[0].parameter.name,
                measurements[0].parameter.unit,
            )
            for day in daily_history
            for parameter_id, measurements in day.measurements.items()
        }
        parameter_ids = sorted(
            parameter_details,
            key=lambda parameter_id: (
                parameter_details[parameter_id][0].casefold(),
                parameter_details[parameter_id][1].casefold(),
            ),
        )
        fertilizer_details = {
            application.fertilizer_id: application.fertilizer.name
            for day in daily_history
            for application in day.fertilizer_applications
        }
        fertilizer_ids = sorted(
            fertilizer_details,
            key=lambda fertilizer_id: fertilizer_details[fertilizer_id].casefold(),
        )
        columns = [
            {
                "name": "date",
                "label": self._t("history_date"),
                "field": "date",
                "align": "left",
            },
            *[
                {
                    "name": f"parameter_{parameter_id}",
                    "label": (
                        f"{parameter_details[parameter_id][0]} "
                        f"({parameter_details[parameter_id][1]})"
                    ),
                    "field": f"parameter_{parameter_id}",
                    "align": "right",
                }
                for parameter_id in parameter_ids
            ],
            *(
                [
                    {
                        "name": "co2",
                        "label": self._t("history_co2"),
                        "field": "co2",
                        "align": "right",
                    }
                ]
                if any(self._co2_for_day(day) is not None for day in daily_history)
                else []
            ),
            *[
                {
                    "name": f"fertilizer_{fertilizer_id}",
                    "label": fertilizer_details[fertilizer_id],
                    "field": f"fertilizer_{fertilizer_id}",
                    "align": "right",
                }
                for fertilizer_id in fertilizer_ids
            ],
            {
                "name": "water_changes",
                "label": self._t("history_water_changes"),
                "field": "water_changes",
                "align": "left",
            },
            {
                "name": "notes",
                "label": self._t("history_notes"),
                "field": "notes",
                "align": "left",
            },
        ]
        return columns, parameter_ids, fertilizer_ids

    def _history_row(
        self,
        day: DailyAquariumHistory,
        parameter_ids: list[int],
        fertilizer_ids: list[int],
    ) -> dict[str, object]:
        note_links = [
            {
                "id": f"note-{note.id}",
                "preview": self._note_preview(note.content),
                "content": note.content,
            }
            for note in day.notes
        ]
        note_links.extend(
            {
                "id": f"measurement-{measurement.id}",
                "preview": self._note_preview(measurement.note),
                "content": measurement.note,
            }
            for measurements in day.measurements.values()
            for measurement in measurements
            if measurement.note
        )
        note_links.extend(
            {
                "id": f"fertilizer-application-{application.id}",
                "preview": self._note_preview(application.notes),
                "content": application.notes,
            }
            for application in day.fertilizer_applications
            if application.notes
        )
        row: dict[str, object] = {
            "id": day.day.isoformat(),
            "date": day.day.isoformat(),
            "co2": (
                f"{co2_value:.1f}"
                if (co2_value := self._co2_for_day(day)) is not None
                else ""
            ),
            "water_changes": [
                {
                    "id": water_change.id,
                    "label": self._format_water_change(water_change),
                }
                for water_change in day.water_changes
            ],
            "notes": note_links,
            "clipboard_text": self._clipboard_row_text(
                day, parameter_ids, fertilizer_ids
            ),
        }
        for parameter_id in parameter_ids:
            row[f"parameter_{parameter_id}"] = [
                {
                    "id": measurement.id,
                    "value": f"{measurement.value:g}",
                }
                for measurement in day.measurements.get(parameter_id, ())
            ]
        for fertilizer_id in fertilizer_ids:
            row[f"fertilizer_{fertilizer_id}"] = [
                {
                    "id": application.id,
                    "label": self._format_fertilizer_dose(application),
                }
                for application in day.fertilizer_applications
                if application.fertilizer_id == fertilizer_id
            ]
        return row

    def _clipboard_row_text(
        self,
        day: DailyAquariumHistory,
        parameter_ids: list[int],
        fertilizer_ids: list[int],
    ) -> str:
        entries: list[str] = []
        for parameter_id in parameter_ids:
            measurements = day.measurements.get(parameter_id, ())
            if measurements:
                parameter_name = measurements[0].parameter.name
                values = ", ".join(
                    f"{measurement.value:g}" for measurement in measurements
                )
                entries.append(f"{parameter_name}={values}")

        if (co2_value := self._co2_for_day(day)) is not None:
            entries.append(f"CO₂={co2_value:.1f}")

        if day.water_changes:
            water_change_values = []
            for water_change in day.water_changes:
                value = (
                    f"{water_change.volume_liters:g}L "
                    f"{self._water_source_labels[water_change.source]}"
                )
                if water_change.description:
                    value += f" ({water_change.description})"
                water_change_values.append(value)
            entries.append(f"Water Change={', '.join(water_change_values)}")

        for fertilizer_id in fertilizer_ids:
            applications = [
                application
                for application in day.fertilizer_applications
                if application.fertilizer_id == fertilizer_id
            ]
            if applications:
                fertilizer_name = applications[0].fertilizer.name
                doses = ", ".join(
                    f"{application.actual_dose_ml:g}ml"
                    for application in applications
                )
                entries.append(f"{fertilizer_name}={doses}")

        note_contents = [note.content for note in day.notes if note.content.strip()]
        note_contents.extend(
            measurement.note
            for measurements in day.measurements.values()
            for measurement in measurements
            if measurement.note and measurement.note.strip()
        )
        note_contents.extend(
            application.notes
            for application in day.fertilizer_applications
            if application.notes and application.notes.strip()
        )
        if note_contents:
            entries.append(f"Notes={' | '.join(note_contents)}")

        return "; ".join(entries)

    def _copy_row_context_menu(self, cell_template: str) -> str:
        return cell_template.replace(
            "__CONTEXT_MENU__",
            f"""
            <q-menu context-menu>
                <q-list dense>
                    <q-item
                        clickable
                        v-close-popup
                        @click="$event.view.navigator.clipboard.writeText(props.row.clipboard_text)"
                    >
                        <q-item-section>{self._t("copy_row_to_clipboard")}</q-item-section>
                    </q-item>
                </q-list>
            </q-menu>
            """,
        )

    @staticmethod
    def _co2_for_day(day: DailyAquariumHistory) -> float | None:
        measurements_by_name: dict[str, list[Measurement]] = {}
        for measurements in day.measurements.values():
            for measurement in measurements:
                parameter_name = measurement.parameter.name.strip().casefold()
                if parameter_name in {"kh", "ph"}:
                    measurements_by_name.setdefault(parameter_name, []).append(
                        measurement
                    )

        if "kh" not in measurements_by_name or "ph" not in measurements_by_name:
            return None

        kh_measurement = max(
            measurements_by_name["kh"],
            key=lambda measurement: (measurement.timestamp, measurement.id),
        )
        ph_measurement = max(
            measurements_by_name["ph"],
            key=lambda measurement: (measurement.timestamp, measurement.id),
        )
        return 3 * kh_measurement.value * 10 ** (7 - ph_measurement.value)

    def _format_water_change(self, water_change: WaterChange) -> str:
        entry = self._t(
            "history_water_change_entry",
            source=self._water_source_labels[water_change.source],
            volume=water_change.volume_liters,
        )
        if water_change.description:
            return f"{entry} ({water_change.description})"
        return entry

    def _format_fertilizer_dose(self, application: FertilizerApplication) -> str:
        return self._t(
            "history_fertilizer_dose_entry",
            dose=application.actual_dose_ml,
        )

    def _add_measurement_slots(self, history_table, parameter_ids: list[int]) -> None:
        for parameter_id in parameter_ids:
            column_name = f"parameter_{parameter_id}"
            measurement_slot = """
            <q-td :props="props">
                <span
                    v-for="(measurement, index) in props.row.__COLUMN__"
                    :key="measurement.id"
                >
                    <a
                        href="#"
                        class="text-primary underline cursor-pointer"
                        @click.prevent="$parent.$emit('measurement-edit-click', measurement.id)"
                    >
                        {{ measurement.value }}
                        <q-tooltip>__EDIT_LABEL__</q-tooltip>
                    </a>
                    <span v-if="index + 1 < props.row.__COLUMN__.length">, </span>
                </span>
                __CONTEXT_MENU__
            </q-td>
            """
            history_table.add_slot(
                f"body-cell-{column_name}",
                self._copy_row_context_menu(
                    measurement_slot.replace("__COLUMN__", column_name).replace(
                        "__EDIT_LABEL__", self._t("edit_measurement")
                    )
                ),
            )

    def _add_fertilizer_slots(self, history_table, fertilizer_ids: list[int]) -> None:
        for fertilizer_id in fertilizer_ids:
            column_name = f"fertilizer_{fertilizer_id}"
            history_table.add_slot(
                f"body-cell-{column_name}",
                self._copy_row_context_menu(
                    """
            <q-td :props="props">
                <span
                    v-for="(application, index) in props.row.__COLUMN__"
                    :key="application.id"
                >
                    <a
                        href="#"
                        class="text-primary underline cursor-pointer"
                        @click.prevent="$parent.$emit('fertilizer-application-edit-click', application.id)"
                    >
                        {{ application.label }}
                        <q-tooltip>__EDIT_LABEL__</q-tooltip>
                    </a>
                    <span v-if="index + 1 < props.row.__COLUMN__.length">; </span>
                </span>
                __CONTEXT_MENU__
            </q-td>
            """
                    .replace("__COLUMN__", column_name)
                    .replace(
                        "__EDIT_LABEL__", self._t("edit_fertilizer_application")
                    )
                ),
            )

    def _add_record_slots(self, history_table) -> None:
        history_table.add_slot(
            "body-cell-water_changes",
            self._copy_row_context_menu(
                """
            <q-td :props="props">
                <span
                    v-for="(waterChange, index) in props.row.water_changes"
                    :key="waterChange.id"
                >
                    <a
                        href="#"
                        class="text-primary underline cursor-pointer"
                        @click.prevent="$parent.$emit('water-change-edit-click', waterChange.id)"
                    >
                        {{ waterChange.label }}
                        <q-tooltip>__EDIT_LABEL__</q-tooltip>
                    </a>
                    <span v-if="index + 1 < props.row.water_changes.length">; </span>
                </span>
                __CONTEXT_MENU__
            </q-td>
                """.replace("__EDIT_LABEL__", self._t("edit_water_change"))
            ),
        )
        history_table.add_slot(
            "body-cell-notes",
            self._copy_row_context_menu(
                """
            <q-td :props="props">
                <span v-for="(note, index) in props.row.notes" :key="note.id">
                    <a
                        href="#"
                        class="text-primary underline cursor-pointer"
                        @click.prevent="$parent.$emit('note-edit-click', note.id)"
                    >
                        {{ note.preview }}
                        <q-tooltip max-width="400px">
                            <div style="white-space: pre-wrap">{{ note.content }}</div>
                        </q-tooltip>
                    </a>
                    <span v-if="index + 1 < props.row.notes.length"> · </span>
                </span>
                __CONTEXT_MENU__
            </q-td>
                """
            ),
        )

    def _connect_edit_handlers(self, history_table) -> None:
        history_table.on("note-edit-click", self._handle_note_edit)
        history_table.on(
            "measurement-edit-click",
            self._handle_measurement_edit,
        )
        history_table.on(
            "water-change-edit-click",
            self._handle_water_change_edit,
        )
        history_table.on(
            "fertilizer-application-edit-click",
            self._handle_fertilizer_application_edit,
        )

    def _handle_note_edit(self, event) -> None:
        note_type, separator, identifier = str(event.args).rpartition("-")
        if not separator:
            self._on_error(NotFoundError("Note not found."))
            return
        try:
            record_id = int(identifier)
        except ValueError:
            self._on_error(NotFoundError("Note not found."))
            return
        edit_dialogs = self._edit_dialogs_provider()
        if note_type == "note":
            edit_dialogs.open_note(record_id)
        elif note_type == "measurement":
            edit_dialogs.open_measurement(record_id)
        elif note_type == "fertilizer-application":
            edit_dialogs.open_fertilizer_application(record_id)
        else:
            self._on_error(NotFoundError("Note not found."))

    def _handle_measurement_edit(self, event) -> None:
        try:
            measurement_id = int(event.args)
        except (TypeError, ValueError):
            self._on_error(NotFoundError("Measurement not found."))
            return
        self._edit_dialogs_provider().open_measurement(measurement_id)

    def _handle_water_change_edit(self, event) -> None:
        try:
            water_change_id = int(event.args)
        except (TypeError, ValueError):
            self._on_error(NotFoundError("Water change not found."))
            return
        self._edit_dialogs_provider().open_water_change(water_change_id)

    def _handle_fertilizer_application_edit(self, event) -> None:
        try:
            application_id = int(event.args)
        except (TypeError, ValueError):
            self._on_error(NotFoundError("Fertilizer application not found."))
            return
        self._edit_dialogs_provider().open_fertilizer_application(application_id)

    def _note_preview(self, content: str) -> str:
        words = content.split()
        if len(words) <= 6:
            return " ".join(words)
        return f"{' '.join(words[:6])}…"
