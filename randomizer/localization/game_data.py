"""Localized Mental Omega game-data names and campaign text.

The launcher keeps mission codes, unit ids and English titles in its data
structures.  These helpers only produce display strings: official Simplified
Chinese names from the game's official language pack (shipped as
``configs/localization/zh-CN.game.json``) with an English fallback whenever a
mission or unit is not present in the pack (for example optional fan missions).
"""

from . import _catalog_document, language_is_chinese, tr

_UNKNOWN = object()


def _section(name):
    catalog = _catalog_document()
    sections = catalog.get('extra_sections') or {}
    value = sections.get(name)
    return value if isinstance(value, dict) else {}


def mission_code(mission):
    if isinstance(mission, dict):
        return str(mission.get('code') or '').upper()
    return str(mission or '').upper()


def localized_mission_title(mission, fallback=None):
    """Return the official Chinese campaign title for a mission.

    ``mission`` may be a mission dict or a mission code.  The fallback chain is
    Chinese title by code, the mission's English title, then the caller's
    fallback.
    """
    if not language_is_chinese():
        if isinstance(mission, dict):
            return mission.get('title') or fallback
        return fallback
    code = mission_code(mission)
    titles = _section('mission_titles_by_code')
    translated = titles.get(code) if code else None
    if isinstance(translated, str) and translated:
        return translated
    if isinstance(mission, dict):
        title = mission.get('title')
        if title:
            return tr(title)
    return fallback


def localized_mission_briefing(mission):
    """Return the official Chinese briefing ('' when the mission is unknown)."""
    if not language_is_chinese():
        return ''
    code = mission_code(mission)
    if not code:
        return ''
    briefings = _section('mission_briefings')
    value = briefings.get(code)
    if isinstance(value, str) and value.strip():
        return value
    return ''


def localized_mission_load_message(mission):
    """Return the official Chinese loading line ('' when unknown)."""
    if not language_is_chinese():
        return ''
    code = mission_code(mission)
    if not code:
        return ''
    messages = _section('mission_load_messages')
    value = messages.get(code)
    if isinstance(value, str) and value.strip():
        return value
    return ''


def localized_briefing_text(mission):
    """Return briefing text for display, preferring the official translation.

    The official briefing paragraphs already include the objective lines, so a
    caller may skip its separate objective list when this returns a value.
    """
    official = localized_mission_briefing(mission)
    if official:
        return official
    if isinstance(mission, dict):
        return str(mission.get('briefing') or '').strip()
    return ''


def briefing_includes_objectives(mission):
    """True when the official briefing already lists the mission objectives."""
    return bool(localized_mission_briefing(mission))


def localized_game_name(text):
    """Translate one game-data display name (unit, building, power...)."""
    return tr(text)


__all__ = [
    'localized_mission_title',
    'localized_mission_briefing',
    'localized_mission_load_message',
    'localized_briefing_text',
    'briefing_includes_objectives',
    'localized_game_name',
    'mission_code',
]
