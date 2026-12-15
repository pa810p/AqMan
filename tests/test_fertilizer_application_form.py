from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from aqman.services import NotFoundError, ValidationError
from aqman.ui.components import fertilizer_application_form as form_module
from aqman.ui.components.fertilizer_application_form import (
    FertilizerApplicationForm,
)
from component_ui import install_datetime_picker, install_ui


def _missing_aquarium(_aquarium_id: int):
    raise NotFoundError("Aquarium not found.")


def _make_fertilizer(
    fertilizer_id: int = 7,
    *,
    default_target_increase_ppm: float = 5,
    effects=None,
):
    parameter = SimpleNamespace(id=1, name="NO3", unit="mg/L")
    return SimpleNamespace(
        id=fertilizer_id,
        name=f"Fertilizer {fertilizer_id}",
        dose_ml_per_100l=10,
        effects=effects
        if effects is not None
        else [
            SimpleNamespace(
                parameter_id=1,
                ppm_per_dose=10,
                parameter=parameter,
                default_target_increase_ppm=default_target_increase_ppm,
            )
        ],
    )


def _make_form(monkeypatch, *, aquarium_provider=None, aquarium_id: int = 3):
    install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)
    aquarium = SimpleNamespace(id=aquarium_id, volume_liters=100)
    service = SimpleNamespace(
        get_aquarium=aquarium_provider or (lambda _aquarium_id: aquarium)
    )
    return FertilizerApplicationForm(service, lambda: aquarium_id, "en", lambda _: None)


def test_actual_dose_updates_target_effect_preview_without_changing_inputs(
    monkeypatch,
) -> None:
    install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)
    target_effect = SimpleNamespace(
        parameter_id=1,
        ppm_per_dose=10,
        parameter=SimpleNamespace(name="NO3", unit="mg/L"),
        default_target_increase_ppm=None,
    )
    other_effect = SimpleNamespace(
        parameter_id=2,
        ppm_per_dose=1.5,
        parameter=SimpleNamespace(name="PO4", unit="mg/L"),
        default_target_increase_ppm=None,
    )
    fertilizer = _make_fertilizer(effects=[target_effect, other_effect])
    aquarium = SimpleNamespace(id=3, volume_liters=180 / 0.85)
    form = FertilizerApplicationForm(
        SimpleNamespace(get_aquarium=lambda _aquarium_id: aquarium),
        lambda: aquarium.id,
        "en",
        lambda _: None,
    )
    form.set_fertilizers([fertilizer])

    form._actual_dose.value = 4.5

    assert form._target_effect_preview.text == "NO₃: +2.5 ppm"
    assert form._other_effects.text == "PO₄: +0.375 ppm"
    assert form._actual_dose.value == 4.5
    assert form._target_increase.value == 5

    form._actual_dose.value = 9

    assert form._target_effect_preview.text == "NO₃: +5 ppm"
    assert form._actual_dose.value == 9
    assert form._target_increase.value == 5

    form._actual_dose.value = None
    assert form._target_effect_preview.text == "—"
    assert form._other_effects.text == form._t("fertilizer_effects_unavailable")


def test_form_selects_fertilizers_and_exposes_valid_values(monkeypatch) -> None:
    fake_ui = install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)
    parameter = SimpleNamespace(id=1, name="NO3", unit="mg/L")
    effect = SimpleNamespace(
        parameter_id=1,
        ppm_per_dose=10,
        parameter=parameter,
        default_target_increase_ppm=7.5,
    )
    fertilizer = SimpleNamespace(
        id=7,
        name="Nitrate",
        dose_ml_per_100l=10,
        effects=[effect],
    )
    aquarium = SimpleNamespace(id=3, volume_liters=100)
    service = SimpleNamespace(get_aquarium=lambda _aquarium_id: aquarium)
    saved = []
    form = FertilizerApplicationForm(service, lambda: 3, "en", saved.append)
    form.set_fertilizers([fertilizer])

    assert form._fertilizer.options == {7: "Nitrate"}
    assert form._fertilizer.value == 7
    assert form._target_parameter.options == {1: "NO3 (mg/L)"}
    assert form._target_parameter.value == 1
    assert form._target_increase.value == 7.5
    assert form._actual_dose.value is not None
    form._notes.value = "After water change"
    values = form.values
    assert (
        values.fertilizer_id,
        values.fertilizer_name,
        values.actual_dose_ml,
        values.notes,
    ) == (
        7,
        "Nitrate",
        form._actual_dose.value,
        "After water change",
    )
    fake_ui.by_label(form._t("save_fertilizer_application")).on_click()
    assert saved == [form]
    form.reset_after_save()
    assert form._notes.value == ""
    assert form._datetime.value.tzinfo is not None

    form.set_fertilizers([])
    assert form._fertilizer.options == {}
    assert form._fertilizer.value is None
    assert form._recommended_dose.text == form._t("fertilizer_dose_unavailable")
    assert form._actual_dose.value is None
    assert form._target_effect_preview.text == "—"
    assert form._other_effects.text == form._t("fertilizer_effects_unavailable")


def test_fertilizer_without_effects_can_be_dosed_manually(monkeypatch) -> None:
    form = _make_form(monkeypatch)
    fertilizer = _make_fertilizer(effects=[])
    form.set_fertilizers([fertilizer])

    assert form._target_parameter.options == {}
    assert form._recommended_dose.text == form._t("fertilizer_dose_unavailable")

    form._actual_dose.value = 10

    assert form.values.actual_dose_ml == 10
    assert form.values.fertilizer_name == fertilizer.name


def test_selecting_fertilizer_loads_its_default_target(monkeypatch) -> None:
    install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)
    parameter = SimpleNamespace(id=1, name="NO3", unit="mg/L")
    fertilizers = [
        SimpleNamespace(
            id=1,
            name="First",
            dose_ml_per_100l=10,
            effects=[
                SimpleNamespace(
                    parameter_id=1,
                    ppm_per_dose=10,
                    parameter=parameter,
                    default_target_increase_ppm=4.5,
                )
            ],
        ),
        SimpleNamespace(
            id=2,
            name="Second",
            dose_ml_per_100l=10,
            effects=[
                SimpleNamespace(
                    parameter_id=1,
                    ppm_per_dose=10,
                    parameter=parameter,
                    default_target_increase_ppm=12,
                )
            ],
        ),
    ]
    form = FertilizerApplicationForm(
        SimpleNamespace(get_aquarium=lambda _aquarium_id: None),
        lambda: 1,
        "en",
        lambda _: None,
    )

    form.set_fertilizers(fertilizers)
    assert form._target_increase.value == 4.5

    form._fertilizer.value = 2

    assert form._target_increase.value == 12


def test_target_parameter_selects_its_own_default_increase(monkeypatch) -> None:
    install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)
    no3 = SimpleNamespace(id=1, name="NO3", unit="mg/L")
    potassium = SimpleNamespace(id=2, name="K", unit="ppm")
    fertilizer = SimpleNamespace(
        id=1,
        name="Multi",
        dose_ml_per_100l=10,
        effects=[
            SimpleNamespace(
                parameter_id=1,
                ppm_per_dose=10,
                parameter=no3,
                default_target_increase_ppm=15,
            ),
            SimpleNamespace(
                parameter_id=2,
                ppm_per_dose=2,
                parameter=potassium,
                default_target_increase_ppm=5,
            ),
        ],
    )
    form = FertilizerApplicationForm(
        SimpleNamespace(get_aquarium=lambda _aquarium_id: None),
        lambda: 1,
        "en",
        lambda _: None,
    )
    form.set_fertilizers([fertilizer])

    assert form._target_parameter.value == 1
    assert form._target_increase.value == 15

    form._target_parameter.value = 2
    form._target_parameter.on_change(None)

    assert form._target_increase.value == 5


@pytest.mark.parametrize(
    ("fertilizer_id", "dose", "message"),
    [
        (None, 5, "Select a fertilizer first."),
        ("bad", 5, "Select a fertilizer first."),
        (1, None, "Actual fertilizer dose must be a number."),
    ],
)
def test_values_reject_invalid_fertilizer_or_actual_dose(
    monkeypatch, fertilizer_id, dose, message
) -> None:
    form = _make_form(monkeypatch, aquarium_provider=_missing_aquarium)
    form._fertilizer.value = fertilizer_id
    form._actual_dose.value = dose

    with pytest.raises(ValidationError, match=message):
        form.values


def test_values_reject_fertilizer_not_in_current_options(monkeypatch) -> None:
    form = _make_form(monkeypatch, aquarium_provider=_missing_aquarium)
    form._fertilizer.value = 1
    form._actual_dose.value = 5

    with pytest.raises(ValidationError, match="Select a fertilizer first"):
        form.values


def test_recommendation_falls_back_and_logs_when_aquarium_is_missing(
    monkeypatch,
) -> None:
    logger = Mock()
    monkeypatch.setattr(form_module, "logger", logger)
    form = _make_form(monkeypatch, aquarium_provider=_missing_aquarium, aquarium_id=99)

    form.set_fertilizers([_make_fertilizer()])

    assert form._recommended_dose.text == form._t("fertilizer_dose_unavailable")
    assert form._actual_dose.value is None
    assert form._other_effects.text == form._t("fertilizer_effects_unavailable")
    assert form._current_aquarium() is None
    logger.warning.assert_called_with(
        "Selected aquarium id=%s no longer exists.", 99
    )


def test_missing_aquarium_selection_is_not_logged_as_a_warning(monkeypatch) -> None:
    logger = Mock()
    monkeypatch.setattr(form_module, "logger", logger)
    install_ui(monkeypatch, form_module)
    install_datetime_picker(monkeypatch, form_module)

    def no_selection() -> int:
        raise ValidationError("Select an aquarium first.")

    form = FertilizerApplicationForm(
        SimpleNamespace(get_aquarium=_missing_aquarium), no_selection, "en", lambda _: None
    )
    form.set_fertilizers([_make_fertilizer()])

    assert form._recommended_dose.text == form._t("fertilizer_dose_unavailable")
    logger.warning.assert_not_called()


def test_changing_target_increase_recomputes_the_recommended_dose(monkeypatch) -> None:
    form = _make_form(monkeypatch)
    form.set_fertilizers([_make_fertilizer()])

    form._target_increase.value = 10

    assert form._actual_dose.value == 8.5


def test_set_fertilizers_keeps_user_inputs_when_selection_is_unchanged(
    monkeypatch,
) -> None:
    form = _make_form(monkeypatch)
    form.set_fertilizers([_make_fertilizer(default_target_increase_ppm=5)])
    form._target_increase.value = 8
    form._actual_dose.value = 3.3

    form.set_fertilizers([_make_fertilizer(default_target_increase_ppm=5)])

    assert form._fertilizer.value == 7
    assert form._target_increase.value == 8
    assert form._actual_dose.value == 3.3
    assert form._recommended_dose.text != form._t("fertilizer_dose_unavailable")


def test_set_fertilizers_applies_defaults_when_selection_changes(monkeypatch) -> None:
    form = _make_form(monkeypatch)
    first = _make_fertilizer(1, default_target_increase_ppm=4)
    second = _make_fertilizer(2, default_target_increase_ppm=9)
    form.set_fertilizers([first, second])
    form._target_increase.value = 7

    form.set_fertilizers([second])

    assert form._fertilizer.value == 2
    assert form._target_increase.value == 9
