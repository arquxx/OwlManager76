# Contributing to OwlManager76

Thanks for helping improve OwlManager76!

## Workflow

1. Fork the repository and create a feature branch from `main`.
2. Keep pull requests focused on a single change or fix.
3. Follow **Conventional Commits** for commit and PR titles:
   - `feat: add Game Pass profile icon preset`
   - `fix: preserve comments when updating Project76Custom.ini`
   - `docs: clarify Steam Deck launch steps`
   - `test: cover nested Strings folder extraction`
4. Ensure all shell scripts (`*.sh`) keep pure **LF** line endings (`.gitattributes` enforces this).
5. Run the test suite and static site verification before opening a PR.

## Local Setup & Checks

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux:   source .venv/bin/activate
pip install -r requirements.txt

# Run unit tests (offscreen Qt)
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
# The same tests, several files at a time (this is what GitHub runs)
QT_QPA_PLATFORM=offscreen python tests/run_parallel.py

# Verify static landing page and Browser Web Studio
python scripts/verify_site.py --static-only
python scripts/verify_app.py --static-only
```

To also run the packaging artifact checks after building:

```bash
python scripts/build_release.py --out-dir dist_release
OWLMANAGER_RELEASE_DIR=dist_release python -m unittest tests/test_packaging.py -v
```

## Text in Two Languages

English is the default and Polish is complete, so new text a user can see needs both:

- **App:** wrap the English text in `tr("...")`, add the Polish to `owlmanager76/locale/pl.json`, then run `python scripts/check_translations.py`.
- **Site and Web Studio:** edit the English page, add the Polish to `scripts/site_pl.json`, then run `python scripts/build_site_pl.py`. Do not edit `site/pl/` by hand.
- **Preset settings:** explain a setting in `owlmanager76/ini_explanations.py`, always with the page that says so. Leave out what you can't back with a source. Then run `python scripts/build_studio_data.py` and `python scripts/build_site_pl.py`.
- Use the names Fallout 76 itself uses in Polish.

## The Site and a New Release

- `python scripts/set_site_release.py <folder>` points the site's download links, sizes, checksums and dates at a published release. The folder holds the release's `release_checksums.json`. Write the "What's new" text by hand.
- `python scripts/make_site_screens.py` takes the app pictures on the site again, in both languages. Run it when one of those windows changes.

## Privacy & Safety Checklist

- Do not commit API keys, tokens, logs, `.venv/`, `dist_release/`, or absolute personal filesystem paths.
- Preserve backup-before-write invariants for INI files and mod config overrides.
- Match the repository's `GPL-3.0-or-later` license.
