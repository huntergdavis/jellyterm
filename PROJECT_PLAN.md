# jellyterm Signoff And Release Plan

This plan keeps the current local hardening work separate from the later GitHub and setupkde integration work.

## Phase 1: Local Signoff

- Install locally with `scripts/install.sh`.
- Run with `scripts/run.sh`.
- Connect only through local TUI input. Do not paste Jellyfin passwords, API keys, access tokens, private keys, or Quick Connect codes into chat.
- For normal HTTPS, use the server URL and login normally.
- For self-signed HTTPS, use `TLS / Certificate` > `Trust current HTTPS certificate`, verify the displayed fingerprint through an out-of-band channel if possible, then log in.
- Confirm library browsing works for movies, shows, music, and mixed folders.
- Confirm a very large music library opens quickly and loads additional pages while scrolling.
- Confirm playback works with the desired backend. Prefer `mpv-terminal` for the default install; VLC, system handlers, plain `mpv`, GStreamer, and `ffplay` are fallbacks.
- Confirm starting a second movie stops the previous active stream instead of leaving two local proxy streams running.
- Confirm the TUI must stay open during playback because the token-hiding loopback proxy lives in the app process.

## Phase 2: Hardening Before GitHub

- Add a real license file matching `pyproject.toml`.
- Add CI for Python 3.11 through current stable Python.
- Add lint/type tooling if we want it, ideally with no runtime dependencies.
- Add an explicit security section covering local token storage, TLS pinning, and the loopback proxy model.
- Add a release checklist: tests, install smoke test, clean tree, version bump, changelog.
- Decide whether to keep `curses` or move to Textual before public release. Curses is dependency-light; Textual is richer but increases dependency and packaging surface.

## Phase 3: GitHub Publish

- Initialize git if needed.
- Commit the signed-off local state.
- Create the GitHub repository.
- Push `main`.
- Add repository metadata and README badges after CI exists.
- Tag the first alpha release, probably `v0.1.0`.

## Phase 4: setupkde Integration After Signoff

- Update the setupkde repository to clone or update this repo into a stable local path, such as `$HOME/src/jellyterm`.
- Call `scripts/install.sh`; no flags are required for the default `mpv-terminal` system package install.
- Add a KDE launcher desktop entry that runs `scripts/run.sh` in Konsole or the configured terminal.
- Install an icon under the user icon directory or reuse a packaged asset once we add one.
- Add idempotence checks so rerunning setupkde updates the checkout and refreshes the venv without duplicating launchers.
- Add uninstall/update notes.

## Signoff Criteria

- You can install from a clean checkout with one command.
- You can run from the launcher or `scripts/run.sh`.
- Login works without exposing secrets to chat or shell history.
- A self-signed server can be pinned by certificate fingerprint.
- Playback does not expose the Jellyfin token in external player process arguments.
- The setupkde changes are reviewed separately after this app is accepted.
