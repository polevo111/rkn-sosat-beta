"""РКН сосать — русскоязычное приложение для обхода блокировок в Windows.

Компонент загружается из закреплённого официального выпуска и проверяется
по SHA-256. Основной профиль использует сетевые правила, а не VPN-туннель.
"""
from __future__ import annotations

import hashlib
import os
import re
import random
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from tkinter import messagebox, ttk

APP_NAME = "РКН сосать"
APP_VERSION = "0.2.4"
ENGINE_VERSION = "2.0.0"
ENGINE_URL = "https://github.com/Flowseal/zapret-discord-youtube/releases/download/2.0.0/zapret-discord-youtube-2.0.0.zip"
ENGINE_SHA256 = "d684dd566ff286a4c4fc5615e06455058859f01e98142e2853468a9509ac3d70"
TG_PROXY_URL = "https://github.com/Flowseal/tg-ws-proxy/releases/download/v1.12.0/TgWsProxy_windows.exe"
TG_PROXY_SHA256 = "859575ced24c65fadfa189bef8c75611f3f0a149633e553320434625fa84d67a"


def engine_root() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "RknSosat" / "engine"
    return Path.home() / ".local" / "share" / "RknSosat" / "engine"


def app_state_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "RknSosat" / "state"
    return Path.home() / ".local" / "state" / "RknSosat"


def telegram_proxy_root() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "RknSosat" / "telegram"
    return Path.home() / ".local" / "share" / "RknSosat" / "telegram"


def safe_extract_zip(archive: Path, destination: Path) -> Path:
    """Extract a zip while rejecting path traversal and symlink-like entries."""
    destination = destination.resolve()
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            parts = PurePosixPath(name).parts
            if name.startswith("/") or ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"Архив содержит небезопасный путь: {name}")
            mode = info.external_attr >> 16
            if mode and (mode & 0o170000) == 0o120000:
                raise ValueError(f"Символические ссылки запрещены: {name}")
            target = (destination / Path(*parts)).resolve()
            if target != destination and destination not in target.parents:
                raise ValueError(f"Путь выходит за папку установки: {name}")
        zf.extractall(destination)
    folders = [p for p in destination.iterdir() if p.is_dir()]
    if len(folders) != 1:
        raise ValueError("Неожиданная структура архива движка")
    return folders[0]


class App:
    BG = "#10151f"
    PANEL = "#192230"
    TEXT = "#eff4fb"
    MUTED = "#9baabe"
    ACCENT = "#72e0b2"
    WARN = "#ffc86b"

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_NAME} — обход блокировок · v{APP_VERSION}")
        self.root.geometry("980x780")
        self.root.minsize(830, 700)
        self.root.configure(bg=self.BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.busy = False
        self.operation_title = None
        self.engine_path = engine_root()
        self.state_path = app_state_dir() / "running.json"
        self.profile_preference_path = app_state_dir() / "selected-profile.txt"
        self._profile_preference_loaded = False
        self._style()
        self._build()
        self.refresh_status()
        self.root.after(1500, self._tick)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=self.BG)
        style.configure("Panel.TFrame", background=self.PANEL)
        style.configure("TLabel", background=self.BG, foreground=self.TEXT, font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=self.PANEL, foreground=self.TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=self.BG, foreground=self.MUTED, font=("Segoe UI", 9))
        style.configure("PanelMuted.TLabel", background=self.PANEL, foreground=self.MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=self.BG, foreground=self.TEXT, font=("Segoe UI", 21, "bold"))
        style.configure("Status.TLabel", background=self.PANEL, foreground=self.ACCENT, font=("Segoe UI", 12, "bold"))
        style.configure("ServiceChip.TLabel", background="#202b39", foreground="#b9cbe0",
                        font=("Segoe UI", 9, "bold"), padding=(9, 6))
        style.configure("TButton", font=("Segoe UI", 10), padding=(12, 8),
                        background="#263447", foreground=self.TEXT)
        style.map("TButton", background=[("active", "#34465e"), ("disabled", "#202a36")])
        style.configure("Accent.TButton", background="#22c55e", foreground="#07140c",
                        font=("Segoe UI", 10, "bold"), padding=(14, 10))
        style.map("Accent.TButton", background=[("active", "#36dc70"), ("disabled", "#46545e")])
        style.configure("TCombobox", padding=6, fieldbackground="#0f1722", background="#263447",
                        foreground=self.TEXT, arrowcolor=self.ACCENT)
        style.configure("Accent.Horizontal.TProgressbar", troughcolor="#0f1722", background=self.ACCENT)

    def _build(self):
        outer = ttk.Frame(self.root, padding=20)
        outer.pack(fill="both", expand=True)

        # Header: dark dashboard styling, without pretending this is a VPN.
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 16))
        mark = tk.Canvas(header, width=44, height=44, bg=self.BG, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        mark.create_oval(2, 2, 42, 42, fill="#22c55e", outline="")
        mark.create_text(22, 22, text="Р", fill="#07140c", font=("Segoe UI", 19, "bold"))
        title_box = ttk.Frame(header)
        title_box.pack(side="left", fill="y")
        ttk.Label(title_box, text="РКН сосать", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_box, text=f"v{APP_VERSION} · Точечная помощь для выбранных сервисов", style="Muted.TLabel").pack(anchor="w")
        self.status_var = tk.StringVar(value="Проверяю состояние…")
        self.detail_var = tk.StringVar(value="")
        self.status_pill = ttk.Label(header, textvariable=self.status_var, style="Status.TLabel",
                                     padding=(12, 8), anchor="e")
        self.status_pill.pack(side="right", anchor="center")

        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, width=360)
        left.pack(side="left", fill="y", padx=(0, 14))
        left.pack_propagate(False)
        right = ttk.Frame(body, style="Panel.TFrame", padding=16)
        right.pack(side="left", fill="both", expand=True)

        # Main control card.
        card = ttk.Frame(left, style="Panel.TFrame", padding=16)
        card.pack(fill="x", pady=(0, 12))
        ttk.Label(card, text="СОСТОЯНИЕ", style="PanelMuted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w")
        ttk.Label(card, textvariable=self.status_var, style="Panel.TLabel",
                  font=("Segoe UI", 15, "bold"), wraplength=310).pack(anchor="w", pady=(9, 3))
        ttk.Label(card, textvariable=self.detail_var, style="PanelMuted.TLabel",
                  wraplength=310, justify="left").pack(anchor="w", pady=(0, 14))
        self.progress = ttk.Progressbar(card, mode="indeterminate", length=240,
                                        style="Accent.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(0, 14))
        self.progress.stop()
        self.progress.pack_forget()
        self.start_btn = ttk.Button(card, text="▶   Включить обход", style="Accent.TButton",
                                    command=self.start_engine)
        self.start_btn.pack(fill="x", pady=(0, 8))
        buttons = ttk.Frame(card, style="Panel.TFrame")
        buttons.pack(fill="x")
        self.install_btn = ttk.Button(buttons, text="Установить", command=self.install_engine)
        self.install_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.stop_btn = ttk.Button(buttons, text="Остановить", command=self.stop_engine)
        self.stop_btn.pack(side="left", fill="x", expand=True, padx=(5, 0))

        # Profile selector.
        profile = ttk.Frame(left, style="Panel.TFrame", padding=15)
        profile.pack(fill="x", pady=(0, 12))
        ttk.Label(profile, text="ПРОФИЛЬ", style="PanelMuted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.profile_var = tk.StringVar(value="Основной · универсальный")
        self.profile_files = {}
        self.profile_box = ttk.Combobox(profile, textvariable=self.profile_var, state="readonly", width=35)
        self.profile_box.pack(fill="x", pady=(8, 6))
        self.profile_box.bind("<<ComboboxSelected>>", lambda _e: self._profile_note())
        self.profile_note_var = tk.StringVar(value="Используются правила выбранной стратегии.")
        ttk.Label(profile, textvariable=self.profile_note_var, style="PanelMuted.TLabel",
                  wraplength=315, justify="left").pack(anchor="w")
        self.auto_btn = ttk.Button(profile, text="Автоподбор профиля", command=self.auto_select_profile)
        self.auto_btn.pack(fill="x", pady=(10, 0))

        tools = ttk.Frame(left)
        tools.pack(fill="x", pady=(0, 12))
        self.telegram_btn = ttk.Button(tools, text="Telegram Desktop", command=self.start_telegram_proxy)
        self.telegram_btn.pack(fill="x", pady=(0, 7))
        secondary = ttk.Frame(tools)
        secondary.pack(fill="x")
        self.diag_btn = ttk.Button(secondary, text="Проверка", command=self.diagnostics)
        self.diag_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.warp_btn = ttk.Button(secondary, text="WARP отдельно", command=self.open_warp)
        self.warp_btn.pack(side="left", fill="x", expand=True, padx=4)
        self.update_btn = ttk.Button(tools, text="Проверить обновления", command=self.check_updates)
        self.update_btn.pack(fill="x", pady=(7, 0))

        log_panel = ttk.Frame(left, style="Panel.TFrame", padding=11)
        log_panel.pack(fill="both", expand=True)
        ttk.Label(log_panel, text="ЖУРНАЛ", style="PanelMuted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.log_box = tk.Text(log_panel, height=6, bg="#0c1119", fg="#d8e4f0", insertbackground="white",
                               relief="flat", wrap="word", font=("Consolas", 8), state="disabled")
        self.log_box.pack(fill="both", expand=True, pady=(7, 0))

        # Playable 2048 replaces the location list.
        ttk.Label(right, text="2048", style="Panel.TLabel",
                  font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(right, text="Собери плитку 2048 · стрелки или WASD", style="PanelMuted.TLabel").pack(anchor="w", pady=(2, 12))
        scorebar = ttk.Frame(right, style="Panel.TFrame")
        scorebar.pack(fill="x", pady=(0, 10))
        self.game_score_var = tk.StringVar(value="Счёт  0")
        self.game_best_var = tk.StringVar(value="Рекорд  0")
        ttk.Label(scorebar, textvariable=self.game_score_var, style="ServiceChip.TLabel").pack(side="left")
        ttk.Label(scorebar, textvariable=self.game_best_var, style="ServiceChip.TLabel").pack(side="left", padx=(7, 0))
        ttk.Button(scorebar, text="Новая игра", command=self._new_2048).pack(side="right")
        self.game_note_var = tk.StringVar(value="Управление: ← ↑ → ↓ или W A S D")
        ttk.Label(right, textvariable=self.game_note_var, style="PanelMuted.TLabel").pack(anchor="w", pady=(0, 9))
        self.board_canvas = tk.Canvas(right, width=410, height=410, bg="#10151f", highlightthickness=0,
                                      takefocus=True, cursor="hand2")
        self.board_canvas.pack(fill="both", expand=True)
        self.board_canvas.bind("<Configure>", lambda _e: self._draw_2048())
        self.board_canvas.bind("<Button-1>", lambda _e: self.board_canvas.focus_set())
        for key in ("<Left>", "<Right>", "<Up>", "<Down>", "<KeyPress-a>", "<KeyPress-d>",
                    "<KeyPress-w>", "<KeyPress-s>", "<KeyPress-A>", "<KeyPress-D>", "<KeyPress-W>", "<KeyPress-S>"):
            self.board_canvas.bind(key, self._move_2048)

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(14, 0))
        ttk.Label(footer, text="ПОДДЕРЖИВАЕМЫЕ СЕРВИСЫ", style="Muted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 7))
        services = ttk.Frame(footer)
        services.pack(fill="x")
        for name, desc in (("Discord", "приложение · звонки"),
                           ("Telegram Desktop", "отдельный локальный мост"),
                           ("YouTube", "сайт в браузере")):
            tile = ttk.Frame(services, style="Panel.TFrame", padding=(12, 9))
            tile.pack(side="left", fill="x", expand=True, padx=(0, 8))
            ttk.Label(tile, text="●  " + name, style="Panel.TLabel",
                      font=("Segoe UI", 10, "bold")).pack(anchor="w")
            ttk.Label(tile, text=desc, style="PanelMuted.TLabel").pack(anchor="w", pady=(3, 0))

        self._new_2048()
        self.log("Готово. Для первого запуска установите сетевой компонент.")

    def _new_2048(self):
        self.board = [[0] * 4 for _ in range(4)]
        self.score = 0
        self.game_note_var.set("Управление: ← ↑ → ↓ или W A S D")
        self._spawn_2048()
        self._spawn_2048()
        self._draw_2048()
        self.board_canvas.focus_set()

    def _spawn_2048(self):
        empty = [(r, c) for r in range(4) for c in range(4) if self.board[r][c] == 0]
        if empty:
            r, c = random.choice(empty)
            self.board[r][c] = 4 if random.random() < 0.1 else 2

    @staticmethod
    def _collapse_2048(line):
        packed = [value for value in line if value]
        merged = []
        points = 0
        i = 0
        while i < len(packed):
            if i + 1 < len(packed) and packed[i] == packed[i + 1]:
                value = packed[i] * 2
                merged.append(value)
                points += value
                i += 2
            else:
                merged.append(packed[i])
                i += 1
        return merged + [0] * (len(line) - len(merged)), points

    def _move_2048(self, event):
        key = event.keysym.lower()
        direction = {"left": "left", "a": "left", "right": "right", "d": "right",
                     "up": "up", "w": "up", "down": "down", "s": "down"}.get(key)
        if not direction:
            return
        before = [row[:] for row in self.board]
        lines = []
        for i in range(4):
            if direction in ("left", "right"):
                line = self.board[i][:]
            else:
                line = [self.board[r][i] for r in range(4)]
            if direction in ("right", "down"):
                line.reverse()
            result, earned = self._collapse_2048(line)
            self.score += earned
            if direction in ("right", "down"):
                result.reverse()
            lines.append(result)
        if direction in ("left", "right"):
            self.board = lines
        else:
            self.board = [[lines[c][r] for c in range(4)] for r in range(4)]
        if self.board != before:
            self._spawn_2048()
        self._draw_2048()
        if any(2048 in row for row in self.board):
            self.game_note_var.set("Красиво! Ты собрал 2048. Можно продолжать или начать заново.")
        elif (not any(0 in row for row in self.board)
              and not any(self.board[r][c] == self.board[r + 1][c]
                          for r in range(3) for c in range(4))
              and not any(self.board[r][c] == self.board[r][c + 1]
                          for r in range(4) for c in range(3))):
            self.game_note_var.set("Ходов не осталось — начни новую игру.")
        return "break"

    def _draw_2048(self):
        if not hasattr(self, "board_canvas"):
            return
        canvas = self.board_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 250)
        height = max(canvas.winfo_height(), 250)
        side = min(width, height)
        x0, y0 = (width - side) / 2, (height - side) / 2
        gap = max(7, int(side * 0.022))
        cell = (side - gap * 5) / 4
        canvas.create_rectangle(x0, y0, x0 + side, y0 + side, fill="#263447", outline="", width=0)
        colors = {0: "#344253", 2: "#e8edf2", 4: "#d6eadc", 8: "#91dba8", 16: "#5bd77e",
                  32: "#35c96a", 64: "#20ad58", 128: "#f1d36b", 256: "#e9bd45",
                  512: "#e99c3d", 1024: "#e87944", 2048: "#22c55e"}
        for r in range(4):
            for c in range(4):
                value = self.board[r][c]
                x1 = x0 + gap + c * (cell + gap)
                y1 = y0 + gap + r * (cell + gap)
                x2, y2 = x1 + cell, y1 + cell
                color = colors.get(value, "#b64cc8")
                canvas.create_rectangle(x1, y1, x2, y2, fill=color, outline="")
                if value:
                    fg = "#15231a" if value <= 64 else "#ffffff"
                    size = max(13, int(cell * (0.36 if value >= 1024 else 0.43)))
                    canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=str(value),
                                       fill=fg, font=("Segoe UI", size, "bold"))
        self.game_score_var.set(f"Счёт  {self.score}")
        self.game_best_var.set(f"Плитка  {max((max(row) for row in self.board), default=0)}")

    def log(self, text: str):
        stamp = time.strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{stamp}] {text}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_busy(self, value: bool):
        self.busy = value
        if not value:
            self.operation_title = None
        elif self.operation_title == "Автоподбор профиля":
            self.detail_var.set("Подготавливаю проверку…")
        state = "disabled" if value else "normal"
        self.install_btn.configure(state=state)
        self.auto_btn.configure(state=state)
        self.start_btn.configure(state=state)
        self.stop_btn.configure(state=state)
        self.diag_btn.configure(state=state)
        self.telegram_btn.configure(state=state)
        self.update_btn.configure(state=state)
        self.warp_btn.configure(state=state)
        self.profile_box.configure(state="disabled" if value else "readonly")
        if value:
            self.status_var.set("Выполняю операцию…")
            self.progress.pack(anchor="w", fill="x", pady=(10, 0))
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def _background(self, title: str, func):
        if self.busy:
            return
        self.operation_title = title
        self._set_busy(True)
        def run():
            try:
                result = func()
                self.root.after(0, lambda: self._done(title, result, None))
            except Exception as exc:
                self.root.after(0, lambda e=str(exc): self._done(title, None, e))
        threading.Thread(target=run, daemon=True).start()

    def _done(self, title, result, error):
        self._set_busy(False)
        if error:
            self.log(f"{title}: ошибка: {error}")
            self.refresh_status()
            messagebox.showerror(title, error)
        else:
            if title == "Автоподбор профиля" and isinstance(result, dict):
                selected = result.get("strategy")
                selected_label = None
                if selected:
                    selected_label = next((key for key, value in self.profile_files.items() if value == selected), None)
                    if selected_label:
                        self.profile_var.set(selected_label)
                        self._profile_note()
                message = result.get("message", "Проверка завершена.")
                self.log(f"{title}: {message}")
                self.refresh_status()
                if result.get("status") == "fallback":
                    profile_name = selected_label or selected or "прежний профиль"
                    self.detail_var.set(f"Проверка неубедительна; оставлен профиль: {profile_name}. Подробности — в журнале.")
                else:
                    messagebox.showinfo(title, message)
                return
            if result:
                self.log(f"{title}: {result}")
            self.refresh_status()
            if title == "Запуск Telegram Desktop" and result:
                messagebox.showinfo("Telegram Desktop", result)

    def is_windows(self):
        if os.name != "nt":
            messagebox.showinfo("Эта версия для Windows", "Сетевой компонент работает только в Windows 10/11.")
            return False
        return True

    def _run_elevated(self, ps1: str, args: list[str] | None = None):
        if os.name != "nt":
            raise RuntimeError("Эта операция доступна только в Windows.")
        script = Path(__file__).resolve().parent / ps1
        if getattr(sys, "frozen", False):
            bundle_dir = Path(getattr(sys, "_MEIPASS", script.parent))
            script = bundle_dir / ps1
        params = f'-NoProfile -ExecutionPolicy Bypass -File "{script}"'
        for arg in args or []:
            params += f' "{arg.replace(chr(34), chr(39))}"'
        result = ctypes_shell_execute(str(script), params)
        if not result:
            raise RuntimeError("Не удалось запросить права администратора или запрос Windows был отменён.")

    def install_engine(self):
        if not self.is_windows():
            return
        if self.engine_path.joinpath("bin", "winws2.exe").exists():
            self.log("Компонент уже установлен; проверяю файлы.")
            self.refresh_profiles()
            return
        if not messagebox.askyesno("Установка сетевого компонента",
            "Будет загружен официальный компонент версии 2.0.0 и проверена контрольная сумма SHA-256. "
            "Потребуется подтверждение Windows для установки сетевого драйвера. Продолжить?"):
            return
        self._background("Установка компонента", self._install_engine_worker)

    def _install_engine_worker(self):
        state_dir = app_state_dir()
        state_dir.mkdir(parents=True, exist_ok=True)
        status_file = state_dir / "install-status.json"
        try:
            status_file.unlink(missing_ok=True)
        except OSError:
            pass
        self._run_elevated("install_engine.ps1", [str(self.engine_path), str(state_dir)])
        # The PowerShell installer allows up to 90 seconds for the official
        # download. Leave enough time for that request plus verification/extraction.
        for _ in range(240):
            if status_file.exists():
                import json
                try:
                    status = json.loads(status_file.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    time.sleep(0.5)
                    continue
                if status.get("status") == "ok":
                    return f"установлен официальный компонент {status.get('version')}, SHA-256 {status.get('sha256')}"
                if status.get("status") == "error":
                    raise RuntimeError(status.get("message", "Ошибка установки компонента"))
            time.sleep(0.5)
        raise RuntimeError("Установщик не ответил за 120 секунд. Проверьте, завершилось ли окно PowerShell, и доступен ли интернет.")

    def auto_select_profile(self):
        if not self.is_windows():
            return
        if not (self.engine_path / "bin" / "winws2.exe").exists():
            messagebox.showwarning("Автоподбор", "Сначала установи сетевой компонент.")
            return
        if not messagebox.askyesno(
            "Автоподбор профиля",
            "Приложение проверит профили по очереди. Интернет может прерываться на несколько секунд "
            "во время каждой проверки, а весь подбор может занять до 15 минут. Если WARP подключён, "
            "сначала отключи его, иначе результаты будут измерены через WARP. В конце включится лучший "
            "профиль, если найдётся тот, который проходит проверки Discord и YouTube. "
            "Для Telegram отдельно проверяется только локальный мост. Продолжить?"
        ):
            return
        fallback_strategy = self.profile_files.get(self.profile_var.get(), "general.bat")
        self._background("Автоподбор профиля", lambda: self._auto_select_worker(fallback_strategy))

    def _auto_select_worker(self, fallback_strategy: str):
        state_dir = app_state_dir()
        state_dir.mkdir(parents=True, exist_ok=True)
        result_path = state_dir / "auto-select-result.json"
        result_path.unlink(missing_ok=True)
        self._run_elevated("auto_select_engine.ps1", [str(self.engine_path), str(self.state_path), str(result_path), fallback_strategy])
        last_progress = None
        for _ in range(1800):  # up to 15 minutes for the full profile set
            if result_path.exists():
                try:
                    import json
                    result = json.loads(result_path.read_text(encoding="utf-8-sig"))
                    if result.get("status") == "testing":
                        progress = (result.get("index"), result.get("total"), result.get("candidate"))
                        if progress != last_progress:
                            last_progress = progress
                            message = result.get("message", "Проверяю профиль…")
                            self.root.after(0, lambda text=message: self.detail_var.set(text))
                    elif result.get("status") == "error":
                        raise RuntimeError(result.get("message", "Автоподбор завершился с ошибкой."))
                    elif result.get("status") in ("done", "fallback", "no_match"):
                        return result
                except (ValueError, OSError):
                    pass
            time.sleep(0.5)
        raise RuntimeError(f"Автоподбор не ответил за 15 минут. Результат: {result_path}")

    @staticmethod
    def _profile_label(filename: str, index: int) -> str:
        low = filename.lower()
        if filename == "general.bat":
            return "Основной · универсальный"
        if "exp" in low:
            return "Экспериментальный профиль"
        if "fake tls auto" in low:
            variant = re.search(r"alt(\d*)", low)
            suffix = f" №{variant.group(1)}" if variant and variant.group(1) else ""
            return f"Автонастройка TLS{suffix}"
        if "simple fake" in low:
            variant = re.search(r"alt(\d*)", low)
            suffix = f" №{variant.group(1)}" if variant and variant.group(1) else ""
            return f"Упрощённый профиль{suffix}"
        variant = re.search(r"alt(\d*)", low)
        if variant:
            suffix = f" №{variant.group(1)}" if variant.group(1) else " №1"
            return f"Альтернативный профиль{suffix}"
        return f"Профиль №{index}"

    def refresh_profiles(self):
        files = sorted((p.name for p in self.engine_path.glob("general*.bat")),
                       key=lambda name: (name != "general.bat", name.lower()))
        if not files:
            files = ["general.bat"]
        self.profile_files = {}
        for i, filename in enumerate(files, start=1):
            label = self._profile_label(filename, i)
            while label in self.profile_files:
                label += " · доп."
            self.profile_files[label] = filename
        labels = list(self.profile_files)
        self.profile_box.configure(values=labels)
        if not self._profile_preference_loaded:
            self._profile_preference_loaded = True
            try:
                preferred = self.profile_preference_path.read_text(encoding="utf-8-sig").strip()
                label = next((name for name, filename in self.profile_files.items() if filename == preferred), None)
                if label:
                    self.profile_var.set(label)
            except OSError:
                pass
        if self.profile_var.get() not in self.profile_files:
            self.profile_var.set("Основной · универсальный" if "Основной · универсальный" in self.profile_files else labels[0])

    def _profile_note(self):
        label = self.profile_var.get()
        self.profile_note_var.set("Действуют сетевые правила выбранного профиля. "
                                   f"Выбрано: {label}")
        filename = self.profile_files.get(label)
        if filename:
            try:
                self.profile_preference_path.parent.mkdir(parents=True, exist_ok=True)
                self.profile_preference_path.write_text(filename, encoding="utf-8")
            except OSError:
                pass

    def start_engine(self):
        if not self.is_windows():
            return
        if not (self.engine_path / "bin" / "winws2.exe").exists():
            messagebox.showwarning("Компонент не найден", "Сначала нажмите «Установить компонент».")
            return
        if not messagebox.askyesno("Включить режим обхода",
            "Потребуются права администратора. Основной обход использует сетевые правила профиля, "
            "а не VPN; строгая изоляция по отдельным программам не гарантируется. Продолжить?"):
            return
        selected_label = self.profile_var.get()
        strategy_file = self.profile_files.get(selected_label, "general.bat")
        strategy = self.engine_path / strategy_file
        self._background("Включение обхода", lambda: self._start_worker(strategy, selected_label))

    def _start_worker(self, strategy: Path, profile_label: str):
        self._run_elevated("start_engine.ps1", [str(self.engine_path), str(strategy), str(self.state_path)])
        # The elevated script may take time to open the strategy and start the driver.
        # Wait longer than its own startup deadline so we can report its actual result.
        for _ in range(40):
            if self.state_path.exists():
                try:
                    import json
                    # Windows PowerShell 5 writes UTF-8 JSON with a BOM; accept both BOM and no-BOM files.
                    state = json.loads(self.state_path.read_text(encoding="utf-8-sig"))
                    if state.get("status") == "running":
                        return f"Обход включён: {profile_label}"
                    if state.get("status") == "error":
                        raise RuntimeError(state.get("message", "Ошибка запуска движка"))
                except (ValueError, OSError):
                    pass
            time.sleep(1)
        raise RuntimeError("Не получено подтверждение запуска за 40 секунд. Проверьте журнал приложения и Windows.")

    def stop_engine(self):
        if not self.is_windows():
            return
        if not self.state_path.exists():
            messagebox.showinfo("Состояние", "Сейчас приложение не управляет запущенным сетевым компонентом.")
            return
        self._background("Остановка обхода", self._stop_worker)

    def _stop_worker(self):
        self._run_elevated("stop_engine.ps1", [str(self.engine_path), str(self.state_path)])
        for _ in range(12):
            if not self.state_path.exists():
                return "сетевой компонент остановлен"
            time.sleep(0.5)
        raise RuntimeError("Не удалось подтвердить остановку компонента.")

    @staticmethod
    def _run_hidden(args):
        """Run a Windows console utility without flashing a console window."""
        options = {"capture_output": True, "text": True, "timeout": 5}
        if os.name == "nt":
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            options["startupinfo"] = startup
            options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return subprocess.run(args, **options).stdout.lower()

    def _engine_running(self):
        if os.name != "nt":
            return False
        try:
            out = self._run_hidden(["tasklist", "/FI", "IMAGENAME eq winws2.exe", "/NH"])
            return "winws2.exe" in out
        except Exception:
            return False

    def _owns_running_engine(self):
        try:
            import json
            state = json.loads(self.state_path.read_text(encoding="utf-8-sig"))
            return state.get("status") == "running"
        except (OSError, ValueError, AttributeError):
            return False

    def refresh_status(self):
        self.refresh_profiles()
        if self.busy and self.operation_title == "Автоподбор профиля":
            self.status_var.set("Идёт проверка профилей")
            if not self.detail_var.get():
                self.detail_var.set("Проверяю подключения; не закрывай окно.")
            self.stop_btn.configure(state="disabled")
            self.start_btn.configure(state="disabled")
            return
        exists = (self.engine_path / "bin" / "winws2.exe").exists()
        self.warp_btn.configure(state="normal" if not self.busy else "disabled")
        if self._engine_running():
            if self._owns_running_engine():
                self.status_var.set("Обход блокировок включён")
                self.detail_var.set("Запущен из этого приложения.")
            else:
                self.status_var.set("Обнаружен другой запущенный обход")
                self.detail_var.set("Остановите его в том приложении, которым вы его запускали.")
        elif exists:
            self.status_var.set("Компонент установлен · обход выключен")
            self.detail_var.set(f"Папка движка: {self.engine_path}")
        else:
            self.status_var.set("Компонент ещё не установлен")
            self.detail_var.set("Установка проверит контрольную сумму официального архива.")
        self.stop_btn.configure(state="normal" if self.state_path.exists() and not self.busy else "disabled")
        if self.busy:
            self.start_btn.configure(state="disabled")
            self.install_btn.configure(state="disabled")

    def _tick(self):
        self.refresh_status()
        self.root.after(3000, self._tick)

    def diagnostics(self):
        lines = []
        lines.append(f"Windows: {'да' if sys.platform == 'win32' else 'нет'}")
        lines.append(f"Компонент установлен: {'да' if (self.engine_path / 'bin' / 'winws2.exe').exists() else 'нет'}")
        lines.append(f"Процесс обхода обнаружен: {'да' if self._engine_running() else 'нет'}")
        lines.append(f"Клиент WARP обнаружен: {'да' if self._warp_exe() is not None else 'нет'}")
        lines.append("Режим основного обхода: сетевые правила профиля, не VPN")
        lines.append("Строгая изоляция правил по отдельным программам: не гарантируется")
        messagebox.showinfo("Диагностика", "\n".join(lines))
        self.log("Диагностика выполнена.")

    def _warp_exe(self):
        if os.name != "nt":
            return None
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Cloudflare" / "Cloudflare WARP" / "Cloudflare WARP.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Cloudflare" / "Cloudflare WARP" / "Cloudflare WARP.exe",
        ]
        return next((p for p in candidates if p.exists()), None)

    def open_warp(self):
        exe = self._warp_exe()
        if not exe:
            messagebox.showinfo("Cloudflare WARP", "Клиент WARP не найден. Установите его из официального источника.")
            return
        if not messagebox.askyesno("Cloudflare WARP",
            "WARP может изменить сетевой маршрут всего компьютера, а не только Discord, Telegram или YouTube. "
            "Продолжить и открыть клиент WARP?"):
            return
        try:
            os.startfile(str(exe))
            self.log("Открыт официальный клиент Cloudflare WARP. Подключение включается в его окне.")
        except Exception as e:
            messagebox.showerror("Cloudflare WARP", str(e))

    def _telegram_proxy_running(self):
        if os.name != "nt":
            return False
        try:
            text = self._run_hidden(["tasklist", "/FI", "IMAGENAME eq TgWsProxy_windows.exe", "/NH"])
            return "tgwsproxy_windows.exe" in text
        except Exception:
            return False

    def start_telegram_proxy(self):
        if not self.is_windows():
            return
        if self._telegram_proxy_running():
            messagebox.showinfo("Telegram Desktop",
                "Мост уже запущен. Рядом с часами найди его значок, нажми по нему правой кнопкой и выбери «Открыть в Telegram».")
            return
        if not messagebox.askyesno("Telegram Desktop",
            "Скачать и проверить официальный мост для Telegram Desktop? Он настраивает прокси только для Telegram и не включает WARP."):
            return
        self._background("Запуск Telegram Desktop", self._telegram_proxy_worker)

    def _telegram_proxy_worker(self):
        folder = telegram_proxy_root()
        folder.mkdir(parents=True, exist_ok=True)
        exe = folder / "TgWsProxy_windows.exe"
        valid = False
        if exe.exists():
            digest = hashlib.sha256(exe.read_bytes()).hexdigest()
            valid = digest.lower() == TG_PROXY_SHA256
            if not valid:
                exe.unlink()
        if not valid:
            temp = folder / "TgWsProxy_windows.download"
            request = urllib.request.Request(TG_PROXY_URL, headers={"User-Agent": "RknSosat/1.0"})
            try:
                with urllib.request.urlopen(request, timeout=90) as response, temp.open("wb") as output:
                    while True:
                        block = response.read(256 * 1024)
                        if not block:
                            break
                        output.write(block)
                        if output.tell() > 35 * 1024 * 1024:
                            raise RuntimeError("Скачанный файл неожиданно большой. Загрузка отменена.")
                digest = hashlib.sha256(temp.read_bytes()).hexdigest().lower()
                if digest != TG_PROXY_SHA256:
                    raise RuntimeError("Контрольная сумма моста Telegram не совпала. Файл удалён.")
                os.replace(temp, exe)
            finally:
                temp.unlink(missing_ok=True)
        os.startfile(str(exe))
        for _ in range(20):
            if self._telegram_proxy_running():
                return ("Мост запущен. Найди его значок возле часов, нажми правой кнопкой "
                        "и выбери «Открыть в Telegram». После этого подтверди подключение в Telegram.")
            time.sleep(0.5)
        raise RuntimeError("Мост скачан, но его окно не появилось. Проверь, не заблокировал ли файл Защитник Windows.")

    def check_updates(self):
        messagebox.showinfo("Обновление", f"Установленная версия компонента: {ENGINE_VERSION}.\n"
            "Автоматическая установка новых релизов появится после проверки обновления и новой контрольной суммы.")

    def on_close(self):
        if self.busy:
            messagebox.showwarning("Подождите", "Сейчас выполняется операция. Не закрывай приложение до её завершения.")
            return
        if self.state_path.exists():
            if not messagebox.askyesno("Выход", "Обход включён. Закрыть окно, оставив его работать?"):
                return
        self.root.destroy()


def ctypes_shell_execute(script: str, params: str) -> bool:
    """Raise a PowerShell helper with UAC; return False if elevation is cancelled."""
    import ctypes
    ps = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(ps), params, str(Path(script).parent), 1)
    return int(rc) > 32


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
