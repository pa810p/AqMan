from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from nicegui import ui

from aqman.fertilizer_calculations import (
    MIN_TARGET_INCREASE_PPM,
    calculate_predicted_effects,
    calculate_recommended_dose_ml,
    net_volume_liters,
)
from aqman.logger import get_logger
from aqman.models import DEFAULT_TARGET_INCREASE_PPM, Aquarium, Fertilizer, FertilizerEffect
from aqman.services import (
    AquariumService,
    NotFoundError,
    ValidationError,
)
from aqman.ui.components.translated_component import TranslatedComponent
from aqman.ui.components.date_time_picker import DateTimePicker
from aqman.ui.components.select_options import retain_or_first_option

logger = get_logger(__name__)

_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_NO_PREVIEW = "—"


@dataclass(frozen=True)
class FertilizerApplicationValues:
    timestamp: datetime
    fertilizer_id: int
    fertilizer_name: str
    actual_dose_ml: float
    notes: str | None


def _format_parameter_name(name: str) -> str:
    return name.translate(_SUBSCRIPT_DIGITS)


def _as_id(value: object) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class FertilizerApplicationForm(TranslatedComponent):
    def __init__(
        self,
        aquarium_service: AquariumService,
        aquarium_id_provider: Callable[[], int],
        language: str,
        on_save: Callable[[FertilizerApplicationForm], None],
        show_time: bool = True,
    ) -> None:
        self._aquarium_service = aquarium_service
        self._aquarium_id_provider = aquarium_id_provider
        self._language = language
        self._on_save = on_save
        self._fertilizers: dict[int, Fertilizer] = {}

        with ui.card().classes("w-full"):
            ui.label(self._t("new_fertilizer_application")).classes("text-h6")
            self._datetime = DateTimePicker(
                self._t("date_time"),
                show_time=show_time,
            )
            self._fertilizer = ui.select(
                {},
                label=self._t("fertilizer"),
            ).classes("w-full")
            self._target_parameter = ui.select(
                {},
                label=self._t("fertilizer_target_parameter"),
            ).classes("w-full")
            self._target_increase = ui.number(
                self._t("fertilizer_target_increase"),
                value=DEFAULT_TARGET_INCREASE_PPM,
                min=MIN_TARGET_INCREASE_PPM,
            ).classes("w-full")
            self._recommended_dose = ui.label(
                self._t("fertilizer_dose_unavailable")
            ).classes("text-body2")
            self._actual_dose = ui.number(
                self._t("fertilizer_actual_dose"),
                min=0,
            ).classes("w-full")
            self._target_effect_preview = ui.label(_NO_PREVIEW).classes("text-body2")
            self._other_effects = ui.label(
                self._t("fertilizer_effects_unavailable")
            ).classes("text-body2")
            self._notes = ui.textarea(self._t("optional_note")).classes("w-full")
            ui.button(
                self._t("save_fertilizer_application"),
                icon="save",
                on_click=lambda: self._on_save(self),
            )

        self._fertilizer.on_value_change(lambda _: self._apply_selected_fertilizer())
        self._target_parameter.on_value_change(
            lambda _: self._apply_target_parameter_default()
        )
        self._target_increase.on_value_change(
            lambda _: self._refresh_recommendation()
        )
        self._actual_dose.on_value_change(
            lambda _: self._refresh_effect_preview()
        )

    @property
    def values(self) -> FertilizerApplicationValues:
        fertilizer_id = self._selected_fertilizer_id()
        if fertilizer_id is None:
            raise ValidationError("Select a fertilizer first.")
        actual_dose_ml = self._actual_dose.value
        if actual_dose_ml is None:
            raise ValidationError("Actual fertilizer dose must be a number.")
        fertilizer = self._fertilizers.get(fertilizer_id)
        if fertilizer is None:
            raise ValidationError("Select a fertilizer first.")
        return FertilizerApplicationValues(
            timestamp=self._datetime.value,
            fertilizer_id=fertilizer_id,
            fertilizer_name=fertilizer.name,
            actual_dose_ml=actual_dose_ml,
            notes=self._notes.value,
        )

    def set_fertilizers(self, fertilizers: list[Fertilizer]) -> None:
        previous_fertilizer_id = self._selected_fertilizer_id()
        self._fertilizers = {fertilizer.id: fertilizer for fertilizer in fertilizers}
        fertilizer_options = {
            fertilizer.id: fertilizer.name for fertilizer in fertilizers
        }
        self._fertilizer.options = fertilizer_options
        self._fertilizer.value = retain_or_first_option(
            self._fertilizer.value,
            fertilizer_options,
        )
        self._fertilizer.update()
        if self._selected_fertilizer_id() == previous_fertilizer_id:
            # The selection handler does not fire, so keep the user's inputs
            # and only refresh what depends on the reloaded fertilizer data.
            self._refresh_target_parameter_options()
            self._refresh_recommendation(overwrite_actual_dose=False)

    def reset_after_save(self) -> None:
        self._notes.value = ""
        self.refresh_datetime()

    def refresh_datetime(self) -> None:
        self._datetime.set_to_now()

    def _apply_selected_fertilizer(self) -> None:
        self._refresh_target_parameter_options(prefer_default_target=True)
        self._apply_target_parameter_default()
        self._refresh_recommendation()

    def _refresh_target_parameter_options(
        self,
        *,
        prefer_default_target: bool = False,
    ) -> None:
        fertilizer = self._selected_fertilizer()
        effect_options = (
            {
                effect.parameter_id: (
                    f"{effect.parameter.name} ({effect.parameter.unit})"
                )
                for effect in fertilizer.effects
            }
            if fertilizer is not None
            else {}
        )
        self._target_parameter.options = effect_options
        preferred_parameter_id = (
            next(
                (
                    effect.parameter_id
                    for effect in fertilizer.effects
                    if effect.default_target_increase_ppm is not None
                ),
                None,
            )
            if prefer_default_target and fertilizer is not None
            else None
        )
        if preferred_parameter_id in effect_options:
            self._target_parameter.value = preferred_parameter_id
        else:
            self._target_parameter.value = retain_or_first_option(
                self._target_parameter.value,
                effect_options,
            )
        self._target_parameter.update()

    def _apply_target_parameter_default(self) -> None:
        fertilizer = self._selected_fertilizer()
        effect = (
            self._selected_target_effect(fertilizer)
            if fertilizer is not None
            else None
        )
        self._target_increase.value = (
            effect.default_target_increase_ppm
            if effect is not None
            and effect.default_target_increase_ppm is not None
            else DEFAULT_TARGET_INCREASE_PPM
        )
        self._target_increase.update()
        self._refresh_recommendation()

    def _selected_fertilizer_id(self) -> int | None:
        return _as_id(self._fertilizer.value)

    def _selected_fertilizer(self) -> Fertilizer | None:
        fertilizer_id = self._selected_fertilizer_id()
        return None if fertilizer_id is None else self._fertilizers.get(fertilizer_id)

    def _selected_target_effect(self, fertilizer: Fertilizer) -> FertilizerEffect | None:
        target_parameter_id = _as_id(self._target_parameter.value)
        return next(
            (
                effect
                for effect in fertilizer.effects
                if effect.parameter_id == target_parameter_id
            ),
            None,
        )

    def _current_aquarium(self) -> Aquarium | None:
        try:
            aquarium_id = self._aquarium_id_provider()
        except ValidationError:
            return None
        try:
            return self._aquarium_service.get_aquarium(aquarium_id)
        except NotFoundError:
            logger.warning("Selected aquarium id=%s no longer exists.", aquarium_id)
            return None

    def _set_actual_dose(self, value: float | None) -> None:
        self._actual_dose.value = value
        self._actual_dose.update()

    def _calculate_recommendation(self) -> tuple[float, float] | None:
        fertilizer = self._selected_fertilizer()
        aquarium = self._current_aquarium()
        if fertilizer is None or aquarium is None:
            return None
        target_effect = self._selected_target_effect(fertilizer)
        if target_effect is None:
            return None
        try:
            recommended_dose = calculate_recommended_dose_ml(
                gross_volume_liters=aquarium.volume_liters,
                dose_ml_per_100l=fertilizer.dose_ml_per_100l,
                target_effect_ppm_per_dose=target_effect.ppm_per_dose,
                target_increase_ppm=self._target_increase.value,
            )
            return recommended_dose, net_volume_liters(aquarium.volume_liters)
        except (TypeError, ValueError):
            return None

    def _refresh_recommendation(self, *, overwrite_actual_dose: bool = True) -> None:
        recommendation = self._calculate_recommendation()
        if recommendation is None:
            self._recommended_dose.text = self._t("fertilizer_dose_unavailable")
            recommended_dose = None
        else:
            recommended_dose, net_volume = recommendation
            self._recommended_dose.text = self._t(
                "fertilizer_recommended_dose",
                dose=recommended_dose,
                net_volume=net_volume,
            )
        if overwrite_actual_dose:
            self._set_actual_dose(recommended_dose)
        self._refresh_effect_preview()

    def _predict_effects(self, fertilizer: Fertilizer) -> dict[int, float] | None:
        aquarium = self._current_aquarium()
        actual_dose_ml = self._actual_dose.value
        if aquarium is None or actual_dose_ml is None:
            return None
        try:
            return calculate_predicted_effects(
                gross_volume_liters=aquarium.volume_liters,
                dose_ml_per_100l=fertilizer.dose_ml_per_100l,
                actual_dose_ml=actual_dose_ml,
                effects={
                    effect.parameter_id: effect.ppm_per_dose
                    for effect in fertilizer.effects
                },
            )
        except (TypeError, ValueError):
            return None

    def _refresh_effect_preview(self) -> None:
        fertilizer = self._selected_fertilizer()
        target_parameter_id = _as_id(self._target_parameter.value)
        predicted_effects = (
            self._predict_effects(fertilizer) if fertilizer is not None else None
        )
        if (
            fertilizer is None
            or target_parameter_id is None
            or predicted_effects is None
        ):
            self._target_effect_preview.text = _NO_PREVIEW
            self._other_effects.text = self._t("fertilizer_effects_unavailable")
            return
        target_effect = predicted_effects.get(target_parameter_id)
        parameter_names = {
            effect.parameter_id: _format_parameter_name(effect.parameter.name)
            for effect in fertilizer.effects
        }
        target_parameter_name = parameter_names.get(target_parameter_id)
        self._target_effect_preview.text = (
            self._t(
                "fertilizer_effect_line",
                parameter=target_parameter_name,
                ppm=target_effect,
            )
            if target_effect is not None and target_parameter_name is not None
            else _NO_PREVIEW
        )
        remaining_effects = [
            self._t(
                "fertilizer_effect_line",
                parameter=parameter_names[parameter_id],
                ppm=ppm,
            )
            for parameter_id, ppm in predicted_effects.items()
            if parameter_id != target_parameter_id
        ]
        self._other_effects.text = (
            "; ".join(remaining_effects)
            if remaining_effects
            else self._t("no_other_fertilizer_effects")
        )
