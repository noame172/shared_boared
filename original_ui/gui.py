"""Tkinter GUI: login -> board list -> interactive shared board."""
from __future__ import annotations

import json
import queue
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

from client.net import NetworkClient

BG, PANEL, INK, ACCENT = "#f9fbfd", "#ffffff", "#202124", "#1a73e8"
WORK, TOOLBAR = "#f9fbfd", "#edf2fa"  # Google-Docs-like workspace / toolbar pill
SWATCHES = ["#fff475", "#f28b82", "#ccff90", "#aecbfa", "#d7aefb", "#5f6368"]
TOOLS = [("text", "I  Text"), ("select", "↖ Select"), ("sticky", "▤ Sticky"),
         ("rect", "▭ Rect"), ("circle", "◯ Circle"), ("line", "╱ Line")]
USER_COLORS = ["#d84315", "#2e7d32", "#6a1b9a", "#00838f", "#ef6c00", "#ad1457"]


class App(tk.Tk):
    def __init__(self, host: str, port: int, cafile: str, auto: dict | None = None, title_suffix=""):
        super().__init__()
        self.title("Shared Board" + title_suffix)
        self.geometry("1180x760")
        self.minsize(900, 600)
        self.configure(bg=BG)
        self.host, self.port, self.auto = host, port, auto or {}
        self.inbox: queue.Queue = queue.Queue()
        self.net = NetworkClient(cafile, dispatch=self.inbox.put)  # callbacks run on the Tk thread
        self.net.on_push = self._on_push
        self.net.on_disconnect = self._on_disconnect
        self.username = ""
        self.board_frame: BoardFrame | None = None
        self.current: tk.Frame | None = None

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Accent.TButton", background=ACCENT, foreground="white", padding=6)
        style.map("Accent.TButton", background=[("active", "#1659ad")])
        self.status = tk.StringVar(value="Not connected")
        bar = tk.Frame(self, bg="#e6e1d6")
        bar.pack(side="bottom", fill="x")
        self.dot = tk.Label(bar, text="●", fg="#c62828", bg="#e6e1d6")
        self.dot.pack(side="left", padx=(10, 2))
        self.conn_label = tk.Label(bar, text="Disconnected", bg="#e6e1d6", fg=INK)
        self.conn_label.pack(side="left")
        tk.Label(bar, textvariable=self.status, bg="#e6e1d6", fg="#546e7a").pack(side="right", padx=10)
        self.show(LoginFrame(self))
        self.after(25, self._pump)
        if self.auto.get("user"):
            self.after(300, lambda: self.current.submit("login", auto=True))

    # ---- thread-safe callback pump ----------------------------------------------------
    def _pump(self) -> None:
        try:
            while True:
                self.inbox.get_nowait()()
        except queue.Empty:
            pass
        self.after(25, self._pump)

    def show(self, frame: tk.Frame) -> None:
        if self.current is not None:
            self.current.destroy()
        self.current = frame
        frame.pack(fill="both", expand=True)

    def notify(self, text: str) -> None:
        self.status.set(text)

    def set_connected(self, ok: bool) -> None:
        self.dot.config(fg="#2e7d32" if ok else "#c62828")
        self.conn_label.config(text=f"Connected · {self.net.tls_version} encrypted" if ok else "Disconnected")

    def _on_push(self, msg: dict) -> None:
        if self.board_frame is not None:
            self.board_frame.handle_push(msg)

    def _on_disconnect(self) -> None:
        self.set_connected(False)
        self.notify("Connection lost")
        messagebox.showwarning("Shared Board", "Lost connection to the server.")
        self.board_frame = None
        self.show(LoginFrame(self))

    def logged_in(self, username: str) -> None:
        self.username = username
        frame = BoardsFrame(self)
        self.show(frame)
        if self.auto.get("board"):  # demo convenience: jump straight into a named board
            self.net.request("list_boards", lambda r: self._auto_join(frame, r))

    def _auto_join(self, frame, r) -> None:
        for b in r.get("boards", []):
            if b["name"] == self.auto["board"]:
                frame.refresh()
                self.after(150, lambda: (frame.tree.selection_set(str(b["id"])), frame.join()))
                return


class LoginFrame(tk.Frame):
    def __init__(self, app: App):
        super().__init__(app, bg=BG)
        self.app = app
        card = tk.Frame(self, bg=PANEL, padx=34, pady=28, highlightbackground="#d7d0c0", highlightthickness=1)
        card.place(relx=0.5, rely=0.45, anchor="center")
        tk.Label(card, text="Shared Board", font=("Helvetica", 24, "bold"), bg=PANEL, fg=INK).grid(columnspan=2)
        tk.Label(card, text="Collaborate in real time", bg=PANEL, fg="#78909c").grid(columnspan=2, pady=(0, 16))
        self.vars = {k: tk.StringVar(value=v) for k, v in
                     (("host", app.host), ("port", str(app.port)),
                      ("user", app.auto.get("user", "")), ("password", app.auto.get("password", "")))}
        for i, (key, label) in enumerate((("host", "Server"), ("port", "Port"),
                                          ("user", "Username"), ("password", "Password")), start=2):
            tk.Label(card, text=label, bg=PANEL, anchor="w").grid(row=i, column=0, sticky="w", pady=4)
            ttk.Entry(card, textvariable=self.vars[key], width=26, show="•" if key == "password" else "")\
                .grid(row=i, column=1, pady=4, padx=(12, 0))
        self.msg = tk.Label(card, text="", fg="#c62828", bg=PANEL, wraplength=300)
        self.msg.grid(row=6, columnspan=2, pady=(8, 0))
        btns = tk.Frame(card, bg=PANEL)
        btns.grid(row=7, columnspan=2, pady=(10, 0))
        ttk.Button(btns, text="Log in", style="Accent.TButton", command=lambda: self.submit("login")).pack(side="left", padx=4)
        ttk.Button(btns, text="Register", command=lambda: self.submit("register")).pack(side="left", padx=4)
        self.bind_all("<Return>", lambda e: self.submit("login") if isinstance(app.current, LoginFrame) else None)

    def _fail(self, text: str) -> None:
        self.msg.config(text=text)

    def submit(self, action: str, auto: bool = False) -> None:
        app, v = self.app, self.vars
        user, pw = v["user"].get().strip(), v["password"].get()
        try:
            host, port = v["host"].get().strip(), int(v["port"].get())
        except ValueError:
            return self._fail("Port must be a number")
        self.msg.config(text="Connecting…", fg=ACCENT)

        def work():  # connect off the GUI thread so the window never freezes
            try:
                if not app.net.connected:
                    app.net.connect(host, port)
            except Exception as exc:
                return app.inbox.put(lambda: (self.msg.config(fg="#c62828"), self._fail(f"Cannot connect: {exc}")))
            app.inbox.put(lambda: after_connect())

        tried_register: list = []

        def after_connect():
            app.set_connected(True)
            if action == "register":
                app.net.request("register", lambda r: on_registered(r), username=user, password=pw)
            else:
                login()

        def on_registered(r):
            if r["ok"]:
                self.msg.config(fg="#2e7d32", text="Registered - logging in…")
                login()
            else:
                self.msg.config(fg="#c62828", text=r["error"])

        def login():
            app.net.request("login", on_login, username=user, password=pw)

        def on_login(r):
            if r["ok"]:
                app.logged_in(r["username"])
            elif auto and r.get("code") == "autherror" and not tried_register:
                tried_register.append(1)
                app.net.request("register", lambda rr: on_registered(rr), username=user, password=pw)
            else:
                self.msg.config(fg="#c62828", text=r["error"])

        import threading
        threading.Thread(target=work, daemon=True).start()


class BoardsFrame(tk.Frame):
    def __init__(self, app: App):
        super().__init__(app, bg=BG)
        self.app = app
        tk.Label(self, text=f"Welcome, {app.username}", font=("Helvetica", 20, "bold"), bg=BG, fg=INK)\
            .pack(anchor="w", padx=30, pady=(26, 2))
        tk.Label(self, text="Pick a board to join, or create a new one.", bg=BG, fg="#78909c")\
            .pack(anchor="w", padx=30)
        self.tree = ttk.Treeview(self, columns=("owner", "online"), height=12)
        self.tree.heading("#0", text="Board")
        self.tree.heading("owner", text="Owner")
        self.tree.heading("online", text="Online now")
        self.tree.column("owner", width=140)
        self.tree.column("online", width=100)
        self.tree.pack(fill="x", padx=30, pady=16)
        self.tree.bind("<Double-1>", lambda e: self.join())
        row = tk.Frame(self, bg=BG)
        row.pack(anchor="w", padx=30)
        self.name = tk.StringVar()
        ttk.Entry(row, textvariable=self.name, width=26).pack(side="left")
        ttk.Button(row, text="Create board", command=self.create).pack(side="left", padx=6)
        ttk.Button(row, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(row, text="Join selected  →", style="Accent.TButton", command=self.join).pack(side="right")
        self.refresh()

    def refresh(self) -> None:
        def done(r):
            self.tree.delete(*self.tree.get_children())
            for b in r.get("boards", []):
                self.tree.insert("", "end", iid=str(b["id"]), text=b["name"], values=(b["owner"], b["online"]))
        self.app.net.request("list_boards", done)

    def create(self) -> None:
        def done(r):
            self.app.notify(f"Board created - invite code {r['invite_code']}" if r["ok"] else r["error"])
            self.name.set("")
            self.refresh()
        self.app.net.request("create_board", done, name=self.name.get())

    def join(self, invite_code: str | None = None) -> None:
        sel = self.tree.selection()
        if not sel:
            return self.app.notify("Select a board first")
        if invite_code is None:
            invite_code = self.app.auto.pop("invite", None)  # demo: --invite on the command line

        def done(r):
            if not r["ok"]:
                if r.get("code") == "inviterequired" or r.get("error") == "wrong invite code":
                    return self._ask_invite(r)
                return self.app.notify(r["error"])
            self.app.board_frame = BoardFrame(self.app, r)
            self.app.show(self.app.board_frame)
        self.app.net.request("join_board", done, board_id=int(sel[0]), invite_code=invite_code)

    def _ask_invite(self, r: dict) -> None:
        prompt = ("Wrong code, try again:" if r.get("code") == "forbidden" else
                  "This board is private.\nEnter the invite code you got from its owner:")
        code = simpledialog.askstring("Invite code", prompt, parent=self)
        if code and code.strip():
            self.join(code.strip())
        else:
            self.app.notify("An invite code is needed to join that board")


class BoardFrame(tk.Frame):
    PAGE_W, PAGE_H = 900, 1300

    def __init__(self, app: App, joined: dict):
        super().__init__(app, bg=WORK)
        self.app = app
        self.board = joined["board"]
        self.role = joined["role"]
        self.objects: dict[str, dict] = {}
        self.tool = tk.StringVar(value="text")
        self.color = SWATCHES[0]
        self.selected: str | None = None
        self.drag: dict | None = None
        self._edit: dict | None = None
        self.last_sent = 0.0
        fams = set(tkfont.families())
        self.font = next((f for f in ("Segoe UI", "Arial", "Helvetica") if f in fams), "TkDefaultFont")

        # ---- header: title + collaborators (like the Docs title row) ----
        head = tk.Frame(self, bg=WORK)
        head.pack(fill="x", padx=14, pady=(10, 4))
        ttk.Button(head, text="← Boards", width=9, command=self.leave).pack(side="left")
        tk.Label(head, text="▤", font=(self.font, 20), fg=ACCENT, bg=WORK).pack(side="left", padx=(12, 6))
        tk.Label(head, text=self.board["name"], font=(self.font, 15), bg=WORK, fg=INK).pack(side="left")
        tk.Label(head, text=f"  ·  {self.role}", font=(self.font, 10), bg=WORK, fg="#5f6368").pack(side="left")
        self.invite = tk.StringVar(value=joined.get("invite_code", ""))
        if self.invite.get():  # only the owner receives the code
            tk.Label(head, text="   Invite code:", font=(self.font, 10), bg=WORK, fg="#5f6368").pack(side="left")
            tk.Label(head, textvariable=self.invite, font=("Consolas", 11, "bold"), bg=WORK, fg=ACCENT).pack(side="left", padx=4)
            ttk.Button(head, text="Copy", width=5, command=self.copy_invite).pack(side="left")
            ttk.Button(head, text="New code", width=9, command=self.reset_invite).pack(side="left", padx=4)
        self.people = tk.Canvas(head, height=32, bg=WORK, highlightthickness=0, width=420)
        self.people.pack(side="right")

        # ---- pill toolbar ----
        pill = tk.Frame(self, bg=TOOLBAR, padx=8, pady=5)
        pill.pack(fill="x", padx=14, pady=(0, 8))
        for key, label in TOOLS:
            rb = tk.Radiobutton(pill, text=label, variable=self.tool, value=key, indicatoron=False, bd=0,
                                padx=10, pady=5, bg=TOOLBAR, activebackground="#d3e3fd", selectcolor="#d3e3fd",
                                font=(self.font, 10), relief="flat", command=self._tool_changed, cursor="hand2")
            rb.pack(side="left", padx=1)
        tk.Frame(pill, bg="#c7c7c7", width=1, height=22).pack(side="left", padx=10)
        for c in SWATCHES:
            b = tk.Label(pill, bg=c, width=2, height=1, relief="flat", cursor="hand2",
                         highlightthickness=1, highlightbackground="#bdc1c6")
            b.pack(side="left", padx=3)
            b.bind("<Button-1>", lambda e, c=c: self.pick_color(c))
        tk.Frame(pill, bg="#c7c7c7", width=1, height=22).pack(side="left", padx=10)
        ttk.Button(pill, text="🗑 Delete", width=9, command=self.delete_selected).pack(side="left")
        ttk.Button(pill, text="Export…", command=self.export).pack(side="right", padx=(4, 0))
        ttk.Button(pill, text="Import…", command=self.import_).pack(side="right")

        # ---- assistant side panel ----
        side = tk.Frame(self, bg=PANEL, width=280, highlightbackground="#dadce0", highlightthickness=1)
        side.pack(side="right", fill="y", padx=(0, 14), pady=(0, 10))
        side.pack_propagate(False)
        tk.Label(side, text="✨ AI assistant", font=(self.font, 13, "bold"), bg=PANEL, fg=INK).pack(anchor="w", padx=14, pady=(14, 2))
        tk.Label(side, text="Summarise and organise this board", font=(self.font, 9), bg=PANEL, fg="#5f6368").pack(anchor="w", padx=14)
        ttk.Button(side, text="Analyze board", style="Accent.TButton", command=self.analyze).pack(fill="x", padx=14, pady=12)
        self.ai_text = tk.Text(side, wrap="word", bd=0, bg=PANEL, font=(self.font, 10), padx=2, pady=2, highlightthickness=0)
        self.ai_text.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self._ai_write("Press “Analyze board” to get a summary, key topics, categories and suggestions.")

        # ---- the page ----
        wrap = tk.Frame(self, bg=WORK)
        wrap.pack(side="left", fill="both", expand=True, padx=(14, 10), pady=(0, 10))
        self.cv = tk.Canvas(wrap, bg=WORK, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.cv.bind("<Configure>", self._layout)
        self.cv.bind("<MouseWheel>", lambda e: self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.cv.bind("<Button-4>", lambda e: self.cv.yview_scroll(-1, "units"))
        self.cv.bind("<Button-5>", lambda e: self.cv.yview_scroll(1, "units"))
        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_motion)
        self.cv.bind("<ButtonRelease-1>", self.on_release)
        self.cv.bind("<Double-Button-1>", self.on_double)
        self.cv.bind("<Motion>", self.on_hover)
        app.bind("<Delete>", lambda e: self.delete_selected())
        self._page()
        self._tool_changed()

        self.set_users(joined["users"])
        for o in joined["objects"]:
            self.objects[o["id"]] = o
            self.draw(o)
        app.notify(f"Joined '{self.board['name']}' as {self.role}  -  pick the Text tool and click anywhere on the page to type")

    # ---- page / layout ------------------------------------------------------------------------
    def _page(self) -> None:
        w, h = self.PAGE_W, self.PAGE_H
        self.cv.create_rectangle(3, 4, w + 3, h + 4, fill="#dadce0", outline="", tags="page")  # soft shadow
        self.cv.create_rectangle(0, 0, w, h, fill="white", outline="#dadce0", tags="page")

    def _layout(self, e=None) -> None:
        margin = max(30, (self.cv.winfo_width() - self.PAGE_W) // 2)
        self.cv.configure(scrollregion=(-margin, -10, self.PAGE_W + margin, self.PAGE_H + 20))

    def _ai_write(self, text: str) -> None:
        self.ai_text.config(state="normal")
        self.ai_text.delete("1.0", "end")
        self.ai_text.insert("1.0", text)
        self.ai_text.config(state="disabled")

    def set_users(self, names: list[str]) -> None:
        self.people.delete("all")
        x = 410
        for n in reversed(names):
            col = USER_COLORS[sum(map(ord, n)) % len(USER_COLORS)]
            label = n + (" (you)" if n == self.app.username else "")
            tid = self.people.create_text(x, 16, text=label, anchor="e", font=(self.font, 9), fill="#5f6368")
            x0 = self.people.bbox(tid)[0] - 8
            self.people.create_oval(x0 - 24, 4, x0, 28, fill=col, outline="white", width=2)
            self.people.create_text(x0 - 12, 16, text=n[0].upper(), fill="white", font=(self.font, 10, "bold"))
            x = x0 - 34

    def copy_invite(self) -> None:
        self.app.clipboard_clear()
        self.app.clipboard_append(self.invite.get())
        self.app.notify("Invite code copied - send it to whoever should join")

    def reset_invite(self) -> None:
        if not messagebox.askyesno("New invite code", "Make a new code? The old one stops working "
                                   "(people who already joined keep access)."):
            return

        def done(r):
            if r["ok"]:
                self.invite.set(r["invite_code"])
            self.app.notify("New invite code created" if r["ok"] else r["error"])
        self.app.net.request("reset_invite", done)

    def pick_color(self, c: str) -> None:
        self.color = c
        if self.selected:
            self.update_object(self.selected, {"color": c})

    def _tool_changed(self) -> None:
        self.commit_edit()
        self.cv.config(cursor={"select": "arrow", "text": "xterm"}.get(self.tool.get(), "crosshair"))

    # ---- rendering ----------------------------------------------------------------------------
    def draw(self, o: dict) -> None:
        tag = "o_" + o["id"]
        self.cv.delete(tag)
        x, y, w, h, c, k = o["x"], o["y"], o["w"], o["h"], o["color"], o["kind"]
        t = (tag, "obj")
        if k == "rect":
            self.cv.create_rectangle(x, y, x + w, y + h, fill=c, outline="#5f6368", width=1, tags=t)
        elif k == "circle":
            self.cv.create_oval(x, y, x + w, y + h, fill=c, outline="#5f6368", width=1, tags=t)
        elif k == "line":
            self.cv.create_line(x, y, x + w, y + h, fill=c, width=3, capstyle="round", tags=t)
        elif k == "text":
            self.cv.create_text(x + 8, y + 6, anchor="nw", text=o["content"], fill=c, width=w - 16,
                                font=(self.font, 14), tags=t)
        elif k == "sticky":
            self.cv.create_rectangle(x + 3, y + 4, x + w + 3, y + h + 4, fill="#e3e3e3", outline="", tags=t)
            self.cv.create_rectangle(x, y, x + w, y + h, fill=c, outline="", tags=t)
            self.cv.create_text(x + 10, y + 8, anchor="nw", text=o["content"], width=w - 20,
                                font=(self.font, 12), fill=INK, tags=t)
        if k in ("rect", "circle") and o["content"]:
            self.cv.create_text(x + w / 2, y + h / 2, text=o["content"], width=max(w - 10, 20),
                                font=(self.font, 12), fill=INK, tags=t)
        if k in ("sticky", "rect", "circle"):
            col = USER_COLORS[sum(map(ord, o["creator"])) % len(USER_COLORS)]
            self.cv.create_text(x + 8, y + h - 5, anchor="sw", text=o["creator"], font=(self.font, 8), fill=col, tags=t)
        self.cv.tag_lower("page")
        self.refresh_selection()

    def erase(self, obj_id: str) -> None:
        self.cv.delete("o_" + obj_id)
        if self.selected == obj_id:
            self.selected = None
        self.refresh_selection()

    def refresh_selection(self) -> None:
        self.cv.delete("sel")
        if self.selected and self.cv.find_withtag("o_" + self.selected):
            bb = self.cv.bbox("o_" + self.selected)
            if bb:  # None while the object is hidden for editing
                self.cv.create_rectangle(bb[0] - 3, bb[1] - 3, bb[2] + 3, bb[3] + 3, outline=ACCENT, width=2, tags="sel")

    def hit(self, x: float, y: float) -> str | None:
        for item in reversed(self.cv.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            for tg in self.cv.gettags(item):
                if tg.startswith("o_"):
                    return tg[2:]
        return None

    # ---- inline text editing (click, I-beam cursor, type) -----------------------------------------
    def begin_edit(self, x=0, y=0, kind="text", oid: str | None = None) -> None:
        self.commit_edit()
        if oid:
            o = self.objects[oid]
            kind, x, y, w, h, text, color = o["kind"], o["x"], o["y"], o["w"], o["h"], o["content"], o["color"]
            self.cv.itemconfigure("o_" + oid, state="hidden")
            self.selected = oid
            self.refresh_selection()
        else:
            w, h = (300.0, 36.0) if kind == "text" else (170.0, 130.0)
            text, color = "", (self.color if kind == "sticky" else "#202124")
        bg = "white" if kind == "text" else color
        fg = color if kind == "text" else INK
        tw = tk.Text(self.cv, wrap="word", font=(self.font, 14 if kind == "text" else 12), bd=0, relief="flat",
                     padx=8, pady=6, undo=True, bg=bg, fg=fg, insertbackground=INK, cursor="xterm",
                     highlightthickness=2, highlightbackground=ACCENT, highlightcolor=ACCENT, width=1, height=1)
        tw.insert("1.0", text)
        inset = 8 if kind in ("rect", "circle") else 0
        win = self.cv.create_window(x + inset, y + inset, anchor="nw", window=tw, width=w - 2 * inset,
                                    height=h - 2 * inset, tags="editor")
        self._edit = {"tw": tw, "win": win, "oid": oid, "kind": kind, "x": x, "y": y, "w": w,
                      "h": h, "old": text, "color": color}
        tw.bind("<Escape>", lambda e: self.commit_edit())
        tw.bind("<Control-Return>", lambda e: self.commit_edit())
        tw.bind("<FocusOut>", lambda e: self.commit_edit())
        tw.bind("<KeyRelease>", lambda e: self._grow())
        tw.focus_set()
        tw.mark_set("insert", "end-1c")
        self.app.notify("Type your text  -  click elsewhere or press Esc to finish (Enter = new line)")

    def _grow(self) -> None:
        e = self._edit
        if not e or e["kind"] != "text":
            return
        try:
            lines = e["tw"].count("1.0", "end-1c", "displaylines")[0]
        except (tk.TclError, TypeError):
            return
        e["h"] = max(36.0, lines * 24.0 + 14)
        self.cv.itemconfigure(e["win"], height=e["h"])

    def commit_edit(self) -> None:
        e, self._edit = self._edit, None
        if not e:
            return
        text = e["tw"].get("1.0", "end-1c").strip()
        e["tw"].destroy()
        self.cv.delete("editor")
        if e["oid"]:
            oid = e["oid"]
            self.cv.itemconfigure("o_" + oid, state="normal")
            if oid in self.objects:
                if text == "" and e["kind"] == "text":
                    self.selected = oid
                    self.delete_selected()
                elif text != e["old"]:
                    self.update_object(oid, {"content": text})
        elif text:
            fields = {"x": e["x"], "y": e["y"], "w": e["w"], "h": e["h"], "content": text, "color": e["color"]}
            self.add_object(e["kind"], fields)

    # ---- server pushes ---------------------------------------------------------------------------
    def handle_push(self, m: dict) -> None:
        ev = m.get("event")
        if ev in ("obj_added", "obj_updated"):
            o = m["object"]
            if self.drag and self.drag.get("id") == o["id"]:
                return  # don't fight the user's own drag
            self.objects[o["id"]] = o
            self.draw(o)
            self.app.notify(f"{m['by']} {'added' if ev == 'obj_added' else 'changed'} an object")
        elif ev == "obj_deleted":
            self.objects.pop(m["id"], None)
            self.erase(m["id"])
            self.app.notify(f"{m['by']} deleted an object")
        elif ev == "presence":
            self.set_users(m["users"])
        elif ev == "board_state":
            self.reload(m["objects"])

    def reload(self, objects: list[dict]) -> None:
        self.cv.delete("obj")
        self.objects = {o["id"]: o for o in objects}
        for o in objects:
            self.draw(o)

    # ---- mouse interaction ---------------------------------------------------------------------------
    def on_hover(self, e) -> None:
        if self._edit or self.drag:
            return
        t = self.tool.get()
        if t == "select":
            over = self.hit(self.cv.canvasx(e.x), self.cv.canvasy(e.y))
            self.cv.config(cursor="fleur" if over else "arrow")

    def on_press(self, e) -> None:
        self.cv.focus_set()  # also finishes any text edit in progress
        x, y, tool = self.cv.canvasx(e.x), self.cv.canvasy(e.y), self.tool.get()
        if tool == "select":
            oid = self.hit(x, y)
            self.selected = oid
            self.refresh_selection()
            if oid:
                o = self.objects[oid]
                self.drag = {"id": oid, "dx": x - o["x"], "dy": y - o["y"], "mode": "move"}
        elif tool in ("text", "sticky"):
            oid = self.hit(x, y)
            if oid and self.objects[oid]["kind"] in ("text", "sticky", "rect", "circle"):
                self.after_idle(lambda: self.begin_edit(oid=oid))  # click existing text -> edit in place
            else:
                self.after_idle(lambda: self.begin_edit(x, y, tool))
            if tool == "sticky":
                self.tool.set("select")
        else:  # rubber-band shapes
            self.drag = {"mode": "shape", "x0": x, "y0": y}

    def on_motion(self, e) -> None:
        if not self.drag:
            return
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        if self.drag["mode"] == "move":
            o = self.objects[self.drag["id"]]
            o["x"], o["y"] = x - self.drag["dx"], y - self.drag["dy"]
            self.draw(o)  # optimistic local move
            if time.time() - self.last_sent > 0.05:  # throttle network chatter
                self.last_sent = time.time()
                self.app.net.request("obj_update", None, id=o["id"], fields={"x": o["x"], "y": o["y"]})
        else:
            self.cv.delete("preview")
            k = self.tool.get()
            x0, y0 = self.drag["x0"], self.drag["y0"]
            if k == "line":
                self.cv.create_line(x0, y0, x, y, fill="#9aa0a6", dash=(4, 3), width=2, tags="preview")
            else:
                (self.cv.create_oval if k == "circle" else self.cv.create_rectangle)(
                    x0, y0, x, y, outline="#9aa0a6", dash=(4, 3), width=2, tags="preview")

    def on_release(self, e) -> None:
        d, self.drag = self.drag, None
        if not d:
            return
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        if d["mode"] == "move":
            o = self.objects[d["id"]]
            self.app.net.request("obj_update", self._ack, id=o["id"], fields={"x": o["x"], "y": o["y"]})
        else:
            self.cv.delete("preview")
            k = self.tool.get()
            x0, y0 = d["x0"], d["y0"]
            if k == "line":
                if abs(x - x0) + abs(y - y0) > 8:
                    self.add_object("line", {"x": x0, "y": y0, "w": x - x0, "h": y - y0, "color": "#37474f"})
            elif abs(x - x0) > 8 and abs(y - y0) > 8:
                self.add_object(k, {"x": min(x, x0), "y": min(y, y0), "w": abs(x - x0), "h": abs(y - y0), "color": self.color})
            self.tool.set("select")
            self._tool_changed()

    def on_double(self, e) -> None:
        oid = self.hit(self.cv.canvasx(e.x), self.cv.canvasy(e.y))
        if oid and self.tool.get() == "select" and self.objects[oid]["kind"] != "line":
            self.after_idle(lambda: self.begin_edit(oid=oid))

    # ---- operations -> server -----------------------------------------------------------------------------
    def _ack(self, r: dict) -> None:
        if not r["ok"]:
            self.app.notify("Rejected: " + r["error"])
            self.app.net.request("join_board", lambda j: j["ok"] and self.reload(j["objects"]), board_id=self.board["id"])

    def add_object(self, kind: str, fields: dict) -> None:
        def done(r):
            if r["ok"]:
                self.objects[r["object"]["id"]] = r["object"]
                self.draw(r["object"])
            else:
                self.app.notify("Rejected: " + r["error"])
        self.app.net.request("obj_add", done, kind=kind, fields=fields)

    def update_object(self, oid: str, fields: dict) -> None:
        def done(r):
            if r["ok"]:
                self.objects[oid] = r["object"]
                self.draw(r["object"])
            else:
                self.app.notify("Rejected: " + r["error"])
        self.app.net.request("obj_update", done, id=oid, fields=fields)

    def delete_selected(self) -> None:
        oid = self.selected
        if not oid or self._edit or self.app.current is not self:
            return

        def done(r):
            if r["ok"]:
                self.objects.pop(oid, None)
                self.erase(oid)
            else:
                self.app.notify("Rejected: " + r["error"])
        self.app.net.request("obj_delete", done, id=oid)

    # ---- AI / files ----------------------------------------------------------------------------------------------
    def analyze(self) -> None:
        self._ai_write("Asking the AI… (building prompt → LLM call → validating answer)")

        def done(r):
            if not r["ok"]:
                return self._ai_write("AI error: " + r["error"])
            a = r["analysis"]
            lines = [f"Provider: {a['provider']}", "", "SUMMARY", a["summary"], "", "KEY TOPICS",
                     ", ".join(a["key_topics"]) or "-", "", "CATEGORIES"]
            lines += [f"• {c['name']} ({len(c['object_ids'])})" for c in a["categories"]] or ["-"]
            lines += ["", "SUGGESTIONS"] + [f"• {s}" for s in a["suggestions"]]
            self._ai_write("\n".join(lines))
            self.highlight_groups(a["categories"])
        self.app.net.request("ai_analyze", done)

    def highlight_groups(self, categories: list[dict]) -> None:
        self.cv.delete("hl")
        palette = ["#e53935", "#43a047", "#1e88e5", "#fb8c00", "#8e24aa", "#00acc1"]
        for i, cat in enumerate(categories):
            for oid in cat["object_ids"]:
                if self.cv.find_withtag("o_" + oid):
                    x0, y0, x1, y1 = self.cv.bbox("o_" + oid)
                    self.cv.create_rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3, outline=palette[i % len(palette)], width=3, tags="hl")
        self.after(4000, lambda: self.cv.delete("hl"))

    def export(self) -> None:
        def done(r):
            if not r["ok"]:
                return self.app.notify(r["error"])
            path = filedialog.asksaveasfilename(defaultextension=".json", initialfile=f"{self.board['name']}.json", parent=self.app)
            if path:
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(r["data"], fh, indent=2)
                self.app.notify(f"Exported (server backup: {r['server_file']})")
        self.app.net.request("export_board", done)

    def import_(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Board JSON", "*.json")], parent=self.app)
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                objs = json.load(fh)["objects"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return messagebox.showerror("Import", f"Not a valid board file: {exc}")

        def done(r):
            if r["ok"]:
                self.reload(r["objects"])
                self.app.notify(f"Imported {r['imported']} objects")
            else:
                self.app.notify("Import rejected: " + r["error"])
        self.app.net.request("import_board", done, objects=objs)

    def leave(self) -> None:
        self.app.net.request("leave_board", lambda r: None)
        self.app.board_frame = None
        self.app.show(BoardsFrame(self.app))
