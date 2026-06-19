# jellyterm

```text
          .-""""-.
        .'  .--.  '.
       /   ( oo )   \
      |      ||      |
      |   \  --  /   |
       \   '----'   /
        '.        .'
          '-.__.-'
          _/ || \_
        _/   ||   \_
       /_    ||    _\
         ~~  ~~  ~~
     jellyterm: tentacles on the wire
```

A terminal Jellyfin client for browsing every media library and launching playback in an external player. It is intentionally small: no Python runtime dependencies beyond the standard library.

## Features

- First-run TUI login menu with username/password or Jellyfin Quick Connect; stores an access token, not your password.
- Browses all Jellyfin views/libraries, including movies, shows, music, folders, playlists, and mixed libraries.
- Lazily pages large libraries and search results instead of loading every album, artist, or item up front.
- Home entries for Continue Watching, Next Up, and Latest Added.
- Recursive search within the selected library.
- Uses lightweight browse metadata and small server-side pages so large music libraries do not require full-library loads.
- Plays audio and video directly in the terminal with `mpv-terminal`, or externally through VLC, desktop system handlers, plain `mpv`, GStreamer `gst-play-1.0`, or `ffplay`.
- Keeps one active playback stream at a time; starting another item stops the previous local proxy/player session.
- Hides Jellyfin tokens from external player command lines by streaming through a random local loopback proxy.
- Persists your preferred player in `$XDG_CONFIG_HOME/jellyterm/config.toml`.

## Install And Run

Recommended local workflow:

```sh
./scripts/install.sh
./scripts/run.sh
```

The installer prompts to install OS packages by default and targets `mpv-terminal`, which installs `mpv` for in-terminal audio/video playback.

For a Python-only development install without OS packages:

```sh
./scripts/install.sh --skip-system-packages
```

To install a different backend package set:

```sh
./scripts/install.sh --player vlc
```

Manual workflow:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
jellyterm
```

You can also run from the checkout without installing:

```sh
python3 -m jellyterm
```

For a sanitized password-login diagnostic that avoids shell quoting issues:

```sh
./scripts/diagnose-login.sh
```

This prompts locally for server, username, and password. It prints request shape and HTTP response details without printing passwords or tokens.

## Player Selection

Auto mode tries `mpv-terminal` first, then VLC, the system media handler, plain `mpv`, GStreamer `gst-play-1.0`, and finally `ffplay`.

`mpv-terminal` temporarily hands the terminal from curses to `mpv`, uses terminal video output, and restores the jellyterm interface when playback exits. In Konsole and kitty-capable terminals it uses mpv's `kitty` terminal graphics output for much better video than text-block mode. Audio-only items use the same foreground mpv controls without video rendering.

If auto-detection chooses poorly, force a terminal renderer:

```sh
JELLYTERM_MPV_VO=kitty jellyterm
JELLYTERM_MPV_VO=sixel jellyterm
JELLYTERM_MPV_VO=tct jellyterm
```

Override it with:

```sh
jellyterm --player mpv-terminal
jellyterm --player mpv-kitty
jellyterm --player mpv-sixel
jellyterm --player mpv-tct
jellyterm --player vlc
jellyterm --player system
JELLYTERM_PLAYER=mpv jellyterm
```

Inside the TUI, press `p` to change and persist the player. On Linux, the `system` backend uses `xdg-open`; the player menu shows the current desktop handler reported by `xdg-mime` when available.

## Login

On first run, or after `jellyterm --reset-login`, the app opens a login menu directly in the terminal UI.

- Set the server URL first.
- Host-only input is expanded to Jellyfin's default port, so `my-server` becomes `http://my-server:8096`.
- The server URL is cached immediately, even before login succeeds.
- The app probes Jellyfin's public info endpoint and saves the first working URL candidate. If all probes fail, it still saves the best local guess so you can adjust TLS/certificate settings without retyping.
- Choose `Username / Password Login` to authenticate directly.
- Choose `Quick Connect Login` to display a Jellyfin Quick Connect code. Authorize that code from another already signed-in Jellyfin client under Settings > Quick Connect.
- Use `TLS / Certificate` to trust a self-signed HTTPS certificate fingerprint, clear a trusted fingerprint, or temporarily allow insecure self-signed TLS.

## Secure Setup Without Sharing Secrets

Do not paste Jellyfin passwords, API keys, access tokens, private keys, or Quick Connect codes into an LLM chat.

Use one of these local-only flows instead:

- Best for normal HTTPS: run `jellyterm`, set your `https://` Jellyfin URL, then use Quick Connect or username/password in the TUI.
- Best for self-signed HTTPS: set your `https://` Jellyfin URL, open `TLS / Certificate`, choose `Trust current HTTPS certificate`, then log in. The app stores the SHA-256 certificate fingerprint and refuses later connections if the certificate changes.
- Fallback only: `Toggle insecure self-signed mode` disables certificate validation. Use this only on a trusted network while you are getting a proper certificate or fingerprint pin in place.
- Plain `http://` logins are allowed for localhost and require confirmation elsewhere because credentials and tokens can be observed on the network.

The saved token lives in `$XDG_CONFIG_HOME/jellyterm/config.toml` or `~/.config/jellyterm/config.toml`. The old `jellyfin-tui` config path is read as a legacy fallback so existing local logins survive the rename. The config directory is written as mode `0700` and the file as mode `0600` on platforms that support POSIX permissions.

## Keybindings

- `Up` / `Down`: move selection
- `Left` / `Right` / `Tab`: switch between library list and item list
- `Enter`: load a highlighted library/source, open folders/series/seasons/albums, or play a media item
- `Backspace` / `b`: go back
- `/`: search the selected library
- `r`: reload libraries
- `p`: choose player backend
- `?`: show help
- `q`: quit

## Notes

This client direct-plays by passing local proxy URLs to your external player. Keep the TUI running while media is playing so the loopback proxy remains available. It does not yet report playback progress back to Jellyfin; that is the next major feature after the browse/play loop.
