"""Tkinter-Oberfläche für Gideon's Stammbaum (Windows-Desktop-App)."""

from __future__ import annotations

import inspect
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from datetime import date, datetime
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
from .ai_research import (
    ResearchProposal,
    apply_research_proposal,
    build_archive_search_urls,
    build_research_prompt,
    find_missing_fields,
    parse_research_response,
    rank_research_candidates,
    run_ai_research,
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
from . import htmlexport as _htmlexport
from . import pdfexport as _pdfexport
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
    blend_hex,
    contrast_text_color,
    get_theme,
    get_theme_tokens,
    register_custom_theme,
    shift_hex,
    theme_supports_heritage_art,
)

try:
    from PIL import (
        Image as _PILImage,
        ImageDraw as _PILImageDraw,
        ImageOps as _PILImageOps,
        ImageTk as _PILImageTk,
    )
    HAS_PILLOW = True
except ImportError:  # pragma: no cover
    _PILImage = None
    _PILImageDraw = None
    _PILImageOps = None
    _PILImageTk = None
    HAS_PILLOW = False

PHOTO_EXTS_TK = (".png", ".gif", ".ppm", ".pgm")
PHOTO_EXTS_ALL = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ppm", ".pgm")

VIEW_KEYS = ("all", "descendants", "ancestors", "hourglass", "branch")
LAYOUT_KEYS = ("classic", "tree_up", "horizontal", "radial")
GENDER_KEYS = ("m", "f", "d")
UI_FONT = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"
UI_SERIF_FONT = "Georgia"

_shift_hex = shift_hex
_blend_hex = blend_hex
_contrast_text_color = contrast_text_color


def _enable_windows_dpi() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def _resource_path(rel_path: str) -> Path:
    try:
        from . import resource_path as _shared_resource_path
        return _shared_resource_path(rel_path)
    except Exception:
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
    if HAS_PILLOW and _PILImage is not None and _PILImageTk is not None:
        try:
            with _PILImage.open(path) as img:
                if _PILImageOps is not None:
                    img = _PILImageOps.exif_transpose(img)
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


def _load_circular_tk_image(path: str, diameter: int, border_color: str, border_w: int = 2):
    """Lädt ein Portrait als kreisförmiges Medaillon mit weichem Rand-Ring."""
    if not path or not os.path.isfile(path):
        return None
    d = max(12, int(diameter))
    bw = max(0, int(border_w))
    if (
        HAS_PILLOW
        and _PILImage is not None
        and _PILImageOps is not None
        and _PILImageDraw is not None
        and _PILImageTk is not None
    ):
        try:
            with _PILImage.open(path) as raw_img:
                img = _PILImageOps.exif_transpose(raw_img).convert("RGBA")
                inner_d = max(4, d - 2 * bw)
                fitted = _PILImageOps.fit(img, (inner_d, inner_d), method=_PILImage.Resampling.LANCZOS)
                ss = 4
                mask_hi = _PILImage.new("L", (inner_d * ss, inner_d * ss), 0)
                _PILImageDraw.Draw(mask_hi).ellipse(
                    (0, 0, inner_d * ss - 1, inner_d * ss - 1), fill=255
                )
                mask = mask_hi.resize((inner_d, inner_d), _PILImage.Resampling.LANCZOS)

                out = _PILImage.new("RGBA", (d, d), (0, 0, 0, 0))
                if bw > 0 and border_color:
                    bc = border_color.strip().lstrip("#")
                    if len(bc) == 6:
                        rgb = (int(bc[0:2], 16), int(bc[2:4], 16), int(bc[4:6], 16), 255)
                    else:
                        rgb = (156, 121, 67, 255)
                    ring_hi = _PILImage.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
                    _PILImageDraw.Draw(ring_hi).ellipse((0, 0, d * ss - 1, d * ss - 1), fill=rgb)
                    ring = ring_hi.resize((d, d), _PILImage.Resampling.LANCZOS)
                    out.paste(ring, (0, 0), ring)
                out.paste(fitted, (bw, bw), mask)
                return _PILImageTk.PhotoImage(out)
        except Exception:
            pass
    return _load_tk_image(path, d, d)


def _load_asset_tk_image(
    rel_path: str,
    max_w: int,
    max_h: int,
    *,
    opacity: float = 1.0,
    flip_x: bool = False,
    flip_y: bool = False,
    crop_fit: bool = False,
    rounded_radius: int = 0,
    tint_hex: str | None = None,
):
    """Lädt ein gebündeltes Grafik-Asset aus ``assets/`` mit optionaler Transparenz/Spiegelung.

    Gibt ``None`` zurück, falls die Datei fehlt oder das Bild nicht geladen werden kann
    (graceful fallback für Umgebungen ohne Pillow oder fehlende Assets).
    """
    asset_path = _resource_path(rel_path)
    if not asset_path.is_file():
        return None
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.01:
        return None
    mw = max(8, int(max_w))
    mh = max(8, int(max_h))
    if HAS_PILLOW and _PILImage is not None and _PILImageTk is not None:
        try:
            with _PILImage.open(str(asset_path)) as raw_img:
                img = raw_img.convert("RGBA")
                if crop_fit and _PILImageOps is not None:
                    img = _PILImageOps.fit(img, (mw, mh), method=_PILImage.Resampling.LANCZOS)
                else:
                    img.thumbnail((mw, mh), _PILImage.Resampling.LANCZOS)
                if flip_x:
                    img = img.transpose(_PILImage.Transpose.FLIP_LEFT_RIGHT)
                if flip_y:
                    img = img.transpose(_PILImage.Transpose.FLIP_TOP_BOTTOM)
                if tint_hex:
                    th = tint_hex.strip().lstrip("#")
                    if len(th) == 6:
                        rgb = (int(th[0:2], 16), int(th[2:4], 16), int(th[4:6], 16))
                        alpha_ch = img.getchannel("A")
                        tinted = _PILImage.new("RGBA", img.size, (*rgb, 255))
                        tinted.putalpha(alpha_ch)
                        img = tinted
                if rounded_radius > 0 and _PILImageDraw is not None:
                    w_i, h_i = img.size
                    rad = min(int(rounded_radius), w_i // 2, h_i // 2)
                    if rad > 0:
                        mask = _PILImage.new("L", (w_i, h_i), 0)
                        _PILImageDraw.Draw(mask).rounded_rectangle(
                            (0, 0, w_i - 1, h_i - 1), radius=rad, fill=255
                        )
                        existing_a = img.getchannel("A")
                        combined_a = _PILImage.new("L", (w_i, h_i), 0)
                        combined_a.paste(existing_a, (0, 0), mask)
                        img.putalpha(combined_a)
                if op < 0.999:
                    alpha = img.getchannel("A")
                    alpha = alpha.point(lambda a: int(round(a * op)))
                    img.putalpha(alpha)
                return _PILImageTk.PhotoImage(img)
        except Exception:
            return None
    if op >= 0.95 and not flip_x and not flip_y and not tint_hex:
        return _load_tk_image(str(asset_path), mw, mh)
    return None


class _Tooltip:
    """Leichtgewichtiges, thematisch abgestimmtes Hover-Tooltip für Tk-/ttk-Widgets."""

    def __init__(
        self,
        widget: tk.Widget,
        text: str | object,
        palette_fn=None,
        delay_ms: int = 420,
    ) -> None:
        self.widget = widget
        self.text = text
        self.palette_fn = palette_fn
        self.delay_ms = delay_ms
        self._after_id: str | None = None
        self._win: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def _schedule(self, _event=None) -> None:
        self._cancel()
        try:
            if self.widget.winfo_exists():
                self._after_id = self.widget.after(self.delay_ms, self._show)
        except tk.TclError:
            pass

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _on_destroy(self, _event=None) -> None:
        self._cancel()
        self._destroy_win()

    def _destroy_win(self) -> None:
        if self._win is not None:
            try:
                if self._win.winfo_exists():
                    self._win.destroy()
            except tk.TclError:
                pass
            self._win = None

    def hide(self, _event=None) -> None:
        self._cancel()
        self._destroy_win()

    def _show(self) -> None:
        self._after_id = None
        try:
            if not self.widget.winfo_exists() or not self.widget.winfo_ismapped():
                return
        except tk.TclError:
            return
        msg = self.text() if callable(self.text) else str(self.text or "")
        msg = msg.strip()
        if not msg:
            return

        pal = self.palette_fn() if callable(self.palette_fn) else {}
        bg = str(pal.get("ui_surface_alt", "#f3e7d1"))
        fg = str(pal.get("ui_text", "#2f241c"))
        border = str(pal.get("ui_border", "#c9b394"))

        self._destroy_win()
        try:
            win = tk.Toplevel(self.widget)
            win.wm_overrideredirect(True)
            try:
                win.wm_attributes("-topmost", True)
            except tk.TclError:
                pass
            win.configure(bg=border)
            lbl = tk.Label(
                win,
                text=msg,
                bg=bg,
                fg=fg,
                font=(UI_FONT, 8),
                padx=8,
                pady=4,
                justify=tk.LEFT,
                wraplength=280,
                relief=tk.FLAT,
                bd=0,
            )
            lbl.pack(padx=1, pady=1)
            win.update_idletasks()
            rx = self.widget.winfo_rootx() + 6
            ry = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            ww = win.winfo_reqwidth()
            wh = win.winfo_reqheight()
            if rx + ww > sw - 8:
                rx = max(8, sw - ww - 8)
            if ry + wh > sh - 8:
                ry = max(8, self.widget.winfo_rooty() - wh - 6)
            win.wm_geometry(f"+{rx}+{ry}")
            self._win = win
        except tk.TclError:
            self._destroy_win()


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
        self.ornaments_var = tk.BooleanVar(value=True)
        self.minimap_var = tk.BooleanVar(value=True)
        self._anim_after_id: str | None = None
        self._pending_pills: list[tuple] = []
        self._pan_start = [0, 0]
        self._drag_moved = False
        self._hovered_pid: str | None = None
        self._layout: Layout | None = None
        self._origin: tuple[float, float] = (0.0, 0.0)
        self._photo_refs: list = []
        self._canvas_asset_cache: dict[tuple, object] = {}
        self._brand_crest_ref = None
        self._welcome_banner_ref = None
        self._editor_photo_ref = None
        self._inspector_avatar_ref = None
        self._canvas_tooltip_after: str | None = None
        self._canvas_tooltip_win: tk.Toplevel | None = None
        self._minimap_frame: tk.Frame | None = None
        self._minimap_canvas: tk.Canvas | None = None
        self._minimap_bounds: tuple[float, float, float, float] | None = None
        self._minimap_scale_info: tuple[float, float, float, float] | None = None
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
        self._brand_label: ttk.Label | None = None
        self._stats_pill_label: ttk.Label | None = None
        self._undo_btn: ttk.Button | None = None
        self._redo_btn: ttk.Button | None = None
        self._theme_swatch_canvas: tk.Canvas | None = None
        self._portrait_avatar_canvas: tk.Canvas | None = None
        self._portrait_avatar_meta: tuple[str, str] | None = None
        self._welcome_icon_canvas: tk.Canvas | None = None
        self._base_status_text: str = i18n.tr("ready")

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
                icon_img = _load_asset_tk_image("assets/icon.png", 64, 64)
                if icon_img is None:
                    icon_img = tk.PhotoImage(file=str(png))
                self._icon_ref = icon_img
                self.iconphoto(True, icon_img)
        except Exception:
            pass

    def _get_cached_asset(
        self,
        rel_path: str,
        max_w: int,
        max_h: int,
        *,
        opacity: float = 1.0,
        flip_x: bool = False,
        flip_y: bool = False,
        crop_fit: bool = False,
        rounded_radius: int = 0,
        tint_hex: str | None = None,
    ):
        """Lädt ein Grafik-Asset mit In-Memory-Cache für flüssiges Neuzeichnen."""
        key = (
            rel_path,
            int(max_w),
            int(max_h),
            round(float(opacity), 2),
            bool(flip_x),
            bool(flip_y),
            bool(crop_fit),
            int(rounded_radius),
            str(tint_hex or ""),
        )
        if key not in self._canvas_asset_cache:
            if len(self._canvas_asset_cache) > 48:
                self._canvas_asset_cache.clear()
            self._canvas_asset_cache[key] = _load_asset_tk_image(
                rel_path,
                max_w,
                max_h,
                opacity=opacity,
                flip_x=flip_x,
                flip_y=flip_y,
                crop_fit=crop_fit,
                rounded_radius=rounded_radius,
                tint_hex=tint_hex,
            )
        return self._canvas_asset_cache[key]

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
        banner_bg = _blend_hex(ui_surface, ui_surface_alt, 0.55)
        pill_bg = _blend_hex(ui_surface_alt, ui_accent, 0.22 if is_dark else 0.14)
        danger_fg = "#ff9c9c" if is_dark else "#a83232"
        danger_bg = _blend_hex(ui_surface_alt, "#d44d4d", 0.24 if is_dark else 0.13)
        danger_hover = _blend_hex(ui_surface_alt, "#d44d4d", 0.36 if is_dark else 0.24)
        danger_border = "#d97878" if is_dark else "#c96a6a"
        quick_bg = _blend_hex(ui_surface_alt, ui_accent, 0.12 if is_dark else 0.08)
        quick_hover = _blend_hex(ui_surface_alt, ui_accent, 0.26 if is_dark else 0.18)
        quick_pressed = _blend_hex(ui_surface_alt, ui_accent, 0.36 if is_dark else 0.28)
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
            "banner_bg": banner_bg,
            "pill_bg": pill_bg,
            "danger_fg": danger_fg,
            "danger_bg": danger_bg,
            "danger_hover": danger_hover,
            "danger_border": danger_border,
            "quick_bg": quick_bg,
            "quick_hover": quick_hover,
            "quick_pressed": quick_pressed,
        }

    def _current_ui_palette(self) -> dict[str, object]:
        return self._ui_palette(get_theme(self.theme_name.get()))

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
        banner_bg = str(pal["banner_bg"])
        pill_bg = str(pal["pill_bg"])
        danger_fg = str(pal["danger_fg"])
        danger_bg = str(pal["danger_bg"])
        danger_hover = str(pal["danger_hover"])
        danger_border = str(pal["danger_border"])
        quick_bg = str(pal["quick_bg"])
        quick_hover = str(pal["quick_hover"])
        quick_pressed = str(pal["quick_pressed"])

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
        style.configure("Group.TFrame", background=ui_surface)
        style.configure("Banner.TFrame", background=banner_bg)
        style.configure("Sidebar.TFrame", background=ui_surface)
        style.configure("Status.TFrame", background=ui_surface_alt)

        # Labels
        style.configure("TLabel", background=ui_bg, foreground=ui_text, font=(UI_FONT, 9))
        style.configure("Toolbar.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 9))
        style.configure("GroupLabel.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 7, "bold"))
        style.configure("Banner.TLabel", background=banner_bg, foreground=ui_text, font=(UI_FONT, 9))
        style.configure("BannerMuted.TLabel", background=banner_bg, foreground=ui_muted, font=(UI_FONT, 8))
        style.configure("Brand.TLabel", background=banner_bg, foreground=ui_text, font=(UI_SERIF_FONT, 11, "bold"))
        style.configure("Pill.TLabel", background=pill_bg, foreground=ui_text, padding=(7, 2), font=(UI_FONT, 8, "bold"))
        style.configure("Sidebar.TLabel", background=ui_surface, foreground=ui_text, font=(UI_FONT, 9))
        style.configure("Muted.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 8))
        style.configure("Heading.TLabel", background=ui_surface, foreground=ui_text, font=(UI_SERIF_FONT, 11, "bold"))
        style.configure("Section.TLabel", background=ui_surface, foreground=ui_accent, font=(UI_SERIF_FONT, 9, "bold"))
        style.configure("WelcomeTitle.TLabel", background=ui_surface, foreground=ui_text, font=(UI_SERIF_FONT, 13, "bold"))
        style.configure("WelcomeSub.TLabel", background=ui_surface, foreground=ui_muted, font=(UI_FONT, 9))
        style.configure("Status.TLabel", background=ui_surface_alt, foreground=ui_muted, font=(UI_FONT, 8))

        # Buttons (flat cozy style with crisp hover)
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
            padding=(4, 3),
            width=0,
            font=(UI_FONT, 9),
        )
        style.map(
            "Toolbar.TButton",
            background=[("disabled", ui_surface), ("pressed", pressed_bg), ("active", ui_surface_alt)],
            foreground=[("disabled", ui_muted)],
            bordercolor=[("active", ui_border), ("pressed", ui_accent)],
        )

        style.configure(
            "Banner.TButton",
            background=banner_bg,
            foreground=ui_text,
            bordercolor=banner_bg,
            lightcolor=banner_bg,
            darkcolor=banner_bg,
            relief="flat",
            borderwidth=1,
            padding=(5, 3),
            width=0,
            font=(UI_FONT, 9),
        )
        style.map(
            "Banner.TButton",
            background=[("disabled", banner_bg), ("pressed", pressed_bg), ("active", ui_surface)],
            foreground=[("disabled", ui_muted)],
            bordercolor=[("active", ui_border), ("pressed", ui_accent)],
        )

        style.configure(
            "Quick.TButton",
            background=quick_bg,
            foreground=ui_text,
            bordercolor=ui_border,
            lightcolor=quick_bg,
            darkcolor=quick_bg,
            relief="flat",
            borderwidth=1,
            padding=(7, 3),
            width=0,
            font=(UI_FONT, 8),
        )
        style.map(
            "Quick.TButton",
            background=[("disabled", banner_bg), ("pressed", quick_pressed), ("active", quick_hover)],
            foreground=[("disabled", ui_muted)],
            bordercolor=[("active", ui_accent), ("pressed", ui_accent)],
        )

        style.configure(
            "Danger.TButton",
            background=ui_surface,
            foreground=danger_fg,
            bordercolor=ui_surface,
            lightcolor=ui_surface,
            darkcolor=ui_surface,
            relief="flat",
            borderwidth=1,
            padding=(4, 3),
            width=0,
            font=(UI_FONT, 9),
        )
        style.map(
            "Danger.TButton",
            background=[("disabled", ui_surface), ("pressed", danger_hover), ("active", danger_bg)],
            foreground=[("disabled", ui_muted), ("active", danger_fg)],
            bordercolor=[("active", danger_border), ("pressed", danger_fg)],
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
            padding=(8, 4),
            width=0,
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
            padding=(4, 3),
            width=0,
            font=(UI_FONT, 9),
        )
        style.map(
            "TMenubutton",
            background=[("active", ui_surface_alt), ("pressed", pressed_bg)],
            bordercolor=[("active", ui_border)],
        )

        style.configure(
            "Banner.TMenubutton",
            background=banner_bg,
            foreground=ui_text,
            arrowcolor=ui_text,
            bordercolor=banner_bg,
            lightcolor=banner_bg,
            darkcolor=banner_bg,
            relief="flat",
            borderwidth=1,
            padding=(5, 3),
            width=0,
            font=(UI_FONT, 9),
        )
        style.map(
            "Banner.TMenubutton",
            background=[("active", ui_surface), ("pressed", pressed_bg)],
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

        style.configure(
            "TSpinbox",
            fieldbackground=entry_bg,
            background=ui_surface_alt,
            foreground=ui_text,
            arrowcolor=ui_text,
            insertcolor=ui_text,
            bordercolor=ui_border,
            lightcolor=ui_border,
            darkcolor=ui_border,
            padding=(5, 4),
            font=(UI_FONT, 9),
        )
        style.map(
            "TSpinbox",
            fieldbackground=[("disabled", ui_surface_alt)],
            foreground=[("disabled", ui_muted)],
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
            "Toolbar.TCheckbutton",
            background=ui_surface,
            foreground=ui_text,
            indicatorcolor=entry_bg,
            indicatorrelief="flat",
            font=(UI_FONT, 9),
        )
        style.map(
            "Toolbar.TCheckbutton",
            background=[("active", ui_surface)],
            indicatorcolor=[("selected", ui_accent), ("active", hover_bg)],
            foreground=[("disabled", ui_muted)],
        )

        style.configure(
            "Bg.TCheckbutton",
            background=ui_bg,
            foreground=ui_text,
            indicatorcolor=entry_bg,
            indicatorrelief="flat",
            font=(UI_FONT, 9),
        )
        style.map(
            "Bg.TCheckbutton",
            background=[("active", ui_bg)],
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

        # LabelFrame & Card.TLabelframe & Separator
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
        style.configure(
            "Card.TLabelframe",
            background=ui_surface,
            bordercolor=ui_border,
            lightcolor=ui_border,
            darkcolor=ui_border,
            relief="solid",
            borderwidth=1,
            padding=(8, 6),
        )
        style.configure(
            "Card.TLabelframe.Label",
            background=ui_surface,
            foreground=ui_accent,
            font=(UI_SERIF_FONT, 9, "bold"),
        )
        style.configure("TSeparator", background=ui_border)
        style.configure("Card.TFrame", background=ui_surface_alt)
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=ui_surface_alt,
            background=ui_accent,
            bordercolor=ui_border,
            lightcolor=ui_accent,
            darkcolor=ui_accent,
            thickness=8,
        )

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

        # Non-ttk Tk widgets (Swatch, Inspector Portrait, Welcome Emblem, Minimap, Editor Text/Listboxes)
        self._draw_theme_swatch(theme)
        if self._portrait_avatar_canvas is not None and self._portrait_avatar_canvas.winfo_exists():
            self._draw_portrait_monogram(theme)
        if self._welcome_icon_canvas is not None and self._welcome_icon_canvas.winfo_exists():
            self._draw_welcome_emblem(theme)
        if self._minimap_frame is not None and self._minimap_frame.winfo_exists():
            self._minimap_frame.configure(bg=ui_border)
        if self._minimap_canvas is not None and self._minimap_canvas.winfo_exists():
            self._redraw_minimap(theme)
        for tc in list(self._tab_canvases):
            if tc.winfo_exists():
                tc.configure(bg=ui_surface)
        if self._notes_text is not None and self._notes_text.winfo_exists():
            self._style_tk_text(self._notes_text, theme)
        if self._events_listbox is not None and self._events_listbox.winfo_exists():
            self._style_tk_listbox(self._events_listbox, theme)
        if self._docs_listbox is not None and self._docs_listbox.winfo_exists():
            self._style_tk_listbox(self._docs_listbox, theme)

    def _draw_theme_swatch(self, theme: dict | None = None) -> None:
        sw = self._theme_swatch_canvas
        if sw is None or not sw.winfo_exists():
            return
        th = theme or get_theme(self.theme_name.get())
        pal = self._ui_palette(th)
        sw.delete("all")
        sw.configure(
            bg=str(th.get("bg", "#fbf4e6")),
            highlightbackground=str(pal["ui_border"]),
            highlightthickness=1,
        )
        sw.create_rectangle(0, 0, 18, 5, fill=str(th.get("accent", "#d46b50")), outline="")
        sw.create_oval(3, 8, 9, 14, fill=str(th.get("male_bar", "#528260")), outline="")
        sw.create_oval(10, 8, 16, 14, fill=str(th.get("female_bar", "#d46b50")), outline="")

    def _draw_portrait_monogram(self, theme: dict | None = None) -> None:
        c = self._portrait_avatar_canvas
        if c is None or not c.winfo_exists() or not self._portrait_avatar_meta:
            return
        initials, gender = self._portrait_avatar_meta
        th = theme or get_theme(self.theme_name.get())
        pal = self._ui_palette(th)
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(gender, "diverse_bar")
        bar_col = str(th.get(bar_key, th["accent"]))
        bg_card = str(pal["banner_bg"])
        av_fill = _blend_hex(str(th.get("box_fill", "#fffdf7")), bar_col, 0.16)
        halo_fill = _blend_hex(bg_card, bar_col, 0.14)
        c.delete("all")
        c.configure(bg=bg_card)
        c.create_oval(2, 2, 46, 46, fill=halo_fill, outline=_blend_hex(bg_card, bar_col, 0.40), width=1.0)
        c.create_oval(6, 6, 42, 42, fill=av_fill, outline=bar_col, width=2.0)
        init_col = str(th["text"]) if th.get("is_dark") else bar_col
        c.create_text(24, 24, text=initials, fill=init_col, font=(UI_SERIF_FONT, 12, "bold"))
        c.create_oval(36, 7, 42, 13, fill=str(th.get("accent", bar_col)), outline=bg_card, width=1.0)

    def _draw_welcome_emblem(self, theme: dict | None = None) -> None:
        c = self._welcome_icon_canvas
        if c is None or not c.winfo_exists():
            return
        th = theme or get_theme(self.theme_name.get())
        pal = self._ui_palette(th)
        ui_surface = str(pal["ui_surface"])
        acc = str(th.get("accent", "#d46b50"))
        leaf = str(th.get("male_bar", "#528260"))
        blossom = str(th.get("female_bar", acc))
        trunk = str(th.get("line", "#7a5a42"))
        soft_halo = _blend_hex(ui_surface, str(th.get("ornament_color", acc)), 0.45)
        soft_ring = _blend_hex(ui_surface, acc, 0.25)
        c.delete("all")
        c.configure(bg=ui_surface)
        c.create_oval(6, 6, 82, 82, fill=soft_halo, outline=soft_ring, width=1.4, dash=(3, 4))
        c.create_oval(24, 16, 64, 52, fill=_blend_hex(ui_surface, leaf, 0.30), outline="")
        c.create_oval(16, 26, 48, 54, fill=_blend_hex(ui_surface, leaf, 0.24), outline="")
        c.create_oval(40, 24, 72, 54, fill=_blend_hex(ui_surface, leaf, 0.24), outline="")
        c.create_line(44, 72, 44, 44, 34, 34, smooth=True, fill=trunk, width=3.2)
        c.create_line(44, 54, 54, 36, smooth=True, fill=trunk, width=2.4)
        c.create_oval(30, 26, 37, 33, fill=blossom, outline="")
        c.create_oval(51, 28, 57, 34, fill=acc, outline="")
        c.create_oval(41, 19, 47, 25, fill=blossom, outline="")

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

    def _brand_title_text(self) -> str:
        studio = "Familienatelier" if i18n.get_language() == "de" else "Family Studio"
        return studio if self._brand_crest_ref is not None else f"🌳 {studio}"

    def _update_stats_pill(self) -> None:
        if self._stats_pill_label is not None and self._stats_pill_label.winfo_exists():
            txt = i18n.tr("stats_pill").format(
                persons=len(self.tree.persons),
                families=len(self.tree.families),
            )
            self._stats_pill_label.configure(text=txt)

    def _update_toolbar_state(self) -> None:
        if self._undo_btn is not None and self._undo_btn.winfo_exists():
            self._undo_btn.configure(state="normal" if self._undo_stack else "disabled")
        if self._redo_btn is not None and self._redo_btn.winfo_exists():
            self._redo_btn.configure(state="normal" if self._redo_stack else "disabled")

    def _update_title(self) -> None:
        name = os.path.basename(self.current_file) if self.current_file else i18n.tr("new")
        mark = " *" if self._dirty else ""
        self.title(f"{i18n.tr('app_title')} {__version__} – {name}{mark}")
        if self._brand_label is not None and self._brand_label.winfo_exists():
            self._brand_label.configure(text=self._brand_title_text())
        self._update_toolbar_state()
        self._update_stats_pill()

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
        m_edit.add_command(label="Partnerschaften verwalten…", command=self.open_partnerships_manager)
        m_edit.add_command(label="Leere Partnerschaften bereinigen", command=self.cleanup_empty_partnerships)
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
        m_view.add_separator()
        orn_lbl = "🌿 Zierrahmen & Wasserzeichen" if i18n.get_language() == "de" else "🌿 Heritage Ornaments & Watermark"
        map_lbl = "🗺 Übersichtskarte (Minimap)" if i18n.get_language() == "de" else "🗺 Overview Minimap"
        m_view.add_checkbutton(
            label=orn_lbl, variable=self.ornaments_var, command=lambda: self.redraw(apply_first=False)
        )
        m_view.add_checkbutton(
            label=map_lbl, variable=self.minimap_var, command=self._update_minimap_visibility
        )
        menubar.add_cascade(label=i18n.tr("view"), menu=m_view)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label=i18n.tr("relationship_calc"), command=self.open_relationship_calculator)
        m_tools.add_command(label=i18n.tr("plausibility_check"), command=self.open_plausibility_check)
        m_tools.add_command(label=i18n.tr("calendar"), command=self.open_calendar)
        m_tools.add_separator()
        m_tools.add_command(
            label="🔍 KI-Recherche (fehlende Daten suchen)…",
            command=self.open_ai_research_dialog,
        )
        m_tools.add_separator()
        m_tools.add_command(label="Partnerschaften verwalten…", command=self.open_partnerships_manager)
        m_tools.add_command(label="Leere Partnerschaften bereinigen", command=self.cleanup_empty_partnerships)
        menubar.add_cascade(label=i18n.tr("tools"), menu=m_tools)

        m_ai = tk.Menu(menubar, tearoff=0)
        m_ai.add_command(
            label="🔍 KI-Recherche (fehlende Daten suchen)…",
            command=self.open_ai_research_dialog,
        )
        m_ai.add_separator()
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
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        for w in self.winfo_children():
            if not isinstance(w, tk.Menu):
                w.destroy()
        self._tab_canvases = []
        self._deactivate_tab_wheel()
        self._brand_label = None
        self._brand_crest_ref = None
        self._stats_pill_label = None
        self._undo_btn = None
        self._redo_btn = None
        self._theme_swatch_canvas = None
        self._minimap_frame = None
        self._minimap_canvas = None
        self._hide_canvas_tooltip()

        pal_fn = self._current_ui_palette

        # Zweizeilige, thematische Atelier-Werkzeugleiste
        tb_wrap = ttk.Frame(self, style="Toolbar.TFrame")
        tb_wrap.pack(side=tk.TOP, fill=tk.X)

        # Zeile 1: Warmes Atelier-Banner (Wappen + Marke + Live-Statistik + Datei + Werkzeuge + Export)
        tb1 = ttk.Frame(tb_wrap, style="Banner.TFrame")
        tb1.pack(side=tk.TOP, fill=tk.X)
        tb1_inner = ttk.Frame(tb1, style="Banner.TFrame")
        tb1_inner.pack(fill=tk.X, padx=10, pady=(6, 5))

        crest_img = self._get_cached_asset("assets/crest.png", 26, 26)
        if crest_img is None:
            crest_img = self._get_cached_asset("assets/icon.png", 24, 24)
        self._brand_crest_ref = crest_img
        if crest_img is not None:
            ttk.Label(tb1_inner, image=crest_img, style="Banner.TLabel").pack(side=tk.LEFT, padx=(0, 5))

        self._brand_label = ttk.Label(
            tb1_inner, text=self._brand_title_text(), style="Brand.TLabel"
        )
        self._brand_label.pack(side=tk.LEFT, padx=(0, 6))

        self._stats_pill_label = ttk.Label(tb1_inner, text="", style="Pill.TLabel")
        self._stats_pill_label.pack(side=tk.LEFT, padx=(0, 4))
        self._update_stats_pill()

        ttk.Separator(tb1_inner, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=2)

        def b1_btn(
            text: str, cmd, tip_key: str | None = None, style: str = "Banner.TButton", width: int | None = None
        ) -> ttk.Button:
            kw: dict = {"text": text, "command": cmd, "style": style}
            if width is not None:
                kw["width"] = width
            b = ttk.Button(tb1_inner, **kw)
            b.pack(side=tk.LEFT, padx=1)
            if tip_key:
                _Tooltip(b, lambda k=tip_key: i18n.tr(k), palette_fn=pal_fn)
            return b

        b1_btn(i18n.tr("new"), self.new_tree, "tip_new")
        b1_btn(i18n.tr("open"), self.open_file, "tip_open")
        b1_btn(i18n.tr("save"), self.save_file, "tip_save")
        self._undo_btn = b1_btn("↶", self.undo, "tip_undo", width=2)
        self._redo_btn = b1_btn("↷", self.redo, "tip_redo", width=2)

        ttk.Separator(tb1_inner, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=2)

        search_lbl = "🔍 Suche" if i18n.get_language() == "de" else "🔍 Search"
        b1_btn(search_lbl, self.open_search, "tip_search")
        b1_btn(i18n.tr("calendar_btn"), self.open_calendar, "tip_calendar")
        b1_btn(i18n.tr("family_book_btn"), self.open_chronicle_export_dialog, "tip_family_book")
        b1_btn(i18n.tr("print_export"), self.export_dialog, "tip_print_export", style="Accent.TButton")

        ai_mb = ttk.Menubutton(tb1_inner, text=i18n.tr("ai_btn"), style="Banner.TMenubutton")
        ai_tb_menu = tk.Menu(ai_mb, tearoff=0)
        ai_tb_menu.add_command(
            label="🔍 KI-Recherche (fehlende Daten suchen)…",
            command=self.open_ai_research_dialog,
        )
        ai_tb_menu.add_separator()
        ai_tb_menu.add_command(label=i18n.tr("ai_design"), command=self.open_ai_design_dialog)
        ai_tb_menu.add_command(label=i18n.tr("ai_quick_entry"), command=self.open_ai_quick_entry)
        ai_tb_menu.add_command(label=i18n.tr("ai_bio"), command=self.generate_ai_bio_for_selected)
        ai_tb_menu.add_command(label=i18n.tr("ai_chronicle"), command=self.open_chronicle_export_dialog)
        ai_tb_menu.add_separator()
        ai_tb_menu.add_command(label=i18n.tr("ai_settings"), command=self.open_ai_settings)
        ai_mb.configure(menu=ai_tb_menu)
        ai_mb.pack(side=tk.LEFT, padx=(2, 0))

        ttk.Separator(tb_wrap, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

        # Zeile 2: Klar gruppiertes Aktions- & Stil-Band
        tb2 = ttk.Frame(tb_wrap, style="Toolbar.TFrame")
        tb2.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 5))

        def make_group(caption_key: str) -> ttk.Frame:
            grp = ttk.Frame(tb2, style="Group.TFrame")
            grp.pack(side=tk.LEFT, padx=(0, 1))
            ttk.Label(grp, text=i18n.tr(caption_key).upper(), style="GroupLabel.TLabel").pack(
                anchor=tk.W, padx=3, pady=(0, 1)
            )
            row = ttk.Frame(grp, style="Group.TFrame")
            row.pack(anchor=tk.W)
            return row

        def g_btn(
            parent, text: str, cmd, tip_key: str | None = None, style: str = "Toolbar.TButton", width: int | None = None
        ) -> ttk.Button:
            kw: dict = {"text": text, "command": cmd, "style": style}
            if width is not None:
                kw["width"] = width
            b = ttk.Button(parent, **kw)
            b.pack(side=tk.LEFT, padx=1)
            if tip_key:
                _Tooltip(b, lambda k=tip_key: i18n.tr(k), palette_fn=pal_fn)
            return b

        # Gruppe 1: Familie
        g_fam = make_group("group_family")
        g_btn(g_fam, i18n.tr("add_person"), self.add_person, "tip_add_person")
        g_btn(g_fam, i18n.tr("add_partner"), self.add_partner, "tip_add_partner")
        g_btn(g_fam, i18n.tr("add_child"), self.add_child, "tip_add_child")
        g_btn(g_fam, i18n.tr("add_parent"), self.add_parent, "tip_add_parent")
        twin_short = "⋀ Zwilling" if i18n.get_language() == "de" else "⋀ Twin"
        g_btn(g_fam, twin_short, self.add_twin, "tip_add_twin")
        g_btn(g_fam, "🗑", self.delete_selected, "tip_delete", style="Danger.TButton", width=0)

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=3)

        # Gruppe 2: Stil & Ansicht (inkl. Live-Farbvorschau & konsolidiertem Hintergrund-Menü)
        g_style = make_group("group_style")
        self._theme_swatch_canvas = tk.Canvas(
            g_style, width=18, height=18, highlightthickness=1, bd=0
        )
        self._theme_swatch_canvas.pack(side=tk.LEFT, padx=(1, 2), pady=2)
        self._draw_theme_swatch(get_theme(self.theme_name.get()))

        theme_box = ttk.Combobox(
            g_style, textvariable=self.theme_name, values=list(THEMES), state="readonly", width=10
        )
        theme_box.pack(side=tk.LEFT, padx=1)
        theme_box.bind("<<ComboboxSelected>>", lambda _e: self.apply_design())
        _Tooltip(
            theme_box,
            lambda: "Farb- und Kartentheme wechseln" if i18n.get_language() == "de" else "Switch color & card theme",
            palette_fn=pal_fn,
        )
        self._theme_box = theme_box

        g_btn(g_style, i18n.tr("ai_design_btn"), self.open_ai_design_dialog, "tip_ai_design")

        bg_mb = ttk.Menubutton(g_style, text=i18n.tr("bg_menu_btn"))
        bg_menu = tk.Menu(bg_mb, tearoff=0)
        bg_menu.add_command(label=i18n.tr("bg_color"), command=self.choose_bg_color)
        bg_menu.add_command(label=i18n.tr("bg_image"), command=self.choose_bg_image)
        bg_menu.add_separator()
        bg_menu.add_command(label=i18n.tr("bg_reset"), command=self.reset_bg)
        bg_mb.configure(menu=bg_menu)
        bg_mb.pack(side=tk.LEFT, padx=1)

        layout_labels = [self._layout_label(k) for k in LAYOUT_KEYS]
        self.layout_style_var.set(self._layout_label(self.layout_style_key))
        layout_box = ttk.Combobox(
            g_style, textvariable=self.layout_style_var, state="readonly", width=10, values=layout_labels
        )
        layout_box.pack(side=tk.LEFT, padx=1)
        layout_box.bind("<<ComboboxSelected>>", self._on_layout_style_changed)
        _Tooltip(
            layout_box,
            lambda: "Stammbaum-Anordnung wählen" if i18n.get_language() == "de" else "Choose tree layout",
            palette_fn=pal_fn,
        )
        self._layout_box = layout_box

        view_labels = [self._view_label(k) for k in VIEW_KEYS]
        self.view_mode_var.set(self._view_label(self.view_mode_key))
        view_box = ttk.Combobox(
            g_style, textvariable=self.view_mode_var, state="readonly", width=9, values=view_labels
        )
        view_box.pack(side=tk.LEFT, padx=1)
        view_box.bind("<<ComboboxSelected>>", self._on_view_mode_changed)
        _Tooltip(
            view_box,
            lambda: "Sichtbaren Zweig / Fokus wählen" if i18n.get_language() == "de" else "Choose visible branch/scope",
            palette_fn=pal_fn,
        )

        ttk.Separator(tb2, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=3)

        # Gruppe 3: Zoom, Dekor & Animationen
        g_zoom = make_group("group_zoom")
        zm_out = g_btn(g_zoom, "−", lambda: self.zoom_step(1 / 1.15), width=0)
        _Tooltip(zm_out, lambda: i18n.tr("zoom_out"), palette_fn=pal_fn)
        zm_rst = g_btn(g_zoom, "100%", self.zoom_reset, width=0)
        _Tooltip(zm_rst, lambda: i18n.tr("zoom_reset"), palette_fn=pal_fn)
        zm_in = g_btn(g_zoom, "+", lambda: self.zoom_step(1.15), width=0)
        _Tooltip(zm_in, lambda: i18n.tr("zoom_in"), palette_fn=pal_fn)
        g_btn(g_zoom, f"⊡ {i18n.tr('zoom_fit')}", self.zoom_fit, "tip_zoom_fit")
        decor_lbl = "🌿 Dekor" if i18n.get_language() == "de" else "🌿 Decor"
        decor_cb = ttk.Checkbutton(
            g_zoom,
            text=decor_lbl,
            variable=self.ornaments_var,
            command=lambda: self.redraw(apply_first=False),
            style="Toolbar.TCheckbutton",
        )
        decor_cb.pack(side=tk.LEFT, padx=(3, 0))
        _Tooltip(
            decor_cb,
            lambda: (
                "Wasserzeichen & botanische Eck-Ornamente ein-/ausblenden"
                if i18n.get_language() == "de"
                else "Toggle heritage watermark & botanical corner ornaments"
            ),
            palette_fn=pal_fn,
        )
        ttk.Checkbutton(
            g_zoom,
            text=i18n.tr("animations_toggle"),
            variable=self.animations_var,
            style="Toolbar.TCheckbutton",
        ).pack(side=tk.LEFT, padx=(2, 0))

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

        def _on_xscroll(first: str, last: str) -> None:
            xbar.set(first, last)
            self._update_minimap_viewport()

        def _on_yscroll(first: str, last: str) -> None:
            ybar.set(first, last)
            self._update_minimap_viewport()

        self.canvas.configure(xscrollcommand=_on_xscroll, yscrollcommand=_on_yscroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")

        # Interaktive Übersichtskarte (Minimap) unten rechts über dem Canvas
        cur_pal = self._ui_palette(get_theme(self.theme_name.get()))
        self._minimap_frame = tk.Frame(
            canvas_wrap, bg=str(cur_pal["ui_border"]), bd=0, highlightthickness=0
        )
        self._minimap_canvas = tk.Canvas(
            self._minimap_frame,
            width=174,
            height=112,
            bg=str(cur_pal["ui_surface"]),
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._minimap_canvas.pack(padx=1, pady=1)
        self._minimap_canvas.bind("<ButtonPress-1>", self._on_minimap_pan)
        self._minimap_canvas.bind("<B1-Motion>", self._on_minimap_pan)
        _Tooltip(
            self._minimap_canvas,
            lambda: (
                "Übersichtskarte: Klicken oder ziehen zum Navigieren"
                if i18n.get_language() == "de"
                else "Overview minimap: click or drag to pan"
            ),
            palette_fn=pal_fn,
        )

        self.legend_canvas = tk.Canvas(canvas_wrap, height=36, highlightthickness=0)
        self.legend_canvas.grid(row=2, column=0, columnspan=2, sticky="ew")

        ttk.Separator(main, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y)

        self.editor = ttk.Frame(main, width=390, style="Sidebar.TFrame")
        self.editor.pack(side=tk.RIGHT, fill=tk.Y)
        self.editor.pack_propagate(False)
        self._build_editor()

        # Statusleiste
        status_bar = ttk.Frame(self, style="Status.TFrame")
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(status_bar, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)
        self._base_status_text = i18n.tr("ready")
        self.status = ttk.Label(
            status_bar, text=self._base_status_text, anchor=tk.W, padding=(10, 4), style="Status.TLabel"
        )
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.zoom_label = ttk.Label(status_bar, text="100 %", padding=(10, 4), style="Status.TLabel")
        self.zoom_label.pack(side=tk.RIGHT)
        self._update_toolbar_state()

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
        self._inspector_avatar_ref = None
        self._portrait_avatar_canvas = None
        self._portrait_avatar_meta = None
        self._welcome_icon_canvas = None

        theme = get_theme(self.theme_name.get())
        pal = self._ui_palette(theme)
        pal_fn = self._current_ui_palette
        p = self.tree.get_person(self.selected_id) if self.selected_id else None

        if p is None:
            welcome = ttk.Frame(self.editor, padding=(16, 16, 16, 16), style="Sidebar.TFrame")
            welcome.pack(fill=tk.BOTH, expand=True)

            banner_img = self._get_cached_asset(
                "assets/gui_banner.png", 346, 148, crop_fit=True, rounded_radius=12
            )
            self._welcome_banner_ref = banner_img
            if banner_img is not None:
                banner_frame = tk.Frame(
                    welcome, bg=str(pal["ui_border"]), bd=0, highlightthickness=0
                )
                banner_frame.pack(pady=(0, 12))
                tk.Label(
                    banner_frame,
                    image=banner_img,
                    bg=str(pal["ui_surface"]),
                    bd=0,
                    highlightthickness=0,
                ).pack(padx=1, pady=1)
            else:
                self._welcome_icon_canvas = tk.Canvas(
                    welcome, width=88, height=88, highlightthickness=0, bd=0, bg=str(pal["ui_surface"])
                )
                self._welcome_icon_canvas.pack(pady=(6, 10))
                self._draw_welcome_emblem(theme)

            title_prefix = "" if self._brand_crest_ref is not None else "🌳 "
            ttk.Label(
                welcome,
                text=title_prefix + i18n.tr("welcome_title"),
                style="WelcomeTitle.TLabel",
                wraplength=340,
                justify=tk.CENTER,
            ).pack(pady=(0, 6))
            ttk.Label(
                welcome,
                text=i18n.tr("welcome_subtitle"),
                style="WelcomeSub.TLabel",
                wraplength=330,
                justify=tk.CENTER,
            ).pack(pady=(0, 16))

            starter_btns = ttk.Frame(welcome, style="Sidebar.TFrame")
            starter_btns.pack(fill=tk.X, padx=8)
            ttk.Button(
                starter_btns,
                text=i18n.tr("welcome_example"),
                command=self.load_example_tree,
                style="Accent.TButton",
            ).pack(fill=tk.X, pady=(0, 8))
            ttk.Button(
                starter_btns,
                text=i18n.tr("welcome_first_person"),
                command=self.add_person,
            ).pack(fill=tk.X, pady=(0, 8))
            ttk.Button(
                starter_btns,
                text=i18n.tr("welcome_open"),
                command=self.open_file,
            ).pack(fill=tk.X)

            ttk.Separator(welcome, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(16, 10))
            ttk.Label(
                welcome,
                text=i18n.tr("click_hint"),
                wraplength=320,
                justify=tk.CENTER,
                style="Muted.TLabel",
            ).pack(pady=(0, 10))

            tips_card = ttk.LabelFrame(
                welcome,
                text="Tastenkürzel" if i18n.get_language() == "de" else "Shortcuts",
                style="Card.TLabelframe",
            )
            tips_card.pack(fill=tk.X, padx=4, pady=(2, 0))
            tips_lines = (
                "Strg+F  Suche · Strg+Z / Y  Rückgängig\n"
                "Strg+P  Drucken / Export · Mausrad  Zoom\n"
                "Ziehen  Verschieben · Rechtsklick  Aktionen"
                if i18n.get_language() == "de"
                else "Ctrl+F  Search · Ctrl+Z / Y  Undo/Redo\n"
                "Ctrl+P  Print / Export · Wheel  Zoom\n"
                "Drag  Pan · Right-click  Quick actions"
            )
            ttk.Label(
                tips_card,
                text=tips_lines,
                style="Muted.TLabel",
                justify=tk.LEFT,
            ).pack(anchor=tk.W)
            return

        # Oberer Personen-Steckbrief mit Portrait-Medaillon & Schnellaktionen
        header_card = ttk.Frame(self.editor, padding=(12, 10, 12, 8), style="Banner.TFrame")
        header_card.pack(side=tk.TOP, fill=tk.X)

        top_row = ttk.Frame(header_card, style="Banner.TFrame")
        top_row.pack(fill=tk.X)

        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_col = str(theme.get(bar_key, theme["accent"]))
        avatar_img = (
            _load_circular_tk_image(p.photo, 48, border_color=bar_col, border_w=2)
            if p.photo
            else None
        )
        if avatar_img is not None:
            self._inspector_avatar_ref = avatar_img
            ttk.Label(top_row, image=avatar_img, style="Banner.TLabel").pack(
                side=tk.LEFT, padx=(0, 10), anchor=tk.N
            )
        else:
            self._portrait_avatar_meta = (self._person_initials(p), p.gender)
            self._portrait_avatar_canvas = tk.Canvas(
                top_row, width=48, height=48, highlightthickness=0, bd=0, bg=str(pal["banner_bg"])
            )
            self._portrait_avatar_canvas.pack(side=tk.LEFT, padx=(0, 10), anchor=tk.N)
            self._draw_portrait_monogram(theme)

        info_col = ttk.Frame(top_row, style="Banner.TFrame")
        info_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(
            info_col,
            text=p.full_name(),
            style="Brand.TLabel",
            wraplength=280,
        ).pack(anchor=tk.W)

        name_changes = p.display_name_changes()
        if name_changes:
            ttk.Label(
                info_col,
                text=name_changes,
                style="BannerMuted.TLabel",
                font=(UI_SERIF_FONT, 8, "italic"),
                wraplength=280,
            ).pack(anchor=tk.W, pady=(1, 0))

        ttk.Label(
            info_col,
            text=p.life_span(),
            style="BannerMuted.TLabel",
        ).pack(anchor=tk.W, pady=(1, 4))

        pills_row = ttk.Frame(info_col, style="Banner.TFrame")
        pills_row.pack(anchor=tk.W)
        n_children = len(self.tree.children(p.id))
        n_events = len(p.events)
        ttk.Label(
            pills_row,
            text=i18n.tr("person_children_count").format(n=n_children),
            style="Pill.TLabel",
        ).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Label(
            pills_row,
            text=i18n.tr("person_events_count").format(n=n_events),
            style="Pill.TLabel",
        ).pack(side=tk.LEFT)

        # Inline-Schnellaktionen direkt unter dem Steckbrief
        qa_row = ttk.Frame(header_card, style="Banner.TFrame")
        qa_row.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(
            qa_row, text=i18n.tr("add_partner"), command=self.add_partner, style="Quick.TButton"
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            qa_row, text=i18n.tr("add_child"), command=self.add_child, style="Quick.TButton"
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            qa_row, text=i18n.tr("add_parent"), command=self.add_parent, style="Quick.TButton"
        ).pack(side=tk.LEFT, padx=(0, 4))
        del_qa = ttk.Button(
            qa_row, text="🗑", width=3, command=self.delete_selected, style="Danger.TButton"
        )
        del_qa.pack(side=tk.RIGHT)
        _Tooltip(del_qa, lambda: i18n.tr("tip_delete"), palette_fn=pal_fn)

        research_qa = ttk.Button(
            header_card,
            text="🔍 KI-Recherche (fehlende Daten suchen)",
            command=lambda pid=p.id: self.open_ai_research_dialog(pid),
            style="Quick.TButton",
        )
        research_qa.pack(fill=tk.X, pady=(6, 0))
        _Tooltip(
            research_qa,
            lambda: "Fehlende Daten für diese Person per KI oder Archiv-Suche recherchieren",
            palette_fn=pal_fn,
        )

        ttk.Separator(self.editor, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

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

        # --- Tab 1: Person (sauber gruppiert in Card-Sektionen) ---
        def add_field(parent, label_key: str, key: str, value: str, row_idx: int) -> ttk.Entry:
            ttk.Label(parent, text=i18n.tr(label_key), style="Sidebar.TLabel").grid(
                row=row_idx, column=0, sticky="w", padx=4, pady=(5, 0)
            )
            var = tk.StringVar(value=value)
            ent = ttk.Entry(parent, textvariable=var)
            ent.grid(row=row_idx + 1, column=0, sticky="ew", padx=4, pady=(2, 2))
            ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())
            self._vars[key] = var
            return ent

        # Sektion 1: Name & Persönlichkeit
        sec_id = ttk.LabelFrame(
            tab_person, text=i18n.tr("section_identity"), style="Card.TLabelframe"
        )
        sec_id.pack(fill=tk.X, padx=6, pady=(6, 6))
        sec_id.columnconfigure(0, weight=1)

        self._given_entry = add_field(sec_id, "given_names", "given_names", p.given_names, 0)
        add_field(sec_id, "middle_names", "middle_names", getattr(p, "middle_names", ""), 2)

        init_birth_given = getattr(p, "birth_given_names", "").strip()
        self._given_changed_var = tk.BooleanVar(value=bool(init_birth_given))
        self._vars["birth_given_names"] = tk.StringVar(value=init_birth_given)

        birth_given_box = ttk.Frame(sec_id, style="Sidebar.TFrame")
        birth_given_box.columnconfigure(0, weight=1)
        ttk.Label(birth_given_box, text=i18n.tr("birth_given_names"), style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(2, 0)
        )
        bg_ent = ttk.Entry(birth_given_box, textvariable=self._vars["birth_given_names"])
        bg_ent.grid(row=1, column=0, sticky="ew", pady=(2, 2))
        bg_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        def toggle_birth_given() -> None:
            if self._given_changed_var and self._given_changed_var.get():
                birth_given_box.grid(row=5, column=0, sticky="ew", padx=(14, 4), pady=(0, 4))
                self._scroll_tab_to_widget(birth_given_box)
            else:
                birth_given_box.grid_remove()

        ttk.Checkbutton(
            sec_id,
            text=i18n.tr("given_name_changed"),
            variable=self._given_changed_var,
            command=toggle_birth_given,
        ).grid(row=4, column=0, sticky="w", padx=4, pady=(4, 2))
        toggle_birth_given()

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

        add_field(sec_id, "birth_name", "birth_name", init_birth_name, 6)

        self._surname_diff_var = tk.BooleanVar(value=init_surname_diff)
        self._vars["surname"] = tk.StringVar(value=init_current_surname)

        surname_box = ttk.Frame(sec_id, style="Sidebar.TFrame")
        surname_box.columnconfigure(0, weight=1)
        ttk.Label(surname_box, text=i18n.tr("surname"), style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(2, 0)
        )
        sn_ent = ttk.Entry(surname_box, textvariable=self._vars["surname"])
        sn_ent.grid(row=1, column=0, sticky="ew", pady=(2, 2))
        sn_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        def toggle_surname_diff() -> None:
            if self._surname_diff_var and self._surname_diff_var.get():
                surname_box.grid(row=9, column=0, sticky="ew", padx=(14, 4), pady=(0, 4))
                self._scroll_tab_to_widget(surname_box)
            else:
                surname_box.grid_remove()

        ttk.Checkbutton(
            sec_id,
            text=i18n.tr("surname_changed"),
            variable=self._surname_diff_var,
            command=toggle_surname_diff,
        ).grid(row=8, column=0, sticky="w", padx=4, pady=(4, 2))
        toggle_surname_diff()

        pair1 = ttk.Frame(sec_id, style="Sidebar.TFrame")
        pair1.grid(row=10, column=0, sticky="ew", padx=4, pady=(6, 2))
        pair1.columnconfigure(0, weight=1)
        pair1.columnconfigure(1, weight=2)
        ttk.Label(pair1, text=i18n.tr("title"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair1, text=i18n.tr("nickname"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["title"] = tk.StringVar(value=p.title)
        self._vars["nickname"] = tk.StringVar(value=p.nickname)
        ttk.Entry(pair1, textvariable=self._vars["title"]).grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Entry(pair1, textvariable=self._vars["nickname"]).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))

        ttk.Label(sec_id, text=i18n.tr("gender"), style="Sidebar.TLabel").grid(
            row=11, column=0, sticky="w", padx=4, pady=(6, 0)
        )
        self._vars["gender"] = tk.StringVar(value=self._gender_label(p.gender))
        ttk.Combobox(
            sec_id,
            textvariable=self._vars["gender"],
            state="readonly",
            values=[self._gender_label(k) for k in GENDER_KEYS],
        ).grid(row=12, column=0, sticky="ew", padx=4, pady=(2, 4))

        # Sektion 2: Lebensdaten (mit dezentem Datumsformat-Hinweis)
        sec_life = ttk.LabelFrame(
            tab_person, text=i18n.tr("section_life"), style="Card.TLabelframe"
        )
        sec_life.pack(fill=tk.X, padx=6, pady=(0, 6))
        sec_life.columnconfigure(0, weight=1)

        ttk.Label(sec_life, text=i18n.tr("date_hint"), style="Muted.TLabel").grid(
            row=0, column=0, sticky="e", padx=4, pady=(0, 2)
        )

        pair_b = ttk.Frame(sec_life, style="Sidebar.TFrame")
        pair_b.grid(row=1, column=0, sticky="ew", padx=4, pady=(2, 2))
        pair_b.columnconfigure(0, weight=1)
        pair_b.columnconfigure(1, weight=1)
        ttk.Label(pair_b, text=i18n.tr("birth_date"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair_b, text=i18n.tr("birth_place"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["birth_date"] = tk.StringVar(value=p.birth_date)
        self._vars["birth_place"] = tk.StringVar(value=p.birth_place)
        bd_ent = ttk.Entry(pair_b, textvariable=self._vars["birth_date"])
        bd_ent.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        bd_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())
        bp_ent = ttk.Entry(pair_b, textvariable=self._vars["birth_place"])
        bp_ent.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))
        bp_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        pair_d = ttk.Frame(sec_life, style="Sidebar.TFrame")
        pair_d.grid(row=2, column=0, sticky="ew", padx=4, pady=(6, 4))
        pair_d.columnconfigure(0, weight=1)
        pair_d.columnconfigure(1, weight=1)
        ttk.Label(pair_d, text=i18n.tr("death_date"), style="Sidebar.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(pair_d, text=i18n.tr("death_place"), style="Sidebar.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._vars["death_date"] = tk.StringVar(value=p.death_date)
        self._vars["death_place"] = tk.StringVar(value=p.death_place)
        dd_ent = ttk.Entry(pair_d, textvariable=self._vars["death_date"])
        dd_ent.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        dd_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())
        dp_ent = ttk.Entry(pair_d, textvariable=self._vars["death_place"])
        dp_ent.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))
        dp_ent.bind("<Return>", lambda _e: self.apply_editor_and_commit())

        # Sektion 3: Biografie & Notizen (korrektes tk.Text ohne textvariable!)
        sec_notes = ttk.LabelFrame(
            tab_person, text=i18n.tr("section_notes"), style="Card.TLabelframe"
        )
        sec_notes.pack(fill=tk.X, padx=6, pady=(0, 10))
        sec_notes.columnconfigure(0, weight=1)

        notes_frame = ttk.Frame(sec_notes, style="Sidebar.TFrame")
        notes_frame.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 4))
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
        ).pack(fill=tk.X, pady=(0, 4))
        ttk.Button(
            rel_link_btns, text="Partnerschaften verwalten…", command=self.open_partnerships_manager
        ).pack(fill=tk.X)

        empty_fams_count = len(self.tree.find_empty_families(include_childless_only=True))
        if empty_fams_count > 0:
            ttk.Button(
                rel_link_btns,
                text=f"✨ Leere Partnerschaften bereinigen ({empty_fams_count})",
                command=self.cleanup_empty_partnerships,
                style="Accent.TButton",
            ).pack(fill=tk.X, pady=(4, 0))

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
                valid_children = [cid for cid in fam.child_ids if cid in self.tree.persons]
                if others:
                    partner_name = " & ".join(others)
                elif not valid_children:
                    partner_name = "(Ohne Partner – leer)"
                else:
                    partner_name = i18n.tr("single_parent_label")
                title_txt = i18n.tr("partnership_numbered").format(n=idx, name=partner_name)
                box = ttk.LabelFrame(tab_family, text=title_txt, style="Card.TLabelframe")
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

                ttk.Label(box, text=f"❝ {i18n.tr('trauvers')}", style="Section.TLabel").grid(
                    row=6, column=0, columnspan=2, sticky="w", pady=(6, 0)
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

                # Aktionsleiste pro Partnerschaft: + Kind, Zwillinge… & Partnerschaft löschen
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
                ttk.Button(
                    fam_actions,
                    text="🗑 Partnerschaft löschen",
                    command=lambda fid=fam.id: self.delete_partnership(fid),
                    style="Danger.TButton",
                ).pack(side=tk.RIGHT)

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
        self._events_listbox.bind("<Double-Button-1>", lambda _e: self.edit_event())

        ev_btns = ttk.Frame(tab_family, style="Sidebar.TFrame")
        ev_btns.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(ev_btns, text=i18n.tr("add_event"), command=self.add_event).pack(side=tk.LEFT)
        ttk.Button(ev_btns, text=i18n.tr("edit_event"), command=self.edit_event).pack(side=tk.LEFT, padx=6)
        ttk.Button(ev_btns, text=i18n.tr("remove_event"), command=self.remove_event).pack(side=tk.LEFT, padx=6)

        # --- Tab 3: Foto & Dokumente ---
        ttk.Label(tab_media, text=i18n.tr("photo"), style="Section.TLabel").pack(anchor=tk.W, padx=8, pady=(8, 4))
        preview_frame = ttk.Frame(tab_media, style="Sidebar.TFrame")
        preview_frame.pack(fill=tk.X, padx=8, pady=4)
        self._editor_photo_ref = (
            _load_circular_tk_image(p.photo, 112, border_color=bar_col, border_w=3)
            if p.photo
            else None
        )
        if self._editor_photo_ref is not None:
            ttk.Label(preview_frame, image=self._editor_photo_ref, style="Sidebar.TLabel").pack(pady=4)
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
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._zoom_at(1.12, e.x, e.y))
        self.canvas.bind("<Button-5>", lambda e: self._zoom_at(1 / 1.12, e.x, e.y))
        self.canvas.bind("<Configure>", lambda _e: self._update_minimap_viewport())

    def _hide_canvas_tooltip(self) -> None:
        if self._canvas_tooltip_after is not None:
            try:
                self.after_cancel(self._canvas_tooltip_after)
            except Exception:
                pass
            self._canvas_tooltip_after = None
        if self._canvas_tooltip_win is not None:
            try:
                if self._canvas_tooltip_win.winfo_exists():
                    self._canvas_tooltip_win.destroy()
            except tk.TclError:
                pass
            self._canvas_tooltip_win = None

    def _schedule_canvas_tooltip(self, pid: str, rx: int, ry: int) -> None:
        self._hide_canvas_tooltip()
        try:
            self._canvas_tooltip_after = self.after(
                480, lambda p=pid, x=rx, y=ry: self._show_canvas_person_tooltip(p, x, y)
            )
        except tk.TclError:
            pass

    def _show_canvas_person_tooltip(self, pid: str, rx: int, ry: int) -> None:
        self._canvas_tooltip_after = None
        if self._drag_moved or self._hovered_pid != pid:
            return
        p = self.tree.get_person(pid)
        if p is None:
            return
        theme = get_theme(self.theme_name.get())
        pal = self._ui_palette(theme)
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_col = str(theme.get(bar_key, pal["ui_accent"]))
        bg = str(pal["ui_surface"])
        fg = str(pal["ui_text"])
        muted = str(pal["ui_muted"])
        border = str(pal["ui_border"])

        lines: list[tuple[str, str, tuple]] = []
        lines.append((p.full_name(), fg, (UI_SERIF_FONT, 10, "bold")))
        name_sub = p.display_name_changes()
        if name_sub:
            lines.append((name_sub, muted, (UI_SERIF_FONT, 8, "italic")))
        span = p.life_span()
        if span:
            lines.append((span, muted, (UI_FONT, 8)))
        places: list[str] = []
        if (p.birth_place or "").strip():
            places.append(f"* {p.birth_place.strip()}")
        if (p.death_place or "").strip():
            places.append(f"† {p.death_place.strip()}")
        if places:
            lines.append(("  ·  ".join(places), muted, (UI_FONT, 8)))

        spouses = self.tree.spouses(p.id)
        children = self.tree.children(p.id)
        rel_parts: list[str] = []
        if spouses:
            rel_parts.append(
                f"{len(spouses)} Partner" if i18n.get_language() == "de" else f"{len(spouses)} partner(s)"
            )
        if children:
            rel_parts.append(
                f"{len(children)} Kind(er)" if i18n.get_language() == "de" else f"{len(children)} child(ren)"
            )
        if rel_parts:
            lines.append((" · ".join(rel_parts), bar_col, (UI_FONT, 8, "bold")))

        note_raw = (p.notes or "").strip().splitlines()
        if note_raw:
            preview = note_raw[0].strip()
            if len(preview) > 54:
                preview = preview[:53].rstrip() + "…"
            if preview:
                lines.append((f"„{preview}“", muted, (UI_SERIF_FONT, 8, "italic")))

        self._hide_canvas_tooltip()
        try:
            win = tk.Toplevel(self)
            win.wm_overrideredirect(True)
            try:
                win.wm_attributes("-topmost", True)
            except tk.TclError:
                pass
            win.configure(bg=border)
            inner = tk.Frame(win, bg=bg, bd=0)
            inner.pack(padx=1, pady=1)
            tk.Frame(inner, bg=bar_col, height=3).pack(fill=tk.X)
            body = tk.Frame(inner, bg=bg, padx=9, pady=6)
            body.pack(fill=tk.BOTH)
            for txt, col, fnt in lines:
                tk.Label(
                    body, text=txt, bg=bg, fg=col, font=fnt, justify=tk.LEFT, wraplength=260, anchor="w"
                ).pack(anchor="w")
            win.update_idletasks()
            x = rx + 14
            y = ry + 14
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            ww = win.winfo_reqwidth()
            wh = win.winfo_reqheight()
            if x + ww > sw - 10:
                x = max(10, rx - ww - 14)
            if y + wh > sh - 10:
                y = max(10, ry - wh - 14)
            win.wm_geometry(f"+{x}+{y}")
            self._canvas_tooltip_win = win
        except tk.TclError:
            self._hide_canvas_tooltip()

    def _update_minimap_visibility(self) -> None:
        if self._minimap_frame is None or not self._minimap_frame.winfo_exists():
            return
        show = bool(self.minimap_var.get()) and bool(self._layout and len(self._layout.nodes) >= 4)
        if show:
            self._minimap_frame.place(relx=1.0, rely=1.0, x=-24, y=-54, anchor="se")
            self._minimap_frame.lift()
            self._redraw_minimap()
        else:
            self._minimap_frame.place_forget()

    def _redraw_minimap(self, theme: dict | None = None) -> None:
        mc = self._minimap_canvas
        if mc is None or not mc.winfo_exists():
            return
        if not self._layout or not self._layout.nodes:
            mc.delete("all")
            self._minimap_bounds = None
            self._minimap_scale_info = None
            return
        th = theme or get_theme(self.theme_name.get())
        tokens = get_theme_tokens(th)
        mc.delete("all")
        mc.configure(bg=str(tokens["minimap_bg"]))

        mw = max(int(mc["width"]), 160)
        mh = max(int(mc["height"]), 96)
        xs = [n.x for n in self._layout.nodes]
        ys = [n.y for n in self._layout.nodes]
        min_x = min(xs) - BOX_W * 0.7
        max_x = max(xs) + BOX_W * 0.7
        min_y = min(ys) - BOX_H * 1.2
        max_y = max(ys) + BOX_H * 0.8
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)
        pad = 10.0
        sc = min((mw - 2 * pad) / span_x, (mh - 2 * pad) / span_y)
        off_x = (mw - span_x * sc) / 2.0 - min_x * sc
        off_y = (mh - span_y * sc) / 2.0 - min_y * sc
        self._minimap_bounds = (min_x, min_y, max_x, max_y)
        self._minimap_scale_info = (sc, off_x, off_y, 0.0)

        edge_col = str(tokens["border_soft"])
        for e in self._layout.edges:
            mc.create_line(
                e.x1 * sc + off_x,
                e.y1 * sc + off_y,
                e.x2 * sc + off_x,
                e.y2 * sc + off_y,
                fill=edge_col,
                width=1.0,
            )

        acc = str(th.get("accent", "#d46b50"))
        for n in self._layout.nodes:
            p = self.tree.get_person(n.person_id)
            bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender if p else "d", "diverse_bar")
            col = acc if n.person_id == self.selected_id else str(th.get(bar_key, acc))
            nx = n.x * sc + off_x
            ny = n.y * sc + off_y
            nw = max(4.0, BOX_W * sc * 0.45)
            nh = max(2.5, BOX_H * sc * 0.45)
            mc.create_rectangle(
                nx - nw,
                ny - nh,
                nx + nw,
                ny + nh,
                fill=col,
                outline=str(th.get("text", "#222222")) if n.person_id == self.selected_id else "",
                width=1.0 if n.person_id == self.selected_id else 0.0,
            )
        self._update_minimap_viewport()

    def _update_minimap_viewport(self) -> None:
        mc = self._minimap_canvas
        if (
            mc is None
            or not mc.winfo_exists()
            or not self._minimap_frame
            or not self._minimap_frame.winfo_ismapped()
            or self._minimap_scale_info is None
        ):
            return
        mc.delete("viewport")
        try:
            x0_f, x1_f = self.canvas.xview()
            y0_f, y1_f = self.canvas.yview()
            sr_raw = self.canvas.cget("scrollregion")
            if not sr_raw:
                return
            sr = [float(v) for v in str(sr_raw).split()]
            if len(sr) != 4:
                return
        except Exception:
            return
        sc, off_x, off_y, _ = self._minimap_scale_info
        tree_sc = max(self._applied_tree_scale, 1e-4)
        sr_w = max(sr[2] - sr[0], 1.0)
        sr_h = max(sr[3] - sr[1], 1.0)
        vx1 = (sr[0] + x0_f * sr_w) / tree_sc
        vx2 = (sr[0] + x1_f * sr_w) / tree_sc
        vy1 = (sr[1] + y0_f * sr_h) / tree_sc
        vy2 = (sr[1] + y1_f * sr_h) / tree_sc

        mw = float(mc["width"])
        mh = float(mc["height"])
        rx1 = max(2.0, min(mw - 2.0, vx1 * sc + off_x))
        ry1 = max(2.0, min(mh - 2.0, vy1 * sc + off_y))
        rx2 = max(rx1 + 8.0, min(mw - 2.0, vx2 * sc + off_x))
        ry2 = max(ry1 + 6.0, min(mh - 2.0, vy2 * sc + off_y))
        tokens = get_theme_tokens(self.theme_name.get())
        mc.create_rectangle(
            rx1,
            ry1,
            rx2,
            ry2,
            outline=str(tokens["minimap_viewport"]),
            width=1.6,
            tags=("viewport",),
        )

    def _on_minimap_pan(self, e) -> None:
        if self._minimap_scale_info is None:
            return
        sc, off_x, off_y, _ = self._minimap_scale_info
        if sc <= 1e-6:
            return
        world_x = (e.x - off_x) / sc
        world_y = (e.y - off_y) / sc
        try:
            sr_raw = self.canvas.cget("scrollregion")
            sr = [float(v) for v in str(sr_raw).split()]
            if len(sr) != 4:
                return
            x0_f, x1_f = self.canvas.xview()
            y0_f, y1_f = self.canvas.yview()
        except Exception:
            return
        tree_sc = max(self._applied_tree_scale, 1e-4)
        sr_w = max(sr[2] - sr[0], 1.0)
        sr_h = max(sr[3] - sr[1], 1.0)
        cx = world_x * tree_sc
        cy = world_y * tree_sc
        fx = (cx - sr[0]) / sr_w - (x1_f - x0_f) / 2.0
        fy = (cy - sr[1]) / sr_h - (y1_f - y0_f) / 2.0
        self.canvas.xview_moveto(max(0.0, min(1.0, fx)))
        self.canvas.yview_moveto(max(0.0, min(1.0, fy)))
        self._update_minimap_viewport()

    def _on_canvas_motion(self, e) -> None:
        if self._drag_moved:
            self._hide_canvas_tooltip()
            return
        pid = self._person_at_screen_pos(e.x, e.y)
        if pid == self._hovered_pid:
            return
        self._hovered_pid = pid
        self.canvas.delete("hover_ring")
        self._hide_canvas_tooltip()
        if not pid:
            self.canvas.configure(cursor="")
            self.set_status(self._base_status_text)
            return
        self.canvas.configure(cursor="hand2")
        theme = get_theme(self.theme_name.get())
        page_bg = str(self.bg_color.get() or theme["bg"])
        acc = str(theme.get("accent", "#d46b50"))
        hover_col = _blend_hex(page_bg, acc, 0.58)
        bbox = self.canvas.bbox(f"card:{pid}")
        if bbox:
            pad = max(2.5, 4.0 * self._applied_tree_scale)
            card_r = float(theme.get("card_radius", 8.0))
            rad = 0.0 if card_r <= 0.0 else max(2.0, card_r * self._applied_tree_scale + 2.0)
            self._create_rounded_rect(
                bbox[0] - pad,
                bbox[1] - pad,
                bbox[2] + pad,
                bbox[3] + pad,
                rad,
                fill="",
                outline=hover_col,
                width=2.2,
                tags=("tree", "hover_ring"),
            )
            try:
                self.canvas.tag_lower("hover_ring", f"card:{pid}")
            except tk.TclError:
                pass
        p = self.tree.get_person(pid)
        if p is not None:
            span = f" {p.life_span()}" if p.life_span() else ""
            self.set_status(
                f"{p.full_name()}{span}  ·  {i18n.tr('canvas_hover_hint')}",
                transient=True,
            )
            self._schedule_canvas_tooltip(pid, e.x_root, e.y_root)

    def _on_canvas_leave(self, _e=None) -> None:
        self._hide_canvas_tooltip()
        if self._hovered_pid is not None:
            self._hovered_pid = None
            self.canvas.delete("hover_ring")
            self.canvas.configure(cursor="")
            self.set_status(self._base_status_text)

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
        self._hide_canvas_tooltip()
        self._pan_start = [e.x, e.y]
        self._drag_moved = False
        self.canvas.scan_mark(e.x, e.y)

    def _on_drag(self, e) -> None:
        dx = abs(e.x - self._pan_start[0])
        dy = abs(e.y - self._pan_start[1])
        if dx + dy > 4:
            self._drag_moved = True
            self._hide_canvas_tooltip()
        if self._drag_moved:
            self.canvas.scan_dragto(e.x, e.y, gain=1)
            self._update_minimap_viewport()

    def _on_release(self, e) -> None:
        if self._drag_moved:
            self._update_minimap_viewport()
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
        self._hovered_pid = None
        self._hide_canvas_tooltip()
        self.canvas.delete("hover_ring")
        self.scale = new_scale
        self._applied_tree_scale = new_scale
        self.canvas.scale("tree", cx, cy, actual, actual)
        self.canvas.configure(scrollregion=self.canvas.bbox("tree") or (0, 0, 1, 1))
        self.zoom_label.configure(text=f"{int(round(self.scale * 100))} %")
        self._update_minimap_viewport()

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
        fit_w = max(self._layout.width + 96.0, 1.0)
        fit_h = max(self._layout.height + 140.0, 1.0)
        self.scale = max(0.25, min(1.5, cw / fit_w, ch / fit_h))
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
        pal = self._current_ui_palette()
        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("search"))
        dlg.geometry("420x460")
        dlg.transient(self)
        entry = ttk.Entry(dlg)
        entry.pack(fill=tk.X, padx=12, pady=(12, 8))
        entry.focus_set()

        frame = ttk.Frame(dlg)
        frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        lst = tk.Listbox(frame, font=(UI_FONT, 9))
        self._style_tk_listbox(lst)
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
                    lst.itemconfig(
                        tk.END,
                        {"fg": str(pal["ui_muted"]) if p.death_date else str(pal["ui_text"])},
                    )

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
        self._style_dialog(dlg)
        dlg.title(i18n.tr("timeline"))
        dlg.geometry("620x480")
        dlg.transient(self)
        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(
            frame, wrap=tk.WORD, padx=8, pady=8, font=("Consolas" if sys.platform == "win32" else "TkFixedFont", 10)
        )
        self._style_tk_text(text)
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
        self._style_dialog(dlg)
        dlg.title(i18n.tr("statistics"))
        dlg.geometry("500x500")
        dlg.transient(self)
        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(frame, wrap=tk.WORD, padx=12, pady=12, font=(UI_FONT, 10))
        self._style_tk_text(text)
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

        pal = self._current_ui_palette()
        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("relationship_calc"))
        dlg.geometry("520x420")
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

        result_lbl = ttk.Label(top, text="", font=(UI_SERIF_FONT, 11, "bold"), wraplength=460)
        detail_lbl = ttk.Label(top, text="", foreground=str(pal["ui_muted"]), wraplength=460)

        path_frame = ttk.LabelFrame(dlg, text="Verbindungspfad (Doppelklick zum Springen)", padding=8)
        path_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        path_lst = tk.Listbox(path_frame, font=(UI_FONT, 9))
        self._style_tk_listbox(path_lst)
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

    # ---------------------------------------------------------- Partnerschaften verwalten & bereinigen
    def delete_partnership(
        self,
        fam_id: str,
        *,
        parent: tk.Misc | None = None,
        confirm: bool = True,
    ) -> bool:
        """Löscht gezielt eine einzelne Partnerschaft (ohne Personen zu löschen), mit Undo."""
        fam = self.tree.families.get(fam_id)
        if fam is None:
            return False
        label = (
            self.tree.family_display_label(fam)
            if hasattr(self.tree, "family_display_label")
            else f"Partnerschaft {fam.id}"
        )
        if confirm:
            ok = messagebox.askyesno(
                "Partnerschaft löschen",
                f"Möchtest du diese Partnerschaft wirklich löschen?\n\n{label}\n\n"
                "(Die eingetragenen Personen bleiben erhalten.)",
                parent=parent or self,
            )
            if not ok:
                return False
        self.apply_editor_safely()
        self._push_undo()
        removed = self.tree.remove_family(fam_id)
        if not removed:
            return False
        self._build_editor()
        self.redraw(apply_first=False)
        self.set_status(f"Partnerschaft gelöscht: {label}")
        return True

    def cleanup_empty_partnerships(
        self,
        *,
        parent: tk.Misc | None = None,
        show_message: bool = True,
    ) -> int:
        """Bereinigt alle leeren/unvollständigen Partnerschaften per Ein-Klick (mit Undo)."""
        self.apply_editor_safely()
        empty_fams = self.tree.find_empty_families(include_childless_only=True)
        partnerless_children = (
            self.tree.find_partnerless_families_with_children()
            if hasattr(self.tree, "find_partnerless_families_with_children")
            else []
        )
        if not empty_fams:
            if show_message:
                if partnerless_children:
                    n_pc = len(partnerless_children)
                    if messagebox.askyesno(
                        "Leere Partnerschaften bereinigen",
                        "Es wurden keine kinderlosen leeren Partnerschaften gefunden.\n\n"
                        f"Allerdings gibt es noch {n_pc} partnerlose Partnerschaft(en) mit Kindern.\n"
                        "Möchtest du „Partnerschaften verwalten…“ öffnen, um sie gezielt zu prüfen oder zu löschen?",
                        parent=parent or self,
                    ):
                        self.open_partnerships_manager()
                else:
                    messagebox.showinfo(
                        "Leere Partnerschaften bereinigen",
                        "Keine leeren Partnerschaften gefunden – dein Stammbaum ist sauber!",
                        parent=parent or self,
                    )
            return 0

        self._push_undo()
        removed_ids = self.tree.cleanup_empty_families(include_childless_only=True)
        count = len(removed_ids)
        self._build_editor()
        self.redraw(apply_first=False)
        self.set_status(f"{count} leere Partnerschaft(en) bereinigt.")
        if show_message:
            extra = ""
            if partnerless_children:
                extra = (
                    f"\n\nHinweis: {len(partnerless_children)} partnerlose Partnerschaft(en) mit Kindern "
                    "wurden aus Sicherheitsgründen behalten und können unter „Partnerschaften verwalten…“ geprüft werden."
                )
            messagebox.showinfo(
                "Leere Partnerschaften bereinigt",
                f"{count} leere Partnerschaft(en) wurden erfolgreich entfernt.\n"
                "(Mit Strg+Z / Rückgängig kannst du dies jederzeit rückgängig machen.)"
                + extra,
                parent=parent or self,
            )
        return count

    def open_partnerships_manager(self) -> tk.Toplevel:
        """Übersichtsdialog für alle Partnerschaften (inkl. leerer/partnerloser Einträge)."""
        self.apply_editor_safely()
        pal = self._current_ui_palette()
        is_dark = bool(pal["is_dark"])

        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title("Partnerschaften verwalten")
        dlg.geometry("680x480")
        dlg.minsize(540, 380)
        dlg.transient(self)

        header = ttk.Frame(dlg, padding=(12, 10, 12, 6))
        header.pack(fill=tk.X)
        summary_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=summary_var, font=(UI_FONT, 9, "bold")).pack(anchor=tk.W)
        only_empty_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            header,
            text="Nur leere oder partnerlose Partnerschaften anzeigen",
            variable=only_empty_var,
            style="Bg.TCheckbutton",
        ).pack(anchor=tk.W, pady=(4, 0))

        # Untere Aktionsleiste
        btns = ttk.Frame(dlg, padding=(12, 8, 12, 12))
        btns.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(dlg, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X)

        frame = ttk.Frame(dlg, padding=(12, 4, 12, 8))
        frame.pack(fill=tk.BOTH, expand=True)
        lst = tk.Listbox(frame, font=(UI_FONT, 9))
        self._style_tk_listbox(lst)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=lst.yview)
        lst.configure(yscrollcommand=sb.set)
        lst.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        fam_ids: list[str] = []

        def refresh_list() -> None:
            fam_ids.clear()
            lst.delete(0, tk.END)
            all_fams = list(self.tree.families.values())
            empty_set = {f.id for f in self.tree.find_empty_families(include_childless_only=True)}
            pc_set = {
                f.id
                for f in (
                    self.tree.find_partnerless_families_with_children()
                    if hasattr(self.tree, "find_partnerless_families_with_children")
                    else []
                )
            }
            summary_var.set(
                f"Gesamt: {len(all_fams)} Partnerschaft(en) · "
                f"{len(empty_set)} leer/unvollständig · {len(pc_set)} partnerlos mit Kindern"
            )
            only_empty = bool(only_empty_var.get())
            for fam in all_fams:
                is_empty = fam.id in empty_set
                is_pc = fam.id in pc_set
                if only_empty and not (is_empty or is_pc):
                    continue
                fam_ids.append(fam.id)
                label = (
                    self.tree.family_display_label(fam)
                    if hasattr(self.tree, "family_display_label")
                    else fam.id
                )
                if is_empty:
                    prefix = "[LEER]  "
                    fg = "#ff8a8a" if is_dark else "#b02a2a"
                elif is_pc:
                    prefix = "[OHNE PARTNER]  "
                    fg = "#f5c56b" if is_dark else "#9c6500"
                else:
                    prefix = ""
                    fg = str(pal["ui_text"])
                lst.insert(tk.END, f"{prefix}{label}")
                lst.itemconfig(tk.END, {"fg": fg})
            if not fam_ids:
                lst.insert(
                    tk.END,
                    "Keine leeren/partnerlosen Partnerschaften vorhanden."
                    if only_empty
                    else "Keine Partnerschaften im Stammbaum vorhanden.",
                )
                lst.itemconfig(tk.END, {"fg": str(pal["ui_muted"])})

        def delete_selected_fam(*, confirm: bool = True) -> bool:
            sel = lst.curselection()
            if not sel or sel[0] >= len(fam_ids):
                return False
            fid = fam_ids[sel[0]]
            ok = self.delete_partnership(fid, parent=dlg, confirm=confirm)
            if ok:
                refresh_list()
            return ok

        def cleanup_empty(*, show_message: bool = True) -> int:
            removed = self.cleanup_empty_partnerships(parent=dlg, show_message=show_message)
            refresh_list()
            return removed

        def jump_to_partner(_event=None) -> None:
            sel = lst.curselection()
            if not sel or sel[0] >= len(fam_ids):
                return
            fam = self.tree.families.get(fam_ids[sel[0]])
            if not fam:
                return
            for pid in fam.partner_ids:
                if pid in self.tree.persons:
                    self.select_person(pid, center=True)
                    return

        only_empty_var.trace_add("write", lambda *_a: refresh_list())
        lst.bind("<Double-Button-1>", jump_to_partner)

        ttk.Button(
            btns,
            text="🗑 Ausgewählte Partnerschaft löschen",
            command=delete_selected_fam,
            style="Danger.TButton",
        ).pack(side=tk.LEFT)
        ttk.Button(
            btns,
            text="✨ Leere Partnerschaften bereinigen",
            command=cleanup_empty,
            style="Accent.TButton",
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(btns, text="Schließen", command=dlg.destroy).pack(side=tk.RIGHT)

        refresh_list()
        dlg._fam_ids = fam_ids
        dlg._listbox = lst
        dlg._only_empty_var = only_empty_var
        dlg._refresh_list = refresh_list
        dlg._delete_selected_fam = delete_selected_fam
        dlg._cleanup_empty = cleanup_empty
        return dlg

    def open_plausibility_check(self) -> tk.Toplevel:
        self.apply_editor_safely()
        pal = self._current_ui_palette()
        is_dark = bool(pal["is_dark"])

        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("plausibility_check"))
        dlg.geometry("680x470")
        dlg.minsize(540, 380)
        dlg.transient(self)

        header = ttk.Frame(dlg, padding=(12, 10, 12, 6))
        header.pack(fill=tk.X)
        summary_var = tk.StringVar(value="")
        ttk.Label(header, textvariable=summary_var, font=(UI_FONT, 9, "bold")).pack(anchor=tk.W)

        # Untere Aktionsleiste mit Ein-Klick-Bereinigung & gezieltem Löschen
        btns = ttk.Frame(dlg, padding=(12, 8, 12, 12))
        btns.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(dlg, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X)

        frame = ttk.Frame(dlg, padding=(12, 0, 12, 8))
        frame.pack(fill=tk.BOTH, expand=True)
        lst = tk.Listbox(frame, font=(UI_FONT, 9))
        self._style_tk_listbox(lst)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=lst.yview)
        lst.configure(yscrollcommand=sb.set)
        lst.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        sev_meta = {
            "error": ("[FEHLER]", "#ff8a8a" if is_dark else "#b02a2a"),
            "warning": ("[WARNUNG]", "#f5c56b" if is_dark else "#9c6500"),
            "info": ("[INFO]", "#7fc4f5" if is_dark else "#2b5b84"),
        }
        issues: list[dict] = []

        del_fam_btn = ttk.Button(
            btns,
            text="🗑 Markierte Partnerschaft löschen",
            style="Danger.TButton",
            state="disabled",
        )
        cleanup_btn = ttk.Button(
            btns,
            text="✨ Leere Partnerschaften bereinigen",
            style="Accent.TButton",
        )

        def refresh_issues() -> None:
            issues[:] = check_plausibility(self.tree)
            lst.delete(0, tk.END)
            errs = sum(1 for i in issues if i.get("severity") == "error")
            warns = sum(1 for i in issues if i.get("severity") == "warning")
            infos = sum(1 for i in issues if i.get("severity") == "info")
            summary_var.set(
                f"Gefunden: {errs} Fehler · {warns} Warnungen · {infos} Hinweise (Doppelklick springt zur Person)"
                if issues
                else "Keine Auffälligkeiten gefunden – der Stammbaum wirkt plausibel!"
            )
            for item in issues:
                tag, fg = sev_meta.get(item.get("severity", "info"), ("[INFO]", str(pal["ui_text"])))
                lst.insert(tk.END, f"{tag}  {item.get('message', '')}")
                lst.itemconfig(tk.END, {"fg": fg})
            empty_cnt = len(self.tree.find_empty_families(include_childless_only=True))
            cleanup_btn.configure(
                text=(
                    f"✨ Leere Partnerschaften bereinigen ({empty_cnt})"
                    if empty_cnt > 0
                    else "✨ Leere Partnerschaften bereinigen"
                )
            )
            update_del_btn_state()

        def update_del_btn_state(_event=None) -> None:
            sel = lst.curselection()
            if sel and sel[0] < len(issues) and issues[sel[0]].get("family_id"):
                del_fam_btn.configure(state="normal")
            else:
                del_fam_btn.configure(state="disabled")

        def delete_selected_issue_family(*, confirm: bool = True) -> bool:
            sel = lst.curselection()
            if not sel or sel[0] >= len(issues):
                return False
            fid = issues[sel[0]].get("family_id")
            if not fid:
                return False
            ok = self.delete_partnership(fid, parent=dlg, confirm=confirm)
            if ok:
                refresh_issues()
            return ok

        def do_cleanup_from_dialog(*, show_message: bool = True) -> int:
            removed = self.cleanup_empty_partnerships(parent=dlg, show_message=show_message)
            refresh_issues()
            return removed

        def jump_issue(_event=None) -> None:
            sel = lst.curselection()
            if not sel or sel[0] >= len(issues):
                return
            pids = issues[sel[0]].get("person_ids") or []
            if pids and pids[0] in self.tree.persons:
                self.select_person(pids[0], center=True)

        cleanup_btn.configure(command=do_cleanup_from_dialog)
        del_fam_btn.configure(command=delete_selected_issue_family)

        cleanup_btn.pack(side=tk.LEFT)
        del_fam_btn.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(
            btns,
            text="Partnerschaften verwalten…",
            command=self.open_partnerships_manager,
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(btns, text="Schließen", command=dlg.destroy).pack(side=tk.RIGHT)

        lst.bind("<<ListboxSelect>>", update_del_btn_state)
        lst.bind("<Double-Button-1>", jump_issue)
        refresh_issues()
        dlg._issues = issues
        dlg._listbox = lst
        dlg._refresh_issues = refresh_issues
        dlg._cleanup_empty = do_cleanup_from_dialog
        dlg._delete_selected_issue_family = delete_selected_issue_family
        return dlg

    def open_calendar(self) -> tk.Toplevel:
        self.apply_editor_safely()
        theme = get_theme(self.theme_name.get())
        pal = self._ui_palette(theme)
        mono_font = ("Consolas" if sys.platform == "win32" else "TkFixedFont", 9)

        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("calendar_dialog_title"))
        dlg.geometry("660x600")
        dlg.minsize(580, 480)
        dlg.transient(self)

        current_year = date.today().year
        year_var = tk.StringVar(value=str(current_year))
        include_deceased_var = tk.BooleanVar(value=False)
        dlg._year_var = year_var

        def parse_selected_year(show_error: bool = False) -> int | None:
            raw = year_var.get().strip()
            try:
                yr = int(raw)
            except (TypeError, ValueError):
                yr = 0
            if 1 <= yr <= 9999:
                return yr
            if show_error:
                messagebox.showerror(
                    i18n.tr("cal_export_failed"),
                    i18n.tr("cal_invalid_year"),
                    parent=dlg,
                )
            return None

        # Bottom Action Bar (always visible)
        bottom_wrap = ttk.Frame(dlg, padding=(12, 6, 12, 10))
        bottom_wrap.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(bottom_wrap, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 8))
        action_bar = ttk.Frame(bottom_wrap)
        action_bar.pack(fill=tk.X)

        def export_html_calendar() -> None:
            sel_year = parse_selected_year(show_error=True)
            if sel_year is None:
                return
            path = filedialog.asksaveasfilename(
                parent=dlg,
                title=i18n.tr("cal_export_html"),
                defaultextension=".html",
                initialfile=f"geburtstagskalender-{sel_year}.html",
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
                    title=f"{i18n.tr('cal_html_title')} {sel_year}",
                    reference_year=sel_year,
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
            sel_year = parse_selected_year(show_error=True)
            if sel_year is None:
                return
            path = filedialog.asksaveasfilename(
                parent=dlg,
                title=i18n.tr("cal_export_ics"),
                defaultextension=".ics",
                initialfile=f"geburtstage-{sel_year}.ics",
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
                    reference_year=sel_year,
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

        # Top Year Selector Bar
        year_bar = ttk.Frame(dlg, padding=(12, 10, 12, 2))
        year_bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(year_bar, text=i18n.tr("cal_year_label"), style="Section.TLabel").pack(side=tk.LEFT)
        year_spin = ttk.Spinbox(
            year_bar,
            from_=1900,
            to=2200,
            textvariable=year_var,
            width=7,
            command=lambda: refresh_all(silent=True),
        )
        year_spin.pack(side=tk.LEFT, padx=(6, 10))

        def set_year(target_year: int) -> None:
            year_var.set(str(target_year))
            refresh_all(silent=True)

        ttk.Button(
            year_bar,
            text=i18n.tr("cal_year_this").format(year=current_year),
            command=lambda: set_year(current_year),
            style="Quick.TButton",
        ).pack(side=tk.LEFT)
        ttk.Button(
            year_bar,
            text=i18n.tr("cal_year_next").format(year=current_year + 1),
            command=lambda: set_year(current_year + 1),
            style="Quick.TButton",
        ).pack(side=tk.LEFT, padx=(6, 0))

        # Notebook with 2 tabs
        nb = ttk.Notebook(dlg)
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=(6, 4))

        # --- Tab 1: Nächste Geburtstage & Jubiläen ---
        tab_upcoming = ttk.Frame(nb, padding=(10, 10, 10, 10))
        nb.add(tab_upcoming, text=i18n.tr("cal_tab_upcoming"))

        entries: list[dict] = []
        up_header_lbl = ttk.Label(tab_upcoming, text="", style="Section.TLabel")
        up_header_lbl.pack(anchor=tk.W, pady=(0, 6))

        up_frame = ttk.Frame(tab_upcoming)
        up_frame.pack(fill=tk.BOTH, expand=True)
        lst_up = tk.Listbox(up_frame, font=mono_font)
        self._style_tk_listbox(lst_up, theme)
        sb_up = ttk.Scrollbar(up_frame, orient=tk.VERTICAL, command=lst_up.yview)
        lst_up.configure(yscrollcommand=sb_up.set)
        lst_up.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb_up.pack(side=tk.RIGHT, fill=tk.Y)

        def refresh_upcoming(sel_year: int) -> None:
            lst_up.delete(0, tk.END)
            if sel_year == current_year:
                new_entries = upcoming_calendar(self.tree, limit=60)
                up_header_lbl.configure(
                    text=i18n.tr("cal_upcoming_header").format(n=len(new_entries))
                )
            else:
                new_entries = upcoming_calendar(
                    self.tree, today=date(sel_year, 1, 1), limit=60
                )
                up_header_lbl.configure(
                    text=i18n.tr("cal_upcoming_year_header").format(
                        year=sel_year, n=len(new_entries)
                    )
                )
            entries[:] = new_entries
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
                    lst_up.insert(
                        tk.END,
                        f"{item['next_date']} ({when:>12})  {icon} {item['title']}{sub}",
                    )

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

        def refresh_yearly(sel_year: int) -> None:
            lst_yr.delete(0, tk.END)
            yearly_row_pids.clear()
            months = (
                _analysis.monthly_birthday_list(
                    self.tree,
                    include_deceased=include_deceased_var.get(),
                    reference_year=sel_year,
                )
                if hasattr(_analysis, "monthly_birthday_list")
                else []
            )
            total = sum(len(m.get("entries") or []) for m in months)
            yr_count_lbl.configure(
                text=i18n.tr("cal_yearly_count_year").format(year=sel_year, n=total)
            )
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

        def refresh_all(silent: bool = True) -> None:
            sel_year = parse_selected_year(show_error=not silent)
            if sel_year is None:
                return
            refresh_upcoming(sel_year)
            refresh_yearly(sel_year)

        dlg._refresh_calendar = refresh_all
        year_spin.bind("<KeyRelease>", lambda _e: refresh_all(silent=True))
        year_spin.bind("<Return>", lambda _e: refresh_all(silent=True))
        year_spin.bind("<FocusOut>", lambda _e: refresh_all(silent=True))

        ttk.Checkbutton(
            yr_top,
            text=i18n.tr("cal_include_deceased"),
            variable=include_deceased_var,
            command=lambda: refresh_all(silent=True),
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
        refresh_all(silent=True)

        return dlg

    # ---------------------------------------------------------- KI-Assistent
    def open_ai_settings(self) -> None:
        cfg = load_ai_config()

        dlg = tk.Toplevel(self)
        self._style_dialog(dlg)
        dlg.title(i18n.tr("ai_settings"))
        dlg.geometry("500x370")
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
        self._style_dialog(dlg)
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
        in_text = tk.Text(in_frame, height=8, wrap=tk.WORD, font=(UI_FONT, 9))
        self._style_tk_text(in_text)
        in_sb = ttk.Scrollbar(in_frame, orient=tk.VERTICAL, command=in_text.yview)
        in_text.configure(yscrollcommand=in_sb.set)
        in_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        in_sb.pack(side=tk.RIGHT, fill=tk.Y)

        state: dict[str, object] = {"extracted": None}

        preview_frame = ttk.LabelFrame(dlg, text="Vorschau (erkannte Personen & Familien)", padding=6)
        preview_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 6))
        prev_text = tk.Text(preview_frame, height=8, wrap=tk.WORD, state=tk.DISABLED, font=(UI_FONT, 9))
        self._style_tk_text(prev_text)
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

    def _book_formats_registry(self) -> tuple[dict[str, dict], str]:
        """Liefert (BOOK_FORMATS, DEFAULT_BOOK_FORMAT) aus pdfexport/htmlexport."""
        fmts = getattr(_pdfexport, "BOOK_FORMATS", None) or getattr(_htmlexport, "BOOK_FORMATS", None)
        default_key = getattr(_pdfexport, "DEFAULT_BOOK_FORMAT", "a4_landscape")
        if fmts:
            return fmts, default_key
        fallback = {
            "a4_landscape": {
                "key": "a4_landscape",
                "label": "A4 Querformat (297 × 210 mm) – Klassisches Familienbuch",
                "short_label": "A4 Quer",
                "width_mm": 297.0,
                "height_mm": 210.0,
                "orientation": "landscape",
                "category": "book",
            },
            "a4_portrait": {
                "key": "a4_portrait",
                "label": "A4 Hochformat (210 × 297 mm) – Hochkant-Chronik",
                "short_label": "A4 Hoch",
                "width_mm": 210.0,
                "height_mm": 297.0,
                "orientation": "portrait",
                "category": "book",
            },
            "a5_portrait": {
                "key": "a5_portrait",
                "label": "A5 Hochformat (148 × 210 mm) – Kompaktes Taschenbuch",
                "short_label": "A5 Hoch",
                "width_mm": 148.0,
                "height_mm": 210.0,
                "orientation": "portrait",
                "category": "book",
            },
            "a5_landscape": {
                "key": "a5_landscape",
                "label": "A5 Querformat (210 × 148 mm) – Quer-Büchlein",
                "short_label": "A5 Quer",
                "width_mm": 210.0,
                "height_mm": 148.0,
                "orientation": "landscape",
                "category": "book",
            },
            "a3_landscape": {
                "key": "a3_landscape",
                "label": "A3 Querformat (420 × 297 mm) – Großformat-Chronik",
                "short_label": "A3 Quer",
                "width_mm": 420.0,
                "height_mm": 297.0,
                "orientation": "landscape",
                "category": "book",
            },
            "square_21": {
                "key": "square_21",
                "label": "Fotobuch Quadratisch (210 × 210 mm)",
                "short_label": "Quadrat 21×21",
                "width_mm": 210.0,
                "height_mm": 210.0,
                "orientation": "square",
                "category": "book",
            },
            "letter_landscape": {
                "key": "letter_landscape",
                "label": "US Letter Querformat (279 × 216 mm)",
                "short_label": "Letter Quer",
                "width_mm": 279.4,
                "height_mm": 215.9,
                "orientation": "landscape",
                "category": "book",
            },
            "letter_portrait": {
                "key": "letter_portrait",
                "label": "US Letter Hochformat (216 × 279 mm)",
                "short_label": "Letter Hoch",
                "width_mm": 215.9,
                "height_mm": 279.4,
                "orientation": "portrait",
                "category": "book",
            },
        }
        return fallback, "a4_landscape"

    def _book_fit_modes_registry(self) -> dict[str, str]:
        """Liefert BOOK_FIT_MODES aus pdfexport."""
        modes = getattr(_pdfexport, "BOOK_FIT_MODES", None)
        if modes:
            return dict(modes)
        return {
            "auto": "Dynamisch lesbar auf Seiten aufteilen (empfohlen)",
            "single_page": "Alles optimal auf eine Seite anpassen",
            "generations": "Nach Generationen aufteilen (lesbar)",
            "tile": "Poster-Kacheln mit Schnittmarken",
        }

    def open_chronicle_export_dialog(self, initial_book_format: str | None = None) -> tk.Toplevel:
        self.apply_editor_safely()
        dlg = tk.Toplevel(self)
        dlg.title(i18n.tr("ai_chronicle"))
        dlg.geometry("500x365")
        dlg.minsize(460, 340)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        pal = self._current_ui_palette()
        book_formats, default_bf = self._book_formats_registry()
        init_bf = initial_book_format if initial_book_format in book_formats else default_bf
        bf_label_to_key = {spec["label"]: key for key, spec in book_formats.items()}
        bf_labels = list(bf_label_to_key.keys())

        pad = {"padx": 14, "pady": (10, 0)}
        ttk.Label(dlg, text="Buchformat (Druckseitengröße):").pack(anchor=tk.W, **pad)
        book_fmt_var = tk.StringVar(value=book_formats[init_bf]["label"])
        ttk.Combobox(dlg, textvariable=book_fmt_var, values=bf_labels, state="readonly").pack(fill=tk.X, padx=14)
        bf_info_var = tk.StringVar(value="")
        ttk.Label(dlg, textvariable=bf_info_var, foreground=str(pal["ui_muted"])).pack(
            anchor=tk.W, padx=14, pady=(2, 0)
        )

        def _update_bf_info(*_args) -> None:
            k = bf_label_to_key.get(book_fmt_var.get(), default_bf)
            spec = book_formats.get(k, {})
            w_mm = int(round(float(spec.get("width_mm", 297))))
            h_mm = int(round(float(spec.get("height_mm", 210))))
            orient_map = {"landscape": "Querformat", "portrait": "Hochformat", "square": "Quadratisch"}
            o_lbl = orient_map.get(str(spec.get("orientation", "")), "")
            bf_info_var.set(f"Format: {w_mm} × {h_mm} mm" + (f" · {o_lbl}" if o_lbl else ""))

        book_fmt_var.trace_add("write", _update_bf_info)
        _update_bf_info()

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
            style="Bg.TCheckbutton",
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
                title="Familienbuch / Chronik speichern",
                defaultextension=".html",
                filetypes=[("HTML-Buch", "*.html *.htm")],
                parent=dlg,
            )
            if not path:
                return
            scope_key = self._view_key_from_label(scope_var.get())
            bf_key = bf_label_to_key.get(book_fmt_var.get(), default_bf)
            focus = self.selected_id if scope_key != "all" else None
            try:
                if not use_ai_var.get() and hasattr(_htmlexport, "export_familienbuch_html"):
                    html_fn = _htmlexport.export_familienbuch_html
                    html_kwargs: dict = {
                        "view": scope_key,
                        "focus_id": focus,
                        "theme_name": theme_var.get(),
                    }
                    try:
                        if "book_format" in inspect.signature(html_fn).parameters:
                            html_kwargs["book_format"] = bf_key
                    except (TypeError, ValueError):
                        pass
                    out_path = Path(html_fn(self.tree, path, **html_kwargs))
                else:
                    out_path = generate_chronicle_html(
                        self.tree,
                        path,
                        focus_id=focus,
                        view=scope_key,
                        theme_name=theme_var.get(),
                        config=cfg,
                        use_ai=use_ai_var.get(),
                    )
                self.set_status(f"Familienbuch exportiert: {out_path.name}")
                if messagebox.askyesno(
                    "Export erfolgreich",
                    f"Familienbuch gespeichert:\n{out_path}\n\nJetzt im Browser öffnen?",
                    parent=dlg,
                ):
                    try:
                        _open_with_os(str(out_path))
                    except Exception:
                        pass
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc), parent=dlg)

        btns = ttk.Frame(dlg, padding=(14, 14))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="HTML-Buch erstellen…", command=do_export, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text="Abbrechen", command=dlg.destroy).pack(side=tk.LEFT)
        dlg._book_format_var = book_fmt_var
        dlg._book_format_map = bf_label_to_key
        return dlg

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
            style="Bg.TCheckbutton",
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

        # Fortschrittsleiste + Status für nicht-blockierende KI-Anfragen (z. B. Mistral)
        progress_row = ttk.Frame(dlg, padding=(14, 0, 14, 4))
        progress_row.pack(fill=tk.X)
        ai_status_lbl = ttk.Label(progress_row, text="", style="Muted.TLabel")
        ai_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ai_progress = ttk.Progressbar(
            progress_row, mode="indeterminate", length=140, style="Horizontal.TProgressbar"
        )

        gen_state: dict[str, object] = {
            "busy": False,
            "token": 0,
            "timer_id": None,
            "started_at": 0.0,
        }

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

        def _stop_progress(msg: str = "") -> None:
            gen_state["busy"] = False
            tid = gen_state.get("timer_id")
            if tid is not None:
                try:
                    dlg.after_cancel(tid)
                except Exception:
                    pass
                gen_state["timer_id"] = None
            try:
                if dlg.winfo_exists():
                    ai_progress.stop()
                    ai_progress.pack_forget()
                    ai_status_lbl.configure(text=msg)
                    gen_btn.configure(state="normal")
                    apply_btn.configure(state="normal" if state.get("proposal") else "disabled")
            except tk.TclError:
                pass

        def _tick_timer(req_token: int, provider_label: str) -> None:
            if not gen_state["busy"] or gen_state["token"] != req_token:
                return
            try:
                if not dlg.winfo_exists():
                    return
                elapsed = int(max(0.0, time.monotonic() - float(gen_state["started_at"])))
                if i18n.get_language() == "de":
                    ai_status_lbl.configure(text=f"Anfrage an {provider_label} läuft … ({elapsed} s)")
                else:
                    ai_status_lbl.configure(text=f"Requesting {provider_label} … ({elapsed}s)")
                gen_state["timer_id"] = dlg.after(500, lambda: _tick_timer(req_token, provider_label))
            except tk.TclError:
                pass

        def do_generate() -> None:
            if gen_state["busy"]:
                return
            use_ai = bool(use_ai_var.get())
            mood = mood_var.get().strip()
            cfg = load_ai_config() if use_ai else None

            if not use_ai or cfg is None or not cfg.has_api_key():
                try:
                    prop = suggest_ai_design(
                        self.tree,
                        config=cfg,
                        mood_prompt=mood,
                        use_ai=use_ai,
                    )
                    render_proposal(prop)
                    ai_status_lbl.configure(
                        text="Offline-Vorschlag erstellt." if i18n.get_language() == "de" else "Offline proposal ready."
                    )
                except Exception as exc:
                    messagebox.showerror("KI-Designvorschlag", str(exc), parent=dlg)
                return

            req_token = int(gen_state["token"]) + 1
            gen_state["token"] = req_token
            gen_state["busy"] = True
            gen_state["started_at"] = time.monotonic()
            prov_key = cfg.effective_provider()
            prov_label = PROVIDERS.get(prov_key, {}).get("label", prov_key.capitalize())

            gen_btn.configure(state="disabled")
            apply_btn.configure(state="disabled")
            ai_progress.pack(side=tk.RIGHT, padx=(8, 0))
            ai_progress.start(14)
            _tick_timer(req_token, prov_label)

            tree_snapshot = FamilyTree.from_dict(self.tree.to_dict())

            def _worker() -> None:
                prop_res = None
                err_res: Exception | None = None
                try:
                    prop_res = suggest_ai_design(
                        tree_snapshot,
                        config=cfg,
                        mood_prompt=mood,
                        use_ai=True,
                    )
                except Exception as exc:
                    err_res = exc

                def _finish() -> None:
                    if gen_state["token"] != req_token:
                        return
                    elapsed = int(max(0.0, time.monotonic() - float(gen_state["started_at"])))
                    if err_res is not None:
                        _stop_progress(
                            f"Fehler nach {elapsed} s – bitte erneut versuchen oder Offline-Entwurf nutzen."
                            if i18n.get_language() == "de"
                            else f"Failed after {elapsed}s — retry or use offline proposal."
                        )
                        try:
                            if dlg.winfo_exists():
                                messagebox.showerror("KI-Designvorschlag", str(err_res), parent=dlg)
                        except tk.TclError:
                            pass
                    elif isinstance(prop_res, dict):
                        _stop_progress(
                            f"KI-Vorschlag von {prov_label} erhalten ({elapsed} s)."
                            if i18n.get_language() == "de"
                            else f"Received AI proposal from {prov_label} ({elapsed}s)."
                        )
                        try:
                            if dlg.winfo_exists():
                                render_proposal(prop_res)
                        except tk.TclError:
                            pass

                try:
                    dlg.after(0, _finish)
                except tk.TclError:
                    pass

            threading.Thread(target=_worker, daemon=True).start()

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
        gen_btn = ttk.Button(btns, text=i18n.tr("ai_design_generate"), command=do_generate)
        gen_btn.pack(side=tk.LEFT, padx=(0, 8))
        apply_btn.pack(in_=btns, side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 8))
        ttk.Button(btns, text=i18n.tr("cancel"), command=dlg.destroy).pack(side=tk.LEFT)

        mood_ent.bind("<Return>", lambda _e: do_generate())
        # Sofortigen Offline-Erstentwurf anzeigen (keine Wartezeit)
        try:
            render_proposal(suggest_ai_design(self.tree, config=None, mood_prompt="", use_ai=False))
        except Exception:
            pass
        return dlg

    def open_ai_research_dialog(self, person_id: str | None = None) -> tk.Toplevel | None:
        """Öffnet den 3-Tab-Dialog für KI-gestützte Ahnenforschung (Prompt, Angebundene KI, Import & Archive)."""
        self.apply_editor_safely()
        if not self.tree.persons:
            messagebox.showinfo(
                "KI-Recherche",
                "Bitte zuerst mindestens eine Person im Stammbaum anlegen.",
                parent=self,
            )
            return None

        theme = get_theme(self.theme_name.get())
        tokens = get_theme_tokens(theme)
        pal = self._ui_palette(theme)
        pal_fn = lambda: self._ui_palette(get_theme(self.theme_name.get()))

        dlg = tk.Toplevel(self)
        dlg.title("🔍 KI-Recherche – Fehlende Daten suchen")
        dlg.geometry("940x760")
        dlg.minsize(780, 620)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        state: dict[str, object] = {
            "person_id": None,
            "label_to_id": {},
            "id_to_label": {},
            "proposal": None,
            "field_vars": [],
            "event_vars": [],
            "relative_vars": [],
            "busy": False,
            "token": 0,
            "timer_id": None,
            "started_at": 0.0,
            "copy_timer_id": None,
            "hint_timer_id": None,
        }

        # -------------------------------------------------- Oberer Steuerbereich
        top_box = ttk.Frame(dlg, padding=(14, 12, 14, 8), style="Banner.TFrame")
        top_box.pack(side=tk.TOP, fill=tk.X)

        row_person = ttk.Frame(top_box, style="Banner.TFrame")
        row_person.pack(fill=tk.X)
        ttk.Label(row_person, text="Person:", style="Brand.TLabel").pack(side=tk.LEFT, padx=(0, 8))

        person_var = tk.StringVar(value="")
        person_cb = ttk.Combobox(row_person, textvariable=person_var, state="readonly", width=48)
        person_cb.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        include_rel_var = tk.BooleanVar(value=True)
        include_ev_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row_person,
            text="Familienkontext einbeziehen",
            variable=include_rel_var,
            style="Bg.TCheckbutton",
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            row_person,
            text="Ereignisse vorschlagen",
            variable=include_ev_var,
            style="Bg.TCheckbutton",
        ).pack(side=tk.LEFT)

        # Lücken-Übersicht
        gaps_row = ttk.Frame(top_box, style="Banner.TFrame")
        gaps_row.pack(fill=tk.X, pady=(6, 0))
        gaps_lbl = ttk.Label(
            gaps_row,
            text="",
            style="BannerMuted.TLabel",
            wraplength=880,
            justify=tk.LEFT,
        )
        gaps_lbl.pack(anchor=tk.W, fill=tk.X)

        # Optionaler Zusatzhinweis
        hint_row = ttk.Frame(top_box, style="Banner.TFrame")
        hint_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(
            hint_row,
            text="Zusatzhinweis (optional, z. B. Region Schwaben, evangelisch, Beruf Bäcker):",
            style="BannerMuted.TLabel",
        ).pack(side=tk.LEFT, padx=(0, 8))
        hint_var = tk.StringVar(value="")
        hint_ent = ttk.Entry(hint_row, textvariable=hint_var)
        hint_ent.pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Separator(dlg, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X)

        # -------------------------------------------------- Bottom Quick-Bar (1d: 1-Klick Archiv-Suche)
        bottom_wrap = ttk.Frame(dlg, padding=(14, 8, 14, 10), style="Banner.TFrame")
        bottom_wrap.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Separator(dlg, orient=tk.HORIZONTAL).pack(side=tk.BOTTOM, fill=tk.X)

        archive_left = ttk.Frame(bottom_wrap, style="Banner.TFrame")
        archive_left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(
            archive_left,
            text="🌐 1-Klick Archiv-Suche:",
            style="Section.TLabel",
        ).pack(side=tk.LEFT, padx=(0, 8))
        archive_btns_frame = ttk.Frame(archive_left, style="Banner.TFrame")
        archive_btns_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        close_btn = ttk.Button(bottom_wrap, text="Schließen", command=dlg.destroy)
        close_btn.pack(side=tk.RIGHT, padx=(10, 0))

        # -------------------------------------------------- Notebook mit 3 Tabs
        nb = ttk.Notebook(dlg)
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=(8, 6))

        tab_prompt = ttk.Frame(nb, padding=10, style="Sidebar.TFrame")
        tab_direct = ttk.Frame(nb, padding=12, style="Sidebar.TFrame")
        tab_import = ttk.Frame(nb, padding=10, style="Sidebar.TFrame")
        nb.add(tab_prompt, text="📋 Prompt für beliebige KI")
        nb.add(tab_direct, text="🤖 Angebundene KI")
        nb.add(tab_import, text="📥 Ergebnisse prüfen & importieren")

        # ================================================== TAB 1: Prompt für beliebige KI (1a)
        ttk.Label(
            tab_prompt,
            text=(
                "Kopiere diesen fertigen Recherche-Prompt in eine beliebige KI (z. B. ChatGPT, Claude, "
                "Gemini, Perplexity, Mistral) und füge die JSON-Antwort anschließend im Tab "
                "„📥 Ergebnisse prüfen & importieren“ ein."
            ),
            style="Muted.TLabel",
            wraplength=860,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 8))

        prompt_wrap = ttk.Frame(tab_prompt, style="Sidebar.TFrame")
        prompt_wrap.pack(fill=tk.BOTH, expand=True)
        prompt_text = tk.Text(
            prompt_wrap,
            wrap=tk.WORD,
            font=(UI_FONT, 9),
            height=18,
        )
        self._style_tk_text(prompt_text, theme)
        prompt_sb = ttk.Scrollbar(prompt_wrap, orient=tk.VERTICAL, command=prompt_text.yview)
        prompt_text.configure(yscrollcommand=prompt_sb.set)
        prompt_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        prompt_sb.pack(side=tk.RIGHT, fill=tk.Y)

        prompt_btns = ttk.Frame(tab_prompt, style="Sidebar.TFrame")
        prompt_btns.pack(fill=tk.X, pady=(8, 0))
        copy_feedback_lbl = ttk.Label(prompt_btns, text="", style="Section.TLabel")

        def refresh_prompt() -> str:
            pid = state.get("person_id")
            if not pid or pid not in self.tree.persons:
                return ""
            txt = build_research_prompt(
                self.tree,
                str(pid),
                custom_hint=hint_var.get().strip(),
                include_relatives=bool(include_rel_var.get()),
                include_events=bool(include_ev_var.get()),
            )
            prompt_text.configure(state=tk.NORMAL)
            prompt_text.delete("1.0", tk.END)
            prompt_text.insert("1.0", txt)
            return txt

        def copy_prompt() -> None:
            txt = prompt_text.get("1.0", tk.END).strip()
            if not txt:
                txt = refresh_prompt()
            try:
                dlg.clipboard_clear()
                dlg.clipboard_append(txt)
                dlg.update_idletasks()
            except tk.TclError:
                pass
            copy_feedback_lbl.configure(text="✅ Prompt in die Zwischenablage kopiert!")
            self.set_status("KI-Recherche-Prompt in die Zwischenablage kopiert.")
            prev_tid = state.get("copy_timer_id")
            if prev_tid is not None:
                try:
                    dlg.after_cancel(prev_tid)
                except Exception:
                    pass

            def _clear_fb() -> None:
                try:
                    if dlg.winfo_exists():
                        copy_feedback_lbl.configure(text="")
                except tk.TclError:
                    pass
                state["copy_timer_id"] = None

            state["copy_timer_id"] = dlg.after(3000, _clear_fb)

        def go_to_import_tab() -> None:
            nb.select(tab_import)
            try:
                paste_text.focus_set()
            except tk.TclError:
                pass

        ttk.Button(prompt_btns, text="🔄 Prompt aktualisieren", command=refresh_prompt).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(
            prompt_btns,
            text="📋 Prompt kopieren",
            command=copy_prompt,
            style="Accent.TButton",
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(prompt_btns, text="➜ Antwort importieren", command=go_to_import_tab).pack(
            side=tk.LEFT, padx=(0, 10)
        )
        copy_feedback_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # ================================================== TAB 2: Angebundene KI (1b)
        cfg_card = ttk.LabelFrame(
            tab_direct,
            text="Aktuelle KI-Verbindung",
            padding=12,
            style="Card.TLabelframe",
        )
        cfg_card.pack(fill=tk.X, pady=(0, 12))

        cfg_info_row = ttk.Frame(cfg_card, style="Sidebar.TFrame")
        cfg_info_row.pack(fill=tk.X)
        ai_provider_lbl = ttk.Label(cfg_info_row, text="", style="Heading.TLabel")
        ai_provider_lbl.pack(side=tk.LEFT)
        ai_status_badge = ttk.Label(cfg_info_row, text="", style="Pill.TLabel")
        ai_status_badge.pack(side=tk.RIGHT)

        ai_model_lbl = ttk.Label(cfg_card, text="", style="Muted.TLabel")
        ai_model_lbl.pack(anchor=tk.W, pady=(4, 8))

        def refresh_ai_config_display() -> AIConfig:
            cfg = load_ai_config()
            pk = cfg.effective_provider()
            pinfo = PROVIDERS.get(pk, {"label": pk.capitalize(), "model": ""})
            eff_model = cfg.effective_model()
            ai_provider_lbl.configure(text=f"Anbieter: {pinfo.get('label', pk)}")
            ai_model_lbl.configure(text=f"Modell: {eff_model}")
            if cfg.has_api_key():
                ai_status_badge.configure(text="🟢 Konfiguriert")
            else:
                ai_status_badge.configure(text="🔴 Kein API-Schlüssel")
            return cfg

        def open_settings_and_refresh() -> None:
            self.open_ai_settings()
            refresh_ai_config_display()

        ttk.Button(
            cfg_card,
            text="⚙ KI-Einstellungen öffnen…",
            command=open_settings_and_refresh,
        ).pack(anchor=tk.W)

        run_card = ttk.LabelFrame(
            tab_direct,
            text="Direkte KI-Recherche starten",
            padding=14,
            style="Card.TLabelframe",
        )
        run_card.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            run_card,
            text=(
                "Die angebundene KI erhält alle bekannten Fakten, den optionalen Familienkontext "
                "sowie deinen Zusatzhinweis und liefert strukturierte Vorschläge mit Quellenangaben "
                "und Konfidenzstufen. Bestehende Felder werden niemals ungefragt überschrieben – "
                "du prüfst alle Ergebnisse vor der Übernahme in Tab 3."
            ),
            style="Muted.TLabel",
            wraplength=820,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 14))

        run_btn_row = ttk.Frame(run_card, style="Sidebar.TFrame")
        run_btn_row.pack(fill=tk.X, pady=(0, 10))
        start_ai_btn = ttk.Button(
            run_btn_row,
            text="🚀 Recherche mit angebundener KI starten",
            style="Accent.TButton",
        )
        start_ai_btn.pack(side=tk.LEFT)

        progress_row = ttk.Frame(run_card, style="Sidebar.TFrame")
        progress_row.pack(fill=tk.X, pady=(6, 0))
        direct_status_lbl = ttk.Label(
            progress_row,
            text="Bereit für Recherche.",
            style="Muted.TLabel",
            wraplength=640,
            justify=tk.LEFT,
        )
        direct_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        direct_progress = ttk.Progressbar(
            progress_row,
            mode="indeterminate",
            length=180,
            style="Horizontal.TProgressbar",
        )

        # ================================================== TAB 3: Ergebnisse prüfen & importieren (1c)
        paste_box = ttk.LabelFrame(
            tab_import,
            text="KI-Antwort einfügen (JSON oder Markdown-Codeblock)",
            padding=8,
            style="Card.TLabelframe",
        )
        paste_box.pack(fill=tk.X, pady=(0, 8))

        paste_inner = ttk.Frame(paste_box, style="Sidebar.TFrame")
        paste_inner.pack(fill=tk.X)
        paste_text = tk.Text(paste_inner, height=5, wrap=tk.WORD, font=(UI_FONT, 9))
        self._style_tk_text(paste_text, theme)
        paste_sb = ttk.Scrollbar(paste_inner, orient=tk.VERTICAL, command=paste_text.yview)
        paste_text.configure(yscrollcommand=paste_sb.set)
        paste_text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        paste_sb.pack(side=tk.RIGHT, fill=tk.Y)

        paste_btns = ttk.Frame(paste_box, style="Sidebar.TFrame")
        paste_btns.pack(fill=tk.X, pady=(6, 0))
        parse_status_lbl = ttk.Label(paste_btns, text="", style="Muted.TLabel")

        # Scrollbare Vorschau der Vorschläge
        preview_box = ttk.LabelFrame(
            tab_import,
            text="Vorschläge prüfen & auswählen",
            padding=6,
            style="Card.TLabelframe",
        )
        preview_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        prev_canvas = tk.Canvas(
            preview_box,
            highlightthickness=0,
            bd=0,
            bg=str(pal["ui_surface"]),
            yscrollincrement=16,
        )
        prev_sb = ttk.Scrollbar(preview_box, orient=tk.VERTICAL, command=prev_canvas.yview)
        prev_inner = ttk.Frame(prev_canvas, style="Sidebar.TFrame", padding=(6, 4))
        prev_win = prev_canvas.create_window((0, 0), window=prev_inner, anchor="nw")
        prev_canvas.configure(yscrollcommand=prev_sb.set)
        prev_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        prev_sb.pack(side=tk.RIGHT, fill=tk.Y)

        def _update_prev_sr(_e=None) -> None:
            if prev_canvas.winfo_exists():
                bbox = prev_canvas.bbox("all")
                if bbox:
                    prev_canvas.configure(scrollregion=bbox)

        prev_inner.bind("<Configure>", _update_prev_sr)
        prev_canvas.bind(
            "<Configure>",
            lambda e: (prev_canvas.itemconfigure(prev_win, width=e.width), _update_prev_sr()),
        )

        def _on_prev_wheel(ev) -> str:
            if not prev_canvas.winfo_exists():
                return "break"
            if getattr(ev, "num", None) == 4:
                prev_canvas.yview_scroll(-3, "units")
            elif getattr(ev, "num", None) == 5:
                prev_canvas.yview_scroll(3, "units")
            elif getattr(ev, "delta", 0):
                step = -1 if ev.delta > 0 else 1
                prev_canvas.yview_scroll(step * 3, "units")
            return "break"

        def _bind_prev_wheel(_e=None) -> None:
            prev_canvas.bind_all("<MouseWheel>", _on_prev_wheel)
            prev_canvas.bind_all("<Button-4>", _on_prev_wheel)
            prev_canvas.bind_all("<Button-5>", _on_prev_wheel)

        def _unbind_prev_wheel(_e=None) -> None:
            try:
                prev_canvas.unbind_all("<MouseWheel>")
                prev_canvas.unbind_all("<Button-4>")
                prev_canvas.unbind_all("<Button-5>")
            except tk.TclError:
                pass

        prev_canvas.bind("<Enter>", _bind_prev_wheel)
        prev_canvas.bind("<Leave>", _unbind_prev_wheel)

        # Import-Fußleiste in Tab 3
        import_footer = ttk.Frame(tab_import, style="Sidebar.TFrame")
        import_footer.pack(fill=tk.X)

        append_sources_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            import_footer,
            text="Quellenhinweise in Notizen sichern",
            variable=append_sources_var,
            style="Bg.TCheckbutton",
        ).pack(side=tk.LEFT, padx=(0, 10))

        def _select_all_items() -> None:
            for v in state["field_vars"]:
                v.set(True)
            for v in state["event_vars"]:
                v.set(True)
            for v in state["relative_vars"]:
                v.set(True)

        def _select_safe_defaults() -> None:
            prop = state.get("proposal")
            if not isinstance(prop, ResearchProposal):
                return
            for v, fs in zip(state["field_vars"], prop.field_suggestions):
                v.set(bool(fs.default_selected))
            for v, ev in zip(state["event_vars"], prop.event_suggestions):
                v.set(bool(ev.default_selected))
            for v, rel in zip(state["relative_vars"], prop.relative_suggestions):
                v.set(bool(rel.default_selected))

        def _select_none() -> None:
            for v in state["field_vars"]:
                v.set(False)
            for v in state["event_vars"]:
                v.set(False)
            for v in state["relative_vars"]:
                v.set(False)

        ttk.Button(import_footer, text="Alle", command=_select_all_items).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(import_footer, text="Nur sichere Lücken", command=_select_safe_defaults).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        ttk.Button(import_footer, text="Keine", command=_select_none).pack(side=tk.LEFT, padx=(0, 8))

        apply_import_btn = ttk.Button(
            import_footer,
            text="✅ Ausgewählte Daten übernehmen",
            style="Accent.TButton",
            state="disabled",
        )
        apply_import_btn.pack(side=tk.RIGHT)

        def clear_preview(placeholder: str = "Noch keine Antwort analysiert. Füge oben eine KI-Antwort ein und klicke auf „🔍 Antwort analysieren“.") -> None:
            for child in prev_inner.winfo_children():
                child.destroy()
            state["proposal"] = None
            state["field_vars"] = []
            state["event_vars"] = []
            state["relative_vars"] = []
            apply_import_btn.configure(state="disabled")
            ttk.Label(
                prev_inner,
                text=placeholder,
                style="Muted.TLabel",
                wraplength=820,
                justify=tk.LEFT,
            ).pack(anchor=tk.W, padx=6, pady=10)
            prev_canvas.after_idle(_update_prev_sr)

        def render_proposal(prop: ResearchProposal) -> None:
            for child in prev_inner.winfo_children():
                child.destroy()
            state["proposal"] = prop
            field_vars: list[tk.BooleanVar] = []
            event_vars: list[tk.BooleanVar] = []
            relative_vars: list[tk.BooleanVar] = []

            if prop.summary:
                sum_frame = ttk.Frame(prev_inner, padding=(8, 6), style="Banner.TFrame")
                sum_frame.pack(fill=tk.X, pady=(2, 8))
                ttk.Label(
                    sum_frame,
                    text=f"Zusammenfassung: {prop.summary}",
                    style="Banner.TLabel",
                    wraplength=820,
                    justify=tk.LEFT,
                ).pack(anchor=tk.W)

            # 1) Personendaten
            if prop.field_suggestions:
                sec_f = ttk.LabelFrame(
                    prev_inner,
                    text=f"Personendaten ({len(prop.field_suggestions)})",
                    padding=8,
                    style="Card.TLabelframe",
                )
                sec_f.pack(fill=tk.X, pady=(0, 8))
                for fs in prop.field_suggestions:
                    var = tk.BooleanVar(value=bool(fs.default_selected))
                    field_vars.append(var)
                    item_frame = ttk.Frame(sec_f, style="Sidebar.TFrame")
                    item_frame.pack(fill=tk.X, pady=(0, 6))

                    row1 = ttk.Frame(item_frame, style="Sidebar.TFrame")
                    row1.pack(fill=tk.X)
                    cur_txt = fs.current_value if fs.current_value else "— (leer)"
                    cb_txt = f"{fs.label}:  {cur_txt}  →  {fs.proposed_value}"
                    ttk.Checkbutton(
                        row1,
                        text=cb_txt,
                        variable=var,
                        style="Bg.TCheckbutton",
                    ).pack(side=tk.LEFT, anchor=tk.W)
                    ttk.Label(
                        row1,
                        text=fs.confidence_badge,
                        style="Pill.TLabel",
                    ).pack(side=tk.RIGHT, padx=(6, 0))

                    if fs.would_overwrite:
                        tk.Label(
                            item_frame,
                            text=f"    ⚠️ Überschreibt vorhandenen Wert („{fs.current_value}“) – standardmäßig abgewählt",
                            fg=str(pal["danger_fg"]),
                            bg=str(pal["ui_surface"]),
                            font=(UI_FONT, 8, "bold"),
                            anchor=tk.W,
                        ).pack(fill=tk.X, pady=(1, 0))

                    meta_parts: list[str] = []
                    if fs.source:
                        meta_parts.append(f"Quelle/Archiv: {fs.source}")
                    if fs.note:
                        meta_parts.append(f"Hinweis: {fs.note}")
                    if meta_parts:
                        ttk.Label(
                            item_frame,
                            text="    " + " · ".join(meta_parts),
                            style="Muted.TLabel",
                            wraplength=800,
                            justify=tk.LEFT,
                        ).pack(anchor=tk.W, pady=(1, 0))

            # 2) Ereignisse
            if prop.event_suggestions:
                sec_e = ttk.LabelFrame(
                    prev_inner,
                    text=f"Ereignisse ({len(prop.event_suggestions)})",
                    padding=8,
                    style="Card.TLabelframe",
                )
                sec_e.pack(fill=tk.X, pady=(0, 8))
                for ev in prop.event_suggestions:
                    var = tk.BooleanVar(value=bool(ev.default_selected))
                    event_vars.append(var)
                    item_frame = ttk.Frame(sec_e, style="Sidebar.TFrame")
                    item_frame.pack(fill=tk.X, pady=(0, 6))

                    row1 = ttk.Frame(item_frame, style="Sidebar.TFrame")
                    row1.pack(fill=tk.X)
                    ev_bits = [ev.kind]
                    if ev.date:
                        ev_bits.append(ev.date)
                    if ev.place:
                        ev_bits.append(ev.place)
                    ttk.Checkbutton(
                        row1,
                        text=" · ".join(ev_bits),
                        variable=var,
                        style="Bg.TCheckbutton",
                    ).pack(side=tk.LEFT, anchor=tk.W)
                    ttk.Label(
                        row1,
                        text=ev.confidence_badge,
                        style="Pill.TLabel",
                    ).pack(side=tk.RIGHT, padx=(6, 0))

                    meta_parts = []
                    if ev.note:
                        meta_parts.append(ev.note)
                    if ev.source:
                        meta_parts.append(f"Quelle: {ev.source}")
                    if meta_parts:
                        ttk.Label(
                            item_frame,
                            text="    " + " · ".join(meta_parts),
                            style="Muted.TLabel",
                            wraplength=800,
                            justify=tk.LEFT,
                        ).pack(anchor=tk.W, pady=(1, 0))

            # 3) Neu gefundene Verwandte
            if prop.relative_suggestions:
                sec_r = ttk.LabelFrame(
                    prev_inner,
                    text=f"Neu gefundene Verwandte ({len(prop.relative_suggestions)})",
                    padding=8,
                    style="Card.TLabelframe",
                )
                sec_r.pack(fill=tk.X, pady=(0, 8))
                for rel in prop.relative_suggestions:
                    var = tk.BooleanVar(value=bool(rel.default_selected))
                    relative_vars.append(var)
                    item_frame = ttk.Frame(sec_r, style="Sidebar.TFrame")
                    item_frame.pack(fill=tk.X, pady=(0, 6))

                    row1 = ttk.Frame(item_frame, style="Sidebar.TFrame")
                    row1.pack(fill=tk.X)
                    life_bits: list[str] = []
                    if rel.birth_date or rel.birth_place:
                        life_bits.append(f"* {' '.join(x for x in (rel.birth_date, rel.birth_place) if x)}")
                    if rel.death_date or rel.death_place:
                        life_bits.append(f"† {' '.join(x for x in (rel.death_date, rel.death_place) if x)}")
                    life_str = f"  ({', '.join(life_bits)})" if life_bits else ""
                    ttk.Checkbutton(
                        row1,
                        text=f"{rel.relation_label}: {rel.full_name}{life_str}",
                        variable=var,
                        style="Bg.TCheckbutton",
                    ).pack(side=tk.LEFT, anchor=tk.W)
                    ttk.Label(
                        row1,
                        text=rel.confidence_badge,
                        style="Pill.TLabel",
                    ).pack(side=tk.RIGHT, padx=(6, 0))

                    if rel.source:
                        ttk.Label(
                            item_frame,
                            text=f"    Quelle: {rel.source}",
                            style="Muted.TLabel",
                            wraplength=800,
                            justify=tk.LEFT,
                        ).pack(anchor=tk.W, pady=(1, 0))

            # 4) Recherche- & Archiv-Tipps (read-only)
            if prop.archive_tips:
                sec_t = ttk.LabelFrame(
                    prev_inner,
                    text=f"Recherche- & Archiv-Tipps ({len(prop.archive_tips)})",
                    padding=8,
                    style="Card.TLabelframe",
                )
                sec_t.pack(fill=tk.X, pady=(0, 4))
                for tip in prop.archive_tips:
                    ttk.Label(
                        sec_t,
                        text=f"• {tip}",
                        style="Sidebar.TLabel",
                        wraplength=810,
                        justify=tk.LEFT,
                    ).pack(anchor=tk.W, pady=(0, 3))

            if prop.total_suggestions == 0 and not prop.archive_tips:
                ttk.Label(
                    prev_inner,
                    text="Die KI hat keine neuen Daten-Vorschläge geliefert.",
                    style="Muted.TLabel",
                ).pack(anchor=tk.W, padx=6, pady=10)

            state["field_vars"] = field_vars
            state["event_vars"] = event_vars
            state["relative_vars"] = relative_vars
            has_any = bool(field_vars or event_vars or relative_vars)
            apply_import_btn.configure(state="normal" if has_any else "disabled")
            parse_status_lbl.configure(
                text=f"{prop.total_suggestions} Vorschläge erkannt ({len(prop.archive_tips)} Archiv-Tipps)."
            )
            prev_canvas.yview_moveto(0.0)
            prev_canvas.after_idle(_update_prev_sr)

        def parse_pasted_response(raw_override: str | None = None, *, silent: bool = False) -> ResearchProposal | None:
            pid = state.get("person_id")
            if not pid or pid not in self.tree.persons:
                return None
            if raw_override is not None:
                paste_text.delete("1.0", tk.END)
                paste_text.insert("1.0", raw_override)
            raw = paste_text.get("1.0", tk.END).strip()
            if not raw:
                if not silent:
                    messagebox.showinfo(
                        "KI-Recherche",
                        "Bitte zuerst die Antwort der KI in das Textfeld einfügen.",
                        parent=dlg,
                    )
                return None
            try:
                prop = parse_research_response(raw, self.tree, str(pid))
            except ValueError as exc:
                parse_status_lbl.configure(text=f"Analyse fehlgeschlagen: {exc}")
                if not silent:
                    messagebox.showerror(
                        "Antwort konnte nicht gelesen werden",
                        f"Die eingefügte KI-Antwort enthielt kein gültiges JSON-Format.\n\nDetails:\n{exc}",
                        parent=dlg,
                    )
                return None
            render_proposal(prop)
            return prop

        def paste_from_clipboard() -> None:
            try:
                clip = dlg.clipboard_get()
            except tk.TclError:
                return
            if clip:
                paste_text.delete("1.0", tk.END)
                paste_text.insert("1.0", clip)

        def clear_paste() -> None:
            paste_text.delete("1.0", tk.END)
            parse_status_lbl.configure(text="")
            clear_preview()

        ttk.Button(
            paste_btns,
            text="🔍 Antwort analysieren",
            command=parse_pasted_response,
            style="Accent.TButton",
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            paste_btns,
            text="📋 Aus Zwischenablage einfügen",
            command=paste_from_clipboard,
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(paste_btns, text="Leeren", command=clear_paste).pack(side=tk.LEFT, padx=(0, 10))
        parse_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        def apply_selected_proposals(*, silent: bool = False) -> dict | None:
            prop = state.get("proposal")
            pid = state.get("person_id")
            if not isinstance(prop, ResearchProposal) or not pid or pid not in self.tree.persons:
                return None
            sel_fields = [i for i, v in enumerate(state["field_vars"]) if v.get()]
            sel_events = [i for i, v in enumerate(state["event_vars"]) if v.get()]
            sel_rels = [i for i, v in enumerate(state["relative_vars"]) if v.get()]
            if not (sel_fields or sel_events or sel_rels):
                if not silent:
                    messagebox.showinfo(
                        "KI-Recherche",
                        "Es sind keine Vorschläge ausgewählt. Bitte mindestens ein Häkchen setzen.",
                        parent=dlg,
                    )
                return None

            self._push_undo()
            result = apply_research_proposal(
                self.tree,
                str(pid),
                prop,
                selected_fields=sel_fields,
                selected_events=sel_events,
                selected_relatives=sel_rels,
                append_sources_to_notes=bool(append_sources_var.get()),
            )
            self._build_editor()
            self.redraw(apply_first=False)
            self._update_title()
            self.set_status(result.get("summary_text", "KI-Recherche-Ergebnisse übernommen."))

            # Dialog-Zustand aktualisieren (Lücken-Übersicht, Personenliste, Prompt, Archiv-Links)
            populate_persons(keep_pid=str(pid))
            clear_preview("✅ Ausgewählte Daten wurden in den Stammbaum übernommen (Strg+Z macht die Übernahme rückgängig).")
            if not silent:
                messagebox.showinfo(
                    "Daten übernommen",
                    f"{result.get('summary_text', 'Änderungen wurden gespeichert.')}\n\n"
                    "Tipp: Mit Strg+Z (Rückgängig) kannst du die Übernahme jederzeit wieder zurücksetzen.",
                    parent=dlg,
                )
            return result

        apply_import_btn.configure(command=apply_selected_proposals)

        # -------------------------------------------------- Hintergrund-Recherche (Tab 2)
        def _stop_direct_progress(msg: str = "") -> None:
            state["busy"] = False
            tid = state.get("timer_id")
            if tid is not None:
                try:
                    dlg.after_cancel(tid)
                except Exception:
                    pass
                state["timer_id"] = None
            try:
                if dlg.winfo_exists():
                    direct_progress.stop()
                    direct_progress.pack_forget()
                    direct_status_lbl.configure(text=msg)
                    start_ai_btn.configure(state="normal")
            except tk.TclError:
                pass

        def _tick_direct_timer(req_token: int, provider_label: str) -> None:
            if not state["busy"] or state["token"] != req_token:
                return
            try:
                if not dlg.winfo_exists():
                    return
                elapsed = int(max(0.0, time.monotonic() - float(state["started_at"])))
                direct_status_lbl.configure(
                    text=f"Recherche mit {provider_label} läuft … ({elapsed} s)"
                )
                state["timer_id"] = dlg.after(
                    500, lambda: _tick_direct_timer(req_token, provider_label)
                )
            except tk.TclError:
                pass

        def start_direct_research() -> None:
            if state["busy"]:
                return
            pid = state.get("person_id")
            if not pid or pid not in self.tree.persons:
                return
            cfg = refresh_ai_config_display()
            if not cfg.has_api_key():
                if messagebox.askyesno(
                    "KI nicht konfiguriert",
                    "Es ist noch kein API-Schlüssel für die angebundene KI hinterlegt.\n\n"
                    "Möchtest du jetzt die KI-Einstellungen öffnen?",
                    parent=dlg,
                ):
                    open_settings_and_refresh()
                return

            req_token = int(state["token"]) + 1
            state["token"] = req_token
            state["busy"] = True
            state["started_at"] = time.monotonic()
            prov_key = cfg.effective_provider()
            prov_label = PROVIDERS.get(prov_key, {}).get("label", prov_key.capitalize())

            start_ai_btn.configure(state="disabled")
            direct_progress.pack(side=tk.RIGHT, padx=(8, 0))
            direct_progress.start(14)
            _tick_direct_timer(req_token, prov_label)

            tree_snapshot = FamilyTree.from_dict(self.tree.to_dict())
            hint_val = hint_var.get().strip()
            inc_rel = bool(include_rel_var.get())
            inc_ev = bool(include_ev_var.get())
            target_pid = str(pid)

            def _worker() -> None:
                prop_res: ResearchProposal | None = None
                err_res: Exception | None = None
                try:
                    prop_res = run_ai_research(
                        tree_snapshot,
                        target_pid,
                        cfg,
                        custom_hint=hint_val,
                        include_relatives=inc_rel,
                        include_events=inc_ev,
                    )
                except Exception as exc:
                    err_res = exc

                def _finish() -> None:
                    if state["token"] != req_token:
                        return
                    elapsed = int(max(0.0, time.monotonic() - float(state["started_at"])))
                    if err_res is not None:
                        err_msg = str(err_res)
                        is_timeout = "timeout" in err_msg.lower() or "timed out" in err_msg.lower() or "zeitüberschreitung" in err_msg.lower()
                        status_txt = (
                            f"Zeitüberschreitung nach {elapsed} s – bitte erneut versuchen oder Tab 1 (Prompt kopieren) nutzen."
                            if is_timeout
                            else f"Fehler nach {elapsed} s – siehe Meldung."
                        )
                        _stop_direct_progress(status_txt)
                        try:
                            if dlg.winfo_exists():
                                messagebox.showerror(
                                    "KI-Recherche fehlgeschlagen",
                                    f"Die Anfrage an {prov_label} konnte nicht abgeschlossen werden:\n\n{err_msg}",
                                    parent=dlg,
                                )
                        except tk.TclError:
                            pass
                        return

                    if isinstance(prop_res, ResearchProposal):
                        _stop_direct_progress(
                            f"Fertig in {elapsed} s: {prop_res.total_suggestions} Vorschläge geladen."
                        )
                        try:
                            if dlg.winfo_exists():
                                if prop_res.raw_response:
                                    paste_text.delete("1.0", tk.END)
                                    paste_text.insert("1.0", prop_res.raw_response)
                                render_proposal(prop_res)
                                nb.select(tab_import)
                        except tk.TclError:
                            pass
                    else:
                        _stop_direct_progress("Keine Ergebnisse erhalten.")

                try:
                    if dlg.winfo_exists():
                        dlg.after(0, _finish)
                except tk.TclError:
                    pass

            threading.Thread(target=_worker, daemon=True).start()

        start_ai_btn.configure(command=start_direct_research)

        # -------------------------------------------------- Personen-Auswahl, Lücken & Archiv-Bar
        def refresh_archive_bar(pid: str) -> None:
            for child in archive_btns_frame.winfo_children():
                child.destroy()
            p = self.tree.persons.get(pid)
            if p is None:
                return
            for item in build_archive_search_urls(p):
                url = str(item.get("url", ""))
                name = str(item.get("name", "Archiv"))
                desc = str(item.get("description", name))
                btn = ttk.Button(
                    archive_btns_frame,
                    text=name,
                    command=lambda u=url: webbrowser.open(u),
                    style="Quick.TButton",
                )
                btn.pack(side=tk.LEFT, padx=(0, 4))
                _Tooltip(btn, lambda d=desc: d, palette_fn=pal_fn)

        def refresh_gaps_and_prompt() -> None:
            pid = state.get("person_id")
            if not pid or pid not in self.tree.persons:
                return
            missing = find_missing_fields(self.tree, str(pid))
            if missing:
                labels = [str(m.get("label", m.get("field", ""))) for m in missing]
                gaps_lbl.configure(
                    text=f"Lücken-Übersicht ({len(missing)}): " + ", ".join(labels)
                )
            else:
                gaps_lbl.configure(text="Lücken-Übersicht: ✅ Alle wichtigen Basisdaten sind bereits vorhanden.")
            refresh_prompt()
            refresh_archive_bar(str(pid))

        def populate_persons(keep_pid: str | None = None) -> None:
            candidates = rank_research_candidates(self.tree, limit=max(len(self.tree.persons), 1))
            label_to_id: dict[str, str] = {}
            id_to_label: dict[str, str] = {}
            values: list[str] = []
            for cand in candidates:
                cid = str(cand["person_id"])
                name = str(cand["name"])
                span = str(cand.get("life_span", "")).strip()
                m_cnt = int(cand.get("missing_count", 0))
                span_part = f" ({span})" if span else ""
                gap_part = f" — {m_cnt} Lücken" if m_cnt > 1 else (" — 1 Lücke" if m_cnt == 1 else " — vollständig")
                lbl = f"{name}{span_part}{gap_part}"
                # Eindeutigkeit sicherstellen
                if lbl in label_to_id:
                    lbl = f"{lbl} [{cid[:6]}]"
                label_to_id[lbl] = cid
                id_to_label[cid] = lbl
                values.append(lbl)

            # Vollständige Personen (0 Lücken) ebenfalls im Dropdown anzeigen
            remaining = [
                p for pid, p in self.tree.persons.items() if pid not in id_to_label
            ]
            remaining.sort(key=lambda p: p.full_name().lower())
            for p in remaining:
                cid = p.id
                name = p.full_name()
                span = p.life_span().strip()
                span_part = f" ({span})" if span else ""
                lbl = f"{name}{span_part} — vollständig"
                if lbl in label_to_id:
                    lbl = f"{lbl} [{cid[:6]}]"
                label_to_id[lbl] = cid
                id_to_label[cid] = lbl
                values.append(lbl)

            state["label_to_id"] = label_to_id
            state["id_to_label"] = id_to_label
            person_cb.configure(values=values)

            chosen_pid = keep_pid
            if not chosen_pid or chosen_pid not in id_to_label:
                if self.selected_id and self.selected_id in id_to_label:
                    chosen_pid = self.selected_id
                elif values:
                    chosen_pid = label_to_id[values[0]]
            if chosen_pid and chosen_pid in id_to_label:
                state["person_id"] = chosen_pid
                person_var.set(id_to_label[chosen_pid])
                refresh_gaps_and_prompt()

        def on_person_selected(_e=None) -> None:
            lbl = person_var.get()
            pid = state["label_to_id"].get(lbl)
            if pid and pid != state.get("person_id"):
                state["person_id"] = pid
                clear_preview()
                refresh_gaps_and_prompt()

        def on_hint_changed(_e=None) -> None:
            prev_tid = state.get("hint_timer_id")
            if prev_tid is not None:
                try:
                    dlg.after_cancel(prev_tid)
                except Exception:
                    pass
            state["hint_timer_id"] = dlg.after(220, refresh_prompt)

        person_cb.bind("<<ComboboxSelected>>", on_person_selected)
        hint_ent.bind("<KeyRelease>", on_hint_changed)
        include_rel_var.trace_add("write", lambda *_a: refresh_prompt())
        include_ev_var.trace_add("write", lambda *_a: refresh_prompt())

        def _on_close() -> None:
            state["token"] = int(state["token"]) + 1
            state["busy"] = False
            for k in ("timer_id", "copy_timer_id", "hint_timer_id"):
                tid = state.get(k)
                if tid is not None:
                    try:
                        dlg.after_cancel(tid)
                    except Exception:
                        pass
            _unbind_prev_wheel()
            dlg.destroy()

        close_btn.configure(command=_on_close)
        dlg.protocol("WM_DELETE_WINDOW", _on_close)

        # Initialisieren
        refresh_ai_config_display()
        clear_preview()
        populate_persons(keep_pid=person_id)

        # Programmatische Schnittstelle für Tests & Automation
        dlg._research_api = {
            "notebook": nb,
            "get_person_id": lambda: state.get("person_id"),
            "select_person": lambda pid: populate_persons(keep_pid=pid),
            "set_hint": lambda txt: (hint_var.set(txt), refresh_prompt()),
            "get_prompt": lambda: prompt_text.get("1.0", tk.END).strip(),
            "parse_response": lambda raw, silent=True: parse_pasted_response(raw, silent=silent),
            "get_proposal": lambda: state.get("proposal"),
            "get_field_vars": lambda: list(state["field_vars"]),
            "get_event_vars": lambda: list(state["event_vars"]),
            "get_relative_vars": lambda: list(state["relative_vars"]),
            "apply_selected": lambda silent=True: apply_selected_proposals(silent=silent),
            "tokens": tokens,
        }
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
        dlg.geometry("590x700")
        dlg.minsize(520, 560)
        dlg.transient(self)
        dlg.grab_set()
        self._style_dialog(dlg)

        pal = self._ui_palette(get_theme(self.theme_name.get()))
        book_formats, default_bf = self._book_formats_registry()
        fit_modes = self._book_fit_modes_registry()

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

        # 1. Buchformat / Seitenformat & benutzerdefinierte mm
        ttk.Label(body, text="Buchformat / Seitenformat:").pack(anchor=tk.W, pady=(0, 2))
        custom_lbl = i18n.tr("custom_format")
        bf_label_to_key = {spec["label"]: key for key, spec in book_formats.items()}
        poster_labels = [k for k in PAGE_SIZES if k.startswith("Poster")]
        fmt_values = list(bf_label_to_key.keys()) + poster_labels + [custom_lbl]
        default_fmt_lbl = book_formats[default_bf]["label"]
        fmt_var = tk.StringVar(value=default_fmt_lbl)
        fmt_cb = ttk.Combobox(body, textvariable=fmt_var, values=fmt_values, state="readonly")
        fmt_cb.pack(fill=tk.X)

        fmt_info_var = tk.StringVar(value="")
        ttk.Label(body, textvariable=fmt_info_var, foreground=str(pal["ui_muted"])).pack(
            anchor=tk.W, pady=(3, 0)
        )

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

        # 2. Ausrichtung + Auto-Querformat (für Poster / Benutzerdefiniert)
        ttk.Label(body, text=i18n.tr("orientation")).pack(anchor=tk.W, **pad)
        orient_var = tk.StringVar(value="landscape")
        o_frame = ttk.Frame(body)
        o_frame.pack(fill=tk.X)
        rb_portrait = ttk.Radiobutton(
            o_frame, text=i18n.tr("portrait"), variable=orient_var, value="portrait"
        )
        rb_portrait.pack(side=tk.LEFT)
        rb_landscape = ttk.Radiobutton(
            o_frame, text=i18n.tr("landscape"), variable=orient_var, value="landscape"
        )
        rb_landscape.pack(side=tk.LEFT, padx=14)
        auto_orient_var = tk.BooleanVar(value=True)
        chk_auto_orient = ttk.Checkbutton(
            body, text=i18n.tr("auto_orient"), variable=auto_orient_var, style="Bg.TCheckbutton"
        )
        chk_auto_orient.pack(anchor=tk.W, pady=(4, 0))

        def on_fmt_change(_e=None) -> None:
            sel = fmt_var.get()
            is_custom = sel == custom_lbl
            w_ent.configure(state="normal" if is_custom else "disabled")
            h_ent.configure(state="normal" if is_custom else "disabled")
            bf_key = bf_label_to_key.get(sel)
            if bf_key:
                spec = book_formats[bf_key]
                w_mm = int(round(float(spec.get("width_mm", 297))))
                h_mm = int(round(float(spec.get("height_mm", 210))))
                orient = str(spec.get("orientation", "landscape"))
                orient_de = {
                    "landscape": "Querformat",
                    "portrait": "Hochformat",
                    "square": "Quadratisch",
                }.get(orient, orient)
                fmt_info_var.set(f"Buchformat: {w_mm} × {h_mm} mm · {orient_de} (festgelegt durch Buchformat)")
                orient_var.set("portrait" if orient == "portrait" else "landscape")
                rb_portrait.configure(state="disabled")
                rb_landscape.configure(state="disabled")
                chk_auto_orient.configure(state="disabled")
            elif is_custom:
                fmt_info_var.set("Benutzerdefiniertes Seitenformat in Millimetern (Breite × Höhe)")
                rb_portrait.configure(state="normal")
                rb_landscape.configure(state="normal")
                chk_auto_orient.configure(state="normal")
            else:
                fmt_info_var.set(f"Posterformat: {sel} (Ausrichtung frei wählbar)")
                rb_portrait.configure(state="normal")
                rb_landscape.configure(state="normal")
                chk_auto_orient.configure(state="normal")

        fmt_cb.bind("<<ComboboxSelected>>", on_fmt_change)
        on_fmt_change()

        # 3. Dynamische Seiten-Anpassung & Aufteilung
        ttk.Label(body, text="Seiten-Anpassung & Lesbarkeit:").pack(anchor=tk.W, **pad)
        fit_label_to_key = {lbl: key for key, lbl in fit_modes.items()}
        fit_to_legacy_mode = {
            "auto": "smart_branches",
            "single_page": "fit",
            "generations": "generations",
            "tile": "tile",
        }
        fit_tips = {
            "auto": (
                "Passt Karten, Abstände und Schrift dynamisch an das gewählte Buchformat an. "
                "Bleibt alles gut lesbar, passt es auf eine Seite – sonst wird automatisch sauber auf mehrere Buchseiten aufgeteilt."
            ),
            "single_page": (
                "Komprimiert Abstände und Kartenränder intelligent, sodass der gesamte Stammbaum "
                "möglichst groß und optimal lesbar auf eine einzige Seite passt."
            ),
            "generations": (
                "Teilt den Stammbaum lesbar nach Generationen auf aufeinanderfolgende Buchseiten auf."
            ),
            "tile": (
                "Verteilt den Stammbaum im Großformat als Kacheln mit Schnittmarken zum Zusammenkleben."
            ),
        }
        default_fit_lbl = fit_modes.get("auto", next(iter(fit_modes.values())))
        mode_var = tk.StringVar(value=default_fit_lbl)
        mode_cb = ttk.Combobox(body, textvariable=mode_var, values=list(fit_label_to_key), state="readonly")
        mode_cb.pack(fill=tk.X)
        tip_var = tk.StringVar(value=fit_tips["auto"])
        ttk.Label(body, textvariable=tip_var, wraplength=520, foreground=str(pal["ui_muted"])).pack(
            anchor=tk.W, pady=(3, 2)
        )

        def on_mode_change(_e=None) -> None:
            fk = fit_label_to_key.get(mode_var.get(), "auto")
            tip_var.set(fit_tips.get(fk, fit_tips["auto"]))

        mode_cb.bind("<<ComboboxSelected>>", on_mode_change)

        include_memories_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            body,
            text=i18n.tr("export_include_memories"),
            variable=include_memories_var,
            style="Bg.TCheckbutton",
        ).pack(anchor=tk.W, pady=(4, 2))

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
            selected_fmt = fmt_var.get()
            selected_bf_key = bf_label_to_key.get(selected_fmt)
            selected_fit_key = fit_label_to_key.get(mode_var.get(), "auto")
            legacy_mode = fit_to_legacy_mode.get(selected_fit_key, "smart_branches")

            if selected_fmt == custom_lbl:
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
                if selected_bf_key and hasattr(_pdfexport, "export_book_pdf"):
                    book_fn = _pdfexport.export_book_pdf
                    book_params = inspect.signature(book_fn).parameters
                    if "include_memories" in book_params:
                        opts["include_memories"] = bool(include_memories_var.get())
                    pages = book_fn(
                        self.tree,
                        path,
                        book_format=selected_bf_key,
                        fit_mode=selected_fit_key,
                        **opts,
                    )
                else:
                    sig_params = inspect.signature(export_view).parameters
                    if "include_memories" in sig_params:
                        opts["include_memories"] = bool(include_memories_var.get())
                    if selected_bf_key and "book_format" in sig_params:
                        opts["book_format"] = selected_bf_key
                    if "fit_mode" in sig_params:
                        opts["fit_mode"] = selected_fit_key
                    pages = export_view(
                        self.tree,
                        path,
                        page_label=selected_fmt if selected_fmt in PAGE_SIZES else "Buch A4 (210×297 mm)",
                        custom_size=custom_sz,
                        mode=legacy_mode,
                        landscape=(orient_var.get() == "landscape"),
                        auto_orient=bool(auto_orient_var.get()) if not selected_bf_key else False,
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

        def open_html_book() -> None:
            bf_key = bf_label_to_key.get(fmt_var.get(), default_bf)
            dlg.destroy()
            self.open_chronicle_export_dialog(initial_book_format=bf_key)

        ttk.Button(btns, text=i18n.tr("export_pdf_btn"), command=do_export_pdf, style="Accent.TButton").pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("export_svg_btn"), command=do_export_svg).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6)
        )
        ttk.Button(btns, text=i18n.tr("export_html_book_btn"), command=open_html_book).pack(
            side=tk.LEFT, expand=True, fill=tk.X
        )
        dlg._fmt_var = fmt_var
        dlg._book_format_map = bf_label_to_key
        dlg._fit_mode_var = mode_var
        dlg._fit_mode_map = fit_label_to_key
        return dlg

    # ---------------------------------------------------------- Zeichnen
    def _create_rounded_rect_on(
        self, canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs
    ) -> int:
        w = max(0.0, x2 - x1)
        h = max(0.0, y2 - y1)
        rad = max(0.0, min(float(r), w / 2.0, h / 2.0))
        if rad <= 0.8:
            return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)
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
        return canvas.create_polygon(pts, smooth=True, **kwargs)

    def _create_rounded_rect(
        self, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs
    ) -> int:
        return self._create_rounded_rect_on(self.canvas, x1, y1, x2, y2, r, **kwargs)

    def _draw_canvas_heart(
        self, cx: float, cy: float, size: float, fill: str, outline: str = "", tags: tuple = ("tree",)
    ) -> None:
        s = float(size)
        pts = [
            cx, cy + s * 1.05,
            cx - s * 1.15, cy + s * 0.15,
            cx - s * 1.15, cy - s * 0.65,
            cx - s * 0.55, cy - s * 1.05,
            cx, cy - s * 0.45,
            cx + s * 0.55, cy - s * 1.05,
            cx + s * 1.15, cy - s * 0.65,
            cx + s * 1.15, cy + s * 0.15,
        ]
        self.canvas.create_polygon(pts, smooth=True, fill=fill, outline=outline, tags=tags)

    def _derive_canvas_banner_title(self, tree: FamilyTree) -> str:
        counts: dict[str, int] = {}
        for person in tree.persons.values():
            sn = (person.effective_surname() or "").strip()
            if sn:
                counts[sn] = counts.get(sn, 0) + 1
        base = i18n.tr("tree_banner_title")
        if not counts:
            return base
        top_sn = max(counts.items(), key=lambda kv: kv[1])[0]
        return f"{base} · {top_sn}"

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

    def _draw_canvas_artwork(
        self, theme: dict, width: float, height: float, banner_title: str = ""
    ) -> None:
        """Zeichnet ein liebevolles Bilderbuch-Dekor und Familienwappen auf den Canvas-Hintergrund."""
        artwork = str(theme.get("artwork", "minimal") or "minimal")
        show_ornaments = bool(self.ornaments_var.get())
        tokens = get_theme_tokens(theme)
        page_bg = str(self.bg_color.get() or theme["bg"])
        is_dark = bool(theme.get("is_dark", False))
        card_r = float(theme.get("card_radius", 8.0))
        orn = str(theme.get("ornament_color") or theme.get("box_shadow") or "#dcd6c8")
        acc = str(theme.get("accent") or "#9c7943")
        line_col = str(theme.get("line") or "#7a5a42")
        male_bar = str(theme.get("male_bar") or acc)
        female_bar = str(theme.get("female_bar") or acc)

        soft_1 = _blend_hex(page_bg, orn, 0.45)
        soft_2 = _blend_hex(page_bg, acc, 0.18)
        soft_3 = _blend_hex(page_bg, line_col, 0.34)
        tint_m = _blend_hex(page_bg, male_bar, 0.16)
        tint_f = _blend_hex(page_bg, female_bar, 0.16)
        stitch_col = _blend_hex(page_bg, acc, 0.32)

        w = max(width, 640.0)
        h = max(height, 420.0)
        x0, y0 = -48.0, -96.0
        x1, y1 = w + 48.0, h + 44.0
        tags = ("tree", "bg_art")

        # 0. Warmer Bilderbuch-Rahmen + gesteppte Innennaht
        if show_ornaments and card_r > 0.0 and artwork != "minimal":
            frame_fill = _blend_hex(
                page_bg, theme.get("header_bg", page_bg), 0.28 if not is_dark else 0.18
            )
            self._create_rounded_rect(
                x0, y0, x1, y1, min(20.0, card_r + 6.0),
                fill=frame_fill, outline=soft_3, width=1.4, tags=tags,
            )
            self._create_rounded_rect(
                x0 + 8, y0 + 8, x1 - 8, y1 - 8, min(15.0, card_r + 2.0),
                fill="", outline=stitch_col, width=1.0, dash=(4, 5), tags=tags,
            )
        elif show_ornaments and artwork != "minimal":
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=soft_3, width=1.2, tags=tags)
            self.canvas.create_rectangle(
                x0 + 6, y0 + 6, x1 - 6, y1 - 6, outline=_blend_hex(page_bg, acc, 0.24), width=0.8, tags=tags
            )
        elif not show_ornaments:
            self._create_rounded_rect(
                x0, y0, x1, y1, min(16.0, card_r + 4.0) if card_r > 0.0 else 0.0,
                fill="", outline=soft_3, width=1.0, tags=tags,
            )

        # 1. Alle 7 kuratierten Dekor-Artworks (optional umschaltbar)
        if not show_ornaments:
            pass
        elif artwork == "botanical":
            cx = w / 2.0
            canopy_y = h * 0.42
            self.canvas.create_oval(
                cx - w * 0.34, canopy_y - h * 0.22, cx + w * 0.34, canopy_y + h * 0.20,
                fill=tint_m, outline="", tags=tags,
            )
            self.canvas.create_oval(
                cx - w * 0.42, canopy_y - h * 0.10, cx - w * 0.02, canopy_y + h * 0.18,
                fill=soft_1, outline="", tags=tags,
            )
            self.canvas.create_oval(
                cx + w * 0.02, canopy_y - h * 0.10, cx + w * 0.42, canopy_y + h * 0.18,
                fill=soft_1, outline="", tags=tags,
            )
            bark = _blend_hex(page_bg, line_col, 0.26)
            base_y = y1 - 24.0
            mid_y = h * 0.62
            self.canvas.create_line(
                cx - 9, base_y, cx - 4, (base_y + mid_y) / 2, cx, mid_y,
                smooth=True, fill=bark, width=7.5, capstyle=tk.ROUND, tags=tags,
            )
            self.canvas.create_line(
                cx + 9, base_y, cx + 4, (base_y + mid_y) / 2, cx, mid_y,
                smooth=True, fill=bark, width=7.5, capstyle=tk.ROUND, tags=tags,
            )
            # Wurzeln
            self.canvas.create_line(
                cx - 6, base_y - 4, cx - 42, base_y + 2, cx - 82, base_y + 4,
                smooth=True, fill=bark, width=3.0, capstyle=tk.ROUND, tags=tags,
            )
            self.canvas.create_line(
                cx + 6, base_y - 4, cx + 42, base_y + 2, cx + 82, base_y + 4,
                smooth=True, fill=bark, width=3.0, capstyle=tk.ROUND, tags=tags,
            )
            # Ausladende Äste
            self.canvas.create_line(
                cx, mid_y, cx - w * 0.14, mid_y - h * 0.10, cx - w * 0.28, canopy_y,
                smooth=True, fill=bark, width=3.2, capstyle=tk.ROUND, tags=tags,
            )
            self.canvas.create_line(
                cx, mid_y, cx + w * 0.14, mid_y - h * 0.10, cx + w * 0.28, canopy_y,
                smooth=True, fill=bark, width=3.2, capstyle=tk.ROUND, tags=tags,
            )
            # Eck-Beeren- und Blattzweige
            leaf_col = _blend_hex(page_bg, male_bar, 0.36)
            berry_col = _blend_hex(page_bg, acc, 0.62)
            for bx, by, dx, dy in (
                (x0 + 18, y0 + 18, 1, 1),
                (x1 - 18, y0 + 18, -1, 1),
                (x0 + 18, y1 - 18, 1, -1),
                (x1 - 18, y1 - 18, -1, -1),
            ):
                self.canvas.create_line(
                    bx, by + dy * 54, bx + dx * 20, by + dy * 20, bx + dx * 64, by,
                    smooth=True, fill=bark, width=2.2, capstyle=tk.ROUND, tags=tags,
                )
                for lx, ly, rx, ry in (
                    (bx + dx * 22, by + dy * 28, 11, 5.5),
                    (bx + dx * 42, by + dy * 13, 10, 5.0),
                    (bx + dx * 11, by + dy * 42, 5.5, 10),
                ):
                    self.canvas.create_oval(
                        lx - rx, ly - ry, lx + rx, ly + ry, fill=leaf_col, outline="", tags=tags
                    )
                for rdx, rdy in ((28, 18), (18, 30), (48, 8)):
                    px, py = bx + dx * rdx, by + dy * rdy
                    self.canvas.create_oval(
                        px - 3.2, py - 3.2, px + 3.2, py + 3.2, fill=berry_col, outline="", tags=tags
                    )
            # Sanfte schwebende Blätter an den Seitenrändern
            for frac, side in ((0.24, 1), (0.48, -1), (0.72, 1), (0.85, -1)):
                lx = x0 + 20 if side > 0 else x1 - 20
                ly = y0 + (y1 - y0) * frac
                self.canvas.create_oval(
                    lx - 7, ly - 3.5, lx + 7, ly + 3.5, fill=soft_1, outline="", tags=tags
                )
        elif artwork == "watercolor":
            clouds = [
                (x0 + 52, y0 + 42, 76, 48, tint_f),
                (x0 + 112, y0 + 26, 48, 30, soft_1),
                (x1 - 54, y0 + 46, 72, 46, tint_m),
                (x1 - 108, y0 + 28, 44, 28, soft_2),
                (x0 + 54, y1 - 42, 74, 48, tint_m),
                (x1 - 52, y1 - 44, 78, 50, tint_f),
                (x0 + 16, h * 0.45, 32, 72, soft_2),
                (x1 - 16, h * 0.50, 32, 72, soft_2),
            ]
            for cx, cy, rx, ry, col in clouds:
                self.canvas.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, fill=col, outline="", tags=tags)
            ring_col = _blend_hex(page_bg, orn, 0.55)
            self.canvas.create_oval(
                x0 + 24, y0 + 20, x0 + 96, y0 + 92, outline=ring_col, width=1.1, dash=(2, 4), tags=tags
            )
            self.canvas.create_oval(
                x1 - 96, y1 - 92, x1 - 24, y1 - 20, outline=ring_col, width=1.1, dash=(2, 4), tags=tags
            )
            sp_col = _blend_hex(page_bg, acc, 0.55)
            for sx, sy in ((x0 + 36, y0 + 34), (x1 - 36, y0 + 36), (x0 + 36, y1 - 34), (x1 - 36, y1 - 34)):
                self.canvas.create_line(sx - 6, sy, sx + 6, sy, fill=sp_col, width=1.4, tags=tags)
                self.canvas.create_line(sx, sy - 6, sx, sy + 6, fill=sp_col, width=1.4, tags=tags)
        elif artwork == "floral":
            petal = _blend_hex(page_bg, female_bar, 0.44)
            petal_alt = _blend_hex(page_bg, orn, 0.56)
            leaf_col = _blend_hex(page_bg, male_bar, 0.34)
            center_col = _blend_hex(page_bg, acc, 0.72)
            for cx, cy, dx, dy in (
                (x0 + 30, y0 + 30, 1, 1),
                (x1 - 30, y0 + 30, -1, 1),
                (x0 + 30, y1 - 30, 1, -1),
                (x1 - 30, y1 - 30, -1, -1),
            ):
                self.canvas.create_line(
                    cx, cy + dy * 48, cx + dx * 18, cy + dy * 18, cx + dx * 56, cy + dy * 8,
                    smooth=True, fill=leaf_col, width=1.8, tags=tags,
                )
                self.canvas.create_oval(
                    cx + dx * 12 - 9, cy + dy * 2 - 4, cx + dx * 12 + 9, cy + dy * 2 + 4,
                    fill=leaf_col, outline="", tags=tags,
                )
                for ang in range(0, 360, 72):
                    rad_a = math.radians(ang + 18)
                    px = cx + math.cos(rad_a) * 11
                    py = cy + math.sin(rad_a) * 11
                    self.canvas.create_oval(
                        px - 7, py - 7, px + 7, py + 7, fill=petal, outline="", tags=tags
                    )
                self.canvas.create_oval(cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5, fill=center_col, outline="", tags=tags)
                # Zweite kleine Begleitblüte
                bx2, by2 = cx + dx * 24, cy + dy * 18
                for ang in range(0, 360, 72):
                    rad_a = math.radians(ang)
                    px = bx2 + math.cos(rad_a) * 6.5
                    py = by2 + math.sin(rad_a) * 6.5
                    self.canvas.create_oval(
                        px - 4.5, py - 4.5, px + 4.5, py + 4.5, fill=petal_alt, outline="", tags=tags
                    )
                self.canvas.create_oval(bx2 - 2.6, by2 - 2.6, bx2 + 2.6, by2 + 2.6, fill=center_col, outline="", tags=tags)
            for frac in (0.32, 0.56, 0.78):
                py = y0 + (y1 - y0) * frac
                self.canvas.create_oval(x0 + 11, py - 3, x0 + 21, py + 3, fill=petal, outline="", tags=tags)
                self.canvas.create_oval(x1 - 21, py - 3, x1 - 11, py + 3, fill=petal, outline="", tags=tags)
        elif artwork == "festlich":
            import zlib as _zlib
            rnd = random.Random(_zlib.crc32(str(self._active_monogram or "festlich").encode("utf-8")))
            flag_cols = [acc, male_bar, female_bar, orn]
            # Verspielte Wimpelkette in den oberen Ecken
            for start_x, end_x in ((x0 + 16, x0 + 226), (x1 - 226, x1 - 16)):
                mid_x = (start_x + end_x) / 2.0
                sy = y0 + 18.0
                sag_y = y0 + 42.0
                self.canvas.create_line(
                    start_x, sy, mid_x, sag_y, end_x, sy,
                    smooth=True, fill=soft_3, width=1.6, tags=tags,
                )
                n_flags = 7
                for i in range(n_flags):
                    t = (i + 0.5) / n_flags
                    fx = start_x + (end_x - start_x) * t
                    fy = sy + (sag_y - sy) * (4 * t * (1 - t)) * 0.78
                    fw = 9.0
                    fh = 15.0
                    col = _blend_hex(page_bg, flag_cols[i % len(flag_cols)], 0.75)
                    self.canvas.create_polygon(
                        fx - fw, fy, fx + fw, fy, fx, fy + fh,
                        fill=col, outline="", tags=tags,
                    )
            zone = min(w, h) * 0.16
            for _i in range(80):
                fx = rnd.uniform(x0 + 16, x1 - 16)
                fy = rnd.uniform(y0 + 16, y1 - 16)
                edge_dist = min(fx - x0, x1 - fx, fy - y0, y1 - fy)
                if edge_dist > zone and rnd.random() < 0.8:
                    continue
                cw = rnd.uniform(3.0, 6.2)
                ch = rnd.uniform(1.6, 3.2)
                col = flag_cols[rnd.randrange(len(flag_cols))]
                self.canvas.create_oval(fx - cw, fy - ch, fx + cw, fy + ch, fill=col, outline="", tags=tags)
            for sx, sy in ((x0 + 24, y1 - 24), (x1 - 24, y1 - 24)):
                sz = 8
                self.canvas.create_line(sx - sz, sy, sx + sz, sy, fill=acc, width=1.5, tags=tags)
                self.canvas.create_line(sx, sy - sz, sx, sy + sz, fill=acc, width=1.5, tags=tags)
                self.canvas.create_oval(sx - 2, sy - 2, sx + 2, sy + 2, fill=acc, outline="", tags=tags)
        elif artwork == "vintage":
            r_out = 0.0 if card_r <= 0.0 else 10.0
            self._create_rounded_rect(
                x0 + 14, y0 + 14, x1 - 14, y1 - 14, r_out, fill="", outline=orn, width=1.2, tags=tags
            )
            for cx, cy, dx, dy in (
                (x0 + 24, y0 + 24, 1, 1),
                (x1 - 24, y0 + 24, -1, 1),
                (x0 + 24, y1 - 24, 1, -1),
                (x1 - 24, y1 - 24, -1, -1),
            ):
                self.canvas.create_oval(cx - 10, cy - 10, cx + 10, cy + 10, fill=soft_1, outline=acc, width=1.2, tags=tags)
                self.canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=acc, outline="", tags=tags)
                self.canvas.create_line(
                    cx, cy + dy * 28, cx, cy, cx + dx * 28, cy, fill=acc, width=1.4, tags=tags
                )
        elif artwork == "celestial":
            neb = _blend_hex(page_bg, orn, 0.28)
            self.canvas.create_oval(x0 + 18, y0 + 12, x0 + 150, y0 + 90, fill=neb, outline="", tags=tags)
            self.canvas.create_oval(x1 - 150, y1 - 90, x1 - 18, y1 - 12, fill=neb, outline="", tags=tags)
            # Goldene Mondsichel oben rechts
            moon_x, moon_y = x1 - 44.0, y0 + 38.0
            moon_mask = _blend_hex(page_bg, theme.get("header_bg", page_bg), 0.28 if not is_dark else 0.18) if card_r > 0 else page_bg
            self.canvas.create_oval(moon_x - 15, moon_y - 15, moon_x + 15, moon_y + 15, fill=acc, outline="", tags=tags)
            self.canvas.create_oval(moon_x - 9, moon_y - 18, moon_x + 21, moon_y + 12, fill=moon_mask, outline="", tags=tags)
            # Sternbilder
            const_pts = [
                (x0 + 36, y0 + 30), (x0 + 72, y0 + 48), (x0 + 110, y0 + 28),
            ]
            for i in range(len(const_pts) - 1):
                self.canvas.create_line(*const_pts[i], *const_pts[i + 1], fill=soft_3, width=1.0, dash=(2, 3), tags=tags)
            for sx, sy, sz in (
                (x0 + 36, y0 + 30, 9),
                (x0 + 72, y0 + 48, 5),
                (x0 + 110, y0 + 28, 7),
                (x1 - 92, y0 + 34, 6),
                (x0 + 38, y1 - 32, 7),
                (x1 - 36, y1 - 30, 9),
            ):
                self.canvas.create_oval(sx - sz - 3, sy - sz - 3, sx + sz + 3, sy + sz + 3, fill=soft_2, outline="", tags=tags)
                self.canvas.create_line(sx - sz, sy, sx + sz, sy, fill=orn, width=1.5, tags=tags)
                self.canvas.create_line(sx, sy - sz, sx, sy + sz, fill=orn, width=1.5, tags=tags)
                self.canvas.create_oval(sx - 2.2, sy - 2.2, sx + 2.2, sy + 2.2, fill=acc, outline="", tags=tags)
        else:  # minimal
            for cx, cy, dx, dy in (
                (x0 + 14, y0 + 14, 1, 1),
                (x1 - 14, y0 + 14, -1, 1),
                (x0 + 14, y1 - 14, 1, -1),
                (x1 - 14, y1 - 14, -1, -1),
            ):
                self.canvas.create_line(cx, cy + dy * 24, cx, cy, cx + dx * 24, cy, fill=orn, width=1.6, tags=tags)
                self.canvas.create_oval(cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5, fill=acc, outline="", tags=tags)

        # 1b. Gebündelte Heritage-Illustrationen (Wasserzeichen & botanische Eck-Ornamente, mit Fallback)
        if show_ornaments and theme_supports_heritage_art(theme):
            wm_op = float(tokens.get("watermark_opacity", 0.14))
            wm_sz = int(min(max(min(w, h) * 0.66, 260.0), 520.0))
            wm_tint = str(theme.get("ornament_color") or acc) if is_dark else None
            wm_img = self._get_cached_asset(
                "assets/tree_watermark.png", wm_sz, wm_sz, opacity=wm_op, tint_hex=wm_tint
            )
            if wm_img is not None:
                self._photo_refs.append(wm_img)
                self.canvas.create_image(w / 2.0, h * 0.50, image=wm_img, tags=tags)

            orn_op = float(tokens.get("ornament_opacity", 0.58))
            c_sz = int(min(max(min(w, h) * 0.16, 70.0), 112.0))
            c_tint = str(theme.get("ornament_color") or acc) if is_dark else None
            corners = (
                (x0 + 10.0, y0 + 10.0, tk.NW, False, False),
                (x1 - 10.0, y0 + 10.0, tk.NE, True, False),
                (x0 + 10.0, y1 - 10.0, tk.SW, False, True),
                (x1 - 10.0, y1 - 10.0, tk.SE, True, True),
            )
            for cx_c, cy_c, anch, fx, fy in corners:
                c_img = self._get_cached_asset(
                    "assets/corner_ornament.png",
                    c_sz,
                    c_sz,
                    opacity=orn_op,
                    flip_x=fx,
                    flip_y=fy,
                    tint_hex=c_tint,
                )
                if c_img is not None:
                    self._photo_refs.append(c_img)
                    self.canvas.create_image(cx_c, cy_c, anchor=anch, image=c_img, tags=tags)

        # 2. Schwebendes Familien-Titel-Wappen über dem Stammbaum
        title_txt = banner_title or i18n.tr("tree_banner_title")
        eff_motto = self._active_motto or str(theme.get("motto") or "")
        crest_cx = w / 2.0
        crest_cy = -46.0
        plaque_crest = (
            self._get_cached_asset("assets/crest.png", 26, 26)
            if show_ornaments
            else None
        )
        crest_extra = 26.0 if plaque_crest is not None else 0.0
        plaque_w = min(max(260.0, len(title_txt) * 10.5 + 96.0 + crest_extra), max(w - 40.0, 340.0))
        plaque_h = 46.0 if eff_motto else 36.0
        plaque_r = 0.0 if card_r <= 0.0 else min(18.0, plaque_h / 2.0)
        plaque_bg = str(theme.get("header_bg") or theme.get("box_fill") or "#fffdf7")
        plaque_border = str(theme.get("box_outline") or acc)
        sh_col = str(theme.get("box_shadow") or _blend_hex(page_bg, line_col, 0.25))

        px1, py1 = crest_cx - plaque_w / 2.0, crest_cy - plaque_h / 2.0
        px2, py2 = crest_cx + plaque_w / 2.0, crest_cy + plaque_h / 2.0
        self._create_rounded_rect(
            px1 + 2.5, py1 + 2.5, px2 + 2.5, py2 + 2.5, plaque_r, fill=sh_col, outline="", tags=tags
        )
        self._create_rounded_rect(
            px1, py1, px2, py2, plaque_r, fill=plaque_bg, outline=plaque_border, width=1.2, tags=tags
        )
        if plaque_crest is not None:
            self._photo_refs.append(plaque_crest)
            self.canvas.create_image(px1 + 22.0, crest_cy, image=plaque_crest, tags=tags)
        # Zarte Seiten-Schnörkel im Titel-Banner
        fl_y = crest_cy - 6.0 if eff_motto else crest_cy
        txt_cx = crest_cx + (8.0 if plaque_crest is not None else 0.0)
        approx_tw = len(title_txt) * 8.2
        left_start = px1 + (40.0 if plaque_crest is not None else 12.0)
        fl_left = max(left_start + 2.0, txt_cx - approx_tw / 2.0 - 24.0)
        fl_right = min(px2 - 14.0, txt_cx + approx_tw / 2.0 + 24.0)
        if fl_left - left_start > 10.0:
            self.canvas.create_line(left_start, fl_y, fl_left, fl_y, fill=acc, width=1.2, tags=tags)
            self.canvas.create_oval(fl_left - 2.5, fl_y - 2.5, fl_left + 2.5, fl_y + 2.5, fill=acc, outline="", tags=tags)
            self.canvas.create_line(fl_right, fl_y, px2 - 12.0, fl_y, fill=acc, width=1.2, tags=tags)
            self.canvas.create_oval(fl_right - 2.5, fl_y - 2.5, fl_right + 2.5, fl_y + 2.5, fill=acc, outline="", tags=tags)
        self.canvas.create_text(
            txt_cx,
            crest_cy - 7.0 if eff_motto else crest_cy,
            text=title_txt,
            fill=theme["text"],
            font=(UI_SERIF_FONT, 12, "bold"),
            tags=tags,
        )
        if eff_motto:
            self.canvas.create_text(
                txt_cx,
                crest_cy + 11.0,
                text=eff_motto,
                fill=theme["subtext"],
                font=(UI_SERIF_FONT, 8, "italic"),
                tags=tags,
            )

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
            self._pending_pills.append(
                (mx, my, edge.label, color, theme["subtext"], (UI_FONT, 7), getattr(edge, "kind", ""))
            )

    def _draw_edge_pill(
        self,
        mx: float,
        my: float,
        label: str,
        pill_outline: str,
        txt_fill: str,
        font_spec: tuple,
        theme: dict,
        edge_kind: str = "",
    ) -> None:
        show_heart = (
            edge_kind == "couple"
            and not label.startswith(("o|o", "o/o", "†", "♥"))
        )
        pill_w = max(30.0, len(label) * 6.5 + 16.0 + (11.0 if show_heart else 0.0))
        pill_h = 18.0
        card_r = float(theme.get("card_radius", 8.0))
        pill_r = 0.0 if card_r <= 0.0 else pill_h / 2.0
        base_fill = str(theme.get("box_fill", "#ffffff"))
        pill_fill = _blend_hex(base_fill, pill_outline, 0.10)
        sh_col = str(theme.get("box_shadow") or _blend_hex(str(theme.get("bg", "#fbf4e6")), pill_outline, 0.24))

        # Weicher Pillen-Schatten
        self._create_rounded_rect(
            mx - pill_w / 2.0 + 1.5,
            my - pill_h / 2.0 + 1.8,
            mx + pill_w / 2.0 + 1.5,
            my + pill_h / 2.0 + 1.8,
            pill_r,
            fill=sh_col,
            outline="",
            tags=("tree",),
        )
        self._create_rounded_rect(
            mx - pill_w / 2.0,
            my - pill_h / 2.0,
            mx + pill_w / 2.0,
            my + pill_h / 2.0,
            pill_r,
            fill=pill_fill,
            outline=pill_outline,
            width=1.2,
            tags=("tree",),
        )
        if show_heart:
            hx = mx - pill_w / 2.0 + 9.5
            self._draw_canvas_heart(hx, my + 0.3, 3.6, pill_outline, tags=("tree",))
            self.canvas.create_text(
                mx + 5.5, my, text=label, fill=txt_fill, font=font_spec, tags=("tree",),
            )
        else:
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
        self._hovered_pid = None
        self._hide_canvas_tooltip()
        self.canvas.configure(cursor="")
        self.canvas.delete("all")
        self._photo_refs.clear()
        self._pending_pills = []
        self.canvas.configure(bg=self.bg_color.get())
        theme = get_theme(self.theme_name.get())
        self._draw_legend(theme)
        self._update_stats_pill()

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
            for fid, sfam in sub.families.items():
                orig_fam = self.tree.families.get(fid)
                if orig_fam is not None and not getattr(sfam, "marriage_verse", ""):
                    sfam.marriage_verse = getattr(orig_fam, "marriage_verse", "")
            self._layout = layout_for_view(
                sub,
                sub.root_ids,
                "ancestors" if self.view_mode_key == "ancestors" else "descendants",
                focus,
                layout_style=self.layout_style_key,
            )
        if not self._layout.nodes:
            self._update_minimap_visibility()
            self.set_status("—")
            return

        self._origin = (0.0, 0.0)

        # 0. Dekor-Artwork & schwebendes Familien-Titelwappen (ohne eigenes Hintergrundbild)
        if not self.bg_image:
            self._draw_canvas_artwork(
                theme,
                self._layout.width,
                self._layout.height,
                banner_title=self._derive_canvas_banner_title(sub),
            )

        # 1. Verbindungslinien (geschwungene Bézier-Kurven + organische Knospen-Punkte + Pill-Badges)
        use_curved = theme.get("connector_style", "orthogonal") == "curved" or self.layout_style_key == "radial"
        consumed_edges: set[int] = set()
        drawn_buds: set[tuple[int, int]] = set()
        if use_curved and self._layout.edges:
            curved_groups, consumed_edges = self._group_curved_edges(self._layout.edges)
            for x1, y1, cx1, cy1, cx2, cy2, x2, y2, src_edge in curved_groups:
                self._draw_curved_connector(x1, y1, cx1, cy1, cx2, cy2, x2, y2, src_edge, theme)
                bkey = (round(x1), round(y1))
                if bkey not in drawn_buds:
                    drawn_buds.add(bkey)
                    bud_col = self._edge_color(src_edge, theme)
                    halo_col = _blend_hex(str(self.bg_color.get() or theme["bg"]), bud_col, 0.25)
                    self.canvas.create_oval(
                        x1 - 5.2, y1 - 5.2, x1 + 5.2, y1 + 5.2, fill=halo_col, outline="", tags=("tree",)
                    )
                    self.canvas.create_oval(
                        x1 - 3.4, y1 - 3.4, x1 + 3.4, y1 + 3.4, fill=bud_col, outline="", tags=("tree",)
                    )
                    self.canvas.create_oval(
                        x1 - 1.3, y1 - 1.3, x1 + 1.3, y1 + 1.3,
                        fill=str(theme.get("box_fill", "#fffdf7")), outline="", tags=("tree",),
                    )

        for idx, e in enumerate(self._layout.edges):
            if idx in consumed_edges:
                continue
            self._draw_edge(e, theme, curved=use_curved)

        # 2. Personen-Karten (Bilderbuch-Stil mit Zirkular-Medaillons & Mikro-Abzeichen)
        for n in self._layout.nodes:
            self._draw_person(sub, n, theme)

        # 3. Edge-Labels (Hochzeitsdatum, Zwillinge, Adoption ...) immer obendrauf
        for pill in self._pending_pills:
            if len(pill) >= 7:
                mx, my, label, pill_outline, txt_fill, font_spec, ekind = pill[:7]
            else:
                mx, my, label, pill_outline, txt_fill, font_spec = pill[:6]
                ekind = ""
            self._draw_edge_pill(mx, my, label, pill_outline, txt_fill, font_spec, theme, edge_kind=ekind)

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
        self._update_minimap_visibility()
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
                self._update_minimap_viewport()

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

            self._pending_pills.append(
                (mx, my, e.label, pill_outline, txt_fill, font_spec, getattr(e, "kind", ""))
            )

    def _draw_legend(self, theme: dict) -> None:
        if not hasattr(self, "legend_canvas") or not self.legend_canvas.winfo_exists():
            return
        lc = self.legend_canvas
        lc.delete("all")
        bg = str(theme.get("ui_surface_alt", theme.get("header_bg", theme["bg"])))
        border_col = str(theme.get("ui_border", theme["line"]))
        text_col = str(theme.get("ui_text", theme["text"]))
        card_r = float(theme.get("card_radius", 8.0))
        pill_r = 0.0 if card_r <= 0.0 else 10.0
        lc.configure(bg=bg)
        lc.create_line(0, 0, 2400, 0, fill=border_col, width=1)

        items = [
            (i18n.tr("legend_married"), "solid", theme.get("couple_married", theme["accent"])),
            (i18n.tr("legend_unmarried"), "dashed", theme.get("couple_unmarried", theme["accent"])),
            (i18n.tr("legend_partnership"), "double", theme.get("couple_married", theme["accent"])),
            (i18n.tr("legend_divorced"), "dotted", theme.get("couple_divorced", theme["line"])),
            (i18n.tr("legend_adopted"), "dashed", theme["line"]),
            (i18n.tr("legend_twins"), "twin", theme["accent"]),
        ]
        cur_x = 10.0
        cy = 18.0
        for label, style, col in items:
            col_s = str(col)
            pill_bg = _blend_hex(bg, col_s, 0.14)
            pill_outline = _blend_hex(border_col, col_s, 0.45)
            tid = lc.create_text(
                cur_x + 28.0, cy, text=label, anchor=tk.W, fill=text_col, font=(UI_FONT, 8)
            )
            bb = lc.bbox(tid)
            txt_w = (bb[2] - bb[0]) if bb else len(label) * 5.6
            pill_w = 28.0 + txt_w + 10.0
            pill_id = self._create_rounded_rect_on(
                lc,
                cur_x,
                cy - 11.0,
                cur_x + pill_w,
                cy + 11.0,
                pill_r,
                fill=pill_bg,
                outline=pill_outline,
                width=1.0,
            )
            lc.tag_lower(pill_id, tid)
            ix = cur_x + 7.0
            if style == "double":
                lc.create_line(ix, cy - 2, ix + 16, cy - 2, fill=col_s, width=1.4)
                lc.create_line(ix, cy + 2, ix + 16, cy + 2, fill=col_s, width=1.4)
            elif style == "twin":
                lc.create_line(ix + 1, cy + 4, ix + 8, cy - 4, fill=col_s, width=1.8)
                lc.create_line(ix + 8, cy - 4, ix + 15, cy + 4, fill=col_s, width=1.8)
            else:
                kw: dict = {"fill": col_s, "width": 2.0}
                if style == "dashed":
                    kw["dash"] = (4, 3)
                elif style == "dotted":
                    kw["dash"] = (2, 2)
                lc.create_line(ix, cy, ix + 16, cy, **kw)
            cur_x += pill_w + 7.0

    def _draw_person(self, tree: FamilyTree, node, theme: dict) -> None:
        p = tree.get_person(node.person_id)
        if p is None:
            return
        x, y = node.x, node.y
        left, top = x - BOX_W / 2, y - BOX_H / 2
        right, bottom = x + BOX_W / 2, y + BOX_H / 2
        ptag = "person:" + p.id
        tags = ("tree", ptag)
        card_tags = ("tree", ptag, f"card:{p.id}")

        card_style = theme.get("card_style", "classic")
        raw_r = float(theme.get("card_radius", 8.0))
        sharp = raw_r <= 0.0
        card_r = 0.0 if sharp else raw_r
        is_dark = bool(theme.get("is_dark", False))
        page_bg = str(self.bg_color.get() or theme["bg"])
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = str(theme.get(bar_key, theme["accent"]))
        header_bg = str(theme.get("header_bg", fill))
        acc = str(theme["accent"])
        selected = p.id == self.selected_id
        outline = acc if selected else theme["box_outline"]
        lw = 2.6 if selected else 1.4

        # Warmer Auswahl-Schein + Eck-Funken bei selektierter Person
        if selected:
            glow_outer = _blend_hex(page_bg, acc, 0.34)
            glow_inner = _blend_hex(page_bg, acc, 0.72)
            self._create_rounded_rect(
                left - 6.0, top - 6.0, right + 6.0, bottom + 6.0,
                0.0 if sharp else card_r + 5.0,
                fill="", outline=glow_outer, width=3.6, tags=tags,
            )
            self._create_rounded_rect(
                left - 3.0, top - 3.0, right + 3.0, bottom + 3.0,
                0.0 if sharp else card_r + 2.5,
                fill="", outline=glow_inner, width=1.8, tags=tags,
            )

        # Zweistufiger weicher Schatten
        shadow = theme.get("box_shadow")
        if shadow:
            sh_off = 4.0 if card_style in ("modern", "ornate") else 3.0
            soft_sh = _blend_hex(page_bg, str(shadow), 0.45)
            self._create_rounded_rect(
                left + sh_off + 1.5, top + sh_off + 1.5, right + sh_off + 1.5, bottom + sh_off + 1.5,
                card_r, fill=soft_sh, outline="", tags=tags,
            )
            self._create_rounded_rect(
                left + sh_off - 0.5, top + sh_off - 0.5, right + sh_off - 0.5, bottom + sh_off - 0.5,
                card_r, fill=shadow, outline="", tags=tags,
            )

        # Kartenkörper je nach card_style (respektiert card_radius == 0.0!)
        content_left = left + 8.0
        content_top_shift = 0.0

        if card_style == "modern":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=card_tags
            )
            if not is_dark:
                self._create_rounded_rect(
                    left + 1.6, top + 1.6, right - 1.6, bottom - 1.6,
                    0.0 if sharp else max(1.0, card_r - 1.5),
                    fill="", outline=_blend_hex(fill, "#fffdf9", 0.65), width=0.9, tags=tags,
                )
            inset = 2.0 if sharp else max(4.0, card_r * 0.55)
            self._create_rounded_rect(
                left + inset, top + 2.0, right - inset, top + 7.0, 0.0 if sharp else 2.5,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 8.0
            content_top_shift = 3.0
        elif card_style == "double_border":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=card_tags
            )
            self._create_rounded_rect(
                left + 4.0, top + 4.0, right - 4.0, bottom - 4.0,
                0.0 if sharp else max(0.0, card_r - 3.0),
                fill="", outline=acc, width=1.0, tags=tags,
            )
            self._create_rounded_rect(
                left + 6.0, top + 8.0, left + 10.0, bottom - 8.0, 0.0 if sharp else 2.0,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 14.0
        elif card_style == "banner":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=card_tags
            )
            if not is_dark:
                self._create_rounded_rect(
                    left + 1.6, top + 1.6, right - 1.6, bottom - 1.6,
                    0.0 if sharp else max(1.0, card_r - 1.5),
                    fill="", outline=_blend_hex(fill, "#fffdf9", 0.65), width=0.9, tags=tags,
                )
            inset = 2.0 if sharp else max(4.0, card_r * 0.5)
            self._create_rounded_rect(
                left + inset, top + 2.0, right - inset, top + 13.0, 0.0 if sharp else 4.0,
                fill=header_bg, outline="", tags=tags,
            )
            self._create_rounded_rect(
                left + inset + 2.0, top + 2.0, right - inset - 2.0, top + 6.0, 0.0 if sharp else 2.0,
                fill=bar_color, outline="", tags=tags,
            )
            self.canvas.create_line(
                left + inset, top + 14.0, right - inset, top + 14.0, fill=bar_color, width=1.0, tags=tags
            )
            content_left = left + 8.0
            content_top_shift = 6.0
        elif card_style == "ornate":
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=card_tags
            )
            self._create_rounded_rect(
                left + 4.0, top + 4.0, right - 4.0, bottom - 4.0,
                0.0 if sharp else max(0.0, card_r - 3.0),
                fill="", outline=theme["box_outline"], width=1.0, tags=tags,
            )
            c_sz = 5.0
            for cx_c, cy_c in (
                (left + 5.0, top + 5.0),
                (right - 5.0 - c_sz, top + 5.0),
                (left + 5.0, bottom - 5.0 - c_sz),
                (right - 5.0 - c_sz, bottom - 5.0 - c_sz),
            ):
                self.canvas.create_oval(
                    cx_c, cy_c, cx_c + c_sz, cy_c + c_sz, fill=acc, outline="", tags=tags
                )
            content_left = left + 12.0
        else:  # "classic"
            self._create_rounded_rect(
                left, top, right, bottom, card_r, fill=fill, outline=outline, width=lw, tags=card_tags
            )
            if not is_dark:
                self._create_rounded_rect(
                    left + 1.6, top + 1.6, right - 1.6, bottom - 1.6,
                    0.0 if sharp else max(1.0, card_r - 1.5),
                    fill="", outline=_blend_hex(fill, "#fffdf9", 0.65), width=0.9, tags=tags,
                )
            v_inset = 3.0 if sharp else max(5.0, card_r * 0.6)
            self._create_rounded_rect(
                left + 3.0, top + v_inset, left + 8.0, bottom - v_inset, 0.0 if sharp else 2.5,
                fill=bar_color, outline="", tags=tags,
            )
            content_left = left + 13.0

        # Kreisförmiges Portrait-Medaillon ODER Doppelring-Pastell-Monogramm
        text_left = content_left
        cy = y + content_top_shift
        photo_drawn = False
        if p.photo and os.path.isfile(p.photo):
            img = _load_circular_tk_image(p.photo, 46, border_color=bar_color, border_w=2)
            if img is not None:
                self._photo_refs.append(img)
                px = content_left + 23.0
                self.canvas.create_oval(
                    px - 24.5, cy - 24.5, px + 24.5, cy + 24.5,
                    fill=_blend_hex(fill, bar_color, 0.14), outline="", tags=tags,
                )
                self.canvas.create_image(px, cy, image=img, tags=tags)
                text_left = content_left + 49.0
                photo_drawn = True

        if not photo_drawn:
            av_r = 15.5
            av_cx = content_left + av_r + 3.0
            av_halo = _blend_hex(fill, bar_color, 0.14)
            av_ring = _blend_hex(fill, bar_color, 0.44)
            av_fill = theme.get("box_fill", "#ffffff") if not is_dark else header_bg
            self.canvas.create_oval(
                av_cx - (av_r + 3.0), cy - (av_r + 3.0), av_cx + (av_r + 3.0), cy + (av_r + 3.0),
                fill=av_halo, outline=av_ring, width=1.0, tags=tags,
            )
            self.canvas.create_oval(
                av_cx - av_r, cy - av_r, av_cx + av_r, cy + av_r,
                fill=av_fill, outline=bar_color, width=1.8, tags=tags,
            )
            init_col = theme["text"] if is_dark else bar_color
            self.canvas.create_text(
                av_cx, cy, text=self._person_initials(p),
                fill=init_col, font=(UI_SERIF_FONT, 9, "bold"), tags=tags,
            )
            self.canvas.create_oval(
                av_cx + av_r - 3.5, cy - av_r - 1.5, av_cx + av_r + 1.5, cy - av_r + 3.5,
                fill=acc, outline=fill, width=1.0, tags=tags,
            )
            text_left = content_left + (av_r + 3.0) * 2.0 + 6.0

        text_w = max(right - 8.0 - text_left, 40.0)
        text_cx = text_left + text_w / 2.0
        name_sub = p.display_name_changes()
        bplace = (getattr(p, "birth_place", "") or "").strip()

        if name_sub:
            self.canvas.create_text(
                text_cx, cy - 17, text=p.full_name(), fill=theme["text"],
                font=(UI_SERIF_FONT, 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 1, text=name_sub, fill=theme["subtext"],
                font=(UI_SERIF_FONT, 8, "italic"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 18, text=p.life_span(), fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
        elif bplace:
            short_place = bplace if len(bplace) <= 18 else bplace[:17].rstrip() + "…"
            self.canvas.create_text(
                text_cx, cy - 15, text=p.full_name(), fill=theme["text"],
                font=(UI_SERIF_FONT, 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 4, text=p.life_span(), fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 18, text=short_place, fill=theme["subtext"],
                font=(UI_FONT, 7), width=text_w, justify=tk.CENTER, tags=tags,
            )
        else:
            self.canvas.create_text(
                text_cx, cy - 10, text=p.full_name(), fill=theme["text"],
                font=(UI_SERIF_FONT, 9, "bold"), width=text_w, justify=tk.CENTER, tags=tags,
            )
            self.canvas.create_text(
                text_cx, cy + 13, text=p.life_span(), fill=theme["subtext"],
                font=(UI_FONT, 8), width=text_w, justify=tk.CENTER, tags=tags,
            )

        # Verspielte Story-Mikroabzeichen unten rechts (Vers ❝, Bilder 🖼, Notizen ✎)
        badges: list[str] = []
        has_verse = any(getattr(ev, "verse", "").strip() for ev in p.events) or any(
            getattr(fam, "marriage_verse", "").strip() for fam in tree.partner_families(p.id)
        )
        has_imgs = any(getattr(ev, "images", None) for ev in p.events)
        has_notes = bool((p.notes or "").strip())
        if has_verse:
            badges.append("❝")
        if has_imgs:
            badges.append("🖼")
        if has_notes:
            badges.append("✎")
        if badges:
            badge_txt = " ".join(badges)
            bw = max(16.0, len(badges) * 11.0 + 6.0)
            bh = 13.0
            bx2 = right - 5.0
            bx1 = bx2 - bw
            by1 = bottom - bh * 0.65
            by2 = bottom + bh * 0.35
            b_fill = _blend_hex(str(theme.get("box_fill", "#fffdf7")), acc, 0.16)
            self._create_rounded_rect(
                bx1, by1, bx2, by2, 0.0 if sharp else 6.0,
                fill=b_fill, outline=acc, width=0.9, tags=tags,
            )
            self.canvas.create_text(
                (bx1 + bx2) / 2.0, (by1 + by2) / 2.0,
                text=badge_txt, fill=theme["text"], font=(UI_FONT, 7), tags=tags,
            )

        if selected:
            for sx, sy in ((left + 1, top + 1), (right - 1, top + 1), (left + 1, bottom - 1), (right - 1, bottom - 1)):
                self.canvas.create_oval(sx - 3.0, sy - 3.0, sx + 3.0, sy + 3.0, fill=acc, outline="", tags=tags)
                self.canvas.create_oval(sx - 1.2, sy - 1.2, sx + 1.2, sy + 1.2, fill="#fffdf7", outline="", tags=tags)

    def set_status(self, msg: str, transient: bool = False) -> None:
        if not transient:
            self._base_status_text = msg
        if hasattr(self, "status") and self.status.winfo_exists():
            self.status.configure(text=msg)


def main(initial_file: str | None = None) -> None:
    if initial_file is None and len(sys.argv) > 1:
        initial_file = sys.argv[1]
    app = StammbaumApp(initial_file=initial_file)
    app.mainloop()


if __name__ == "__main__":
    main()
