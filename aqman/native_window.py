from typing import Any

from nicegui.native.native_mode import _open_window


def open_native_window(*args: Any, **kwargs: Any) -> None:
    try:
        _open_window(*args, **kwargs)
    except KeyboardInterrupt:
        return
