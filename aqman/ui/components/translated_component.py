from aqman.translations import translate


class TranslatedComponent:
    """Adds translation of UI texts to components that define `_language`."""

    _language: str

    def _t(self, key: str, **values: object) -> str:
        return translate(self._language, key, **values)
