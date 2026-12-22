"""The AI assistant panel, which slides in from the right.

The thinking happens on the server (server/ai.py); this file only shows the result.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

from client.ui import motion, theme
from client.ui.board.drawing import rounded_box
from client.ui.widgets import Button

DRAWER_WIDTH = 320  # pixels, before display scaling
OPEN_MS, CLOSE_MS = 260, 180  # closing is quicker: the user has already decided
GROUP_COLORS = ["#c4372f", "#2c7a3f", "#2a52c9", "#a8620a", "#7b3fb0", "#0d7280"]


class AssistantDrawer(tk.Frame):
    """The side panel where the AI assistant groups the objects on the board and answers questions.
    """

    def __init__(self, board):
        super().__init__(board, bg=theme.SURFACE)
        self.board = board
        self.is_open = False
        self.visible_part = 0.0  # 0 = hidden, 1 = fully out; in between while sliding
        self.busy = False  # True while waiting for the analysis
        self._animation = None
        self._build()

    def _build(self) -> None:
        tk.Frame(self, bg=theme.BORDER, width=theme.px(1)).pack(side="left", fill="y")  # the left edge line
        main = tk.Frame(self, bg=theme.SURFACE)
        main.pack(side="left", fill="both", expand=True, padx=theme.px(18), pady=theme.px(16))
        header = tk.Frame(main, bg=theme.SURFACE)
        header.pack(fill="x")
        tk.Label(header, text="Assistant", font=theme.font(17, "semibold"), bg=theme.SURFACE,
                 fg=theme.TEXT).pack(side="left")
        Button(header, icon="close", kind="ghost", height=30, command=self.close).pack(side="right")
        tk.Label(main, text="Summarise the board and spot themes.", font=theme.font(12), bg=theme.SURFACE,
                 fg=theme.TEXT_MUTED).pack(anchor="w", pady=(0, theme.px(12)))
        self.analyze_button = Button(main, "Analyze board", kind="primary", icon="spark", height=40,
                                     command=self.analyze)
        self.analyze_button.pack(fill="x")

        # Tk cannot scroll a Frame, so the results Frame is placed inside a Canvas, which can.
        self.scroll_canvas = tk.Canvas(main, bg=theme.SURFACE, highlightthickness=0, width=1)
        self.scroll_canvas.pack(fill="both", expand=True, pady=(theme.px(14), 0))
        self.results = tk.Frame(self.scroll_canvas, bg=theme.SURFACE)
        self._results_window = self.scroll_canvas.create_window(0, 0, anchor="nw", window=self.results)
        self.scroll_canvas.bind("<Configure>", self._on_resize)
        self.results.bind("<Configure>", self._update_scroll_area)
        self._scroll_with_wheel(self.scroll_canvas)
        self._scroll_with_wheel(self.results)

    # ---- scrolling ----------------------------------------------------------------------
    def _on_resize(self, event) -> None:
        self.scroll_canvas.itemconfigure(self._results_window, width=event.width)
        wrap_width = self._wrap_width()
        for child in self.results.winfo_children():
            if isinstance(child, tk.Label):
                child.config(wraplength=wrap_width)

    def _update_scroll_area(self, event) -> None:
        self.scroll_canvas.configure(scrollregion=(0, 0, 0, event.height))

    def _scroll_with_wheel(self, widget) -> None:
        def on_wheel(event):
            if self.results.winfo_height() > self.scroll_canvas.winfo_height():  # there is more to see
                self.scroll_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        widget.bind("<MouseWheel>", on_wheel)

    def _wrap_width(self) -> int:
        return max(theme.px(240), self.scroll_canvas.winfo_width() - theme.px(8))

    # ---- opening and closing ----------------------------------------------------------------
    def toggle(self) -> None:
        if self.is_open:
            self.close()
        else:
            self.open()

    def open(self) -> None:
        self.is_open = True
        self._slide_to(1.0, OPEN_MS)

    def close(self) -> None:
        self.is_open = False
        self._slide_to(0.0, CLOSE_MS)

    def _slide_to(self, target: float, duration_ms: int) -> None:
        if self._animation:
            self._animation.cancel()
        start = self.visible_part  # continue from where it is, even half way

        def step(progress):
            self.visible_part = start + (target - start) * progress
            self.place_on_screen()

        self._animation = motion.Animation(self, duration_ms, step, motion.EASE_DRAWER,
                                           when_done=self.board.controls.layout)

    def place_on_screen(self) -> None:
        if self.visible_part <= 0.001:
            self.place_forget()
            return
        width = theme.px(DRAWER_WIDTH)
        # relx=1.0 is the right edge; a negative x pulls the drawer into view.
        self.place(relx=1.0, x=-round(width * self.visible_part), y=0, width=width, relheight=1.0)
        self.tkraise()

    # ---- analysis --------------------------------------------------------------------------
    def analyze(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.analyze_button.change(text="Analyzing…", enabled=False)
        self.board.app.network.request("ai_analyze", self._on_analysis)

    def _on_analysis(self, response: dict) -> None:
        if not self.winfo_exists():
            return
        self.busy = False
        self.analyze_button.change(text="Analyze again", enabled=True)
        for child in self.results.winfo_children():  # remove the previous results
            child.destroy()
        self.scroll_canvas.yview_moveto(0)  # back to the top

        if not response["ok"]:
            message = response["error"]
            self._add_paragraph(message[:1].upper() + message[1:], theme.DANGER)
            return
        self._show_analysis(response["analysis"])

    def _show_analysis(self, analysis: dict) -> None:
        self._add_paragraph(analysis["summary"])
        if analysis["key_topics"]:
            self._add_heading("Key topics")
            self._add_topic_chips(analysis["key_topics"])
        if analysis["categories"]:
            self._add_heading("Groups")
            for index, group in enumerate(analysis["categories"]):
                self._add_group(group, GROUP_COLORS[index % len(GROUP_COLORS)])
        if analysis["suggestions"]:
            self._add_heading("Suggestions")
            for suggestion in analysis["suggestions"]:
                self._add_paragraph("•  " + suggestion, theme.TEXT_MUTED)
        self._add_paragraph(f"Source: {analysis['provider']}", theme.TEXT_FAINT)

    def _add_heading(self, text: str) -> None:
        label = tk.Label(self.results, text=text, bg=theme.SURFACE, fg=theme.TEXT,
                         font=theme.font(13, "semibold"), anchor="w")
        label.pack(fill="x", pady=(theme.px(14), theme.px(4)))
        self._scroll_with_wheel(label)

    def _add_paragraph(self, text: str, color=theme.TEXT) -> None:
        label = tk.Label(self.results, text=text, bg=theme.SURFACE, fg=color, font=theme.font(13),
                         justify="left", anchor="w", wraplength=self._wrap_width())
        label.pack(fill="x", pady=theme.px(2))
        self._scroll_with_wheel(label)

    def _add_topic_chips(self, topics: list) -> None:
        """Small rounded labels that wrap onto new lines."""
        canvas = tk.Canvas(self.results, bg=theme.SURFACE, highlightthickness=0, height=1)
        canvas.pack(fill="x")
        chip_font = tkfont.Font(font=theme.font(12))  # used to measure text width
        line_width = max(theme.px(240), self.scroll_canvas.winfo_width())
        chip_height, spacing = theme.px(24), theme.px(6)
        x, y = 0, 0
        for topic in topics:
            chip_width = chip_font.measure(topic) + theme.px(18)
            if x and x + chip_width > line_width:  # does not fit: start a new line
                x, y = 0, y + chip_height + spacing
            rounded_box(canvas, x, y, x + chip_width, y + chip_height, chip_height / 2, fill=theme.SUNKEN)
            canvas.create_text(x + chip_width / 2, y + chip_height / 2, text=topic, font=theme.font(12),
                               fill=theme.TEXT)
            x += chip_width + spacing
        canvas.config(height=y + chip_height)
        self._scroll_with_wheel(canvas)

    def _add_group(self, group: dict, color: str) -> None:
        """A row. Hovering outlines its objects on the board; clicking zooms to them."""
        object_ids = group["object_ids"]
        row = tk.Frame(self.results, bg=theme.SURFACE, cursor="hand2", padx=theme.px(6), pady=theme.px(5))
        row.pack(fill="x")
        dot = tk.Label(row, text="●", fg=color, bg=theme.SURFACE, font=theme.font(12))
        name = tk.Label(row, text=group["name"], fg=theme.TEXT, bg=theme.SURFACE, font=theme.font(13))
        count = tk.Label(row, text=str(len(object_ids)), fg=theme.TEXT_MUTED, bg=theme.SURFACE, font=theme.font(12))
        dot.pack(side="left")
        name.pack(side="left", padx=(theme.px(6), 0))
        count.pack(side="right")
        parts = (row, dot, name, count)

        def set_row_background(background):
            for part in parts:
                part.config(bg=background)

        def on_enter(_event):
            set_row_background(theme.SUNKEN)
            self.board.highlight(object_ids, color)

        def on_leave(_event):
            set_row_background(theme.SURFACE)
            self.board.highlight([], color)

        row.bind("<Enter>", on_enter)
        row.bind("<Leave>", on_leave)
        for part in parts:
            part.bind("<ButtonRelease-1>", lambda event: self.board.show_group(object_ids))
            self._scroll_with_wheel(part)
