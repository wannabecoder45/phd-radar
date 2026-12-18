# private/

This folder is ignored by git (only this README is tracked). Keep personal files here while working locally:

- `watchlist_import.json`: written by `python -m radar import-watchlist`, holds contact history, notes and reminders from your watchlist. Import it in the website under Settings, then delete it or keep it outside the repository.
- your private profile file, if you keep a copy next to the code.

Never move these files anywhere else in the repository. `scripts/privacy_guard.py` and the GitHub workflows refuse to publish them.
