"""Tkinter-Oberfläche für Gideon's Stammbaum (Windows-Desktop-App)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from . import __app_name__, __version__
from . import i18n
from .crypto import decrypt_bytes, encrypt_bytes, is_encrypted_file
from .gedcom import export_gedcom, import_gedcom
from .layout import BOX_W, BOX_H, Layout, layout_for_view
from .model import EVENT_KINDS, FamilyTree, Event, Person
from .pdfexport import export_svg, export_view
from .stats import compute_statistics, timeline
from .themes import DEFAULT_THEME, MM_TO_PT, PAGE_SIZES, THEMES, get_theme

try:
    from PIL import Image as _PILImage, ImageTk as _PILImageTk
    HAS_PILLOW = True
except ImportError:  # pragma: no cover
    _PILImage = None
    _PILImageTk = None
    HAS_PILLOW = False

PHOTO_EXTS_TK = (".png", ".gif", ".ppm", ".pgm")
PHOTO_EXTS_ALL = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ppm", ".pgm")

VIEW_KEYS = ("all", "descendants", "ancestors", "branch")
GENDER_KEYS = ("m", "f", "d")


def _enable_windows_dpi() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def _resource_path(rel_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel_path


def _open_with_os(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _load_tk_image(path: str, max_w: int, max_h: int):
    """Lädt ein Bild skaliert als Tk-PhotoImage (mit Pillow für alle Formate)."""
    if not path or not os.path.isfile(path):
        return None
    if HAS_PILLOW:
        try:
            with _PILImage.open(path) as img:
                img = img.convert("RGBA")
                img.thumbnail((max_w, max_h), _PILImage.Resampling.LANCZOS)
                return _PILImageTk.PhotoImage(img)
        except Exception:
            return None
    if path.lower().endswith(PHOTO_EXTS_TK):
        try:
            img = tk.PhotoImage(file=path)
            fx = max(1, img.width() // max(max_w, 1))
            fy = max(1, img.height() // max(max_h, 1))
            f = max(fx, fy)
            if f > 1:
                img = img.subsample(f, f)
            return img
        except tk.TclError:
            return None
    return None


class StammbaumApp(tk.Tk):
    def __init__(self, initial_file: str | None = None) -> None:
        _enable_windows_dpi()
        super().__init__()
        i18n.set_language("de")
        self.geometry("1340x820")
        self.minsize(960, 620)
        self._apply_icon()
        self._configure_styles()

        self.tree = FamilyTree()
        self.current_file: str | None = None
        self.selected_id: str | None = None
        self._dirty = False
        self._undo_stack: list[tuple[dict, str | None]] = []
        self._redo_stack: list[tuple[dict, str | None]] = []

        self.view_mode_key = "all"
        self.view_mode_var = tk.StringVar(value=i18n.tr("view_all"))
        self.theme_name = tk.StringVar(value=DEFAULT_THEME)
        self.bg_color = tk.StringVar(value=get_theme(DEFAULT_THEME)["bg"])
        self.bg_image: str | None = None
        self._bg_photo = None

        self.scale = 1.0
        self._pan_start = [0, 0]
        self._drag_moved = False
        self._layout: Layout | None = None
        self._origin: tuple[float, float] = (0.0, 0.0)
        self._photo_refs: list = []
        self._editor_photo_ref = None
        self._vars: dict[str, tk.StringVar] = {}
        self._notes_text: tk.Text | None = None
        self._fam_vars: list[tuple[str, dict[str, tk.StringVar]]] = []
        self._events_listbox: tk.Listbox | None = None
        self._docs_listbox: tk.Listbox | None = None
        self._given_entry: ttk.Entry | None = None
        self._active_tab = 0

        self._build_menu()
        self._build_ui()
        self._bind_canvas()
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)

        if initial_file and os.path.isfile(initial_file):
            self._load_from_path(initial_file)
        else:
            self.new_tree(confirm=False)

    def _apply_icon(self) -> None:
        ico = _resource_path("assets/icon.ico")
        png = _resource_path("assets/icon.png")
        try:
            if sys.platform == "win32" and ico.exists():
                self.iconbitmap(default=str(ico))
            elif png.exists():
                icon_img = tk.PhotoImage(file=str(png))
                self._icon_ref = icon_img
                self.iconphoto(True, icon_img)
        except Exception:
            pass

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        for preferred in ("vista", "xpnative", "clam", "default"):
            if preferred in style.theme_names():
                style.theme_use(preferred)
                break
        style.configure("Accent.TButton", font=("TkDefaultFont", 9, "bold"))
        style.configure("Section.TLabel", font=("TkDefaultFont", 9, "bold"))

    def _update_title(self) -> None:
        name = os.path.basename(self.current_file) if self.current_file else i18n.tr("new")
        mark = " *" if self._dirty else ""
        self.title(f"{i18n.tr('app_title')} {__version__} – {name}{mark}")

    # ---------------------------------------------------------- Undo / Redo
    def _push_undo(self) -> None:
        self._undo_stack.append((self.tree.to_dict(), self.selected_id))
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._dirty = True
        self._update_title()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append((self.tree.to_dict(), self.selected_id))
        snap, sel = self._undo_stack.pop()
        self.tree = FamilyTree.from_dict(snap)
        self.selected_id = sel if sel in self.tree.persons else (self.tree.root_ids[0] if self.tree.root_ids else None)
        self._dirty = True
        self._update_title()
        self._build_editor()
        self.redraw(apply_first=False)

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append((self.tree.to_dict(), self.selected_id))
        snap, sel = self._redo_stack.pop()
        self.tree = FamilyTree.from_dict(snap)
        self.selected_id = sel if sel in self.tree.persons else (self.tree.root_ids[0] if self.tree.root_ids else None)
        self._dirty = True
        self._update_title()
        self._build_editor()
        self.redraw(apply_first=False)

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        ans = messagebox.askyesnocancel(i18n.tr("unsaved_title"), i18n.tr("unsaved_msg"))
        if ans is None:
            return False
        if ans is True:
            self.save_file()
            return not self._dirty
        return True

    def quit_app(self) -> None:
        if self._confirm_discard():
            self.destroy()

    # ---------------------------------------------------------- UI
    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label=i18n.tr("new"), accelerator="Ctrl+N", command=self.new_tree)
        m_file.add_command(label=i18n.tr("open"), accelerator="Ctrl+O", command=self.open_file)
        m_file.add_command(label=i18n.tr("open_example"), command=self.load_example_tree)
        m_file.add_separator()
        m_file.add_command(label=i18n.tr("save"), accelerator="Ctrl+S", command=self.save_file)
        m_file.add_command(label=i18n.tr("save_as"), accelerator="Ctrl+Shift+S", command=self.save_file_as)
        m_file.add_command(label=i18n.tr("save_encrypted"), command=self.save_encrypted)
        m_file.add_separator()
        m_file.add_command(label=i18n.tr("print_export"), accelerator="Ctrl+P", command=self.export_dialog)
        m_file.add_command(label=i18n.tr("export_svg"), command=self.quick_export_svg)
        m_file.add_separator()
        m_file.add_command(label=i18n.tr("import_gedcom"), command=self.import_gedcom_file)
        m_file.add_command(label=i18n.tr("export_gedcom"), command=self.export_gedcom_file)
        m_file.add_separator()
        m_file.add_command(label=i18n.tr("quit"), command=self.quit_app)
        menubar.add_cascade(label=i18n.tr("file"), menu=m_file)

        m_edit = tk.Menu(menubar, tearoff=0)
        m_edit.add_command(label=i18n.tr("undo"), accelerator="Ctrl+Z", command=self.undo)
        m_edit.add_command(label=i18n.tr("redo"), accelerator="Ctrl+Y", command=self.redo)
        m_edit.add_separator()
        m_edit.add_command(label=i18n.tr("add_person"), command=self.add_person)
        m_edit.add_command(label=i18n.tr("add_partner"), command=self.add_partner)
        m_edit.add_command(label=i18n.tr("add_child"), command=self.add_child)
        m_edit.add_command(label=i18n.tr("add_parent"), command=self.add_parent)
        m_edit.add_separator()
        m_edit.add_command(label=i18n.tr("delete"), accelerator="Entf", command=self.delete_selected)
        menubar.add_cascade(label=i18n.tr("edit"), menu=m_edit)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label=i18n.tr("search"), accelerator="Ctrl+F", command=self.open_search)
        m_view.add_command(label=i18n.tr("timeline"), command=self.open_timeline)
        m_view.add_command(label=i18n.tr("statistics"), command=self.open_statistics)
        m_view.add_separator()
        m_view.add_command(label=i18n.tr("zoom_in"), accelerator="Ctrl++", command=lambda: self.zoom_step(1.15))
        m_view.add_command(label=i18n.tr("zoom_out"), accelerator="Ctrl+-", command=lambda: self.zoom_step(1 / 1.15))
        m_view.add_command(label=i18n.tr("zoom_reset"), accelerator="Ctrl+0", command=self.zoom_reset)
        m_view.add_command(label=i18n.tr("zoom_fit"), command=self.zoom_fit)
        menubar.add_cascade(label=i18n.tr("view"), menu=m_view)

        m_lang = tk.Menu(menubar, tearoff=0)
        m_lang.add_command(label="Deutsch", command=lambda: self.set_language("de"))
        m_lang.add_command(label="English", command=lambda: self.set_language("en"))
        menubar.add_cascade(label=i18n.tr("language"), menu=m_lang)

        self.config(menu=menubar)
        self._menubar = menubar

    def set_language(self, lang: str) -> None:
        self.apply_editor_safely()
        i18n.set_language(lang)
        self.view_mode_var.set(self._view_label(self.view_mode_key))
        self._build_menu()
        self._build_ui()
        self._bind_canvas()
        self._update_title()
        self.redraw(apply_first=False)

    def _view_label(self, key: str) -> str:
        return i18n.tr(f"view_{key}")

    def _view_key_from_label(self, label: str) -> str:
        for k in VIEW_KEYS:
            if self._view_label(k) == label or k == label:
                return k
        return "all"

    def _gender_label(self, key: str) -> str:
        return i18n.tr(f"gender_{key}")

    def _gender_key_from_label(self, label: str) -> str:
        for k in GENDER_KEYS:
            if self._gender_label(k) == label or k == label:
                return k
        return "d"

    def _build_ui(self) -> None:
        for w in self.winfo_children():
            if not isinstance(w, tk.Menu):
                w.destroy()

        # Zweizeilige, übersichtliche Werkzeugleiste (passt auch bei 960 px Breite)
        tb_wrap = ttk.Frame(self)
        tb_wrap.pack(side=tk.TOP, fill=tk.X)

        tb1 = ttk.Frame(tb_wrap)
        tb1.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(4, 2))
        tb2 = ttk.Frame(tb_wrap)
        tb2.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 4))

        def btn(parent, key: str, cmd, style: str = "TButton") -> ttk.Button:
            b = ttk.Button(parent, text=i18n.tr(key), command=cmd, style=style)
            b.pack(side=tk.LEFT, padx=2)
            return b

        # Zeile 1: Datei + Personen + Drucken
        btn(tb1, "new", self.new_tree)
        btn(tb1, "open", self.open_file)
        btn(tb1, "save", self.save_file)
        ttk.Separator(tb1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        btn(tb1, "add_person", self.add_person)
        btn(tb1, "add_partner", self.add_partner)
        btn(tb1, "add_child", self.add_child)
        btn(tb1, "add_parent", self.add_parent)
        btn(tb1, "delete", self.delete_selected)
        ttk.Separator(tb1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        btn(tb1, "search", self.open_search)
        btn(tb1, "print_export", self.export_dialog, style="Accent.TButton")

        # Zeile 2: Design + Hintergrund + Ansicht + Zoom
        ttk.Label(tb2, text=i18n.tr("design")).pack(side=tk.LEFT, padx=(2, 2))
        theme_box = ttk.Combobox(
            tb2, textvariable=self.theme_name, values=list(THEMES), state="readonly", width=11
        )
        theme_box.pack(side=tk.LEFT, padx=2)
        theme_box.bind("<<ComboboxSelected>>", lambda _e: self.apply_design())
        btn(tb2, "bg_color", self.choose_bg_color)
        btn(tb2, "bg_image", self.choose_bg_image)
        btn(tb2, "bg_reset", self.reset_bg)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Label(tb2, text=i18n.tr("view_label")).pack(side=tk.LEFT, padx=(2, 2))
        view_labels = [self._view_label(k) for k in VIEW_KEYS]
        self.view_mode_var.set(self._view_label(self.view_mode_key))
        view_box = ttk.Combobox(
            tb2, textvariable=self.view_mode_var, state="readonly", width=23, values=view_labels
        )
        view_box.pack(side=tk.LEFT, padx=2)
        view_box.bind("<<ComboboxSelected>>", self._on_view_mode_changed)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Button(tb2, text="−", width=3, command=lambda: self.zoom_step(1 / 1.15)).pack(side=tk.LEFT, padx=1)
        ttk.Button(tb2, text="+", width=3, command=lambda: self.zoom_step(1.15)).pack(side=tk.LEFT, padx=1)
        ttk.Button(tb2, text="100%", width=5, command=self.zoom_reset).pack(side=tk.LEFT, padx=1)
        ttk.Button(tb2, text=i18n.tr("zoom_fit"), command=self.zoom_fit).pack(side=tk.LEFT, padx=2)

        ttk.Separator(self, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

        # Hauptbereich: Canvas + Scrollbars links, Editor rechts
        main = ttk.Frame(self)
        main.pack(fill=tk.BOTH, expand=True)

        canvas_wrap = ttk.Frame(main)
        canvas_wrap.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        canvas_wrap.rowconfigure(0, weight=1)
        canvas_wrap.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(canvas_wrap, bg=self.bg_color.get(), highlightthickness=0)
        xbar = ttk.Scrollbar(canvas_wrap, orient=tk.HORIZONTAL, command=self.canvas.xview)
        ybar = ttk.Scrollbar(canvas_wrap, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")

        ttk.Separator(main, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y)

        self.editor = ttk.Frame(main, width=365)
        self.editor.pack(side=tk.RIGHT, fill=tk.Y)
        self.editor.pack_propagate(False)
        self._build_editor()

        # Statusleiste
        status_bar = ttk.Frame(self)
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(status_bar, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)
        self.status = ttk.Label(status_bar, text=i18n.tr("ready"), anchor=tk.W, padding=(8, 3))
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.zoom_label = ttk.Label(status_bar, text="100 %", padding=(8, 3))
        self.zoom_label.pack(side=tk.RIGHT)

    def _on_view_mode_changed(self, _event=None) -> None:
        self.view_mode_key = self._view_key_from_label(self.view_mode_var.get())
        self.redraw()

    def _build_editor(self) -> None:
        if hasattr(self, "_notebook") and self._notebook.winfo_exists():
            try:
                self._active_tab = self._notebook.index(self._notebook.select())
            except Exception:
                self._active_tab = 0

        for w in self.editor.winfo_children():
            w.destroy()
        self._vars = {}
        self._notes_text = None
        self._fam_vars = []
        self._events_listbox = None
        self._docs_listbox = None
        self._given_entry = None

        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        header = ttk.Frame(self.editor, padding=(10, 8, 10, 4))
        header.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(header, text=i18n.tr("edit_person"), font=("TkDefaultFont", 11, "bold")).pack(anchor=tk.W)
        if p is not None:
            ttk.Label(header, text=p.full_name(), foreground="#555555").pack(anchor=tk.W)

        if p is None:
            ttk.Label(self.editor, text=i18n.tr("click_hint"), wraplength=320, padding=12).pack(pady=10)
            return

        # Feste untere Aktionsleiste (immer sichtbar!)
        footer = ttk.Frame(self.editor, padding=(10, 8))
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(footer, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, pady=(0, 8))
        ttk.Button(
            footer,
            text=i18n.tr("apply_changes"),
            command=self.apply_editor_and_commit,
            style="Accent.TButton",
        ).pack(fill=tk.X)

        # Tabs: Person | Familie & Ereignisse | Foto & Dokumente
        nb = ttk.Notebook(self.editor)
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=4)
        self._notebook = nb

        tab_person = self._make_scrollable_tab(nb, i18n.tr("tab_person"))
        tab_family = self._make_scrollable_tab(nb, i18n.tr("tab_family"))
        tab_media = self._make_scrollable_tab(nb, i18n.tr("tab_media"))

        # --- Tab 1: Person ---
        def add_field(parent, label_key: str, key: str, value: str, row_idx: int) -> ttk.Entry:
            ttk.Label(parent, text=i18n.tr(label_key)).grid(row=row_idx, column=0, sticky="w", padx=6, pady=(4, 0))
            var = tk.StringVar(value=value)
            ent = ttk.Entry(parent, textvariable=var)
            ent.grid(row=row_idx + 1, column=0, sticky="ew", padx=6, pady=(1, 2))
            ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())
            self._vars[key] = var
            return ent

        tab_person.columnconfigure(0, weight=1)
        self._given_entry = add_field(tab_person, "given_names", "given_names", p.given_names, 0)
        add_field(tab_person, "birth_name", "birth_name", p.birth_name, 2)
        add_field(tab_person, "surname", "surname", p.surname, 4)

        # Titel + Spitzname nebeneinander
        pair1 = ttk.Frame(tab_person)
        pair1.grid(row=6, column=0, sticky="ew", padx=6, pady=(4, 2))
        pair1.columnconfigure(0, weight=1)
        pair1.columnconfigure(1, weight=2)
        ttk.Label(pair1, text=i18n.tr("title")).grid(row=0, column=0, sticky="w")
        ttk.Label(pair1, text=i18n.tr("nickname")).grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["title"] = tk.StringVar(value=p.title)
        self._vars["nickname"] = tk.StringVar(value=p.nickname)
        ttk.Entry(pair1, textvariable=self._vars["title"]).grid(row=1, column=0, sticky="ew")
        ttk.Entry(pair1, textvariable=self._vars["nickname"]).grid(row=1, column=1, sticky="ew", padx=(6, 0))

        # Geschlecht (lokalisiert)
        ttk.Label(tab_person, text=i18n.tr("gender")).grid(row=7, column=0, sticky="w", padx=6, pady=(4, 0))
        self._vars["gender"] = tk.StringVar(value=self._gender_label(p.gender))
        ttk.Combobox(
            tab_person,
            textvariable=self._vars["gender"],
            state="readonly",
            values=[self._gender_label(k) for k in GENDER_KEYS],
        ).grid(row=8, column=0, sticky="ew", padx=6, pady=(1, 2))

        # Geburt: Datum + Ort
        pair_b = ttk.Frame(tab_person)
        pair_b.grid(row=9, column=0, sticky="ew", padx=6, pady=(4, 2))
        pair_b.columnconfigure(0, weight=1)
        pair_b.columnconfigure(1, weight=1)
        ttk.Label(pair_b, text=i18n.tr("birth_date")).grid(row=0, column=0, sticky="w")
        ttk.Label(pair_b, text=i18n.tr("birth_place")).grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["birth_date"] = tk.StringVar(value=p.birth_date)
        self._vars["birth_place"] = tk.StringVar(value=p.birth_place)
        ttk.Entry(pair_b, textvariable=self._vars["birth_date"]).grid(row=1, column=0, sticky="ew")
        ttk.Entry(pair_b, textvariable=self._vars["birth_place"]).grid(row=1, column=1, sticky="ew", padx=(6, 0))

        # Tod: Datum + Ort
        pair_d = ttk.Frame(tab_person)
        pair_d.grid(row=10, column=0, sticky="ew", padx=6, pady=(4, 2))
        pair_d.columnconfigure(0, weight=1)
        pair_d.columnconfigure(1, weight=1)
        ttk.Label(pair_d, text=i18n.tr("death_date")).grid(row=0, column=0, sticky="w")
        ttk.Label(pair_d, text=i18n.tr("death_place")).grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["death_date"] = tk.StringVar(value=p.death_date)
        self._vars["death_place"] = tk.StringVar(value=p.death_place)
        ttk.Entry(pair_d, textvariable=self._vars["death_date"]).grid(row=1, column=0, sticky="ew")
        ttk.Entry(pair_d, textvariable=self._vars["death_place"]).grid(row=1, column=1, sticky="ew", padx=(6, 0))

        # Notizen (korrektes tk.Text ohne textvariable!)
        ttk.Label(tab_person, text=i18n.tr("notes")).grid(row=11, column=0, sticky="w", padx=6, pady=(6, 0))
        notes_frame = ttk.Frame(tab_person)
        notes_frame.grid(row=12, column=0, sticky="ew", padx=6, pady=(2, 8))
        notes_frame.columnconfigure(0, weight=1)
        self._notes_text = tk.Text(notes_frame, height=5, wrap=tk.WORD, font=("TkDefaultFont", 9))
        self._notes_text.insert("1.0", p.notes)
        notes_sb = ttk.Scrollbar(notes_frame, orient=tk.VERTICAL, command=self._notes_text.yview)
        self._notes_text.configure(yscrollcommand=notes_sb.set)
        self._notes_text.grid(row=0, column=0, sticky="ew")
        notes_sb.grid(row=0, column=1, sticky="ns")

        # --- Tab 2: Familie & Ereignisse ---
        tab_family.columnconfigure(0, weight=1)
        ttk.Label(tab_family, text=i18n.tr("families"), style="Section.TLabel").pack(anchor=tk.W, padx=6, pady=(6, 4))
        fams = self.tree.partner_families(p.id)
        if not fams:
            ttk.Label(tab_family, text=i18n.tr("no_families"), foreground="#666666").pack(anchor=tk.W, padx=10, pady=4)
        else:
            for fam in fams:
                others = [
                    self.tree.persons[oid].full_name()
                    for oid in fam.partner_ids
                    if oid != p.id and oid in self.tree.persons
                ]
                title_txt = " & ".join(others) if others else "(Einzel-Elternteil)"
                box = ttk.LabelFrame(tab_family, text=title_txt, padding=6)
                box.pack(fill=tk.X, padx=6, pady=4)
                box.columnconfigure(0, weight=1)
                box.columnconfigure(1, weight=1)

                fvars = {
                    "marriage_date": tk.StringVar(value=fam.marriage_date),
                    "marriage_place": tk.StringVar(value=fam.marriage_place),
                    "divorce_date": tk.StringVar(value=fam.divorce_date),
                    "divorce_place": tk.StringVar(value=fam.divorce_place),
                }
                self._fam_vars.append((fam.id, fvars))

                ttk.Label(box, text=i18n.tr("marriage_date")).grid(row=0, column=0, sticky="w")
                ttk.Label(box, text=i18n.tr("marriage_place")).grid(row=0, column=1, sticky="w", padx=(6, 0))
                ttk.Entry(box, textvariable=fvars["marriage_date"]).grid(row=1, column=0, sticky="ew")
                ttk.Entry(box, textvariable=fvars["marriage_place"]).grid(row=1, column=1, sticky="ew", padx=(6, 0))

                ttk.Label(box, text=i18n.tr("divorce_date")).grid(row=2, column=0, sticky="w", pady=(4, 0))
                ttk.Label(box, text=i18n.tr("divorce_place")).grid(row=2, column=1, sticky="w", padx=(6, 0), pady=(4, 0))
                ttk.Entry(box, textvariable=fvars["divorce_date"]).grid(row=3, column=0, sticky="ew")
                ttk.Entry(box, textvariable=fvars["divorce_place"]).grid(row=3, column=1, sticky="ew", padx=(6, 0))

        ttk.Separator(tab_family, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=6, pady=8)
        ttk.Label(tab_family, text=i18n.tr("events"), style="Section.TLabel").pack(anchor=tk.W, padx=6, pady=(0, 4))
        self._events_listbox = tk.Listbox(tab_family, height=7)
        self._events_listbox.pack(fill=tk.X, padx=6, pady=(0, 4))
        for ev in p.events:
            parts = [ev.kind]
            if ev.date:
                parts.append(ev.date)
            if ev.place:
                parts.append(f"({ev.place})")
            if ev.note:
                parts.append(f"– {ev.note}")
            self._events_listbox.insert(tk.END, " ".join(parts))

        ev_btns = ttk.Frame(tab_family)
        ev_btns.pack(fill=tk.X, padx=6, pady=2)
        ttk.Button(ev_btns, text=i18n.tr("add_event"), command=self.add_event).pack(side=tk.LEFT)
        ttk.Button(ev_btns, text=i18n.tr("remove_event"), command=self.remove_event).pack(side=tk.LEFT, padx=6)

        # --- Tab 3: Foto & Dokumente ---
        ttk.Label(tab_media, text=i18n.tr("photo"), style="Section.TLabel").pack(anchor=tk.W, padx=6, pady=(6, 4))
        preview_frame = ttk.Frame(tab_media)
        preview_frame.pack(fill=tk.X, padx=6, pady=4)
        self._editor_photo_ref = _load_tk_image(p.photo, 128, 128) if p.photo else None
        if self._editor_photo_ref is not None:
            ttk.Label(preview_frame, image=self._editor_photo_ref, relief=tk.SOLID).pack(pady=4)
        else:
            ttk.Label(preview_frame, text=i18n.tr("no_photo"), foreground="#777777").pack(pady=10)

        self._vars["photo"] = tk.StringVar(value=p.photo)
        ttk.Entry(tab_media, textvariable=self._vars["photo"]).pack(fill=tk.X, padx=6, pady=(0, 4))
        photo_btns = ttk.Frame(tab_media)
        photo_btns.pack(fill=tk.X, padx=6, pady=(0, 8))
        ttk.Button(photo_btns, text=i18n.tr("choose_photo"), command=self.choose_photo).pack(side=tk.LEFT)
        ttk.Button(photo_btns, text=i18n.tr("clear_photo"), command=self.clear_photo).pack(side=tk.LEFT, padx=6)

        ttk.Separator(tab_media, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=6, pady=6)
        ttk.Label(tab_media, text=i18n.tr("documents"), style="Section.TLabel").pack(anchor=tk.W, padx=6, pady=(0, 4))
        self._docs_listbox = tk.Listbox(tab_media, height=7)
        self._docs_listbox.pack(fill=tk.X, padx=6, pady=(0, 4))
        for doc in p.documents:
            self._docs_listbox.insert(tk.END, os.path.basename(doc) or doc)
        self._docs_listbox.bind("<Double-Button-1>", lambda _e: self.open_selected_document())

        doc_btns = ttk.Frame(tab_media)
        doc_btns.pack(fill=tk.X, padx=6, pady=2)
        ttk.Button(doc_btns, text=i18n.tr("add_document"), command=self.add_document).pack(side=tk.LEFT)
        ttk.Button(doc_btns, text=i18n.tr("open_document"), command=self.open_selected_document).pack(side=tk.LEFT, padx=4)
        ttk.Button(doc_btns, text=i18n.tr("remove_document"), command=self.remove_document).pack(side=tk.LEFT)

        if 0 <= self._active_tab < 3:
            nb.select(self._active_tab)

    def _make_scrollable_tab(self, nb: ttk.Notebook, title: str) -> ttk.Frame:
        outer = ttk.Frame(nb)
        nb.add(outer, text=title)
        c = tk.Canvas(outer, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=c.yview)
        inner = ttk.Frame(c)
        win_id = c.create_window((0, 0), window=inner, anchor="nw")
        c.configure(yscrollcommand=sb.set)
        c.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        inner.bind("<Configure>", lambda _e: c.configure(scrollregion=c.bbox("all")))
        c.bind("<Configure>", lambda e: c.itemconfigure(win_id, width=e.width))
        return inner

    # ---------------------------------------------------------- Shortcuts & Canvas
    def _bind_shortcuts(self) -> None:
        self.bind_all("<Control-n>", lambda _e: self.new_tree())
        self.bind_all("<Control-o>", lambda _e: self.open_file())
        self.bind_all("<Control-s>", lambda _e: self.save_file())
        self.bind_all("<Control-S>", lambda _e: self.save_file_as())
        self.bind_all("<Control-f>", lambda _e: self.open_search())
        self.bind_all("<Control-p>", lambda _e: self.export_dialog())
        self.bind_all("<Control-z>", lambda _e: self.undo())
        self.bind_all("<Control-y>", lambda _e: self.redo())
        self.bind_all("<Control-plus>", lambda _e: self.zoom_step(1.15))
        self.bind_all("<Control-equal>", lambda _e: self.zoom_step(1.15))
        self.bind_all("<Control-minus>", lambda _e: self.zoom_step(1 / 1.15))
        self.bind_all("<Control-0>", lambda _e: self.zoom_reset())

    def _bind_canvas(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._zoom_at(1.12, e.x, e.y))
        self.canvas.bind("<Button-5>", lambda e: self._zoom_at(1 / 1.12, e.x, e.y))

    def _person_at_screen_pos(self, sx: int, sy: int) -> str | None:
        cx = self.canvas.canvasx(sx)
        cy = self.canvas.canvasy(sy)
        overlapping = self.canvas.find_overlapping(cx - 2, cy - 2, cx + 2, cy + 2)
        for it in reversed(overlapping):
            for t in self.canvas.gettags(it):
                if t.startswith("person:"):
                    return t.split(":", 1)[1]
        return None

    def _on_press(self, e) -> None:
        self._pan_start = [e.x, e.y]
        self._drag_moved = False
        self.canvas.scan_mark(e.x, e.y)

    def _on_drag(self, e) -> None:
        dx = abs(e.x - self._pan_start[0])
        dy = abs(e.y - self._pan_start[1])
        if dx + dy > 4:
            self._drag_moved = True
        if self._drag_moved:
            self.canvas.scan_dragto(e.x, e.y, gain=1)

    def _on_release(self, e) -> None:
        if self._drag_moved:
            return
        pid = self._person_at_screen_pos(e.x, e.y)
        if pid:
            self.select_person(pid)

    def _on_double_click(self, e) -> None:
        pid = self._person_at_screen_pos(e.x, e.y)
        if pid:
            self.select_person(pid)
            if self._given_entry is not None and self._given_entry.winfo_exists():
                self._given_entry.focus_set()
                self._given_entry.select_range(0, tk.END)

    def _on_right_click(self, e) -> None:
        pid = self._person_at_screen_pos(e.x, e.y)
        if not pid:
            return
        self.select_person(pid)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=i18n.tr("add_partner"), command=self.add_partner)
        menu.add_command(label=i18n.tr("add_child"), command=self.add_child)
        menu.add_command(label=i18n.tr("add_parent"), command=self.add_parent)
        menu.add_separator()
        menu.add_command(label=i18n.tr("ctx_descendants"), command=lambda: self._set_view_mode("descendants"))
        menu.add_command(label=i18n.tr("ctx_ancestors"), command=lambda: self._set_view_mode("ancestors"))
        menu.add_command(label=i18n.tr("ctx_branch"), command=lambda: self._set_view_mode("branch"))
        menu.add_command(label=i18n.tr("ctx_all"), command=lambda: self._set_view_mode("all"))
        menu.add_separator()
        menu.add_command(label=i18n.tr("delete"), command=self.delete_selected)
        menu.tk_popup(e.x_root, e.y_root)

    def _set_view_mode(self, mode_key: str) -> None:
        self.view_mode_key = mode_key
        self.view_mode_var.set(self._view_label(mode_key))
        self.redraw()

    def select_person(self, pid: str, center: bool = False) -> None:
        if self.selected_id and self.selected_id != pid:
            self.apply_editor_safely()
        self.selected_id = pid
        self._build_editor()
        self.redraw(apply_first=False)
        p = self.tree.get_person(pid)
        self.set_status(f"{i18n.tr('selected')}: {p.full_name() if p else pid}")
        if center and self._layout:
            node = next((n for n in self._layout.nodes if n.person_id == pid), None)
            bbox = self.canvas.bbox("all")
            if node and bbox:
                total_w = max(bbox[2] - bbox[0], 1)
                total_h = max(bbox[3] - bbox[1], 1)
                x = (node.x - self._origin[0]) * self.scale
                y = (node.y - self._origin[1]) * self.scale
                cw = max(self.canvas.winfo_width(), 1)
                ch = max(self.canvas.winfo_height(), 1)
                self.canvas.xview_moveto(max(0.0, min(1.0, (x - cw / 2 - bbox[0]) / total_w)))
                self.canvas.yview_moveto(max(0.0, min(1.0, (y - ch / 2 - bbox[1]) / total_h)))

    def _on_wheel(self, e) -> None:
        self._zoom_at(1.12 if e.delta > 0 else 1 / 1.12, e.x, e.y)

    def _zoom_at(self, factor: float, sx: int, sy: int) -> None:
        new_scale = max(0.25, min(3.0, self.scale * factor))
        actual = new_scale / self.scale
        if abs(actual - 1.0) < 1e-4:
            return
        cx = self.canvas.canvasx(sx)
        cy = self.canvas.canvasy(sy)
        self.scale = new_scale
        self.canvas.scale("tree", cx, cy, actual, actual)
        self.canvas.configure(scrollregion=self.canvas.bbox("tree") or (0, 0, 1, 1))
        self.zoom_label.configure(text=f"{int(round(self.scale * 100))} %")

    def zoom_step(self, factor: float) -> None:
        w = max(self.canvas.winfo_width() // 2, 1)
        h = max(self.canvas.winfo_height() // 2, 1)
        self._zoom_at(factor, w, h)

    def zoom_reset(self) -> None:
        self.scale = 1.0
        self.zoom_label.configure(text="100 %")
        self.redraw(apply_first=False)

    def zoom_fit(self) -> None:
        if not self._layout or not self._layout.nodes:
            return
        cw = max(self.canvas.winfo_width() - 40, 200)
        ch = max(self.canvas.winfo_height() - 40, 200)
        self.scale = max(0.25, min(1.5, cw / max(self._layout.width, 1), ch / max(self._layout.height, 1)))
        self.zoom_label.configure(text=f"{int(round(self.scale * 100))} %")
        self.redraw(apply_first=False)

    # ---------------------------------------------------------- Datei-Aktionen
    def new_tree(self, confirm: bool = True) -> None:
        if confirm and not self._confirm_discard():
            return
        self.tree = FamilyTree()
        root = self.tree.add_person(Person(given_names="Gideon", surname="", gender="m"))
        self.tree.root_ids = [root.id]
        self.selected_id = root.id
        self.current_file = None
        self._dirty = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.scale = 1.0
        self.zoom_label.configure(text="100 %")
        self._update_title()
        self._build_editor()
        self.redraw(apply_first=False)
        self.set_status(i18n.tr("new_tree"))

    def load_example_tree(self) -> None:
        if not self._confirm_discard():
            return
        example = _resource_path("examples/musterfamilie.stammbaum.json")
        if not example.exists():
            messagebox.showerror("Fehler", f"Beispieldatei nicht gefunden:\n{example}")
            return
        self._load_from_path(str(example))

    def _load_from_path(self, path: str) -> None:
        try:
            if is_encrypted_file(path):
                pw = simpledialog.askstring("Kennwort", "Kennwort eingeben:", show="*")
                if pw is None:
                    return
                with open(path, "rb") as fh:
                    raw = decrypt_bytes(fh.read(), pw)
                self.tree = FamilyTree.from_dict(json.loads(raw.decode("utf-8")))
            elif path.lower().endswith((".ged", ".gedcom")):
                with open(path, "r", encoding="utf-8-sig") as fh:
                    self.tree = import_gedcom(fh.read())
            else:
                self.tree = FamilyTree.load(path)
            self.current_file = path
            self.selected_id = self.tree.root_ids[0] if self.tree.root_ids else (
                next(iter(self.tree.persons)) if self.tree.persons else None
            )
            self._dirty = False
            self._undo_stack.clear()
            self._redo_stack.clear()
            self.view_mode_key = "all"
            self.view_mode_var.set(self._view_label("all"))
            self.scale = 1.0
            self.zoom_label.configure(text="100 %")
            self._update_title()
            self._build_editor()
            self.redraw(apply_first=False)
            self.set_status(f"{i18n.tr('loaded')}: {os.path.basename(path)}")
        except ValueError as exc:
            messagebox.showerror("Fehler", str(exc))
        except Exception as exc:
            messagebox.showerror("Fehler", f"Datei konnte nicht geladen werden:\n{exc}")

    def open_file(self) -> None:
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title=i18n.tr("open"),
            filetypes=[
                ("Stammbaum", "*.stammbaum.json *.stammbaum.enc *.enc *.ged *.gedcom *.json"),
                ("Alle Dateien", "*.*"),
            ],
        )
        if path:
            self._load_from_path(path)

    def save_file(self) -> None:
        if self.current_file and not self.current_file.lower().endswith(".enc"):
            self._write(self.current_file)
        else:
            self.save_file_as()

    def save_file_as(self) -> None:
        path = filedialog.asksaveasfilename(
            title=i18n.tr("save_as"),
            defaultextension=".stammbaum.json",
            filetypes=[("Stammbaum JSON", "*.stammbaum.json"), ("JSON", "*.json")],
        )
        if path:
            self._write(path)

    def save_encrypted(self) -> None:
        self.apply_editor_safely()
        path = filedialog.asksaveasfilename(
            title=i18n.tr("save_encrypted"),
            defaultextension=".stammbaum.enc",
            filetypes=[("Verschlüsselter Stammbaum", "*.stammbaum.enc")],
        )
        if not path:
            return
        pw1 = simpledialog.askstring("Kennwort", "Kennwort vergeben:", show="*")
        if not pw1:
            return
        pw2 = simpledialog.askstring("Kennwort", "Kennwort wiederholen:", show="*")
        if pw1 != pw2:
            messagebox.showerror("Fehler", "Kennwörter stimmen nicht überein.")
            return
        blob = encrypt_bytes(json.dumps(self.tree.to_dict(), ensure_ascii=False).encode("utf-8"), pw1)
        with open(path, "wb") as fh:
            fh.write(blob)
        self.current_file = path
        self._dirty = False
        self._update_title()
        self.set_status(f"{i18n.tr('saved')} (verschlüsselt): {os.path.basename(path)}")

    def _write(self, path: str) -> None:
        self.apply_editor_safely()
        if os.path.exists(path):
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = f"{path}.backup-{stamp}"
            shutil.copy2(path, backup)
        self.tree.save(path)
        self.current_file = path
        self._dirty = False
        self._update_title()
        self.set_status(f"{i18n.tr('saved')}: {os.path.basename(path)}")

    def import_gedcom_file(self) -> None:
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title=i18n.tr("import_gedcom"), filetypes=[("GEDCOM", "*.ged *.gedcom")]
        )
        if path:
            self._load_from_path(path)

    def export_gedcom_file(self) -> None:
        self.apply_editor_safely()
        path = filedialog.asksaveasfilename(
            title=i18n.tr("export_gedcom"),
            defaultextension=".ged",
            filetypes=[("GEDCOM", "*.ged")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(export_gedcom(self.tree))
        self.set_status(f"GEDCOM exportiert: {os.path.basename(path)}")

    def quick_export_svg(self) -> None:
        self.apply_editor_safely()
        path = filedialog.asksaveasfilename(
            title=i18n.tr("export_svg"),
            defaultextension=".svg",
            filetypes=[("SVG Vektorgrafik", "*.svg")],
        )
        if not path:
            return
        export_svg(
            self.tree,
            path,
            view=self.view_mode_key,
            focus_id=self.selected_id if self.view_mode_key != "all" else None,
            theme_name=self.theme_name.get(),
            bg_color=self.bg_color.get(),
        )
        self.set_status(f"SVG exportiert: {os.path.basename(path)}")

    # ---------------------------------------------------------- Personen-Aktionen
    def _selected_or_root(self) -> Person | None:
        if self.selected_id and self.selected_id in self.tree.persons:
            return self.tree.persons[self.selected_id]
        if self.tree.root_ids and self.tree.root_ids[0] in self.tree.persons:
            return self.tree.persons[self.tree.root_ids[0]]
        return next(iter(self.tree.persons.values()), None)

    def add_person(self) -> None:
        self.apply_editor_safely()
        self._push_undo()
        p = self.tree.add_person()
        if not self.tree.root_ids:
            self.tree.root_ids = [p.id]
        self.select_person(p.id, center=True)

    def add_partner(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        default_gender = "f" if p.gender == "m" else ("m" if p.gender == "f" else "d")
        partner, _fam = self.tree.add_partner(p.id, Person(gender=default_gender, surname=p.surname))
        self.select_person(partner.id, center=True)

    def add_child(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        child, _fam = self.tree.add_child(p.id, Person(surname=p.surname or p.birth_name))
        self.select_person(child.id, center=True)

    def add_parent(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        existing = self.tree.parents(p.id)
        default_gender = "f" if any(ep.gender == "m" for ep in existing) else "m"
        parent, _fam = self.tree.add_parent(
            p.id, Person(gender=default_gender, surname=p.birth_name or p.surname)
        )
        self.select_person(parent.id, center=True)

    def delete_selected(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        if not messagebox.askyesno(i18n.tr("delete"), f"{p.full_name()} wirklich löschen?"):
            return
        self._push_undo()
        self.tree.delete_person(p.id)
        self.selected_id = self.tree.root_ids[0] if self.tree.root_ids else None
        self._build_editor()
        self.redraw(apply_first=False)

    def choose_photo(self) -> None:
        exts = PHOTO_EXTS_ALL if HAS_PILLOW else PHOTO_EXTS_TK
        pattern = " ".join("*" + e for e in exts)
        path = filedialog.askopenfilename(
            title=i18n.tr("choose_photo"),
            filetypes=[("Bilder", pattern), ("Alle Dateien", "*.*")],
        )
        if path and self.selected_id and self.selected_id in self.tree.persons:
            self.apply_editor_safely()
            self._push_undo()
            self.tree.persons[self.selected_id].photo = path
            self._build_editor()
            self.redraw(apply_first=False)

    def clear_photo(self) -> None:
        if self.selected_id and self.selected_id in self.tree.persons:
            self.apply_editor_safely()
            self._push_undo()
            self.tree.persons[self.selected_id].photo = ""
            self._build_editor()
            self.redraw(apply_first=False)

    def add_document(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p:
            return
        path = filedialog.askopenfilename(title=i18n.tr("add_document"))
        if path:
            self.apply_editor_safely()
            self._push_undo()
            p.documents.append(path)
            self._build_editor()

    def open_selected_document(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not self._docs_listbox:
            return
        sel = self._docs_listbox.curselection()
        if not sel:
            return
        doc = p.documents[sel[0]]
        if os.path.exists(doc):
            try:
                _open_with_os(doc)
            except Exception as exc:
                messagebox.showerror("Fehler", str(exc))
        else:
            messagebox.showwarning("Hinweis", f"Datei nicht gefunden:\n{doc}")

    def remove_document(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not p.documents:
            return
        idx = self._docs_listbox.curselection()[0] if (self._docs_listbox and self._docs_listbox.curselection()) else len(p.documents) - 1
        self.apply_editor_safely()
        self._push_undo()
        p.documents.pop(idx)
        self._build_editor()

    def add_event(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p:
            return
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("add_event"))
        dlg.geometry("360x260")
        dlg.transient(self)
        dlg.grab_set()

        kind_var = tk.StringVar(value="Hochzeit")
        date_var = tk.StringVar()
        place_var = tk.StringVar()
        note_var = tk.StringVar()

        pad = {"padx": 12, "pady": (6, 0)}
        ttk.Label(dlg, text="Art:").pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=kind_var, values=EVENT_KINDS).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Datum (z. B. 12.06.1975):").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=date_var).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Ort:").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=place_var).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Notiz:").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=note_var).pack(fill=tk.X, padx=12)

        def save_ev() -> None:
            k = kind_var.get().strip() or "Sonstiges"
            self.apply_editor_safely()
            self._push_undo()
            p.events.append(Event(kind=k, date=date_var.get().strip(), place=place_var.get().strip(), note=note_var.get().strip()))
            dlg.destroy()
            self._build_editor()

        ttk.Button(dlg, text="OK", command=save_ev, style="Accent.TButton").pack(pady=14)

    def remove_event(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not p.events:
            return
        idx = self._events_listbox.curselection()[0] if (self._events_listbox and self._events_listbox.curselection()) else len(p.events) - 1
        self.apply_editor_safely()
        self._push_undo()
        p.events.pop(idx)
        self._build_editor()

    def apply_editor_and_commit(self) -> None:
        self._push_undo()
        self.apply_editor()
        self._build_editor()

    def apply_editor(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not self._vars:
            return
        v = self._vars
        p.given_names = v["given_names"].get().strip()
        p.birth_name = v["birth_name"].get().strip()
        p.surname = v["surname"].get().strip()
        p.title = v["title"].get().strip()
        p.nickname = v["nickname"].get().strip()
        p.gender = self._gender_key_from_label(v["gender"].get())
        p.birth_date = v["birth_date"].get().strip()
        p.birth_place = v["birth_place"].get().strip()
        p.death_date = v["death_date"].get().strip()
        p.death_place = v["death_place"].get().strip()
        if "photo" in v:
            p.photo = v["photo"].get().strip()
        if self._notes_text is not None and self._notes_text.winfo_exists():
            p.notes = self._notes_text.get("1.0", "end-1c").strip()

        for fam_id, fvars in self._fam_vars:
            fam = self.tree.families.get(fam_id)
            if fam is not None:
                fam.marriage_date = fvars["marriage_date"].get().strip()
                fam.marriage_place = fvars["marriage_place"].get().strip()
                fam.divorce_date = fvars["divorce_date"].get().strip()
                fam.divorce_place = fvars["divorce_place"].get().strip()

        self.redraw(apply_first=False)

    def apply_editor_safely(self) -> None:
        try:
            self.apply_editor()
        except Exception:
            pass

    # ---------------------------------------------------------- Zusatzfenster
    def open_search(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("search"))
        dlg.geometry("400x440")
        dlg.transient(self)
        entry = ttk.Entry(dlg)
        entry.pack(fill=tk.X, padx=10, pady=10)
        entry.focus_set()

        frame = ttk.Frame(dlg)
        frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        lst = tk.Listbox(frame)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=lst.yview)
        lst.configure(yscrollcommand=sb.set)
        lst.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        persons = sorted(self.tree.persons.values(), key=lambda p: p.full_name().lower())
        shown: list[Person] = []

        def refresh(*_):
            q = entry.get().strip().lower()
            lst.delete(0, tk.END)
            shown.clear()
            for p in persons:
                searchable = f"{p.full_name()} {p.birth_name} {p.birth_place} {p.life_span()}".lower()
                if not q or q in searchable:
                    shown.append(p)
                    lst.insert(tk.END, f"{p.full_name()}  {p.life_span()}")
                    lst.itemconfig(tk.END, {"fg": "#777777" if p.death_date else "#111111"})

        def jump(_event=None):
            sel = lst.curselection()
            if sel and sel[0] < len(shown):
                self.select_person(shown[sel[0]].id, center=True)
                dlg.destroy()

        entry.bind("<KeyRelease>", refresh)
        lst.bind("<Double-Button-1>", jump)
        lst.bind("<Return>", jump)
        refresh()

    def open_timeline(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("timeline"))
        dlg.geometry("600x480")
        dlg.transient(self)
        frame = ttk.Frame(dlg, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(frame, wrap=tk.WORD, font=("Consolas" if sys.platform == "win32" else "TkFixedFont", 10))
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=sb.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        entries = timeline(self.tree)
        if not entries:
            text.insert(tk.END, "—")
        for _key, date, desc in entries:
            text.insert(tk.END, f"{date or '????':>12}  {desc}\n")
        text.configure(state=tk.DISABLED)

    def open_statistics(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("statistics"))
        dlg.geometry("480x500")
        dlg.transient(self)
        text = tk.Text(dlg, wrap=tk.WORD, padx=12, pady=12)
        text.pack(fill=tk.BOTH, expand=True)
        s = compute_statistics(self.tree)
        g = s["gender_counts"]
        lines = [
            f"Personen gesamt: {s['persons_total']}  (lebend: {s['living']}, verstorben: {s['deceased']})",
            f"Geschlecht: männlich {g['m']}, weiblich {g['f']}, divers {g['d']}",
            f"Familien / Partnerschaften: {s['families']}",
            f"Ø Alter der Lebenden: {s['avg_age_living'] or '—'} Jahre",
            f"Ø Lebenserwartung: {s['avg_lifespan'] or '—'} Jahre",
            f"Geburtsjahrgänge: {s['oldest_birth_year'] or '—'} – {s['youngest_birth_year'] or '—'}",
            "",
            "Häufigste Vornamen: " + (", ".join(f"{n} ({c})" for n, c in s["top_given_names"]) or "—"),
            "Häufigste Familiennamen: " + (", ".join(f"{n} ({c})" for n, c in s["top_surnames"]) or "—"),
            "Häufigste Geburtsorte: " + (", ".join(f"{n} ({c})" for n, c in s["top_birth_places"]) or "—"),
            "",
            "Ereignisse: " + (", ".join(f"{k} ({c})" for k, c in s["events_by_kind"]) or "—"),
        ]
        text.insert(tk.END, "\n".join(lines))
        text.configure(state=tk.DISABLED)

    # ---------------------------------------------------------- Design/Hintergrund
    def apply_design(self) -> None:
        theme = get_theme(self.theme_name.get())
        self.bg_color.set(theme["bg"])
        self.bg_image = None
        self.redraw(apply_first=False)

    def choose_bg_color(self) -> None:
        color = colorchooser.askcolor(color=self.bg_color.get())
        if color and color[1]:
            self.bg_color.set(color[1])
            self.bg_image = None
            self.redraw(apply_first=False)

    def choose_bg_image(self) -> None:
        exts = PHOTO_EXTS_ALL if HAS_PILLOW else PHOTO_EXTS_TK
        pattern = " ".join("*" + e for e in exts)
        path = filedialog.askopenfilename(
            title=i18n.tr("bg_image"),
            filetypes=[("Bilder", pattern), ("Alle Dateien", "*.*")],
        )
        if path:
            self.bg_image = path
            self.redraw(apply_first=False)

    def reset_bg(self) -> None:
        self.bg_image = None
        self.bg_color.set(get_theme(self.theme_name.get())["bg"])
        self.redraw(apply_first=False)

    # ---------------------------------------------------------- Druck/Export
    def export_dialog(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("print_export"))
        dlg.geometry("460x500")
        dlg.transient(self)
        dlg.grab_set()

        pad = {"padx": 14, "pady": (8, 0)}

        ttk.Label(dlg, text=i18n.tr("format")).pack(anchor=tk.W, **pad)
        custom_lbl = i18n.tr("custom_format")
        fmt_values = list(PAGE_SIZES) + [custom_lbl]
        fmt_var = tk.StringVar(value="Buch A4 (210×297 mm)")
        fmt_cb = ttk.Combobox(dlg, textvariable=fmt_var, values=fmt_values, state="readonly")
        fmt_cb.pack(fill=tk.X, padx=14)

        custom_frame = ttk.Frame(dlg)
        custom_frame.pack(fill=tk.X, padx=14, pady=(6, 0))
        ttk.Label(custom_frame, text=i18n.tr("width_mm")).pack(side=tk.LEFT)
        w_mm_var = tk.StringVar(value="420")
        w_ent = ttk.Entry(custom_frame, textvariable=w_mm_var, width=8, state="disabled")
        w_ent.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Label(custom_frame, text=i18n.tr("height_mm")).pack(side=tk.LEFT)
        h_mm_var = tk.StringVar(value="594")
        h_ent = ttk.Entry(custom_frame, textvariable=h_mm_var, width=8, state="disabled")
        h_ent.pack(side=tk.LEFT, padx=4)

        def on_fmt_change(_e=None):
            st = "normal" if fmt_var.get() == custom_lbl else "disabled"
            w_ent.configure(state=st)
            h_ent.configure(state=st)

        fmt_cb.bind("<<ComboboxSelected>>", on_fmt_change)

        ttk.Label(dlg, text=i18n.tr("orientation")).pack(anchor=tk.W, **pad)
        orient_var = tk.StringVar(value="portrait")
        o_frame = ttk.Frame(dlg)
        o_frame.pack(fill=tk.X, padx=14)
        ttk.Radiobutton(o_frame, text=i18n.tr("portrait"), variable=orient_var, value="portrait").pack(side=tk.LEFT)
        ttk.Radiobutton(o_frame, text=i18n.tr("landscape"), variable=orient_var, value="landscape").pack(side=tk.LEFT, padx=14)

        ttk.Label(dlg, text=i18n.tr("mode")).pack(anchor=tk.W, **pad)
        mode_map = {i18n.tr("mode_fit"): "fit", i18n.tr("mode_tile"): "tile"}
        mode_var = tk.StringVar(value=i18n.tr("mode_fit"))
        ttk.Combobox(dlg, textvariable=mode_var, values=list(mode_map), state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("scope")).pack(anchor=tk.W, **pad)
        scope_labels = [self._view_label(k) for k in VIEW_KEYS]
        scope_var = tk.StringVar(value=self._view_label(self.view_mode_key))
        ttk.Combobox(dlg, textvariable=scope_var, values=scope_labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("design")).pack(anchor=tk.W, **pad)
        theme_var = tk.StringVar(value=self.theme_name.get())
        ttk.Combobox(dlg, textvariable=theme_var, values=list(THEMES), state="readonly").pack(fill=tk.X, padx=14)

        def do_export_pdf() -> None:
            custom_sz = None
            if fmt_var.get() == custom_lbl:
                try:
                    w_mm = float(w_mm_var.get().replace(",", "."))
                    h_mm = float(h_mm_var.get().replace(",", "."))
                    if w_mm < 50 or h_mm < 50:
                        raise ValueError("Mindestgröße: 50 × 50 mm")
                    custom_sz = (w_mm * MM_TO_PT, h_mm * MM_TO_PT)
                except ValueError as exc:
                    messagebox.showerror("Ungültiges Format", str(exc), parent=dlg)
                    return

            path = filedialog.asksaveasfilename(
                title="PDF speichern",
                defaultextension=".pdf",
                filetypes=[("PDF-Dokument", "*.pdf")],
                parent=dlg,
            )
            if not path:
                return
            scope_key = self._view_key_from_label(scope_var.get())
            try:
                pages = export_view(
                    self.tree,
                    path,
                    view=scope_key,
                    focus_id=self.selected_id if scope_key != "all" else None,
                    page_label=fmt_var.get(),
                    custom_size=custom_sz,
                    mode=mode_map.get(mode_var.get(), "fit"),
                    theme_name=theme_var.get(),
                    bg_color=self.bg_color.get(),
                    landscape=(orient_var.get() == "landscape"),
                )
                self.set_status(f"PDF exportiert ({pages} Seite(n)): {os.path.basename(path)}")
                if sys.platform == "win32" and messagebox.askyesno(
                    "Export erfolgreich",
                    f"{pages} Seite(n) exportiert.\nJetzt in Windows drucken?",
                    parent=dlg,
                ):
                    try:
                        os.startfile(path, "print")
                    except Exception:
                        os.startfile(path)
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc), parent=dlg)

        def do_export_svg() -> None:
            path = filedialog.asksaveasfilename(
                title="SVG speichern",
                defaultextension=".svg",
                filetypes=[("SVG Vektorgrafik", "*.svg")],
                parent=dlg,
            )
            if not path:
                return
            scope_key = self._view_key_from_label(scope_var.get())
            try:
                export_svg(
                    self.tree,
                    path,
                    view=scope_key,
                    focus_id=self.selected_id if scope_key != "all" else None,
                    theme_name=theme_var.get(),
                    bg_color=self.bg_color.get(),
                )
                self.set_status(f"SVG exportiert: {os.path.basename(path)}")
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc), parent=dlg)

        btns = ttk.Frame(dlg, padding=(14, 18))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("export_pdf_btn"), command=do_export_pdf, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("export_svg_btn"), command=do_export_svg).pack(
            side=tk.LEFT, expand=True, fill=tk.X
        )

    # ---------------------------------------------------------- Zeichnen
    def redraw(self, apply_first: bool = True) -> None:
        if apply_first:
            self.apply_editor_safely()
        self.canvas.delete("all")
        self._photo_refs.clear()
        self.canvas.configure(bg=self.bg_color.get())
        theme = get_theme(self.theme_name.get())

        # Hintergrundbild (gekachelt, unterstützt dank Pillow auch JPG/PNG/WEBP)
        if self.bg_image and os.path.isfile(self.bg_image):
            self._bg_photo = _load_tk_image(self.bg_image, 1200, 1200)
            if self._bg_photo is not None:
                cw = max(self.canvas.winfo_width(), 1600)
                ch = max(self.canvas.winfo_height(), 1200)
                iw = max(self._bg_photo.width(), 1)
                ih = max(self._bg_photo.height(), 1)
                for x in range(0, cw, iw):
                    for y in range(0, ch, ih):
                        self.canvas.create_image(x, y, anchor=tk.NW, image=self._bg_photo, tags=("bg",))
            else:
                self.bg_image = None

        focus = self.selected_id if self.view_mode_key != "all" else None
        sub = self.tree.subtree(focus, self.view_mode_key)
        self._layout = layout_for_view(
            sub,
            sub.root_ids,
            "ancestors" if self.view_mode_key == "ancestors" else "descendants",
            focus,
        )
        if not self._layout.nodes:
            self.set_status("—")
            return

        self._origin = (0.0, 0.0)

        # 1. Verbindungslinien
        for e in self._layout.edges:
            lw = 2.4 if e.kind == "couple" else 1.8
            self.canvas.create_line(
                e.x1, e.y1, e.x2, e.y2, fill=theme["line"], width=lw, tags=("tree",)
            )
            if e.label:
                mx, my = (e.x1 + e.x2) / 2, (e.y1 + e.y2) / 2 - 10
                self.canvas.create_text(
                    mx, my, text=e.label, fill=theme["subtext"],
                    font=("TkDefaultFont", 8), tags=("tree",)
                )

        # 2. Personen-Karten
        for n in self._layout.nodes:
            self._draw_person(sub, n, theme)

        # Aktuellen Zoom anwenden
        if abs(self.scale - 1.0) > 1e-4:
            self.canvas.scale("tree", 0, 0, self.scale, self.scale)

        bbox = self.canvas.bbox("tree")
        if bbox:
            pad = 80
            self.canvas.configure(scrollregion=(bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad))
        self.set_status(f"{len(self._layout.nodes)} {i18n.tr('persons_in_view')}")

    def _draw_person(self, tree: FamilyTree, node, theme: dict) -> None:
        p = tree.get_person(node.person_id)
        if p is None:
            return
        x, y = node.x, node.y
        left, top = x - BOX_W / 2, y - BOX_H / 2
        right, bottom = x + BOX_W / 2, y + BOX_H / 2
        ptag = "person:" + p.id
        tags = ("tree", ptag)

        # Schatten
        shadow = theme.get("box_shadow")
        if shadow:
            self.canvas.create_rectangle(
                left + 3, top + 3, right + 3, bottom + 3,
                fill=shadow, outline="", tags=tags,
            )

        # Kartenkörper
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        selected = p.id == self.selected_id
        outline = theme["accent"] if selected else theme["box_outline"]
        lw = 3 if selected else 1.4
        self.canvas.create_rectangle(
            left, top, right, bottom, fill=fill, outline=outline, width=lw, tags=tags
        )

        # Farbstreifen links
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_w = 6
        self.canvas.create_rectangle(
            left + 1, top + 1, left + bar_w, bottom - 1,
            fill=theme.get(bar_key, theme["accent"]), outline="", tags=tags,
        )

        # Foto-Thumbnail
        text_left = left + bar_w + 8
        if p.photo and os.path.isfile(p.photo):
            img = _load_tk_image(p.photo, 46, 46)
            if img is not None:
                self._photo_refs.append(img)
                px = left + bar_w + 29
                self.canvas.create_image(px, y, image=img, tags=tags)
                text_left = left + bar_w + 56

        text_w = max(right - 8 - text_left, 40)
        text_cx = text_left + text_w / 2
        birth_sub = p.display_birth_name()

        if birth_sub:
            self.canvas.create_text(
                text_cx, y - 18, text=p.full_name(), fill=theme["text"],
                font=("TkDefaultFont", 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, y + 2, text=birth_sub, fill=theme["subtext"],
                font=("TkDefaultFont", 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, y + 20, text=p.life_span(), fill=theme["subtext"],
                font=("TkDefaultFont", 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
        else:
            self.canvas.create_text(
                text_cx, y - 10, text=p.full_name(), fill=theme["text"],
                font=("TkDefaultFont", 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, y + 14, text=p.life_span(), fill=theme["subtext"],
                font=("TkDefaultFont", 8), width=text_w, justify=tk.CENTER, tags=tags,
            )

    def set_status(self, msg: str) -> None:
        self.status.configure(text=msg)


def main(initial_file: str | None = None) -> None:
    if initial_file is None and len(sys.argv) > 1:
        initial_file = sys.argv[1]
    app = StammbaumApp(initial_file=initial_file)
    app.mainloop()


if __name__ == "__main__":
    main()
