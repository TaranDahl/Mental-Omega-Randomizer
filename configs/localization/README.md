# Launcher localisation catalogs

This folder holds display-time translations for the launcher.  Game and run
data always stay English on disk (mission codes, unit IDs, reward names, INI
tokens, saved state); the catalogs below are only consulted when text is
handed to a Tk widget, dialog or tooltip.

| File | Contents |
| --- | --- |
| `zh-CN.json` | Launcher UI: labels, buttons, settings, help, dialogs, log text. |
| `zh-CN.game.json` | Mental Omega game data names: units, missions, powers, factions. |

Both files use the same shape:

```json
{
  "sections": {
    "strings": { "English source": "中文译文" },
    "templates": { "Loaded \u0001 missions": "已加载 \u0001 个任务" }
  }
}
```

* `strings` are exact matches.  A missing key falls back to English, so it is
  safe to translate only part of the UI.
* `templates` are single-line strings composed with `str.format`-style
  placeholders.  The extraction tool writes `\u0001` (a control character that
  cannot appear in normal UI text) where the runtime value is inserted.
  Keep one marker per runtime value; they are substituted in order and the
  captured text is itself translated when a matching catalog entry exists.

Entries from `zh-CN.game.json` are merged after `zh-CN.json`, so a UI entry
wins when the same English text appears in both files.

Select the language in the launcher under **Appearance & Hidden Settings →
Language**.  The choice is stored in `configs/player/mental_omega_randomizer.yaml`
as `language: zh-CN`; `en` disables translation entirely.
