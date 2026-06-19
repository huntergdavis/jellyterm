from __future__ import annotations

import curses
import queue
import signal
import subprocess
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable

from .client import (
    DEFAULT_PAGE_SIZE,
    AuthenticationError,
    JellyfinClient,
    JellyfinError,
    current_certificate_fingerprint,
    resolve_server_url,
)
from .config import Config, new_device_id, save_config
from .formatting import clean_text, item_subtitle, item_title, wrap_lines
from .models import Library, MediaItem, MediaPage, PlaybackTarget
from .players import (
    AUTO_ORDER,
    PlayerBackend,
    PlayerError,
    available_backend,
    launch,
    normalize_player,
    resolve_player,
    run_foreground,
    stop,
    system_default_handler,
)
from .proxy import StreamProxy


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    library: Library | None = None


@dataclass
class BrowseContext:
    title: str
    items: list[MediaItem]
    source: Source
    loader: Callable[[int, int], MediaPage] | None = None
    next_start: int = 0
    total_count: int | None = None
    has_more: bool = False
    status_label: str = "items"


@dataclass
class PlaybackSession:
    proxy: StreamProxy
    process: subprocess.Popen[bytes]
    title: str


@dataclass(frozen=True)
class ItemDetails:
    item: MediaItem
    related: tuple[MediaItem, ...] = ()
    error: str = ""


PAGE_SIZE = DEFAULT_PAGE_SIZE
PREFETCH_MARGIN = 15
DETAIL_POLL_MS = 100
DETAIL_TIMEOUT = 15.0
DETAIL_CACHE_LIMIT = 256


class CursesUI:
    def __init__(self, stdscr: curses.window, config: Config):
        self.stdscr = stdscr
        self.config = config
        self.client = JellyfinClient(config)
        self.status = ""
        self.player = self._resolve_player_safely(config.player)
        self.active_playback: PlaybackSession | None = None
        self.sources: list[Source] = []
        self.context_stack: list[BrowseContext] = []
        self.current = BrowseContext("Nothing Loaded", [], Source("Loading", "loading"))
        self.source_index = 0
        self.item_index = 0
        self.source_scroll = 0
        self.item_scroll = 0
        self.active_pane = 1
        self.running = True
        self.polling_input = False
        self.detail_cache: dict[str, ItemDetails] = {}
        self.detail_results: queue.Queue[tuple[str, ItemDetails]] = queue.Queue()
        self.detail_lock = threading.Lock()
        self.detail_event = threading.Event()
        self.detail_stop = False
        self.detail_requested_item: MediaItem | None = None
        self.detail_requested_id = ""
        self.detail_thread = threading.Thread(
            target=self._detail_worker_loop,
            name="jellyterm-details",
            daemon=True,
        )
        self.detail_thread.start()

    def run(self) -> None:
        self._setup_curses()
        self.config = self._ensure_login()
        self.client = JellyfinClient(self.config)
        self.player = self._resolve_player_safely(self.config.player)
        self._load_sources()
        self.polling_input = True
        self._restore_input_timeout()
        try:
            while self.running:
                self._drain_detail_results()
                self._draw()
                key = self.stdscr.getch()
                self._drain_detail_results()
                if key == -1:
                    continue
                self._handle_key(key)
        finally:
            self.polling_input = False
            self._restore_input_timeout()
            self._stop_active_playback()
            self._stop_detail_worker()

    def _setup_curses(self) -> None:
        curses.curs_set(0)
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        self.stdscr.keypad(True)

    def _restore_input_timeout(self) -> None:
        self.stdscr.timeout(DETAIL_POLL_MS if self.polling_input else -1)

    def _begin_modal_input(self) -> None:
        self.stdscr.timeout(-1)

    def _detail_worker_loop(self) -> None:
        while True:
            self.detail_event.wait()
            with self.detail_lock:
                if self.detail_stop:
                    return
                item = self.detail_requested_item
                self.detail_event.clear()
            if item is None or not item.id:
                continue
            details = self._load_item_details(item)
            self.detail_results.put((item.id, details))

    def _load_item_details(self, item: MediaItem) -> ItemDetails:
        try:
            client = JellyfinClient(self.config, timeout=DETAIL_TIMEOUT)
            full_item = client.item(item.id)
            related: tuple[MediaItem, ...] = ()
            try:
                related = tuple(client.similar_items(item.id, limit=6))
            except Exception:
                related = ()
            return ItemDetails(full_item, related)
        except Exception as exc:
            return ItemDetails(item, error=str(exc))

    def _stop_detail_worker(self) -> None:
        with self.detail_lock:
            self.detail_stop = True
            self.detail_event.set()
        self.detail_thread.join(timeout=0.2)

    def _drain_detail_results(self) -> None:
        while True:
            try:
                item_id, details = self.detail_results.get_nowait()
            except queue.Empty:
                return
            if item_id in self.detail_cache:
                del self.detail_cache[item_id]
            self.detail_cache[item_id] = details
            while len(self.detail_cache) > DETAIL_CACHE_LIMIT:
                self.detail_cache.pop(next(iter(self.detail_cache)))
            if item_id == self.detail_requested_id:
                self.detail_requested_id = ""

    def _request_item_details(self, item: MediaItem) -> None:
        if not item.id or item.id in self.detail_cache or item.id == self.detail_requested_id:
            return
        with self.detail_lock:
            self.detail_requested_item = item
            self.detail_requested_id = item.id
            self.detail_event.set()

    def _ensure_login(self) -> Config:
        if self.config.has_login:
            try:
                self._message("Connecting to Jellyfin...")
                JellyfinClient(self.config).ping()
                return self.config
            except (AuthenticationError, JellyfinError) as exc:
                self.status = f"Saved login failed: {exc}"
        return self._login_menu()

    def _login_menu(self) -> Config:
        selected = 0
        while True:
            options = [
                "Server URL",
                "Username / Password Login",
                "Quick Connect Login",
                "Player Backend",
                "TLS / Certificate",
                "Reset Device Identity",
                "Quit",
            ]
            self.stdscr.erase()
            height, width = self.stdscr.getmaxyx()
            title = "jellyterm login"
            self._center_text(1, title, curses.A_BOLD | curses.color_pair(1))
            server = self.config.server_url or "not set"
            self._safe_addstr(3, 4, f"Server: {server}", curses.A_BOLD)
            self._safe_addstr(4, 4, f"Player: {self.config.player or 'auto'}")
            tls = self._tls_label()
            self._safe_addstr(5, 4, f"TLS: {tls}")
            self._safe_addstr(7, 4, "Choose a login action:")
            for idx, option in enumerate(options):
                marker = "> " if idx == selected else "  "
                attr = curses.color_pair(2) if idx == selected else curses.A_NORMAL
                self._safe_addstr(9 + idx, 6, f"{marker}{option}", attr)
            help_text = "Enter selects | arrows move | q quits"
            self._safe_addstr(height - 2, 2, help_text[: max(0, width - 4)])
            if self.status:
                self._safe_addstr(height - 3, 2, self.status[: max(0, width - 4)], curses.color_pair(4))
            self.stdscr.refresh()

            key = self.stdscr.getch()
            if key in (curses.KEY_UP, ord("k")):
                selected = max(0, selected - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                selected = min(len(options) - 1, selected + 1)
            elif key in (ord("q"), 27):
                raise SystemExit(0)
            elif key in (curses.KEY_ENTER, 10, 13):
                if selected == 0:
                    self._set_server_url()
                elif selected == 1:
                    result = self._password_login()
                    if result:
                        return result
                elif selected == 2:
                    result = self._quick_connect_login()
                    if result:
                        return result
                elif selected == 3:
                    self._choose_player()
                elif selected == 4:
                    self._tls_menu()
                elif selected == 5:
                    self._reset_device_identity()
                elif selected == 6:
                    raise SystemExit(0)

    def _set_server_url(self) -> None:
        value = self._prompt("Server URL", self.config.server_url or "localhost")
        if not value:
            return
        try:
            self._message("Checking Jellyfin server...")
            resolved, errors, found = resolve_server_url(self.config, value)
        except (ValueError, JellyfinError) as exc:
            self.status = str(exc)
            return

        self.config.server_url = resolved.rstrip("/")
        self.client = JellyfinClient(self.config)
        save_config(self.config)
        if found and errors:
            self.status = f"Saved {self.config.server_url}; probe succeeded after trying alternatives."
        elif found:
            self.status = f"Saved {self.config.server_url}."
        else:
            self.status = f"Saved {self.config.server_url}; probe failed. Check URL/path if login fails."

    def _password_login(self) -> Config | None:
        if not self._require_server():
            return None
        if not self._confirm_insecure_http_login("Password login"):
            return None
        username = self._prompt("Username", self.config.username)
        if username is None:
            return None
        username = username.strip()
        if not username:
            self.status = "Username is required."
            return None
        password = self._prompt("Password", "", secret=True)
        if password is None:
            return None
        try:
            self._message("Authenticating...")
            self.client = JellyfinClient(self.config)
            self.config = self.client.authenticate(username, password)
            save_config(self.config)
            self.status = "Logged in."
            return self.config
        except (AuthenticationError, JellyfinError) as exc:
            self.status = str(exc)
            return None

    def _quick_connect_login(self) -> Config | None:
        if not self._require_server():
            return None
        if not self._confirm_insecure_http_login("Quick Connect"):
            return None
        self.client = JellyfinClient(self.config)
        try:
            self._message("Requesting Quick Connect code...")
            if not self.client.quick_connect_enabled():
                self.status = "Quick Connect is disabled on this Jellyfin server."
                return None
            session = self.client.quick_connect_initiate()
        except (AuthenticationError, JellyfinError) as exc:
            self.status = str(exc)
            return None

        last_poll = 0.0
        self.stdscr.nodelay(True)
        try:
            while True:
                now = time.monotonic()
                if now - last_poll >= 5:
                    last_poll = now
                    try:
                        session = self.client.quick_connect_state(session.secret)
                        if session.authenticated:
                            self._message("Finishing Quick Connect login...")
                            self.config = self.client.authenticate_with_quick_connect(session.secret)
                            save_config(self.config)
                            self.status = "Logged in with Quick Connect."
                            return self.config
                    except (AuthenticationError, JellyfinError) as exc:
                        self.status = str(exc)
                        return None

                self.stdscr.erase()
                height, width = self.stdscr.getmaxyx()
                self._center_text(1, "Quick Connect", curses.A_BOLD | curses.color_pair(1))
                code = session.code
                self._center_text(4, code, curses.A_BOLD | curses.color_pair(3))
                lines = [
                    "Open Jellyfin on another device that is already signed in.",
                    "Go to Settings > Quick Connect and enter this code.",
                    "This screen will continue automatically after authorization.",
                    "",
                    "Esc cancels. Polling every 5 seconds.",
                ]
                for idx, line in enumerate(lines):
                    self._center_text(7 + idx, line)
                if self.status:
                    self._safe_addstr(height - 2, 2, self.status[: max(0, width - 4)], curses.color_pair(4))
                self.stdscr.refresh()
                key = self.stdscr.getch()
                if key == 27:
                    self.status = "Quick Connect cancelled."
                    return None
                time.sleep(0.1)
        finally:
            self.stdscr.nodelay(False)

    def _require_server(self) -> bool:
        if self.config.server_url:
            return True
        self.status = "Set the server URL first."
        self._set_server_url()
        return bool(self.config.server_url)

    def _confirm_insecure_http_login(self, flow_name: str) -> bool:
        parsed = urllib.parse.urlparse(self.config.server_url)
        if parsed.scheme == "https":
            return True
        if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
            return True
        return self._confirm_lines(
            "Insecure Server URL",
            [
                f"{flow_name} over non-HTTPS can expose credentials or tokens.",
                "",
                self.config.server_url,
                "",
                "Enter continues. Esc cancels.",
            ],
        )

    def _load_sources(self) -> None:
        self._message("Loading libraries...")
        libraries = self.client.libraries()
        self.sources = [
            Source("Continue Watching", "resume"),
            Source("Next Up", "next_up"),
            Source("Latest Added", "latest"),
        ]
        self.sources.extend(Source(library.name, "library", library) for library in libraries)
        self.source_index = 0
        self._load_selected_source()

    def _load_selected_source(self) -> None:
        if not self.sources:
            self.current = BrowseContext("No Libraries", [], Source("Empty", "empty"))
            return
        source = self.sources[self.source_index]
        self._message(f"Loading {source.name}...")
        try:
            if source.kind == "resume":
                items = self.client.home_resume()
                self.current = self._static_context(source.name, items, source)
            elif source.kind == "next_up":
                items = self.client.home_next_up()
                self.current = self._static_context(source.name, items, source)
            elif source.kind == "latest":
                items = self.client.home_latest()
                self.current = self._static_context(source.name, items, source)
            elif source.library is not None:
                self.current = self._load_paged_context(
                    source.name,
                    source,
                    lambda start, limit, library_id=source.library.id: self.client.items_page(
                        parent_id=library_id,
                        start_index=start,
                        limit=limit,
                    ),
                )
            else:
                self.current = self._static_context(source.name, [], source)
            self.context_stack.clear()
            self.item_index = 0
            self.item_scroll = 0
            self.status = self._context_status()
        except JellyfinError as exc:
            self.current = BrowseContext(source.name, [], source)
            self.status = str(exc)

    def _static_context(
        self,
        title: str,
        items: list[MediaItem],
        source: Source,
        *,
        status_label: str = "items",
    ) -> BrowseContext:
        return BrowseContext(
            title,
            items,
            source,
            next_start=len(items),
            total_count=len(items),
            has_more=False,
            status_label=status_label,
        )

    def _load_paged_context(
        self,
        title: str,
        source: Source,
        loader: Callable[[int, int], MediaPage],
        *,
        status_label: str = "items",
    ) -> BrowseContext:
        page = loader(0, PAGE_SIZE)
        return BrowseContext(
            title,
            page.items,
            source,
            loader=loader,
            next_start=page.next_start,
            total_count=page.total,
            has_more=page.has_more,
            status_label=status_label,
        )

    def _handle_key(self, key: int) -> None:
        if key == -1:
            return
        if key in (ord("q"), 3):
            self.running = False
        elif key in (9, curses.KEY_RIGHT):
            self.active_pane = min(1, self.active_pane + 1)
        elif key == curses.KEY_LEFT:
            self.active_pane = max(0, self.active_pane - 1)
        elif key in (curses.KEY_UP, ord("k")):
            self._move(-1)
        elif key in (curses.KEY_DOWN, ord("j")):
            self._move(1)
        elif key == curses.KEY_NPAGE:
            self._move(10)
        elif key == curses.KEY_PPAGE:
            self._move(-10)
        elif key in (curses.KEY_ENTER, 10, 13):
            if self.active_pane == 0:
                self._load_selected_source()
                self.active_pane = 1
            else:
                self._open_selected_item()
        elif key in (curses.KEY_BACKSPACE, 127, 8, ord("b")):
            self._go_back()
        elif key == ord("/"):
            self._search()
        elif key == ord("r"):
            self._load_sources()
        elif key == ord("p"):
            self._choose_player()
        elif key == ord("?"):
            self._help()

    def _move(self, delta: int) -> None:
        if self.active_pane == 0:
            if not self.sources:
                return
            self.source_index = min(max(0, self.source_index + delta), len(self.sources) - 1)
            self.status = f"Press Enter to load {self.sources[self.source_index].name}"
        else:
            if not self.current.items:
                return
            target = self.item_index + delta
            if target >= len(self.current.items) and self.current.has_more:
                self._load_more_current()
            self.item_index = min(max(0, target), len(self.current.items) - 1)
            self._prefetch_if_needed()

    def _prefetch_if_needed(self) -> None:
        if not self.current.has_more:
            return
        if len(self.current.items) - self.item_index <= PREFETCH_MARGIN:
            self._load_more_current()

    def _load_more_current(self) -> None:
        if not self.current.loader or not self.current.has_more:
            return
        self._message(f"Loading more {self.current.title}...")
        try:
            page = self.current.loader(self.current.next_start, PAGE_SIZE)
        except JellyfinError as exc:
            self.current.has_more = False
            self.status = f"Stopped loading more: {exc}"
            return
        if not page.items:
            self.current.has_more = False
            self.current.total_count = page.total if page.total is not None else self.current.total_count
            self.status = self._context_status()
            return
        existing_ids = {item.id for item in self.current.items if item.id}
        new_items = [item for item in page.items if not item.id or item.id not in existing_ids]
        if not new_items:
            self.current.has_more = False
            self.current.total_count = page.total if page.total is not None else self.current.total_count
            self.status = f"No new items returned. {self._context_status()}"
            return
        self.current.items.extend(new_items)
        self.current.next_start = max(self.current.next_start, page.next_start)
        if page.total is not None:
            self.current.total_count = page.total
        self.current.has_more = page.has_more
        self.status = self._context_status()

    def _context_status(self) -> str:
        loaded = len(self.current.items)
        total = self.current.total_count
        label = self.current.status_label
        if total is not None:
            suffix = "; scroll for more" if self.current.has_more else ""
            return f"{loaded} of {total} {label}{suffix}"
        if self.current.has_more:
            return f"{loaded}+ {label} loaded; scroll for more"
        return f"{loaded} {label}"

    def _open_selected_item(self) -> None:
        if not self.current.items:
            return
        item = self.current.items[self.item_index]
        if item.is_container:
            self._message(f"Opening {item.name}...")
            try:
                next_context = self._load_paged_context(
                    item_title(item),
                    self.current.source,
                    lambda start, limit, child=item: self.client.children_page(
                        child,
                        start_index=start,
                        limit=limit,
                    ),
                )
            except JellyfinError as exc:
                self.status = str(exc)
                return
            self.context_stack.append(self.current)
            self.current = next_context
            self.item_index = 0
            self.item_scroll = 0
            self.status = self._context_status()
            return
        if item.is_playable:
            self._play(item)
            return
        self.status = f"{item.name} is not playable."

    def _play(self, item: MediaItem) -> None:
        if not self.player.available:
            self.status = "No supported player found. Press p to choose one after installing it."
            return
        self._stop_active_playback()
        proxy: StreamProxy | None = None
        try:
            target = self.client.playback_target(item)
            proxy = StreamProxy(
                target,
                accept_self_signed=self.config.accept_self_signed,
                tls_fingerprint=self.config.tls_fingerprint,
            )
            local_target = proxy.start()
            if self.player.foreground:
                self._play_foreground(proxy, local_target, target.title)
                return
            process = launch(self.player, local_target)
            self.active_playback = PlaybackSession(proxy, process, target.title)
            self.status = f"Playing with {self.player.name}: {target.title}"
        except (JellyfinError, PlayerError) as exc:
            if proxy is not None:
                try:
                    proxy.close()
                except OSError:
                    pass
            self.status = str(exc)

    def _play_foreground(self, proxy: StreamProxy, target: PlaybackTarget, title: str) -> None:
        self.status = f"Playing with {self.player.name}: {title}"
        self.stdscr.refresh()
        return_code = 0
        try:
            curses.def_prog_mode()
            curses.endwin()
            return_code = run_foreground(self.player, target)
        finally:
            try:
                proxy.close()
            except OSError:
                pass
            curses.reset_prog_mode()
            self.stdscr.keypad(True)
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.stdscr.clear()
            self.stdscr.refresh()
        if return_code in (130, -signal.SIGINT):
            self.status = f"Stopped playback: {title}"
        elif return_code:
            self.status = f"{self.player.name} exited with status {return_code}."
        else:
            self.status = f"Finished playing: {title}"

    def _go_back(self) -> None:
        if self.context_stack:
            self.current = self.context_stack.pop()
            self.item_index = 0
            self.item_scroll = 0
            self.status = self._context_status()

    def _search(self) -> None:
        term = self._prompt("Search", "")
        if term is None:
            return
        if not term:
            self._load_selected_source()
            return
        source = self.current.source
        parent_id = source.library.id if source.library else None
        self._message(f"Searching for {term}...")
        try:
            next_context = self._load_paged_context(
                f"Search: {term}",
                source,
                lambda start, limit, parent_id=parent_id, term=term: self.client.items_page(
                    parent_id=parent_id,
                    recursive=True,
                    search=term,
                    start_index=start,
                    limit=limit,
                ),
                status_label="matches",
            )
            self.context_stack.append(self.current)
            self.current = next_context
            self.item_index = 0
            self.item_scroll = 0
            self.status = self._context_status()
        except JellyfinError as exc:
            self.status = str(exc)

    def _choose_player(self) -> None:
        choices = ["auto", *AUTO_ORDER]
        current = normalize_player(self.config.player)
        selected = choices.index(current) if current in choices else 0
        choice = self._menu("Player Backend", choices, selected, formatter=self._player_choice_label)
        if choice is None:
            return
        try:
            backend = resolve_player(choice)
            self.player = backend
            self.config.player = choice
            save_config(self.config)
            self.status = f"Player set to {choice} ({backend.command})."
        except PlayerError as exc:
            self.status = str(exc)

    def _tls_menu(self) -> None:
        choices = [
            "Trust current HTTPS certificate",
            "Clear trusted certificate",
            "Toggle insecure self-signed mode",
        ]
        choice = self._menu("TLS / Certificate", choices)
        if choice == "Trust current HTTPS certificate":
            self._trust_current_certificate()
        elif choice == "Clear trusted certificate":
            self.config.tls_fingerprint = ""
            save_config(self.config)
            self.client = JellyfinClient(self.config)
            self.status = "Trusted certificate cleared."
        elif choice == "Toggle insecure self-signed mode":
            self.config.accept_self_signed = not self.config.accept_self_signed
            save_config(self.config)
            self.client = JellyfinClient(self.config)
            mode = "enabled" if self.config.accept_self_signed else "disabled"
            self.status = f"Insecure self-signed mode {mode}."

    def _trust_current_certificate(self) -> None:
        if not self._require_server():
            return
        try:
            self._message("Reading server certificate fingerprint...")
            fingerprint = current_certificate_fingerprint(self.config.server_url)
        except JellyfinError as exc:
            self.status = str(exc)
            return

        lines = [
            "Trust this HTTPS certificate fingerprint?",
            "",
            fingerprint,
            "",
            "Enter trusts it. Esc cancels.",
        ]
        if self._confirm_lines("Trust Certificate", lines):
            self.config.tls_fingerprint = fingerprint
            self.config.accept_self_signed = False
            save_config(self.config)
            self.client = JellyfinClient(self.config)
            self.status = "Certificate fingerprint trusted."
        else:
            self.status = "Certificate trust cancelled."

    def _tls_label(self) -> str:
        if self.config.tls_fingerprint:
            return f"pinned {self.config.tls_fingerprint[:12]}"
        if self.config.accept_self_signed:
            return "insecure self-signed allowed"
        return "system trust store"

    def _reset_device_identity(self) -> None:
        self.config.device_id = new_device_id()
        self.config.token = ""
        self.config.user_id = ""
        save_config(self.config)
        self.client = JellyfinClient(self.config)
        self.status = "Device identity reset. Try password login again."

    def _stop_active_playback(self) -> None:
        session = self.active_playback
        if session is None:
            return
        self.active_playback = None
        try:
            stop(session.process)
        finally:
            try:
                session.proxy.close()
            except OSError:
                pass

    def _resolve_player_safely(self, choice: str | None) -> PlayerBackend:
        try:
            return resolve_player(choice)
        except PlayerError as exc:
            self.status = str(exc)
        for candidate in AUTO_ORDER:
            backend = available_backend(candidate)
            if backend.available:
                return backend
        return PlayerBackend("none", "", False)

    def _player_choice_label(self, choice: str) -> str:
        if choice == "auto":
            try:
                backend = resolve_player("auto")
                return f"auto -> {backend.name}"
            except PlayerError:
                return "auto -> unavailable"
        backend = available_backend(choice)
        if choice == "system":
            handler = system_default_handler()
            if handler:
                suffix = f"{backend.command} -> {handler}" if backend.available else "unavailable"
                return f"{choice} ({suffix})"
        suffix = backend.command if backend.available else "unavailable"
        return f"{choice} ({suffix})"

    def _help(self) -> None:
        lines = [
            "Up/Down: move selection",
            "Left/Right/Tab: switch panes",
            "Enter: load source, open, or play",
            "Backspace/b: go back",
            "/: search selected library",
            "r: reload",
            "p: choose player backend",
            "q: quit",
        ]
        self._popup_lines("Help", lines)

    def _draw(self) -> None:
        self.stdscr.erase()
        height, width = self.stdscr.getmaxyx()
        if height < 12 or width < 50:
            self._safe_addstr(0, 0, "Terminal too small.")
            self.stdscr.refresh()
            return

        left_w = max(22, min(34, width // 4))
        details_w = max(28, min(48, width // 3))
        middle_w = max(10, width - left_w - details_w)
        self._draw_box(0, 0, height - 2, left_w, "Libraries", self.active_pane == 0)
        self._draw_box(0, left_w, height - 2, middle_w, self.current.title, self.active_pane == 1)
        self._draw_box(0, left_w + middle_w, height - 2, details_w, "Details", False)
        self._draw_sources(1, 1, height - 4, left_w - 2)
        self._draw_items(1, left_w + 1, height - 4, middle_w - 2)
        self._draw_details(1, left_w + middle_w + 1, height - 4, details_w - 2)
        self._draw_footer(height - 1, width)
        self.stdscr.refresh()

    def _draw_footer(self, y: int, width: int) -> None:
        max_width = max(0, width - 1)
        if max_width <= 0:
            return
        line, underline_index = self._footer_line(self.status, self.player.name, max_width)
        self._safe_addstr(y, 0, " " * max_width, curses.A_REVERSE)
        if underline_index < 0:
            self._safe_addstr(y, 0, line, curses.A_REVERSE)
            return
        self._safe_addstr(y, 0, line[:underline_index], curses.A_REVERSE)
        self._safe_addstr(y, underline_index, line[underline_index], curses.A_REVERSE | curses.A_UNDERLINE)
        self._safe_addstr(y, underline_index + 1, line[underline_index + 1 :], curses.A_REVERSE)

    @staticmethod
    def _footer_line(status: str, player_name: str, max_width: int) -> tuple[str, int]:
        if max_width <= 0:
            return "", -1
        player = f"player: {player_name}"
        suffix = f"{player} | ? help"
        cleaned_status = status.strip()
        if cleaned_status and max_width > len(suffix) + 3:
            status_width = max_width - len(suffix) - 3
            line = f"{CursesUI._truncate_footer(cleaned_status, status_width)} | {suffix}"
        else:
            line = suffix
        line = line[:max_width]
        return line, line.find("player")

    @staticmethod
    def _truncate_footer(text: str, width: int) -> str:
        if width <= 0:
            return ""
        if len(text) <= width:
            return text
        if width <= 3:
            return text[:width]
        return f"{text[: width - 3]}..."

    def _draw_sources(self, y: int, x: int, height: int, width: int) -> None:
        self.source_scroll = self._scroll_for(self.source_index, self.source_scroll, height, len(self.sources))
        for row, source in enumerate(self.sources[self.source_scroll : self.source_scroll + height]):
            idx = self.source_scroll + row
            attr = curses.color_pair(2) if idx == self.source_index else curses.A_NORMAL
            label = source.name
            if source.library and source.library.collection_type:
                label = f"{label} [{source.library.collection_type}]"
            self._safe_addstr(y + row, x, label[:width].ljust(width), attr)

    def _draw_items(self, y: int, x: int, height: int, width: int) -> None:
        self.item_scroll = self._scroll_for(self.item_index, self.item_scroll, height, len(self.current.items))
        visible = self.current.items[self.item_scroll : self.item_scroll + height]
        if not visible:
            self._safe_addstr(y, x, "No items".ljust(width), curses.A_DIM)
            return
        row = 0
        for item in visible:
            idx = self.item_scroll + row
            attr = curses.color_pair(2) if idx == self.item_index else curses.A_NORMAL
            marker = "/" if item.is_container else ">"
            title = f"{marker} {item_title(item)}"
            self._safe_addstr(y + row, x, title[:width].ljust(width), attr)
            row += 1

    def _draw_details(self, y: int, x: int, height: int, width: int) -> None:
        item = self.current.items[self.item_index] if self.current.items else None
        if item is None:
            self._safe_addstr(y, x, "No item selected"[:width])
            return
        self._request_item_details(item)
        details = self.detail_cache.get(item.id)
        lines = self._detail_lines(item, details, width)
        for idx, line in enumerate(lines[:height]):
            attr = curses.A_BOLD if idx == 0 else curses.A_NORMAL
            self._safe_addstr(y + idx, x, line[:width], attr)

    @staticmethod
    def _detail_lines(selected: MediaItem, details: ItemDetails | None, width: int) -> list[str]:
        item = details.item if details else selected
        lines = [item_title(item)]
        subtitle = item_subtitle(item)
        if subtitle:
            lines.append(subtitle)
        metadata = CursesUI._metadata_lines(item, width)
        if metadata:
            lines.append("")
            lines.extend(metadata)
        overview = clean_text(item.overview)
        if overview:
            lines.append("")
            lines.append("Overview")
            lines.extend(wrap_lines(overview, width))
        if details and details.related:
            lines.append("")
            lines.append("Related")
            for related in details.related[:6]:
                lines.extend(wrap_lines(f"- {item_title(related)}", width))
        if details is None and selected.id:
            lines.append("")
            lines.append("Loading details...")
        elif details and details.error:
            lines.append("")
            lines.extend(wrap_lines(f"Details unavailable: {details.error}", width))
        elif len(lines) <= 2:
            lines.append("")
            lines.append("No details available from Jellyfin.")
        return lines

    @staticmethod
    def _metadata_lines(item: MediaItem, width: int) -> list[str]:
        lines: list[str] = []
        CursesUI._append_labeled(lines, width, "Series", item.series_name)
        CursesUI._append_labeled(lines, width, "Season", item.season_name)
        CursesUI._append_labeled(lines, width, "Album", item.album)
        album_artist = item.album_artist or CursesUI._join_values(CursesUI._raw_names(item, "AlbumArtists"), limit=3)
        CursesUI._append_labeled(lines, width, "Album artist", album_artist)
        CursesUI._append_labeled(lines, width, "Artists", CursesUI._join_values(item.artists, limit=4))
        CursesUI._append_labeled(lines, width, "Directors", CursesUI._join_values(CursesUI._people_names(item, "Director"), limit=3))
        CursesUI._append_labeled(lines, width, "Writers", CursesUI._join_values(CursesUI._people_names(item, "Writer"), limit=3))
        CursesUI._append_labeled(lines, width, "Cast", CursesUI._join_values(CursesUI._people_names(item, "Actor"), limit=5))
        CursesUI._append_labeled(lines, width, "Genres", CursesUI._join_values(item.genres, limit=4))
        CursesUI._append_labeled(lines, width, "Studios", CursesUI._join_values(item.studios, limit=3))
        CursesUI._append_labeled(lines, width, "Tags", CursesUI._join_values(item.tags, limit=4))
        rating = CursesUI._rating_label(item)
        CursesUI._append_labeled(lines, width, "Rating", rating)
        CursesUI._append_labeled(lines, width, "Premiered", CursesUI._short_date(item.premiere_date))
        status = ""
        if item.raw:
            status = str(item.raw.get("Status") or "")
        CursesUI._append_labeled(lines, width, "Status", status)
        return lines

    @staticmethod
    def _append_labeled(lines: list[str], width: int, label: str, value: str | None) -> None:
        if not value:
            return
        lines.extend(wrap_lines(f"{label}: {value}", width))

    @staticmethod
    def _people_names(item: MediaItem, people_type: str) -> tuple[str, ...]:
        names: list[str] = []
        target_type = people_type.lower()
        for person in item.people:
            if str(person.get("Type") or "").lower() != target_type:
                continue
            name = person.get("Name")
            if name:
                names.append(str(name))
        return tuple(names)

    @staticmethod
    def _raw_names(item: MediaItem, key: str) -> tuple[str, ...]:
        if not item.raw:
            return ()
        values = item.raw.get(key)
        if not isinstance(values, list):
            return ()
        names: list[str] = []
        for value in values:
            if isinstance(value, dict):
                name = value.get("Name")
                if name:
                    names.append(str(name))
            elif value:
                names.append(str(value))
        return tuple(names)

    @staticmethod
    def _join_values(values: tuple[str, ...] | list[str], limit: int) -> str:
        unique: list[str] = []
        seen: set[str] = set()
        for value in values:
            clean = str(value).strip()
            if not clean or clean in seen:
                continue
            unique.append(clean)
            seen.add(clean)
        if not unique:
            return ""
        shown = unique[:limit]
        suffix = f" +{len(unique) - limit}" if len(unique) > limit else ""
        return ", ".join(shown) + suffix

    @staticmethod
    def _rating_label(item: MediaItem) -> str:
        parts: list[str] = []
        if item.official_rating:
            parts.append(item.official_rating)
        if item.community_rating is not None:
            parts.append(f"{item.community_rating:.1f}/10")
        if item.critic_rating is not None:
            parts.append(f"{item.critic_rating:.0f}% critic")
        return " | ".join(parts)

    @staticmethod
    def _short_date(value: str | None) -> str:
        if not value:
            return ""
        return value[:10]

    def _prompt(self, title: str, default: str = "", *, secret: bool = False) -> str | None:
        height, width = self.stdscr.getmaxyx()
        box_w = min(max(50, len(default) + 20), width - 4)
        box_h = 7
        y = max(0, (height - box_h) // 2)
        x = max(0, (width - box_w) // 2)
        value = default
        self._begin_modal_input()
        curses.curs_set(1)
        try:
            while True:
                self._draw()
                self._draw_box(y, x, box_h, box_w, title, True)
                shown = "*" * len(value) if secret else value
                self._safe_addstr(y + 3, x + 2, shown[-(box_w - 4) :].ljust(box_w - 4))
                self._safe_addstr(y + 5, x + 2, "Enter accepts | Esc cancels"[: box_w - 4])
                self.stdscr.move(y + 3, min(x + 2 + len(shown), x + box_w - 3))
                self.stdscr.refresh()
                key = self.stdscr.get_wch()
                if key in ("\n", "\r") or key == curses.KEY_ENTER:
                    return value
                if key == "\x1b" or key == 27:
                    return None
                if key in (curses.KEY_BACKSPACE, "\b", "\x7f", 127, 8):
                    value = value[:-1]
                elif isinstance(key, str) and key.isprintable():
                    value += key
        finally:
            curses.curs_set(0)
            self._restore_input_timeout()

    def _menu(
        self,
        title: str,
        choices: list[str],
        selected: int = 0,
        *,
        formatter: Callable[[str], str] | None = None,
    ) -> str | None:
        formatter = formatter or (lambda value: value)
        self._begin_modal_input()
        try:
            while True:
                self._draw()
                height, width = self.stdscr.getmaxyx()
                box_w = min(64, width - 4)
                box_h = min(len(choices) + 4, height - 4)
                y = max(0, (height - box_h) // 2)
                x = max(0, (width - box_w) // 2)
                self._draw_box(y, x, box_h, box_w, title, True)
                for idx, choice in enumerate(choices[: box_h - 4]):
                    attr = curses.color_pair(2) if idx == selected else curses.A_NORMAL
                    self._safe_addstr(y + 2 + idx, x + 2, formatter(choice)[: box_w - 4].ljust(box_w - 4), attr)
                self.stdscr.refresh()
                key = self.stdscr.getch()
                if key in (curses.KEY_UP, ord("k")):
                    selected = max(0, selected - 1)
                elif key in (curses.KEY_DOWN, ord("j")):
                    selected = min(len(choices) - 1, selected + 1)
                elif key in (10, 13, curses.KEY_ENTER):
                    return choices[selected]
                elif key == 27:
                    return None
        finally:
            self._restore_input_timeout()

    def _popup_lines(self, title: str, lines: list[str]) -> None:
        self._begin_modal_input()
        try:
            while True:
                self._draw()
                height, width = self.stdscr.getmaxyx()
                box_w = min(max(len(line) for line in lines) + 6, width - 4)
                box_h = min(len(lines) + 4, height - 4)
                y = max(0, (height - box_h) // 2)
                x = max(0, (width - box_w) // 2)
                self._draw_box(y, x, box_h, box_w, title, True)
                for idx, line in enumerate(lines[: box_h - 4]):
                    self._safe_addstr(y + 2 + idx, x + 2, line[: box_w - 4])
                self._safe_addstr(y + box_h - 2, x + 2, "Press any key"[: box_w - 4], curses.A_DIM)
                self.stdscr.refresh()
                self.stdscr.getch()
                return
        finally:
            self._restore_input_timeout()

    def _confirm_lines(self, title: str, lines: list[str]) -> bool:
        self._begin_modal_input()
        try:
            while True:
                self._draw()
                height, width = self.stdscr.getmaxyx()
                longest = max(len(line) for line in lines)
                box_w = min(max(longest + 6, 48), width - 4)
                box_h = min(len(lines) + 4, height - 4)
                y = max(0, (height - box_h) // 2)
                x = max(0, (width - box_w) // 2)
                self._draw_box(y, x, box_h, box_w, title, True)
                for idx, line in enumerate(lines[: box_h - 4]):
                    self._safe_addstr(y + 2 + idx, x + 2, line[: box_w - 4])
                self.stdscr.refresh()
                key = self.stdscr.getch()
                if key in (10, 13, curses.KEY_ENTER):
                    return True
                if key == 27:
                    return False
        finally:
            self._restore_input_timeout()

    def _message(self, message: str) -> None:
        self.status = message
        self.stdscr.erase()
        self._center_text(2, message)
        self.stdscr.refresh()

    def _draw_box(self, y: int, x: int, height: int, width: int, title: str, active: bool) -> None:
        attr = curses.color_pair(1) if active else curses.A_NORMAL
        self._clear_box(y, x, height, width)
        try:
            self.stdscr.attron(attr)
            self.stdscr.addch(y, x, curses.ACS_ULCORNER)
            self.stdscr.addch(y, x + width - 1, curses.ACS_URCORNER)
            self.stdscr.addch(y + height - 1, x, curses.ACS_LLCORNER)
            self.stdscr.addch(y + height - 1, x + width - 1, curses.ACS_LRCORNER)
            self.stdscr.hline(y, x + 1, curses.ACS_HLINE, width - 2)
            self.stdscr.hline(y + height - 1, x + 1, curses.ACS_HLINE, width - 2)
            self.stdscr.vline(y + 1, x, curses.ACS_VLINE, height - 2)
            self.stdscr.vline(y + 1, x + width - 1, curses.ACS_VLINE, height - 2)
            label = f" {title} "
            self._safe_addstr(y, x + 2, label[: max(0, width - 4)], attr | curses.A_BOLD)
        finally:
            self.stdscr.attroff(attr)

    def _clear_box(self, y: int, x: int, height: int, width: int) -> None:
        if height <= 2 or width <= 2:
            return
        for row in range(1, height - 1):
            self._safe_addstr(y + row, x + 1, " " * (width - 2))

    def _center_text(self, y: int, text: str, attr: int = curses.A_NORMAL) -> None:
        _, width = self.stdscr.getmaxyx()
        x = max(0, (width - len(text)) // 2)
        self._safe_addstr(y, x, text[:width], attr)

    def _safe_addstr(self, y: int, x: int, text: str, attr: int = curses.A_NORMAL) -> None:
        height, width = self.stdscr.getmaxyx()
        if y < 0 or y >= height or x >= width:
            return
        if x < 0:
            text = text[-x:]
            x = 0
        try:
            self.stdscr.addstr(y, x, text[: max(0, width - x - 1)], attr)
        except curses.error:
            pass

    @staticmethod
    def _scroll_for(index: int, scroll: int, height: int, total: int) -> int:
        if total <= height:
            return 0
        if index < scroll:
            return index
        if index >= scroll + height:
            return index - height + 1
        return scroll


def run_curses(config: Config) -> None:
    curses.wrapper(lambda stdscr: CursesUI(stdscr, config).run())
