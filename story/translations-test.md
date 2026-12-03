---
revisit: true
chapter: Translations
vars: {name: Skye}
choices_from: _shared/menu
---

# Translations

`--translations` writes `src/translations/messages.pot`: one entry for every string a reader sees, each carrying the line it came from

Copy that file to `src/translations/fr.po`, fill in the `msgstr` values, and every build folds them into `story.json.i18n` without ever rewriting the template

The reader picks a language in Settings or follows `?lang=fr`; no state moves, so Back, saves and jump-to-step all keep working

Your name is {name}, and a translation gets the same {name} substitution the source line would have had

## Back to the menu
