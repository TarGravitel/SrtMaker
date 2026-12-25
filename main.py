# -*- coding: utf-8 -*-
import tkinter as tk

# ===== ПАЛИТРА (современная тёмная) =====
BG      = "#0d1117"
PANEL   = "#161b22"
PANEL_2 = "#1f2630"
BORDER  = "#30363d"
ACCENT  = "#58a6ff"
ACCENT_2 = "#1f6feb"
TEXT    = "#e6edf3"
MUTED   = "#8b949e"
HOVER   = "#21262d"


class Launcher:
    def __init__(self, root):
        self.root = root
        root.title("SrtMaker 2.0")
        root.geometry("1440x900")
        root.minsize(1100, 700)
        root.configure(bg=BG)

        self.tabs = []
        self.current_idx = -1

        self._build_ui()

        self.new_tab("Субтитры", "Субтитры")
        self.new_tab("Видео + субтитры", "Видео+Субтитры")
        self.new_tab("Актёры", "Актёры")

    # ---------------- UI ----------------
    def _build_ui(self):
        # Боковая панель
        self.sidebar = tk.Frame(self.root, bg=PANEL, width=250,
                                highlightbackground=BORDER, highlightthickness=1)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        # Шапка боковой панели
        head = tk.Frame(self.sidebar, bg=PANEL)
        head.pack(fill="x", padx=16, pady=(18, 8))

        tk.Label(head, text="SrtMaker",
                 font=("Segoe UI", 16, "bold"), bg=PANEL, fg=TEXT).pack(anchor="w")
        tk.Label(head, text="версия 2.0",
                 font=("Segoe UI", 9), bg=PANEL, fg=MUTED).pack(anchor="w")

        # Разделитель
        tk.Frame(self.sidebar, bg=BORDER, height=1).pack(fill="x", padx=16, pady=(6, 10))

        # Список вкладок
        self.tab_list = tk.Frame(self.sidebar, bg=PANEL)
        self.tab_list.pack(fill="both", expand=True, padx=8, pady=4)

        # Кнопка «+ Новая вкладка»
        btn_wrap = tk.Frame(self.sidebar, bg=PANEL)
        btn_wrap.pack(fill="x", padx=12, pady=(8, 14))

        self.btn_add = tk.Button(
            btn_wrap, text="＋  Новая вкладка",
            command=self.add_tab_dialog,
            bg=PANEL_2, fg=TEXT,
            activebackground=HOVER, activeforeground=TEXT,
            relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2", padx=10, pady=8
        )
        self.btn_add.pack(fill="x")
        self.btn_add.bind("<Enter>", lambda e: self.btn_add.config(bg=HOVER))
        self.btn_add.bind("<Leave>", lambda e: self.btn_add.config(bg=PANEL_2))

        # Правая часть — контент
        right = tk.Frame(self.root, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        # Верхняя строка с названием активной вкладки
        self.header = tk.Frame(right, bg=BG)
        self.header.pack(fill="x", padx=20, pady=(14, 6))
        self.header_title = tk.Label(self.header, text="", font=("Segoe UI", 15, "bold"),
                                     bg=BG, fg=TEXT)
        self.header_title.pack(side="left")

        # Тонкая линия под заголовком
        tk.Frame(right, bg=BORDER, height=1).pack(fill="x", padx=20)

        # Контейнер для содержимого вкладок
        self.content = tk.Frame(right, bg=BG)
        self.content.pack(fill="both", expand=True, padx=8, pady=8)

    # ---------------- Вкладки ----------------
    def _tab_button(self, parent, text, idx):
        """Создаёт стилизованную кнопку вкладки."""
        wrap = tk.Frame(parent, bg=PANEL)
        wrap.pack(fill="x", pady=2)

        # Цветная полоска слева (индикатор активной вкладки)
        stripe = tk.Frame(wrap, bg=PANEL, width=3)
        stripe.pack(side="left", fill="y")

        btn = tk.Button(
            wrap, text=text, anchor="w",
            command=lambda i=idx: self.switch_to(i),
            bg=PANEL, fg=TEXT,
            activebackground=PANEL_2, activeforeground=TEXT,
            relief="flat", bd=0,
            font=("Segoe UI", 10),
            padx=10, pady=8, cursor="hand2"
        )
        btn.pack(side="left", fill="x", expand=True)

        btn.bind("<Enter>", lambda e: btn.config(bg=HOVER) if self.current_idx != idx else None)
        btn.bind("<Leave>", lambda e: btn.config(bg=ACCENT_2) if self.current_idx == idx else btn.config(bg=PANEL))

        return wrap, stripe, btn

    def add_tab_dialog(self):
        menu = tk.Menu(self.root, tearoff=0,
                       bg=PANEL_2, fg=TEXT,
                       activebackground=ACCENT_2, activeforeground=TEXT,
                       bd=0)
        menu.add_command(label="  Субтитры", command=lambda: self.new_tab("Субтитры"))
        menu.add_command(label="  Видео + субтитры", command=lambda: self.new_tab("Видео + субтитры"))
        menu.add_command(label="  Актёры", command=lambda: self.new_tab("Актёры"))
        try:
            menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            menu.grab_release()

    def new_tab(self, kind, custom_name=None):
        idx = len(self.tabs)
        frame = tk.Frame(self.content, bg=BG)

        if kind == "Субтитры":
            from mode_subtitles_only import SubtitlesOnlyApp
            app = SubtitlesOnlyApp(frame)
        elif kind == "Видео + субтитры":
            from mode_video import run as video_run
            app = None
            video_run(frame)
        elif kind == "Актёры":
            from mode_actors import run as actors_run
            app = None
            actors_run(frame)
        else:
            tk.Label(frame, text="Неизвестный режим",
                     bg=BG, fg=TEXT, font=("Segoe UI", 12)).pack(expand=True)
            app = None

        if custom_name:
            name = custom_name
        else:
            same = sum(1 for t in self.tabs if t["kind"] == kind)
            name = f"{kind} #{same + 1}"

        wrap, stripe, btn = self._tab_button(self.tab_list, name, idx)

        tab = {
            "frame": frame,
            "app": app,
            "kind": kind,
            "name": name,
            "btn": btn,
            "stripe": stripe,
            "wrap": wrap,
        }
        self.tabs.append(tab)

        self.switch_to(idx)

    def switch_to(self, idx):
        if idx < 0 or idx >= len(self.tabs):
            return
        for i, t in enumerate(self.tabs):
            active = (i == idx)
            t["frame"].pack(fill="both", expand=True) if active else t["frame"].pack_forget()
            t["btn"].config(
                bg=ACCENT_2 if active else PANEL,
                fg=TEXT,
                font=("Segoe UI", 10, "bold") if active else ("Segoe UI", 10)
            )
            t["stripe"].config(bg=ACCENT if active else PANEL)
        self.current_idx = idx
        self.header_title.config(text=self.tabs[idx]["name"])


def main():
    root = tk.Tk()
    app = Launcher(root)
    root.mainloop()


if __name__ == "__main__":
    main()