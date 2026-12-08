"""Tkinter-Oberfläche für Gideon's Stammbaum (Windows-Desktop-App)."""

from __future__ import annotations

import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from . import __app_name__, __version__
from . import i18n
from .ai_assistant import (
    AIConfig,
    PROVIDERS,
    extract_tree_from_text,
    generate_chronicle_html,
    load_ai_config,
    merge_extracted_into_tree,
    parse_design_proposal_text,
    save_ai_config,
    suggest_ai_design,
    suggest_person_bio,
    test_connection,
)
from . import analysis as _analysis
from .analysis import check_plausibility, find_relationship, upcoming_calendar
from .bundle import export_bundle, import_bundle
from .crypto import decrypt_bytes, encrypt_bytes, is_encrypted_file
from .gedcom import export_gedcom, import_gedcom
from .layout import BOX_W, BOX_H, Layout, layout_for_view
from .model import (
    CHILD_RELATION_TYPES,
    EVENT_KINDS,
    RELATION_TYPES,
    Event,
    FamilyTree,
    Person,
)
from .pdfexport import export_svg, export_view
from .stats import compute_statistics, timeline
from .themes import (
    ARTWORK_STYLES,
    DEFAULT_THEME,
    LAYOUT_STYLES,
    LAYOUT_STYLES_EN,
    MM_TO_PT,
    PAGE_SIZES,
    RELATION_VISUALS,
    THEMES,
    get_theme,
    register_custom_theme,
)

try:
    from PIL import Image as _PILImage, ImageTk as _PILImageTk
    HAS_PILLOW = True
except ImportError:  # pragma: no cover
    _PILImage = None
    _PILImageTk = None
    HAS_PILLOW = False

PHOTO_EXTS_TK = (".png", ".gif", ".ppm", ".pgm")
PHOTO_EXTS_ALL = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ppm", ".pgm")

VIEW_KEYS = ("all", "descendants", "ancestors", "hourglass", "branch")
LAYOUT_KEYS = ("classic", "tree_up", "horizontal", "radial")
GENDER_KEYS = ("m", "f", "d")
UI_FONT = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"


def _shift_hex(hex_color: str, delta: int) -> str:
    """Verschiebt einen #rrggbb-Farbwert um delta (-255..+255) für Hover-/Active-Zustände."""
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return hex_color
    try:
        r = max(0, min(255, int(s[0:2], 16) + delta))
        g = max(0, min(255, int(s[2:4], 16) + delta))
        b = max(0, min(255, int(s[4:6], 16) + delta))
        return f"#{r:02x}{g:02x}{b:02x}"
    except ValueError:
        return hex_color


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
        self.geometry("1360x840")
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
        self.layout_style_key = "classic"
        self.layout_style_var = tk.StringVar(value=self._layout_label("classic"))
        self.theme_name = tk.StringVar(value=DEFAULT_THEME)
        self.bg_color = tk.StringVar(value=get_theme(DEFAULT_THEME)["bg"])
        self.bg_image: str | None = None
        self._bg_photo = None
        self._active_motto: str = ""
        self._active_monogram: str = ""
        self._theme_box: ttk.Combobox | None = None
        self._layout_box: ttk.Combobox | None = None

        self.scale = 1.0
        self._applied_tree_scale = 1.0
        self.animations_var = tk.BooleanVar(value=True)
        self._anim_after_id: str | None = None
        self._pending_pills: list[tuple] = []
        self._pan_start = [0, 0]
        self._drag_moved = False
        self._layout: Layout | None = None
        self._origin: tuple[float, float] = (0.0, 0.0)
        self._photo_refs: list = []
        self._editor_photo_ref = None
        self._vars: dict[str, tk.StringVar] = {}
        self._given_changed_var: tk.BooleanVar | None = None
        self._surname_diff_var: tk.BooleanVar | None = None
        self._notes_text: tk.Text | None = None
        self._fam_vars: list[tuple[str, dict[str, tk.StringVar]]] = []
        self._events_listbox: tk.Listbox | None = None
        self._docs_listbox: tk.Listbox | None = None
        self._given_entry: ttk.Entry | None = None
        self._tab_canvases: list[tk.Canvas] = []
        self._active_scroll_canvas: tk.Canvas | None = None
        self._active_tab = 0

        self._build_menu()
        self._build_ui()
        self._apply_ui_theme(get_theme(self.theme_name.get()))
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
        self._style = ttk.Style(self)
        for preferred in ("clam", "default"):
            if preferred in self._style.theme_names():
                self._style.theme_use(preferred)
                break

    def _ui_palette(self, theme: dict) -> dict[str, object]:
        is_dark = bool(theme.get("is_dark", False))
        ui_bg = theme.get("ui_bg", theme.get("bg", "#f2ecdf"))
        ui_surface = theme.get("ui_surface", theme.get("box_fill", "#ffffff"))
        ui_surface_alt = theme.get("ui_surface_alt", theme.get("header_bg", "#e8e2d5"))
        ui_border = theme.get("ui_border", theme.get("line", "#cccccc"))
        ui_text = theme.get("ui_text", theme.get("text", "#222222"))
        ui_muted = theme.get("ui_muted", theme.get("subtext", "#666666"))
        ui_accent = theme.get("ui_accent", theme.get("accent", "#9c7943"))
        ui_accent_fg = theme.get("ui_accent_fg", "#ffffff")
        entry_bg = _shift_hex(ui_surface, 10) if is_dark else "#ffffff"
        hover_bg = _shift_hex(ui_surface_alt, 14 if is_dark else -10)
        pressed_bg = _shift_hex(ui_surface_alt, 22 if is_dark else -18)
        accent_hover = _shift_hex(ui_accent, 16 if is_dark else -14)
        accent_pressed = _shift_hex(ui_accent, -16 if is_dark else -26)
        return {
            "is_dark": is_dark,
            "ui_bg": ui_bg,
            "ui_surface": ui_surface,
            "ui_surface_alt": ui_surface_alt,
            "ui_border": ui_border,
            "ui_text": ui_text,
            "ui_muted": ui_muted,
            "ui_accent": ui_accent,
            "ui_accent_fg": ui_accent_fg,
            "entry_bg": entry_bg,
            "hover_bg": hover_bg,
            "pressed_bg": pressed_bg,
            "accent_hover": accent_hover,
            "accent_pressed": accent_pressed,
        }

    def _apply_ui_theme(self, theme: dict) -> None:
        """Wendet die UI-Farbpalette des aktiven Themes auf alle ttk- und Tk-Widgets an."""
        pal = self._ui_palette(theme)
        ui_bg = str(pal["ui_bg"])
        ui_surface = str(pal["ui_surface"])
        ui_surface_alt = str(pal["ui_surface_alt"])
        ui_border = str(pal["ui_border"])
        ui_text = str(pal["ui_text"])
        ui_muted = str(pal["ui_muted"])
        ui_accent = str(pal["ui_accent"])
        ui_accent_fg = str(pal["ui_accent_fg"])
        entry_bg = str(pal["entry_bg"])
        hover_bg = str(pal["hover_bg"])
        pressed_bg = str(pal["pressed_bg"])
        accent_hover = str(pal["accent_hover"])
        accent_pressed = str(pal["accent_pressed"])

        self.configure(bg=ui_bg)
        self.option_add("*TCombobox*Listbox.background", entry_bg)
        self.option_add("*TCombobox*Listbox.foreground", ui_text)
        self.option_add("*TCombobox*Listbox.selectBackground", ui_accent)
        self.option_add("*TCombobox*Listbox.selectForeground", ui_accent_fg)

        style = self._style
        style.configure(
            ".",
            background=ui_bg,
            foreground=ui_text,
            bordercolor=ui_border,
            troughcolor=ui_surface_alt,
            focuscolor=ui_accent,
            font=(UI_FONT, 9),
        )

        # Frames
        style.configure("TFrame", background=ui_bg)
        style.configure("Toolbar.TFrame", background=ui_surface)
        style.configure("Sidebar.TFrame", background=ui_surface)
        style.configure("Status.TFrame", background=ui_surface_alt)

        # Labels
        style.configure("TLabel", background=ui_bg, foreground=ui_text, font=(UI_FONT, 9))
        style.configure("Toolbar.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 9))
        style.configure("Sidebar.TLabel", background=ui_surface, foreground=ui_text, font=(UI_FONT, 9))
        style.configure("Muted.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 8))
        style.configure("Heading.TLabel", background=ui_surface, foreground=ui_text, font=(UI_FONT, 11, "bold"))
        style.configure("Section.TLabel", background=ui_surface, foreground=ui_accent, font=(UI_FONT, 9, "bold"))
        style.configure("Status.TLabel", background=ui_surface_alt, foreground=ui_muted, font=(UI_FONT, 8))

        # Buttons (flat modern style with crisp hover)
        style.configure(
            "TButton",
            background=ui_surface_alt,
            foreground=ui_text,
            bordercolor=ui_border,
            lightcolor=ui_surface_alt,
            darkcolor=ui_surface_alt,
            relief="flat",
            borderwidth=1,
            padding=(9, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "TButton",
            background=[("disabled", ui_bg), ("pressed", pressed_bg), ("active", hover_bg)],
            foreground=[("disabled", ui_muted)],
            bordercolor=[("active", ui_accent), ("focus", ui_accent)],
        )

        style.configure(
            "Toolbar.TButton",
            background=ui_surface,
            foreground=ui_text,
            bordercolor=ui_surface,
            lightcolor=ui_surface,
            darkcolor=ui_surface,
            relief="flat",
            borderwidth=1,
            padding=(8, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "Toolbar.TButton",
            background=[("disabled", ui_surface), ("pressed", pressed_bg), ("active", ui_surface_alt)],
            foreground=[("disabled", ui_muted)],
            bordercolor=[("active", ui_border), ("pressed", ui_accent)],
        )

        style.configure(
            "Accent.TButton",
            background=ui_accent,
            foreground=ui_accent_fg,
            bordercolor=ui_accent,
            lightcolor=ui_accent,
            darkcolor=ui_accent,
            relief="flat",
            borderwidth=1,
            padding=(10, 5),
            font=(UI_FONT, 9, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("disabled", ui_surface_alt), ("pressed", accent_pressed), ("active", accent_hover)],
            foreground=[("disabled", ui_muted), ("active", ui_accent_fg)],
            bordercolor=[("active", accent_hover)],
        )

        style.configure(
            "TMenubutton",
            background=ui_surface,
            foreground=ui_text,
            arrowcolor=ui_text,
            bordercolor=ui_surface,
            lightcolor=ui_surface,
            darkcolor=ui_surface,
            relief="flat",
            borderwidth=1,
            padding=(8, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "TMenubutton",
            background=[("active", ui_surface_alt), ("pressed", pressed_bg)],
            bordercolor=[("active", ui_border)],
        )

        # Notebook & Tabs
        style.configure(
            "TNotebook",
            background=ui_surface,
            bordercolor=ui_border,
            tabmargins=(2, 4, 2, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background=ui_surface_alt,
            foreground=ui_muted,
            bordercolor=ui_border,
            lightcolor=ui_surface_alt,
            darkcolor=ui_border,
            padding=(10, 5),
            font=(UI_FONT, 9),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", ui_surface), ("active", hover_bg)],
            foreground=[("selected", ui_text), ("active", ui_text)],
            expand=[("selected", [1, 1, 1, 0])],
        )

        # Inputs
        style.configure(
            "TEntry",
            fieldbackground=entry_bg,
            foreground=ui_text,
            insertcolor=ui_text,
            bordercolor=ui_border,
            lightcolor=ui_border,
            darkcolor=ui_border,
            padding=(6, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", ui_accent)],
            fieldbackground=[("disabled", ui_surface_alt)],
            foreground=[("disabled", ui_muted)],
        )

        style.configure(
            "TCombobox",
            fieldbackground=entry_bg,
            background=ui_surface_alt,
            foreground=ui_text,
            arrowcolor=ui_text,
            bordercolor=ui_border,
            lightcolor=ui_border,
            darkcolor=ui_border,
            padding=(5, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", entry_bg), ("disabled", ui_surface_alt)],
            foreground=[("readonly", ui_text), ("disabled", ui_muted)],
            selectbackground=[("readonly", entry_bg)],
            selectforeground=[("readonly", ui_text)],
            bordercolor=[("focus", ui_accent)],
        )

        # Checkbutton & Radiobutton
        style.configure(
            "TCheckbutton",
            background=ui_surface,
            foreground=ui_text,
            indicatorcolor=entry_bg,
            indicatorrelief="flat",
            font=(UI_FONT, 9),
        )
        style.map(
            "TCheckbutton",
            background=[("active", ui_surface)],
            indicatorcolor=[("selected", ui_accent), ("active", hover_bg)],
            foreground=[("disabled", ui_muted)],
        )

        style.configure(
            "TRadiobutton",
            background=ui_bg,
            foreground=ui_text,
            indicatorcolor=entry_bg,
            indicatorrelief="flat",
            font=(UI_FONT, 9),
        )
        style.map(
            "TRadiobutton",
            background=[("active", ui_bg)],
            indicatorcolor=[("selected", ui_accent), ("active", hover_bg)],
        )

        # LabelFrame & Separator
        style.configure(
            "TLabelframe",
            background=ui_surface,
            bordercolor=ui_border,
            lightcolor=ui_border,
            darkcolor=ui_border,
            relief="solid",
            borderwidth=1,
        )
        style.configure(
            "TLabelframe.Label",
            background=ui_surface,
            foreground=ui_accent,
            font=(UI_FONT, 9, "bold"),
        )
        style.configure("TSeparator", background=ui_border)

        # Scrollbars
        for sb_style in ("TScrollbar", "Vertical.TScrollbar", "Horizontal.TScrollbar"):
            style.configure(
                sb_style,
                background=ui_surface_alt,
                troughcolor=ui_bg,
                bordercolor=ui_bg,
                lightcolor=ui_surface_alt,
                darkcolor=ui_surface_alt,
                arrowcolor=ui_muted,
                relief="flat",
            )
            style.map(
                sb_style,
                background=[("active", ui_border), ("pressed", ui_accent)],
            )

        # Non-ttk Tk widgets in editor
        for tc in list(self._tab_canvases):
            if tc.winfo_exists():
                tc.configure(bg=ui_surface)
        if self._notes_text is not None and self._notes_text.winfo_exists():
            self._style_tk_text(self._notes_text, theme)
        if self._events_listbox is not None and self._events_listbox.winfo_exists():
            self._style_tk_listbox(self._events_listbox, theme)
        if self._docs_listbox is not None and self._docs_listbox.winfo_exists():
            self._style_tk_listbox(self._docs_listbox, theme)

    def _style_tk_text(self, widget: tk.Text, theme: dict | None = None) -> None:
        pal = self._ui_palette(theme or get_theme(self.theme_name.get()))
        widget.configure(
            bg=str(pal["entry_bg"]),
            fg=str(pal["ui_text"]),
            insertbackground=str(pal["ui_text"]),
            selectbackground=str(pal["ui_accent"]),
            selectforeground=str(pal["ui_accent_fg"]),
            highlightbackground=str(pal["ui_border"]),
            highlightcolor=str(pal["ui_accent"]),
            highlightthickness=1,
            relief=tk.FLAT,
            bd=0,
        )

    def _style_tk_listbox(self, widget: tk.Listbox, theme: dict | None = None) -> None:
        pal = self._ui_palette(theme or get_theme(self.theme_name.get()))
        widget.configure(
            bg=str(pal["entry_bg"]),
            fg=str(pal["ui_text"]),
            selectbackground=str(pal["ui_accent"]),
            selectforeground=str(pal["ui_accent_fg"]),
            highlightbackground=str(pal["ui_border"]),
            highlightcolor=str(pal["ui_accent"]),
            highlightthickness=1,
            relief=tk.FLAT,
            bd=0,
        )

    def _style_dialog(self, dlg: tk.Toplevel) -> None:
        pal = self._ui_palette(get_theme(self.theme_name.get()))
        dlg.configure(bg=str(pal["ui_bg"]))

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
        m_file.add_command(label=i18n.tr("export_bundle"), command=self.export_bundle_file)
        m_file.add_command(label=i18n.tr("import_bundle"), command=self.import_bundle_file)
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
        m_edit.add_command(label=i18n.tr("add_twin"), command=self.add_twin)
        m_edit.add_command(label=i18n.tr("set_parents"), command=self.open_set_parents_dialog)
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

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label=i18n.tr("relationship_calc"), command=self.open_relationship_calculator)
        m_tools.add_command(label=i18n.tr("plausibility_check"), command=self.open_plausibility_check)
        m_tools.add_command(label=i18n.tr("calendar"), command=self.open_calendar)
        menubar.add_cascade(label=i18n.tr("tools"), menu=m_tools)

        m_ai = tk.Menu(menubar, tearoff=0)
        m_ai.add_command(label=i18n.tr("ai_design"), command=self.open_ai_design_dialog)
        m_ai.add_command(label=i18n.tr("ai_quick_entry"), command=self.open_ai_quick_entry)
        m_ai.add_command(label=i18n.tr("ai_bio"), command=self.generate_ai_bio_for_selected)
        m_ai.add_command(label=i18n.tr("ai_chronicle"), command=self.open_chronicle_export_dialog)
        m_ai.add_separator()
        m_ai.add_command(label=i18n.tr("ai_settings"), command=self.open_ai_settings)
        menubar.add_cascade(label=i18n.tr("ai_menu"), menu=m_ai)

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
        self.layout_style_var.set(self._layout_label(self.layout_style_key))
        self._build_menu()
        self._build_ui()
        self._apply_ui_theme(get_theme(self.theme_name.get()))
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

    def _layout_label(self, key: str) -> str:
        table = LAYOUT_STYLES_EN if i18n.get_language() == "en" else LAYOUT_STYLES
        return table.get(key, LAYOUT_STYLES.get(key, key))

    def _layout_key_from_label(self, label: str) -> str:
        for k in LAYOUT_KEYS:
            if label in (k, LAYOUT_STYLES.get(k), LAYOUT_STYLES_EN.get(k)):
                return k
        return "classic"

    def _artwork_label(self, key: str) -> str:
        return i18n.tr(f"art_{key}")

    def _artwork_key_from_label(self, label: str) -> str | None:
        if label == i18n.tr("theme_default"):
            return None
        for k in ARTWORK_STYLES:
            if label in (k, self._artwork_label(k)):
                return k
        return None

    def _gender_label(self, key: str) -> str:
        return i18n.tr(f"gender_{key}")

    def _gender_key_from_label(self, label: str) -> str:
        for k in GENDER_KEYS:
            if self._gender_label(k) == label or k == label:
                return k
        return "d"

    def _relation_label(self, key: str) -> str:
        vis = RELATION_VISUALS.get(key) or RELATION_VISUALS["married"]
        return vis["label_en"] if i18n.get_language() == "en" else vis["label_de"]

    def _relation_key_from_label(self, label: str) -> str:
        for k in RELATION_TYPES:
            vis = RELATION_VISUALS.get(k, {})
            if label in (k, vis.get("label_de"), vis.get("label_en")):
                return k
        return "married"

    def _child_rel_label(self, key: str) -> str:
        return i18n.tr(f"child_rel_{key}")

    def _child_rel_key_from_label(self, label: str) -> str:
        for k in CHILD_RELATION_TYPES:
            if self._child_rel_label(k) == label or k == label:
                return k
        return "biological"

    def _person_picker_options(
        self, exclude_ids: set[str] | None = None, include_none: bool = False
    ) -> tuple[list[str], dict[str, str | None]]:
        excl = exclude_ids or set()
        labels: list[str] = []
        mapping: dict[str, str | None] = {}
        if include_none:
            none_lbl = i18n.tr("no_person_opt")
            labels.append(none_lbl)
            mapping[none_lbl] = None
        persons = sorted(self.tree.persons.values(), key=lambda x: x.full_name().lower())
        used: dict[str, int] = {}
        for person in persons:
            if person.id in excl:
                continue
            span = f" ({person.life_span()})" if person.life_span() else ""
            base = f"{person.full_name()}{span}"
            cnt = used.get(base, 0) + 1
            used[base] = cnt
            lbl = base if cnt == 1 else f"{base} [{person.id[:4]}]"
            labels.append(lbl)
            mapping[lbl] = person.id
        return labels, mapping

    def _build_ui(self) -> None:
        for w in self.winfo_children():
            if not isinstance(w, tk.Menu):
                w.destroy()
        self._tab_canvases = []
        self._deactivate_tab_wheel()

        # Zweizeilige, moderne Werkzeugleiste (passt auch bei 960 px Breite)
        tb_wrap = ttk.Frame(self, style="Toolbar.TFrame")
        tb_wrap.pack(side=tk.TOP, fill=tk.X)

        tb1 = ttk.Frame(tb_wrap, style="Toolbar.TFrame")
        tb1.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(6, 3))
        tb2 = ttk.Frame(tb_wrap, style="Toolbar.TFrame")
        tb2.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(0, 6))

        def btn(parent, key: str, cmd, style: str = "Toolbar.TButton") -> ttk.Button:
            b = ttk.Button(parent, text=i18n.tr(key), command=cmd, style=style)
            b.pack(side=tk.LEFT, padx=2)
            return b

        # Zeile 1: Datei + Personen + Drucken + KI
        btn(tb1, "new", self.new_tree)
        btn(tb1, "open", self.open_file)
        btn(tb1, "save", self.save_file)
        ttk.Separator(tb1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=2)
        btn(tb1, "add_person", self.add_person)
        btn(tb1, "add_partner", self.add_partner)
        btn(tb1, "add_child", self.add_child)
        btn(tb1, "add_parent", self.add_parent)
        btn(tb1, "delete", self.delete_selected)
        ttk.Separator(tb1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=2)
        btn(tb1, "search", self.open_search)
        btn(tb1, "calendar_btn", self.open_calendar)
        btn(tb1, "print_export", self.export_dialog, style="Accent.TButton")

        ai_mb = ttk.Menubutton(tb1, text=i18n.tr("ai_btn"))
        ai_tb_menu = tk.Menu(ai_mb, tearoff=0)
        ai_tb_menu.add_command(label=i18n.tr("ai_design"), command=self.open_ai_design_dialog)
        ai_tb_menu.add_command(label=i18n.tr("ai_quick_entry"), command=self.open_ai_quick_entry)
        ai_tb_menu.add_command(label=i18n.tr("ai_bio"), command=self.generate_ai_bio_for_selected)
        ai_tb_menu.add_command(label=i18n.tr("ai_chronicle"), command=self.open_chronicle_export_dialog)
        ai_tb_menu.add_separator()
        ai_tb_menu.add_command(label=i18n.tr("ai_settings"), command=self.open_ai_settings)
        ai_mb.configure(menu=ai_tb_menu)
        ai_mb.pack(side=tk.LEFT, padx=2)

        # Zeile 2: Design + KI-Design + Hintergrund + Layout + Ansicht + Zoom
        ttk.Label(tb2, text=i18n.tr("design"), style="Toolbar.TLabel").pack(side=tk.LEFT, padx=(2, 4))
        theme_box = ttk.Combobox(
            tb2, textvariable=self.theme_name, values=list(THEMES), state="readonly", width=14
        )
        theme_box.pack(side=tk.LEFT, padx=2)
        theme_box.bind("<<ComboboxSelected>>", lambda _e: self.apply_design())
        self._theme_box = theme_box
        btn(tb2, "ai_design_btn", self.open_ai_design_dialog)
        btn(tb2, "bg_color", self.choose_bg_color)
        btn(tb2, "bg_image", self.choose_bg_image)
        btn(tb2, "bg_reset", self.reset_bg)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=2)
        ttk.Label(tb2, text=i18n.tr("layout_label"), style="Toolbar.TLabel").pack(side=tk.LEFT, padx=(2, 4))
        layout_labels = [self._layout_label(k) for k in LAYOUT_KEYS]
        self.layout_style_var.set(self._layout_label(self.layout_style_key))
        layout_box = ttk.Combobox(
            tb2, textvariable=self.layout_style_var, state="readonly", width=22, values=layout_labels
        )
        layout_box.pack(side=tk.LEFT, padx=2)
        layout_box.bind("<<ComboboxSelected>>", self._on_layout_style_changed)
        self._layout_box = layout_box

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=2)
        ttk.Label(tb2, text=i18n.tr("view_label"), style="Toolbar.TLabel").pack(side=tk.LEFT, padx=(2, 4))
        view_labels = [self._view_label(k) for k in VIEW_KEYS]
        self.view_mode_var.set(self._view_label(self.view_mode_key))
        view_box = ttk.Combobox(
            tb2, textvariable=self.view_mode_var, state="readonly", width=19, values=view_labels
        )
        view_box.pack(side=tk.LEFT, padx=2)
        view_box.bind("<<ComboboxSelected>>", self._on_view_mode_changed)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=2)
        ttk.Button(
            tb2, text="−", width=3, style="Toolbar.TButton", command=lambda: self.zoom_step(1 / 1.15)
        ).pack(side=tk.LEFT, padx=1)
        ttk.Button(
            tb2, text="+", width=3, style="Toolbar.TButton", command=lambda: self.zoom_step(1.15)
        ).pack(side=tk.LEFT, padx=1)
        ttk.Button(
            tb2, text="100%", width=5, style="Toolbar.TButton", command=self.zoom_reset
        ).pack(side=tk.LEFT, padx=1)
        ttk.Button(
            tb2, text=i18n.tr("zoom_fit"), style="Toolbar.TButton", command=self.zoom_fit
        ).pack(side=tk.LEFT, padx=2)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=2)
        ttk.Checkbutton(
            tb2, text=i18n.tr("animations_toggle"), variable=self.animations_var
        ).pack(side=tk.LEFT, padx=2)

        ttk.Separator(self, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

        # Hauptbereich: Canvas + Scrollbars + Legende links, Editor rechts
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

        self.legend_canvas = tk.Canvas(canvas_wrap, height=30, highlightthickness=0)
        self.legend_canvas.grid(row=2, column=0, columnspan=2, sticky="ew")

        ttk.Separator(main, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y)

        self.editor = ttk.Frame(main, width=385, style="Sidebar.TFrame")
        self.editor.pack(side=tk.RIGHT, fill=tk.Y)
        self.editor.pack_propagate(False)
        self._build_editor()

        # Statusleiste
        status_bar = ttk.Frame(self, style="Status.TFrame")
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(status_bar, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)
        self.status = ttk.Label(
            status_bar, text=i18n.tr("ready"), anchor=tk.W, padding=(10, 4), style="Status.TLabel"
        )
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.zoom_label = ttk.Label(status_bar, text="100 %", padding=(10, 4), style="Status.TLabel")
        self.zoom_label.pack(side=tk.RIGHT)

    def _on_view_mode_changed(self, _event=None) -> None:
        self.view_mode_key = self._view_key_from_label(self.view_mode_var.get())
        self.redraw()

    def _on_layout_style_changed(self, _event=None) -> None:
        self.layout_style_key = self._layout_key_from_label(self.layout_style_var.get())
        self.redraw()

    def _build_editor(self) -> None:
        if hasattr(self, "_notebook") and self._notebook.winfo_exists():
            try:
                self._active_tab = self._notebook.index(self._notebook.select())
            except Exception:
                self._active_tab = 0

        for w in self.editor.winfo_children():
            w.destroy()
        self._tab_canvases = []
        self._deactivate_tab_wheel()
        self._vars = {}
        self._given_changed_var = None
        self._surname_diff_var = None
        self._notes_text = None
        self._fam_vars = []
        self._events_listbox = None
        self._docs_listbox = None
        self._given_entry = None

        theme = get_theme(self.theme_name.get())
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        header = ttk.Frame(self.editor, padding=(12, 10, 12, 6), style="Sidebar.TFrame")
        header.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(header, text=i18n.tr("edit_person"), style="Heading.TLabel").pack(anchor=tk.W)
        if p is not None:
            ttk.Label(header, text=p.full_name(), style="Muted.TLabel").pack(anchor=tk.W, pady=(2, 0))

        if p is None:
            ttk.Label(
                self.editor,
                text=i18n.tr("click_hint"),
                wraplength=340,
                padding=14,
                style="Muted.TLabel",
            ).pack(pady=12)
            return

        # Feste untere Aktionsleiste (immer sichtbar!)
        footer = ttk.Frame(self.editor, padding=(12, 8), style="Sidebar.TFrame")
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
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=4)
        self._notebook = nb

        tab_person = self._make_scrollable_tab(nb, i18n.tr("tab_person"))
        tab_family = self._make_scrollable_tab(nb, i18n.tr("tab_family"))
        tab_media = self._make_scrollable_tab(nb, i18n.tr("tab_media"))

        # --- Tab 1: Person ---
        def add_field(parent, label_key: str, key: str, value: str, row_idx: int) -> ttk.Entry:
            ttk.Label(parent, text=i18n.tr(label_key), style="Sidebar.TLabel").grid(
                row=row_idx, column=0, sticky="w", padx=8, pady=(6, 0)
            )
            var = tk.StringVar(value=value)
            ent = ttk.Entry(parent, textvariable=var)
            ent.grid(row=row_idx + 1, column=0, sticky="ew", padx=8, pady=(2, 2))
            ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())
            self._vars[key] = var
            return ent

        tab_person.columnconfigure(0, weight=1)
        # 1. Rufname / Vorname
        self._given_entry = add_field(tab_person, "given_names", "given_names", p.given_names, 0)
        # 2. Weitere Vornamen
        add_field(tab_person, "middle_names", "middle_names", getattr(p, "middle_names", ""), 2)

        # 3. Checkbox: Vorname wurde geändert -> dynamisches Feld Geburtsvorname
        init_birth_given = getattr(p, "birth_given_names", "").strip()
        self._given_changed_var = tk.BooleanVar(value=bool(init_birth_given))
        self._vars["birth_given_names"] = tk.StringVar(value=init_birth_given)

        birth_given_box = ttk.Frame(tab_person, style="Sidebar.TFrame")
        birth_given_box.columnconfigure(0, weight=1)
        ttk.Label(birth_given_box, text=i18n.tr("birth_given_names"), style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(2, 0)
        )
        bg_ent = ttk.Entry(birth_given_box, textvariable=self._vars["birth_given_names"])
        bg_ent.grid(row=1, column=0, sticky="ew", pady=(2, 2))
        bg_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        def toggle_birth_given() -> None:
            if self._given_changed_var and self._given_changed_var.get():
                birth_given_box.grid(row=5, column=0, sticky="ew", padx=(18, 8), pady=(0, 4))
                self._scroll_tab_to_widget(birth_given_box)
            else:
                birth_given_box.grid_remove()

        ttk.Checkbutton(
            tab_person,
            text=i18n.tr("given_name_changed"),
            variable=self._given_changed_var,
            command=toggle_birth_given,
        ).grid(row=4, column=0, sticky="w", padx=8, pady=(4, 2))
        toggle_birth_given()

        # 4. Geburtsname (Standard-Nachname) + Legacy-Kompatibilität
        if not p.birth_name.strip() and p.surname.strip():
            init_birth_name = p.surname.strip()
            init_surname_diff = False
            init_current_surname = ""
        else:
            init_birth_name = p.birth_name.strip()
            init_surname_diff = bool(
                p.surname.strip()
                and (not init_birth_name or p.surname.strip() != init_birth_name)
            )
            init_current_surname = p.surname.strip() if init_surname_diff else ""

        add_field(tab_person, "birth_name", "birth_name", init_birth_name, 6)

        # 5. Checkbox: Aktueller Familienname abweichend -> dynamisches Feld Aktueller Familienname
        self._surname_diff_var = tk.BooleanVar(value=init_surname_diff)
        self._vars["surname"] = tk.StringVar(value=init_current_surname)

        surname_box = ttk.Frame(tab_person, style="Sidebar.TFrame")
        surname_box.columnconfigure(0, weight=1)
        ttk.Label(surname_box, text=i18n.tr("surname"), style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(2, 0)
        )
        sn_ent = ttk.Entry(surname_box, textvariable=self._vars["surname"])
        sn_ent.grid(row=1, column=0, sticky="ew", pady=(2, 2))
        sn_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        def toggle_surname_diff() -> None:
            if self._surname_diff_var and self._surname_diff_var.get():
                surname_box.grid(row=9, column=0, sticky="ew", padx=(18, 8), pady=(0, 4))
                self._scroll_tab_to_widget(surname_box)
            else:
                surname_box.grid_remove()

        ttk.Checkbutton(
            tab_person,
            text=i18n.tr("surname_changed"),
            variable=self._surname_diff_var,
            command=toggle_surname_diff,
        ).grid(row=8, column=0, sticky="w", padx=8, pady=(4, 2))
        toggle_surname_diff()

        # Titel + Spitzname nebeneinander
        pair1 = ttk.Frame(tab_person, style="Sidebar.TFrame")
        pair1.grid(row=10, column=0, sticky="ew", padx=8, pady=(6, 2))
        pair1.columnconfigure(0, weight=1)
        pair1.columnconfigure(1, weight=2)
        ttk.Label(pair1, text=i18n.tr("title"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair1, text=i18n.tr("nickname"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["title"] = tk.StringVar(value=p.title)
        self._vars["nickname"] = tk.StringVar(value=p.nickname)
        ttk.Entry(pair1, textvariable=self._vars["title"]).grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Entry(pair1, textvariable=self._vars["nickname"]).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))

        # Geschlecht (lokalisiert)
        ttk.Label(tab_person, text=i18n.tr("gender"), style="Sidebar.TLabel").grid(
            row=11, column=0, sticky="w", padx=8, pady=(6, 0)
        )
        self._vars["gender"] = tk.StringVar(value=self._gender_label(p.gender))
        ttk.Combobox(
            tab_person,
            textvariable=self._vars["gender"],
            state="readonly",
            values=[self._gender_label(k) for k in GENDER_KEYS],
        ).grid(row=12, column=0, sticky="ew", padx=8, pady=(2, 2))

        # Geburt: Datum + Ort
        pair_b = ttk.Frame(tab_person, style="Sidebar.TFrame")
        pair_b.grid(row=13, column=0, sticky="ew", padx=8, pady=(6, 2))
        pair_b.columnconfigure(0, weight=1)
        pair_b.columnconfigure(1, weight=1)
        ttk.Label(pair_b, text=i18n.tr("birth_date"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair_b, text=i18n.tr("birth_place"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["birth_date"] = tk.StringVar(value=p.birth_date)
        self._vars["birth_place"] = tk.StringVar(value=p.birth_place)
        ttk.Entry(pair_b, textvariable=self._vars["birth_date"]).grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Entry(pair_b, textvariable=self._vars["birth_place"]).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))

        # Tod: Datum + Ort
        pair_d = ttk.Frame(tab_person, style="Sidebar.TFrame")
        pair_d.grid(row=14, column=0, sticky="ew", padx=8, pady=(6, 2))
        pair_d.columnconfigure(0, weight=1)
        pair_d.columnconfigure(1, weight=1)
        ttk.Label(pair_d, text=i18n.tr("death_date"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair_d, text=i18n.tr("death_place"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["death_date"] = tk.StringVar(value=p.death_date)
        self._vars["death_place"] = tk.StringVar(value=p.death_place)
        ttk.Entry(pair_d, textvariable=self._vars["death_date"]).grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Entry(pair_d, textvariable=self._vars["death_place"]).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))

        # Notizen (korrektes tk.Text ohne textvariable!)
        ttk.Label(tab_person, text=i18n.tr("notes"), style="Sidebar.TLabel").grid(
            row=15, column=0, sticky="w", padx=8, pady=(8, 0)
        )
        notes_frame = ttk.Frame(tab_person, style="Sidebar.TFrame")
        notes_frame.grid(row=16, column=0, sticky="ew", padx=8, pady=(2, 10))
        notes_frame.columnconfigure(0, weight=1)
        self._notes_text = tk.Text(notes_frame, height=5, wrap=tk.WORD, font=(UI_FONT, 9))
        self._notes_text.insert("1.0", p.notes)
        self._style_tk_text(self._notes_text, theme)
        notes_sb = ttk.Scrollbar(notes_frame, orient=tk.VERTICAL, command=self._notes_text.yview)
        self._notes_text.configure(yscrollcommand=notes_sb.set)
        self._notes_text.grid(row=0, column=0, sticky="ew")
        notes_sb.grid(row=0, column=1, sticky="ns")

        # --- Tab 2: Familie & Ereignisse ---
        tab_family.columnconfigure(0, weight=1)

        # Eltern-Bereich
        ttk.Label(tab_family, text=i18n.tr("parents"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(8, 3))
        parent_fams = self.tree.parent_families(p.id)
        if not parent_fams:
            ttk.Label(tab_family, text=i18n.tr("no_parents"), style="Muted.TLabel").pack(anchor=tk.W, padx=10, pady=2)
        else:
            for pfam in parent_fams:
                pnames = [
                    self.tree.persons[ppid].full_name()
                    for ppid in pfam.partner_ids
                    if ppid in self.tree.persons
                ]
                crel = pfam.child_relation(p.id)
                rel_lbl = self._relation_label(getattr(pfam, "relation_type", "married"))
                crel_lbl = self._child_rel_label(crel)
                summary = " & ".join(pnames) if pnames else "—"
                ttk.Label(
                    tab_family,
                    text=f"{summary}\n({crel_lbl} · {rel_lbl})",
                    wraplength=320,
                    style="Sidebar.TLabel",
                ).pack(anchor=tk.W, padx=10, pady=(1, 3))

        twins = self.tree.twins_of(p.id)
        if twins:
            twin_names = ", ".join(tp.full_name() for tp in twins)
            ttk.Label(
                tab_family,
                text=f"⋀ {twin_names}",
                wraplength=320,
                style="Muted.TLabel",
            ).pack(anchor=tk.W, padx=10, pady=(0, 3))

        parent_btns = ttk.Frame(tab_family, style="Sidebar.TFrame")
        parent_btns.pack(fill=tk.X, padx=8, pady=(3, 4))
        ttk.Button(
            parent_btns, text=i18n.tr("set_parents"), command=self.open_set_parents_dialog
        ).pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            parent_btns, text=i18n.tr("add_twin"), command=self.add_twin
        ).pack(fill=tk.X)

        ttk.Separator(tab_family, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=8, pady=8)

        # Partnerschaften / Ehen
        ttk.Label(tab_family, text=i18n.tr("families"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(2, 4))
        rel_link_btns = ttk.Frame(tab_family, style="Sidebar.TFrame")
        rel_link_btns.pack(fill=tk.X, padx=8, pady=(0, 6))
        ttk.Button(
            rel_link_btns,
            text=i18n.tr("add_another_partner"),
            command=lambda: self.add_partner(new_family=True),
        ).pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            rel_link_btns, text=i18n.tr("link_partner"), command=self.open_link_partner_dialog
        ).pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            rel_link_btns, text=i18n.tr("link_existing_child"), command=self.open_link_existing_child_dialog
        ).pack(fill=tk.X)

        fams = self.tree.partner_families(p.id)
        if not fams:
            ttk.Label(tab_family, text=i18n.tr("no_families"), style="Muted.TLabel").pack(anchor=tk.W, padx=10, pady=4)
        else:
            rel_values = [self._relation_label(k) for k in RELATION_TYPES]
            for idx, fam in enumerate(fams, start=1):
                others = [
                    self.tree.persons[oid].full_name()
                    for oid in fam.partner_ids
                    if oid != p.id and oid in self.tree.persons
                ]
                partner_name = " & ".join(others) if others else i18n.tr("single_parent_label")
                title_txt = i18n.tr("partnership_numbered").format(n=idx, name=partner_name)
                box = ttk.LabelFrame(tab_family, text=title_txt, padding=8)
                box.pack(fill=tk.X, padx=8, pady=5)
                box.columnconfigure(0, weight=1)
                box.columnconfigure(1, weight=1)

                fvars = {
                    "relation_type": tk.StringVar(
                        value=self._relation_label(getattr(fam, "relation_type", "married"))
                    ),
                    "marriage_date": tk.StringVar(value=fam.marriage_date),
                    "marriage_place": tk.StringVar(value=fam.marriage_place),
                    "divorce_date": tk.StringVar(value=fam.divorce_date),
                    "divorce_place": tk.StringVar(value=fam.divorce_place),
                    "marriage_verse": tk.StringVar(value=getattr(fam, "marriage_verse", "")),
                }
                self._fam_vars.append((fam.id, fvars))

                ttk.Label(box, text=i18n.tr("relation_type"), style="Sidebar.TLabel").grid(
                    row=0, column=0, columnspan=2, sticky="w"
                )
                ttk.Combobox(
                    box, textvariable=fvars["relation_type"], values=rel_values, state="readonly"
                ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 5))

                ttk.Label(box, text=i18n.tr("marriage_date"), style="Sidebar.TLabel").grid(row=2, column=0, sticky="w")
                ttk.Label(box, text=i18n.tr("marriage_place"), style="Sidebar.TLabel").grid(
                    row=2, column=1, sticky="w", padx=(6, 0)
                )
                ttk.Entry(box, textvariable=fvars["marriage_date"]).grid(row=3, column=0, sticky="ew", pady=(1, 0))
                ttk.Entry(box, textvariable=fvars["marriage_place"]).grid(
                    row=3, column=1, sticky="ew", padx=(6, 0), pady=(1, 0)
                )

                ttk.Label(box, text=i18n.tr("divorce_date"), style="Sidebar.TLabel").grid(
                    row=4, column=0, sticky="w", pady=(5, 0)
                )
                ttk.Label(box, text=i18n.tr("divorce_place"), style="Sidebar.TLabel").grid(
                    row=4, column=1, sticky="w", padx=(6, 0), pady=(5, 0)
                )
                ttk.Entry(box, textvariable=fvars["divorce_date"]).grid(row=5, column=0, sticky="ew", pady=(1, 0))
                ttk.Entry(box, textvariable=fvars["divorce_place"]).grid(
                    row=5, column=1, sticky="ew", padx=(6, 0), pady=(1, 0)
                )

                ttk.Label(box, text=i18n.tr("trauvers"), style="Sidebar.TLabel").grid(
                    row=6, column=0, columnspan=2, sticky="w", pady=(5, 0)
                )
                ttk.Entry(box, textvariable=fvars["marriage_verse"]).grid(
                    row=7, column=0, columnspan=2, sticky="ew", pady=(1, 0)
                )

                if fam.child_ids:
                    ordered_cids = (
                        self.tree.sorted_child_ids(fam)
                        if hasattr(self.tree, "sorted_child_ids")
                        else fam.child_ids
                    )
                    c_labels = []
                    for cid in ordered_cids:
                        cp = self.tree.persons.get(cid)
                        if cp:
                            crel = fam.child_relation(cid)
                            suffix = f" ({self._child_rel_label(crel)})" if crel != "biological" else ""
                            c_labels.append(cp.full_name() + suffix)
                    if c_labels:
                        ttk.Label(
                            box,
                            text=f"{i18n.tr('children_label')} " + ", ".join(c_labels),
                            style="Muted.TLabel",
                            wraplength=300,
                        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(6, 0))

                # Aktionsleiste pro Partnerschaft: + Kind & Zwillinge…
                fam_actions = ttk.Frame(box, style="Sidebar.TFrame")
                fam_actions.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(7, 0))
                ttk.Button(
                    fam_actions,
                    text=i18n.tr("add_child_short"),
                    command=lambda fid=fam.id: self.add_child(fam_id=fid),
                ).pack(side=tk.LEFT)
                if len(fam.child_ids) >= 2:
                    ttk.Button(
                        fam_actions,
                        text=i18n.tr("twins_btn"),
                        command=lambda fid=fam.id: self.open_twins_dialog(fid),
                    ).pack(side=tk.LEFT, padx=(6, 0))

        ttk.Separator(tab_family, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=8, pady=8)
        ttk.Label(tab_family, text=i18n.tr("events"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(0, 4))
        self._events_listbox = tk.Listbox(tab_family, height=7, font=(UI_FONT, 9))
        self._style_tk_listbox(self._events_listbox, theme)
        self._events_listbox.pack(fill=tk.X, padx=8, pady=(0, 5))
        for ev in p.events:
            parts = [ev.kind]
            if ev.date:
                parts.append(ev.date)
            if ev.place:
                parts.append(f"({ev.place})")
            if ev.note:
                parts.append(f"– {ev.note}")
            if getattr(ev, "verse", ""):
                parts.append("❝ Spruch")
            if getattr(ev, "images", None):
                parts.append(f"🖼 {len(ev.images)}")
            self._events_listbox.insert(tk.END, " ".join(parts))

        ev_btns = ttk.Frame(tab_family, style="Sidebar.TFrame")
        ev_btns.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(ev_btns, text=i18n.tr("add_event"), command=self.add_event).pack(side=tk.LEFT)
        ttk.Button(ev_btns, text=i18n.tr("edit_event"), command=self.edit_event).pack(side=tk.LEFT, padx=6)
        ttk.Button(ev_btns, text=i18n.tr("remove_event"), command=self.remove_event).pack(side=tk.LEFT, padx=6)

        # --- Tab 3: Foto & Dokumente ---
        ttk.Label(tab_media, text=i18n.tr("photo"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(8, 4))
        preview_frame = ttk.Frame(tab_media, style="Sidebar.TFrame")
        preview_frame.pack(fill=tk.X, padx=8, pady=4)
        self._editor_photo_ref = _load_tk_image(p.photo, 128, 128) if p.photo else None
        if self._editor_photo_ref is not None:
            ttk.Label(preview_frame, image=self._editor_photo_ref, relief=tk.SOLID, style="Sidebar.TLabel").pack(pady=4)
        else:
            ttk.Label(preview_frame, text=i18n.tr("no_photo"), style="Muted.TLabel").pack(pady=10)

        self._vars["photo"] = tk.StringVar(value=p.photo)
        ttk.Entry(tab_media, textvariable=self._vars["photo"]).pack(fill=tk.X, padx=8, pady=(0, 5))
        photo_btns = ttk.Frame(tab_media, style="Sidebar.TFrame")
        photo_btns.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(photo_btns, text=i18n.tr("choose_photo"), command=self.choose_photo).pack(side=tk.LEFT)
        ttk.Button(photo_btns, text=i18n.tr("clear_photo"), command=self.clear_photo).pack(side=tk.LEFT, padx=6)

        ttk.Separator(tab_media, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=8, pady=6)
        ttk.Label(tab_media, text=i18n.tr("documents"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(0, 4))
        self._docs_listbox = tk.Listbox(tab_media, height=7, font=(UI_FONT, 9))
        self._style_tk_listbox(self._docs_listbox, theme)
        self._docs_listbox.pack(fill=tk.X, padx=8, pady=(0, 5))
        for doc in p.documents:
            self._docs_listbox.insert(tk.END, os.path.basename(doc) or doc)
        self._docs_listbox.bind("<Double-Button-1>", lambda _e: self.open_selected_document())

        doc_btns = ttk.Frame(tab_media, style="Sidebar.TFrame")
        doc_btns.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(doc_btns, text=i18n.tr("add_document"), command=self.add_document).pack(side=tk.LEFT)
        ttk.Button(doc_btns, text=i18n.tr("open_document"), command=self.open_selected_document).pack(side=tk.LEFT, padx=4)
        ttk.Button(doc_btns, text=i18n.tr("remove_document"), command=self.remove_document).pack(side=tk.LEFT)

        if 0 <= self._active_tab < 3:
            nb.select(self._active_tab)

        self._refresh_tab_scrollregions()
        self.after_idle(self._refresh_tab_scrollregions)

    def _refresh_tab_scrollregions(self) -> None:
        for tc in list(self._tab_canvases):
            if tc.winfo_exists():
                try:
                    tc.update_idletasks()
                    bbox = tc.bbox("all")
                    if bbox:
                        tc.configure(scrollregion=bbox)
                except tk.TclError:
                    pass

    def _activate_tab_wheel(self, canvas: tk.Canvas) -> None:
        self._active_scroll_canvas = canvas
        self.bind_all("<MouseWheel>", self._on_tab_wheel)
        self.bind_all("<Button-4>", self._on_tab_wheel)
        self.bind_all("<Button-5>", self._on_tab_wheel)

    def _deactivate_tab_wheel(self, canvas: tk.Canvas | None = None) -> None:
        if canvas is not None and self._active_scroll_canvas is not canvas:
            return
        self._active_scroll_canvas = None
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            try:
                self.unbind_all(seq)
            except tk.TclError:
                pass

    def _widget_in_container(self, widget, container) -> bool:
        w = widget
        while w is not None:
            if w is container:
                return True
            w = getattr(w, "master", None)
        return False

    def _on_tab_wheel(self, event) -> str | None:
        widget = getattr(event, "widget", None)
        if widget is self.canvas:
            return None

        # Find owning tab canvas (prefer active hovered canvas, verify widget belongs to it)
        c = self._active_scroll_canvas
        if c is not None and c.winfo_exists():
            if widget is not None and not isinstance(widget, str):
                if not self._widget_in_container(widget, c.master):
                    c = None
        else:
            c = None

        if c is None and widget is not None and not isinstance(widget, str):
            for tc in list(self._tab_canvases):
                if tc.winfo_exists() and self._widget_in_container(widget, tc.master):
                    c = tc
                    break

        if c is None or not c.winfo_exists():
            return None

        # Do not hijack scrolling when hovering over a scrollable Text or Listbox with overflow
        if isinstance(widget, (tk.Text, tk.Listbox)):
            try:
                w_first, w_last = widget.yview()
                if (w_last - w_first) < 0.999:
                    return None
            except tk.TclError:
                pass

        # Only scroll when inner content is taller than the visible viewport
        bbox = c.bbox("all")
        if not bbox:
            return None
        c.configure(scrollregion=bbox)
        content_h = bbox[3] - bbox[1]
        view_h = c.winfo_height()
        if view_h <= 1 or content_h <= view_h:
            return None

        first, last = c.yview()
        if first <= 0.0 and last >= 1.0:
            return None

        num = getattr(event, "num", None)
        if num == 4:
            units = -3
        elif num == 5:
            units = 3
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return None
            if sys.platform == "darwin":
                units = -int(delta) if abs(delta) >= 1 else (-1 if delta > 0 else 1)
            else:
                steps = int(-delta / 120)
                if steps == 0:
                    steps = -1 if delta > 0 else 1
                units = steps * 3

        if units < 0 and first <= 0.0:
            return "break"
        if units > 0 and last >= 1.0:
            return "break"

        c.yview_scroll(units, "units")
        return "break"

    def _make_scrollable_tab(self, nb: ttk.Notebook, title: str) -> ttk.Frame:
        theme = get_theme(self.theme_name.get())
        pal = self._ui_palette(theme)
        outer = ttk.Frame(nb, style="Sidebar.TFrame")
        nb.add(outer, text=title)
        c = tk.Canvas(outer, highlightthickness=0, bg=str(pal["ui_surface"]), yscrollincrement=16)
        self._tab_canvases.append(c)
        sb = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=c.yview)
        inner = ttk.Frame(c, style="Sidebar.TFrame")
        win_id = c.create_window((0, 0), window=inner, anchor="nw")
        c.configure(yscrollcommand=sb.set)
        c.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        def _update_sr(_e=None) -> None:
            if c.winfo_exists():
                bbox = c.bbox("all")
                if bbox:
                    c.configure(scrollregion=bbox)

        inner.bind("<Configure>", _update_sr)
        c.bind("<Configure>", lambda e: (c.itemconfigure(win_id, width=e.width), _update_sr()))
        outer.bind("<Enter>", lambda _e, tc=c: self._activate_tab_wheel(tc))
        outer.bind("<Leave>", lambda _e, tc=c: self._deactivate_tab_wheel(tc))
        c.bind("<Enter>", lambda _e, tc=c: self._activate_tab_wheel(tc))
        c.after_idle(_update_sr)
        return inner

    def _scroll_tab_to_widget(self, widget) -> None:
        """Scrollt den aktiven Editor-Tab, damit das Widget (z. B. Checkbox-Inhalt) sichtbar wird."""
        try:
            widget.update_idletasks()
            wy = widget.winfo_y()
            for c in list(self._tab_canvases):
                if c.winfo_exists():
                    bbox = c.bbox("all")
                    if bbox and bbox[3] > bbox[1]:
                        c.yview_moveto(max(0.0, min(1.0, (wy - 60.0) / (bbox[3] - bbox[1]))))
                    break
        except tk.TclError:
            pass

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
        menu.add_command(label=i18n.tr("add_twin"), command=self.add_twin)
        menu.add_command(label=i18n.tr("set_parents"), command=self.open_set_parents_dialog)
        menu.add_separator()
        menu.add_command(label=i18n.tr("ctx_descendants"), command=lambda: self._set_view_mode("descendants"))
        menu.add_command(label=i18n.tr("ctx_ancestors"), command=lambda: self._set_view_mode("ancestors"))
        menu.add_command(label=i18n.tr("ctx_hourglass"), command=lambda: self._set_view_mode("hourglass"))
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
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        new_scale = max(0.25, min(3.0, self.scale * factor))
        actual = new_scale / max(self._applied_tree_scale, 1e-6)
        if abs(actual - 1.0) < 1e-4:
            return
        cx = self.canvas.canvasx(sx)
        cy = self.canvas.canvasy(sy)
        self.scale = new_scale
        self._applied_tree_scale = new_scale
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

    def _bundle_extract_dir(self, zip_path: str) -> Path:
        p = Path(zip_path)
        stem = p.name
        for suf in (".stammbaum.zip", ".zip"):
            if stem.lower().endswith(suf):
                stem = stem[: -len(suf)]
                break
        candidate = p.parent / f"{stem}_medien"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            return Path(tempfile.mkdtemp(prefix="stammbaum_bundle_"))

    def _load_from_path(self, path: str) -> None:
        try:
            lower = path.lower()
            if lower.endswith((".stammbaum.zip", ".zip")):
                extract_dir = self._bundle_extract_dir(path)
                tree, meta = import_bundle(path, extract_dir)
                self.tree = tree
                theme_val = meta.get("theme")
                if isinstance(theme_val, str) and theme_val in THEMES:
                    self.theme_name.set(theme_val)
                bg_col = meta.get("bg_color")
                if isinstance(bg_col, str) and bg_col:
                    self.bg_color.set(bg_col)
                else:
                    self.bg_color.set(get_theme(self.theme_name.get())["bg"])
                bg_img = meta.get("bg_image")
                self.bg_image = bg_img if (isinstance(bg_img, str) and bg_img and os.path.isfile(bg_img)) else None
            elif is_encrypted_file(path):
                pw = simpledialog.askstring("Kennwort", "Kennwort eingeben:", show="*")
                if pw is None:
                    return
                with open(path, "rb") as fh:
                    raw = decrypt_bytes(fh.read(), pw)
                self.tree = FamilyTree.from_dict(json.loads(raw.decode("utf-8")))
            elif lower.endswith((".ged", ".gedcom")):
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
            self._apply_ui_theme(get_theme(self.theme_name.get()))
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
                ("Stammbaum", "*.stammbaum.json *.stammbaum.zip *.stammbaum.enc *.enc *.ged *.gedcom *.json *.zip"),
                ("Alle Dateien", "*.*"),
            ],
        )
        if path:
            self._load_from_path(path)

    def export_bundle_file(self) -> None:
        self.apply_editor_safely()
        path = filedialog.asksaveasfilename(
            title=i18n.tr("export_bundle"),
            defaultextension=".stammbaum.zip",
            filetypes=[("Portables Medien-Paket", "*.stammbaum.zip"), ("ZIP-Archiv", "*.zip")],
        )
        if not path:
            return
        try:
            meta = {
                "theme": self.theme_name.get(),
                "bg_color": self.bg_color.get(),
                "app_version": __version__,
            }
            export_bundle(self.tree, path, bg_image=self.bg_image, metadata=meta)
            self.set_status(f"Medien-Paket exportiert: {os.path.basename(path)}")
            messagebox.showinfo(
                i18n.tr("export_bundle"),
                f"Portables Medien-Paket gespeichert:\n{path}",
            )
        except Exception as exc:
            messagebox.showerror("Fehler", f"Bundle-Export fehlgeschlagen:\n{exc}")

    def import_bundle_file(self) -> None:
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title=i18n.tr("import_bundle"),
            filetypes=[("Portables Medien-Paket", "*.stammbaum.zip *.zip"), ("Alle Dateien", "*.*")],
        )
        if path:
            self._load_from_path(path)

    def save_file(self) -> None:
        if self.current_file and not self.current_file.lower().endswith((".enc", ".zip")):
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
        theme = get_theme(self.theme_name.get())
        eff_motto = self._active_motto or theme.get("motto") or None
        export_svg(
            self.tree,
            path,
            view=self.view_mode_key,
            focus_id=self.selected_id if self.view_mode_key != "all" else None,
            theme_name=self.theme_name.get(),
            bg_color=self.bg_color.get(),
            layout_style=self.layout_style_key,
            motto=eff_motto,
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

    def add_partner(self, new_family: bool = False) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        default_gender = "f" if p.gender == "m" else ("m" if p.gender == "f" else "d")
        partner, _fam = self.tree.add_partner(
            p.id,
            Person(gender=default_gender, surname=p.effective_surname()),
            with_children=not new_family,
        )
        self.select_person(partner.id, center=True)

    def _choose_partnership_for_child(self, p: Person, fams: list) -> tuple[bool, str | None]:
        """Modaler Auswahldialog bei >= 2 Partnerschaften.

        Rückgabe: (confirmed, fam_id_or_None_for_single_parent).
        """
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("choose_partnership_title"))
        dlg.geometry("460x300")
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        ttk.Label(
            dlg,
            text=i18n.tr("choose_partnership_hint"),
            wraplength=420,
            padding=(14, 12, 14, 6),
        ).pack(anchor=tk.W)

        choice_var = tk.StringVar(value=fams[0].id)
        opts_frame = ttk.Frame(dlg, padding=(16, 4, 16, 6))
        opts_frame.pack(fill=tk.BOTH, expand=True)

        for idx, fam in enumerate(fams, start=1):
            others = [
                self.tree.persons[oid].full_name()
                for oid in fam.partner_ids
                if oid != p.id and oid in self.tree.persons
            ]
            partner_name = " & ".join(others) if others else i18n.tr("single_parent_label")
            rel_lbl = self._relation_label(getattr(fam, "relation_type", "married"))
            yr = fam.marriage_date.strip()
            meta = f"{rel_lbl} {yr}".strip() if yr else rel_lbl
            label = f"{i18n.tr('partnership_numbered').format(n=idx, name=partner_name)} ({meta})"
            ttk.Radiobutton(
                opts_frame, text=label, variable=choice_var, value=fam.id
            ).pack(anchor=tk.W, pady=3)

        ttk.Radiobutton(
            opts_frame,
            text=i18n.tr("single_parent_only"),
            variable=choice_var,
            value="__SINGLE__",
        ).pack(anchor=tk.W, pady=(6, 3))

        result: dict[str, object] = {"ok": False, "fam_id": None}

        def confirm() -> None:
            val = choice_var.get()
            result["ok"] = True
            result["fam_id"] = None if val == "__SINGLE__" else val
            dlg.destroy()

        btns = ttk.Frame(dlg, padding=(14, 10))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("apply"), command=confirm, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("cancel"), command=dlg.destroy).pack(
            side=tk.LEFT, expand=True, fill=tk.X
        )

        self.wait_window(dlg)
        return bool(result["ok"]), result["fam_id"]  # type: ignore[return-value]

    def add_child(self, fam_id: str | None = None) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()

        target_fam_id = fam_id
        force_single = False
        if target_fam_id is None:
            fams = self.tree.partner_families(p.id)
            if len(fams) >= 2:
                ok, chosen = self._choose_partnership_for_child(p, fams)
                if not ok:
                    return
                if chosen is None:
                    force_single = True
                else:
                    target_fam_id = chosen

        self._push_undo()
        child_obj = Person(birth_name=p.effective_surname())
        if force_single:
            new_fam = self.tree.add_family()
            new_fam.partner_ids = [p.id]
            target_fam_id = new_fam.id
        child, _fam = self.tree.add_child(p.id, child_obj, fam_id=target_fam_id)
        self.select_person(child.id, center=True)

    def add_twin(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        twin, _fam = self.tree.add_twin(p.id)
        self.select_person(twin.id, center=True)

    def open_twins_dialog(self, fam_id: str) -> None:
        fam = self.tree.families.get(fam_id)
        if fam is None or len(fam.child_ids) < 2:
            return
        self.apply_editor_safely()

        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("twins_dialog_title"))
        dlg.geometry("420x340")
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        ttk.Label(
            dlg,
            text=i18n.tr("twins_dialog_hint"),
            wraplength=390,
            padding=(14, 12, 14, 6),
        ).pack(anchor=tk.W)

        existing_groups = getattr(fam, "twin_groups", []) or []
        if existing_groups:
            grp_texts = []
            for grp in existing_groups:
                names = [
                    self.tree.persons[cid].full_name()
                    for cid in grp
                    if cid in self.tree.persons
                ]
                if names:
                    grp_texts.append("⋀ " + ", ".join(names))
            if grp_texts:
                ttk.Label(
                    dlg,
                    text=f"{i18n.tr('twins_current')} " + " · ".join(grp_texts),
                    wraplength=390,
                    padding=(14, 0, 14, 6),
                ).pack(anchor=tk.W)

        first_group_set = set(existing_groups[0]) if existing_groups else set()
        checks_frame = ttk.Frame(dlg, padding=(16, 4, 16, 6), style="Sidebar.TFrame")
        checks_frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=4)

        child_vars: list[tuple[str, tk.BooleanVar]] = []
        for cid in fam.child_ids:
            cp = self.tree.persons.get(cid)
            if not cp:
                continue
            var = tk.BooleanVar(value=(cid in first_group_set))
            child_vars.append((cid, var))
            span = f" ({cp.life_span()})" if cp.birth_date else ""
            ttk.Checkbutton(
                checks_frame,
                text=f"{cp.full_name()}{span}",
                variable=var,
            ).pack(anchor=tk.W, pady=2)

        def do_mark() -> None:
            chosen = [cid for cid, var in child_vars if var.get()]
            if len(chosen) < 2:
                messagebox.showwarning("Hinweis", i18n.tr("twins_min_two"), parent=dlg)
                return
            self._push_undo()
            self.tree.set_twin_group(fam.id, chosen)
            dlg.destroy()
            self._build_editor()
            self.redraw(apply_first=False)

        def do_clear() -> None:
            chosen = [cid for cid, var in child_vars if var.get()]
            targets = chosen if chosen else [cid for cid, _ in child_vars]
            self._push_undo()
            for cid in targets:
                self.tree.remove_from_twins(cid)
            dlg.destroy()
            self._build_editor()
            self.redraw(apply_first=False)

        btns = ttk.Frame(dlg, padding=(14, 10))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("twins_mark_btn"), command=do_mark, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("twins_clear_btn"), command=do_clear).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("cancel"), command=dlg.destroy).pack(side=tk.LEFT)

    def add_parent(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        self._push_undo()
        existing = self.tree.parents(p.id)
        default_gender = "f" if any(ep.gender == "m" for ep in existing) else "m"
        parent, _fam = self.tree.add_parent(
            p.id, Person(gender=default_gender, birth_name=p.birth_name or p.surname)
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
        self._open_event_dialog(None)

    def edit_event(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not p.events:
            return
        idx = self._events_listbox.curselection()[0] if (self._events_listbox and self._events_listbox.curselection()) else len(p.events) - 1
        self._open_event_dialog(idx)

    def _open_event_dialog(self, existing_idx: int | None) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p:
            return
        existing = p.events[existing_idx] if existing_idx is not None and existing_idx < len(p.events) else None
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("edit_event") if existing is not None else i18n.tr("add_event"))
        dlg.geometry("430x430")
        dlg.minsize(380, 380)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        kind_var = tk.StringVar(value=existing.kind if existing else "Hochzeit")
        date_var = tk.StringVar(value=existing.date if existing else "")
        place_var = tk.StringVar(value=existing.place if existing else "")
        note_var = tk.StringVar(value=existing.note if existing else "")
        verse_var = tk.StringVar(value=existing.verse if existing else "")
        images: list[str] = list(existing.images) if existing else []

        pad = {"padx": 12, "pady": (6, 0)}
        ttk.Label(dlg, text="Art:").pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=kind_var, values=EVENT_KINDS).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Datum (z. B. 12.06.1975):").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=date_var).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Ort:").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=place_var).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text="Notiz:").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=note_var).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text=i18n.tr("event_verse"), style="Muted.TLabel", wraplength=400).pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=verse_var).pack(fill=tk.X, padx=12)

        ttk.Label(dlg, text=i18n.tr("event_images"), style="Muted.TLabel").pack(anchor=tk.W, **pad)
        img_list = tk.Listbox(dlg, height=3, font=(UI_FONT, 9))
        self._style_tk_listbox(img_list, get_theme(self.theme_name.get()))
        img_list.pack(fill=tk.X, padx=12)

        def refresh_imgs() -> None:
            img_list.delete(0, tk.END)
            for path in images:
                img_list.insert(tk.END, os.path.basename(path) if path else "?")

        def add_imgs() -> None:
            exts = PHOTO_EXTS_ALL if HAS_PILLOW else PHOTO_EXTS_TK
            pattern = " ".join("*" + e for e in exts)
            paths = filedialog.askopenfilenames(
                title=i18n.tr("add_images"),
                filetypes=[("Bilder", pattern), ("Alle Dateien", "*.*")],
                parent=dlg,
            )
            for path in paths:
                if path and path not in images:
                    images.append(path)
            refresh_imgs()

        def remove_img() -> None:
            sel = img_list.curselection()
            if sel:
                images.pop(sel[0])
                refresh_imgs()

        img_btns = ttk.Frame(dlg, style="Sidebar.TFrame")
        img_btns.pack(fill=tk.X, padx=12, pady=(2, 4))
        ttk.Button(img_btns, text=i18n.tr("add_images"), command=add_imgs).pack(side=tk.LEFT)
        ttk.Button(img_btns, text=i18n.tr("remove_image"), command=remove_img).pack(side=tk.LEFT, padx=6)
        refresh_imgs()

        def save_ev() -> None:
            k = kind_var.get().strip() or "Sonstiges"
            self.apply_editor_safely()
            self._push_undo()
            ev = Event(
                kind=k,
                date=date_var.get().strip(),
                place=place_var.get().strip(),
                note=note_var.get().strip(),
                verse=verse_var.get().strip(),
                images=list(images),
            )
            if existing is not None and existing_idx is not None and existing_idx < len(p.events):
                p.events[existing_idx] = ev
            else:
                p.events.append(ev)
            dlg.destroy()
            self._build_editor()

        ttk.Button(dlg, text="OK", command=save_ev, style="Accent.TButton").pack(pady=12)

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
        if "middle_names" in v:
            p.middle_names = v["middle_names"].get().strip()
        if self._given_changed_var is not None and not self._given_changed_var.get():
            p.birth_given_names = ""
        elif "birth_given_names" in v:
            p.birth_given_names = v["birth_given_names"].get().strip()

        p.birth_name = v["birth_name"].get().strip()
        if self._surname_diff_var is not None and not self._surname_diff_var.get():
            p.surname = ""
        else:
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
                if "relation_type" in fvars:
                    rel_key = self._relation_key_from_label(fvars["relation_type"].get())
                    self.tree.set_family_relation(fam.id, rel_key)
                fam.marriage_date = fvars["marriage_date"].get().strip()
                fam.marriage_place = fvars["marriage_place"].get().strip()
                fam.divorce_date = fvars["divorce_date"].get().strip()
                fam.divorce_place = fvars["divorce_place"].get().strip()
                if "marriage_verse" in fvars:
                    fam.marriage_verse = fvars["marriage_verse"].get().strip()

        self.redraw(apply_first=False)

    def apply_editor_safely(self) -> None:
        try:
            self.apply_editor()
        except Exception:
            pass

    # ---------------------------------------------------------- Flexible Beziehungen
    def open_set_parents_dialog(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()

        dlg = tk.Toplevel(self)
        dlg.title(f"{i18n.tr('set_parents')} – {p.full_name()}")
        dlg.geometry("430x320")
        dlg.transient(self)
        dlg.grab_set()

        labels, mapping = self._person_picker_options(exclude_ids={p.id}, include_none=True)
        rev_map = {pid: lbl for lbl, pid in mapping.items()}
        none_lbl = i18n.tr("no_person_opt")

        cur_pfams = self.tree.parent_families(p.id)
        cur_p1: str | None = None
        cur_p2: str | None = None
        cur_rel = "unmarried"
        cur_crel = "biological"
        if cur_pfams:
            pf = cur_pfams[0]
            if len(pf.partner_ids) >= 1 and pf.partner_ids[0] in self.tree.persons:
                cur_p1 = pf.partner_ids[0]
            if len(pf.partner_ids) >= 2 and pf.partner_ids[1] in self.tree.persons:
                cur_p2 = pf.partner_ids[1]
            cur_rel = getattr(pf, "relation_type", "married") or "married"
            cur_crel = pf.child_relation(p.id)

        p1_var = tk.StringVar(value=rev_map.get(cur_p1, none_lbl))
        p2_var = tk.StringVar(value=rev_map.get(cur_p2, none_lbl))
        rel_values = [self._relation_label(k) for k in RELATION_TYPES]
        rel_var = tk.StringVar(value=self._relation_label(cur_rel))
        crel_values = [self._child_rel_label(k) for k in CHILD_RELATION_TYPES]
        crel_var = tk.StringVar(value=self._child_rel_label(cur_crel))

        pad = {"padx": 14, "pady": (8, 0)}
        ttk.Label(dlg, text=i18n.tr("parent_1")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=p1_var, values=labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("parent_2")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=p2_var, values=labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("relation_type")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=rel_var, values=rel_values, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("child_relation")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=crel_var, values=crel_values, state="readonly").pack(fill=tk.X, padx=14)

        def save_parents() -> None:
            pid1 = mapping.get(p1_var.get())
            pid2 = mapping.get(p2_var.get())
            if pid1 and pid2 and pid1 == pid2:
                messagebox.showwarning("Hinweis", "Bitte zwei unterschiedliche Personen auswählen.", parent=dlg)
                return
            rel_key = self._relation_key_from_label(rel_var.get())
            crel_key = self._child_rel_key_from_label(crel_var.get())
            self._push_undo()
            self.tree.set_parents_for_child(p.id, pid1, pid2, relation_type=rel_key, child_relation=crel_key)
            dlg.destroy()
            self._build_editor()
            self.redraw(apply_first=False)

        btns = ttk.Frame(dlg, padding=(14, 14))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("apply"), command=save_parents, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT, expand=True, fill=tk.X)

    def open_link_partner_dialog(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        labels, mapping = self._person_picker_options(exclude_ids={p.id}, include_none=False)
        if not labels:
            messagebox.showinfo("Hinweis", "Keine weiteren Personen im Stammbaum vorhanden.")
            return

        dlg = tk.Toplevel(self)
        dlg.title(f"{i18n.tr('link_partner')} – {p.full_name()}")
        dlg.geometry("410x210")
        dlg.transient(self)
        dlg.grab_set()

        partner_var = tk.StringVar(value=labels[0])
        rel_values = [self._relation_label(k) for k in RELATION_TYPES]
        rel_var = tk.StringVar(value=self._relation_label("married"))

        pad = {"padx": 14, "pady": (10, 0)}
        ttk.Label(dlg, text="Partner auswählen:").pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=partner_var, values=labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("relation_type")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=rel_var, values=rel_values, state="readonly").pack(fill=tk.X, padx=14)

        def do_link() -> None:
            pid2 = mapping.get(partner_var.get())
            if not pid2:
                return
            rel_key = self._relation_key_from_label(rel_var.get())
            self._push_undo()
            self.tree.link_partners(p.id, pid2, relation_type=rel_key)
            dlg.destroy()
            self._build_editor()
            self.redraw(apply_first=False)

        btns = ttk.Frame(dlg, padding=(14, 14))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("apply"), command=do_link, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT, expand=True, fill=tk.X)

    def open_link_existing_child_dialog(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        labels, mapping = self._person_picker_options(exclude_ids={p.id}, include_none=False)
        if not labels:
            messagebox.showinfo("Hinweis", "Keine weiteren Personen im Stammbaum vorhanden.")
            return

        dlg = tk.Toplevel(self)
        dlg.title(f"{i18n.tr('link_existing_child')} – {p.full_name()}")
        dlg.geometry("430x260")
        dlg.transient(self)
        dlg.grab_set()

        fams = self.tree.partner_families(p.id)
        fam_labels: list[str] = []
        fam_map: dict[str, str | None] = {}
        for fam in fams:
            others = [
                self.tree.persons[oid].full_name()
                for oid in fam.partner_ids
                if oid != p.id and oid in self.tree.persons
            ]
            lbl = f"{p.full_name()} & {' & '.join(others)}" if others else f"{p.full_name()} (Einzel-Elternteil)"
            fam_labels.append(lbl)
            fam_map[lbl] = fam.id
        new_single_lbl = f"{p.full_name()} (neue Einzel-Familie)"
        if not fam_labels:
            fam_labels.append(new_single_lbl)
            fam_map[new_single_lbl] = None

        fam_var = tk.StringVar(value=fam_labels[0])
        child_var = tk.StringVar(value=labels[0])
        crel_values = [self._child_rel_label(k) for k in CHILD_RELATION_TYPES]
        crel_var = tk.StringVar(value=self._child_rel_label("biological"))

        pad = {"padx": 14, "pady": (8, 0)}
        ttk.Label(dlg, text="Familie / Partnerschaft:").pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=fam_var, values=fam_labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text="Vorhandenes Kind:").pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=child_var, values=labels, state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("child_relation")).pack(anchor=tk.W, **pad)
        ttk.Combobox(dlg, textvariable=crel_var, values=crel_values, state="readonly").pack(fill=tk.X, padx=14)

        def do_assign() -> None:
            cid = mapping.get(child_var.get())
            if not cid:
                return
            crel_key = self._child_rel_key_from_label(crel_var.get())
            fid = fam_map.get(fam_var.get())
            self._push_undo()
            if fid is None:
                fam = self.tree.add_family()
                fam.partner_ids = [p.id]
                fid = fam.id
            self.tree.link_existing_child(fid, cid, child_relation=crel_key)
            dlg.destroy()
            self._build_editor()
            self.redraw(apply_first=False)

        btns = ttk.Frame(dlg, padding=(14, 14))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("apply"), command=do_assign, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT, expand=True, fill=tk.X)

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

    # ---------------------------------------------------------- Analyse-Werkzeuge
    def open_relationship_calculator(self) -> None:
        self.apply_editor_safely()
        labels, mapping = self._person_picker_options(include_none=False)
        if len(labels) < 2:
            messagebox.showinfo(i18n.tr("relationship_calc"), "Mindestens zwei Personen im Stammbaum erforderlich.")
            return

        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("relationship_calc"))
        dlg.geometry("500x400")
        dlg.transient(self)

        rev_map = {pid: lbl for lbl, pid in mapping.items()}
        default_a = rev_map.get(self.selected_id, labels[0]) if self.selected_id else labels[0]
        default_b = labels[1] if labels[0] == default_a else labels[0]

        p1_var = tk.StringVar(value=default_a)
        p2_var = tk.StringVar(value=default_b)

        top = ttk.Frame(dlg, padding=12)
        top.pack(fill=tk.X)
        ttk.Label(top, text="Person A:").pack(anchor=tk.W)
        ttk.Combobox(top, textvariable=p1_var, values=labels, state="readonly").pack(fill=tk.X, pady=(2, 6))
        ttk.Label(top, text="Person B:").pack(anchor=tk.W)
        ttk.Combobox(top, textvariable=p2_var, values=labels, state="readonly").pack(fill=tk.X, pady=(2, 8))

        result_lbl = ttk.Label(top, text="", font=("TkDefaultFont", 11, "bold"), wraplength=460)
        detail_lbl = ttk.Label(top, text="", foreground="#555555", wraplength=460)

        path_frame = ttk.LabelFrame(dlg, text="Verbindungspfad (Doppelklick zum Springen)", padding=8)
        path_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        path_lst = tk.Listbox(path_frame)
        path_sb = ttk.Scrollbar(path_frame, orient=tk.VERTICAL, command=path_lst.yview)
        path_lst.configure(yscrollcommand=path_sb.set)
        path_lst.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        path_sb.pack(side=tk.RIGHT, fill=tk.Y)

        path_ids: list[str] = []

        def calculate() -> None:
            pid1 = mapping.get(p1_var.get())
            pid2 = mapping.get(p2_var.get())
            if not pid1 or not pid2:
                return
            res = find_relationship(self.tree, pid1, pid2)
            result_lbl.configure(text=res.get("label", "—"))
            detail_lbl.configure(text=res.get("detail", ""))
            path_lst.delete(0, tk.END)
            path_ids.clear()
            for idx, pid in enumerate(res.get("path", []), start=1):
                person = self.tree.get_person(pid)
                if person:
                    path_ids.append(pid)
                    path_lst.insert(tk.END, f"{idx}. {person.full_name()}  {person.life_span()}")

        def jump_path(_event=None) -> None:
            sel = path_lst.curselection()
            if sel and sel[0] < len(path_ids):
                self.select_person(path_ids[sel[0]], center=True)

        path_lst.bind("<Double-Button-1>", jump_path)
        ttk.Button(top, text="Verwandtschaft berechnen", command=calculate, style="Accent.TButton").pack(fill=tk.X, pady=(0, 8))
        result_lbl.pack(anchor=tk.W)
        detail_lbl.pack(anchor=tk.W, pady=(2, 0))
        calculate()

    def open_plausibility_check(self) -> None:
        self.apply_editor_safely()
        issues = check_plausibility(self.tree)

        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("plausibility_check"))
        dlg.geometry("640x440")
        dlg.transient(self)

        header = ttk.Frame(dlg, padding=(12, 10, 12, 6))
        header.pack(fill=tk.X)
        errs = sum(1 for i in issues if i.get("severity") == "error")
        warns = sum(1 for i in issues if i.get("severity") == "warning")
        infos = sum(1 for i in issues if i.get("severity") == "info")
        summary = (
            f"Gefunden: {errs} Fehler · {warns} Warnungen · {infos} Hinweise (Doppelklick springt zur Person)"
            if issues
            else "Keine Auffälligkeiten gefunden – der Stammbaum wirkt plausibel!"
        )
        ttk.Label(header, text=summary, font=("TkDefaultFont", 9, "bold")).pack(anchor=tk.W)

        frame = ttk.Frame(dlg, padding=(12, 0, 12, 12))
        frame.pack(fill=tk.BOTH, expand=True)
        lst = tk.Listbox(frame)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=lst.yview)
        lst.configure(yscrollcommand=sb.set)
        lst.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        sev_meta = {
            "error": ("[FEHLER]", "#b02a2a"),
            "warning": ("[WARNUNG]", "#9c6500"),
            "info": ("[INFO]", "#2b5b84"),
        }
        for item in issues:
            tag, fg = sev_meta.get(item.get("severity", "info"), ("[INFO]", "#333333"))
            lst.insert(tk.END, f"{tag}  {item.get('message', '')}")
            lst.itemconfig(tk.END, {"fg": fg})

        def jump_issue(_event=None) -> None:
            sel = lst.curselection()
            if not sel or sel[0] >= len(issues):
                return
            pids = issues[sel[0]].get("person_ids") or []
            if pids and pids[0] in self.tree.persons:
                self.select_person(pids[0], center=True)

        lst.bind("<Double-Button-1>", jump_issue)

    def open_calendar(self) -> tk.Toplevel:
        self.apply_editor_safely()
        theme = get_theme(self.theme_name.get())
        pal = self._ui_palette(theme)
        mono_font = ("Consolas" if sys.platform == "win32" else "TkFixedFont", 9)

        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("calendar_dialog_title"))
        dlg.geometry("640x560")
        dlg.minsize(560, 460)
        dlg.transient(self)

        include_deceased_var = tk.BooleanVar(value=False)

        # Bottom Action Bar (always visible)
        bottom_wrap = ttk.Frame(dlg, padding=(12, 6, 12, 10))
        bottom_wrap.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(bottom_wrap, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 8))
        action_bar = ttk.Frame(bottom_wrap)
        action_bar.pack(fill=tk.X)

        def export_html_calendar() -> None:
            path = filedialog.asksaveasfilename(
                parent=dlg,
                title=i18n.tr("cal_export_html"),
                defaultextension=".html",
                initialfile="geburtstagskalender.html",
                filetypes=[("HTML", "*.html"), ("Alle Dateien", "*.*")],
            )
            if not path:
                return
            try:
                out_path = _analysis.export_birthday_calendar_html(
                    self.tree,
                    path,
                    theme_name=self.theme_name.get(),
                    include_deceased=include_deceased_var.get(),
                    include_anniversaries=True,
                    title=i18n.tr("cal_html_title"),
                )
                if messagebox.askyesno(
                    i18n.tr("cal_export_success"),
                    i18n.tr("cal_html_saved_open").format(path=out_path),
                    parent=dlg,
                ):
                    try:
                        _open_with_os(str(out_path))
                    except Exception:
                        pass
            except Exception as exc:
                messagebox.showerror(i18n.tr("cal_export_failed"), str(exc), parent=dlg)

        def export_ics_calendar() -> None:
            path = filedialog.asksaveasfilename(
                parent=dlg,
                title=i18n.tr("cal_export_ics"),
                defaultextension=".ics",
                initialfile="geburtstage.ics",
                filetypes=[("iCalendar (*.ics)", "*.ics"), ("Alle Dateien", "*.*")],
            )
            if not path:
                return
            try:
                out_path = _analysis.export_birthdays_ics(
                    self.tree,
                    path,
                    include_deceased=include_deceased_var.get(),
                    include_anniversaries=True,
                )
                messagebox.showinfo(
                    i18n.tr("cal_export_success"),
                    i18n.tr("cal_ics_saved").format(path=out_path),
                    parent=dlg,
                )
            except Exception as exc:
                messagebox.showerror(i18n.tr("cal_export_failed"), str(exc), parent=dlg)

        ttk.Button(
            action_bar,
            text=i18n.tr("cal_export_html"),
            command=export_html_calendar,
            style="Accent.TButton",
        ).pack(side=tk.LEFT)
        ttk.Button(
            action_bar,
            text=i18n.tr("cal_export_ics"),
            command=export_ics_calendar,
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(
            action_bar,
            text=i18n.tr("close"),
            command=dlg.destroy,
        ).pack(side=tk.RIGHT)

        # Notebook with 2 tabs
        nb = ttk.Notebook(dlg)
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=(10, 4))

        # --- Tab 1: Nächste Geburtstage & Jubiläen ---
        tab_upcoming = ttk.Frame(nb, padding=(10, 10, 10, 10))
        nb.add(tab_upcoming, text=i18n.tr("cal_tab_upcoming"))

        entries = upcoming_calendar(self.tree, limit=60)
        ttk.Label(
            tab_upcoming,
            text=i18n.tr("cal_upcoming_header").format(n=len(entries)),
            style="Section.TLabel",
        ).pack(anchor=tk.W, pady=(0, 6))

        up_frame = ttk.Frame(tab_upcoming)
        up_frame.pack(fill=tk.BOTH, expand=True)
        lst_up = tk.Listbox(up_frame, font=mono_font)
        self._style_tk_listbox(lst_up, theme)
        sb_up = ttk.Scrollbar(up_frame, orient=tk.VERTICAL, command=lst_up.yview)
        lst_up.configure(yscrollcommand=sb_up.set)
        lst_up.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb_up.pack(side=tk.RIGHT, fill=tk.Y)

        if not entries:
            lst_up.insert(tk.END, i18n.tr("cal_no_upcoming"))
        else:
            for item in entries:
                days = item["days_until"]
                if days == 0:
                    when = i18n.tr("cal_today")
                elif days == 1:
                    when = i18n.tr("cal_in_one_day")
                else:
                    when = i18n.tr("cal_in_days").format(n=days)
                icon = "🎂" if item["kind"] == "birthday" else "💍"
                sub = f" – {item['subtitle']}" if item.get("subtitle") else ""
                lst_up.insert(tk.END, f"{item['next_date']} ({when:>12})  {icon} {item['title']}{sub}")

        def jump_upcoming(_event=None) -> None:
            sel = lst_up.curselection()
            if not sel or sel[0] >= len(entries):
                return
            pids = entries[sel[0]].get("person_ids") or []
            if pids and pids[0] in self.tree.persons:
                self.select_person(pids[0], center=True)

        lst_up.bind("<Double-Button-1>", jump_upcoming)

        # --- Tab 2: Jahres-Geburtstagsliste (Januar – Dezember) ---
        tab_yearly = ttk.Frame(nb, padding=(10, 10, 10, 10))
        nb.add(tab_yearly, text=i18n.tr("cal_tab_yearly"))

        yr_top = ttk.Frame(tab_yearly)
        yr_top.pack(fill=tk.X, pady=(0, 6))
        yr_count_lbl = ttk.Label(yr_top, text="", style="Muted.TLabel")

        yr_frame = ttk.Frame(tab_yearly)
        yr_frame.pack(fill=tk.BOTH, expand=True)
        lst_yr = tk.Listbox(yr_frame, font=mono_font)
        self._style_tk_listbox(lst_yr, theme)
        sb_yr = ttk.Scrollbar(yr_frame, orient=tk.VERTICAL, command=lst_yr.yview)
        lst_yr.configure(yscrollcommand=sb_yr.set)
        lst_yr.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb_yr.pack(side=tk.RIGHT, fill=tk.Y)

        yearly_row_pids: list[str | None] = []

        def refresh_yearly() -> None:
            lst_yr.delete(0, tk.END)
            yearly_row_pids.clear()
            months = (
                _analysis.monthly_birthday_list(
                    self.tree, include_deceased=include_deceased_var.get()
                )
                if hasattr(_analysis, "monthly_birthday_list")
                else []
            )
            total = sum(len(m.get("entries") or []) for m in months)
            yr_count_lbl.configure(text=i18n.tr("cal_yearly_count").format(n=total))
            if total == 0:
                lst_yr.insert(tk.END, i18n.tr("cal_no_birthdays"))
                yearly_row_pids.append(None)
                return

            first_month = True
            for m in months:
                m_entries = m.get("entries") or []
                if not m_entries:
                    continue
                if not first_month:
                    lst_yr.insert(tk.END, "")
                    yearly_row_pids.append(None)
                first_month = False
                header_line = f"━━ {m['month_name']} ({len(m_entries)}) ━━"
                lst_yr.insert(tk.END, header_line)
                lst_yr.itemconfig(tk.END, fg=str(pal["ui_accent"]))
                yearly_row_pids.append(None)

                for e in m_entries:
                    day_str = f"{int(e['day']):02d}.{int(e['month']):02d}."
                    deceased = bool(e.get("deceased"))
                    icon = "🕯" if deceased else "🎂"
                    details: list[str] = []
                    if e.get("birth_date"):
                        details.append(f"* {e['birth_date']}")
                    if deceased and e.get("death_date"):
                        details.append(f"† {e['death_date']}")
                    elif not deceased and e.get("age") is not None:
                        details.append(i18n.tr("cal_age_short").format(age=e["age"]))
                    detail_str = f"  ({' · '.join(details)})" if details else ""
                    lst_yr.insert(tk.END, f"  {day_str}  {icon} {e['name']}{detail_str}")
                    if deceased:
                        lst_yr.itemconfig(tk.END, fg=str(pal["ui_muted"]))
                    yearly_row_pids.append(e.get("person_id"))

        ttk.Checkbutton(
            yr_top,
            text=i18n.tr("cal_include_deceased"),
            variable=include_deceased_var,
            command=refresh_yearly,
        ).pack(side=tk.LEFT)
        yr_count_lbl.pack(side=tk.RIGHT)

        def jump_yearly(_event=None) -> None:
            sel = lst_yr.curselection()
            if not sel or sel[0] >= len(yearly_row_pids):
                return
            pid = yearly_row_pids[sel[0]]
            if pid and pid in self.tree.persons:
                self.select_person(pid, center=True)

        lst_yr.bind("<Double-Button-1>", jump_yearly)
        refresh_yearly()

        return dlg

    # ---------------------------------------------------------- KI-Assistent
    def open_ai_settings(self) -> None:
        cfg = load_ai_config()

        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("ai_settings"))
        dlg.geometry("500x360")
        dlg.transient(self)
        dlg.grab_set()

        provider_keys = list(PROVIDERS.keys())
        prov_labels = [PROVIDERS[k]["label"] for k in provider_keys]
        label_to_key = {PROVIDERS[k]["label"]: k for k in provider_keys}
        cur_prov = cfg.effective_provider()

        prov_var = tk.StringVar(value=PROVIDERS[cur_prov]["label"])
        key_var = tk.StringVar(value=cfg.api_key)
        base_var = tk.StringVar(value=cfg.base_url)
        model_var = tk.StringVar(value=cfg.model)
        show_key_var = tk.BooleanVar(value=False)

        pad = {"padx": 14, "pady": (8, 0)}
        ttk.Label(dlg, text="KI-Anbieter:").pack(anchor=tk.W, **pad)
        prov_cb = ttk.Combobox(dlg, textvariable=prov_var, values=prov_labels, state="readonly")
        prov_cb.pack(fill=tk.X, padx=14)

        hint_lbl = ttk.Label(dlg, text="", foreground="#666666", wraplength=460)
        hint_lbl.pack(anchor=tk.W, padx=14, pady=(2, 0))

        ttk.Label(dlg, text="API-Schlüssel:").pack(anchor=tk.W, **pad)
        key_row = ttk.Frame(dlg)
        key_row.pack(fill=tk.X, padx=14)
        key_ent = ttk.Entry(key_row, textvariable=key_var, show="*")
        key_ent.pack(side=tk.LEFT, fill=tk.X, expand=True)

        def toggle_show() -> None:
            key_ent.configure(show="" if show_key_var.get() else "*")

        ttk.Checkbutton(key_row, text="Anzeigen", variable=show_key_var, command=toggle_show).pack(side=tk.LEFT, padx=(6, 0))

        ttk.Label(dlg, text="Optionale Base-URL (leer = Standard des Anbieters):").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=base_var).pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text="Optionales Modell (leer = Standardmodell):").pack(anchor=tk.W, **pad)
        ttk.Entry(dlg, textvariable=model_var).pack(fill=tk.X, padx=14)

        def update_hint(_e=None) -> None:
            pk = label_to_key.get(prov_var.get(), "mistral")
            info = PROVIDERS[pk]
            hint_lbl.configure(
                text=f"Standard: Modell „{info['model']}“ · Env-Variable: {info['env_var']}"
            )

        prov_cb.bind("<<ComboboxSelected>>", update_hint)
        update_hint()

        def build_cfg() -> AIConfig:
            pk = label_to_key.get(prov_var.get(), "mistral")
            return AIConfig(
                provider=pk,
                api_key=key_var.get().strip(),
                base_url=base_var.get().strip(),
                model=model_var.get().strip(),
            )

        def do_test() -> None:
            try:
                reply = test_connection(build_cfg())
                messagebox.showinfo("Verbindung erfolgreich", f"Antwort vom KI-Modell:\n\n{reply}", parent=dlg)
            except Exception as exc:
                messagebox.showerror("Verbindung fehlgeschlagen", str(exc), parent=dlg)

        def do_save() -> None:
            try:
                saved_path = save_ai_config(build_cfg())
                self.set_status(f"KI-Einstellungen gespeichert: {saved_path.name}")
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Fehler", str(exc), parent=dlg)

        btns = ttk.Frame(dlg, padding=(14, 16))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="Verbindung testen", command=do_test).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Speichern", command=do_save, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT)

    def open_ai_quick_entry(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("ai_quick_entry"))
        dlg.geometry("620x540")
        dlg.transient(self)

        ttk.Label(
            dlg,
            text=(
                "Beschreiben Sie Personen und Beziehungen in freiem Text.\n"
                "Beispiel: „Anna Müller, geb. Schmidt (*1982 in Berlin), und Max Weber (*1980) "
                "sind unverheiratet und haben die gemeinsame Tochter Mia (*2012).“"
            ),
            wraplength=580,
            padding=(12, 10, 12, 4),
        ).pack(anchor=tk.W)

        in_frame = ttk.Frame(dlg, padding=(12, 0, 12, 6))
        in_frame.pack(fill=tk.BOTH, expand=True)
        in_text = tk.Text(in_frame, height=8, wrap=tk.WORD)
        in_sb = ttk.Scrollbar(in_frame, orient=tk.VERTICAL, command=in_text.yview)
        in_text.configure(yscrollcommand=in_sb.set)
        in_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        in_sb.pack(side=tk.RIGHT, fill=tk.Y)

        state: dict[str, object] = {"extracted": None}

        preview_frame = ttk.LabelFrame(dlg, text="Vorschau (erkannte Personen & Familien)", padding=6)
        preview_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 6))
        prev_text = tk.Text(preview_frame, height=8, wrap=tk.WORD, state=tk.DISABLED)
        prev_sb = ttk.Scrollbar(preview_frame, orient=tk.VERTICAL, command=prev_text.yview)
        prev_text.configure(yscrollcommand=prev_sb.set)
        prev_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        prev_sb.pack(side=tk.RIGHT, fill=tk.Y)

        btn_row = ttk.Frame(dlg, padding=(12, 4, 12, 12))
        btn_row.pack(fill=tk.X)

        merge_btn = ttk.Button(btn_row, text="In Stammbaum übernehmen", state="disabled", style="Accent.TButton")

        def run_extract() -> None:
            raw_txt = in_text.get("1.0", "end-1c").strip()
            if not raw_txt:
                messagebox.showwarning("Hinweis", "Bitte zuerst einen Text eingeben.", parent=dlg)
                return
            cfg = load_ai_config()
            if not cfg.has_api_key():
                if messagebox.askyesno(
                    "Kein API-Schlüssel",
                    "Es ist noch kein KI-API-Schlüssel hinterlegt.\nKI-Einstellungen jetzt öffnen?",
                    parent=dlg,
                ):
                    self.open_ai_settings()
                return
            try:
                extracted = extract_tree_from_text(raw_txt, cfg)
                state["extracted"] = extracted
                persons = extracted.get("persons", [])
                families = extracted.get("families", [])
                lines = [f"Erkannte Personen ({len(persons)}):"]
                for p_item in persons:
                    nm = f"{p_item.get('given_names', '')} {p_item.get('surname', '')}".strip() or "(ohne Name)"
                    bn = f" geb. {p_item['birth_name']}" if p_item.get("birth_name") else ""
                    bd = f" *{p_item['birth_date']}" if p_item.get("birth_date") else ""
                    lines.append(f"  • {nm}{bn}{bd}")
                lines.append(f"\nErkannte Familien / Beziehungen ({len(families)}):")
                for f_item in families:
                    rel = self._relation_label(f_item.get("relation_type", "married"))
                    partners = ", ".join(f_item.get("partners", [])) or "—"
                    children = ", ".join(f_item.get("children", [])) or "—"
                    lines.append(f"  • [{rel}] Partner: {partners} → Kinder: {children}")
                prev_text.configure(state=tk.NORMAL)
                prev_text.delete("1.0", tk.END)
                prev_text.insert(tk.END, "\n".join(lines))
                prev_text.configure(state=tk.DISABLED)
                merge_btn.configure(state="normal")
            except Exception as exc:
                messagebox.showerror("KI-Analyse fehlgeschlagen", str(exc), parent=dlg)

        def do_merge() -> None:
            extracted = state.get("extracted")
            if not isinstance(extracted, dict):
                return
            self._push_undo()
            added_p, added_f = merge_extracted_into_tree(self.tree, extracted)
            if not self.tree.root_ids and self.tree.persons:
                self.tree.root_ids = [next(iter(self.tree.persons))]
            if not self.selected_id and self.tree.root_ids:
                self.selected_id = self.tree.root_ids[0]
            self._build_editor()
            self.redraw(apply_first=False)
            self.set_status(f"KI-Übernahme: +{added_p} Person(en), +{added_f} Familie(n)")
            messagebox.showinfo(
                "Übernommen",
                f"{added_p} Person(en) und {added_f} Familie(n) in den Stammbaum übernommen.",
                parent=dlg,
            )
            dlg.destroy()

        merge_btn.configure(command=do_merge)
        ttk.Button(btn_row, text="Mit KI analysieren", command=run_extract).pack(side=tk.LEFT, padx=(0, 8))
        merge_btn.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 8))
        ttk.Button(btn_row, text="Schließen", command=dlg.destroy).pack(side=tk.LEFT)

    def open_chronicle_export_dialog(self) -> None:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("ai_chronicle"))
        dlg.geometry("440x290")
        dlg.transient(self)
        dlg.grab_set()

        pad = {"padx": 14, "pady": (10, 0)}
        ttk.Label(dlg, text=i18n.tr("design")).pack(anchor=tk.W, **pad)
        theme_var = tk.StringVar(value=self.theme_name.get())
        ttk.Combobox(dlg, textvariable=theme_var, values=list(THEMES), state="readonly").pack(fill=tk.X, padx=14)

        ttk.Label(dlg, text=i18n.tr("scope")).pack(anchor=tk.W, **pad)
        scope_labels = [self._view_label(k) for k in VIEW_KEYS]
        scope_var = tk.StringVar(value=self._view_label(self.view_mode_key))
        ttk.Combobox(dlg, textvariable=scope_var, values=scope_labels, state="readonly").pack(fill=tk.X, padx=14)

        use_ai_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            dlg,
            text="Mit KI-Texten anreichern (Vorwort & Familien-Erzählung)",
            variable=use_ai_var,
        ).pack(anchor=tk.W, padx=14, pady=(12, 4))

        def do_export() -> None:
            cfg = load_ai_config() if use_ai_var.get() else None
            if use_ai_var.get() and (cfg is None or not cfg.has_api_key()):
                messagebox.showwarning(
                    "Kein API-Schlüssel",
                    "Kein KI-API-Schlüssel konfiguriert – Chronik wird ohne KI-Texte erstellt.",
                    parent=dlg,
                )
                use_ai_var.set(False)
                cfg = None
            path = filedialog.asksaveasfilename(
                title="Familienchronik speichern",
                defaultextension=".html",
                filetypes=[("HTML-Buch", "*.html *.htm")],
                parent=dlg,
            )
            if not path:
                return
            scope_key = self._view_key_from_label(scope_var.get())
            try:
                out_path = generate_chronicle_html(
                    self.tree,
                    path,
                    focus_id=self.selected_id if scope_key != "all" else None,
                    view=scope_key,
                    theme_name=theme_var.get(),
                    config=cfg,
                    use_ai=use_ai_var.get(),
                )
                self.set_status(f"Familienchronik exportiert: {out_path.name}")
                if messagebox.askyesno(
                    "Export erfolgreich",
                    f"Familienchronik gespeichert:\n{out_path}\n\nJetzt im Browser öffnen?",
                    parent=dlg,
                ):
                    try:
                        _open_with_os(str(out_path))
                    except Exception:
                        pass
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc), parent=dlg)

        btns = ttk.Frame(dlg, padding=(14, 16))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="HTML-Buch erstellen…", command=do_export, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT)

    def generate_ai_bio_for_selected(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        self.apply_editor_safely()
        cfg = load_ai_config()
        if not cfg.has_api_key():
            if messagebox.askyesno(
                "Kein API-Schlüssel",
                "Es ist noch kein KI-API-Schlüssel hinterlegt.\nKI-Einstellungen jetzt öffnen?",
            ):
                self.open_ai_settings()
            return
        try:
            bio = suggest_person_bio(self.tree, p.id, cfg)
            self._push_undo()
            if p.notes.strip():
                p.notes = p.notes.strip() + "\n\n" + bio.strip()
            else:
                p.notes = bio.strip()
            self._build_editor()
            self.set_status(f"KI-Biografie eingefügt für: {p.full_name()}")
            messagebox.showinfo(i18n.tr("ai_bio"), f"Biografie in Notizen von {p.full_name()} eingefügt.")
        except Exception as exc:
            messagebox.showerror("KI-Biografie fehlgeschlagen", str(exc))

    def open_ai_design_dialog(self) -> tk.Toplevel:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("ai_design_title"))
        dlg.geometry("560x660")
        dlg.minsize(480, 560)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        pal = self._ui_palette(get_theme(self.theme_name.get()))

        ttk.Label(
            dlg,
            text=i18n.tr("ai_design_hint"),
            wraplength=520,
            padding=(14, 12, 14, 4),
        ).pack(anchor=tk.W)

        ttk.Label(dlg, text=i18n.tr("ai_design_mood"), wraplength=520).pack(
            anchor=tk.W, padx=14, pady=(6, 2)
        )
        mood_var = tk.StringVar(value="")
        mood_ent = ttk.Entry(dlg, textvariable=mood_var)
        mood_ent.pack(fill=tk.X, padx=14)

        cfg_initial = load_ai_config()
        use_ai_var = tk.BooleanVar(value=cfg_initial.has_api_key())
        ttk.Checkbutton(
            dlg,
            text=i18n.tr("ai_design_use_ai"),
            variable=use_ai_var,
        ).pack(anchor=tk.W, padx=14, pady=(8, 6))

        # Extern erstellten KI-Designvorschlag (JSON) per Copy & Paste einfuegen
        paste_box = ttk.LabelFrame(dlg, text=i18n.tr("ai_design_paste_hint"), padding=8)
        paste_box.pack(fill=tk.X, padx=14, pady=(2, 8))
        paste_text = tk.Text(paste_box, height=4, wrap=tk.WORD, font=(UI_FONT, 9))
        self._style_tk_text(paste_text)
        paste_text.pack(fill=tk.BOTH, expand=True)

        def do_paste() -> None:
            raw = paste_text.get("1.0", tk.END).strip()
            if not raw:
                return
            try:
                prop = parse_design_proposal_text(raw, self.tree)
            except ValueError as exc:
                messagebox.showerror(i18n.tr("ai_design_title"), f"{i18n.tr('ai_design_paste_error')}\n\n{exc}", parent=dlg)
                return
            render_proposal(prop)

        ttk.Button(
            paste_box, text=i18n.tr("ai_design_paste_btn"), command=do_paste
        ).pack(anchor=tk.W, pady=(6, 0))

        state: dict[str, object] = {"proposal": None}

        # Vorschau-Bereich
        preview = ttk.LabelFrame(dlg, text=i18n.tr("ai_design_palette"), padding=10)
        preview.pack(fill=tk.BOTH, expand=True, padx=14, pady=(4, 8))

        title_row = ttk.Frame(preview, style="Sidebar.TFrame")
        title_row.pack(fill=tk.X, pady=(0, 6))
        name_lbl = ttk.Label(title_row, text="—", style="Heading.TLabel")
        name_lbl.pack(side=tk.LEFT)
        mono_lbl = ttk.Label(title_row, text="", style="Section.TLabel")
        mono_lbl.pack(side=tk.RIGHT)

        swatch_frame = ttk.Frame(preview, style="Sidebar.TFrame")
        swatch_frame.pack(fill=tk.X, pady=(2, 8))

        meta_grid = ttk.Frame(preview, style="Sidebar.TFrame")
        meta_grid.pack(fill=tk.X, pady=(0, 6))
        meta_grid.columnconfigure(1, weight=1)

        meta_labels: dict[str, ttk.Label] = {}
        for r_idx, key in (
            (0, "ai_design_motto"),
            (1, "ai_design_artwork"),
            (2, "ai_design_layout"),
            (3, "ai_design_connectors"),
        ):
            ttk.Label(meta_grid, text=i18n.tr(key), style="Muted.TLabel").grid(
                row=r_idx, column=0, sticky="w", padx=(0, 8), pady=1
            )
            val_lbl = ttk.Label(meta_grid, text="—", style="Sidebar.TLabel", wraplength=360)
            val_lbl.grid(row=r_idx, column=1, sticky="w", pady=1)
            meta_labels[key] = val_lbl

        ttk.Label(preview, text=i18n.tr("ai_design_rationale"), style="Muted.TLabel").pack(
            anchor=tk.W, pady=(4, 2)
        )
        rat_text = tk.Text(preview, height=5, wrap=tk.WORD, font=(UI_FONT, 9), state=tk.DISABLED)
        self._style_tk_text(rat_text)
        rat_text.pack(fill=tk.BOTH, expand=True)

        apply_btn = ttk.Button(
            dlg, text=i18n.tr("ai_design_apply"), style="Accent.TButton", state="disabled"
        )

        def render_proposal(prop: dict) -> None:
            state["proposal"] = prop
            t_spec = prop.get("theme", {})
            name_lbl.configure(text=str(prop.get("name", "Kreativ-Design")))
            mono = str(prop.get("monogram") or t_spec.get("monogram") or "")
            mono_lbl.configure(text=f"{i18n.tr('ai_design_monogram')} {mono}" if mono else "")

            for child in swatch_frame.winfo_children():
                child.destroy()
            swatch_keys = [
                ("Hintergrund", "bg"),
                ("Akzent", "accent"),
                ("Linien", "line"),
                ("M", "male_bar"),
                ("W", "female_bar"),
                ("Dekor", "ornament_color"),
            ]
            for lbl_txt, c_key in swatch_keys:
                hex_col = str(t_spec.get(c_key) or "#cccccc")
                cell = ttk.Frame(swatch_frame, style="Sidebar.TFrame")
                cell.pack(side=tk.LEFT, padx=(0, 8))
                sw = tk.Canvas(
                    cell, width=42, height=26, highlightthickness=1,
                    highlightbackground=str(pal["ui_border"]), bg=hex_col,
                )
                sw.pack()
                ttk.Label(cell, text=lbl_txt, style="Muted.TLabel").pack()

            motto_val = str(prop.get("motto") or t_spec.get("motto") or "—")
            art_key = str(prop.get("artwork") or t_spec.get("artwork") or "minimal")
            lay_key = str(prop.get("layout_style") or "classic")
            conn_key = str(prop.get("connector_style") or t_spec.get("connector_style") or "curved")

            meta_labels["ai_design_motto"].configure(text=motto_val)
            meta_labels["ai_design_artwork"].configure(text=self._artwork_label(art_key))
            meta_labels["ai_design_layout"].configure(text=self._layout_label(lay_key))
            meta_labels["ai_design_connectors"].configure(
                text=i18n.tr("conn_curved") if conn_key == "curved" else i18n.tr("conn_orthogonal")
            )

            rat_text.configure(state=tk.NORMAL)
            rat_text.delete("1.0", tk.END)
            rat_text.insert("1.0", str(prop.get("rationale") or ""))
            rat_text.configure(state=tk.DISABLED)
            apply_btn.configure(state="normal")

        def do_generate() -> None:
            try:
                cfg = load_ai_config() if use_ai_var.get() else None
                prop = suggest_ai_design(
                    self.tree,
                    config=cfg,
                    mood_prompt=mood_var.get().strip(),
                    use_ai=bool(use_ai_var.get()),
                )
                render_proposal(prop)
            except Exception as exc:
                messagebox.showerror("KI-Designvorschlag", str(exc), parent=dlg)

        def do_apply() -> None:
            prop = state.get("proposal")
            if not isinstance(prop, dict):
                return
            name = str(prop.get("name") or "Familien-Design").strip()
            t_spec = dict(prop.get("theme") or {})
            registered = register_custom_theme(name, t_spec)
            if self._theme_box is not None and self._theme_box.winfo_exists():
                self._theme_box.configure(values=list(THEMES))
            self.theme_name.set(registered)
            rec_layout = str(prop.get("layout_style") or "")
            if rec_layout in LAYOUT_KEYS:
                self.layout_style_key = rec_layout
                self.layout_style_var.set(self._layout_label(rec_layout))
            self._active_motto = str(prop.get("motto") or t_spec.get("motto") or "")
            self._active_monogram = str(prop.get("monogram") or t_spec.get("monogram") or "")
            self.apply_design()
            self.set_status(f"Design übernommen: {registered}")
            dlg.destroy()

        apply_btn.configure(command=do_apply)

        btns = ttk.Frame(dlg, padding=(14, 6, 14, 14))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text=i18n.tr("ai_design_generate"), command=do_generate).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        apply_btn.pack(in_=btns, side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 8))
        ttk.Button(btns, text=i18n.tr("cancel"), command=dlg.destroy).pack(side=tk.LEFT)

        mood_ent.bind("<Return>", lambda _e: do_generate())
        # Sofortigen Offline-Erstentwurf anzeigen (keine Wartezeit)
        try:
            render_proposal(suggest_ai_design(self.tree, config=None, mood_prompt="", use_ai=False))
        except Exception:
            pass
        return dlg

    # ---------------------------------------------------------- Design/Hintergrund
    def apply_design(self) -> None:
        theme = get_theme(self.theme_name.get())
        self.bg_color.set(theme["bg"])
        self.bg_image = None
        if theme.get("motto"):
            self._active_motto = str(theme.get("motto", ""))
        if theme.get("monogram"):
            self._active_monogram = str(theme.get("monogram", ""))
        self._apply_ui_theme(theme)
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
    def export_dialog(self) -> tk.Toplevel:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("print_export"))
        dlg.geometry("520x620")
        dlg.minsize(480, 520)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        pal = self._ui_palette(get_theme(self.theme_name.get()))

        # Feste untere Aktionsleiste
        btns = ttk.Frame(dlg, padding=(14, 10, 14, 12))
        btns.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(dlg, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X)

        # Scrollbarer Inhaltsbereich
        body_outer = ttk.Frame(dlg)
        body_outer.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        sc_canvas = tk.Canvas(body_outer, highlightthickness=0, bg=str(pal["ui_bg"]))
        sc_bar = ttk.Scrollbar(body_outer, orient=tk.VERTICAL, command=sc_canvas.yview)
        body = ttk.Frame(sc_canvas, padding=(14, 10, 14, 12))
        win_id = sc_canvas.create_window((0, 0), window=body, anchor="nw")
        sc_canvas.configure(yscrollcommand=sc_bar.set)
        sc_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sc_bar.pack(side=tk.RIGHT, fill=tk.Y)
        body.bind("<Configure>", lambda _e: sc_canvas.configure(scrollregion=sc_canvas.bbox("all")))
        sc_canvas.bind("<Configure>", lambda e: sc_canvas.itemconfigure(win_id, width=e.width))

        pad = {"pady": (8, 2)}

        # 1. Format & benutzerdefinierte mm
        ttk.Label(body, text=i18n.tr("format")).pack(anchor=tk.W, pady=(0, 2))
        custom_lbl = i18n.tr("custom_format")
        fmt_values = list(PAGE_SIZES) + [custom_lbl]
        fmt_var = tk.StringVar(value="Buch A4 (210×297 mm)")
        fmt_cb = ttk.Combobox(body, textvariable=fmt_var, values=fmt_values, state="readonly")
        fmt_cb.pack(fill=tk.X)

        custom_frame = ttk.Frame(body)
        custom_frame.pack(fill=tk.X, pady=(6, 0))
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

        # 2. Ausrichtung + Auto-Querformat
        ttk.Label(body, text=i18n.tr("orientation")).pack(anchor=tk.W, **pad)
        orient_var = tk.StringVar(value="portrait")
        o_frame = ttk.Frame(body)
        o_frame.pack(fill=tk.X)
        ttk.Radiobutton(o_frame, text=i18n.tr("portrait"), variable=orient_var, value="portrait").pack(side=tk.LEFT)
        ttk.Radiobutton(o_frame, text=i18n.tr("landscape"), variable=orient_var, value="landscape").pack(side=tk.LEFT, padx=14)
        auto_orient_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            body, text=i18n.tr("auto_orient"), variable=auto_orient_var
        ).pack(anchor=tk.W, pady=(4, 0))

        # 3. Seitenaufteilung / Druckmodus (mit intelligentem Standard & Tipp)
        ttk.Label(body, text=i18n.tr("mode")).pack(anchor=tk.W, **pad)
        mode_map = {
            i18n.tr("mode_smart_branches"): "smart_branches",
            i18n.tr("mode_generations"): "generations",
            i18n.tr("mode_fit"): "fit",
            i18n.tr("mode_tile_crops"): "tile",
        }
        is_large_tree = len(self.tree.persons) > 16
        default_mode_lbl = i18n.tr("mode_smart_branches") if is_large_tree else i18n.tr("mode_fit")
        mode_var = tk.StringVar(value=default_mode_lbl)
        ttk.Combobox(body, textvariable=mode_var, values=list(mode_map), state="readonly").pack(fill=tk.X)
        tip_text = i18n.tr("export_tip_large") if is_large_tree else i18n.tr("export_tip_small")
        ttk.Label(body, text=tip_text, wraplength=470, foreground=str(pal["ui_muted"])).pack(
            anchor=tk.W, pady=(3, 2)
        )

        # 4. Bereich + Layout-Stil
        ttk.Label(body, text=i18n.tr("scope")).pack(anchor=tk.W, **pad)
        scope_labels = [self._view_label(k) for k in VIEW_KEYS]
        scope_var = tk.StringVar(value=self._view_label(self.view_mode_key))
        ttk.Combobox(body, textvariable=scope_var, values=scope_labels, state="readonly").pack(fill=tk.X)

        ttk.Label(body, text=i18n.tr("export_layout_style")).pack(anchor=tk.W, **pad)
        layout_labels = [self._layout_label(k) for k in LAYOUT_KEYS]
        exp_layout_var = tk.StringVar(value=self._layout_label(self.layout_style_key))
        ttk.Combobox(body, textvariable=exp_layout_var, values=layout_labels, state="readonly").pack(fill=tk.X)

        # 5. Design + Dekor / Artwork + Linienstil
        ttk.Label(body, text=i18n.tr("design")).pack(anchor=tk.W, **pad)
        theme_var = tk.StringVar(value=self.theme_name.get())
        theme_cb = ttk.Combobox(body, textvariable=theme_var, values=list(THEMES), state="readonly")
        theme_cb.pack(fill=tk.X)

        art_row = ttk.Frame(body)
        art_row.pack(fill=tk.X, pady=(8, 0))
        art_row.columnconfigure(0, weight=1)
        art_row.columnconfigure(1, weight=1)
        ttk.Label(art_row, text=i18n.tr("export_artwork")).grid(row=0, column=0, sticky="w")
        ttk.Label(art_row, text=i18n.tr("export_connector")).grid(row=0, column=1, sticky="w", padx=(8, 0))

        default_lbl = i18n.tr("theme_default")
        art_values = [default_lbl] + [self._artwork_label(k) for k in ARTWORK_STYLES]
        art_var = tk.StringVar(value=default_lbl)
        ttk.Combobox(art_row, textvariable=art_var, values=art_values, state="readonly").grid(
            row=1, column=0, sticky="ew", pady=(2, 0)
        )

        conn_map = {
            default_lbl: None,
            i18n.tr("conn_curved"): "curved",
            i18n.tr("conn_orthogonal"): "orthogonal",
        }
        conn_var = tk.StringVar(value=default_lbl)
        ttk.Combobox(art_row, textvariable=conn_var, values=list(conn_map), state="readonly").grid(
            row=1, column=1, sticky="ew", padx=(8, 0), pady=(2, 0)
        )

        # 6. Titel & Motto / Untertitel
        cur_theme = get_theme(theme_var.get())
        ttk.Label(body, text=i18n.tr("export_title")).pack(anchor=tk.W, **pad)
        title_var = tk.StringVar(value=i18n.tr("default_export_title"))
        ttk.Entry(body, textvariable=title_var).pack(fill=tk.X)

        ttk.Label(body, text=i18n.tr("export_motto")).pack(anchor=tk.W, **pad)
        init_motto = self._active_motto or str(cur_theme.get("motto") or "")
        motto_var = tk.StringVar(value=init_motto)
        ttk.Entry(body, textvariable=motto_var).pack(fill=tk.X)

        def on_theme_change(_e=None) -> None:
            th = get_theme(theme_var.get())
            th_motto = str(th.get("motto") or "")
            if th_motto:
                motto_var.set(th_motto)

        theme_cb.bind("<<ComboboxSelected>>", on_theme_change)

        def _export_opts() -> dict:
            scope_key = self._view_key_from_label(scope_var.get())
            layout_key = self._layout_key_from_label(exp_layout_var.get())
            artwork_key = self._artwork_key_from_label(art_var.get())
            conn_key = conn_map.get(conn_var.get())
            c_title = title_var.get().strip() or None
            c_motto = motto_var.get().strip() or None
            return {
                "view": scope_key,
                "focus_id": self.selected_id if scope_key != "all" else None,
                "theme_name": theme_var.get(),
                "bg_color": self.bg_color.get(),
                "layout_style": layout_key,
                "artwork": artwork_key,
                "connector_style": conn_key,
                "custom_title": c_title,
                "motto": c_motto,
            }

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
            opts = _export_opts()
            try:
                pages = export_view(
                    self.tree,
                    path,
                    page_label=fmt_var.get(),
                    custom_size=custom_sz,
                    mode=mode_map.get(mode_var.get(), "fit"),
                    landscape=(orient_var.get() == "landscape"),
                    auto_orient=bool(auto_orient_var.get()),
                    **opts,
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
            opts = _export_opts()
            try:
                export_svg(self.tree, path, **opts)
                self.set_status(f"SVG exportiert: {os.path.basename(path)}")
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc), parent=dlg)

        ttk.Button(btns, text=i18n.tr("export_pdf_btn"), command=do_export_pdf, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("export_svg_btn"), command=do_export_svg).pack(
            side=tk.LEFT, expand=True, fill=tk.X
        )
        return dlg

    # ---------------------------------------------------------- Zeichnen
    def _create_rounded_rect(
        self, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs
    ) -> int:
        w = max(0.0, x2 - x1)
        h = max(0.0, y2 - y1)
        rad = max(0.0, min(float(r), w / 2.0, h / 2.0))
        if rad <= 0.8:
            return self.canvas.create_rectangle(x1, y1, x2, y2, **kwargs)
        pts = [
            x1 + rad, y1,
            x1 + rad, y1,
            x2 - rad, y1,
            x2 - rad, y1,
            x2, y1,
            x2, y1 + rad,
            x2, y1 + rad,
            x2, y2 - rad,
            x2, y2 - rad,
            x2, y2,
            x2 - rad, y2,
            x2 - rad, y2,
            x1 + rad, y2,
            x1 + rad, y2,
            x1, y2,
            x1, y2 - rad,
            x1, y2 - rad,
            x1, y1 + rad,
            x1, y1 + rad,
            x1, y1,
        ]
        return self.canvas.create_polygon(pts, smooth=True, **kwargs)

    @staticmethod
    def _person_initials(p: Person) -> str:
        g = (p.given_names or "").strip()
        s = (p.effective_surname() or "").strip()
        parts: list[str] = []
        if g:
            parts.append(g[0].upper())
        if s:
            parts.append(s[0].upper())
        if not parts:
            full = (p.full_name() or "").strip()
            if full:
                return full[:2].upper()
            return "?"
        return "".join(parts)

    def _draw_canvas_artwork(self, theme: dict, width: float, height: float) -> None:
        """Zeichnet dezente Eck-Ornamente / botanische Akzente auf den Canvas-Hintergrund."""
        artwork = str(theme.get("artwork", "minimal") or "minimal")
        orn = str(theme.get("ornament_color") or theme.get("box_shadow") or "#dcd6c8")
        acc = str(theme.get("accent") or "#9c7943")
        w = max(width, 640.0)
        h = max(height, 420.0)
        x0, y0 = -36.0, -36.0
        x1, y1 = w + 36.0, h + 36.0
        tags = ("tree", "bg_art")

        if artwork == "botanical":
            for cx, cy, dx, dy in (
                (x0 + 14, y0 + 14, 1, 1),
                (x1 - 14, y0 + 14, -1, 1),
                (x0 + 14, y1 - 14, 1, -1),
                (x1 - 14, y1 - 14, -1, -1),
            ):
                self.canvas.create_line(
                    cx, cy + dy * 52, cx + dx * 18, cy + dy * 18, cx + dx * 62, cy,
                    smooth=True, fill=orn, width=2.2, tags=tags,
                )
                for lx, ly, rx, ry in (
                    (cx + dx * 22, cy + dy * 28, 11, 6),
                    (cx + dx * 38, cy + dy * 12, 10, 5),
                    (cx + dx * 10, cy + dy * 42, 6, 10),
                ):
                    self.canvas.create_oval(
                        lx - rx, ly - ry, lx + rx, ly + ry,
                        fill=orn, outline="", tags=tags,
                    )
        elif artwork == "watercolor":
            for cx, cy, rad in (
                (x0 + 36, y0 + 30, 52),
                (x1 - 36, y0 + 34, 46),
                (x0 + 40, y1 - 32, 48),
                (x1 - 38, y1 - 34, 54),
            ):
                self.canvas.create_oval(
                    cx - rad, cy - rad * 0.72, cx + rad, cy + rad * 0.72,
                    fill=orn, outline="", tags=tags,
                )
        elif artwork == "floral":
            for cx, cy, dx, dy in (
                (x0 + 26, y0 + 26, 1, 1),
                (x1 - 26, y0 + 26, -1, 1),
                (x0 + 26, y1 - 26, 1, -1),
                (x1 - 26, y1 - 26, -1, -1),
            ):
                for ang in range(0, 360, 72):
                    rad_a = math.radians(ang)
                    px = cx + math.cos(rad_a) * 11
                    py = cy + math.sin(rad_a) * 11
                    self.canvas.create_oval(
                        px - 7, py - 7, px + 7, py + 7,
                        fill=orn, outline="", tags=tags,
                    )
                self.canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=acc, outline="", tags=tags)
                self.canvas.create_line(
                    cx + dx * 14, cy + dy * 6, cx + dx * 44, cy + dy * 12,
                    smooth=True, fill=orn, width=1.6, tags=tags,
                )
        elif artwork == "vintage":
            self.canvas.create_rectangle(x0 + 8, y0 + 8, x1 - 8, y1 - 8, outline=orn, width=1.5, tags=tags)
            for cx, cy, dx, dy in (
                (x0 + 14, y0 + 14, 1, 1),
                (x1 - 14, y0 + 14, -1, 1),
                (x0 + 14, y1 - 14, 1, -1),
                (x1 - 14, y1 - 14, -1, -1),
            ):
                self.canvas.create_line(cx, cy + dy * 28, cx, cy, cx + dx * 28, cy, fill=acc, width=1.6, tags=tags)
        elif artwork == "celestial":
            for sx, sy, sz in (
                (x0 + 30, y0 + 26, 9),
                (x0 + 62, y0 + 48, 5),
                (x1 - 34, y0 + 28, 8),
                (x1 - 60, y0 + 52, 5),
                (x0 + 34, y1 - 30, 7),
                (x1 - 30, y1 - 28, 9),
            ):
                self.canvas.create_line(sx - sz, sy, sx + sz, sy, fill=orn, width=1.5, tags=tags)
                self.canvas.create_line(sx, sy - sz, sx, sy + sz, fill=orn, width=1.5, tags=tags)
                self.canvas.create_oval(sx - 2, sy - 2, sx + 2, sy + 2, fill=acc, outline="", tags=tags)
        elif artwork == "festlich":
            import zlib as _zlib
            rnd = random.Random(_zlib.crc32(str(self._active_monogram or "festlich").encode("utf-8")))
            self.canvas.create_rectangle(x0 + 8, y0 + 8, x1 - 8, y1 - 8, outline=orn, width=1.2, tags=tags)
            self.canvas.create_rectangle(x0 + 13, y0 + 13, x1 - 13, y1 - 13, outline=orn, width=0.7, tags=tags)
            conf_cols = [orn, acc, theme.get("male_bar", acc), theme.get("female_bar", acc)]
            zone = min(w, h) * 0.16
            for _i in range(90):
                fx = rnd.uniform(x0 + 16, x1 - 16)
                fy = rnd.uniform(y0 + 16, y1 - 16)
                edge_dist = min(fx - x0, x1 - fx, fy - y0, y1 - fy)
                if edge_dist > zone and rnd.random() < 0.8:
                    continue
                cw = rnd.uniform(3.0, 6.5)
                ch = rnd.uniform(1.5, 3.0)
                col = conf_cols[rnd.randrange(len(conf_cols))]
                self.canvas.create_oval(fx - cw, fy - ch, fx + cw, fy + ch, fill=col, outline="", tags=tags)
            for sx, sy in (
                (x0 + 24, y0 + 24),
                (x1 - 24, y0 + 24),
                (x0 + 24, y1 - 24),
                (x1 - 24, y1 - 24),
            ):
                sz = 8
                self.canvas.create_line(sx - sz, sy, sx + sz, sy, fill=acc, width=1.5, tags=tags)
                self.canvas.create_line(sx, sy - sz, sx, sy + sz, fill=acc, width=1.5, tags=tags)
                self.canvas.create_oval(sx - 2, sy - 2, sx + 2, sy + 2, fill=acc, outline="", tags=tags)
        else:  # minimal
            for cx, cy, dx, dy in (
                (x0 + 12, y0 + 12, 1, 1),
                (x1 - 12, y0 + 12, -1, 1),
                (x0 + 12, y1 - 12, 1, -1),
                (x1 - 12, y1 - 12, -1, -1),
            ):
                self.canvas.create_line(cx, cy + dy * 22, cx, cy, cx + dx * 22, cy, fill=orn, width=1.6, tags=tags)

    def _group_curved_edges(
        self, edges: list
    ) -> tuple[list[tuple[float, float, float, float, float, float, float, float, object]], set[int]]:
        """Wandelt orthogonale Bus-Kanten (horizontal & vertikal) in geschwungene S-Kurven um."""
        consumed: set[int] = set()
        curves: list[tuple[float, float, float, float, float, float, float, float, object]] = []

        # 1. Horizontale Bus-Kanten (classic / tree_up / ancestors / hourglass)
        for b_idx, bus in enumerate(edges):
            if b_idx in consumed:
                continue
            if bus.kind == "child" and not bus.label and abs(bus.y1 - bus.y2) < 0.8 and abs(bus.x2 - bus.x1) > 1.0:
                mid_y = bus.y1
                bx_min = min(bus.x1, bus.x2) - 1.5
                bx_max = max(bus.x1, bus.x2) + 1.5
                stems = []
                drops = []
                twins = []
                for idx, e in enumerate(edges):
                    if idx == b_idx or idx in consumed:
                        continue
                    if e.kind == "child" and abs(e.x1 - e.x2) < 0.8 and bx_min <= e.x1 <= bx_max:
                        if abs(e.y2 - mid_y) < 0.8 and abs(e.y1 - mid_y) > 1.0:
                            stems.append((idx, e))
                        elif abs(e.y1 - mid_y) < 0.8 and abs(e.y2 - mid_y) > 1.0:
                            drops.append((idx, e))
                    elif e.kind == "twin" and bx_min <= e.x1 <= bx_max and abs(e.y1 - mid_y) < 0.8:
                        twins.append((idx, e))
                if len(stems) == 1 and (drops or twins):
                    s_idx, stem = stems[0]
                    px, py = stem.x1, stem.y1
                    consumed.add(b_idx)
                    consumed.add(s_idx)
                    for d_idx, d_edge in drops:
                        consumed.add(d_idx)
                        ex, ey = d_edge.x2, d_edge.y2
                        my = (py + ey) / 2.0
                        curves.append((px, py, px, my, ex, my, ex, ey, d_edge))
                    seen_apex: set[tuple[int, int]] = set()
                    for _t_idx, t_edge in twins:
                        key = (round(t_edge.x1), round(t_edge.y1))
                        if key not in seen_apex:
                            seen_apex.add(key)
                            ex, ey = t_edge.x1, t_edge.y1
                            my = (py + ey) / 2.0
                            curves.append((px, py, px, my, ex, my, ex, ey, stem))

        # 2. Vertikale Bus-Kanten (horizontal layout: links -> rechts)
        for b_idx, bus in enumerate(edges):
            if b_idx in consumed:
                continue
            if bus.kind == "child" and not bus.label and abs(bus.x1 - bus.x2) < 0.8 and abs(bus.y2 - bus.y1) > 1.0:
                mid_x = bus.x1
                by_min = min(bus.y1, bus.y2) - 1.5
                by_max = max(bus.y1, bus.y2) + 1.5
                stems = []
                drops = []
                for idx, e in enumerate(edges):
                    if idx == b_idx or idx in consumed:
                        continue
                    if e.kind == "child" and abs(e.y1 - e.y2) < 0.8 and by_min <= e.y1 <= by_max:
                        if abs(e.x2 - mid_x) < 0.8 and abs(e.x1 - mid_x) > 1.0:
                            stems.append((idx, e))
                        elif abs(e.x1 - mid_x) < 0.8 and abs(e.x2 - mid_x) > 1.0:
                            drops.append((idx, e))
                if len(stems) == 1 and drops:
                    s_idx, stem = stems[0]
                    px, py = stem.x1, stem.y1
                    consumed.add(b_idx)
                    consumed.add(s_idx)
                    for d_idx, d_edge in drops:
                        consumed.add(d_idx)
                        ex, ey = d_edge.x2, d_edge.y2
                        mx = (px + ex) / 2.0
                        curves.append((px, py, mx, py, mx, ey, ex, ey, d_edge))

        return curves, consumed

    def _draw_curved_connector(
        self,
        x1: float,
        y1: float,
        cx1: float,
        cy1: float,
        cx2: float,
        cy2: float,
        x2: float,
        y2: float,
        edge,
        theme: dict,
    ) -> None:
        style = getattr(edge, "style", "solid") or "solid"
        color = self._edge_color(edge, theme)
        lw = 1.9
        halo = str(self.bg_color.get() or theme["bg"])
        self.canvas.create_line(
            x1, y1, cx1, cy1, cx2, cy2, x2, y2,
            fill=halo, width=lw + 3.4, smooth=True, splinesteps=24, tags=("tree",),
        )
        kwargs: dict = {
            "fill": color,
            "width": lw,
            "smooth": True,
            "splinesteps": 24,
            "tags": ("tree",),
        }
        if style == "dashed":
            kwargs["dash"] = (6, 4)
        elif style == "dotted":
            kwargs["dash"] = (2, 3)
        self.canvas.create_line(x1, y1, cx1, cy1, cx2, cy2, x2, y2, **kwargs)
        if getattr(edge, "label", ""):
            mx = (x1 + x2) / 2.0
            my = (y1 + y2) / 2.0
            self._pending_pills.append((mx, my, edge.label, color, theme["subtext"], (UI_FONT, 7)))

    def _draw_edge_pill(
        self,
        mx: float,
        my: float,
        label: str,
        pill_outline: str,
        txt_fill: str,
        font_spec: tuple,
        theme: dict,
    ) -> None:
        pill_w = max(28.0, len(label) * 6.5 + 14.0)
        pill_h = 17.0
        pill_fill = theme.get("box_fill", "#ffffff")
        self._create_rounded_rect(
            mx - pill_w / 2.0,
            my - pill_h / 2.0,
            mx + pill_w / 2.0,
            my + pill_h / 2.0,
            pill_h / 2.0,
            fill=pill_fill,
            outline=pill_outline,
            width=1.2,
            tags=("tree",),
        )
        self.canvas.create_text(
            mx, my, text=label, fill=txt_fill, font=font_spec, tags=("tree",),
        )

    def redraw(self, apply_first: bool = True) -> None:
        if apply_first:
            self.apply_editor_safely()
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        self.canvas.delete("all")
        self._photo_refs.clear()
        self._pending_pills = []
        self.canvas.configure(bg=self.bg_color.get())
        theme = get_theme(self.theme_name.get())
        self._draw_legend(theme)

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
        if self.view_mode_key == "hourglass" and focus and focus in self.tree.persons:
            sub = self.tree
            self._layout = layout_for_view(
                self.tree, self.tree.root_ids, "hourglass", focus, layout_style=self.layout_style_key
            )
        else:
            sub = self.tree.subtree(focus, self.view_mode_key)
            self._layout = layout_for_view(
                sub,
                sub.root_ids,
                "ancestors" if self.view_mode_key == "ancestors" else "descendants",
                focus,
                layout_style=self.layout_style_key,
            )
        if not self._layout.nodes:
            self.set_status("—")
            return

        self._origin = (0.0, 0.0)

        # 0. Dezente Hintergrund-Ornamente (nur ohne eigenes Hintergrundbild)
        if not self.bg_image:
            self._draw_canvas_artwork(theme, self._layout.width, self._layout.height)

        # 1. Verbindungslinien (geschwungene Bézier-Kurven oder orthogonal + Pill-Badges)
        use_curved = theme.get("connector_style", "orthogonal") == "curved" or self.layout_style_key == "radial"
        consumed_edges: set[int] = set()
        if use_curved and self._layout.edges:
            curved_groups, consumed_edges = self._group_curved_edges(self._layout.edges)
            for x1, y1, cx1, cy1, cx2, cy2, x2, y2, src_edge in curved_groups:
                self._draw_curved_connector(x1, y1, cx1, cy1, cx2, cy2, x2, y2, src_edge, theme)

        for idx, e in enumerate(self._layout.edges):
            if idx in consumed_edges:
                continue
            self._draw_edge(e, theme, curved=use_curved)

        # 2. Personen-Karten (abgerundet, mit Monogramm-Avatar & allen 5 card_style-Varianten)
        for n in self._layout.nodes:
            self._draw_person(sub, n, theme)

        # 3. Edge-Labels (Hochzeitsdatum, Zwillinge, Adoption ...) immer obendrauf,
        #    damit sie weder von Linien noch von Karten verdeckt werden
        for mx, my, label, pill_outline, txt_fill, font_spec in self._pending_pills:
            self._draw_edge_pill(mx, my, label, pill_outline, txt_fill, font_spec, theme)

        # Aktuellen Zoom anwenden (ggf. mit Einblend-Animation)
        animate = bool(self.animations_var.get())
        base_scale = self.scale * (0.86 if animate else 1.0)
        if abs(base_scale - 1.0) > 1e-4:
            self.canvas.scale("tree", 0, 0, base_scale, base_scale)
        self._applied_tree_scale = base_scale
        if animate:
            self._animate_tree_in()

        bbox = self.canvas.bbox("tree")
        if bbox:
            pad = 80
            self.canvas.configure(scrollregion=(bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad))
        self.set_status(f"{len(self._layout.nodes)} {i18n.tr('persons_in_view')}")

    def _animate_tree_in(self) -> None:
        """Sanfte Einblend-Animation: Der Baum waechst elastisch auf den Ziel-Zoom an."""
        try:
            if not self.canvas.winfo_exists():
                return
        except tk.TclError:
            return
        bbox = self.canvas.bbox("tree")
        if not bbox:
            return
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        steps = 9

        def step(i: int) -> None:
            try:
                if not self.canvas.winfo_exists():
                    return
            except tk.TclError:
                return
            t = (i + 1) / steps
            ease = 1.0 - (1.0 - t) ** 2
            target = self.scale * (0.86 + 0.14 * ease)
            cur = self._applied_tree_scale
            if abs(cur) > 1e-6 and abs(target - cur) > 1e-6:
                f = target / cur
                self.canvas.scale("tree", cx, cy, f, f)
                self._applied_tree_scale = target
            if i + 1 < steps:
                self._anim_after_id = self.after(26, lambda: step(i + 1))
            else:
                self._anim_after_id = None
                self.canvas.configure(scrollregion=self.canvas.bbox("tree") or (0, 0, 1, 1))

        self._anim_after_id = self.after(26, lambda: step(0))

    def _edge_color(self, edge, theme: dict) -> str:
        if edge.kind == "couple":
            rel = getattr(edge, "relation_type", "") or "married"
            if rel == "unmarried":
                return theme.get("couple_unmarried", theme["accent"])
            if rel in ("divorced", "separated"):
                return theme.get("couple_divorced", theme["line"])
            return theme.get("couple_married", theme["accent"])
        return theme["line"]

    def _draw_edge(self, e, theme: dict, curved: bool = False) -> None:
        style = getattr(e, "style", "solid") or "solid"
        color = self._edge_color(e, theme)
        lw = 2.4 if e.kind == "couple" else (2.0 if e.kind == "twin" else 1.8)
        dx = e.x2 - e.x1
        dy = e.y2 - e.y1
        halo = str(self.bg_color.get() or theme["bg"])

        if style == "double":
            length = math.hypot(dx, dy)
            if length > 0.01:
                off = 2.2
                nx = -dy / length * off
                ny = dx / length * off
                sub_lw = max(1.2, lw * 0.65)
                for sgn in (1.0, -1.0):
                    self.canvas.create_line(
                        e.x1 + nx * sgn, e.y1 + ny * sgn, e.x2 + nx * sgn, e.y2 + ny * sgn,
                        fill=halo, width=sub_lw + 3.0, tags=("tree",),
                    )
                for sgn in (1.0, -1.0):
                    self.canvas.create_line(
                        e.x1 + nx * sgn, e.y1 + ny * sgn, e.x2 + nx * sgn, e.y2 + ny * sgn,
                        fill=color, width=sub_lw, tags=("tree",),
                    )
            else:
                self.canvas.create_line(e.x1, e.y1, e.x2, e.y2, fill=halo, width=lw + 3.0, tags=("tree",))
                self.canvas.create_line(e.x1, e.y1, e.x2, e.y2, fill=color, width=lw, tags=("tree",))
        elif curved and e.kind != "couple" and abs(dx) > 4.0 and abs(dy) > 4.0:
            kwargs: dict = {
                "fill": color,
                "width": lw,
                "smooth": True,
                "splinesteps": 20,
                "tags": ("tree",),
            }
            halo_kwargs: dict = {
                "fill": halo,
                "width": lw + 3.2,
                "smooth": True,
                "splinesteps": 20,
                "tags": ("tree",),
            }
            if style == "dashed":
                kwargs["dash"] = (6, 4)
            elif style == "dotted":
                kwargs["dash"] = (2, 3)
            if abs(dy) >= abs(dx):
                my = (e.y1 + e.y2) / 2.0
                self.canvas.create_line(e.x1, e.y1, e.x1, my, e.x2, my, e.x2, e.y2, **halo_kwargs)
                self.canvas.create_line(e.x1, e.y1, e.x1, my, e.x2, my, e.x2, e.y2, **kwargs)
            else:
                mx = (e.x1 + e.x2) / 2.0
                self.canvas.create_line(e.x1, e.y1, mx, e.y1, mx, e.y2, e.x2, e.y2, **halo_kwargs)
                self.canvas.create_line(e.x1, e.y1, mx, e.y1, mx, e.y2, e.x2, e.y2, **kwargs)
        else:
            kwargs = {"fill": color, "width": lw, "tags": ("tree",)}
            if style == "dashed":
                kwargs["dash"] = (6, 4)
            elif style == "dotted":
                kwargs["dash"] = (2, 3)
            self.canvas.create_line(e.x1, e.y1, e.x2, e.y2, fill=halo, width=lw + 3.2, tags=("tree",))
            self.canvas.create_line(e.x1, e.y1, e.x2, e.y2, **kwargs)

        if e.label:
            if e.kind == "twin":
                mx, my = e.x1, e.y1
                pill_outline = theme.get("accent", color)
                txt_fill = theme.get("accent", theme["text"])
                font_spec = (UI_FONT, 7, "bold")
            else:
                mx = (e.x1 + e.x2) / 2.0
                my = (e.y1 + e.y2) / 2.0 - 13.0 if e.kind == "couple" else (e.y1 + e.y2) / 2.0
                pill_outline = color
                txt_fill = color if e.kind == "couple" else theme["subtext"]
                font_spec = (UI_FONT, 8, "bold") if e.kind == "couple" else (UI_FONT, 7)

            self._pending_pills.append((mx, my, e.label, pill_outline, txt_fill, font_spec))

    def _draw_legend(self, theme: dict) -> None:
        if not hasattr(self, "legend_canvas") or not self.legend_canvas.winfo_exists():
            return
        lc = self.legend_canvas
        lc.delete("all")
        bg = theme.get("ui_surface_alt", theme.get("header_bg", theme["bg"]))
        border_col = theme.get("ui_border", theme["line"])
        text_col = theme.get("ui_text", theme["text"])
        lc.configure(bg=bg)
        lc.create_line(0, 0, 2400, 0, fill=border_col, width=1)

        items = [
            (i18n.tr("legend_married"), "solid", theme.get("couple_married", theme["accent"])),
            (i18n.tr("legend_unmarried"), "dashed", theme.get("couple_unmarried", theme["accent"])),
            (i18n.tr("legend_partnership"), "double", theme.get("couple_married", theme["accent"])),
            (i18n.tr("legend_divorced"), "dotted", theme.get("couple_divorced", theme["line"])),
            (i18n.tr("legend_adopted"), "dashed", theme["line"]),
            (i18n.tr("legend_twins"), "twin", theme["line"]),
        ]
        cur_x = 12
        cy = 15
        for label, style, col in items:
            if style == "double":
                lc.create_line(cur_x, cy - 2, cur_x + 22, cy - 2, fill=col, width=1.4)
                lc.create_line(cur_x, cy + 2, cur_x + 22, cy + 2, fill=col, width=1.4)
            elif style == "twin":
                lc.create_line(cur_x + 3, cy + 4, cur_x + 11, cy - 4, fill=col, width=2.0)
                lc.create_line(cur_x + 11, cy - 4, cur_x + 19, cy + 4, fill=col, width=2.0)
            else:
                kw: dict = {"fill": col, "width": 2.2}
                if style == "dashed":
                    kw["dash"] = (5, 3)
                elif style == "dotted":
                    kw["dash"] = (2, 2)
                lc.create_line(cur_x, cy, cur_x + 22, cy, **kw)
            cur_x += 28
            tid = lc.create_text(
                cur_x, cy, text=label, anchor=tk.W, fill=text_col, font=(UI_FONT, 8)
            )
            bb = lc.bbox(tid)
            cur_x = (bb[2] if bb else cur_x + len(label) * 6) + 18

    def _draw_person(self, tree: FamilyTree, node, theme: dict) -> None:
        p = tree.get_person(node.person_id)
        if p is None:
            return
        x, y = node.x, node.y
        left, top = x - BOX_W / 2, y - BOX_H / 2
        right, bottom = x + BOX_W / 2, y + BOX_H / 2
        ptag = "person:" + p.id
        tags = ("tree", ptag)

        card_style = theme.get("card_style", "classic")
        card_r = float(theme.get("card_radius", 8.0))
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = theme.get(bar_key, theme["accent"])
        header_bg = theme.get("header_bg", fill)
        selected = p.id == self.selected_id
        outline = theme["accent"] if selected else theme["box_outline"]
        lw = 3.0 if selected else 1.5

        # Weicher Schatten (abgerundet passend zur Karte)
        shadow = theme.get("box_shadow")
        if shadow:
            sh_off = 4 if card_style in ("modern", "ornate") else 3
            self._create_rounded_rect(
                left + sh_off, top + sh_off, right + sh_off, bottom + sh_off,
                card_r, fill=shadow, outline="", tags=tags,
            )

        # Kartenkörper je nach card_style (mit weichen Ecken)
        content_left = left + 8
        content_top_shift = 0.0

        if card_style == "modern":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=tags
            )
            # Oberer Farbstreifen (leicht eingerückt, damit runde Ecken sauber bleiben)
            inset = max(4.0, card_r * 0.55)
            self._create_rounded_rect(
                left + inset, top + 2, right - inset, top + 7, 2.5,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 8
            content_top_shift = 3.0
        elif card_style == "double_border":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=tags
            )
            self._create_rounded_rect(
                left + 4, top + 4, right - 4, bottom - 4, max(0.0, card_r - 3.0),
                fill="", outline=theme["accent"], width=1.0, tags=tags,
            )
            self._create_rounded_rect(
                left + 6, top + 8, left + 10, bottom - 8, 2.0,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 14
        elif card_style == "banner":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=tags
            )
            inset = max(4.0, card_r * 0.5)
            self._create_rounded_rect(
                left + inset, top + 2, right - inset, top + 13, 4.0,
                fill=header_bg, outline="", tags=tags,
            )
            self._create_rounded_rect(
                left + inset + 2, top + 2, right - inset - 2, top + 6, 2.0,
                fill=bar_color, outline="", tags=tags,
            )
            self.canvas.create_line(
                left + inset, top + 14, right - inset, top + 14, fill=bar_color, width=1.0, tags=tags
            )
            content_left = left + 8
            content_top_shift = 6.0
        elif card_style == "ornate":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=tags
            )
            self._create_rounded_rect(
                left + 4, top + 4, right - 4, bottom - 4, max(0.0, card_r - 3.0),
                fill="", outline=theme["box_outline"], width=1.0, tags=tags,
            )
            c_sz = 5
            acc = theme["accent"]
            for cx, cy_c in (
                (left + 5, top + 5),
                (right - 5 - c_sz, top + 5),
                (left + 5, bottom - 5 - c_sz),
                (right - 5 - c_sz, bottom - 5 - c_sz),
            ):
                self.canvas.create_oval(
                    cx, cy_c, cx + c_sz, cy_c + c_sz, fill=acc, outline="", tags=tags
                )
            content_left = left + 12
        else:  # "classic"
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=tags
            )
            v_inset = max(5.0, card_r * 0.6)
            self._create_rounded_rect(
                left + 3, top + v_inset, left + 8, bottom - v_inset, 2.5,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 13

        # Foto-Thumbnail ODER charmanter runder Pastell-Monogramm-Avatar
        text_left = content_left
        cy = y + content_top_shift
        photo_drawn = False
        if p.photo and os.path.isfile(p.photo):
            img = _load_tk_image(p.photo, 44, 44)
            if img is not None:
                self._photo_refs.append(img)
                px = content_left + 21
                self.canvas.create_image(px, cy, image=img, tags=tags)
                text_left = content_left + 46
                photo_drawn = True

        if not photo_drawn:
            av_r = 16.0
            av_cx = content_left + av_r + 2.0
            av_fill = theme.get("box_fill", "#ffffff") if not theme.get("is_dark") else header_bg
            self.canvas.create_oval(
                av_cx - av_r, cy - av_r, av_cx + av_r, cy + av_r,
                fill=av_fill, outline=bar_color, width=1.8, tags=tags,
            )
            self.canvas.create_text(
                av_cx, cy, text=self._person_initials(p),
                fill=bar_color, font=(UI_FONT, 9, "bold"), tags=tags,
            )
            text_left = content_left + av_r * 2.0 + 7.0

        text_w = max(right - 8 - text_left, 40)
        text_cx = text_left + text_w / 2
        name_sub = p.display_name_changes()

        if name_sub:
            self.canvas.create_text(
                text_cx, cy - 17, text=p.full_name(), fill=theme["text"],
                font=(UI_FONT, 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 2, text=name_sub, fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 19, text=p.life_span(), fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
        else:
            self.canvas.create_text(
                text_cx, cy - 10, text=p.full_name(), fill=theme["text"],
                font=(UI_FONT, 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 13, text=p.life_span(), fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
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
