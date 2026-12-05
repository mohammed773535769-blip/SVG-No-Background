import os
import queue
import re
import tempfile
import threading


_TCL_BOOTSTRAP = None


def prepare_tcl():
    """Point Tcl at the library folder used by this Python installation."""
    global _TCL_BOOTSTRAP
    if os.name != "nt":
        return

    import ctypes
    import sys

    base = sys.base_prefix
    dll_path = os.path.join(base, "DLLs", "tcl86t.dll")
    tcl_library = os.path.join(base, "tcl", "tcl8.6")
    tk_library = os.path.join(base, "tcl", "tk8.6")
    if not os.path.isfile(dll_path) or not os.path.isfile(
        os.path.join(tcl_library, "init.tcl")
    ):
        return

    try:
        tcl = ctypes.WinDLL(dll_path)
        tcl.Tcl_FindExecutable.argtypes = [ctypes.c_char_p]
        tcl.Tcl_CreateInterp.restype = ctypes.c_void_p
        tcl.Tcl_SetVar.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_int,
        ]
        tcl.Tcl_Init.argtypes = [ctypes.c_void_p]
        tcl.Tcl_Init.restype = ctypes.c_int

        tcl.Tcl_FindExecutable(os.path.join(base, "python.exe").encode())
        interp = tcl.Tcl_CreateInterp()
        tcl.Tcl_SetVar(interp, b"tcl_library", tcl_library.encode(), 0)
        tcl.Tcl_SetVar(interp, b"tk_library", tk_library.encode(), 0)
        tcl.Tcl_Init(interp)
        _TCL_BOOTSTRAP = (tcl, interp)
    except Exception:
        pass


prepare_tcl()


import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
import vtracer
from PIL import Image, ImageDraw, ImageOps, ImageTk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except Exception:
    DND_AVAILABLE = False


BG = "#151515"
PANEL = "#242424"
PANEL_DARK = "#1B1B1B"
ACCENT = "#FF6A00"
ACCENT_HOVER = "#FF8533"
TEXT = "#FFFFFF"
MUTED = "#8A8A8A"
BUTTON = "#333333"
BUTTON_HOVER = "#3F3F3F"
LINE = "#343434"
ERROR = "#FF5C5C"

FONT = "Segoe UI"
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")


def apply_processing(image, mode, threshold, remove_noise, smooth_edges):
    """Apply the selected color mode to an RGBA image."""
    rgba = np.array(image.convert("RGBA"))
    rgb = rgba[:, :, :3]
    alpha = rgba[:, :, 3]

    if mode == "bw":
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        if smooth_edges:
            gray = cv2.bilateralFilter(gray, 7, 60, 60)
        _, result = cv2.threshold(gray, int(threshold), 255, cv2.THRESH_BINARY)
        if remove_noise:
            kernel = np.ones((3, 3), np.uint8)
            result = cv2.morphologyEx(result, cv2.MORPH_OPEN, kernel)
            result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, kernel)
        result_rgb = cv2.cvtColor(result, cv2.COLOR_GRAY2RGB)
    elif mode == "gray":
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        result_rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    else:
        result_rgb = rgb.copy()

    result = np.dstack([result_rgb, alpha])
    return Image.fromarray(result, "RGBA")


def make_svg(image, mode, detail):
    """Convert an RGBA image to real SVG paths with VTracer."""
    detail = max(1, min(10, int(detail)))
    speckle = max(1, 12 - detail)

    with tempfile.TemporaryDirectory() as temp_dir:
        input_path = os.path.join(temp_dir, "input.png")
        output_path = os.path.join(temp_dir, "output.svg")

        if mode == "bw":
            # VTracer binary mode treats transparency as black. Put the image
            # on white first so only the dark shapes become vector paths.
            white = Image.new("RGBA", image.size, (255, 255, 255, 255))
            white.alpha_composite(image.convert("RGBA"))
            white.convert("RGB").save(input_path, "PNG")
            vtracer.convert_image_to_svg_py(
                input_path,
                output_path,
                colormode="binary",
                hierarchical="stacked",
                mode="spline",
                filter_speckle=speckle,
                corner_threshold=60,
                length_threshold=max(1.5, 8.0 - detail * 0.5),
                max_iterations=10,
                splice_threshold=45,
                path_precision=min(8, 3 + detail // 2),
            )
        else:
            image.convert("RGBA").save(input_path, "PNG")
            vtracer.convert_image_to_svg_py(
                input_path,
                output_path,
                colormode="color",
                hierarchical="stacked",
                mode="spline",
                filter_speckle=speckle,
                color_precision=min(8, 4 + detail // 2),
                layer_difference=max(4, 32 - detail * 2),
                corner_threshold=60,
                length_threshold=max(1.5, 8.0 - detail * 0.5),
                max_iterations=10,
                splice_threshold=45,
                path_precision=min(8, 3 + detail // 2),
            )

        with open(output_path, "r", encoding="utf-8") as file:
            svg = file.read()

    if not re.search(r"<path\b", svg):
        raise RuntimeError("VTracer did not create any vector paths.")
    if re.search(r"<image\b", svg):
        raise RuntimeError("VTracer returned a raster image instead of vector paths.")
    return svg


def count_paths(svg):
    return len(re.findall(r"<path\b", svg))


def make_checkerboard(size, square=14):
    """Create a checkerboard so transparent areas are easy to see."""
    width, height = size
    tile = Image.new("RGB", (square * 2, square * 2), "#252525")
    draw = ImageDraw.Draw(tile)
    draw.rectangle((0, 0, square - 1, square - 1), fill="#303030")
    draw.rectangle((square, square, square * 2 - 1, square * 2 - 1), fill="#303030")

    board = Image.new("RGB", size)
    for y in range(0, height, square * 2):
        for x in range(0, width, square * 2):
            board.paste(tile, (x, y))
    return board


class VectorStudioApp:
    def __init__(self, root):
        self.root = root
        self.original_image = None
        self.cutout_image = None
        self.base_image = None
        self.processed_image = None
        self.svg_text = None
        self.svg_path_count = 0
        self.source_path = None
        self.last_dir = os.getcwd()
        self.session = None

        self.busy = False
        self.render_pending = False
        self.render_id = 0
        self.preview_job = None
        self.slider_job = None
        self.preview_photo = None
        self.closed = False
        self.result_queue = queue.Queue()

        self.buttons = []
        self.input_widgets = []
        self.mode_buttons = []

        self.mode_var = tk.StringVar(value="color")
        self.threshold_var = tk.IntVar(value=128)
        self.detail_var = tk.IntVar(value=5)
        self.noise_var = tk.BooleanVar(value=True)
        self.smooth_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Ready. Open an image to begin.")

        self._setup_window()
        self._setup_styles()
        self._build_ui()
        self._setup_drag_and_drop()
        self._update_controls()
        self.root.bind("<Control-o>", lambda event: self.open_image())
        self.root.after(120, self._redraw_preview)
        self.root.after(50, self._poll_results)

    def _setup_window(self):
        self.root.title("Vector Studio")
        self.root.geometry("1200x820")
        self.root.minsize(1000, 700)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        try:
            import ctypes
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            dark = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)
            )
        except Exception:
            pass

    def _setup_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Accent.Horizontal.TScale",
            background=PANEL,
            troughcolor="#111111",
            bordercolor="#111111",
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            focuscolor=ACCENT,
            sliderlength=18,
            sliderthickness=14,
        )

    def _build_ui(self):
        self._build_header()
        self._build_preview()
        self._build_controls()
        self._build_status()

    def _build_header(self):
        header = tk.Frame(self.root, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(16, 8))
        header.columnconfigure(0, weight=1)

        brand = tk.Frame(header, bg=BG)
        brand.grid(row=0, column=0, sticky="w")

        accent_bar = tk.Frame(brand, bg=ACCENT, width=4, height=40)
        accent_bar.pack(side="left", padx=(0, 12))
        accent_bar.pack_propagate(False)

        title_box = tk.Frame(brand, bg=BG)
        title_box.pack(side="left")
        tk.Label(
            title_box,
            text="VECTOR STUDIO",
            bg=BG,
            fg=TEXT,
            font=(FONT, 20, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="IMAGE  →  VECTOR",
            bg=BG,
            fg=MUTED,
            font=(FONT, 8, "bold"),
        ).pack(anchor="w")

        right = tk.Frame(header, bg=BG)
        right.grid(row=0, column=1, sticky="e")

        self.file_label = tk.Label(
            right,
            text="No image loaded",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
        )
        self.file_label.pack(side="left", padx=(0, 16))

        self.open_button = self._make_button(right, "Open Image", self.open_image)
        self.open_button.pack(side="left")

    def _build_preview(self):
        preview_wrap = tk.Frame(self.root, bg=BG)
        preview_wrap.grid(row=1, column=0, sticky="nsew", padx=24, pady=6)
        preview_wrap.columnconfigure(0, weight=1)
        preview_wrap.rowconfigure(0, weight=1)

        panel = tk.Frame(
            preview_wrap,
            bg=PANEL,
            highlightbackground=LINE,
            highlightthickness=1,
        )
        panel.grid(row=0, column=0, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(panel, bg=PANEL_DARK, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
        self.canvas.bind("<Configure>", self._on_canvas_resize)

        badge = tk.Label(
            panel,
            text="PREVIEW",
            bg="#1F1F1F",
            fg=MUTED,
            font=(FONT, 7, "bold"),
            padx=8,
            pady=3,
        )
        badge.place(x=10, y=10)

    def _build_controls(self):
        panel = tk.Frame(
            self.root,
            bg=PANEL,
            highlightbackground=LINE,
            highlightthickness=1,
        )
        panel.grid(row=2, column=0, sticky="ew", padx=24, pady=(6, 8))
        inner = tk.Frame(panel, bg=PANEL)
        inner.pack(fill="x", padx=18, pady=14)

        row1 = tk.Frame(inner, bg=PANEL)
        row1.pack(fill="x")

        self.remove_button = self._make_button(
            row1, "Remove Background", self.remove_background, primary=True
        )
        self.remove_button.pack(side="left")

        divider = tk.Frame(row1, bg=LINE, width=1, height=30)
        divider.pack(side="left", padx=14)
        divider.pack_propagate(False)

        tk.Label(
            row1,
            text="MODE",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8, "bold"),
        ).pack(side="left", padx=(0, 10))

        modes = tk.Frame(row1, bg=PANEL)
        modes.pack(side="left")
        for value, text in (
            ("bw", "Black & White"),
            ("gray", "Grayscale"),
            ("color", "Full Color"),
        ):
            button = tk.Radiobutton(
                modes,
                text=text,
                variable=self.mode_var,
                value=value,
                command=self._on_mode_changed,
                indicatoron=False,
                bg=BUTTON,
                fg=TEXT,
                selectcolor=ACCENT,
                activebackground=BUTTON_HOVER,
                activeforeground=TEXT,
                font=(FONT, 9),
                bd=0,
                padx=11,
                pady=7,
                cursor="hand2",
                highlightthickness=0,
            )
            button.pack(side="left", padx=(0, 4))
            self.input_widgets.append(button)
            self.mode_buttons.append(button)

        actions = tk.Frame(row1, bg=PANEL)
        actions.pack(side="right")

        self.export_png_button = self._make_button(
            actions, "Export PNG", self.export_png
        )
        self.export_png_button.pack(side="right", padx=(6, 0))

        self.export_svg_button = self._make_button(
            actions, "Export SVG", self.export_svg
        )
        self.export_svg_button.pack(side="right", padx=(6, 0))

        self.convert_button = self._make_button(
            actions, "Convert to SVG", self.convert_svg, primary=True
        )
        self.convert_button.pack(side="right")

        row2 = tk.Frame(inner, bg=PANEL)
        row2.pack(fill="x", pady=(12, 0))

        threshold_box = tk.Frame(row2, bg=PANEL)
        threshold_box.pack(side="left")
        tk.Label(
            threshold_box,
            text="THRESHOLD",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.threshold_scale = ttk.Scale(
            threshold_box,
            from_=0,
            to=255,
            variable=self.threshold_var,
            command=self._on_threshold_change,
            orient="horizontal",
            length=210,
            style="Accent.Horizontal.TScale",
        )
        self.threshold_scale.pack(side="left")
        self.threshold_value = tk.Label(
            threshold_box,
            text="128",
            bg=PANEL,
            fg=TEXT,
            width=4,
            anchor="w",
            font=(FONT, 9, "bold"),
        )
        self.threshold_value.pack(side="left", padx=(8, 0))

        toggles = tk.Frame(row2, bg=PANEL)
        toggles.pack(side="left", padx=(20, 0))
        self.noise_check = self._make_toggle(
            toggles, "Remove noise", self.noise_var, self._on_noise_toggle
        )
        self.noise_check.pack(side="left", padx=(0, 6))
        self.smooth_check = self._make_toggle(
            toggles, "Smooth edges", self.smooth_var, self._on_noise_toggle
        )
        self.smooth_check.pack(side="left")
        self.input_widgets.append(self.noise_check)
        self.input_widgets.append(self.smooth_check)

        detail_box = tk.Frame(row2, bg=PANEL)
        detail_box.pack(side="right")
        self.detail_value = tk.Label(
            detail_box,
            text="5",
            bg=PANEL,
            fg=TEXT,
            width=2,
            font=(FONT, 9, "bold"),
        )
        self.detail_value.pack(side="right", padx=(8, 0))
        self.detail_scale = ttk.Scale(
            detail_box,
            from_=1,
            to=10,
            variable=self.detail_var,
            command=self._on_detail_change,
            orient="horizontal",
            length=140,
            style="Accent.Horizontal.TScale",
        )
        self.detail_scale.pack(side="right")
        tk.Label(
            detail_box,
            text="DETAIL",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8, "bold"),
        ).pack(side="right", padx=(0, 8))
        self.input_widgets.append(self.threshold_scale)
        self.input_widgets.append(self.detail_scale)

    def _build_status(self):
        status = tk.Frame(self.root, bg=BG, height=28)
        status.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 10))
        status.columnconfigure(0, weight=1)

        self.status_label = tk.Label(
            status,
            textvariable=self.status_var,
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="w")

        tk.Label(
            status,
            text="PNG  ·  JPG  ·  WEBP",
            bg=BG,
            fg="#5F5F5F",
            font=(FONT, 8, "bold"),
        ).grid(row=0, column=1, sticky="e")

    def _make_button(self, parent, text, command, primary=False):
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=ACCENT if primary else BUTTON,
            fg="#151515" if primary else TEXT,
            activebackground=ACCENT_HOVER if primary else BUTTON_HOVER,
            activeforeground="#151515" if primary else TEXT,
            disabledforeground="#777777",
            font=(FONT, 10, "bold" if primary else "normal"),
            bd=0,
            relief="flat",
            padx=16,
            pady=9,
            cursor="hand2",
            highlightthickness=0,
        )
        self.buttons.append(button)
        return button

    def _make_toggle(self, parent, text, variable, command):
        return tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            command=command,
            indicatoron=False,
            bg=BUTTON,
            fg=TEXT,
            selectcolor="#4A2B18",
            activebackground=BUTTON_HOVER,
            activeforeground=TEXT,
            font=(FONT, 9),
            bd=0,
            padx=10,
            pady=7,
            cursor="hand2",
            highlightthickness=0,
        )

    def _setup_drag_and_drop(self):
        if not DND_AVAILABLE:
            return
        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            pass

    def _on_drop(self, event):
        if self.busy:
            return
        try:
            paths = self.root.tk.splitlist(event.data)
        except Exception:
            paths = [event.data]
        for path in paths:
            if path.lower().endswith(IMAGE_TYPES):
                self.load_image(path)
                return
        messagebox.showwarning(
            "Unsupported file",
            "Please drop a PNG, JPG, JPEG, or WEBP image.",
            parent=self.root,
        )

    def open_image(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Open Image",
            initialdir=self.last_dir,
            filetypes=[
                ("Image files", "*.png *.jpg *.jpeg *.webp"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.load_image(path)

    def load_image(self, path):
        try:
            image = Image.open(path)
            image = ImageOps.exif_transpose(image).convert("RGBA")
        except Exception as error:
            messagebox.showerror(
                "Cannot open image",
                f"{os.path.basename(path)}\n\n{error}",
                parent=self.root,
            )
            return

        self.source_path = path
        self.last_dir = os.path.dirname(path)
        self.original_image = image
        self.cutout_image = None
        self.base_image = image
        self.processed_image = image.copy()
        self.svg_text = None
        self.svg_path_count = 0

        name = os.path.basename(path)
        if len(name) > 42:
            name = name[:39] + "..."
        self.file_label.config(text=f"{name}   ·   {image.width} × {image.height}")
        self._set_status("Image loaded. Choose a mode or remove the background.")
        self._redraw_preview()
        self._request_render(immediate=True)

    def remove_background(self):
        if self.busy or self.original_image is None:
            return

        self._set_busy(True, "Removing background... first run downloads the AI model.")
        source = self.original_image.copy()

        def worker():
            try:
                # rembg imports pymatting, which makes numba compile itself
                # on some Windows setups. Alpha matting is not used here, so
                # turning JIT off keeps the first removal fast.
                os.environ['NUMBA_DISABLE_JIT'] = '1'
                from rembg import new_session, remove

                if self.session is None:
                    self.session = new_session("u2net")
                result = remove(source, session=self.session).convert("RGBA")
                if result.size != source.size:
                    result = result.resize(source.size, Image.LANCZOS)
                if np.array(result)[:, :, 3].max() == 0:
                    raise RuntimeError("No foreground was found in this image.")
            except Exception as error:
                self._post(self._background_failed, error)
                return
            self._post(self._background_done, result)

        threading.Thread(target=worker, daemon=True).start()

    def _background_done(self, image):
        if self.closed:
            return
        self.cutout_image = image
        self.base_image = image
        self.processed_image = image.copy()
        self.svg_text = None
        self.svg_path_count = 0
        self.busy = False
        self._set_status("Background removed. Transparent PNG is ready to export.")
        self._update_controls()
        self._redraw_preview()
        self._request_render(immediate=True)

    def _background_failed(self, error):
        if self.closed:
            return
        self.busy = False
        self._set_status("Background removal failed.", error=True)
        self._update_controls()
        messagebox.showerror(
            "Background removal failed",
            f"{error}\n\n"
            "The first removal downloads the U2Net model. "
            "Check your internet connection and try again.",
            parent=self.root,
        )

    def _on_mode_changed(self):
        self._update_controls()
        self._request_render(immediate=True)

    def _on_threshold_change(self, value):
        number = int(round(float(value)))
        self.threshold_value.config(text=str(number))
        self._schedule_render()

    def _on_detail_change(self, value):
        self.detail_value.config(text=str(int(round(float(value)))))

    def _on_noise_toggle(self):
        self._schedule_render()

    def _schedule_render(self, delay=220):
        if self.base_image is None or self.busy:
            return
        if self.slider_job is not None:
            self.root.after_cancel(self.slider_job)
        self.slider_job = self.root.after(delay, self._start_render)

    def _request_render(self, immediate=False):
        if self.base_image is None or self.busy:
            return
        if self.slider_job is not None:
            self.root.after_cancel(self.slider_job)
            self.slider_job = None
        delay = 0 if immediate else 180
        self.slider_job = self.root.after(delay, self._start_render)

    def _start_render(self):
        if self.closed or self.base_image is None or self.busy:
            return

        self.slider_job = None
        self.render_id += 1
        render_id = self.render_id
        self.render_pending = True
        self.svg_text = None
        self.svg_path_count = 0
        self._update_controls()

        base = self.base_image.copy()
        mode = self.mode_var.get()
        threshold = int(self.threshold_var.get())
        remove_noise = bool(self.noise_var.get())
        smooth_edges = bool(self.smooth_var.get())

        def worker():
            try:
                result = apply_processing(
                    base, mode, threshold, remove_noise, smooth_edges
                )
            except Exception as error:
                self._post(self._render_failed, render_id, error)
                return
            self._post(self._render_done, render_id, result)

        threading.Thread(target=worker, daemon=True).start()

    def _render_done(self, render_id, image):
        if self.closed or render_id != self.render_id:
            return
        self.render_pending = False
        self.processed_image = image
        self._redraw_preview()
        if self.cutout_image is not None:
            self._set_status("Background removed. Preview updated. Export or convert to SVG.")
        else:
            self._set_status("Preview updated. Convert to SVG when you are happy.")
        self._update_controls()

    def _render_failed(self, render_id, error):
        if self.closed or render_id != self.render_id:
            return
        self.render_pending = False
        self._set_status("Image processing failed.", error=True)
        self._update_controls()
        messagebox.showerror("Image processing failed", str(error), parent=self.root)

    def convert_svg(self):
        if self.busy or self.render_pending or self.processed_image is None:
            return

        self._set_busy(True, "Converting image to vector paths...")
        image = self.processed_image.copy()
        mode = self.mode_var.get()
        detail = int(self.detail_var.get())

        def worker():
            try:
                svg = make_svg(image, mode, detail)
            except Exception as error:
                self._post(self._svg_failed, error)
                return
            self._post(self._svg_done, svg)

        threading.Thread(target=worker, daemon=True).start()

    def _svg_done(self, svg):
        if self.closed:
            return
        self.svg_text = svg
        self.svg_path_count = count_paths(svg)
        self.busy = False
        self._set_status(f"SVG ready with {self.svg_path_count} vector paths.")
        self._update_controls()

    def _svg_failed(self, error):
        if self.closed:
            return
        self.busy = False
        self._set_status("SVG conversion failed.", error=True)
        self._update_controls()
        messagebox.showerror("SVG conversion failed", str(error), parent=self.root)

    def export_svg(self):
        if self.svg_text is None:
            messagebox.showinfo(
                "No SVG yet",
                "Click Convert to SVG first.",
                parent=self.root,
            )
            return

        initial = self._export_name("_vector.svg")
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export SVG",
            initialdir=self.last_dir,
            initialfile=initial,
            defaultextension=".svg",
            filetypes=[("SVG file", "*.svg")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as file:
                file.write(self.svg_text)
        except Exception as error:
            messagebox.showerror("Export failed", str(error), parent=self.root)
            return
        self._set_status(f"SVG saved: {os.path.basename(path)}")

    def export_png(self):
        if self.processed_image is None:
            return
        initial = self._export_name("_vector.png")
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export PNG",
            initialdir=self.last_dir,
            initialfile=initial,
            defaultextension=".png",
            filetypes=[("PNG image", "*.png")],
        )
        if not path:
            return
        try:
            self.processed_image.save(path, "PNG")
        except Exception as error:
            messagebox.showerror("Export failed", str(error), parent=self.root)
            return
        self._set_status(f"PNG saved: {os.path.basename(path)}")

    def _export_name(self, suffix):
        if self.source_path:
            stem = os.path.splitext(os.path.basename(self.source_path))[0]
        else:
            stem = "vector_studio"
        return stem + suffix

    def _update_controls(self):
        has_original = self.original_image is not None
        has_base = self.base_image is not None
        has_processed = self.processed_image is not None
        has_svg = self.svg_text is not None
        bw_mode = self.mode_var.get() == "bw"

        for button in self.buttons:
            button.config(state="disabled" if self.busy else "normal")

        if not self.busy:
            self.open_button.config(state="normal")
            self.remove_button.config(state="normal" if has_original else "disabled")
            can_use_image = has_base and not self.render_pending
            self.convert_button.config(state="normal" if can_use_image else "disabled")
            self.export_png_button.config(
                state="normal" if has_processed and not self.render_pending else "disabled"
            )
            self.export_svg_button.config(
                state="normal" if has_svg and not self.render_pending else "disabled"
            )

        for widget in self.input_widgets:
            if self.busy:
                widget.config(state="disabled")
            else:
                widget.config(state="normal")

        threshold_state = "normal" if (has_base and bw_mode and not self.busy) else "disabled"
        toggle_state = "normal" if (has_base and bw_mode and not self.busy) else "disabled"
        self.threshold_scale.config(state=threshold_state)
        self.noise_check.config(state=toggle_state)
        self.smooth_check.config(state=toggle_state)
        self.detail_scale.config(state="normal" if (has_base and not self.busy) else "disabled")

        for button in self.mode_buttons:
            selected = button.cget("value") == self.mode_var.get()
            button.config(
                bg=ACCENT if selected else BUTTON,
                fg="#151515" if selected else TEXT,
                activebackground=ACCENT_HOVER if selected else BUTTON_HOVER,
            )

    def _set_busy(self, busy, message=None):
        self.busy = busy
        if message:
            self._set_status(message)
        self._update_controls()
        self.root.update_idletasks()

    def _set_status(self, message, error=False):
        self.status_var.set(message)
        self.status_label.config(fg=ERROR if error else MUTED)

    def _post(self, func, *args):
        self.result_queue.put((func, args))

    def _poll_results(self):
        if self.closed:
            return
        while True:
            try:
                func, args = self.result_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args)
            except Exception as error:
                self._set_status(f"Unexpected error: {error}", error=True)
        if not self.closed:
            self.root.after(50, self._poll_results)

    def _on_canvas_resize(self, event):
        if self.preview_job is not None:
            self.root.after_cancel(self.preview_job)
        self.preview_job = self.root.after(100, self._redraw_preview)

    def _redraw_preview(self):
        self.preview_job = None
        if self.closed:
            return

        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width < 20 or height < 20:
            return

        self.canvas.delete("all")

        if self.processed_image is None:
            self.canvas.create_text(
                width // 2,
                height // 2 - 10,
                text="DROP AN IMAGE HERE",
                fill="#6A6A6A",
                font=(FONT, 15, "bold"),
            )
            self.canvas.create_text(
                width // 2,
                height // 2 + 22,
                text="or click Open Image",
                fill="#555555",
                font=(FONT, 10),
            )
            return

        preview = self.processed_image.copy()
        preview.thumbnail((max(40, width - 48), max(40, height - 48)), Image.LANCZOS)
        board = make_checkerboard(preview.size)
        board.paste(preview, (0, 0), preview)

        self.preview_photo = ImageTk.PhotoImage(board)
        x = (width - preview.width) // 2
        y = (height - preview.height) // 2
        self.canvas.create_image(x, y, image=self.preview_photo, anchor="nw")
        self.canvas.create_rectangle(
            x,
            y,
            x + preview.width,
            y + preview.height,
            outline="#404040",
        )

    def _on_close(self):
        self.closed = True
        self.root.destroy()


def main():
    if DND_AVAILABLE:
        try:
            root = TkinterDnD.Tk()
        except Exception:
            root = tk.Tk()
    else:
        root = tk.Tk()
    VectorStudioApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
