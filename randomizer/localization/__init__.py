"""Language selection, catalogs, and display-time translation helpers.

The launcher keeps every persisted value, INI token, mission code, unit ID and
reward identity in English.  Translation therefore happens only when text is
handed to a Tk widget, dialog or tooltip; :func:`tr` and :func:`tr_block` never
mutate game or run data.

Catalogs are plain JSON documents under ``configs/localization`` so players can
adjust translations without touching Python code.  A missing entry always falls
back to the English source text.
"""

import json
import os
import re

DEFAULT_LANGUAGE = 'zh-CN'
SUPPORTED_LANGUAGES = ('zh-CN', 'en')
LANGUAGE_NAMES = {'zh-CN': '简体中文', 'en': 'English'}

_LOCALIZATION_DIR = 'localization'
_CATALOG_FILES = ('zh-CN.json', 'zh-CN.game.json')
_CATALOG_CACHE = {}
_LANGUAGE = None
_INSTALLED = False

# Placeholder written by the extraction tool inside template source strings.
_PLACEHOLDER = '\x01'
_TEMPLATE_RE = re.compile(r'\x01')

#: Translation statistics for diagnostics; ``missing`` keeps the first
#: untranslated UI strings so a developer can extend the catalog.
STATS = {'hits': 0, 'misses': 0, 'patterns': 0, 'missing': []}
_MAX_MISSING_SAMPLES = 400


def _static_config_dirs():
    """Return visible then bundled config directories without importing Tk."""
    from randomizer.config.static import BUNDLED_CONFIG_DIR, STATIC_CONFIG_DIR

    return (STATIC_CONFIG_DIR, BUNDLED_CONFIG_DIR)


def _read_catalog_file(name):
    for base in _static_config_dirs():
        path = base / _LOCALIZATION_DIR / name
        if not path.is_file():
            continue
        try:
            return json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
    return {}


def _catalog_document():
    """Merge every shipped catalog into one document.

    ``zh-CN.json`` (launcher UI strings) wins over ``zh-CN.game.json`` (game
    data names) when both define the same English source.
    """
    if _CATALOG_CACHE:
        return _CATALOG_CACHE
    merged = {
        'strings': {},
        'templates': {},
        'game_strings': {},
        'meta': {},
        'extra_sections': {},
    }
    for name in _CATALOG_FILES:
        document = _read_catalog_file(name)
        if not isinstance(document, dict):
            continue
        sections = document.get('sections')
        if not isinstance(sections, dict):
            sections = document
        strings = sections.get('strings')
        if isinstance(strings, dict):
            target = (
                merged['game_strings']
                if name.endswith('.game.json')
                else merged['strings']
            )
            for key, value in strings.items():
                if isinstance(key, str) and isinstance(value, str) and value:
                    target[key] = value
        templates = sections.get('templates')
        if isinstance(templates, dict):
            merged['templates'].update({
                str(key): str(value)
                for key, value in templates.items()
                if isinstance(key, str) and isinstance(value, str) and value
            })
        meta = sections.get('meta')
        if isinstance(meta, dict):
            merged['meta'].update(meta)
        for section_name, section_value in sections.items():
            if section_name in {'meta', 'strings', 'templates'}:
                continue
            if isinstance(section_value, dict):
                merged['extra_sections'][section_name] = section_value
    merged['strings'].update(merged['game_strings'])
    _CATALOG_CACHE.update(merged)
    _CATALOG_CACHE['pattern_list'] = _compile_templates(merged['templates'])
    return _CATALOG_CACHE


def reload_catalogs():
    """Drop cached catalogs; used after a language or catalog file change."""
    _CATALOG_CACHE.clear()


def _compile_templates(templates):
    """Compile ``'\x01'``-marked English templates into anchored regexes.

    Templates with too little literal text are discarded: matching them would
    translate unrelated values while parsing raw game data.
    """
    compiled = []
    for source, translated in templates.items():
        literals = [part for part in source.split(_PLACEHOLDER) if part]
        literal_length = sum(len(part) for part in literals)
        if literal_length < 3:
            continue
        pieces = source.split(_PLACEHOLDER)
        expression = []
        for index, piece in enumerate(pieces):
            expression.append(re.escape(piece))
            if index != len(pieces) - 1:
                expression.append('(.*?)')
        try:
            pattern = re.compile(''.join(expression) + r'\Z', re.S)
        except re.error:
            continue
        parts = []
        last = 0
        valid = True
        group_count = len(pieces) - 1
        for match in re.finditer(r'\{(\d+)\}', translated):
            if match.start() > last:
                parts.append(('lit', translated[last:match.start()]))
            index = int(match.group(1))
            if index >= group_count:
                valid = False
                break
            parts.append(('idx', index))
            last = match.end()
        if not valid or not any(kind == 'idx' for kind, _ in parts):
            continue
        if last < len(translated):
            parts.append(('lit', translated[last:]))
        compiled.append({
            'source': source,
            'needle': max(literals, key=len),
            'regex': pattern,
            'parts': parts,
            'literal_length': literal_length,
        })
    compiled.sort(key=lambda item: -item['literal_length'])
    return compiled


def available_languages():
    return [
        (code, LANGUAGE_NAMES[code]) for code in SUPPORTED_LANGUAGES
    ]


def resolve_language():
    """Return the configured language code, defaulting to Simplified Chinese."""
    override = os.environ.get('MO_LAUNCHER_LANGUAGE')
    if override in SUPPORTED_LANGUAGES:
        return override
    try:
        from randomizer.config.player import load_config

        configured = str(load_config().get('language') or '').strip()
    except Exception:
        configured = ''
    return configured if configured in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def current_language():
    global _LANGUAGE
    if _LANGUAGE is None:
        _LANGUAGE = resolve_language()
    return _LANGUAGE


def set_language(code):
    """Select the active catalog language for this process."""
    global _LANGUAGE
    _LANGUAGE = code if code in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    reload_catalogs()
    configure_tk_defaults()


def language_is_chinese():
    return current_language().startswith('zh')


def _record_missing(text):
    if not isinstance(text, str) or not text:
        return
    missing = STATS['missing']
    if len(missing) < _MAX_MISSING_SAMPLES and text not in missing:
        missing.append(text)


def _translate_capture(value):
    """Translate a captured placeholder fragment, allowing nested labels."""
    translated = _lookup(value)
    return translated if translated is not None else value


def _match_template(text, catalog, depth):
    for entry in catalog.get('pattern_list') or ():
        if entry['needle'] not in text:
            continue
        match = entry['regex'].match(text)
        if match is None:
            continue
        groups = list(match.groups())
        translated_groups = [
            _translate_capture(group) for group in groups
        ]
        output = []
        for kind, value in entry['parts']:
            if kind == 'lit':
                output.append(value)
            else:
                output.append(translated_groups[value])
        STATS['patterns'] += 1
        return ''.join(output)
    return None


def _lookup(text):
    """Exact catalog match (no pattern matching) or ``None``."""
    catalog = _catalog_document()
    translated = catalog['strings'].get(text)
    if isinstance(translated, str) and translated:
        return translated
    return None


def _split_segments(text):
    for delimiter in (' • ', ' — ', ' – ', ' - ', ' · ', ': ', '; ', '：', '；'):
        if delimiter in text:
            parts = text.split(delimiter)
            if len(parts) > 1 and all(part.strip() for part in parts):
                return delimiter, parts
    return None, None


def translate_line(text):
    """Translate one single-line display string with fallback to English."""
    if not isinstance(text, str) or not text:
        return text
    if not language_is_chinese():
        return text
    catalog = _catalog_document()
    if not catalog['strings'] and not catalog['templates']:
        return text
    cached = catalog.get('line_cache', {})
    if text in cached:
        return cached[text]
    translated = _lookup(text)
    if translated is None:
        translated = _match_template(text, catalog, 2)
    if translated is None:
        delimiter, parts = _split_segments(text)
        if delimiter is not None:
            pieces = [_lookup(part) for part in parts]
            if any(piece is not None for piece in pieces):
                translated = delimiter.join(
                    piece if piece is not None else original
                    for piece, original in zip(pieces, parts)
                )
    if translated is None:
        translated = text
        STATS['misses'] += 1
        _record_missing(text)
    else:
        STATS['hits'] += 1
    if len(cached) < 60000:
        cached[text] = translated
        catalog['line_cache'] = cached
    return translated


def tr(text):
    """Translate a display string, returning the English source on a miss."""
    if not isinstance(text, str) or not text:
        return text
    if not language_is_chinese():
        return text
    return translate_line(text)


def tr_block(text):
    """Translate multi-line display text (tooltips, logs, briefings).

    Whole-string templates are tried first so translated paragraphs keep their
    intended flow; otherwise each line is translated independently.
    """
    if not isinstance(text, str) or not text or not language_is_chinese():
        return text
    direct = _lookup(text)
    if direct is not None:
        return direct
    if '\n' not in text:
        return translate_line(text)
    catalog = _catalog_document()
    matched = _match_template(text, catalog, 2)
    if matched is not None:
        return matched
    lines = text.split('\n')
    translated = []
    changed = False
    for line in lines:
        if not line.strip():
            translated.append(line)
            continue
        result = translate_line(line)
        if result != line:
            changed = True
        translated.append(result)
    return '\n'.join(translated) if changed else text


def tr_values(values):
    """Translate every string entry of a sequence, preserving non-strings."""
    if not isinstance(values, (list, tuple)):
        return values
    result = [
        tr(value) if isinstance(value, str) else value for value in values
    ]
    return tuple(result) if isinstance(values, tuple) else result


def language_label(value):
    """Return the display label for a stored choice value."""
    label = tr(value) if isinstance(value, str) else value
    return label if isinstance(label, str) else value


def language_value(label, candidates):
    """Return the stored English value matching a translated combobox label."""
    if label is None:
        return label
    for candidate in candidates:
        display = tr(candidate) if isinstance(candidate, str) else candidate
        if display == label:
            return candidate
    return label


def catalog_summary():
    catalog = _catalog_document()
    return {
        'language': current_language(),
        'ui_strings': len(catalog['strings']),
        'templates': len(catalog['templates']),
        'game_strings': len(catalog['game_strings']),
    }


def install():
    """Install display-time translation for this process (idempotent)."""
    global _INSTALLED
    if _INSTALLED:
        return
    current_language()
    if language_is_chinese():
        from .tk_support import install as install_tk

        install_tk()
    _INSTALLED = True


def language_display_name(code):
    return LANGUAGE_NAMES.get(code, code)


def save_language(code):
    """Persist one supported language choice in the player config."""
    if code not in SUPPORTED_LANGUAGES:
        return False
    try:
        from randomizer.config.player import load_config, save_config

        config = load_config()
        config['language'] = code
        save_config(config)
        return True
    except Exception:
        return False


def configure_tk_defaults():
    """Apply fonts that render Chinese text well when this language needs it."""
    if not language_is_chinese():
        return
    try:
        from tkinter import font as tkfont

        families = set(tkfont.families())
    except Exception:
        return
    for family in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI'):
        if family in families:
            try:
                tkfont.nametofont('TkDefaultFont').configure(family=family)
                tkfont.nametofont('TkTextFont').configure(family=family)
                tkfont.nametofont('TkMenuFont').configure(family=family)
                tkfont.nametofont('TkHeadingFont').configure(family=family)
            except Exception:
                pass
            break
