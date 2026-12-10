# The language of the app comes from the core

The app shows its texts in German or English from a dictionary, like `i18n.py` in the core, with singular and plural. There is one source for the language: the setting `language` of the core (`auto`, `de`, `en`). `tokentempo json` delivers the resolved language (`language`) and the stored choice (`language_setting`, so the switch shows what is set), and the app offers a switch (Automatic, German, English) that sets it through a named call of the shell, `config language <value>`. Statusline, command line and app then speak the same language.

The shell lists each value as an entry in its fixed list ([ADR 0011](0011-no-free-exec-a-fixed-list-in-the-shell.md)): `config language auto`, `de`, `en`. `set_config` accepts only these three values for `language` and fails otherwise.

## Considered Options

**The language of the browser or the system for the app** was rejected: it would make a second source, and the statusline and the app could show different languages.

**Texts spread through the code of the interface** (as before) were rejected: the dictionary keeps all texts of the app in one place, so English documentation and German interface texts do not drift apart.

## Consequences

A new text needs entries in both languages. The core decides what `auto` means. Without a core the app has no source and uses English, the fallback of the core. After a change the app reads the answer again and builds every text, the menu bar item and the app menu anew; the settings dialog stays open. A core that does not name a language is older than the app: the switch is off and the dialog says to reinstall the core. Building the app refreshes an installed core so the two do not drift apart.
