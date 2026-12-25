# -*- coding: utf-8 -*-
import os, re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core_subtitles import read_subtitles, format_time

BG = "#0d1117"
PANEL = "#161b22"
PANEL_2 = "#1f2630"
BORDER = "#30363d"
ACCENT = "#58a6ff"
ACCENT_2 = "#1f6feb"
GREEN = "#2ea043"
TEXT = "#e6edf3"
MUTED = "#8b949e"
HOVER = "#21262d"

TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(.*)$", re.S)


def split_tag(text):
    m = TAG_RE.match(text.strip())
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", text.strip()


def write_srt(path, items):
    out = []
    for i, (s, e, t) in enumerate(items, 1):
        out += [str(i), f"{format_time(s)} --> {format_time(e)}", t.strip(), ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))


def make_button(parent, text, command, primary=False):
    bg = GREEN if primary else PANEL_2
    fg = "#ffffff" if primary else TEXT
    b = tk.Button(parent, text=text, command=command,
                  bg=bg, fg=fg,
                  activebackground=HOVER, activeforeground=TEXT,
                  relief="flat", bd=0, cursor="hand2",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=5)
    b.bind("<Enter>", lambda e: b.config(bg=HOVER if not primary else bg))
    b.bind("<Leave>", lambda e: b.config(bg=bg))
    return b


class ActorsTab:
    def __init__(self, parent):
        self.parent = parent
        self.parent.configure(bg=BG)
        self.items = []
        self.hidden = set()
        self._build_ui()

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        f.pack(**kw)
        return f

    def _build_ui(self):
        card = self._card(self.parent, fill="both", expand=True, padx=18, pady=12)

        tk.Label(card, text="Актёры — сборка файлов по ролям",
                 font=("Segoe UI", 14, "bold"), bg=PANEL, fg=TEXT).pack(anchor="w", padx=14, pady=(12, 6))

        tk.Label(card, text="Файл размеченных субтитров:",
                 font=("Segoe UI", 9), bg=PANEL, fg=MUTED).pack(anchor="w", padx=14)
        row1 = tk.Frame(card, bg=PANEL)
        row1.pack(fill="x", padx=14, pady=(2, 10))
        self.path_var = tk.StringVar()
        tk.Entry(row1, textvariable=self.path_var, state="readonly",
                 bg=PANEL_2, fg=TEXT, relief="flat", font=("Segoe UI", 10)).pack(
            side="left", fill="x", expand=True, ipady=5)
        make_button(row1, "Выбрать...", self.choose_file).pack(side="left", padx=(8, 0))

        tk.Label(card, text="Персонажи актёра (через запятую):",
                 font=("Segoe UI", 9), bg=PANEL, fg=MUTED).pack(anchor="w", padx=14)
        self.chars_var = tk.StringVar()
        tk.Entry(card, textvariable=self.chars_var, bg=PANEL_2, fg=TEXT,
                 relief="flat", font=("Segoe UI", 10)).pack(fill="x", padx=14, ipady=5, pady=(2, 10))

        tk.Label(card, text="Имя файла (обязательно, без .srt):",
                 font=("Segoe UI", 9), bg=PANEL, fg=MUTED).pack(anchor="w", padx=14)
        self.name_var = tk.StringVar()
        tk.Entry(card, textvariable=self.name_var, bg=PANEL_2, fg=TEXT,
                 relief="flat", font=("Segoe UI", 10)).pack(fill="x", padx=14, ipady=5, pady=(2, 10))

        row2 = tk.Frame(card, bg=PANEL)
        row2.pack(fill="x", padx=14, pady=(0, 10))
        make_button(row2, "Собрать файл актёра", self.build_actor_file, primary=True).pack(side="left", padx=(0, 8))
        make_button(row2, "Показать все строки", self.show_all).pack(side="left")

        tf = tk.Frame(card, bg=PANEL)
        tf.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.tree = ttk.Treeview(tf, columns=("num", "time", "text"),
                                 show="headings", height=12)
        self.tree.heading("num", text="#")
        self.tree.heading("time", text="Время")
        self.tree.heading("text", text="Текст")
        self.tree.column("num", width=40, anchor="center")
        self.tree.column("time", width=170, anchor="center")
        self.tree.column("text", width=420, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        sc = tk.Scrollbar(tf, command=self.tree.yview)
        sc.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sc.set)

    def choose_file(self):
        p = filedialog.askopenfilename(
            title="Файл размеченных субтитров",
            filetypes=[("Субтитры", "*.srt *.ass *.ssa *.vtt *.sub *.smi"), ("Все", "*.*")]
        )
        if not p:
            return
        self.path_var.set(p)
        try:
            self.items = read_subtitles(p)
            self.hidden.clear()
            self.refresh()
            print(f"Актёры: загружено {len(self.items)} строк", flush=True)
        except Exception as e:
            print(f"Актёры: ошибка чтения — {e}", flush=True)
            messagebox.showerror("Ошибка", str(e))

    def refresh(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for idx, (s, e, t) in enumerate(self.items):
            if idx in self.hidden:
                continue
            self.tree.insert("", "end", iid=str(idx),
                             values=(idx + 1, f"{format_time(s)} --> {format_time(e)}",
                                     t.replace("\n", " ")))

    def parse_actor_chars(self):
        raw = self.chars_var.get()
        return [p.strip() for p in raw.split(",") if p.strip()]

    def build_actor_file(self):
        if not self.items:
            messagebox.showwarning("Актёры", "Сначала выбери файл размеченных субтитров.")
            return
        chars = self.parse_actor_chars()
        if not chars:
            messagebox.showwarning("Актёры", "Впиши хотя бы одного персонажа (через запятую).")
            return
        fname = self.name_var.get().strip()
        if not fname:
            messagebox.showwarning("Актёры", "Введи имя файла (обязательно).")
            return
        if not fname.lower().endswith(".srt"):
            fname += ".srt"

        src = self.path_var.get().strip()
        base_dir = os.path.dirname(src) if src else "."
        out_dir = os.path.join(base_dir, "actors")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, fname)

        chars_low = [c.lower() for c in chars]
        selected = []
        hidden_now = []
        for idx, (s, e, t) in enumerate(self.items):
            tag, body = split_tag(t)
            if not tag:
                continue
            tag_low = tag.lower()
            if any(c == tag_low for c in chars_low):
                selected.append([s, e, t])
                hidden_now.append(idx)

        if not selected:
            messagebox.showinfo("Актёры", "Не найдено строк с указанными персонажами.")
            return

        write_srt(out_path, selected)
        for idx in hidden_now:
            self.hidden.add(idx)
        self.refresh()
        print(f"Актёры: собрано {len(selected)} строк → {out_path}", flush=True)
        messagebox.showinfo("Актёры", f"Собрано {len(selected)} строк:\n{out_path}")

    def show_all(self):
        self.hidden.clear()
        self.refresh()
        print("Актёры: показаны все строки.", flush=True)


def run(parent=None):
    if parent is None:
        parent = tk.Tk()
        parent.title("SrtMaker 2.0 — Актёры")
        parent.geometry("1100x800")
    app = ActorsTab(parent)
    return parent