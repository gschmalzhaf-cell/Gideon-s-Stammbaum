"""Tkinter-Oberfläche für Gideon's Stammbaum (Windows-Desktop-App)."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from . import __app_name__, __version__
from .layout import BOX_W, BOX_H, COUPLE_GAP, layout_for_view
from .model import EVENT_KINDS, GENDER_LABELS, FamilyTree, Event, Person
from .pdfexport import export_view
from .themes import DEFAULT_THEME, PAGE_SIZES, THEMES, get_theme

PHOTO_EXTS = (".png", ".gif", ".ppm", ".pgm")


class StammbaumApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{__app_name__} {__version__}")
        self.geometry("1280x800")
        self.minsize(900, 600)

        self.tree = FamilyTree()
        self.current_file: str | None = None
        self.selected_id: str | None = None
        self.view_mode = tk.StringVar(value="all")       # all | descendants | ancestors | branch
        self.theme_name = tk.StringVar(value=DEFAULT_THEME)
        self.bg_color = tk.StringVar(value=get_theme(DEFAULT_THEME)["bg"])
        self.bg_image: str | None = None
        self._bg_photo = None
        self.scale = 1.0
        self._pan = [0, 0]
        self._layout = None
        self._photo_refs: list = []

        self._build_ui()
        self._bind_canvas()
        self.new_tree()

    # ---------------------------------------------------------- UI
    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self)
        toolbar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(toolbar, text="Neu", command=self.new_tree).pack(side=tk.LEFT, padx=2, pady=4)
        ttk.Button(toolbar, text="Öffnen…", command=self.open_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Speichern", command=self.save_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Speichern unter…", command=self.save_file_as).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        ttk.Button(toolbar, text="+ Person", command=self.add_person).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="+ Partner", command=self.add_partner).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="+ Kind", command=self.add_child).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="+ Elternteil", command=self.add_parent).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Löschen", command=self.delete_selected).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        ttk.Label(toolbar, text="Design:").pack(side=tk.LEFT)
        theme_box = ttk.Combobox(toolbar, textvariable=self.theme_name, values=list(THEMES),
                                 state="readonly", width=10)
        theme_box.pack(side=tk.LEFT, padx=2)
        theme_box.bind("<<ComboboxSelected>>", lambda e: self.apply_design())

        ttk.Button(toolbar, text="Hintergrundfarbe…", command=self.choose_bg_color).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Hintergrundbild…", command=self.choose_bg_image).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Hintergrund zurücksetzen", command=self.reset_bg).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        ttk.Label(toolbar, text="Ansicht:").pack(side=tk.LEFT)
        view_box = ttk.Combobox(toolbar, textvariable=self.view_mode, state="readonly", width=22,
                                values=["all", "descendants", "ancestors", "branch"])
        view_box.pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Anwenden", command=self.redraw).pack(side=tk.LEFT, padx=2)

        ttk.Button(toolbar, text="Drucken / Export (PDF)…", command=self.export_dialog).pack(side=tk.LEFT, padx=8)

        main = ttk.Frame(self)
        main.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(main, bg=self.bg_color.get(), highlightthickness=0)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.editor = ttk.Frame(main, width=340)
        self.editor.pack(side=tk.RIGHT, fill=tk.Y)
        self.editor.pack_propagate(False)
        self._build_editor()

        self.status = ttk.Label(self, text="Bereit", anchor=tk.W)
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

    def _build_editor(self) -> None:
        for w in self.editor.winfo_children():
            w.destroy()
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        ttk.Label(self.editor, text="Person bearbeiten", font=("TkDefaultFont", 11, "bold")).pack(pady=6)

        if p is None:
            ttk.Label(self.editor, text="Person auf der Karte anklicken\noder „+ Person“ verwenden.",
                      wraplength=300).pack(pady=10)
            return

        self._vars: dict[str, tk.StringVar] = {}

        def row(label: str, key: str, value: str) -> None:
            ttk.Label(self.editor, text=label).pack(anchor=tk.W, padx=8)
            var = tk.StringVar(value=value)
            ttk.Entry(self.editor, textvariable=var).pack(fill=tk.X, padx=8, pady=(0, 4))
            self._vars[key] = var

        row("Vornamen", "given_names", p.given_names)
        row("Geburtsname", "birth_name", p.birth_name)
        row("Familienname", "surname", p.surname)
        ttk.Label(self.editor, text="Geschlecht").pack(anchor=tk.W, padx=8)
        self._vars["gender"] = tk.StringVar(value=p.gender)
        ttk.Combobox(self.editor, textvariable=self._vars["gender"], state="readonly",
                     values=list(GENDER_LABELS.keys())).pack(fill=tk.X, padx=8, pady=(0, 4))
        row("Geburtsdatum", "birth_date", p.birth_date)
        row("Geburtsort", "birth_place", p.birth_place)
        row("Sterbedatum", "death_date", p.death_date)
        row("Sterbeort", "death_place", p.death_place)
        row("Bild (PNG/GIF)", "photo", p.photo)

        ttk.Button(self.editor, text="Bild auswählen…", command=self.choose_photo).pack(padx=8, pady=4, anchor=tk.W)
        ttk.Label(self.editor, text="Notizen").pack(anchor=tk.W, padx=8)
        self._vars["notes"] = tk.StringVar(value=p.notes)
        tk.Text(self.editor, textvariable=self._vars["notes"], height=3, wrap=tk.WORD).pack(fill=tk.X, padx=8)

        ttk.Label(self.editor, text="Ereignisse", font=("TkDefaultFont", 10, "bold")).pack(anchor=tk.W, padx=8, pady=(8, 0))
        for ev in p.events:
            ttk.Label(self.editor, text=f"• {ev.kind}: {ev.date} {ev.place} {ev.note}".strip(),
                      wraplength=300).pack(anchor=tk.W, padx=16)
        ev_buttons = ttk.Frame(self.editor)
        ev_buttons.pack(fill=tk.X, padx=8, pady=4)
        ttk.Button(ev_buttons, text="+ Ereignis", command=self.add_event).pack(side=tk.LEFT)
        ttk.Button(ev_buttons, text="− Ereignis", command=self.remove_event).pack(side=tk.LEFT, padx=4)

        ttk.Button(self.editor, text="Änderungen übernehmen", command=self.apply_editor).pack(pady=10)

    # ---------------------------------------------------------- Canvas
    def _bind_canvas(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._zoom(1.1, e))
        self.canvas.bind("<Button-5>", lambda e: self._zoom(1 / 1.1, e))

    def _on_press(self, e) -> None:
        self._pan = [e.x, e.y]
        self._drag_moved = False

    def _on_drag(self, e) -> None:
        dx, dy = e.x - self._pan[0], e.y - self._pan[1]
        if abs(dx) + abs(dy) > 3:
            self._drag_moved = True
        self.canvas.scan_dragto(e.x, e.y, gain=1)
        self._pan = [e.x, e.y]

    def _on_release(self, e) -> None:
        if self._drag_moved:
            return
        item = self.canvas.find_closest(e.x, e.y)
        pid = None
        for it in item:
            tags = self.canvas.gettags(it)
            for t in tags:
                if t.startswith("person:"):
                    pid = t.split(":", 1)[1]
        if pid:
            self.selected_id = pid
            self._build_editor()
            self.redraw()
            p = self.tree.get_person(pid)
            self.set_status(f"Ausgewählt: {p.full_name() if p else pid}")

    def _on_wheel(self, e) -> None:
        self._zoom(1.1 if e.delta > 0 else 1 / 1.1, e)

    def _zoom(self, factor, e) -> None:
        self.canvas.scale("all", e.x, e.y, factor, factor)
        self.scale *= factor

    # ---------------------------------------------------------- Aktionen
    def new_tree(self) -> None:
        self.tree = FamilyTree()
        root = self.tree.add_person(Person(given_names="Gideon", surname="", gender="m"))
        self.tree.root_ids = [root.id]
        self.selected_id = root.id
        self.current_file = None
        self.redraw()
        self._build_editor()
        self.set_status("Neuer Stammbaum angelegt")

    def open_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Stammbaum öffnen", filetypes=[("Stammbaum JSON", "*.stammbaum.json *.json")])
        if not path:
            return
        try:
            self.tree = FamilyTree.load(path)
            self.current_file = path
            self.selected_id = self.tree.root_ids[0] if self.tree.root_ids else None
            self.redraw()
            self._build_editor()
            self.set_status(f"Geladen: {os.path.basename(path)}")
        except Exception as exc:
            messagebox.showerror("Fehler", f"Datei konnte nicht geladen werden:\n{exc}")

    def save_file(self) -> None:
        if self.current_file:
            self._write(self.current_file)
        else:
            self.save_file_as()

    def save_file_as(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Stammbaum speichern", defaultextension=".stammbaum.json",
            filetypes=[("Stammbaum JSON", "*.stammbaum.json")])
        if path:
            self._write(path)

    def _write(self, path: str) -> None:
        self.apply_editor()
        self.tree.save(path)
        self.current_file = path
        self.set_status(f"Gespeichert: {os.path.basename(path)}")

    def _selected_or_root(self) -> Person | None:
        return self.tree.get_person(self.selected_id) if self.selected_id else (
            self.tree.get_person(self.tree.root_ids[0]) if self.tree.root_ids else None)

    def add_person(self) -> None:
        p = self.tree.add_person()
        if not self.tree.root_ids:
            self.tree.root_ids = [p.id]
        self.selected_id = p.id
        self.redraw()
        self._build_editor()

    def add_partner(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        partner, _fam = self.tree.add_partner(p.id)
        self.selected_id = partner.id
        self.redraw()
        self._build_editor()

    def add_child(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        child, _fam = self.tree.add_child(p.id)
        self.selected_id = child.id
        self.redraw()
        self._build_editor()

    def add_parent(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        parent, _fam = self.tree.add_parent(p.id)
        self.selected_id = parent.id
        self.redraw()
        self._build_editor()

    def delete_selected(self) -> None:
        p = self._selected_or_root()
        if not p:
            return
        if not messagebox.askyesno("Löschen", f"{p.full_name()} wirklich löschen?"):
            return
        self.tree.delete_person(p.id)
        self.selected_id = self.tree.root_ids[0] if self.tree.root_ids else None
        self.redraw()
        self._build_editor()

    def choose_photo(self) -> None:
        path = filedialog.askopenfilename(title="Bild auswählen",
                                          filetypes=[("Bilder", "*" + " *".join(PHOTO_EXTS))])
        if path and self.selected_id:
            self.tree.get_person(self.selected_id).photo = path
            self._build_editor()
            self.redraw()

    def add_event(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p:
            return
        kind = simpledialog.askstring("Ereignis", "Art (z. B. Hochzeit, Scheidung, Adoption):",
                                      initialvalue="Hochzeit")
        if not kind:
            return
        date = simpledialog.askstring("Ereignis", "Datum (z. B. 12.06.1975):") or ""
        place = simpledialog.askstring("Ereignis", "Ort:") or ""
        p.events.append(Event(kind=kind, date=date, place=place))
        self._build_editor()

    def remove_event(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if p and p.events:
            p.events.pop()
            self._build_editor()

    def apply_editor(self) -> None:
        p = self.tree.get_person(self.selected_id) if self.selected_id else None
        if not p or not hasattr(self, "_vars"):
            return
        v = self._vars
        p.given_names = v["given_names"].get()
        p.birth_name = v["birth_name"].get()
        p.surname = v["surname"].get()
        p.gender = v["gender"].get()
        p.birth_date = v["birth_date"].get()
        p.birth_place = v["birth_place"].get()
        p.death_date = v["death_date"].get()
        p.death_place = v["death_place"].get()
        p.photo = v["photo"].get()
        p.notes = v["notes"].get()
        self.redraw()

    # ---------------------------------------------------------- Design/Hintergrund
    def apply_design(self) -> None:
        theme = get_theme(self.theme_name.get())
        self.bg_color.set(theme["bg"])
        self.bg_image = None
        self.redraw()

    def choose_bg_color(self) -> None:
        color = colorchooser.askcolor(color=self.bg_color.get())
        if color and color[1]:
            self.bg_color.set(color[1])
            self.bg_image = None
            self.redraw()

    def choose_bg_image(self) -> None:
        path = filedialog.askopenfilename(title="Hintergrundbild", filetypes=[("Bilder", "*.png *.gif *.ppm *.pgm")])
        if path:
            self.bg_image = path
            self.redraw()

    def reset_bg(self) -> None:
        self.bg_image = None
        self.bg_color.set(get_theme(self.theme_name.get())["bg"])
        self.redraw()

    # ---------------------------------------------------------- Druck/Export
    def export_dialog(self) -> None:
        self.apply_editor()
        dlg = tk.Toplevel(self)
        dlg.title("Drucken / Export als PDF")
        dlg.geometry("420x360")
        dlg.transient(self)

        ttk.Label(dlg, text="Format:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        fmt = tk.StringVar(value="Buch A4 (210×297 mm)")
        ttk.Combobox(dlg, textvariable=fmt, values=list(PAGE_SIZES), state="readonly").pack(fill=tk.X, padx=10)
        ttk.Label(dlg, text="Modus:").pack(anchor=tk.W, padx=10, pady=(8, 0))
        mode = tk.StringVar(value="tile")
        ttk.Combobox(dlg, textvariable=mode, values=["tile", "fit"], state="readonly").pack(fill=tk.X, padx=10)
        ttk.Label(dlg, text="Bereich:").pack(anchor=tk.W, padx=10, pady=(8, 0))
        scope = tk.StringVar(value=self.view_mode.get())
        ttk.Combobox(dlg, textvariable=scope,
                     values=["all", "descendants", "ancestors", "branch"], state="readonly").pack(fill=tk.X, padx=10)
        ttk.Label(dlg, text="Design:").pack(anchor=tk.W, padx=10, pady=(8, 0))
        theme = tk.StringVar(value=self.theme_name.get())
        ttk.Combobox(dlg, textvariable=theme, values=list(THEMES), state="readonly").pack(fill=tk.X, padx=10)

        def do_export() -> None:
            path = filedialog.asksaveasfilename(title="PDF speichern", defaultextension=".pdf",
                                                filetypes=[("PDF", "*.pdf")])
            if not path:
                return
            try:
                pages = export_view(self.tree, path, view=scope.get(),
                                    focus_id=self.selected_id if scope.get() != "all" else None,
                                    page_label=fmt.get(), mode=mode.get(),
                                    theme_name=theme.get())
                self.set_status(f"PDF exportiert ({pages} Seite(n)): {os.path.basename(path)}")
                if messagebox.askyesno("Export fertig", f"{pages} Seite(n) exportiert.\nJetzt in Windows drucken?"):
                    try:
                        os.startfile(path, "print")
                    except Exception:
                        os.startfile(path)
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Export fehlgeschlagen", str(exc))

        ttk.Button(dlg, text="PDF erstellen", command=do_export).pack(pady=14)

    # ---------------------------------------------------------- Zeichnen
    def redraw(self) -> None:
        self.apply_editor_safely()
        self.canvas.delete("all")
        self.canvas.configure(bg=self.bg_color.get())
        theme = get_theme(self.theme_name.get())

        if self.bg_image:
            try:
                self._bg_photo = tk.PhotoImage(file=self.bg_image)
                w = max(self.canvas.winfo_width(), 1)
                h = max(self.canvas.winfo_height(), 1)
                for x in range(0, w, self._bg_photo.width()):
                    for y in range(0, h, self._bg_photo.height()):
                        self.canvas.create_image(x, y, anchor=tk.NW, image=self._bg_photo)
            except tk.TclError:
                self.bg_image = None

        focus = self.selected_id if self.view_mode.get() != "all" else None
        self._layout = layout_for_view(self.tree, self.tree.root_ids,
                                       "ancestors" if self.view_mode.get() == "ancestors" else "descendants",
                                       focus)
        if not self._layout.nodes:
            self.set_status("Keine Personen in dieser Ansicht")
            return

        min_x = min(n.x for n in self._layout.nodes) - BOX_W / 2 - 20
        min_y = min(n.y for n in self._layout.nodes) - BOX_H / 2 - 20
        self._origin = (min_x, min_y)

        for e in self._layout.edges:
            self.canvas.create_line(e.x1 - min_x, e.y1 - min_y, e.x2 - min_x, e.y2 - min_y,
                                    fill=theme["line"], width=2)
        for n in self._layout.nodes:
            self._draw_person(n, theme, min_x, min_y)
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.set_status(f"{len(self._layout.nodes)} Person(en) in der Ansicht")

    def apply_editor_safely(self) -> None:
        try:
            self.apply_editor()
        except Exception:
            pass

    def _draw_person(self, node, theme, min_x, min_y) -> None:
        p = self.tree.get_person(node.person_id)
        if p is None:
            return
        x, y = node.x - min_x, node.y - min_y
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["box_fill"]
        outline = theme["accent"] if p.id == self.selected_id else theme["box_outline"]
        width = 3 if p.id == self.selected_id else 1
        self.canvas.create_rectangle(x - BOX_W / 2, y - BOX_H / 2, x + BOX_W / 2, y + BOX_H / 2,
                                     fill=fill, outline=outline, width=width,
                                     tags=("person:" + p.id,))
        name = p.full_name()
        if p.birth_name and p.surname and p.birth_name != p.surname:
            name += f"\ngeb. {p.birth_name}"
        self.canvas.create_text(x, y - 8, text=name, fill=theme["text"],
                                font=("TkDefaultFont", 10, "bold"), tags=("person:" + p.id,))
        self.canvas.create_text(x, y + 14, text=p.life_span(), fill=theme["subtext"],
                                tags=("person:" + p.id,))
        if node.partner_id and node.partner_id in self.tree.persons:
            partner = self.tree.persons[node.partner_id]
            px = x + (BOX_W + COUPLE_GAP) / 2 + BOX_W / 2
            pfill = theme.get(partner.gender, theme["diverse"]) if partner.gender in ("m", "f") else theme["box_fill"]
            self.canvas.create_rectangle(px - BOX_W / 2, y - BOX_H / 2, px + BOX_W / 2, y + BOX_H / 2,
                                         fill=pfill, outline=theme["box_outline"],
                                         tags=("person:" + partner.id,))
            self.canvas.create_text(px, y - 8, text=partner.full_name(), fill=theme["text"],
                                    font=("TkDefaultFont", 10, "bold"), tags=("person:" + partner.id,))
            self.canvas.create_text(px, y + 14, text=partner.life_span(), fill=theme["subtext"],
                                    tags=("person:" + partner.id,))
        if p.photo and os.path.exists(p.photo):
            try:
                img = tk.PhotoImage(file=p.photo)
                side = min(40, img.width(), img.height())
                img = img.subsample(max(1, img.width() // side), max(1, img.height() // side))
                self._photo_refs.append(img)
                self.canvas.create_image(x - BOX_W / 2 + 24, y, image=img,
                                         tags=("person:" + p.id,))
            except tk.TclError:
                pass

    def set_status(self, msg: str) -> None:
        self.status.configure(text=msg)


def main() -> None:
    app = StammbaumApp()
    app.mainloop()


if __name__ == "__main__":
    main()
