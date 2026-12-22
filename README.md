# Shared Board

Real-time collaborative whiteboard. Python 3.10+ (Tkinter for the GUI). No npm - this is NOT a Node project. The one-time TLS cert uses the openssl tool, or `pip install cryptography` if openssl is missing (typical on Windows).

## Run it
    python3 demo.py          # headless end-to-end self-test (73 checks, prints a walkthrough)

Manual mode (separate terminals / machines):
    python3 server_main.py
    python3 client_main.py            # register an account, then pick or create a board

The AI assistant runs offline: a built-in provider reads the same prompt and answers in the same JSON format a real language model would.

## New here? How the code is organised
The **server** holds the real copy of every board. A **client** asks it for changes; the server checks them, saves them and tells everyone else on that board.

Read in this order:

1. `common/protocol.py` - what a message looks like on the network.
2. `common/models.py` - the objects on a board and how their values are checked.
3. `server/server.py` - one thread per client; one `_handle_...` method per request.
4. `server/board.py` (rules and permissions), `server/database.py` (SQLite), `server/ai.py` (assistant).
5. `client/net.py` - sends requests and receives replies.
6. `client/gui.py` - the window and how screens are switched.
7. `client/ui/board/screen.py` - the board screen; its top comment lists the other files in that folder.
8. `server/folders.py` and `server/social.py` - folders, friends and invitations (rules only; the saving is in `database.py`). On the client: `client/ui/boards.py` (folders), `client/ui/friends.py`, `client/ui/people_list.py` and `client/ui/board/sharing.py` (the invite dialog).

Supporting files: `security.py` (passwords and secrets), `config.py` (paths and ports), `setup_env.py` (first-time setup), `client/ui/` (`login.py`, `boards.py`, `board_grid.py`, `folder_sidebar.py`, `folder_dialogs.py`, `friends.py`, `people_list.py`, `widgets.py`, `popups.py`, `theme.py`, `graphics.py`, `motion.py`).

**One example, start to finish** (you drag a note): `board/mouse.py` moves it on screen, `board/actions.py` sends `obj_update`, `server/server.py` receives it, `server/board.py` checks and saves it, and the server pushes `obj_updated` to teammates, whose `board/screen.py` `handle_push` redraws it.

## Requirement map
| Requirement | Where |
|---|---|
| OOP (>=4 classes, abstraction/inheritance/polymorphism/encapsulation) | `common/models.py` (BoardObject ABC -> TextObject, StickyNote, ShapeObject), `server/board.py` (User, Board, BoardManager), `server/server.py` (ClientConnection, BoardServer), `server/ai.py` (LLMProvider ABC, AIManager), `server/database.py` (DatabaseManager) |
| TCP sockets, concurrent clients, custom protocol, no web frameworks | `common/protocol.py` (length-prefixed JSON), thread-per-client in `server/server.py` |
| AI integration (prompt -> LLM call -> parse/validate) | `server/ai.py` |
| Threads + shared-state locking | per-board `RLock`, per-connection send lock, DB lock |
| Database CRUD + file system | `server/database.py` (SQLite), export/import JSON files |
| Encryption | TLS 1.2+/1.3 via `ssl`, client pins the server certificate |
| Salt + pepper, SQLi, secrets | `security.py` (scrypt over HMAC(pepper, pw), per-user salt), parameterised SQL only, pepper in `secrets.env`/env |
| GUI | `client/gui.py` (window) + `client/ui/` (sign in, board list, board screen, assistant panel) |

UI logic tests (shape maths, undo history, pan and zoom): `python -m unittest discover tests`

## GUI cheat sheet
The board is an endless canvas. Double-click empty space for a sticky note. Drag to move, drag the round handles to resize, drag on empty space to select several. Only the board owner can delete other people's objects.

| Action | Keys / mouse |
|---|---|
| Select, Pan, Text, Sticky note | V, H, T, N |
| Pen (freehand drawing), Eraser, Fill | P, E, F (pick a colour on the plate, then with Fill click inside a drawing to paint it; the pen has three sizes in a panel above the toolbar; the eraser deletes whole drawings it touches) |
| Rectangle, Ellipse, Line | R, O, L (drag, or click for a default size) |
| Pan | hold Space and drag, middle or right drag, mouse wheel (Shift = sideways) |
| Zoom / show everything / actual size | Ctrl+wheel or Ctrl+= / Ctrl+-, Ctrl+0, Ctrl+1 |
| Undo / redo | Ctrl+Z, Ctrl+Y |
| Paste a screenshot or copied picture | Ctrl+V (Windows; moves, resizes and deletes like any other object) |
| Duplicate, select all, delete | Ctrl+D, Ctrl+A, Delete |
| Nudge selection | arrows (Shift = 10x) |
| Edit text / finish editing | Enter or double-click / Esc |

Set `BOARD_REDUCE_MOTION=1` to turn animations off (the Windows "animation effects" setting is respected too).

Pictures: copy a picture (or take a screenshot with Win+Shift+S) and press Ctrl+V on a board. Big pictures are shrunk to fit 150 KB; a board holds up to 40. The picture file is stored on the server and only its id is part of the board, so boards stay light; other people download a picture the first time they see it. Pictures are not included in board exports.

Folders: the left side of **Your boards** lists All boards, Unfiled and your own folders (+ to add one, right-click a folder to rename or delete it). Drag a board card onto a folder, or right-click it and choose **Move to**. Folders are private to you; deleting one never deletes its boards.

Friends: the **Friends** button opens a panel where you add people by username. They must accept the request. Friends show first, online ones before offline ones, in the invite list.

Inviting: the board owner's **Invite** button lists everyone, friends first and online before offline within each group, with **Invite** and **Add friend** buttons. An invited person gets a pop-up with **Join** (or sees the invitation on their boards screen) and joins without typing the code.

Private boards: every board gets an 8-character invite code when it is created. The owner sees it under **Invite** (Copy code / New code). Anyone else must enter it the first time they join; after that they are a member and rejoin without it. "New code" stops the old one from working, but people who already joined keep access. 5 wrong codes lock that user out of that board for 30 seconds.
