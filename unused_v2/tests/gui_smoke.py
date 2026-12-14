#!/usr/bin/env python3
"""Drives two real GUI windows against a real server (needs a display; use
xvfb-run on a headless box):

    xvfb-run -a -s "-screen 0 2100x860x24" python3 tests/gui_smoke.py [screenshot.png]
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from tkinter import messagebox

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import run_demo                                        # noqa: E402
from client import gui                                 # noqa: E402
from server.board_server import BoardServer            # noqa: E402

RESULTS = []


def check(label, ok):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")


class Ev:
    def __init__(self, x, y):
        self.x, self.y, self.x_root, self.y_root = x, y, 0, 0


def pump(apps, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        for a in apps:
            a.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def settle(apps, secs=0.4):
    pump(apps, lambda: False, secs)


def make_app(port, cert, user, geometry):
    opts = argparse.Namespace(host="127.0.0.1", port=port, cert=cert, user=user, password=run_demo.PASSWORD,
                              auto_login=False, auto_board=None, geometry=geometry)
    return gui.App(opts)


def items(app, oid):
    return app.board.canvas.find_withtag(f"o:{oid}")


def main():
    shot = sys.argv[1] if len(sys.argv) > 1 else None
    for name in ("showinfo", "showwarning", "showerror"):
        setattr(messagebox, name, lambda *a, **k: None)
    workdir = tempfile.mkdtemp(prefix="gui_smoke_")
    server = BoardServer("127.0.0.1", 0, workdir)
    port = server.start()
    run_demo.seed(server, port)
    alice = make_app(port, server.cert_path, "alice", "1020x700+0+20")
    bob = make_app(port, server.cert_path, "bob", "1020x700+1040+20")
    apps = [alice, bob]
    try:
        settle(apps)
        check("login screen shown first", alice.current is alice.login)
        alice.login.password.set("wrong-password-1")
        alice.login.submit("login")
        pump(apps, lambda: alice.login.error.cget("text"), 3)
        check("wrong password shows an error message", "wrong username or password" in alice.login.error.cget("text"))
        for app, name in ((alice, "alice"), (bob, "bob")):
            app.login.user.set(name)
            app.login.password.set(run_demo.PASSWORD)
            app.login.submit("login")
        check("both users reach the lobby", pump(apps, lambda: alice.current is alice.lobby and bob.current is bob.lobby))
        check("lobby lists the demo board", pump(apps, lambda: len(alice.lobby.tree.get_children()) == 1))
        for app in apps:
            app.lobby.tree.selection_set(app.lobby.tree.get_children()[0])
            app.lobby.join()
        check("both users are on the board", pump(apps, lambda: alice.current is alice.board and bob.current is bob.board
                                                  and len(alice.board.replica.objects) > 0))
        settle(apps)
        n = len(alice.board.replica.objects)
        check(f"seeded board is drawn ({n} objects)", n == 13 and len(alice.board.canvas.find_withtag("obj")) >= n)
        check("user list shows both users", pump(apps, lambda: alice.board.users.size() == 2 and bob.board.users.size() == 2))

        # --- alice creates a sticky note (dialog auto-answered) -------------------------------
        gui.EditDialog.ask = classmethod(lambda cls, parent, title, **kw: {"content": "Review pull requests", "color": "#ffc8dd"})
        before = set(alice.board.replica.objects)
        alice.board.tool.set("sticky")
        alice.board._press(Ev(720, 60))
        alice.board._release(Ev(720, 60))
        check("alice's new note appears for alice", pump(apps, lambda: set(alice.board.replica.objects) - before))
        oid = (set(alice.board.replica.objects) - before).pop()
        check("bob's window shows it without any action", pump(apps, lambda: oid in bob.board.replica.objects and items(bob, oid)))
        check("bob's activity log mentions alice", any("alice added" in bob.board.activity.get(i) for i in range(bob.board.activity.size())))

        # --- alice drags it, bob sees it move ----------------------------------------------------
        a = alice.board
        a.tool.set("select")
        a._press(Ev(750, 80))
        for step in range(1, 8):
            a._motion(Ev(750 - step * 5, 80 + step * 25))
            settle(apps, 0.07)
        a._release(Ev(750 - 7 * 5, 80 + 7 * 25))
        final = a.replica.objects[oid]
        check("note moved locally for alice", (final.x, final.y) != (720, 60))
        check("note moved in bob's window too", pump(apps, lambda: (bob.board.replica.objects[oid].x, bob.board.replica.objects[oid].y) == (final.x, final.y)))
        coords = bob.board.canvas.coords(items(bob, oid)[1])      # [0] is the shadow
        check("bob's canvas item is at the new position", int(coords[0]) == final.x and int(coords[1]) == final.y)

        # --- bob edits it -----------------------------------------------------------------------------
        gui.EditDialog.ask = classmethod(lambda cls, parent, title, **kw: {"content": "Review PRs (bob took it)", "color": "#caffbf", "w": 200, "h": 140})
        bob.board.select(oid)
        bob.board.edit_selected()
        check("bob's edit reaches alice", pump(apps, lambda: alice.board.replica.objects[oid].content == "Review PRs (bob took it)"
                                               and alice.board.replica.objects[oid].w == 200))

        # --- shapes via drag-to-draw ----------------------------------------------------------------------
        a.tool.set("rectangle")
        before = set(a.replica.objects)
        a._press(Ev(800, 450)); a._motion(Ev(900, 520)); a._release(Ev(960, 560))
        check("drag-to-draw rectangle is created and synced", pump(apps, lambda: len(set(bob.board.replica.objects) - before) == 1))
        a.tool.set("line")
        a._press(Ev(700, 600)); a._release(Ev(900, 650))
        ok_line = pump(apps, lambda: any(o.TYPE == "line" and o.x == 700 for o in bob.board.replica.objects.values()))
        check("line tool works", ok_line)
        if not ok_line:
            print("   lines seen by bob:", [(o.x, o.y, o.w, o.h) for o in bob.board.replica.objects.values() if o.TYPE == "line"])

        # --- delete -----------------------------------------------------------------------------------------
        a.select(oid)
        a.delete_selected()
        check("delete removes it from both windows", pump(apps, lambda: oid not in a.replica.objects and oid not in bob.board.replica.objects
                                                          and not items(bob, oid)))

        # --- permissions in the GUI ----------------------------------------------------------------------------
        alice.send({"type": "set_permission", "username": "bob", "role": "viewer"})
        check("bob becomes view-only (tools disabled)", pump(apps, lambda: bob.board.role == "viewer"
                                                             and "disabled" in str(bob.board.tool_buttons["sticky"].cget("state"))))
        n_before = len(alice.board.replica.objects)
        bob.board.tool.set("select")
        some = next(iter(bob.board.replica.objects.values()))
        bob.board._press(Ev(some.x + 5, some.y + 5))
        bob.board._motion(Ev(some.x + 80, some.y + 80)); bob.board._release(Ev(some.x + 80, some.y + 80))
        settle(apps)
        check("a viewer cannot move objects", alice.board.replica.objects[some.id].x == some.x)
        alice.send({"type": "set_permission", "username": "bob", "role": "editor"})
        check("bob is an editor again", pump(apps, lambda: bob.board.role == "editor"))

        # --- AI ---------------------------------------------------------------------------------------------------
        bob.board.analyze()
        check("AI panel fills with a summary", pump(apps, lambda: "Summary" in bob.board.ai_text.get("1.0", "end"), 8))
        settle(apps, 1.4)
        if shot:
            subprocess.run(["import", "-window", "root", shot], check=False)
            print("screenshot:", shot)

        # --- lobby / logout --------------------------------------------------------------------------------------------
        bob.leave_board()
        check("leaving a board returns to the lobby", pump(apps, lambda: bob.current is bob.lobby))
        alice.logout()
        check("logout returns to the login screen", alice.current is alice.login)
    finally:
        for app in apps:
            try:
                app.on_close()
            except Exception:                      # noqa: BLE001
                pass
        server.stop()
        shutil.rmtree(workdir, ignore_errors=True)
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} GUI checks passed")
    sys.exit(0 if all(RESULTS) else 1)


if __name__ == "__main__":
    main()
