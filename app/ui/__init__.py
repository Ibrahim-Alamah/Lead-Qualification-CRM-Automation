"""UI Localization package for the Capstone Streamlit interface."""

from app.ui.i18n import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    TRANSLATIONS,
    get_direction,
    get_direction_css,
    t,
    translate_channel,
    translate_error_message,
    translate_intent,
    translate_priority,
    translate_status,
    translate_termination,
)

__all__ = [
    "DEFAULT_LANGUAGE",
    "SUPPORTED_LANGUAGES",
    "TRANSLATIONS",
    "get_direction",
    "get_direction_css",
    "t",
    "translate_channel",
    "translate_error_message",
    "translate_intent",
    "translate_priority",
    "translate_status",
    "translate_termination",
]
