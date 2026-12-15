from unittest.mock import Mock

from aqman import native_window


def test_native_window_handles_keyboard_interrupt(monkeypatch) -> None:
    open_window = Mock(side_effect=KeyboardInterrupt)
    monkeypatch.setattr(native_window, "_open_window", open_window)

    native_window.open_native_window("protocol", "host", 8000, "title", 800, 600, False, False)

    open_window.assert_called_once_with(
        "protocol",
        "host",
        8000,
        "title",
        800,
        600,
        False,
        False,
    )
