# Translation catalogs

Generate the template `po/hamster.pot` (git-ignored; do not commit it) with
`python3 maintenance/update_pot.py` from the repository root. Do not use
`intltool-update --pot`: it depends on gettext's bundled Glade rules, which
miss the `translatable="1"` attributes in our `.ui` files on gettext 0.21,
while `maintenance/update_pot.py` uses the repository's ITS rules in `po/its/`
and produces the same complete template on gettext 0.21 and later.
`tests/test_i18n_template.py` checks the template and that merging it keeps
existing translations.

## Updating one language

Generate the template, then merge and check the catalog:

```bash
python3 maintenance/update_pot.py
msgmerge --update --backup=none --no-fuzzy-matching po/xx.po po/hamster.pot
msgfmt -c -o /dev/null po/xx.po
git diff -- po/xx.po
```

Review the diff before committing. `--no-fuzzy-matching` avoids marking
unreviewed guesses as fuzzy translations.

## Adding sources and languages

- New source file with translatable strings: add it to `po/POTFILES.in`
  (keep the list sorted). If the file should not be translated, list it in
  `po/POTFILES.skip` instead.
- New language: add its locale code to `po/LINGUAS` and add `po/xx.po`.

Desktop strings from `data/org.gnome.Hamster.GUI.desktop.in` are in the
template, but they are not used at runtime yet (#741).
