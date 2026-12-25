# -*- coding: utf-8 -*-
import os, re, time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
import cv2
from PIL import Image, ImageTk, ImageDraw
from faster_whisper.audio import decode_audio
import sounddevice as sd

from core_subtitles import (
    read_subtitles, write_subtitles, cleanup_items,
    format_time, parse_time_str, split_tag,
    set_tag, strip_any_tag, strip_gender_tag, make_bracket_tag
)
from name_library import list_libraries, load_library, apply_library
from tag_history import load_tag_history, save_tag_history, remember_tag

BG = "#0d1117"
PANEL = "#161b22"
PANEL_2 = "#1f2630"
BORDER = "#30363d"
ACCENT = "#58a6ff"
ACCENT_2 = "#1f6feb"
GREEN = "#2ea043"
RED = "#f85149"
TEXT = "#e6edf3"
MUTED = "#8b949e"
HOVER = "#21262d"


def make_button(parent, text, command, primary=False, danger=False):
    bg = GREEN if primary else (RED if danger else PANEL_2)
    fg = "#ffffff" if primary or danger else TEXT
    b = tk.Button(parent, text=text, command=command,
                  bg=bg, fg=fg,
                  activebackground=HOVER, activeforeground=TEXT,
                  relief="flat", bd=0, cursor="hand2",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=5)
    b.bind("<Enter>", lambda e: b.config(bg=HOVER if not primary and not danger else bg))
    b.bind("<Leave>", lambda e: b.config(bg=bg))
    return b


class VideoTab:
    def __init__(self, parent):
        self.parent = parent
        self.parent.configure(bg=BG)

        self.items = []
        self.checked = set()
        self.selected_index = None
        self.out_path = None
        self.undo_stack = []
        self.undo_max = 50
        self.tag_history = load_tag_history()

        self.duration = 0.0
        self.current_time = 0.0
        self.audio_data = None
        self.sr = 16000
        self.video_cap = None
        self.is_video = False
        self.is_playing = False
        self.play_start_wall = 0.0
        self.play_start_pos = 0.0
        self.play_job = None
        self.current_photo = None
        self.preview_size = (480, 270)
        self.oscope_size = (480, 150)
        self.oscope_window = 1.0
        self.oscope_photo = None

        self._no_seek_idx = None
        self._auto_row = None
        self._drag_start_idx = None
        self._drag_last_idx = None
        self._drag_active = False

        self._build_ui()

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        f.pack(**kw)
        return f

    def _build_ui(self):
        top = tk.Frame(self.parent, bg=BG)
        top.pack(fill="x", padx=18, pady=(12, 6))
        tk.Label(top, text="Видео + субтитры",
                 font=("Segoe UI", 15, "bold"), bg=BG, fg=TEXT).pack(side="left")

        tk.Label(top, text="Видео/аудио:", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(16, 6))
        self.media_path = tk.StringVar()
        tk.Entry(top, textvariable=self.media_path, state="readonly",
                 bg=PANEL_2, fg=TEXT, relief="flat", font=("Segoe UI", 10), width=30).pack(side="left", ipady=5)
        make_button(top, "Выбрать...", self.choose_media).pack(side="left", padx=(6, 0))

        tk.Label(top, text="Субтитры:", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(12, 6))
        self.srt_path_var = tk.StringVar()
        tk.Entry(top, textvariable=self.srt_path_var, state="readonly",
                 bg=PANEL_2, fg=TEXT, relief="flat", font=("Segoe UI", 10), width=30).pack(side="left", ipady=5)
        make_button(top, "Выбрать...", self.choose_srt).pack(side="left", padx=(6, 0))

        main = tk.Frame(self.parent, bg=BG)
        main.pack(fill="both", expand=True, padx=18, pady=6)

        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 12))

        # ----- Предпросмотр -----
        prev_card = self._card(left, fill="x", pady=(0, 8))
        self.preview_label = tk.Label(prev_card, bg="#000000", width=480, height=270)
        self.preview_label.pack(padx=12, pady=12)
        self.preview_label.bind("<Button-1>", lambda e: self.toggle_play())

        ctrl = tk.Frame(prev_card, bg=PANEL)
        ctrl.pack(fill="x", padx=12, pady=(0, 12))
        self.btn_play = make_button(ctrl, "▶  Играть", self.toggle_play, primary=True)
        self.btn_play.pack(side="left")
        make_button(ctrl, "⏮  В начало", lambda: self.seek(0.0, reset_selection=True)).pack(side="left", padx=(8, 0))
        self.time_var = tk.StringVar(value="00:00:00,000 / 00:00:00,000")
        tk.Label(ctrl, textvariable=self.time_var, bg=PANEL, fg=MUTED,
                 font=("Consolas", 9)).pack(side="right")

        self.scale = ttk.Scale(left, from_=0.0, to=1.0, orient="horizontal",
                               command=self._on_scale)
        self.scale.pack(fill="x", pady=(0, 8))

        # ----- Осциллограф -----
        osc_card = self._card(left, fill="x", pady=(0, 8))
        self.osc_title_var = tk.StringVar(
            value="Осциллограф (окно 1.00 с) — клик/перетаскивание, колесо — масштаб")
        tk.Label(osc_card, textvariable=self.osc_title_var,
                 font=("Segoe UI", 8, "bold"), bg=PANEL, fg=MUTED).pack(anchor="w", padx=12, pady=(8, 4))
        self.oscope_label = tk.Label(osc_card, bg="#0c0c14", width=480, height=150, cursor="hand2")
        self.oscope_label.pack(padx=12, pady=(0, 10))
        self.oscope_label.bind("<Button-1>", self._on_oscope_click)
        self.oscope_label.bind("<B1-Motion>", self._on_oscope_click)
        self.oscope_label.bind("<MouseWheel>", self._on_oscope_wheel)

        # ----- Панель меток -----
        tag_card = self._card(left, fill="x", pady=(0, 8))
        tk.Label(tag_card, text="Метки", font=("Segoe UI", 10, "bold"),
                 bg=PANEL, fg=TEXT).pack(anchor="w", padx=12, pady=(10, 4))

        r1 = tk.Frame(tag_card, bg=PANEL)
        r1.pack(fill="x", padx=12, pady=(0, 6))
        for label, tag in (("+ [М]", "[М]"), ("+ [Ж]", "[Ж]"),
                           ("[Рассказчик]", "[Рассказчик]"), ("[Фон]", "[Фон]")):
            make_button(r1, label, lambda t=tag: self.tag_selected(t)).pack(side="left", padx=(0, 5))

        r2 = tk.Frame(tag_card, bg=PANEL)
        r2.pack(fill="x", padx=12, pady=(0, 6))
        tk.Label(r2, text="Имя/роль:", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        self.custom_tag_var = tk.StringVar(value="")
        self.tag_combo = ttk.Combobox(r2, textvariable=self.custom_tag_var,
                                      values=self.tag_history, width=16, state="normal")
        self.tag_combo.pack(side="left", ipady=4, padx=(0, 6))
        self.tag_combo.bind("<Return>", lambda e: self.assign_custom_selected())
        make_button(r2, "Назначить", self.assign_custom_selected).pack(side="left", padx=(0, 5))
        make_button(r2, "На весь файл", self.assign_custom_all).pack(side="left")

        r3 = tk.Frame(tag_card, bg=PANEL)
        r3.pack(fill="x", padx=12, pady=(0, 12))
        make_button(r3, "Убрать метку", self.untag_selected, danger=True).pack(side="left", padx=(0, 5))
        make_button(r3, "Снять [М]/[Ж]", self.untag_gender_selected).pack(side="left", padx=(0, 5))
        make_button(r3, "Снять все метки", self.untag_all).pack(side="left")

        # ----- Правая часть -----
        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        list_card = self._card(right, fill="both", expand=True, pady=(0, 10))
        tk.Label(list_card, text="Субтитры (клик — перемотка; тяни мышкой — диапазон)",
                 font=("Segoe UI", 10, "bold"), bg=PANEL, fg=TEXT).pack(anchor="w", padx=12, pady=(10, 6))

        tf = tk.Frame(list_card, bg=PANEL)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.tree = ttk.Treeview(tf, columns=("chk", "num", "time", "text"),
                                 show="headings", height=12, selectmode="extended")
        self.tree.heading("chk", text="✓")
        self.tree.heading("num", text="#")
        self.tree.heading("time", text="Время")
        self.tree.heading("text", text="Текст")
        self.tree.column("chk", width=30, anchor="center")
        self.tree.column("num", width=40, anchor="center")
        self.tree.column("time", width=170, anchor="center")
        self.tree.column("text", width=340, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        sc = tk.Scrollbar(tf, command=self.tree.yview)
        sc.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sc.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<ButtonPress-1>", self._on_tree_press)
        self.tree.bind("<B1-Motion>", self._on_tree_drag)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_release)

        edit_card = self._card(right, fill="x")
        tk.Label(edit_card, text="Правка выбранной строки", font=("Segoe UI", 10, "bold"),
                 bg=PANEL, fg=TEXT).pack(anchor="w", padx=12, pady=(10, 4))
        ef = tk.Frame(edit_card, bg=PANEL)
        ef.pack(fill="x", padx=12, pady=(0, 10))

        tk.Label(ef, text="Начало:", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
        self.ent_start = tk.Entry(ef, bg=PANEL_2, fg=TEXT, relief="flat", width=15, font=("Consolas", 9))
        self.ent_start.grid(row=0, column=1, padx=(4, 10))
        tk.Label(ef, text="Конец:", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=2, sticky="w")
        self.ent_end = tk.Entry(ef, bg=PANEL_2, fg=TEXT, relief="flat", width=15, font=("Consolas", 9))
        self.ent_end.grid(row=0, column=3, padx=(4, 10))

        make_button(ef, "Применить", self.apply_edit, primary=True).grid(row=0, column=4)
        make_button(ef, "↶ Отменить", self.undo).grid(row=0, column=5, padx=(8, 0))
        make_button(ef, "Дублировать", self.duplicate_selected).grid(row=0, column=6, padx=(8, 0))
        make_button(ef, "Удалить", self.delete_selected, danger=True).grid(row=0, column=7, padx=(8, 0))

        self.ent_text = tk.Text(ef, bg=PANEL_2, fg=TEXT, relief="flat",
                                height=3, font=("Segoe UI", 10), wrap="word")
        self.ent_text.grid(row=1, column=0, columnspan=8, sticky="ew", pady=(8, 0))
        ef.columnconfigure(4, weight=1)

        bottom = self._card(self.parent, fill="x", padx=18, pady=(0, 12))
        row = tk.Frame(bottom, bg=PANEL)
        row.pack(fill="x", padx=12, pady=10)
        make_button(row, "Сохранить всё...", lambda: self.save_dialog(False), primary=True).pack(side="left", padx=(0, 8))
        make_button(row, "Сохранить отмеченные...", lambda: self.save_dialog(True)).pack(side="left", padx=(0, 8))

        tk.Label(row, text="Библиотека имён:", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(6, 4))
        self.lib_var = tk.StringVar(value="")
        ttk.Combobox(row, textvariable=self.lib_var, width=20,
                     values=["(без библиотеки)"] + list_libraries(),
                     state="readonly").pack(side="left", padx=(0, 8))
        make_button(row, "Применить имена", self.apply_name_library).pack(side="left", padx=(0, 8))

    # ---------- ФАЙЛЫ ----------
    def choose_media(self):
        p = filedialog.askopenfilename(
            title="Видео или аудио",
            filetypes=[("Медиа", "*.mp4 *.mov *.mkv *.avi *.webm *.mp3 *.wav *.m4a *.aac *.ogg *.flac"),
                       ("Все", "*.*")]
        )
        if not p:
            return
        self.stop_playback()
        self.media_path.set(p)
        self.load_media(p)
        if not self.srt_path_var.get():
            base = os.path.splitext(p)[0]
            for ext in (".srt", ".ass", ".ssa", ".vtt", ".sub", ".smi"):
                cand = base + ext
                if os.path.exists(cand):
                    self._load_srt(cand)
                    break

    def choose_srt(self):
        p = filedialog.askopenfilename(
            title="Файл субтитров",
            filetypes=[("Субтитры", "*.srt *.ass *.ssa *.vtt *.sub *.smi"), ("Все", "*.*")]
        )
        if not p:
            return
        self._load_srt(p)

    def _load_srt(self, path):
        self.srt_path_var.set(path)
        try:
            raw = read_subtitles(path)
            self.items = cleanup_items(raw)
            self.checked.clear()
            self.selected_index = None
            self.refresh_tree()
            self._apply_duration_fallback()
            print(f"Загружено строк: {len(self.items)}", flush=True)
        except Exception as e:
            print("Ошибка чтения:", e, flush=True)
            messagebox.showerror("Ошибка чтения", str(e))

    def load_media(self, path):
        self.preview_label.configure(image="")
        self.current_photo = None
        if self.video_cap:
            self.video_cap.release()
        self.video_cap = None
        self.is_video = False
        self.audio_data = None
        self.duration = 0.0
        self.current_time = 0.0

        try:
            self.audio_data = decode_audio(path, sampling_rate=16000)
            self.sr = 16000
            self.duration = len(self.audio_data) / self.sr
        except Exception as e:
            print("Звук не декодирован:", e, flush=True)

        try:
            cap = cv2.VideoCapture(path)
            if cap.isOpened():
                fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
                frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
                vd = frames / fps if fps else 0
                if vd > 0.1:
                    self.video_cap = cap
                    self.is_video = True
                    if self.duration <= 0:
                        self.duration = vd
                else:
                    cap.release()
            else:
                cap.release()
        except Exception as e:
            print("Видео не открыто:", e, flush=True)

        if self.duration > 0:
            self.scale.configure(to=self.duration)
            self.seek(0.0)
            self.update_time(0.0)
        else:
            self._apply_duration_fallback()

    def _apply_duration_fallback(self):
        if self.duration > 0 or not self.items:
            return
        max_end = max(e for _, e, _ in self.items)
        self.duration = max_end + 1.0
        try:
            self.scale.configure(to=self.duration)
        except Exception:
            pass
        self.update_time(self.current_time)
        print(f"Видео не загружено — шкала по таймкодам (до {format_time(self.duration)}).", flush=True)

    def render_at(self, t):
        t = max(0.0, min(t, self.duration)) if self.duration > 0 else 0.0
        self.current_time = t
        w, h = self.preview_size
        if self.is_video and self.video_cap:
            self.video_cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, fr = self.video_cap.read()
            if ok and fr is not None:
                img = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
                img.thumbnail((w, h), Image.Resampling.LANCZOS)
                cv = Image.new("RGB", (w, h), (0, 0, 0))
                cv.paste(img, ((w - img.width) // 2, (h - img.height) // 2))
                self.current_photo = ImageTk.PhotoImage(cv)
                self.preview_label.configure(image=self.current_photo)
                self._draw_oscilloscope(t)
                return

        cv = Image.new("RGB", (w, h), (13, 17, 23))
        if self.audio_data is not None and len(self.audio_data):
            step = max(1, len(self.audio_data) // w)
            peaks = []
            for i in range(0, len(self.audio_data) - step, step):
                c = self.audio_data[i:i + step]
                peaks.append(float(np.max(np.abs(c))) if c.size else 0.0)
            mp = max(peaks) if peaks else 1.0
            dr = ImageDraw.Draw(cv)
            mid = h // 2
            for x, p in enumerate(peaks[:w]):
                amp = int((p / (mp or 1.0)) * (h * 0.42))
                dr.line([(x, mid - amp), (x, mid + amp)], fill=(88, 166, 255))
            if self.duration > 0:
                cx = int((t / self.duration) * w)
                dr.line([(cx, 0), (cx, h)], fill=(46, 160, 67), width=2)
        self.current_photo = ImageTk.PhotoImage(cv)
        self.preview_label.configure(image=self.current_photo)
        self._draw_oscilloscope(t)

    def _draw_oscilloscope(self, t_sec):
        w, h = self.oscope_size
        canvas = Image.new("RGB", (w, h), (12, 12, 20))
        draw = ImageDraw.Draw(canvas)

        for i in range(1, 8):
            x = int(w * i / 8)
            draw.line([(x, 0), (x, h)], fill=(28, 30, 44), width=1)
        mid = h // 2
        half_h = h // 2 - 8
        for frac, col in ((1.0, (40, 42, 60)), (0.5, (32, 34, 50)), (0.0, (70, 75, 100))):
            off = int(frac * half_h)
            draw.line([(0, mid - off), (w, mid - off)], fill=col, width=1)
            if off > 0:
                draw.line([(0, mid + off), (w, mid + off)], fill=col, width=1)

        if self.audio_data is not None and len(self.audio_data) > 0:
            sr = self.sr
            audio = self.audio_data
            half = self.oscope_window / 2.0
            t0 = t_sec - half
            t1 = t_sec + half
            total_dur = max(1e-6, t1 - t0)
            n_samples = len(audio)
            for x in range(w):
                tx0 = t0 + (x / w) * total_dur
                tx1 = t0 + ((x + 1) / w) * total_dur
                s0 = int(tx0 * sr)
                s1 = int(tx1 * sr)
                if s1 <= 0 or s0 >= n_samples:
                    continue
                s0 = max(0, s0)
                s1 = min(n_samples, max(s0 + 1, s1))
                chunk = audio[s0:s1]
                if chunk.size == 0:
                    continue
                mn = float(np.min(chunk))
                mx = float(np.max(chunk))
                mn = max(-1.0, min(1.0, mn))
                mx = max(-1.0, min(1.0, mx))
                y1 = mid - int(mx * half_h)
                y2 = mid - int(mn * half_h)
                if y1 == y2:
                    draw.point((x, y1), fill=(88, 166, 255))
                else:
                    draw.line([(x, y1), (x, y2)], fill=(88, 166, 255), width=1)

        cx = w // 2
        draw.line([(cx, 0), (cx, h)], fill=(248, 81, 73), width=2)
        draw.text((6, 4), f"t = {format_time(t_sec)}  окно {self.oscope_window:.2f}s",
                  fill=(139, 148, 158))

        self.oscope_photo = ImageTk.PhotoImage(canvas)
        self.oscope_label.configure(image=self.oscope_photo)

    def _on_oscope_click(self, event):
        if self.duration <= 0:
            return
        w = self.oscope_size[0]
        frac = max(0.0, min(1.0, event.x / max(1, w)))
        half = self.oscope_window / 2.0
        t = self.current_time - half + frac * self.oscope_window
        t = max(0.0, min(self.duration, t))
        self.seek(t)

    def _on_oscope_wheel(self, event):
        if self.duration <= 0:
            return
        delta = getattr(event, "delta", 0)
        if delta > 0:
            self.oscope_window = max(0.1, self.oscope_window / 1.25)
        elif delta < 0:
            self.oscope_window = min(4.0, self.oscope_window * 1.25)
        self.osc_title_var.set(
            f"Осциллограф (окно {self.oscope_window:.2f} с) — клик/перетаскивание, колесо — масштаб"
        )
        self._draw_oscilloscope(self.current_time)

    def toggle_play(self):
        if self.is_playing:
            self.pause_playback()
        else:
            self.start_playback()

    def start_playback(self):
        if self.duration <= 0 or self.audio_data is None:
            return
        self.is_playing = True
        self.btn_play.config(text="⏸  Пауза")
        pos = float(self.scale.get())
        self.play_start_wall = time.time()
        self.play_start_pos = pos
        self._auto_row = None
        try:
            idx = int(pos * self.sr)
            if idx < len(self.audio_data):
                sd.stop()
                sd.play(self.audio_data[idx:], self.sr, blocking=False)
        except Exception as e:
            print("Ошибка воспроизведения:", e, flush=True)
        self._tick_play()

    def _tick_play(self):
        if not self.is_playing:
            return
        pos = self.play_start_pos + (time.time() - self.play_start_wall)
        if pos >= self.duration:
            self.stop_playback()
            return
        self.scale.set(pos)
        self.update_time(pos)
        self.render_at(pos)
        self._check_auto_advance(pos)
        self.play_job = self.parent.after(40, self._tick_play)

    def _check_auto_advance(self, pos):
        if not self.items or self._drag_active:
            return
        cur = None
        for i, (s, e, _) in enumerate(self.items):
            if s <= pos <= e:
                cur = i
                break
        if cur is None:
            return
        if cur != self._auto_row:
            self._auto_row = cur
            if cur != self.selected_index:
                self._select_row_no_seek(cur)

    def _select_row_no_seek(self, idx):
        if idx < 0 or idx >= len(self.items):
            return
        self._no_seek_idx = idx
        try:
            self.tree.selection_set(str(idx))
            self.tree.see(str(idx))
        except Exception:
            pass

    def pause_playback(self):
        if not self.is_playing:
            return
        self.is_playing = False
        if self.play_job:
            self.parent.after_cancel(self.play_job)
            self.play_job = None
        try:
            sd.stop()
        except Exception:
            pass
        self.btn_play.config(text="▶  Играть")

    def stop_playback(self):
        self.is_playing = False
        self._auto_row = None
        if self.play_job:
            self.parent.after_cancel(self.play_job)
            self.play_job = None
        try:
            sd.stop()
        except Exception:
            pass
        self.btn_play.config(text="▶  Играть")

    def _on_scale(self, v):
        if not self.is_playing:
            try:
                t = float(v)
                self.update_time(t)
                self.render_at(t)
            except Exception:
                pass

    def seek(self, t, reset_selection=False):
        if self.duration <= 0:
            return
        t = max(0.0, min(t, self.duration))
        was = self.is_playing
        self.pause_playback()
        self.scale.set(t)
        self.update_time(t)
        self.render_at(t)
        if reset_selection:
            self.selected_index = None
            self._auto_row = None
            try:
                self.tree.selection_remove(self.tree.selection())
            except Exception:
                pass
        if was:
            self.start_playback()

    def update_time(self, t):
        self.current_time = t
        self.time_var.set(f"{format_time(t)} / {format_time(self.duration)}")

    def refresh_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        self.checked = {i for i in self.checked if 0 <= i < len(self.items)}
        for idx, (s, e, t) in enumerate(self.items):
            mark = "☑" if idx in self.checked else "☐"
            self.tree.insert("", "end", iid=str(idx),
                             values=(mark, idx + 1, f"{format_time(s)} --> {format_time(e)}",
                                     t.replace("\n", " ")))

    def _on_tree_press(self, event):
        region = self.tree.identify("region", event.x, event.y)
        if region != "cell":
            self._drag_start_idx = None
            self._drag_last_idx = None
            self._drag_active = False
            return
        col = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            self._drag_start_idx = None
            self._drag_last_idx = None
            self._drag_active = False
            return
        try:
            idx = int(row_id)
        except Exception:
            self._drag_start_idx = None
            return
        if col == "#1":
            if idx in self.checked:
                self.checked.discard(idx)
            else:
                self.checked.add(idx)
            self.tree.set(row_id, "chk", "☑" if idx in self.checked else "☐")
            self._drag_start_idx = None
            self._drag_last_idx = None
            self._drag_active = False
            return "break"
        self._drag_start_idx = idx
        self._drag_last_idx = idx
        self._drag_active = False

    def _on_tree_drag(self, event):
        if self._drag_start_idx is None:
            return
        row_id = self.tree.identify_row(event.y)
        if row_id:
            try:
                cur_idx = int(row_id)
            except Exception:
                return
        else:
            cur_idx = self._drag_last_idx
        if cur_idx is None:
            return
        if cur_idx == self._drag_last_idx and not self._drag_active:
            return
        self._drag_last_idx = cur_idx
        self._drag_active = True
        start = min(self._drag_start_idx, cur_idx)
        end = max(self._drag_start_idx, cur_idx)
        ids = [str(i) for i in range(start, end + 1) if 0 <= i < len(self.items)]
        if ids:
            self.tree.selection_set(ids)
            try:
                self.tree.see(str(cur_idx))
            except Exception:
                pass
        return "break"

    def _on_tree_release(self, event):
        if self._drag_active:
            self._no_seek_idx = self.selected_index
        self._drag_start_idx = None
        self._drag_last_idx = None
        self._drag_active = False

    def _on_select(self, evt):
        sel = self.tree.selection()
        if not sel:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx >= len(self.items):
            return
        self.selected_index = idx
        s, e, t = self.items[idx]
        self.ent_start.delete(0, "end")
        self.ent_start.insert(0, format_time(s))
        self.ent_end.delete(0, "end")
        self.ent_end.insert(0, format_time(e))
        self.ent_text.delete("1.0", "end")
        self.ent_text.insert("1.0", t)
        if self._no_seek_idx == idx:
            self._no_seek_idx = None
            return
        if self._drag_active:
            return
        self.seek(s)

    def apply_edit(self):
        if self.selected_index is None:
            return
        idx = self.selected_index
        s = parse_time_str(self.ent_start.get())
        e = parse_time_str(self.ent_end.get())
        if s is None or e is None:
            messagebox.showerror("Ошибка", "Неверный формат таймкода")
            return
        if e < s:
            messagebox.showwarning("Ошибка", "Конец раньше начала")
            return
        t = self.ent_text.get("1.0", "end").strip()
        self.items[idx] = [s, e, t]
        self.refresh_tree()
        self.tree.selection_set(str(idx))

    def duplicate_selected(self):
        if self.selected_index is None:
            return
        idx = self.selected_index
        s, e, t = self.items[idx]
        self.items.insert(idx + 1, [s, e, t])
        self.refresh_tree()
        self.tree.selection_set(str(idx + 1))
        self.selected_index = idx + 1

    def delete_selected(self):
        idxs = [int(x) for x in self.tree.selection() if int(x) < len(self.items)]
        if not idxs:
            return
        for i in sorted(idxs, reverse=True):
            del self.items[i]
        self.checked.clear()
        self.selected_index = None
        self.refresh_tree()

    def undo(self):
        if not self.undo_stack:
            return
        snap = self.undo_stack.pop()
        self.items = snap["items"]
        self.checked = snap["checked"]
        self.refresh_tree()

    def _selected_indices(self):
        return [int(x) for x in self.tree.selection() if int(x) < len(self.items)]

    def tag_selected(self, tag):
        idxs = self._selected_indices()
        if not idxs:
            return
        btag = make_bracket_tag(tag)
        for i in idxs:
            self.items[i][2] = set_tag(self.items[i][2], btag)
        self.refresh_tree()
        self.tree.selection_set([str(i) for i in idxs])

    def assign_custom_selected(self):
        tag = self.custom_tag_var.get().strip()
        if not tag:
            return
        self.tag_history = remember_tag(self.tag_history, tag)
        try:
            self.tag_combo.configure(values=self.tag_history)
        except Exception:
            pass
        self.tag_selected(tag)

    def assign_custom_all(self):
        tag = self.custom_tag_var.get().strip()
        if not tag or not self.items:
            return
        self.tag_history = remember_tag(self.tag_history, tag)
        try:
            self.tag_combo.configure(values=self.tag_history)
        except Exception:
            pass
        btag = make_bracket_tag(tag)
        for i in range(len(self.items)):
            self.items[i][2] = set_tag(self.items[i][2], btag)
        self.refresh_tree()

    def untag_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        for i in idxs:
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()

    def untag_gender_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        for i in idxs:
            self.items[i][2] = strip_gender_tag(self.items[i][2])
        self.refresh_tree()

    def untag_all(self):
        if not self.items:
            return
        for i in range(len(self.items)):
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()

    def apply_name_library(self):
        name = self.lib_var.get().strip()
        if not name or name == "(без библиотеки)":
            return 0
        try:
            lib = load_library(name)
        except Exception as ex:
            print(f"Не удалось загрузить библиотеку: {ex}", flush=True)
            return 0
        count = apply_library(self.items, lib)
        self.refresh_tree()
        print(f"Библиотека «{name}»: заменено строк — {count}", flush=True)
        return count

    def save_dialog(self, only_checked=False):
        if not self.items:
            return
        if only_checked:
            idxs = sorted(i for i in self.checked if 0 <= i < len(self.items))
            if not idxs:
                messagebox.showwarning("Сохранение", "Отметь строки (✓)")
                return
            to_save = [self.items[i] for i in idxs]
        else:
            to_save = self.items
        base = self.srt_path_var.get() or "subtitles.srt"
        init_dir = os.path.dirname(base) or "."
        base_name = os.path.splitext(os.path.basename(base))[0]
        p = filedialog.asksaveasfilename(
            title="Сохранить субтитры",
            defaultextension=".srt",
            initialdir=init_dir,
            initialfile=base_name + ("_checked.srt" if only_checked else "_final.srt"),
            filetypes=[("SRT", "*.srt"), ("VTT", "*.vtt"), ("Все", "*.*")]
        )
        if p:
            write_subtitles(p, to_save)
            messagebox.showinfo("Сохранение", f"Сохранено:\n{p}")


def run(parent=None):
    if parent is None:
        parent = tk.Tk()
        parent.title("SrtMaker 2.0 — Видео + субтитры")
        parent.geometry("1200x800")
    app = VideoTab(parent)
    return parent