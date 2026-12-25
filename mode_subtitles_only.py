# -*- coding: utf-8 -*-
import os, sys, json, re, queue, threading, traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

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


def make_button(parent, text, command, primary=False, danger=False, **pack_kw):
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


class SubtitlesOnlyApp:
    def __init__(self, root):
        self.root = root
        root.configure(bg=BG)
        if hasattr(root, "title"):
            try:
                root.title("SrtMaker 2.0 — Только субтитры")
                root.geometry("1100x800")
            except Exception:
                pass

        self.items = []
        self.checked = set()
        self.selected_index = None
        self.out_path = None
        self.undo_stack = []
        self.undo_max = 50
        self._drag_start_idx = None
        self._drag_last_idx = None
        self._drag_active = False
        self.tag_history = load_tag_history()

        self._build_ui()
        self._bind_hotkeys()

    def _bind_hotkeys(self):
        r = self.root
        r.bind_all("<Control-z>", lambda e: self.undo())
        r.bind_all("<Control-Z>", lambda e: self.undo())
        r.bind_all("<Control-s>", lambda e: self.save_dialog(False))
        r.bind_all("<Control-S>", lambda e: self.save_dialog(True))
        r.bind_all("<F5>", lambda e: self.reload_current())

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        f.pack(**kw)
        return f

    def _build_ui(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=18, pady=(12, 6))
        tk.Label(top, text="SrtMaker 2.0 — Только субтитры",
                 font=("Segoe UI", 15, "bold"), bg=BG, fg=TEXT).pack(side="left")

        tk.Label(top, text="Субтитры:", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(20, 6))
        self.srt_path_var = tk.StringVar()
        tk.Entry(top, textvariable=self.srt_path_var, state="readonly",
                 bg=PANEL_2, fg=TEXT, relief="flat",
                 font=("Segoe UI", 10), width=55).pack(side="left", ipady=5)
        make_button(top, "Выбрать...", self.choose_srt).pack(side="left", padx=(8, 0))

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=18, pady=6)

        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 12))

        # ----- Панель меток -----
        tag_card = self._card(left, fill="x")
        tk.Label(tag_card, text="Метки", font=("Segoe UI", 10, "bold"),
                 bg=PANEL, fg=TEXT).pack(anchor="w", padx=12, pady=(10, 4))
        tk.Label(tag_card, text="Shift/Ctrl — несколько строк",
                 font=("Segoe UI", 8), bg=PANEL, fg=MUTED).pack(anchor="w", padx=12, pady=(0, 8))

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
                                      values=self.tag_history, width=18, state="normal")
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
        tk.Label(list_card, text="Субтитры", font=("Segoe UI", 10, "bold"),
                 bg=PANEL, fg=TEXT).pack(anchor="w", padx=12, pady=(10, 6))

        tf = tk.Frame(list_card, bg=PANEL)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.tree = ttk.Treeview(tf, columns=("chk", "num", "time", "text"),
                                 show="headings", height=15, selectmode="extended")
        self.tree.heading("chk", text="✓")
        self.tree.heading("num", text="#")
        self.tree.heading("time", text="Время")
        self.tree.heading("text", text="Текст")
        self.tree.column("chk", width=30, anchor="center")
        self.tree.column("num", width=40, anchor="center")
        self.tree.column("time", width=170, anchor="center")
        self.tree.column("text", width=400, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        sc = tk.Scrollbar(tf, command=self.tree.yview)
        sc.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sc.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<ButtonPress-1>", self._on_tree_press)
        self.tree.bind("<B1-Motion>", self._on_tree_drag)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_release)

        add_row_frame = tk.Frame(list_card, bg=PANEL)
        add_row_frame.pack(fill="x", padx=12, pady=(0, 4))
        make_button(add_row_frame, "+", self.add_empty_row).pack(side="left")

        chk_row = tk.Frame(list_card, bg=PANEL)
        chk_row.pack(fill="x", padx=12, pady=(0, 10))
        make_button(chk_row, "Отметить выделенные", self.check_selected).pack(side="left", padx=(0, 5))
        make_button(chk_row, "Снять с выделенных", self.uncheck_selected).pack(side="left", padx=(0, 5))
        make_button(chk_row, "Отметить все", self.check_all).pack(side="left", padx=(0, 5))
        make_button(chk_row, "Снять все отметки", self.uncheck_all).pack(side="left")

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

        bottom = self._card(self.root, fill="x", padx=18, pady=(0, 12))
        row = tk.Frame(bottom, bg=PANEL)
        row.pack(fill="x", padx=12, pady=10)
        make_button(row, "Сохранить всё...", lambda: self.save_dialog(False), primary=True).pack(side="left", padx=(0, 8))
        make_button(row, "Сохранить отмеченные...", lambda: self.save_dialog(True)).pack(side="left", padx=(0, 8))

        tk.Label(row, text="Библиотека имён:", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(6, 4))
        self.lib_var = tk.StringVar(value="")
        self.lib_combo = ttk.Combobox(row, textvariable=self.lib_var, width=20,
                                      values=["(без библиотеки)"] + list_libraries(),
                                      state="readonly")
        self.lib_combo.pack(side="left", padx=(0, 8))
        make_button(row, "Применить имена", self.apply_name_library).pack(side="left", padx=(0, 8))

    # ---------- методы (логика без изменений) ----------
    def choose_srt(self):
        p = filedialog.askopenfilename(
            title="Файл субтитров",
            filetypes=[("Субтитры", "*.srt *.ass *.ssa *.vtt *.sub *.smi"), ("Все", "*.*")]
        )
        if not p:
            return
        self.srt_path_var.set(p)
        self._load(p)

    def _load(self, path):
        try:
            raw = read_subtitles(path)
            self.items = cleanup_items(raw)
            self.checked.clear()
            self.selected_index = None
            self.refresh_tree()
            print(f"Загружено строк: {len(self.items)}", flush=True)
        except Exception as e:
            print("Ошибка чтения:", e, flush=True)
            messagebox.showerror("Ошибка чтения", str(e))

    def reload_current(self):
        p = self.srt_path_var.get().strip()
        if p and os.path.exists(p):
            self._load(p)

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
        self._drag_start_idx = None
        self._drag_last_idx = None
        self._drag_active = False

    def _on_select(self, evt):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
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

    def _selected_indices(self):
        return [int(x) for x in self.tree.selection() if int(x) < len(self.items)]

    def _push_undo(self):
        self.undo_stack.append({"items": [list(it) for it in self.items],
                                "checked": set(self.checked)})
        if len(self.undo_stack) > self.undo_max:
            self.undo_stack.pop(0)

    def undo(self):
        if not self.undo_stack:
            return
        snap = self.undo_stack.pop()
        self.items = snap["items"]
        self.checked = snap["checked"]
        self.refresh_tree()

    def check_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in idxs:
            self.checked.add(i)
            self.tree.set(str(i), "chk", "☑")

    def uncheck_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in idxs:
            self.checked.discard(i)
            self.tree.set(str(i), "chk", "☐")

    def check_all(self):
        self._push_undo()
        for i in range(len(self.items)):
            self.checked.add(i)
            self.tree.set(str(i), "chk", "☑")

    def uncheck_all(self):
        self._push_undo()
        self.checked.clear()
        for i in range(len(self.items)):
            self.tree.set(str(i), "chk", "☐")

    def tag_selected(self, tag):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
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
        self._push_undo()
        btag = make_bracket_tag(tag)
        for i in range(len(self.items)):
            self.items[i][2] = set_tag(self.items[i][2], btag)
        self.refresh_tree()

    def untag_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in idxs:
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()

    def untag_gender_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in idxs:
            self.items[i][2] = strip_gender_tag(self.items[i][2])
        self.refresh_tree()

    def untag_all(self):
        if not self.items:
            return
        self._push_undo()
        for i in range(len(self.items)):
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()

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
        self._push_undo()
        self.items[idx] = [s, e, t]
        self.refresh_tree()
        self.tree.selection_set(str(idx))

    def add_empty_row(self):
        self._push_undo()
        self.items.append([0.0, 0.0, ""])
        idx = len(self.items) - 1
        self.refresh_tree()
        self.tree.selection_set(str(idx))
        self.tree.see(str(idx))
        self.selected_index = idx
        self.ent_start.delete(0, "end")
        self.ent_start.insert(0, format_time(0.0))
        self.ent_end.delete(0, "end")
        self.ent_end.insert(0, format_time(0.0))
        self.ent_text.delete("1.0", "end")

    def duplicate_selected(self):
        if self.selected_index is None:
            return
        idx = self.selected_index
        self._push_undo()
        s, e, t = self.items[idx]
        self.items.insert(idx + 1, [s, e, t])
        self.refresh_tree()
        self.tree.selection_set(str(idx + 1))
        self.selected_index = idx + 1

    def delete_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in sorted(idxs, reverse=True):
            del self.items[i]
        self.checked.clear()
        self.selected_index = None
        self.refresh_tree()

    def save_dialog(self, only_checked=False):
        if not self.items:
            return
        if only_checked:
            idxs = sorted(i for i in self.checked if 0 <= i < len(self.items))
            if not idxs:
                messagebox.showwarning("Сохранение", "Отметь строки (✓)")
                return
            to_save = [self.items[i] for i in idxs]
            suffix = "_checked.srt"
        else:
            to_save = self.items
            suffix = "_final.srt"

        base = self.srt_path_var.get() or "subtitles.srt"
        init_dir = os.path.dirname(base) or "."
        base_name = os.path.splitext(os.path.basename(base))[0]
        init_name = base_name + suffix

        p = filedialog.asksaveasfilename(
            title="Сохранить субтитры",
            defaultextension=".srt",
            initialdir=init_dir,
            initialfile=init_name,
            filetypes=[("SRT", "*.srt"), ("VTT", "*.vtt"), ("Все", "*.*")]
        )
        if p:
            write_subtitles(p, to_save)
            messagebox.showinfo("Сохранение", f"Сохранено:\n{p}")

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


def run():
    root = tk.Tk()
    app = SubtitlesOnlyApp(root)
    root.mainloop()


if __name__ == "__main__":
    run()