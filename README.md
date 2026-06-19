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

`jellyterm` is a terminal Jellyfin client for browsing every media library and playing media without leaving the terminal. It supports password login, Jellyfin Quick Connect, large-library pagination, and foreground `mpv` playback that returns you to the TUI when the movie or track exits.

## Screenshots

Browsing a large paged music library:

![jellyterm browsing screenshot](docs/screenshot.png)

Audio playback in the same terminal through mpv:

![jellyterm audio playback screenshot](docs/screenshot_audio.png)

Video playback in the same terminal through mpv terminal graphics:

![jellyterm video playback screenshot](docs/screenshot_video.png)

## Highlights

- Browse Jellyfin movies, shows, music, playlists, folders, mixed libraries, and box sets.
- Login directly in the TUI with username/password or Jellyfin Quick Connect.
- Page large libraries lazily, using lightweight metadata so huge music collections do not block startup.
- Lazily fill the details pane with overview, credits, artists, ratings, genres, studios, and related titles.
- Play video and audio in the same terminal with `mpv-terminal`.
- Use Konsole/kitty terminal graphics through mpv's `--vo=kitty` when available, with `sixel` and `tct` fallbacks.
- Launch external playback through VLC, desktop system handlers, plain `mpv`, GStreamer, or `ffplay`.
- Hide Jellyfin tokens from player process arguments by streaming through a random local loopback proxy.
- Keep one active playback session at a time; starting another item stops the previous local stream.

## Install

The default installer sets up the Python venv and prompts to install `mpv` for in-terminal playback:

```sh
./scripts/install.sh
./scripts/run.sh
```

For unattended package installation:

```sh
./scripts/install.sh --yes
```

For a Python-only development install without OS packages:

```sh
./scripts/install.sh --skip-system-packages
```

To install a different player package set:

```sh
./scripts/install.sh --player vlc
./scripts/install.sh --player all
```

Manual install is also supported:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
jellyterm
```

## Playback

Auto mode tries these backends in order:

1. `mpv-terminal`
2. VLC
3. desktop system handler
4. plain `mpv`
5. GStreamer `gst-play-1.0`
6. `ffplay`

`mpv-terminal` temporarily releases the curses UI, runs mpv in the same terminal, then restores jellyterm when playback exits. Video uses terminal graphics; audio uses the same foreground mpv controls without video rendering. Press `q` while mpv is active to stop audio or video and return to jellyterm.

Force a terminal graphics renderer when needed:

```sh
JELLYTERM_MPV_VO=kitty ./scripts/run.sh
JELLYTERM_MPV_VO=sixel ./scripts/run.sh
JELLYTERM_MPV_VO=tct ./scripts/run.sh
```

Select a backend from the command line or inside the app with `p`. The footer shows `player: ...`, with the `p` underlined as the hotkey:

```sh
jellyterm --player mpv-terminal
jellyterm --player mpv-kitty
jellyterm --player mpv-sixel
jellyterm --player vlc
jellyterm --player system
```

## Login

On first run, or after `jellyterm --reset-login`, the app opens a login menu.

- Set the server URL first. Host-only input becomes `http://host:8096`.
- Use `Username / Password Login` for normal Jellyfin password auth.
- Use `Quick Connect Login` to authorize from another signed-in Jellyfin client.
- Use `TLS / Certificate` to pin a self-signed HTTPS certificate fingerprint.

For a sanitized local password-login diagnostic:

```sh
./scripts/diagnose-login.sh
```

The diagnostic prompts locally and does not print passwords or tokens.

## Security Model

- Do not paste Jellyfin passwords, tokens, API keys, private keys, or Quick Connect codes into chat or issue trackers.
- The app stores an access token, not your password.
- Config is stored at `$XDG_CONFIG_HOME/jellyterm/config.toml` or `~/.config/jellyterm/config.toml`.
- The old `jellyfin-tui` config path is read as a legacy fallback so existing local logins survive the rename.
- Config directories are written as mode `0700` and config files as mode `0600` on POSIX systems.
- Plain `http://` login is allowed, but the TUI warns for non-localhost servers because credentials and tokens can be observed on the network.

## Keybindings

| Key | Action |
| --- | --- |
| `Up` / `Down` | Move selection |
| `Left` / `Right` / `Tab` | Switch between library and item panes |
| `Enter` | Load a source, open a folder/container, or play media |
| `Backspace` / `b` | Go back |
| `/` | Search selected library |
| `r` | Reload libraries |
| `p` | Choose player backend |
| `?` | Show help |
| `q` | Quit |

During `mpv-terminal` playback, mpv owns the terminal. Use normal mpv controls such as `Space` to pause, arrow keys to seek, `/` and `*` for volume, and `q` to exit back to jellyterm. Ctrl-C is treated as an emergency playback stop, but `q` is the normal control to use.

## Requirements

- Python 3.11+
- A Jellyfin server
- A terminal with curses support
- `mpv` for the default in-terminal playback path

Optional player backends: VLC, `xdg-open`/`open`/Windows `start`, GStreamer `gst-play-1.0`, or `ffplay`.

## Development

```sh
./scripts/install.sh --skip-system-packages --run-tests
PYTHONPATH=src python3 -m unittest discover -s tests
```

The project intentionally has no runtime Python dependencies.

## License

MIT. See [LICENSE](LICENSE).
