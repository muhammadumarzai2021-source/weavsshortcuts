# -*- coding: UTF-8 -*-
"""Weaves message shortcuts for NVDA (v3.0.0).

Alt+R          Reply to the message under the cursor.
               Says "Replying to <name>" or "Replying to your own message".
Alt+D          Reactions: a search box on top and a list below. Enter reacts,
               Escape closes.
Alt+E          Edit your own message (Edit lives in the "More actions" menu and
               only exists for a few minutes after sending).
               Says "Editing your message".

While it works, NVDA is kept quiet: the buttons it presses on your behalf
("More actions", "More reactions", ...) are not announced. It speaks only to
tell you what happened (replying / editing) or when something is not possible.
It never copies anything to the clipboard.

Why the mouse is used: Weaves only creates a message's Reply / React / More
buttons while the mouse is over that message (CSS hover), so they do not exist
in the page's accessibility tree until then. The add-on moves the mouse over
the ONE message you are on, looks at the elements around it, presses the
button, and puts the mouse back. The browse-mode cursor is put back where it
was, because the page rebuilds the message when the hover buttons go away.
"""

import ctypes
import re
import time

import wx
import api
import ui
import gui
import controlTypes
import textInfos
import winUser
import globalPluginHandler
import scriptHandler
from logHandler import log
from gui import guiHelper

try:
	from . import emojiData
	CATALOG = emojiData.CATALOG
	PANEL = emojiData.PANEL
except Exception:   # without the list only the quick reactions are offered
	CATALOG = ()
	PANEL = {}

# ---------------------------------------------------------------------------
# SETTINGS - edit to match your app
# ---------------------------------------------------------------------------

VERSION = "3.4.0"
BUILD = "build 29"   # shows in reports, so an old report can be told from a new one
PAGE_TITLE_MATCH = ("weaves", "compliance crm")
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "iexplore"}

# True: NVDA also says the name of the emoji after a reaction was added.
ANNOUNCE_SUCCESS = False

NOT_OWN = "The edit button will only work on your own messages, and only for a few minutes after sending."
EXPIRED = "Edit is no longer available for this message. It only works for a few minutes after sending."

# Matched against a button's accessible name (or, if it has none, its id/class).
PATTERNS = {
	"reply": re.compile(r"reply|respond", re.I),
	"react": re.compile(r"react|emoji|smile", re.I),
	"edit": re.compile(r"\bedit\b|pencil", re.I),
	# "more actions" opener; must not match "More reactions"
	"more": re.compile(r"more(?!.*(react|emoji))|\boptions?\b|\bactions?\b|\bmenu\b|ellipsis|kebab|…|\.\.\.", re.I),
}
# If several buttons match, a match of this pattern wins.
MORE_REACT = re.compile(r"more.?reactions?|add.?reaction", re.I)
PREFER = {
	"reply": re.compile(r"^reply|reply to", re.I),
	"react": re.compile(r"more.?react|add.?reaction|react to|^react|emoji|smile", re.I),
	"edit": re.compile(r"edit message|^edit", re.I),
	"more": re.compile(r"more.?(actions|options)", re.I),
}
# Items of the "more actions" menu. Symbols around the words are allowed.
EDIT_ITEM = re.compile(r"^[\W_]*edit(\s+message)?[\W_]*$", re.I)
COPY_ITEM = re.compile(r"^[\W_]*copy(\s+text)?[\W_]*$", re.I)
# Things that are never the button we want (reaction counters, read receipts).
COUNT_CHIP = re.compile(r"^[^\w\s]+\s+\d+(\s|$)")
SKIP = re.compile(r"see who|who reacted|seen by", re.I)
# Own messages have this class in their bubble; any other bubble is someone
# else's.
OWN_CLASS = re.compile(r"chat-bubble-own", re.I)
BUBBLE_CLASS = re.compile(r"chat-bubble|rounded-2xl.*inline-block", re.I)
AVATAR_CLASS = re.compile(r"rounded-full", re.I)

# Reactions shown by Alt+D. Each one is matched in Weaves by its emoji
# character, its Unicode name, its code, or its name in any wording, so it does
# not matter how Weaves labels it.
#   (label, pattern, best-match pattern or None, search word for the panel)
QUICK_REACTIONS = (
	("Thumbs up", re.compile("^thumbs up$|\U0001F44D|1f44d", re.I), None, ("thumbs up", "like")),
	("Red heart", re.compile("^red heart$|❤|2764", re.I), None, ("red heart", "heart")),
	("Hundred points", re.compile("^hundred points$|\U0001F4AF|1f4af", re.I), None, ("hundred points", "hundred", "100")),
	("Face with tears of joy", re.compile("^face with tears of joy$|\U0001F602|1f602", re.I), None, ("tears of joy", "joy", "laughing")),
	("Crying face", re.compile("^crying face$|\U0001F622|1f622", re.I), None, ("crying face", "crying", "cry")),
	("Face with open mouth", re.compile("^face with open mouth$|\U0001F62E|1f62e", re.I), None, ("face with open mouth", "open mouth")),
	("Folded hands", re.compile("^folded hands$|\U0001F64F|1f64f", re.I), None, ("folded hands", "pray")),
	("Clapping hands", re.compile("^clapping hands$|\U0001F44F|1f44f", re.I), None, ("clapping hands", "clap", "applause")),
	("Party popper", re.compile("^party popper$|\U0001F389|1f389", re.I), None, ("party popper", "party", "tada")),
	("Cross mark", re.compile("^cross mark button$|❎|274e", re.I), None, ("cross mark button", "cross mark")),
)

QUICK_CHARS = {
	"Thumbs up": "\U0001F44D", "Red heart": "\u2764", "Hundred points": "\U0001F4AF", "Face with tears of joy": "\U0001F602",
	"Crying face": "\U0001F622", "Face with open mouth": "\U0001F62E", "Folded hands": "\U0001F64F", "Clapping hands": "\U0001F44F",
	"Party popper": "\U0001F389", "Cross mark": "\u274e",
}

MINE_CLASS = re.compile(r"bg-blue-500/20|border-blue-500/50", re.I)   # the reaction chips that are yours are blue

# The scrolling message list is recognised by this class; its children are
# the messages.
LIST_CLASS = re.compile(r"overflow-y-auto|overflow-auto", re.I)
# The emoji panel's search box.
SEARCH_NAME = re.compile(r"search|find|filter|emoji", re.I)
NOT_SEARCH = re.compile(r"message|reply|compose|comment|type a|write a", re.I)
EMOJI_CHAR = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐❤]")

WINDOW = 18                # neighbours examined on each side of the message
ROW_CAP = 1500              # elements examined inside the message itself
SIBLING_CAP = 120           # elements examined inside each neighbour
TOP_CAP = 4000             # elements examined at the end of the page (popups)
MAX_LEVELS_UP = 8
JUMP_RANGE = 1500          # the browse cursor is only put back if it moved less than this
HOVER_DELAY_MS = 250       # wait for hover-only buttons to appear
MENU_DELAY_MS = 150        # wait for a menu / emoji panel to appear
RESTORE_DELAY_MS = 250     # put the mouse back this long after pressing
ANNOUNCE_DELAY_MS = 200    # say "Replying to ..." this long after pressing
SEARCH_TYPE_DELAY_MS = 80
SEARCH_RESULT_DELAY_MS = 60   # then the results are looked at every POLL_MS until they show
POLL_MS = 60
MAX_POLLS = 10
SEARCH_RESULT_SECONDS = 5.0   # after typing a word, the result gets this long to show
PANEL_MAX_SECONDS = 5.0     # the emoji panel gets this long to show its search box, per try
PANEL_POLLS = 22           # the emoji panel itself may take a while to appear
PANEL_POLL_MS = 100
MUTE_MAX_SECONDS = 24.0    # the add-on never keeps NVDA quiet longer than this
SLICE_SECONDS = 0.07      # longest NVDA is ever blocked in one go
SEARCH_TIMEOUT = 4.0
POPUP_TIMEOUT = 8.0


def _roles(*names):
	out = set()
	for n in names:
		r = getattr(controlTypes.Role, n, None)
		if r is not None:
			out.add(r)
	return out


_DOC = getattr(controlTypes.Role, "DOCUMENT", None)
_UNKNOWN = getattr(controlTypes.Role, "UNKNOWN", None)
CLICK_ROLES = _roles("BUTTON", "TOGGLEBUTTON", "MENUITEM", "LINK")
EMOJI_ROLES = CLICK_ROLES | _roles("LISTITEM", "GRAPHIC", "CHECKBOX", "RADIOBUTTON")
LEAF_ROLES = _roles("STATICTEXT", "GRAPHIC", "EDITABLETEXT", "SEPARATOR")
MUTE_ROLES = CLICK_ROLES | _roles("MENUBUTTON", "POPUPMENUBUTTON", "LISTITEM", "MENU", "POPUPMENU")
FIELD_ROLES = _roles("EDITABLETEXT", "COMBOBOX")
PANEL_ROLES = EMOJI_ROLES | FIELD_ROLES   # the emoji panel's buttons and its search box
STOP_ROLES = _roles("LANDMARK", "REGION")   # the search for the panel's search box never leaves the panel
NARROW_HINT = (" If the browser window is narrow or the page is zoomed in, Weaves hides its message buttons: "
	"make the window wider, or press Control and zero to reset the zoom. If that is not it, turn on the Chrome setting in NVDA settings, category Weaves shortcuts, then close Chrome completely and open it again.")
SCROLL_SETTLE_MS = 350     # after scrolling an old message into view, wait for the page
RETRIES = 3                # how often the buttons are looked for again (mouse leaves, comes back)
RETRY_GAP_MS = 350
SLOW_GAPS_MS = (350, 900, 1800, 3000, 4500)   # without a mouse older messages need the page more time: waits grow
VIEW_TOP = 30              # the top of the list may be covered by a date header
WATCH_SECONDS = 300        # how long after Reply / Edit leaving the message box puts the cursor back
WATCH_MS = 250
IDLE_SWEEP_MS = 2500        # background cleanup: look every this often...
IDLE_SWEEPS = 12           # ...this many times after a shortcut
SWEEP_DELAY_MS = 1000      # check this long after an action that nothing was left open
ATTR_KEYS = ("id", "class", "data-testid", "data-action", "title", "data-unified", "data-emoji", "aria-label", "alt")
EMOJI_ATTRS = ("data-unified", "data-emoji", "aria-label", "alt", "title", "id")


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------

def _onWeavesPage():
	try:
		focus = api.getFocusObject()
		if focus.appModule.appName.lower() not in BROWSERS:
			return False
		title = (api.getForegroundObject().name or "").lower()
		return any(t in title for t in PAGE_TITLE_MATCH)
	except Exception:
		log.debugWarning("weavesShortcuts: page check failed", exc_info=True)
		return False


def _maskAlt():
	"""Stop a lone Alt press+release from activating the browser menu: send an
	unassigned virtual key (0xE8) while Alt is held."""
	try:
		u = ctypes.windll.user32
		u.keybd_event(0xE8, 0, 0, 0)
		u.keybd_event(0xE8, 0, 2, 0)
	except Exception:
		log.debugWarning("weavesShortcuts: maskAlt failed", exc_info=True)


def _pressEscape():
	"""Close a menu or panel we opened."""
	try:
		from keyboardHandler import KeyboardInputGesture
		KeyboardInputGesture.fromName("escape").send()
	except Exception:
		log.debugWarning("weavesShortcuts: escape failed", exc_info=True)


def _typeText(text):
	"""Type into the focused field. Only letters, digits and spaces are sent."""
	try:
		from keyboardHandler import KeyboardInputGesture
		for ch in text:
			if ch == " ":
				name = "space"
			elif ch.isascii() and ch.isalnum():
				name = ch
			else:
				continue
			KeyboardInputGesture.fromName(name).send()
	except Exception:
		log.debugWarning("weavesShortcuts: typing failed", exc_info=True)


def _sendKey(name):
	try:
		from keyboardHandler import KeyboardInputGesture
		KeyboardInputGesture.fromName(name).send()
	except Exception:
		log.debugWarning("weavesShortcuts: sending a key failed", exc_info=True)


def _noMouseOrAny():
	return True


def _selectAll():
	try:
		from keyboardHandler import KeyboardInputGesture
		KeyboardInputGesture.fromName("control+a").send()
	except Exception:
		log.debugWarning("weavesShortcuts: select all failed", exc_info=True)


def _getAnchor():
	"""The object the user is on: browse-mode cursor, else the focused element."""
	focus = api.getFocusObject()
	try:
		ti = focus.treeInterceptor
		if ti is not None and getattr(ti, "isReady", True) and not getattr(ti, "passThrough", False):
			info = ti.makeTextInfo(textInfos.POSITION_CARET)
			obj = info.NVDAObjectAtStart
			if obj is not None:
				return obj
	except Exception:
		log.debugWarning("weavesShortcuts: browse cursor lookup failed", exc_info=True)
	return focus


def _saveCaret():
	"""Remember where the browse-mode cursor is, to put it back afterwards."""
	try:
		ti = api.getFocusObject().treeInterceptor
		if ti is None or getattr(ti, "passThrough", False):
			return None
		return ti, ti.makeTextInfo(textInfos.POSITION_CARET).bookmark
	except Exception:
		log.debugWarning("weavesShortcuts: saving the cursor failed", exc_info=True)
		return None


def _offsetOf(bookmark):
	try:
		value = bookmark.data[0]
		return value if isinstance(value, int) else None
	except Exception:
		return None


def _lightName(obj):
	try:
		return " ".join(p for p in (obj.name, obj.description) if p)
	except Exception:
		return ""


def _nameText(obj):
	text = _lightName(obj)
	if text:
		return text
	try:
		attrs = obj.IA2Attributes
		return " ".join(str(attrs.get(k)) for k in ATTR_KEYS if attrs.get(k))
	except Exception:
		return ""


def _emojiText(obj):
	"""Name of an emoji button; if it has none, its data-unified / aria-label."""
	text = _lightName(obj)
	try:
		attrs = obj.IA2Attributes
		extra = " ".join(str(attrs.get(k)) for k in EMOJI_ATTRS if attrs.get(k))
	except Exception:
		extra = ""
	return (text + " " + extra).strip() if extra and extra not in text else text


def _fieldText(obj):
	"""Everything that names an input field: its name, label, placeholder."""
	text = _lightName(obj)
	try:
		attrs = obj.IA2Attributes
		text += " " + " ".join(str(attrs.get(k)) for k in ("aria-label", "placeholder", "title", "id") if attrs.get(k))
	except Exception:
		pass
	return text


def _classOf(obj):
	try:
		return obj.IA2Attributes.get("class") or ""
	except Exception:
		return ""


def _locationOf(obj):
	for _ in range(4):
		if obj is None:
			return None
		try:
			loc = obj.location
			if loc and loc[2] > 0 and loc[3] > 0:
				return loc
		except Exception:
			pass
		obj = obj.parent
	return None


def _virtualScreen():
	try:
		u = ctypes.windll.user32
		return u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)
	except Exception:
		return -100000, -100000, 200000, 200000


def _onScreen(loc):
	vx, vy, vw, vh = _virtualScreen()
	x, y = loc[0] + loc[2] // 2, loc[1] + loc[3] // 2
	return vx <= x < vx + vw and vy <= y < vy + vh


def _jiggle():
	"""Tiny relative mouse moves so the page notices the pointer."""
	u = ctypes.windll.user32
	u.mouse_event(0x0001, 1, 0, 0, 0)
	u.mouse_event(0x0001, -1, 0, 0, 0)


def _listRect(anchor):
	"""Where the scrolling message list is on the screen (what is outside it is
	hidden by the page, even if it is on the screen)."""
	obj = anchor
	for _ in range(MAX_LEVELS_UP):
		obj = _step(obj, "parent")
		if obj is None:
			return None
		try:
			if obj.role == _DOC:
				return None
		except Exception:
			return None
		if LIST_CLASS.search(_classOf(obj)):
			try:
				loc = obj.location
				if loc and loc[2] > 0 and loc[3] > 0:
					return loc
			except Exception:
				pass
			return None
	return None


def _hoverPoint(loc, vp):
	"""A point on the message that the user can really see (inside the list)."""
	x0, y0, x1, y1 = loc[0], loc[1], loc[0] + loc[2], loc[1] + loc[3]
	if vp:
		ix0, iy0 = max(x0, vp[0]), max(y0, vp[1] + VIEW_TOP)
		ix1, iy1 = min(x1, vp[0] + vp[2]), min(y1, vp[1] + vp[3] - 6)
		if ix1 <= ix0 or iy1 <= iy0:
			return None
		x0, y0, x1, y1 = ix0, iy0, ix1, iy1
	return (x0 + x1) // 2, (y0 + y1) // 2


def _ensureFocus(anchor):
	"""After earlier work the page can be left without keyboard focus (NVDA then sees an
	unknown object). Weaves closes its emoji panel when the page has no focus: give the
	page its focus back before opening it."""
	try:
		f = api.getFocusObject()
		if f is not None and (_UNKNOWN is None or f.role != _UNKNOWN):
			return False
		doc = _documentOf(anchor)
		if doc is not None:
			doc.setFocus()
			return True
	except Exception:
		log.debugWarning("weavesShortcuts: giving the page its focus failed", exc_info=True)
	return False


def _openerFacts(node):
	"""What the More reactions button and its neighbours look like (for the report)."""
	bits = []
	try:
		bits.append("states=%s" % sorted(str(x) for x in node.states))
	except Exception:
		pass
	try:
		a = node.IA2Attributes
		bits.append("attrs=%s" % {k: a[k] for k in a if k in ("haspopup", "expanded", "controls", "live", "class")})
	except Exception:
		pass
	try:
		par = node.parent
		kids = []
		for c in (par.children if par is not None else [])[:14]:
			kids.append("%s %r %s" % (c.role, (c.name or "")[:16], c.location))
		bits.append("siblings: " + "; ".join(kids))
	except Exception:
		pass
	return " | ".join(bits)[:900]


ROOM_ABOVE = 58   # Weaves' hover buttons sit this far above the message; if the list's top edge is closer, they are cut off


def _roomShort(anchor):
	"""True when the message is so near the top edge of the message list that its
	hover buttons (above it) are cut off there, and cannot be used."""
	try:
		lst = _listRect(anchor)
		loc = _locationOf(anchor)
		return bool(lst and loc and loc[1] - lst[1] < ROOM_ABOVE)
	except Exception:
		return False


def _scrollRoom(anchor, hops):
	"""Scroll an earlier row to the top of the list, so that the message ends up lower."""
	row = _rowOf(anchor)
	target = None
	for _ in range(hops * 2):
		row = _step(row, "previous")
		if row is None:
			break
		target = row
	if target is None:
		return False
	try:
		target.scrollIntoView()
		return True
	except Exception:
		return False


def _pointOf(anchor):
	loc = _locationOf(anchor)
	if not loc or not _onScreen(loc):
		return None
	return _hoverPoint(loc, _listRect(anchor))


def _docRect(anchor):
	doc = _documentOf(anchor)
	try:
		loc = doc.location if doc is not None else None
		return loc if loc and loc[2] > 0 and loc[3] > 0 else None
	except Exception:
		return None


def _parkPoint(rect):
	"""A resting place for the mouse that is over nothing in the page: just above it
	(the browser's own toolbar). The page then sees the mouse leave."""
	if not rect:
		return None
	vx, vy = _virtualScreen()[:2]
	return rect[0] + rect[2] // 2, max(vy + 1, rect[1] - 8)


# ---- hovering when no mouse is attached --------------------------------------
# Without a mouse Windows may not tell the browser that "the pointer" moved, so
# the hover buttons never appear. A synthetic pen needs no hardware: hovering it
# over the message makes the browser see an ordinary pointer hover.

_pen = {"device": None, "failed": False, "inside": False}


def _noMouse():
	try:
		return ctypes.windll.user32.GetSystemMetrics(19) == 0  # SM_MOUSEPRESENT
	except Exception:
		return False


def _penSetup():
	from ctypes import wintypes as w

	class POINT(ctypes.Structure):
		_fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]

	class POINTER_INFO(ctypes.Structure):
		_fields_ = [("pointerType", w.DWORD), ("pointerId", ctypes.c_uint32), ("frameId", ctypes.c_uint32),
			("pointerFlags", w.DWORD), ("sourceDevice", w.HANDLE), ("hwndTarget", w.HWND),
			("ptPixelLocation", POINT), ("ptHimetricLocation", POINT), ("ptPixelLocationRaw", POINT),
			("ptHimetricLocationRaw", POINT), ("dwTime", w.DWORD), ("historyCount", ctypes.c_uint32),
			("InputData", ctypes.c_int32), ("dwKeyStates", w.DWORD), ("PerformanceCount", ctypes.c_uint64),
			("ButtonChangeType", w.DWORD)]

	class POINTER_PEN_INFO(ctypes.Structure):
		_fields_ = [("pointerInfo", POINTER_INFO), ("penFlags", w.DWORD), ("penMask", w.DWORD),
			("pressure", ctypes.c_uint32), ("rotation", ctypes.c_uint32), ("tiltX", ctypes.c_int32),
			("tiltY", ctypes.c_int32)]

	class POINTER_TOUCH_INFO(ctypes.Structure):
		_fields_ = [("pointerInfo", POINTER_INFO), ("touchFlags", w.DWORD), ("touchMask", w.DWORD),
			("rcContact", w.RECT), ("rcContactRaw", w.RECT), ("orientation", ctypes.c_uint32),
			("pressure", ctypes.c_uint32)]

	class UNION(ctypes.Union):
		_fields_ = [("touchInfo", POINTER_TOUCH_INFO), ("penInfo", POINTER_PEN_INFO)]

	class POINTER_TYPE_INFO(ctypes.Structure):
		_fields_ = [("type", w.DWORD), ("u", UNION)]

	u = ctypes.windll.user32
	u.CreateSyntheticPointerDevice.restype = w.HANDLE
	u.CreateSyntheticPointerDevice.argtypes = [w.DWORD, ctypes.c_ulong, w.DWORD]
	u.InjectSyntheticPointerInput.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_uint32]
	device = u.CreateSyntheticPointerDevice(3, 1, 3)  # PT_PEN, one contact, no visual feedback
	if not device:
		raise OSError("no synthetic pen")
	_pen["device"] = device
	_pen["type"] = POINTER_TYPE_INFO


def _penMove(point, leave=False, approach=0):
	"""Hover the synthetic pen at point, the way a hand would: a few moves over
	about a fifth of a second. leave=True moves out and lifts the pen out of range."""
	if _pen["failed"] or not _noMouse():
		return
	UPDATE, INRANGE, NEW = 0x00020000, 0x00000002, 0x00000001
	_pen["gen"] = _pen.get("gen", 0) + 1   # frames still waiting for an earlier move are dropped
	gen = _pen["gen"]

	def frame(x, y, flags):
		info = _pen["type"]()
		info.type = 3  # PT_PEN
		pi = info.u.penInfo.pointerInfo
		pi.pointerType = 3
		pi.pointerId = 1
		pi.pointerFlags = flags
		pi.ptPixelLocation.x = int(x)
		pi.ptPixelLocation.y = int(y)
		if not ctypes.windll.user32.InjectSyntheticPointerInput(_pen["device"], ctypes.byref(info), 1):
			raise OSError("inject failed %s" % ctypes.GetLastError())

	def guarded(x, y, flags, final=False):
		if _pen.get("gen") != gen or _pen["failed"]:
			return
		try:
			frame(x, y, flags)
			if final:
				_pen["inside"] = False
		except Exception:
			_pen["failed"] = True
			log.debugWarning("weavesShortcuts: pen hover not available", exc_info=True)

	try:
		if _pen["device"] is None:
			_penSetup()
		x, y = point
		if leave:
			if not _pen["inside"]:
				return
			guarded(x, y, UPDATE | INRANGE)   # the page sees the pointer arrive outside the message
			guarded(x, y, UPDATE, True)       # then the pen is lifted away
			return
		steps = []
		# approach 0: from the left, 1: from above, 2: from the right
		dx, dy = ((-1, 0), (0, -1), (1, 0))[approach % 3]
		if not _pen["inside"] or approach:
			steps += [(0, x + 60 * dx, y + 40 * dy, NEW | UPDATE | INRANGE), (35, x + 30 * dx, y + 20 * dy, UPDATE | INRANGE)]
		steps += [(70, x + 8 * dx, y + 8 * dy, UPDATE | INRANGE), (105, x, y, UPDATE | INRANGE),
			(150, x + 1, y, UPDATE | INRANGE), (220, x, y, UPDATE | INRANGE),
			(500, x + 2, y + 1, UPDATE | INRANGE), (900, x, y, UPDATE | INRANGE)]   # the last ones: after the page has settled
		_pen["inside"] = True
		for delay, px, py, flags in steps:
			if delay == 0:
				guarded(px, py, flags)
			else:
				wx.CallLater(delay, guarded, px, py, flags)
	except Exception:
		_pen["failed"] = True
		log.debugWarning("weavesShortcuts: pen hover not available", exc_info=True)


def _neutralPoint(rect):
	"""A place inside the page, near its top (the header bar), with no message under it."""
	if not rect:
		return None
	return rect[0] + rect[2] // 2, rect[1] + 30


def _penNeutral(rect):
	"""Chrome keeps a pen's hover on the last thing it hovered, even after the pen is
	lifted, and shows that message's buttons again when its window comes back. So the
	pen is first hovered over the empty header of the page, then lifted there: the
	message is then no longer the hovered thing."""
	if _pen["failed"] or not _noMouse() or not rect:
		return
	x, y = _neutralPoint(rect)
	UPDATE, INRANGE, NEW = 0x00020000, 0x00000002, 0x00000001
	try:
		if _pen["device"] is None:
			_penSetup()
		_pen["gen"] = _pen.get("gen", 0) + 1
		gen = _pen["gen"]

		def frame(px, py, flags, last=False):
			if _pen.get("gen") != gen or _pen["failed"]:
				return
			try:
				info = _pen["type"]()
				info.type = 3
				pi = info.u.penInfo.pointerInfo
				pi.pointerType = 3
				pi.pointerId = 1
				pi.pointerFlags = flags
				pi.ptPixelLocation.x = int(px)
				pi.ptPixelLocation.y = int(py)
				if not ctypes.windll.user32.InjectSyntheticPointerInput(_pen["device"], ctypes.byref(info), 1):
					raise OSError("inject failed %s" % ctypes.GetLastError())
				_pen["inside"] = not last
			except Exception:
				_pen["failed"] = True
				log.debugWarning("weavesShortcuts: pen hover not available", exc_info=True)

		frame(x, y, (0 if _pen["inside"] else NEW) | UPDATE | INRANGE)
		wx.CallLater(60, frame, x + 1, y, UPDATE | INRANGE)
		wx.CallLater(140, frame, x, y, UPDATE | INRANGE)
		wx.CallLater(220, frame, x, y, UPDATE, True)   # lifted over the header
	except Exception:
		_pen["failed"] = True
		log.debugWarning("weavesShortcuts: pen hover not available", exc_info=True)


_LAST = {"covered": None, "dismiss": None}
AUTO_DISMISS_POPUP = True   # a pop-up with a Dismiss / Later / Close button that covers the message is closed with it
CLOSE_WORDS = re.compile(r"^(dismiss|later|close|not now|no thanks|maybe later)$", re.I)
FIXED_CLASS = re.compile(r"(^|\s)fixed(\s|$)")


def _overlays(anchor):
	"""Pop-ups the page draws over everything (a notification prompt, say), as
	[(rect, words)]. Only the top levels of the page are looked at."""
	out = []
	doc = _documentOf(anchor)
	if doc is None:
		return out
	n = 0
	for child in _kids(doc, False):
		for node in [child] + list(_kids(child, False)):
			n += 1
			if n > 120:
				return out
			if not FIXED_CLASS.search(_classOf(node)):
				continue
			try:
				loc = node.location
				if not loc or loc[2] <= 0 or loc[3] <= 0:
					continue
			except Exception:
				continue
			words = ""
			closer = None
			k = 0
			for sub, role in _dfs(node):
				k += 1
				if k > 70:
					break
				if not words and k <= 14:
					words = _lightName(sub)
				if closer is None and role in CLICK_ROLES and CLOSE_WORDS.match(_lightName(sub).strip()):
					closer = sub
			out.append((tuple(loc), words, closer))
	return out


def _coveringWindow(point):
	"""The title of another window that is on top of the browser at this point of the
	screen (Chrome's Live Caption, for example), or None."""
	try:
		from ctypes import wintypes as w
		u = ctypes.windll.user32
		u.WindowFromPoint.restype = w.HWND
		u.WindowFromPoint.argtypes = [w.POINT]
		u.GetAncestor.restype = w.HWND
		hwnd = u.WindowFromPoint(w.POINT(int(point[0]), int(point[1])))
		top = u.GetAncestor(hwnd, 2) if hwnd else None
		front = api.getForegroundObject().windowHandle
		if not top or not front or int(top) == int(front):
			return None
		title = ctypes.create_unicode_buffer(128)
		u.GetWindowTextW(top, title, 128)
		return title.value or "another window"
	except Exception:
		return None


def _moveCaptionAway(point):
	"""Chrome's Live Caption window is covering the message: move it to the bottom
	of the screen (where the chat is not). Only that window is ever moved."""
	try:
		from ctypes import wintypes as w
		u = ctypes.windll.user32
		u.WindowFromPoint.restype = w.HWND
		u.WindowFromPoint.argtypes = [w.POINT]
		u.GetAncestor.restype = w.HWND
		hwnd = u.WindowFromPoint(w.POINT(int(point[0]), int(point[1])))
		top = u.GetAncestor(hwnd, 2) if hwnd else None
		if not top:
			return False
		title = ctypes.create_unicode_buffer(128)
		u.GetWindowTextW(top, title, 128)
		if "caption" not in title.value.lower():
			return False
		r = w.RECT()
		u.GetWindowRect(top, ctypes.byref(r))
		height = r.bottom - r.top
		y = u.GetSystemMetrics(1) - height - 4
		if abs(r.top - y) < 4:
			return False
		# SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
		return bool(u.SetWindowPos(top, 0, r.left, y, 0, 0, 0x0001 | 0x0004 | 0x0010))
	except Exception:
		log.debugWarning("weavesShortcuts: moving the caption window failed", exc_info=True)
		return False


def _captionWindows():
	"""Visible windows whose title has "caption" in it (Chrome's Live Caption)."""
	found = []
	try:
		from ctypes import wintypes as w
		u = ctypes.windll.user32
		proto = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)

		def each(hwnd, _l):
			try:
				if u.IsWindowVisible(hwnd):
					title = ctypes.create_unicode_buffer(128)
					u.GetWindowTextW(hwnd, title, 128)
					if "caption" in title.value.lower():
						r = w.RECT()
						u.GetWindowRect(hwnd, ctypes.byref(r))
						found.append((hwnd, (r.left, r.top, r.right, r.bottom)))
			except Exception:
				pass
			return True

		u.EnumWindows(proto(each), 0)
	except Exception:
		log.debugWarning("weavesShortcuts: listing caption windows failed", exc_info=True)
	return found


def _overlap(a, b):
	"""Area shared by two rectangles given as (left, top, right, bottom)."""
	w = min(a[2], b[2]) - max(a[0], b[0])
	h = min(a[3], b[3]) - max(a[1], b[1])
	return w * h if w > 0 and h > 0 else 0


def _captionsAside(avoid):
	"""Every Live Caption window that lies over the message (or over the row of buttons
	just above it) is moved to the free corner of the screen that covers the message
	least: top or bottom, left or right. No other window is ever moved. 'avoid' is the
	message as (left, top, width, height). Returns how many were moved."""
	if not avoid:
		return 0
	keep = (avoid[0] - 10, avoid[1] - 60, avoid[0] + avoid[2] + 10, avoid[1] + avoid[3] + 10)
	moved = 0
	try:
		u = ctypes.windll.user32
		sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
		for hwnd, r in _captionWindows():
			if not _overlap(r, keep):
				continue
			w, h = r[2] - r[0], r[3] - r[1]
			spots = []
			for x in (r[0], 0, sw - w):
				for y in (0, sh - h - 4):
					x = max(0, min(x, sw - w))
					spots.append((_overlap((x, y, x + w, y + h), keep), abs(x - r[0]) + abs(y - r[1]), x, y))
			spots.sort()
			_cost, _d, x, y = spots[0]
			# SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
			if (x, y) != (r[0], r[1]) and u.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010):
				moved += 1
	except Exception:
		log.debugWarning("weavesShortcuts: moving caption windows failed", exc_info=True)
	return moved


def _freePoint(loc, vp):
	"""A point on the visible part of the message that no other window covers."""
	x0, y0, x1, y1 = loc[0], loc[1], loc[0] + loc[2], loc[1] + loc[3]
	if vp:
		x0, y0 = max(x0, vp[0]), max(y0, vp[1] + VIEW_TOP)
		x1, y1 = min(x1, vp[0] + vp[2]), min(y1, vp[1] + vp[3] - 6)
	if x1 <= x0 or y1 <= y0:
		return None
	for fy in (0.2, 0.5, 0.8, 0.95):
		for fx in (0.1, 0.3, 0.5, 0.7, 0.9):
			p = (int(x0 + (x1 - x0) * fx), int(y0 + (y1 - y0) * fy))
			if _coveringWindow(p) is None:
				return p
	return None


def _uncovered(loc, vp, covers):
	"""A point on the visible part of the message that no pop-up covers."""
	x0, y0, x1, y1 = loc[0], loc[1], loc[0] + loc[2], loc[1] + loc[3]
	if vp:
		x0, y0 = max(x0, vp[0]), max(y0, vp[1] + VIEW_TOP)
		x1, y1 = min(x1, vp[0] + vp[2]), min(y1, vp[1] + vp[3] - 6)
	if x1 <= x0 or y1 <= y0:
		return None
	for fx in (0.5, 0.15, 0.85):
		for fy in (0.5, 0.2, 0.8):
			x, y = int(x0 + (x1 - x0) * fx), int(y0 + (y1 - y0) * fy)
			if not any(r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3] for r, _w, _c in covers):
				return x, y
	return None


def _hover(anchor, variant=0):
	"""Put the mouse over the anchor so its hover-only buttons appear.
	Returns the old mouse position, or None if the anchor cannot be reached.
	The page is scrolled when the message is not visible in the list (an older
	message, for example)."""
	_LAST["covered"] = None
	_LAST["dismiss"] = None
	point = _pointOf(anchor)
	if point is None:
		try:
			anchor.scrollIntoView()
		except Exception:
			pass
		point = _pointOf(anchor)
		if point is None:
			return None
	if True:
		# not the middle: a quoted reply (a button) often sits there. First the name
		# line at the top-left, then the bottom-left, last the middle.
		which = variant % 3
		loc = _locationOf(anchor)
		vp = _listRect(anchor)
		x0, y0, x1, y1 = loc[0], loc[1], loc[0] + loc[2], loc[1] + loc[3]
		if vp:
			x0, y0 = max(x0, vp[0]), max(y0, vp[1] + VIEW_TOP)
			x1, y1 = min(x1, vp[0] + vp[2]), min(y1, vp[1] + vp[3] - 6)
		if x1 > x0 and y1 > y0:
			if which == 0:
				point = (x0 + max(8, (x1 - x0) // 8), y0 + min(14, max(4, (y1 - y0) // 4)))
			elif which == 1:
				point = (x0 + max(8, (x1 - x0) // 8), y1 - min(12, max(4, (y1 - y0) // 4)))
	try:
		covers = _overlays(anchor)
		if covers and any(r[0] <= point[0] < r[0] + r[2] and r[1] <= point[1] < r[1] + r[3] for r, _w, _c in covers):
			alt = _uncovered(_locationOf(anchor), _listRect(anchor), covers)
			if alt is None:
				words = [w for r, w, _c in covers if w]
				_LAST["dismiss"] = next((c for r, w, c in covers if c is not None), None)
				_LAST["covered"] = "%s is covering this message. Close it, then try again." % (
					'The pop-up "%s"' % words[0] if words else "A pop-up")
				return None
			point = alt
	except Exception:
		log.debugWarning("weavesShortcuts: pop-up check failed", exc_info=True)
	try:
		other = _coveringWindow(point)
		if other is not None:
			alt = _freePoint(_locationOf(anchor), _listRect(anchor))
			if alt is None and (_captionsAside(_locationOf(anchor)) or _moveCaptionAway(point)):
				time.sleep(0.15)
				alt = _freePoint(_locationOf(anchor), _listRect(anchor))
				if alt is None and _coveringWindow(point) is None:
					alt = point
			if alt is None:
				_LAST["covered"] = 'The window "%s" is covering this message. Move or close it, then try again.' % other
				return None
			point = alt
	except Exception:
		log.debugWarning("weavesShortcuts: window check failed", exc_info=True)
	try:
		old = winUser.getCursorPos()
		winUser.setCursorPos(*point)
		_jiggle()
		_penMove(point, approach=variant)
		return old
	except Exception:
		log.debugWarning("weavesShortcuts: hover failed", exc_info=True)
		return None


def _restoreCursor(old, park=None, rect=None):
	"""Move the mouse back so the page sees it leave the message (the hover
	buttons then hide again). If the old place is itself over the page (over some
	other message, which would then show ITS buttons) the mouse rests above the page
	instead."""
	try:
		target = old
		if park and rect and rect[0] <= old[0] < rect[0] + rect[2] and rect[1] <= old[1] < rect[1] + rect[3]:
			target = park
		winUser.setCursorPos(*target)
		_jiggle()
		if rect and _noMouse() and not _pen["failed"]:
			_penNeutral(rect)   # the pen's hover ends on the page's header, not on a message
		else:
			_penMove(target, leave=True)
		wx.CallLater(80, _jiggle)
	except Exception:
		log.debugWarning("weavesShortcuts: restore cursor failed", exc_info=True)


def _activate(obj):
	"""Press something with its accessibility default action; if the page does
	not support that, fall back to a real click at its position."""
	try:
		obj.doAction()
		return True
	except Exception:
		log.debugWarning("weavesShortcuts: doAction failed, trying click", exc_info=True)
	try:
		loc = _locationOf(obj)
		if not loc:
			return False
		winUser.setCursorPos(loc[0] + loc[2] // 2, loc[1] + loc[3] // 2)
		u = ctypes.windll.user32
		u.mouse_event(0x0002, 0, 0, 0, 0)  # left down
		u.mouse_event(0x0004, 0, 0, 0, 0)  # left up
		return True
	except Exception:
		log.debugWarning("weavesShortcuts: click failed", exc_info=True)
	return False


def _clickReal(obj):
	"""A real mouse click in the middle of the object (some buttons only react to that)."""
	try:
		loc = _locationOf(obj)
		if not loc:
			return False
		winUser.setCursorPos(loc[0] + loc[2] // 2, loc[1] + loc[3] // 2)
		u = ctypes.windll.user32
		u.mouse_event(0x0001, 1, 0, 0, 0)   # a tiny move first, so the page sees the pointer arrive
		u.mouse_event(0x0001, -1, 0, 0, 0)
		u.mouse_event(0x0002, 0, 0, 0, 0)
		u.mouse_event(0x0004, 0, 0, 0, 0)
		return True
	except Exception:
		log.debugWarning("weavesShortcuts: real click failed", exc_info=True)
		return False


def _documentOf(obj):
	for _ in range(60):
		if obj is None:
			return None
		try:
			if obj.role == _DOC:
				return obj
		except Exception:
			return None
		obj = obj.parent
	return None


def _step(obj, attr):
	try:
		return getattr(obj, attr)
	except Exception:
		return None


# ---------------------------------------------------------------------------
# Walking the page (lazy: one element at a time, so slices stay short)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Emoji search: names come from the bundled emojiData.py (Unicode CLDR)
# ---------------------------------------------------------------------------

def _keywordsOf(spec):
	"""The words typed into Weaves' own emoji search, one after the other,
	until the emoji shows up."""
	kw = spec[3]
	return (kw,) if isinstance(kw, str) else tuple(kw)


def _searchEmoji(query, limit=60):
	"""Emoji of the Weaves panel whose name or search words fit what was typed: the
	exact name first, then names that start with it, then names where every typed
	word starts a word, then names that contain it, then the panel's other search
	words. Returns [(emoji, name, search words)]."""
	q = " ".join(query.lower().split())
	if not q:
		return []
	words = q.split()
	scored = []
	for index, entry in enumerate(CATALOG):
		char, name, aliases = entry[0], entry[1], entry[2]
		best = None
		for rank, nm in enumerate((name,) + tuple(aliases)):
			nm = nm.lower()
			parts = nm.split()
			if nm == q:
				score = 0
			elif nm.startswith(q):
				score = 1
			elif all(any(p.startswith(w) for p in parts) for w in words):
				score = 2
			elif q in nm:
				score = 3
			else:
				continue
			if rank > 0:
				score += 4   # only a search word of the panel, not the name
			best = score if best is None else min(best, score)
		if best is not None:
			scored.append((best, len(name), index, char, name, aliases))
	scored.sort()
	return [(char, name, aliases) for _s, _l, _i, char, name, aliases in scored[:limit]]


class _EmojiMatch(object):
	"""Recognises the button of one emoji in Weaves however it is labelled: by
	the character, its code or its name (with or without the word "react").
	Behaves like a compiled pattern. Strict on purpose: "person running" must
	not match "man running"."""

	def __init__(self, char, names):
		plain = char.replace("\ufe0f", "")
		self._char = plain
		self._unified = "-".join("%x" % ord(c) for c in char)
		self._plainCode = "-".join("%x" % ord(c) for c in plain)
		self._names = tuple(n.lower() for n in names if n)
		self._strip = sorted((plain, self._unified, self._plainCode) + self._names, key=len, reverse=True)

	def search(self, text):
		t = text.lower().replace("\ufe0f", "")
		t = re.sub("[\u2000-\u200c\u200e-\u206f]", " ", t)
		# if the label contains an emoji character, that character decides, whatever
		# other words are around it ("person running" is not "man running")
		runs = re.findall("[0-9#*]\u20e3|[^\x00-\x7f]+", t)
		if runs:
			return True if self._char in runs else None
		words = t.split()
		if self._plainCode in words or self._unified in words:
			return True
		cleaned = " ".join(re.sub(r"\b(react|reaction|emoji|add|to)\b", " ", t).replace(",", " ").split())
		return True if cleaned in self._names else None


_TYPABLE = re.compile(r"^[a-z0-9 ]+$")


def _panelWords(char):
	"""What to type into the panel's search box for this emoji, best first. The panel
	finds an emoji when one of its names contains the typed text (in small letters),
	so only its own names are used, the ones that find the fewest other emoji first."""
	entry = PANEL.get(char.replace("\ufe0f", ""))
	if not entry:
		return ()
	scored = []
	for w in entry[1]:
		if not _TYPABLE.match(w):
			continue   # capitals or signs: the panel would not find it by them
		n = sum(1 for _l, names in PANEL.values() if any(w in x for x in names))
		scored.append((n, len(w), w))
	scored.sort()
	return tuple(w for _n, _l, w in scored[:3])


def _panelLabel(char):
	entry = PANEL.get(char.replace("\ufe0f", ""))
	return entry[0] if entry else None


def _specFor(char, name, aliases=()):
	"""A reaction in the same form as QUICK_REACTIONS, for any emoji. Its button in the
	panel is recognised by the label the panel gives it, which is often not the usual
	name (ZZZ is "good night" there)."""
	label = _panelLabel(char)
	match = _EmojiMatch(char, (name,) + ((label,) if label else ()))
	words = list(_panelWords(char))
	if not words:
		extra = sorted({w for w in name.split() if len(w) >= 4 and w != name}, key=len, reverse=True)[:2]
		for w in [name] + extra + list(aliases[:2]):
			if w and w not in words:
				words.append(w)
	return (name[:1].upper() + name[1:], match, match, tuple(words[:5]))


def _panelSpec(spec):
	"""The same reaction, made ready for the emoji panel (its labels and search words)."""
	char = _charOfSpec(spec)
	if not char or not PANEL.get(char.replace("\ufe0f", "")):
		return spec
	s = _specFor(char, spec[0].lower())
	return (spec[0], s[1], s[2], s[3])


def _chooseReaction():
	"""Ask which emoji to react with. A search box on top filters the whole emoji
	list as you type (for example "fire" or "person running"); Up and Down
	choose, Enter reacts, Escape closes. Returns a reaction or None."""
	quick = [(r[0], r) for r in QUICK_REACTIONS]
	state = {"items": quick, "timer": None, "closed": False}
	dlg = wx.Dialog(gui.mainFrame, title="React to message")
	helper = guiHelper.BoxSizerHelper(dlg, orientation=wx.VERTICAL)
	search = helper.addLabeledControl(
		"&Search emoji:", wx.TextCtrl, style=wx.TE_PROCESS_ENTER)
	listBox = helper.addLabeledControl("&Emoji:", wx.ListBox, choices=[i[0] for i in quick], style=wx.LB_SINGLE)
	helper.addDialogDismissButtons(wx.OK | wx.CANCEL)

	def refill():
		query = search.GetValue()
		if query.strip():
			state["items"] = [
				(name[:1].upper() + name[1:], {"char": char, "name": name, "aliases": aliases})
				for char, name, aliases in _searchEmoji(query)
			]
		else:
			state["items"] = quick
		listBox.Set([i[0] for i in state["items"]])
		if state["items"]:
			listBox.SetSelection(0)

	def say():
		if state["closed"] or not search.GetValue().strip():
			return
		items = state["items"]
		ui.message("No results" if not items else "%s, %d results" % (items[0][0], len(items)))

	def onText(event):
		refill()
		if state["timer"] is not None:
			state["timer"].Stop()
		state["timer"] = wx.CallLater(400, say)
		event.Skip()

	def move(step):
		items = state["items"]
		if not items:
			return
		i = listBox.GetSelection()
		i = 0 if i == wx.NOT_FOUND else i
		i = max(0, min(len(items) - 1, i + step))
		listBox.SetSelection(i)
		ui.message(items[i][0])

	def onKey(event):
		key = event.GetKeyCode()
		if key == wx.WXK_DOWN:
			move(1)
		elif key == wx.WXK_UP:
			move(-1)
		elif key == wx.WXK_PAGEDOWN:
			move(10 ** 6)
		elif key == wx.WXK_PAGEUP:
			move(-10 ** 6)
		else:
			event.Skip()

	def accept(event=None):
		if listBox.GetSelection() != wx.NOT_FOUND:
			dlg.EndModal(wx.ID_OK)

	search.Bind(wx.EVT_TEXT, onText)
	search.Bind(wx.EVT_TEXT_ENTER, accept)
	search.Bind(wx.EVT_KEY_DOWN, onKey)
	listBox.Bind(wx.EVT_LISTBOX_DCLICK, accept)

	mainSizer = wx.BoxSizer(wx.VERTICAL)
	mainSizer.Add(helper.sizer, border=guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
	mainSizer.Fit(dlg)
	dlg.SetSizer(mainSizer)
	dlg.CenterOnScreen()
	search.SetFocus()
	gui.mainFrame.prePopup()
	try:
		accepted = dlg.ShowModal() == wx.ID_OK
		index = listBox.GetSelection()
		items = state["items"]
	finally:
		state["closed"] = True
		if state["timer"] is not None:
			state["timer"].Stop()
		dlg.Destroy()
		gui.mainFrame.postPopup()
	if not accepted or index == wx.NOT_FOUND or index >= len(items):
		return None
	payload = items[index][1]
	if isinstance(payload, dict):
		return _specFor(payload["char"], payload["name"], payload["aliases"])
	return payload


class _Cand(object):
	__slots__ = ("node", "role", "text", "dist")

	def __init__(self, node, role, text, dist):
		self.node, self.role, self.text, self.dist = node, role, text, dist


_STOP = _Cand(None, None, "", 0)   # "stop searching, nothing wanted here"


def _kids(node, reverse):
	try:
		child = node.lastChild if reverse else node.firstChild
	except Exception:
		return
	while child is not None:
		yield child
		try:
			child = child.previous if reverse else child.next
		except Exception:
			return


def _dfs(root, reverse=False):
	"""Yield (node, role) for root and its descendants, one at a time. Text and
	images are not entered. reverse=True walks last-to-first, which reaches
	popups (added at the end of the page) quickly."""
	try:
		role = root.role
	except Exception:
		role = None
	yield root, role
	if role in LEAF_ROLES:
		return
	stack = [_kids(root, reverse)]
	while stack:
		try:
			node = next(stack[-1])
		except Exception:   # StopIteration or a broken element
			stack.pop()
			continue
		try:
			role = node.role
		except Exception:
			role = None
		yield node, role
		if role not in LEAF_ROLES:
			stack.append(_kids(node, reverse))


def _isListContainer(obj):
	if LIST_CLASS.search(_classOf(obj)):
		return True
	try:
		return obj.childCount >= 12
	except Exception:
		return False


def _rowOf(anchor):
	"""The part of the message list that contains the anchor (the child of the
	scrolling list). Falls back to the anchor itself."""
	row = anchor
	for _ in range(MAX_LEVELS_UP):
		parent = _step(row, "parent")
		if parent is None:
			return anchor
		try:
			if parent.role == _DOC:
				return anchor
		except Exception:
			return anchor
		if _isListContainer(parent):
			return row
		row = parent
	return anchor


def _sideOf(anchor):
	"""Weaves puts your own messages on the right of the list and everyone else's on
	the left (with their name and avatar). True: right (yours), False: left, None: unknown."""
	try:
		loc = _locationOf(anchor)
		lst = _listRect(anchor)
		if not loc or not lst or loc[2] <= 0:
			return None
		left_gap = loc[0] - lst[0]
		right_gap = (lst[0] + lst[2]) - (loc[0] + loc[2])
		if right_gap < 120 and left_gap > right_gap + 80:
			return True
		if left_gap < 140 and right_gap > left_gap + 80:
			return False
	except Exception:
		pass
	return None


def _ownership(anchor):
	"""True if the message is yours, False if it is someone else's, None if we
	cannot tell. Uses the bubble's place in the list, then its class; touches
	nothing on the page."""
	obj = anchor
	for _ in range(4):
		if obj is None:
			break
		if OWN_CLASS.search(_classOf(obj)):
			return True
		obj = _step(obj, "parent")
	side = _sideOf(anchor)
	if side is not None:
		return side
	obj = anchor
	for _ in range(MAX_LEVELS_UP):
		if obj is None:
			break
		cls = _classOf(obj)
		if OWN_CLASS.search(cls):
			return True
		if BUBBLE_CLASS.search(cls):
			return False
		yield
		obj = _step(obj, "parent")
	n = 0
	for node, role in _dfs(_rowOf(anchor)):
		yield
		n += 1
		if n > 80:
			break
		cls = _classOf(node)
		if OWN_CLASS.search(cls):
			return True
		if BUBBLE_CLASS.search(cls):
			return False
	return None


def _pictureName(avatar):
	"""Avatars that are photos carry the person's name on the picture."""
	n = 0
	for node, role in _dfs(avatar):
		n += 1
		if n > 12:
			break
		try:
			name = (node.name or "").strip()
		except Exception:
			name = ""
		if name and role in (_roles("GRAPHIC") or ()):
			return name
	return None


def _resolveMessage(anchor):
	"""The message bubble the cursor belongs to. On the line with the sender's name
	(above the bubble, outside the part of the page that shows the buttons on
	hover) the bubble is the next one in the list."""
	obj = anchor
	for _ in range(MAX_LEVELS_UP):
		if obj is None:
			break
		if BUBBLE_CLASS.search(_classOf(obj)):
			return anchor
		yield
		obj = _step(obj, "parent")
	node = _rowOf(anchor)
	for _ in range(4):
		if node is None:
			break
		n = 0
		for child, role in _dfs(node):
			yield
			n += 1
			if n > 400:
				break
			if BUBBLE_CLASS.search(_classOf(child)):
				return child
		node = _step(node, "next")
	return anchor


def _senderOf(anchor):
	"""Name of whoever wrote the message: the avatar in front of it (or, for
	several messages in a row, the nearest avatar before it)."""
	row = _rowOf(anchor)
	node = row
	for _ in range(12):
		if node is None:
			return None
		if AVATAR_CLASS.search(_classOf(node)):
			try:
				who = (node.description or "").strip()
			except Exception:
				who = ""
			if who:
				return who
			who = _pictureName(node)
			if who:
				return who
		node = _step(node, "previous")
	return None


def _collectNearby(anchor, out, stopWhen=None, roles=EMOJI_ROLES, rowCap=None, sibCap=None, window=None):
	"""Collect elements near the anchor, nearest first, into 'out': the whole
	message, then WINDOW neighbours on each side. roles=None collects every
	named element. 'stopWhen(out)' is asked now and then and may end the
	search early."""
	row = _rowOf(anchor)
	order = [(row, 0)]
	up = down = row
	for d in range(1, (window or WINDOW) + 1):
		yield
		up = _step(up, "previous") if up is not None else None
		down = _step(down, "next") if down is not None else None
		if up is not None:
			order.append((up, d))
		if down is not None:
			order.append((down, d))
		if up is None and down is None:
			break
	stopped = False
	for sib, dist in order:
		cap = (rowCap or ROW_CAP) if dist == 0 else (sibCap or SIBLING_CAP)
		n = 0
		for node, role in _dfs(sib):
			yield
			n += 1
			if n > cap:
				break
			if roles is None or role in roles:
				text = _nameText(node)
				if text or roles is not None:
					out.append(_Cand(node, role, text, dist))
			if stopWhen is not None and n % 20 == 0 and stopWhen(out):
				stopped = True
				break
		if stopped or (stopWhen is not None and stopWhen(out)):
			break
	return out


def _huge(node):
	"""A full-screen backdrop or overlay: never a button we want to press."""
	try:
		loc = node.location   # its own place only (not its parent's)
		if not loc or loc[2] <= 0 or loc[3] <= 0:
			return True   # hidden, no size: not something that can be pressed
		return loc[2] > 420 or loc[3] > 420
	except Exception:
		return False


def _pick(cands, pattern, prefer=None, roles=None):
	best = None
	for c in cands:
		if roles is not None and c.role not in roles:
			continue
		if SKIP.search(c.text) or not pattern.search(c.text):
			continue
		if _huge(c.node):
			continue
		# a better-named match beats a nearer one; then nearest wins
		key = (0 if (prefer is not None and prefer.search(c.text)) else 1, c.dist)
		if best is None or key < best[0]:
			best = (key, c)
	return best[1] if best else None


def _findInPopup(anchor, out, finder, roles, topCap=TOP_CAP, light=False):
	"""After something was pressed that opens a menu or panel: look in the
	message and its neighbours, then at the END of the page backwards (where
	popups are added). 'finder(out)' returns the wanted candidate, _STOP, or
	None. Everything seen is left in 'out'."""
	if light:   # the panel is far from the message: do not spend seconds on the message's neighbours
		yield from _collectNearby(anchor, out, lambda c: finder(c) is not None, roles, 200, 30, 3)
	else:
		yield from _collectNearby(anchor, out, lambda c: finder(c) is not None, roles)
	hit = finder(out)
	if hit is not None:
		return hit.node
	doc = _documentOf(anchor)
	if doc is None:
		return None
	try:
		tops = doc.children
	except Exception:
		return None
	naming = _emojiText if (roles is EMOJI_ROLES or roles is PANEL_ROLES) else _lightName
	for top in reversed(tops):
		n = 0
		for node, role in _dfs(top, reverse=True):
			yield
			n += 1
			if n > topCap:
				break
			if roles is None or role in roles:
				text = naming(node)
				if text:
					out.append(_Cand(node, role, text, 99))
			if n % 100 == 0:
				hit = finder(out)
				if hit is not None:
					return hit.node
		hit = finder(out)
		if hit is not None:
			return hit.node
	return None


EMOJI_CODE = re.compile(r"\b[0-9a-f]{4,6}(-[0-9a-f]{4,6})*\b", re.I)


def _looksLikeEmoji(text):
	"""An emoji button: the emoji itself, or (for panels that give only a name) its code."""
	if len(text) > 80:
		return False
	if SKIP.search(text) or COUNT_CHIP.match(text.strip()):
		return False   # a reaction somebody gave (an emoji and a count) is not a button of the panel
	return bool(EMOJI_CHAR.search(text) or EMOJI_CODE.search(text))


def _strictEmoji(text):
	"""An emoji character itself, or a name that is nothing but an emoji code."""
	text = text.strip()
	if SKIP.search(text) or COUNT_CHIP.match(text):
		return False
	return bool(EMOJI_CHAR.search(text) or re.fullmatch(r"[0-9a-f]{4,6}(-[0-9a-f]{4,6})*", text, re.I))


def _amongEmoji(field):
	"""True when the field sits in the same small block as a group of emoji buttons,
	i.e. it is the emoji panel's own search box and not the chat list's."""
	node = field
	for _ in range(4):
		node = _step(node, "parent")
		if node is None:
			return False
		strict = loose = n = 0
		for child, role in _dfs(node):
			n += 1
			if n > 160:
				break
			if role in CLICK_ROLES:
				text = _emojiText(child)
				if _strictEmoji(text):
					strict += 1
					if strict >= 3:
						return True
				if _looksLikeEmoji(text) or _looksLikeEmoji(_lightName(child)):
					loose += 1
					if loose >= 6:
						return True
	return False


def _panelResults(field, out, finder, notes=None):
	"""The emoji buttons in the same block as the panel's search box (walking up from
	the box), however far from the message the panel was put on the page. Fast, because
	only the panel itself is looked at."""
	node = field
	for _ in range(8):
		node = _step(node, "parent")
		if node is None:
			return None
		seen = n = 0
		mark = len(out)
		for child, role in _dfs(node):
			yield
			n += 1
			if n > 900:
				break
			if role in EMOJI_ROLES:
				text = _emojiText(child)
				if text:
					out.append(_Cand(child, role, text, 0))
					seen += 1
					if seen % 20 == 0:
						hit = finder(out)
						if hit is not None:
							return hit.node
		hit = finder(out)
		if hit is not None:
			return hit.node
		if notes is not None:
			notes.append("  panel block %d above the search box: %d emoji buttons among %d elements (%s)" % (
				_ + 1, seen, n, "; ".join("%r %s" % (c.text[:20], getattr(c.node, "location", None))
					for c in out[mark:mark + 6])))
		if seen >= 3:
			return None   # this is the block with the emoji, and the one we want is not in it (yet)
		del out[mark:]
	return None


def _panelThenPopup(field, anchor, out, finder, roles, notes=None, wide=False):
	hit = yield from _panelResults(field, out, finder, notes)
	if hit is not None or not wide:
		return hit
	return (yield from _findInPopup(anchor, out, finder, roles, 1500, True))


def _landmarkOf(node):
	"""The nearest landmark / region around a node (the emoji panel is one)."""
	obj = node
	for _ in range(8):
		obj = _step(obj, "parent")
		if obj is None:
			return None
		try:
			if obj.role in STOP_ROLES:
				return obj
		except Exception:
			return None
	return None


def _hoverBar(anchor):
	"""The icon-only buttons of the hover bar (More reactions, Reply, More actions),
	found by their place instead of their name, for browsers that do not give a
	button that only has a tooltip a name. They sit in one row, to the right of the
	emoji buttons, in this order. Returns {'reactions', 'reply', 'more'} or None."""
	row = _rowOf(anchor)
	if row is None:
		return None
	found = []
	n = 0
	for node, role in _dfs(row):
		yield
		n += 1
		if n > ROW_CAP:
			break
		if role not in CLICK_ROLES:
			continue
		try:
			loc = node.location
		except Exception:
			loc = None
		if not loc or loc[2] <= 0 or loc[3] <= 0:
			continue
		found.append((node, _nameText(node) or "", loc))
	emoji = [f for f in found if EMOJI_CHAR.search(f[1]) and not SKIP.search(f[1])]
	if not emoji:
		return None
	ref = max(emoji, key=lambda f: f[2][0])
	bar = [f for f in found
		if f not in emoji and not SKIP.search(f[1]) and abs(f[2][1] - ref[2][1]) <= 6 and f[2][0] > ref[2][0]]
	bar.sort(key=lambda f: f[2][0])
	if len(bar) != 3:
		return None
	return {"reactions": bar[0][0], "reply": bar[1][0], "more": bar[2][0]}


def _specForChar(char):
	"""The reaction (in the form of QUICK_REACTIONS) for an emoji character."""
	key = char.replace("\ufe0f", "")
	for label, c in QUICK_CHARS.items():
		if c.replace("\ufe0f", "") == key:
			for q in QUICK_REACTIONS:
				if q[0] == label:
					return q
	for entry in CATALOG:
		if entry[0].replace("\ufe0f", "") == key:
			return _specFor(entry[0], entry[1], entry[2])
	return None


def _charOfSpec(spec):
	return getattr(spec[1], "_char", None) or QUICK_CHARS.get(spec[0])


def _myReaction(anchor, chips):
	"""The reaction you already put on this message (the highlighted chip under the
	bubble), as a reaction spec, or None."""
	box = _locationOf(anchor)
	for c in chips:
		if not SKIP.search(c.text) or not MINE_CLASS.search(_classOf(c.node)):
			continue
		loc = _locationOf(c.node)
		if box and loc:
			middle = loc[1] + loc[3] // 2
			if not (box[1] - 4 <= middle <= box[1] + box[3] + 60 and box[0] - 60 <= loc[0] <= box[0] + box[2] + 60):
				continue   # belongs to another message
		parts = c.text.split()
		if parts:
			spec = _specForChar(parts[0])
			if spec is not None:
				return spec
	return None


def _catalogEntry(spec):
	char = getattr(spec[1], "_char", None) or QUICK_CHARS.get(spec[0])
	if not char:
		return None
	key = char.replace("\ufe0f", "")
	for e in CATALOG:
		if e[0].replace("\ufe0f", "") == key:
			return e
	return None


def _wordsFit(spec, text):
	"""The panel of Weaves may call an emoji by another name than the add-on's list
	("public address" for the loudspeaker, "video game" for the joystick). The label
	fits if every word of it is a word of the name or of the search words that the
	list knows for that emoji."""
	try:
		e = _catalogEntry(spec)
		if e is None or not text:
			return False
		known = set(e[1].lower().split())
		for a in e[2]:
			known.update(a.lower().split())
		words = re.sub(r"\b(react|reaction|emoji|add|to)\b", " ", text.lower().replace("\ufe0f", "")).replace(",", " ").split()
		return bool(words) and all(w in known for w in words)
	except Exception:
		return False


def _byWords(out, spec):
	"""Among the results of the panel: the one emoji whose label fits by words, if
	exactly one does."""
	fits = []
	for c in out:
		if c.role not in EMOJI_ROLES or not c.text or SKIP.search(c.text):
			continue
		loc = _locationOf(c.node)
		if loc is None or loc[2] > 80 or loc[3] > 80:
			continue   # headers and the like
		if _wordsFit(spec, c.text):
			fits.append(c.node)
	return fits[0] if len(fits) == 1 else None


def _placeOf(spec, query):
	"""Place of the emoji among the results the panel should show for the typed word."""
	e = _catalogEntry(spec)
	if e is None or not query:
		return None
	q = query.lower().strip()
	expected = [x for x in CATALOG if q in x[1].lower() or any(q in a.lower() for a in x[2])]
	for i, x in enumerate(expected):
		if x[0].replace("\ufe0f", "") == e[0].replace("\ufe0f", ""):
			return i
	return None


def _byPlace(out, spec, query):
	"""The panel shows its search results in the order of its emoji list, which is
	also the order of the add-on's list. If the number of result buttons is exactly
	what that list predicts for the typed word, the wanted emoji is the button at its
	place, whatever the buttons are called. Otherwise nothing is pressed."""
	try:
		match = spec[1]
		char = getattr(match, "_char", None) or QUICK_CHARS.get(spec[0])
		if not char or not query:
			return None
		q = query.lower().strip()
		strip = lambda t: t.replace("\ufe0f", "")
		expected = [e for e in CATALOG if q in e[1].lower() or any(q in a.lower() for a in e[2])]
		place = None
		for i, e in enumerate(expected):
			if strip(e[0]) == strip(char):
				place = i
				break
		if place is None:
			return None
		field = _searchBoxIn(out)
		mine = _landmarkOf(field) if field is not None else None
		buttons = []
		for c in reversed(out):   # the elements were collected last first
			if c.dist == 99 and c.role in CLICK_ROLES and (field is None or _landmarkOf(c.node) == mine):
				buttons.append(c)
		if len(buttons) != len(expected):
			return None
		return buttons[place].node
	except Exception:
		log.debugWarning("weavesShortcuts: place lookup failed", exc_info=True)
		return None


def _searchBoxIn(out):
	"""The emoji panel's search box, if it was among the elements seen at the end of
	the page (where the panel is added). It must belong to the same panel as the emoji
	buttons: the page's own search box never qualifies."""
	buttons = [c for c in out if c.dist == 99 and c.role in CLICK_ROLES][:6]
	if not buttons:
		return None
	panels = [_landmarkOf(b.node) for b in buttons]
	for c in out:
		if c.dist == 99 and c.role in FIELD_ROLES and SEARCH_NAME.search(c.text) and not NOT_SEARCH.search(c.text):
			mine = _landmarkOf(c.node)
			for other in panels:
				if (mine is None and other is None) or (mine is not None and other is not None and mine == other):
					return c.node
	return None


def _findField(out):
	"""The emoji panel's search box: go up from one of the panel's emoji and
	look for an input field named like a search box."""
	found = _searchBoxIn(out)
	if found is not None:
		return found
	start = None
	for c in out:
		if c.role in CLICK_ROLES and c.dist == 99 and _looksLikeEmoji(c.text):
			start = c.node
			break
	if start is None:
		for c in out:
			if c.role in CLICK_ROLES and _looksLikeEmoji(c.text):
				start = c.node
				break
	node = start
	fallback = None
	for _ in range(4):
		node = _step(node, "parent") if node is not None else None
		if node is None:
			return None
		n = 0
		for child, role in _dfs(node):
			yield
			n += 1
			if n > 250:
				break
			if role in STOP_ROLES:
				return None   # we have left the panel: the page's own search box is not ours
			if role in FIELD_ROLES:
				name = _fieldText(child)
				if NOT_SEARCH.search(name):
					continue
				if SEARCH_NAME.search(name):
					return child
				if fallback is None:
					fallback = child   # a field inside the panel without a recognisable name
		if fallback is not None:
			return fallback
	return None


COMPOSER_NAME = re.compile(r"type a message|write a message|message", re.I)


def _findComposer(anchor, inRow=False):
	"""The message box: for Edit it may be inside the message itself."""
	doc = _documentOf(anchor)
	roots = []
	if inRow:
		roots.append((_rowOf(anchor), True))
	if doc is not None:
		roots.append((doc, False))
	for root, inside in roots:
		n = 0
		for node, role in _dfs(root):
			yield
			n += 1
			if n > 3000:
				break
			if role in FIELD_ROLES:
				name = _fieldText(node)
				if SEARCH_NAME.search(name) and not COMPOSER_NAME.search(name):
					continue
				if inside or COMPOSER_NAME.search(name):
					return node
	return None


def _sweepScan(anchor, out):
	"""Light look at the message and at the end of the page: buttons only."""
	n = 0
	for node, role in _dfs(_rowOf(anchor)):
		yield
		n += 1
		if n > ROW_CAP:
			break
		if role in CLICK_ROLES:
			text = _lightName(node)
			if text:
				out.append(_Cand(node, role, text, 0))
	doc = _documentOf(anchor)
	try:
		tops = doc.children if doc is not None else []
	except Exception:
		tops = []
	for top in reversed(tops):
		n = 0
		for node, role in _dfs(top, reverse=True):
			yield
			n += 1
			if n > 600:
				break
			if role in CLICK_ROLES:
				text = _lightName(node)
				if text:
					out.append(_Cand(node, role, text, 99))
	return out


def _leftovers(out):
	"""(hover buttons still showing under the message, More actions menu still open)"""
	row = [c for c in out if c.dist == 0 and not SKIP.search(c.text)]
	signs = (PREFER["reply"], PREFER["more"], re.compile(r"more.?react", re.I))
	hits = sum(1 for p in signs if any(p.search(c.text) for c in row))
	menuOpen = any(COPY_ITEM.search(c.text) for c in out)
	return hits >= 2, menuOpen


class _MenuWatch(object):
	"""Looks for the Edit item in the opened menu. Edit comes after Copy, so
	once Copy was seen we keep looking a little further, then conclude that
	this menu has no Edit."""
	AFTER_COPY = 80

	def __init__(self):
		self.i = 0
		self.copySeen = False
		self.copyAt = 0
		self.result = None

	def __call__(self, out):
		if self.result is not None:
			return self.result
		while self.i < len(out):
			c = out[self.i]
			self.i += 1
			if EDIT_ITEM.search(c.text):
				self.result = c
				return c
			if not self.copySeen and COPY_ITEM.search(c.text):
				self.copySeen = True
				self.copyAt = self.i
		if self.copySeen and len(out) - self.copyAt > self.AFTER_COPY:
			self.result = _STOP
			return _STOP
		return None


class _Search(object):
	"""Runs a generator in short slices so NVDA never freezes."""

	def __init__(self, gen, done, timeout=SEARCH_TIMEOUT):
		self._gen = gen
		self._done = done
		self._deadline = time.time() + timeout
		self.cancelled = False
		self.finished = False

	def start(self):
		self._step()

	def cancel(self):
		self.cancelled = True

	def _finish(self, result):
		if self.finished or self.cancelled:
			return
		self.finished = True
		try:
			self._done(result)
		except Exception:
			log.error("weavesShortcuts: result handler failed", exc_info=True)

	def _step(self):
		if self.cancelled or self.finished:
			return
		t0 = time.perf_counter()
		try:
			while True:
				next(self._gen)  # always advance at least one step per slice
				if time.perf_counter() - t0 >= SLICE_SECONDS:
					break
		except StopIteration as e:
			self._finish(e.value)
			return
		except Exception:
			log.debugWarning("weavesShortcuts: search failed", exc_info=True)
			self._finish(None)
			return
		if time.time() > self._deadline:
			self._finish(None)
			return
		wx.CallLater(5, self._step)


# ---------------------------------------------------------------------------
# Reports for the author: only when the user turned them on in the NVDA settings.
# ---------------------------------------------------------------------------

def _snap(node, role):
	"""One line about an element: everything it says about itself."""
	parts = []
	for label, getter in (
		("name", lambda: node.name), ("value", lambda: node.value), ("desc", lambda: node.description),
		("loc", lambda: tuple(node.location) if node.location else None),
	):
		try:
			v = getter()
			if v not in (None, "", 0):
				parts.append("%s=%r" % (label, v if not isinstance(v, str) else v[:80]))
		except Exception:
			pass
	try:
		attrs = node.IA2Attributes
		parts.append("attrs={" + ", ".join("%s: %s" % (k, str(attrs[k])[:70]) for k in sorted(attrs) if attrs[k]) + "}")
	except Exception:
		pass
	try:
		rname = role.name
	except Exception:
		rname = "?"
	return "[%s] %s" % (rname, " ".join(parts))


def _underPointer():
	"""Which window Windows says is under the pointer, and which is in front."""
	from ctypes import wintypes as w
	u = ctypes.windll.user32
	u.WindowFromPoint.restype = w.HWND
	u.GetAncestor.restype = w.HWND
	u.GetForegroundWindow.restype = w.HWND
	pt = w.POINT()
	u.GetCursorPos(ctypes.byref(pt))
	u.WindowFromPoint.argtypes = [w.POINT]
	hwnd = u.WindowFromPoint(pt)
	top = u.GetAncestor(hwnd, 2)
	front = u.GetForegroundWindow()

	def describe(h):
		cls = ctypes.create_unicode_buffer(128)
		title = ctypes.create_unicode_buffer(128)
		u.GetClassNameW(h, cls, 128)
		u.GetWindowTextW(h, title, 128)
		return "class=%s title=%r" % (cls.value, title.value)
	return "pointer is over [%s]; its top window [%s]; window in front [%s]; same as in front: %s" % (
		describe(hwnd), describe(top), describe(front), top == front)


def _chromeStartInfo():
	"""How Chrome was really started, and what Windows will use next time."""
	import subprocess
	lines = []
	script = ("Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | "
		"Where-Object { $_.CommandLine -and $_.CommandLine -notmatch '--type=' } | "
		"Select-Object -First 3 -ExpandProperty CommandLine")
	try:
		out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=15,
			creationflags=0x08000000, capture_output=True, text=True).stdout.strip()
		lines.append("Chrome main process command line: %s" % (out or "(not found)"))
		lines.append("Chrome was started with the hover setting: %s" % ("YES" if CHROME_FLAGS in out else "NO"))
	except Exception as e:
		lines.append("Chrome main process command line: ? (%s)" % type(e).__name__)
	try:
		import winreg
		progId = _browserProgId(winreg)
		command, mine = _commandNow(winreg, progId) if progId else (None, False)
		lines.append("default browser: %s; its start command: %s (set for this user: %s; has the hover setting: %s)" % (
			progId, command, mine, bool(command and CHROME_FLAGS in command)))
	except Exception as e:
		lines.append("default browser: ? (%s)" % type(e).__name__)
	return lines


def _facts(anchor):
	"""What is needed to know about this computer and this page."""
	lines = []
	def add(label, getter):
		try:
			lines.append("%s: %s" % (label, getter()))
		except Exception as e:
			lines.append("%s: ? (%s)" % (label, type(e).__name__))
	add("add-on version", lambda: "%s (%s)" % (VERSION, BUILD))
	add("report made at", lambda: time.strftime("%Y-%m-%d %H:%M:%S"))
	def nvdaVersion():
		import buildVersion
		return buildVersion.version
	add("NVDA", nvdaVersion)
	add("browser", lambda: api.getFocusObject().appModule.appName)
	add("window title", lambda: api.getForegroundObject().name)
	add("screen (virtual)", lambda: _virtualScreen())
	add("system DPI", lambda: ctypes.windll.user32.GetDpiForSystem())
	add("mouse", lambda: tuple(winUser.getCursorPos()))
	add("mouse attached (Windows)", lambda: ctypes.windll.user32.GetSystemMetrics(19) != 0)
	add("touch/pen digitizer", lambda: ctypes.windll.user32.GetSystemMetrics(94))
	add("virtual pen", lambda: "failed" if _pen["failed"] else ("used" if _pen["device"] else "not used"))
	add("window under the pointer", _underPointer)
	lines.extend(_chromeStartInfo())
	add("page area", lambda: tuple(_docRect(anchor)) if _docRect(anchor) else None)
	add("message area", lambda: tuple(_locationOf(anchor)) if _locationOf(anchor) else None)
	add("focus", lambda: _snap(api.getFocusObject(), api.getFocusObject().role))
	add("anchor", lambda: _snap(anchor, anchor.role))
	return lines


def _reportGen(anchor, lines):
	"""Every element of the message and its neighbours, as the page offers them."""
	row = _rowOf(anchor)
	rows = []
	node = row
	for _ in range(2):
		node = _step(node, "previous") if node is not None else None
		yield
		if node is not None:
			rows.insert(0, node)
	rows.append(row)
	node = row
	for _ in range(2):
		node = _step(node, "next") if node is not None else None
		yield
		if node is not None:
			rows.append(node)
	for k, r in enumerate(rows):
		lines.append("--- row %d%s" % (k, " (the message)" if r is row else ""))
		n = 0
		for node, role in _dfs(r):
			yield
			n += 1
			if n > 160:
				lines.append("... (cut)")
				break
			lines.append(_snap(node, role))


def _tailGen(anchor, lines):
	"""The last 90 elements of the page, last first (popups are added at the end)."""
	doc = _documentOf(anchor)
	if doc is None:
		lines.append("(no document)")
		return
	try:
		tops = doc.children
	except Exception:
		return
	n = 0
	for top in reversed(tops):
		for node, role in _dfs(top, reverse=True):
			yield
			n += 1
			if n > 90:
				return
			lines.append(_snap(node, role))


def _nearGen(anchor, lines, label, up=80):
	"""Everything on the WHOLE page that sits on or just above the message
	(where the hover buttons would be), wherever it is in the page's tree."""
	loc = _locationOf(anchor)
	lines.append("--- %s: elements on the page over the message area" % label)
	if not loc:
		lines.append("(the message has no position)")
		return
	root = anchor
	for _ in range(60):
		parent = _step(root, "parent")
		if parent is None:
			break
		root = parent
		try:
			if root.role == _DOC:
				break
		except Exception:
			break
	x0, y0, x1, y1 = loc[0] - 30, loc[1] - up, loc[0] + loc[2] + 450, loc[1] + loc[3] + 20
	seen = found = 0
	for node, role in _dfs(root):
		yield
		seen += 1
		if seen > 20000:
			lines.append("... (page too large, stopped at %d elements)" % seen)
			break
		try:
			l = node.location
			if not l or l[2] <= 0 or l[3] <= 0:
				continue
			if l[0] + l[2] < x0 or l[0] > x1 or l[1] + l[3] < y0 or l[1] > y1:
				continue
			if role in (_DOC,):
				continue
		except Exception:
			continue
		found += 1
		if found > 120:
			lines.append("... (cut)")
			break
		lines.append(_snap(node, role))
	lines.append("(%d elements looked at, %d over the message)" % (seen, found))


# ---------------------------------------------------------------------------
# A Chrome that always behaves as if a mouse is attached (NVDA+Ctrl+Shift+C)
# ---------------------------------------------------------------------------

CHROME_FLAGS = ("--blink-settings=primaryHoverType=2,availableHoverTypes=2,"
	"primaryPointerType=4,availablePointerTypes=4")
SHORTCUT_NAME = "Chrome for Weaves.lnk"


def _chromeExe():
	import os
	for var, tail in (("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
			("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
			("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe")):
		base = os.environ.get(var)
		if base and os.path.isfile(os.path.join(base, tail)):
			return os.path.join(base, tail)
	try:
		import winreg
		for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
			try:
				with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
					path = winreg.QueryValue(k, None)
					if path and os.path.isfile(path):
						return path
			except OSError:
				continue
	except Exception:
		pass
	return None


def _desktopFolder():
	import os
	home = os.path.expanduser("~")
	for folder in (os.path.join(os.environ.get("OneDrive", home), "Desktop"), os.path.join(home, "Desktop")):
		if os.path.isdir(folder):
			return folder
	return None


def _makeChromeShortcut():
	"""Create 'Chrome for Weaves' on the Desktop. Returns (path, None) or (None, why)."""
	import os
	import subprocess
	exe = _chromeExe()
	if not exe:
		return None, "Google Chrome was not found on this computer"
	folder = _desktopFolder()
	if not folder:
		return None, "the Desktop folder was not found"
	path = os.path.join(folder, SHORTCUT_NAME)
	script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';"
		"$s.Arguments='%s';$s.WorkingDirectory='%s';$s.IconLocation='%s,0';$s.Save()") % (
		path.replace("'", "''"), exe.replace("'", "''"), CHROME_FLAGS, os.path.dirname(exe).replace("'", "''"),
		exe.replace("'", "''"))
	try:
		subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=30,
			creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
	except Exception as e:
		return None, "the shortcut could not be made (%s)" % type(e).__name__
	if not os.path.isfile(path):
		return None, "the shortcut could not be made"
	return path, None


# ---- Chrome started by other programs (links, other add-ons) ------------------
# Windows starts the default browser through a "command" stored for the user.
# The flag is put into the current user's copy of that command (no administrator
# rights) and taken out again with the same key.

_BACKUP_KEY = r"Software\WeavesShortcuts"


def _insertFlags(command):
	"""Put CHROME_FLAGS right after the program path in a command line."""
	command = command.strip()
	if command.startswith('"'):
		end = command.find('"', 1)
		end = end + 1 if end > 0 else len(command)
	else:
		end = command.find(" ")
		end = end if end > 0 else len(command)
	return command[:end] + " " + CHROME_FLAGS + command[end:]


def _browserProgId(reg):
	for scheme in ("https", "http"):
		try:
			with reg.OpenKey(reg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\%s\UserChoice" % scheme) as k:
				return reg.QueryValueEx(k, "ProgId")[0]
		except OSError:
			continue
	return None


def _commandNow(reg, progId):
	"""(command, set by this user?) as Windows will use it for this user."""
	sub = r"Software\Classes\%s\shell\open\command" % progId
	for root, mine in ((reg.HKEY_CURRENT_USER, True), (reg.HKEY_LOCAL_MACHINE, False)):
		try:
			with reg.OpenKey(root, sub) as k:
				return reg.QueryValueEx(k, None)[0], mine
		except OSError:
			continue
	return None, False


def _toggleLaunch(reg=None):
	"""Turn the setting on or off. Returns a sentence for the user."""
	if reg is None:
		import winreg as reg
	progId = _browserProgId(reg)
	if not progId or "chrome" not in progId.lower():
		return "Chrome is not the default browser on this computer, so nothing was changed"
	command, mine = _commandNow(reg, progId)
	if not command:
		return "Chrome's start command was not found, so nothing was changed"
	sub = r"Software\Classes\%s\shell\open\command" % progId
	if CHROME_FLAGS in command:
		# off: put back what was there before, or remove this user's copy
		try:
			with reg.OpenKey(reg.HKEY_CURRENT_USER, _BACKUP_KEY) as k:
				original = reg.QueryValueEx(k, "original_" + progId)[0]
		except OSError:
			original = None
		if original:
			with reg.OpenKey(reg.HKEY_CURRENT_USER, sub, 0, reg.KEY_SET_VALUE) as k:
				reg.SetValueEx(k, None, 0, reg.REG_SZ, original)
		else:
			for part in (sub, r"Software\Classes\%s\shell\open" % progId, r"Software\Classes\%s\shell" % progId,
					r"Software\Classes\%s" % progId):
				try:
					reg.DeleteKey(reg.HKEY_CURRENT_USER, part)
				except OSError:
					break
		return "Turned off. Chrome starts the way it did before. Close Chrome completely for it to take effect"
	# on
	with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, _BACKUP_KEY, 0, reg.KEY_SET_VALUE) as k:
		reg.SetValueEx(k, "original_" + progId, 0, reg.REG_SZ, command if mine else "")
	with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, sub, 0, reg.KEY_SET_VALUE) as k:
		reg.SetValueEx(k, None, 0, reg.REG_SZ, _insertFlags(command))
	return ("Turned on. Chrome now starts with the Weaves setting, also when another add-on opens it. "
		"Close Chrome completely, then open it as usual")


REPORT_FOLDER = "Weaves shortcuts logs"
REPORT_FILES = {"reply": "weaves-reply-report.txt", "reaction": "weaves-reaction-report.txt", "edit": "weaves-edit-report.txt"}


def _opt(name, default=False):
	"""One of the add-on's settings (NVDA settings, category Weaves shortcuts)."""
	try:
		import config
		return bool(config.conf["weavesShortcuts"][name])
	except Exception:
		return default


def _setOpt(name, value):
	try:
		import config
		config.conf["weavesShortcuts"][name] = bool(value)
	except Exception:
		log.debugWarning("weavesShortcuts: saving a setting failed", exc_info=True)


def _optText(name):
	try:
		import config
		return str(config.conf["weavesShortcuts"][name] or "")
	except Exception:
		return ""


def _setOptText(name, value):
	try:
		import config
		config.conf["weavesShortcuts"][name] = str(value)
	except Exception:
		log.debugWarning("weavesShortcuts: saving a setting failed", exc_info=True)


def _desktopFolders():
	import os
	import tempfile
	home = os.path.expanduser("~")
	return [os.path.join(os.environ.get("OneDrive", home), "Desktop"), os.path.join(home, "Desktop"),
		os.path.join(home, "Documents"), tempfile.gettempdir()]


def _reportsFolder(create=False):
	"""The add-on's own folder for reports, on the Desktop. It is only made when
	create is True, which only happens when the user turned on making reports."""
	import os
	for base in _desktopFolders():
		try:
			if not os.path.isdir(base):
				continue
			folder = os.path.join(base, REPORT_FOLDER)
			if create:
				os.makedirs(folder, exist_ok=True)
				return folder
			if os.path.isdir(folder):
				return folder
		except Exception:
			continue
	return None


NUMBERED_REPORTS = {"success": "successful", "panel": "reaction panel", "timelimit": "reactions time limit", "switch": "hover after switching windows", "manual": "hover report"}   # test aid: every one is kept


def _numberedPath(kind):
	"""weavesShortcuts logs/successful 1.txt, successful 2.txt, ... (the next free number)."""
	import os
	folder = _reportsFolder(True)
	if folder is None:
		return None
	n = 1
	while os.path.exists(os.path.join(folder, "%s %d.txt" % (NUMBERED_REPORTS[kind], n))):
		n += 1
	return os.path.join(folder, "%s %d.txt" % (NUMBERED_REPORTS[kind], n))


def _saveReport(lines, kind="reply", path=None):
	"""Always a fresh report: an older one is deleted first. Nothing goes to the
	clipboard. Returns the full path of the file, or None."""
	import os
	folder = _reportsFolder(True)
	if folder is None:
		return None
	if path is None:
		path = os.path.join(folder, REPORT_FILES.get(kind, "weaves-other-report.txt"))
	try:
		if os.path.exists(path) and kind not in NUMBERED_REPORTS:
			os.remove(path)
	except Exception:
		log.debugWarning("weavesShortcuts: removing the old report failed", exc_info=True)
	with open(path, "w", encoding="utf-8") as f:
		f.write("\n".join(str(l) for l in lines))
	return path


def _launchOn():
	"""Is Chrome set to start with the Weaves hover setting for this user?"""
	try:
		import winreg as reg
		progId = _browserProgId(reg)
		command, _mine = _commandNow(reg, progId)
		return bool(command) and CHROME_FLAGS in command
	except Exception:
		return False


_updating = [False]


def _checkForUpdate(manual=False):
	"""Looks for a newer release in the background. Nothing is said unless a newer
	version exists (or you asked: then the answer is spoken)."""
	if _updating[0]:
		return
	_updating[0] = True
	import os
	import threading
	from . import updater

	def work():
		found = None
		try:
			conf = updater.readConfig(os.path.dirname(__file__))
			if conf is None:
				if manual:
					wx.CallAfter(ui.message, "Updates are not set up in this copy of the add-on.")
			else:
				latest = updater.latestRelease(conf)
				if latest and updater.isNewer(latest[0], VERSION):
					found = (conf, latest)
				elif manual:
					wx.CallAfter(ui.message, "You have the newest version.")
		except Exception:
			log.debugWarning("weavesShortcuts: update check failed", exc_info=True)
			if manual:
				wx.CallAfter(ui.message, "Could not check for updates. Is the computer online?")
		_updating[0] = False
		if found:
			wx.CallAfter(_askUpdate, found[0], found[1], manual)

	threading.Thread(target=work, name="weavesShortcutsUpdate", daemon=True).start()


def _askUpdate(conf, latest, manual, waited=0):
	"""A new version exists: ask once, and only when you are not on the Weaves page."""
	try:
		if not manual and _onWeavesPage():
			if waited < 120:
				wx.CallLater(30000, _askUpdate, conf, latest, manual, waited + 1)
			return
		gui.mainFrame.prePopup()
		try:
			notes = (latest[2] or "").strip()[:600]
			dlg = wx.MessageDialog(gui.mainFrame,
				"Weaves Shortcuts %s is available (you have %s).\n\n%s\n\nInstall it now? NVDA will then ask to restart." % (
					latest[0].lstrip("v"), VERSION, notes),
				"Weaves shortcuts update", wx.YES_NO | wx.ICON_QUESTION)
			answer = dlg.ShowModal()
			dlg.Destroy()
		finally:
			gui.mainFrame.postPopup()
		if answer != wx.ID_YES:
			return
		import threading
		from . import updater

		def work():
			try:
				path = updater.download(conf, latest[1])
				wx.CallAfter(_installUpdate, path)
			except Exception:
				log.debugWarning("weavesShortcuts: update download failed", exc_info=True)
				wx.CallAfter(ui.message, "The update could not be downloaded.")

		ui.message("Downloading the update.")
		threading.Thread(target=work, name="weavesShortcutsDownload", daemon=True).start()
	except Exception:
		log.debugWarning("weavesShortcuts: update question failed", exc_info=True)


def _installUpdate(path):
	"""NVDA opens its own add-on installer for the downloaded file."""
	try:
		import os
		os.startfile(path)
	except Exception:
		log.debugWarning("weavesShortcuts: starting the installer failed", exc_info=True)
		ui.message("The update was downloaded but could not be started: %s" % path)


# The developer's Google Form: a report sent from the add-on arrives there (and by email).
REPORT_FORM = "https://docs.google.com/forms/d/e/1FAIpQLSdizYXJVa-KwK028Cr9HqfNk1nWoRQ2FEv3JryabZRf-9d7Mg/formResponse"
REPORT_FIELDS = {"name": "entry.765352552", "what": "entry.1743174945", "report": "entry.629124287"}
REPORT_MAX_CHARS = 45000


def _reportFiles():
	"""The reports in the logs folder, newest first: [(path, name, time)]."""
	import os
	folder = _reportsFolder(False)
	if not folder:
		return []
	found = []
	try:
		for n in os.listdir(folder):
			if n.lower().endswith(".txt"):
				path = os.path.join(folder, n)
				found.append((path, n, os.path.getmtime(path)))
	except Exception:
		log.debugWarning("weavesShortcuts: listing reports failed", exc_info=True)
	found.sort(key=lambda x: -x[2])
	return found


def _sendReport(name, what, report, then):
	"""Sends the form in the background; then(ok) is called on the main thread."""
	import threading
	import urllib.parse
	import urllib.request

	def work():
		ok = False
		try:
			text = report or ""
			if len(text) > REPORT_MAX_CHARS:
				text = text[:REPORT_MAX_CHARS] + "\n(the rest was cut off)"
			data = urllib.parse.urlencode({REPORT_FIELDS["name"]: name, REPORT_FIELDS["what"]: what,
				REPORT_FIELDS["report"]: text}).encode("utf-8")
			req = urllib.request.Request(REPORT_FORM, data=data, headers={"User-Agent": "weavesShortcuts"})
			with urllib.request.urlopen(req, timeout=30) as r:
				ok = 200 <= r.status < 400
		except Exception:
			log.debugWarning("weavesShortcuts: sending the report failed", exc_info=True)
		wx.CallAfter(then, ok)

	threading.Thread(target=work, name="weavesShortcutsReport", daemon=True).start()


class ReportDialog(wx.Dialog):
	"""Send a report to the developer: your name, what went wrong, and a report file."""

	def __init__(self, parent):
		super(ReportDialog, self).__init__(parent, title="Send a report to the developer")
		self.files = _reportFiles()
		sizer = wx.BoxSizer(wx.VERTICAL)
		helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.name = helper.addLabeledControl("Your &name:", wx.TextCtrl)
		self.name.SetValue(_optText("reportName"))
		self.what = helper.addLabeledControl("&What went wrong (what you pressed, on which message, what happened):",
			wx.TextCtrl, style=wx.TE_MULTILINE, size=(500, 120))
		choices = ["%s (%s)" % (n, time.strftime("%Y-%m-%d %H:%M", time.localtime(t))) for _p, n, t in self.files]
		choices.append("Do not add a report")
		self.which = helper.addLabeledControl("&Report to add (newest first):", wx.Choice, choices=choices)
		self.which.SetSelection(0)
		buttons = helper.addDialogDismissButtons(wx.OK | wx.CANCEL)
		self.FindWindowById(wx.ID_OK).SetLabel("&Send")
		self.Bind(wx.EVT_BUTTON, self.onSend, id=wx.ID_OK)
		sizer.Add(helper.sizer, border=10, flag=wx.ALL)
		self.SetSizer(sizer)
		sizer.Fit(self)
		self.CentreOnScreen()
		(self.what if self.name.GetValue() else self.name).SetFocus()
		del buttons

	def onSend(self, evt):
		name, what = self.name.GetValue().strip(), self.what.GetValue().strip()
		if not name or not what:
			gui.messageBox("Please write your name and what went wrong.", "Send a report", wx.OK | wx.ICON_INFORMATION, self)
			(self.what if name else self.name).SetFocus()
			return
		report = ""
		i = self.which.GetSelection()
		if 0 <= i < len(self.files):
			try:
				with open(self.files[i][0], encoding="utf-8", errors="replace") as f:
					report = f.read()
			except Exception:
				report = "(the report file could not be read)"
		_setOptText("reportName", name)
		self.EndModal(wx.ID_OK)
		ui.message("Sending the report.")

		def then(ok):
			ui.message("The report was sent to the developer. Thank you." if ok else
				"The report could not be sent. Is the computer online? Please try again later.")

		_sendReport(name, what, report, then)


def _openReportDialog(parent=None):
	try:
		dlg = ReportDialog(parent or gui.mainFrame)
		dlg.ShowModal()
		dlg.Destroy()
	except Exception:
		log.debugWarning("weavesShortcuts: report dialog failed", exc_info=True)


def _whatsNew():
	"""The 'What's new' text packed in by the publish script (whatsnew.txt)."""
	import os
	try:
		with open(os.path.join(os.path.dirname(__file__), "whatsnew.txt"), encoding="utf-8-sig") as f:
			return f.read().strip()
	except Exception:
		return ""


class WelcomeDialog(wx.Dialog):
	"""Shown once after the add-on was updated: what is new in this version."""

	def __init__(self, parent, text):
		super(WelcomeDialog, self).__init__(parent, title="Weaves Shortcuts %s: what's new" % VERSION)
		sizer = wx.BoxSizer(wx.VERTICAL)
		helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.text = helper.addLabeledControl("Weaves Shortcuts was updated to version %s. What's new:" % VERSION,
			wx.TextCtrl, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(520, 200))
		self.text.SetValue(text)
		row = guiHelper.ButtonHelper(wx.HORIZONTAL)
		helpBtn = row.addButton(self, label="Open the &help")
		helpBtn.Bind(wx.EVT_BUTTON, self.onHelp)
		ok = row.addButton(self, id=wx.ID_OK, label="&OK")
		helper.addItem(row)
		self.SetEscapeId(wx.ID_OK)
		ok.SetDefault()
		sizer.Add(helper.sizer, border=10, flag=wx.ALL)
		self.SetSizer(sizer)
		sizer.Fit(self)
		self.CentreOnScreen()
		self.text.SetFocus()

	def onHelp(self, evt):
		try:
			import os
			os.startfile(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "doc", "en", "readme.html"))
		except Exception:
			log.debugWarning("weavesShortcuts: opening the help failed", exc_info=True)


try:
	from gui import settingsDialogs as _sd
	_SettingsPanel = _sd.SettingsPanel
except Exception:
	_sd = None
	_SettingsPanel = None

if _SettingsPanel is not None:
	class WeavesSettingsPanel(_SettingsPanel):
		title = "Weaves shortcuts"

		def makeSettings(self, settingsSizer):
			helper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
			self.makeReports = helper.addItem(wx.CheckBox(self,
				label="Make a &report when a shortcut cannot do its job (saved in the Weaves shortcuts logs folder on the Desktop; open the folder yourself)"))
			self.makeReports.SetValue(_opt("makeReports"))
			self.chrome = helper.addItem(wx.CheckBox(self,
				label="Start &Chrome with the Weaves hover setting (needed on computers without a mouse)"))
			self.chrome.SetValue(_launchOn())
			self._chromeWas = self.chrome.GetValue()
			button = helper.addItem(wx.Button(self, label="Open the reports &folder now"))
			button.Bind(wx.EVT_BUTTON, self.onOpen)
			self.autoUpdate = helper.addItem(wx.CheckBox(self, label="Check for &updates automatically"))
			self.autoUpdate.SetValue(_opt("autoUpdate", True))
			check = helper.addItem(wx.Button(self, label="Check for updates &now"))
			check.Bind(wx.EVT_BUTTON, lambda evt: _checkForUpdate(True))
			send = helper.addItem(wx.Button(self, label="&Send a report to the developer..."))
			send.Bind(wx.EVT_BUTTON, lambda evt: _openReportDialog(self))

		def onOpen(self, evt):
			import os
			folder = _reportsFolder(False)
			if folder:
				os.startfile(folder)
			else:
				gui.messageBox("There is no reports folder yet. It is made when the first report is made.",
					"Weaves shortcuts")

		def onSave(self):
			_setOpt("makeReports", self.makeReports.GetValue())
			_setOpt("autoUpdate", self.autoUpdate.GetValue())
			if self.chrome.GetValue() != self._chromeWas:
				try:
					ui.message(_toggleLaunch())
				except Exception as e:
					ui.message("Could not change the Chrome setting (%s)" % type(e).__name__)


class SetupDialog(wx.Dialog):
	"""Shown once after installing: recommends the two settings."""

	def __init__(self, parent, chromeOn):
		super(SetupDialog, self).__init__(parent, title="Weaves shortcuts - recommended settings")
		main = wx.BoxSizer(wx.VERTICAL)
		main.Add(wx.StaticText(self, label=(
			"Weaves shortcuts works best with these two settings. Check the ones you want, "
			"then choose Turn on now. If you choose Not now, nothing is changed, even if a box is checked, and this window comes again next time unless you check Do not show this window again. "
			"You can change both later in NVDA settings, category Weaves shortcuts.")), 0, wx.ALL, 10)
		self.chrome = wx.CheckBox(self, label="Start &Chrome with the Weaves hover setting (needed on computers without a mouse; close and reopen Chrome afterwards)")
		self.reports = wx.CheckBox(self, label="Make a &report when a shortcut cannot do its job (saved in the folder Weaves shortcuts logs on your Desktop)")
		self.chrome.SetValue(not chromeOn)
		self.chrome.Enable(not chromeOn)
		self.reports.SetValue(True)
		main.Add(self.chrome, 0, wx.ALL, 6)
		main.Add(self.reports, 0, wx.ALL, 6)
		row = wx.BoxSizer(wx.HORIZONTAL)
		self.never = wx.CheckBox(self, label="&Do not show this window again")
		main.Add(self.never, 0, wx.ALL, 6)
		self.turnOn = wx.Button(self, wx.ID_OK, label="&Turn on now")
		self.notNow = wx.Button(self, wx.ID_CANCEL, label="&Not now")
		row.Add(self.turnOn, 0, wx.ALL, 6)
		row.Add(self.notNow, 0, wx.ALL, 6)
		main.Add(row, 0, wx.ALIGN_RIGHT)
		self.SetSizerAndFit(main)
		self.SetEscapeId(wx.ID_CANCEL)
		self.chrome.Bind(wx.EVT_CHECKBOX, self._update)
		self.reports.Bind(wx.EVT_CHECKBOX, self._update)
		self._update()
		self.turnOn.SetDefault()

	def _update(self, evt=None):
		# with nothing checked, Turn on now is shown but unavailable
		self.turnOn.Enable(self.chrome.GetValue() or self.reports.GetValue())


# ---------------------------------------------------------------------------
# Plugin
# ---------------------------------------------------------------------------

class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = "Weaves shortcuts"

	def __init__(self):
		super(GlobalPlugin, self).__init__()
		try:
			import config
			config.conf.spec["weavesShortcuts"] = {
				"makeReports": "boolean(default=False)",
				"setupAsked": "boolean(default=False)",
				"autoUpdate": "boolean(default=True)",
				"seenVersion": "string(default='')",
				"reportName": "string(default='')",
			}
		except Exception:
			log.debugWarning("weavesShortcuts: settings not available", exc_info=True)
		try:
			if _SettingsPanel is not None and WeavesSettingsPanel not in _sd.NVDASettingsDialog.categoryClasses:
				_sd.NVDASettingsDialog.categoryClasses.append(WeavesSettingsPanel)
		except Exception:
			log.debugWarning("weavesShortcuts: settings panel not added", exc_info=True)
		try:
			if _opt("autoUpdate", True):
				wx.CallLater(15000, _checkForUpdate)
				self._updateTimer = wx.CallLater(6 * 3600 * 1000, self._updateAgain)
		except Exception:
			log.debugWarning("weavesShortcuts: update check not scheduled", exc_info=True)
		try:
			wx.CallLater(8000, self._offerWelcome)
			wx.CallLater(6000, self._offerSetup)   # once after installing: recommend the two settings
		except Exception:
			log.debugWarning("weavesShortcuts: setup offer not scheduled", exc_info=True)
		self._holdLine = 0.0
		self._panelStart = 0.0
		self._kbDone = -1
		self._typedAt = 0.0
		self._roomTries = 0
		self._settled = None
		self._scrollTries = 0
		self._idleId = 0
		self._cancelTime = 0.0    # when the Cancel button of a reply / edit had the focus
		self._wantTail = False
		self._search = None
		self._cursor = None   # where the mouse was before we hovered
		self._caret = None    # where the browse-mode cursor was
		self._token = 0       # changes whenever a new shortcut starts
		self._muteMode = None
		self._tracking = None  # NVDA mouse tracking as it was, while the add-on works
		self._dismissed = False   # a covering pop-up was already closed for this shortcut
		self._trace = []          # what the reaction steps did (for the report when the panel is not found)
		self._escTime = 0.0       # when Escape was last pressed
		self._lineSaid = False    # the line under the cursor was told after leaving the message box
		self._escapeUntil = 0.0   # until when leaving the message box puts the cursor back on the message
		self._seenInBox = False
		self._watchId = 0
		self._muteUntil = 0.0
		self._kind = "reply"
		self._anchor = None   # the message we are working on
		self._focus = None    # where keyboard focus was before we pressed anything
		self._home = None     # where the mouse was
		self._panelField = None   # the emoji panel's search box, once found
		self._then = None     # what to do after a reaction was pressed (replacing an earlier one)
		self._park = None     # where the mouse rests (above the page)
		self._rect = None     # the page's area on the screen
		self._tries = 0

	def _updateAgain(self):
		if _opt("autoUpdate", True):
			_checkForUpdate()
		self._updateTimer = wx.CallLater(6 * 3600 * 1000, self._updateAgain)

	def _offerWelcome(self, waited=0):
		"""Once per version, after an update: say what is new. Never on the Weaves page
		(it would take the focus away from the chat); never on a first install (the
		setup window comes then)."""
		seen = _optText("seenVersion")
		if seen == VERSION:
			return
		if not seen and not _opt("setupAsked"):
			_setOptText("seenVersion", VERSION)   # a first install: nothing to compare with
			return
		try:
			onPage = _onWeavesPage()
		except Exception:
			onPage = False
		if onPage:
			if waited < 120:
				wx.CallLater(15000, self._offerWelcome, waited + 1)
			return
		text = _whatsNew()
		_setOptText("seenVersion", VERSION)
		if not text:
			return
		dlg = None
		try:
			gui.mainFrame.prePopup()
			dlg = WelcomeDialog(gui.mainFrame, text)
			dlg.ShowModal()
		except Exception:
			log.debugWarning("weavesShortcuts: welcome window failed", exc_info=True)
		finally:
			try:
				if dlg is not None:
					dlg.Destroy()
				gui.mainFrame.postPopup()
			except Exception:
				pass

	def _offerSetup(self, waited=0):
		if _opt("setupAsked"):
			return
		try:
			onPage = _onWeavesPage()
		except Exception:
			onPage = False
		if onPage:
			# never take the focus away from the chat (NVDA would put the cursor at the top of the page):
			# wait until the person is somewhere else
			if waited < 60:
				wx.CallLater(15000, self._offerSetup, waited + 1)
			return
		chromeOn = _launchOn()
		if chromeOn and _opt("makeReports"):
			_setOpt("setupAsked", True)
			return
		dlg = None
		try:
			gui.mainFrame.prePopup()
			dlg = SetupDialog(gui.mainFrame, chromeOn)
			result = dlg.ShowModal()
			wantChrome, wantReports, never = dlg.chrome.GetValue(), dlg.reports.GetValue(), dlg.never.GetValue()
		except Exception:
			log.debugWarning("weavesShortcuts: setup dialog failed", exc_info=True)
			return
		finally:
			try:
				if dlg is not None:
					dlg.Destroy()
				gui.mainFrame.postPopup()
			except Exception:
				pass
		if result != wx.ID_OK:
			if never:
				_setOpt("setupAsked", True)   # "Do not show this window again"
			return   # Not now: nothing is changed (the window comes again at the next start unless told not to)
		_setOpt("setupAsked", True)
		said = []
		if wantReports:
			_setOpt("makeReports", True)
			said.append("Reports are on.")
		if wantChrome and not chromeOn:
			try:
				said.append(_toggleLaunch())
			except Exception as e:
				said.append("Could not change the Chrome setting (%s)." % type(e).__name__)
		if said:
			ui.message(" ".join(said))

	def terminate(self):
		try:
			self._updateTimer.Stop()
		except Exception:
			pass
		try:
			if _SettingsPanel is not None:
				_sd.NVDASettingsDialog.categoryClasses.remove(WeavesSettingsPanel)
		except Exception:
			pass
		self._disarm(True)
		self._cancel()
		self._restoreNow()
		self._trackRestore()
		super(GlobalPlugin, self).terminate()

	# ---- keeping NVDA quiet while we press buttons ------------------------
	# "all": nothing about focus / menus / state changes is announced.
	# "buttons": only buttons and menu items are not announced, so that when
	# Weaves moves focus into the message box NVDA still tells you about it.
	# The quiet period always ends by itself.

	def _captionAway(self, anchor):
		"""Moves Live Caption off the message, silently: NVDA says nothing about it."""
		try:
			if not _captionWindows():
				return
			if _captionsAside(_locationOf(anchor)):
				self._mute("all", 0.8)
				try:
					import speech
					speech.cancelSpeech()
					for ms in (50, 200):
						wx.CallLater(ms, speech.cancelSpeech)
				except Exception:
					pass
		except Exception:
			log.debugWarning("weavesShortcuts: caption check failed", exc_info=True)

	def _mute(self, mode, seconds=MUTE_MAX_SECONDS):
		self._muteMode = mode
		self._muteUntil = time.time() + seconds

	def _muted(self, obj=None, menu=False):
		if time.time() >= self._muteUntil:
			return False
		if self._muteMode == "all" or menu:
			return True
		try:
			return obj is not None and obj.role in MUTE_ROLES
		except Exception:
			return False

	def getScript(self, gesture):
		try:
			ids = gesture.identifiers
			if "kb:escape" in ids:
				self._escTime = time.time()   # only noted: Escape itself is never touched
			elif ("kb:enter" in ids or "kb:space" in ids or "kb:numpadEnter" in ids) and self._isCancel(api.getFocusObject()):
				self._cancelByButton()
		except Exception:
			pass
		return super(GlobalPlugin, self).getScript(gesture)

	def _cancelByButton(self):
		"""The Cancel button of the reply / edit bar was pressed: what NVDA starts to
		read about the buttons beside the message box is cut off a few times, and
		the line is only read once the cursor is back on the message."""
		self._cancelTime = time.time()
		self._lineSaid = False
		self._holdLine = time.time() + 0.9
		for ms in (120, 300, 500, 750):
			wx.CallLater(ms, self._cutSpeech)

	def _cutSpeech(self):
		try:
			import speech
			speech.cancelSpeech()
		except Exception:
			pass

	COMPOSER_BUTTONS = re.compile(r"\s*(send|create poll|attach files?|emoji)\b", re.I)

	def _afterCancel(self):
		"""Within a moment of cancelling a reply / edit (Escape, or its Cancel button)."""
		return time.time() - max(self._escTime, self._cancelTime) < 2.0

	def _deadSend(self, obj):
		"""Cancelling puts the focus on the buttons beside the message box (Create poll,
		Send, ...): nothing to tell about that, NVDA goes on to read the message."""
		try:
			if not self._afterCancel():
				return False
			return (obj.role in CLICK_ROLES
				and self.COMPOSER_BUTTONS.match(obj.name or "") is not None)
		except Exception:
			return False

	def _isCancel(self, obj):
		try:
			if obj.role not in CLICK_ROLES:
				return False
			return re.search(r"cancel|\u2715|\u00d7", "%s %s" % (obj.name or "", obj.description or ""), re.I) is not None
		except Exception:
			return False

	def event_foreground(self, obj, nextHandler):
		nextHandler()
		# Coming back to Weaves from another window: if the mouse (or the add-on's
		# virtual pen) rests over the messages, Chrome shows their hover buttons again.
		# Move it just above the page, quietly, unless a shortcut is working right now.
		wx.CallLater(400, self._parkOnReturn)

	def _parkOnReturn(self):
		try:
			busy = self._token != 0 and self._settled != self._token
			if self._search is not None or busy or not _onWeavesPage():
				return
			doc = _documentOf(api.getFocusObject())
			rect = _locationOf(doc) if doc is not None else None
			if not rect:
				return
			cur = winUser.getCursorPos()
			self._muteUntil = max(self._muteUntil, time.time() + 0.8)
			if rect[0] <= cur[0] < rect[0] + rect[2] and rect[1] <= cur[1] < rect[1] + rect[3]:
				_restoreCursor(cur, _parkPoint(rect), rect)
			else:
				_penNeutral(rect)   # the pointer is already off the page; end the pen's hover too
			# and if Weaves still shows a message's buttons, the background clean-up closes them
			if self._anchor is not None:
				self._startIdleSweep()
			if _opt("makeReports"):
				wx.CallLater(1200, self._checkAfterSwitch)
		except Exception:
			log.debugWarning("weavesShortcuts: parking the mouse failed", exc_info=True)

	def _checkAfterSwitch(self, manual=False):
		"""Test aid (only with reports on): after coming back to the Weaves window, if
		some message's hover buttons are showing, save a report that says which message,
		where the mouse and the pen are, and where the focus and the browse cursor are.
		That tells whether the page shows them because of the pointer or of the focus."""
		if self._search is not None or not _onWeavesPage():
			if manual:
				ui.message("Go to the Weaves page first, then press it again." if self._search is None else
					"A shortcut is still working. Try again in a moment.")
			return
		try:
			doc = _documentOf(api.getFocusObject())
		except Exception:
			doc = None
		if doc is None:
			return
		hits = []

		def look():
			n = 0
			for node, role in _dfs(doc):
				yield
				n += 1
				if n > 6000:
					break
				if role in CLICK_ROLES:
					text = _lightName(node)
					if text and re.search(r"more.?react", text, re.I):
						loc = _locationOf(node)
						if loc:
							hits.append((node, loc))

		def done(_r):
			self._search = None
			if not hits and not manual:
				return
			lines = [("Reason: you asked for this report; hover buttons were showing on %d message(s)" if manual else
				"Reason: after coming back to the Weaves window, hover buttons were showing on %d message(s)") % len(hits),
				"add-on version: %s (%s)" % (VERSION, BUILD), "report made at: %s" % time.strftime("%Y-%m-%d %H:%M:%S")]
			try:
				lines.append("mouse: %s; virtual pen: %s (inside the page: %s)" % (winUser.getCursorPos(),
					"used" if _noMouse() and not _pen["failed"] else "not used", _pen.get("inside")))
			except Exception:
				pass
			try:
				f = api.getFocusObject()
				lines.append("focus: %s %r loc=%s" % (f.role, (f.name or "")[:60], _locationOf(f)))
			except Exception:
				pass
			try:
				import textInfos
				ti = api.getFocusObject().treeInterceptor
				obj = ti.makeTextInfo(textInfos.POSITION_CARET).NVDAObjectAtStart if ti else None
				lines.append("browse cursor on: %s %r loc=%s" % (obj.role, (obj.name or "")[:60], _locationOf(obj)) if obj else "browse cursor: none")
			except Exception:
				lines.append("browse cursor: unknown")
			for node, loc in hits[:6]:
				row = node
				for _ in range(6):
					row = _step(row, "parent")
					if row is None:
						break
				words = ""
				try:
					words = " | ".join((_lightName(k) or "")[:40] for k in _kids(row, False))[:300] if row is not None else ""
				except Exception:
					pass
				lines.append("buttons at %s; message: %s" % (loc, words))
				if manual:
					# the classes on the way up: they tell why the page shows the buttons
					up, chain = node, []
					for _ in range(6):
						up = _step(up, "parent")
						if up is None:
							break
						chain.append(_classOf(up)[:120])
					lines.append("  classes above the buttons: " + " / ".join(chain))
			try:
				fg = api.getForegroundObject()
				lines.append("window in front: %r" % (fg.name if fg is not None else None))
			except Exception:
				pass
			if manual and hits:
				try:
					lines += _facts(_step(hits[0][0], "parent") or hits[0][0])
				except Exception:
					lines.append("(the page facts could not be collected)")
			kind = "manual" if manual else "switch"
			path = None
			try:
				path = _saveReport(lines, kind, _numberedPath(kind))
			except Exception:
				log.debugWarning("weavesShortcuts: hover report failed", exc_info=True)
			if manual:
				if path:
					import os
					ui.message("Report saved as %s, in the folder Weaves shortcuts logs on your Desktop. Hover buttons were showing on %d message%s." % (
						os.path.splitext(os.path.basename(path))[0], len(hits), "" if len(hits) == 1 else "s"))
				else:
					ui.message("The report could not be saved.")

		self._run(look(), done, 6.0)

	def event_gainFocus(self, obj, nextHandler):
		if self._isCancel(obj):
			self._cancelTime = time.time()   # the next focus change comes from cancelling
		if not self._muted(obj) and not self._deadSend(obj):
			nextHandler()

	def event_focusEntered(self, obj, nextHandler):
		if not self._muted(obj) and not self._afterCancel():
			nextHandler()

	def event_stateChange(self, obj, nextHandler):
		if not self._muted(obj):
			nextHandler()

	def _quiet(self):
		return time.time() < self._muteUntil and self._muteMode == "all"

	def event_typedCharacter(self, obj, nextHandler, ch=None):
		if not self._quiet():
			nextHandler()

	def event_caret(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_textChange(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_valueChange(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_nameChange(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_liveRegionChange(self, obj, nextHandler, *args, **kw):
		if not self._quiet():
			nextHandler()

	def event_selection(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_alert(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_selectionAdd(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_selectionRemove(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_selectionWithin(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_descriptionChange(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_activeDescendantChange(self, obj, nextHandler, *args, **kw):
		if not self._quiet():
			nextHandler()

	def event_show(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()

	def event_hide(self, obj, nextHandler):
		if not self._quiet():
			nextHandler()


	def event_menuStart(self, obj, nextHandler):
		if not self._muted(obj, menu=True):
			nextHandler()

	def event_menuEnd(self, obj, nextHandler):
		if not self._muted(obj, menu=True):
			nextHandler()

	# ---- plumbing --------------------------------------------------------

	def _cancel(self):
		self._dismissed = False
		self._disarm(True)
		self._token += 1
		self._tries = 0
		self._muteUntil = 0.0
		if self._search is not None:
			self._search.cancel()
			self._search = None

	def _later(self, ms, token, fn, *args):
		wx.CallLater(ms, self._guarded, token, fn, args)

	KEEP_RUNNING = ("_restoreNow", "_focusBack", "_caretBack", "_sweep", "_later_watch", "_trackRestore")

	WAIT_FOR_PAGE_MS = 120000

	def _guarded(self, token, fn, args, waited=0):
		if token != self._token:
			return
		if getattr(fn, "__name__", "") not in self.KEEP_RUNNING and not _onWeavesPage():
			if waited < self.WAIT_FOR_PAGE_MS:
				if waited == 0:
					try:
						self._trace.append("waiting: the page check says this is not the Weaves page (foreground title %r, focus app %r)" % (
							api.getForegroundObject().name, api.getFocusObject().appModule.appName))
					except Exception:
						self._trace.append("waiting: the page check failed")
				# you are in another window (the dialer, say): nothing is clicked or typed there.
				# The work goes on by itself when you come back to the Weaves page.
				wx.CallLater(500, self._guarded, token, fn, args, waited + 500)
				return
			# you went to another window (the dialer, say): never click or type there
			self._token += 1
			self._muteUntil = 0.0
			self._search = None
			self._trackRestore()
			try:
				self._restoreNow()
			except Exception:
				pass
			ui.message("Stopped: you left the Weaves page.")
			return
		try:
			fn(*args)
		except Exception as e:
			log.error("weavesShortcuts: step failed", exc_info=True)
			try:
				self._closePopup()
				self._failed(token, "Something went wrong (%s). Please try again." % type(e).__name__)
			except Exception:
				pass

	def _run(self, gen, done, timeout=SEARCH_TIMEOUT):
		if self._search is not None:
			self._search.cancel()
		self._search = _Search(gen, done, timeout)
		self._search.start()

	def _restoreNow(self):
		old, self._cursor = self._cursor, None
		if old:
			_restoreCursor(old, self._park, self._rect)
		wx.CallLater(700, self._trackRestore)

	def _arm(self):
		"""After Reply or Edit: when you leave the message box (Escape to browse mode,
		or cancelling the reply), put the browse cursor back on the message instead of
		leaving it at the end of the page. Escape itself is never touched."""
		self._lineSaid = False
		self._escapeUntil = time.time() + WATCH_SECONDS
		self._seenInBox = False
		self._watchId += 1
		self._later_watch(self._watchId)

	def _later_watch(self, wid):
		wx.CallLater(WATCH_MS, self._watch, wid)

	def _disarm(self, force=False):
		self._watchId += 1
		self._escapeUntil = 0.0

	def _watch(self, wid):
		if wid != self._watchId or time.time() >= self._escapeUntil:
			return
		try:
			if self._watchOnce():
				return
		except Exception:
			log.debugWarning("weavesShortcuts: watching the message box failed", exc_info=True)
		self._later_watch(wid)

	def _watchOnce(self):
		"""True when the message box was left (and the cursor is being put back)."""
		obj = api.getFocusObject()
		ti = obj.treeInterceptor if obj is not None else None
		inBox = obj is not None and obj.role in FIELD_ROLES
		focusMode = bool(ti is not None and getattr(ti, "passThrough", False))
		if inBox or focusMode:
			self._seenInBox = True
			return False
		if not self._seenInBox or not self._caret:
			return False
		self._seenInBox = False
		self._escapeUntil = 0.0
		for ms in (200, 600, 1300):
			wx.CallLater(ms, self._caretBack, True)
		return True

	def _sayLine(self, ti):
		"""After leaving the message box: tell the line the cursor is on (once)."""
		if self._lineSaid or time.time() < self._holdLine:
			return
		self._lineSaid = True
		try:
			info = ti.makeTextInfo(textInfos.POSITION_CARET)
			info.expand(textInfos.UNIT_LINE)
			text = (info.text or "").strip()
			if text:
				ui.message(text)
		except Exception:
			log.debugWarning("weavesShortcuts: saying the line failed", exc_info=True)

	def _caretBack(self, force=False):
		"""The page rebuilds the message when the hover buttons go away, which
		can throw the browse-mode cursor to the start of the message. Put it
		back, unless the user has moved somewhere else. force: the cursor was
		thrown far away (Escape out of the message box)."""
		saved = self._caret
		if not saved:
			return
		ti, bookmark = saved
		try:
			if getattr(ti, "passThrough", False) or api.getFocusObject().treeInterceptor is not ti:
				return
			now = ti.makeTextInfo(textInfos.POSITION_CARET).bookmark
			a, b = _offsetOf(now), _offsetOf(bookmark)
			if a is not None and b is not None and (a == b or (abs(a - b) > JUMP_RANGE and not force)):
				if force:
					self._sayLine(ti)
				return
			ti.selection = ti.makeTextInfo(bookmark)
			if force:
				self._sayLine(ti)
		except Exception:
			log.debugWarning("weavesShortcuts: putting the cursor back failed", exc_info=True)

	def _finish(self, token, putCursorBack):
		"""Everything is done: mouse back, and (unless focus moved to the message
		box on purpose) the browse-mode cursor back."""
		self._later(RESTORE_DELAY_MS, token, self._restoreNow)
		self._muteUntil = time.time() + (2.6 if putCursorBack else 2.0)
		self._later(450, token, self._focusBack)
		if putCursorBack:
			self._later(700, token, self._caretBack)
			self._later(1500, token, self._caretBack)
		self._later(SWEEP_DELAY_MS, token, self._sweep, token, 1)
		self._startIdleSweep()

	def _startIdleSweep(self):
		self._settled = self._token
		self._idleId += 1
		wx.CallLater(IDLE_SWEEP_MS, self._idleSweep, self._idleId, 1)

	def _idleSweep(self, sid, n):
		"""In the background, for a while after a shortcut: if Weaves left its hover
		buttons or its menu on the screen, close them at once (quietly)."""
		if sid != self._idleId or n > IDLE_SWEEPS or self._anchor is None:
			return
		def again():
			wx.CallLater(IDLE_SWEEP_MS, self._idleSweep, sid, n + 1)
		if self._search is not None or time.time() < self._muteUntil or not _onWeavesPage():
			again()
			return
		anchor = self._anchor
		out = []

		def done(_result):
			self._search = None
			if sid != self._idleId:
				return
			try:
				toolbar, menu = _leftovers(out)
				if toolbar or menu:
					self._muteUntil = max(self._muteUntil, time.time() + 1.2)
					if menu:
						self._closePopup()
					if toolbar and self._home:
						_restoreCursor(self._home, self._park, self._rect)   # the pointer leaves; the focus is never touched
			except Exception:
				log.debugWarning("weavesShortcuts: background cleanup failed", exc_info=True)
			again()

		self._run(_sweepScan(anchor, out), done, 4.0)

	WATCHDOG_MS = 40000

	def _watchdog(self, token):
		"""A shortcut that neither finished nor failed after a long time is stopped
		and reported, so that it never just stays silent."""
		if token != self._token or self._settled == token:
			return
		try:
			away = not _onWeavesPage()
		except Exception:
			away = False
		if away:
			# you are in another window: the shortcut is waiting for you, not stuck
			wx.CallLater(10000, self._watchdog, token)
			return
		self._wantTail = True
		try:
			self._trace.append("watchdog: stopped after %d s; a search was running: %s" % (self.WATCHDOG_MS // 1000, self._search is not None))
		except Exception:
			pass
		self._closePopup()
		self._cancel()
		token = self._token
		self._failed(token, "This is taking too long and was stopped. Please try again.")

	def _failed(self, token, text):
		self._settled = token
		if _opt("makeReports") and self._anchor is not None and text not in (EXPIRED, NOT_OWN):
			ui.message(text)
			try:
				self._autoReport(token, text)
			except Exception:
				log.error("weavesShortcuts: making the report failed", exc_info=True)
				try:
					path = _saveReport(["Reason: %s" % text, "(the report itself failed, see the NVDA log)"], self._kind)
					ui.message("A short report was saved in the folder %s on your Desktop." % REPORT_FOLDER if path
						else "The report could not be saved.")
				except Exception:
					ui.message("The report could not be saved.")
				self._finish(token, True)
			return
		self._finish(token, True)
		ui.message(text)

	def _reportTarget(self, reason):
		"""(kind, path) for the report of a failed shortcut. Reactions keep every report
		under a name that tells why it failed (test aid)."""
		if self._kind == "reaction":
			low = reason.lower()
			if "too long" in low:
				kind = "timelimit"
			elif "panel" in low or "search box" in low:
				kind = "panel"
			else:
				kind = None
			if kind:
				try:
					return kind, _numberedPath(kind)
				except Exception:
					pass
		return self._kind, None

	def _autoReport(self, token, reason):
		"""The user turned reports on: look at the page now and save a fresh report."""
		anchor = self._anchor
		kind, target = self._reportTarget(reason)
		lines = ["Reason: %s" % reason]
		try:
			lines += _facts(anchor)
		except Exception:
			lines.append("(the facts could not be collected)")
		lines += list(self._trace)
		try:
			_saveReport(lines + ["(first save: the page was not searched further yet)"], kind, target)   # a report exists even if the rest fails
		except Exception:
			log.debugWarning("weavesShortcuts: first report save failed", exc_info=True)

		def saved(_r=None):
			self._search = None
			try:
				path = _saveReport(lines, kind, target)
			except Exception:
				path = None
				log.debugWarning("weavesShortcuts: saving the report failed", exc_info=True)
			self._finish(token, True)
			if path:
				ui.message("A report was saved in the folder %s on your Desktop." % REPORT_FOLDER)
			else:
				ui.message("The report could not be saved.")

		def tail(_r=None):
			if self._wantTail:
				self._wantTail = False
				lines.append("--- the end of the page")
				self._run(_tailGen(anchor, lines), saved, 8.0)
			else:
				saved()

		def near(_r=None):
			self._run(_nearGen(anchor, lines, "elements on the page over the message area"), tail, 8.0)

		self._run(_reportGen(anchor, lines), near, 8.0)

	def _focusBack(self):
		"""Pressing a hover button moves keyboard focus onto it, and Weaves keeps
		its hover buttons showing while focus is still inside the message. Put
		the focus back where it was, unless it is in the message box (reply and
		edit move it there on purpose)."""
		saved = self._focus
		if saved is None:
			return
		try:
			current = api.getFocusObject()
			if current is saved or current.role not in MUTE_ROLES:
				return
			saved.setFocus()
		except Exception:
			log.debugWarning("weavesShortcuts: putting the focus back failed", exc_info=True)

	def _sweep(self, token, attempt):
		"""Look for what may have been left open under the message (Weaves' hover
		buttons or its More actions menu, whoever caused it) and close it, quietly."""
		anchor = self._anchor
		if anchor is None:
			return
		out = []

		def done(_result):
			self._search = None
			toolbar, menu = _leftovers(out)
			if not toolbar and not menu:
				return
			self._muteUntil = max(self._muteUntil, time.time() + 1.5)
			if menu:
				self._closePopup()
			if toolbar:
				self._focusBack()
				if self._home:
					_restoreCursor(self._home, self._park, self._rect)
			if attempt < 2:
				self._later(700, token, self._sweep, token, attempt + 1)

		self._run(_sweepScan(anchor, out), done, 5.0)

	def _say(self, token, text):
		"""Say something shortly after the page has reacted to our click."""
		self._later(ANNOUNCE_DELAY_MS, token, ui.message, text)

	def _ok(self, text):
		if ANNOUNCE_SUCCESS:
			ui.message(text)

	def _closePopup(self):
		_pressEscape()
		wx.CallLater(180, _pressEscape)   # the first one may only clear the search box

	def _begin(self, gesture, onReady):
		if not _onWeavesPage():
			gesture.send()
			return
		_maskAlt()  # never let the key reach Chrome
		self._cancel()
		self._scrollTries = 0
		self._roomTries = 0
		self._idleId += 1   # a shortcut is starting: the background cleanup waits
		self._settled = None
		if self.WATCHDOG_MS:
			wx.CallLater(self.WATCHDOG_MS, self._watchdog, self._token)
		token = self._token
		self._caret = _saveCaret()
		self._focus = api.getFocusObject()
		anchor = _getAnchor()
		self._anchor = anchor
		try:
			onDocument = (anchor is None or anchor.role == _DOC or anchor.role in FIELD_ROLES
				or _locationOf(anchor) is None)   # not a message: the document, a text box, a stale object
		except Exception:
			onDocument = True
		if not onDocument:
			self._captionAway(anchor)
		if onDocument:
			self._settled = token   # nothing more will happen: no "taking too long" later
			ui.message(
				"No message under the cursor. If this keeps happening, the browser's "
				"accessibility may be off: open chrome colon slash slash accessibility "
				"and turn on native accessibility and web accessibility."
			)
			return

		def resolved(node):
			self._search = None
			found = node if node is not None else anchor
			self._anchor = found
			onReady(token, found)

		self._run(_resolveMessage(anchor), resolved, 3.0)

	def _missing(self, token, anchor, redo, message):
		"""The buttons were not found. Older messages need the page to finish
		scrolling and the mouse to enter them again, so: mouse out, scroll to the
		message, mouse in, look again. Only after that is it a failure."""
		if self._tries >= RETRIES + (2 if _noMouse() else 0):
			if message.startswith("Could not find the"):
				message += NARROW_HINT
			self._failed(token, message)
			return
		self._tries += 1
		if self._park:
			try:
				winUser.setCursorPos(*self._park)
				_jiggle()
				_penMove(self._park, leave=True)
			except Exception:
				pass
		try:
			anchor.scrollIntoView()
		except Exception:
			pass
		gap = SLOW_GAPS_MS[min(self._tries - 1, len(SLOW_GAPS_MS) - 1)] if _noMouse() else RETRY_GAP_MS
		self._later(gap + SCROLL_SETTLE_MS, token, self._hoverThen, token, anchor, redo, self._muteMode or "all", True)

	def _trackOff(self):
		"""NVDA's mouse tracking would read whatever is under the pointer while it
		moves over the page: switch it off during the work, always switch it back."""
		try:
			import config
			if self._tracking is None:
				self._tracking = bool(config.conf["mouse"]["enableMouseTracking"])
				config.conf["mouse"]["enableMouseTracking"] = False
			wx.CallLater(int(MUTE_MAX_SECONDS * 1000) + 1500, self._trackRestore)
		except Exception:
			self._tracking = None

	def _trackRestore(self):
		if self._tracking is None:
			return
		value, self._tracking = self._tracking, None
		try:
			import config
			config.conf["mouse"]["enableMouseTracking"] = value
		except Exception:
			pass

	def _hoverThen(self, token, anchor, fn, mode, settled=False):
		self._mute(mode)
		self._trackOff()
		if not settled and _pointOf(anchor) is None:
			# not visible in the list (an older message): scroll, let the page settle
			try:
				anchor.scrollIntoView()
			except Exception:
				pass
			self._scrollTries += 1
			# very old messages are far away: look again after each scroll before giving up
			self._later(SCROLL_SETTLE_MS * self._scrollTries, token, self._hoverThen, token, anchor, fn, mode,
				self._scrollTries >= 3)
			return
		if self._roomTries < 3 and _roomShort(anchor):
			# the hover buttons would be cut off at the top edge of the list: scroll the list a little
			self._roomTries += 1
			if _scrollRoom(anchor, self._roomTries):
				self._later(SCROLL_SETTLE_MS, token, self._hoverThen, token, anchor, fn, mode, settled)
				return
		if self._rect is None or not settled:
			self._rect = _docRect(anchor)
			self._park = _parkPoint(self._rect)
		old = _hover(anchor, self._tries)
		if old is None:
			closer = _LAST.get("dismiss")
			if AUTO_DISMISS_POPUP and closer is not None and not self._dismissed:
				self._dismissed = True   # once per shortcut
				_activate(closer)
				self._later(500, token, self._hoverThen, token, anchor, fn, mode, True)
				return
			self._muteUntil = 0.0
			self._trackRestore()
			self._failed(token, _LAST["covered"] or "This message is not visible on the screen")
			return
		if self._cursor is None:
			self._cursor = old
			self._home = old
		self._later(HOVER_DELAY_MS + (150 if _noMouse() else 0), token, fn)

	# ---- Alt+R : reply ---------------------------------------------------

	@scriptHandler.script(description="Reply to the message under the cursor", gesture="kb:alt+r")
	def script_reply(self, gesture):
		self._kind = "reply"
		def ready(token, anchor):
			def got(own):
				self._search = None
				if own:
					text = "Replying to your own message"
				else:
					who = _senderOf(anchor)
					text = "Replying to %s" % who if who else "Replying to message"
				self._hoverThen(token, anchor, lambda: self._doReply(token, anchor, text), "buttons")
			self._run(_ownership(anchor), got, 3.0)
		self._begin(gesture, ready)

	def _doReply(self, token, anchor, text):
		pattern, prefer = PATTERNS["reply"], PREFER["reply"]
		out = []

		def done(_result):
			self._search = None
			hit = _pick(out, pattern, prefer, CLICK_ROLES)
			if hit is None:
				# no button is called "Reply": look for it by its place in the hover bar
				def byPlace(bar):
					self._search = None
					node = bar["reply"] if bar else None
					if node is not None and _activate(node):
						self._afterPress(token, text, False)
					else:
						self._missing(token, anchor, lambda: self._doReply(token, anchor, text),
							"Could not find the reply button for this message.")
				self._run(_hoverBar(anchor), byPlace, 4.0)
				return
			if _activate(hit.node):
				self._afterPress(token, text, False)
			else:
				self._missing(token, anchor, lambda: self._doReply(token, anchor, text), "Could not press the reply button.")

		self._run(
			_collectNearby(anchor, out, lambda c: _pick(c, pattern, prefer, CLICK_ROLES) is not None),
			done,
		)

	# ---- Alt+E : edit (own messages only) --------------------------------

	@scriptHandler.script(description="Edit your own message under the cursor", gesture="kb:alt+e")
	def script_edit(self, gesture):
		self._kind = "edit"
		self._trace = []
		def ready(token, anchor):
			def got(own):
				self._search = None
				if self._trace is not None:
					self._trace.append("edit: the message is %s" % {True: "yours", False: "someone else's", None: "not known to be yours or someone else's"}.get(own))
				if own is False:
					# someone else's message: say so, touch nothing on the page, and end here.
					# Said a moment later, so that nothing that happens as the keys are let go
					# (or the caption window being moved) can cut it off.
					self._settled = token
					self._muteUntil = 0.0
					wx.CallLater(350, ui.message, NOT_OWN)
					return
				self._hoverThen(token, anchor, lambda: self._doEdit(token, anchor, own), "buttons")
			self._run(_ownership(anchor), got, 3.0)
		self._begin(gesture, ready)

	def _editPressed(self, token):
		self._afterPress(token, "Editing your message", True)

	def _afterPress(self, token, text, inRow):
		"""Reply and Edit move the focus into the message box. Wait for that (the page
		can be slow), never put the focus back over it, and if the page did not do it,
		do it ourselves. Then say the sentence."""
		self._settled = token   # the button was pressed: the time limit no longer applies
		self._later(RESTORE_DELAY_MS, token, self._restoreNow)
		self._arm()
		self._muteUntil = time.time() + 3.5
		self._later(SWEEP_DELAY_MS, token, self._sweep, token, 1)
		self._startIdleSweep()
		self._later(150, token, self._waitComposer, token, text, inRow, 0)

	def _focusMode(self):
		"""NVDA stays in browse mode when the page moves the focus by itself here: then
		typing does nothing until you press Tab. Switch to focus mode, as NVDA would
		for a mouse click, and let Escape leave it again (it is NVDA's own Escape)."""
		try:
			obj = api.getFocusObject()
			ti = obj.treeInterceptor if obj is not None else None
			if ti is None or getattr(ti, "passThrough", False) or obj.role not in FIELD_ROLES:
				return
			ti.passThrough = True
			try:
				import browseMode
				browseMode.reportPassThrough(ti)
			except Exception:
				pass
		except Exception:
			log.debugWarning("weavesShortcuts: switching to focus mode failed", exc_info=True)

	def _waitComposer(self, token, text, inRow, n):
		try:
			cur = api.getFocusObject()
			ok = cur is not None and cur.role in FIELD_ROLES
		except Exception:
			ok = False
		if ok:
			self._focusMode()
			ui.message(text)
			return
		if n < 8:
			self._later(150, token, self._waitComposer, token, text, inRow, n + 1)
			return

		def got(node):
			self._search = None
			if node is not None:
				try:
					node.setFocus()
				except Exception:
					log.debugWarning("weavesShortcuts: focusing the message box failed", exc_info=True)
			self._later(120, token, self._focusMode)
			self._later(150, token, ui.message, text)
		self._run(_findComposer(self._anchor, inRow), got, 4.0)

	def _doEdit(self, token, anchor, own):
		edit, more = PATTERNS["edit"], PATTERNS["more"]
		out = []

		def stop(c):
			return (_pick(c, edit, None, CLICK_ROLES) is not None
				or _pick(c, more, PREFER["more"], CLICK_ROLES) is not None)

		def done(_result):
			self._search = None
			hit = _pick(out, edit, None, CLICK_ROLES)
			try:
				self._trace.append("edit try %d: %d buttons near the message; edit button %s; menu button %s" % (
					self._tries, len(out), "found" if hit is not None else "not found",
					"found" if _pick(out, more, PREFER["more"], CLICK_ROLES) is not None else "not found"))
			except Exception:
				pass
			if hit is not None:
				if _activate(hit.node):
					self._editPressed(token)
				else:
					self._missing(token, anchor, lambda: self._doEdit(token, anchor, own), "Could not press the edit button.")
				return
			# Edit lives in the "more actions" menu
			opener = _pick(out, more, PREFER["more"], CLICK_ROLES)

			def open_(node):
				live = node is not None
				if live:
					try:
						# a hover bar that is no longer drawn leaves dead objects: no name, no place
						live = bool(_lightName(node)) and _locationOf(node) is not None
					except Exception:
						live = False
					if not live:
						self._trace.append("try %d: the opener found is not on the page any more (no name or place); looking again" % self._tries)
				if node is None or not live:
					self._missing(token, anchor, lambda: self._doEdit(token, anchor, own),
						"Could not find the menu button of this message.")
				elif not _activate(node):
					self._missing(token, anchor, lambda: self._doEdit(token, anchor, own), "Could not open the menu of this message.")
				else:
					self._later(MENU_DELAY_MS, token, self._editFromMenu, token, anchor, own, 1)

			if opener is not None:
				open_(opener.node)
			else:
				def byPlace(bar):
					self._search = None
					open_(bar["more"] if bar else None)
				self._run(_hoverBar(anchor), byPlace, 4.0)

		self._run(_collectNearby(anchor, out, stop), done)

	def _editFromMenu(self, token, anchor, own, attempt):
		out = []
		watch = _MenuWatch()

		def done(node):
			self._search = None
			if node is not None:
				if _activate(node):
					self._editPressed(token)
				else:
					self._closePopup()
					self._failed(token, "Could not press Edit.")
				return
			if watch.copySeen:
				# the menu is open and has Copy, but no Edit
				self._closePopup()
				self._failed(token, EXPIRED if own else NOT_OWN)
				return
			if attempt < 3:
				# the menu may simply not have appeared yet
				self._later(MENU_DELAY_MS, token, self._editFromMenu, token, anchor, own, attempt + 1)
				return
			self._closePopup()
			self._failed(token, "Could not find Edit in the menu of this message.")

		self._run(_findInPopup(anchor, out, watch, None), done, POPUP_TIMEOUT)

	# ---- Alt+D : reactions list -----------------------------------------

	@scriptHandler.script(description="Open the reactions list for the message under the cursor", gesture="kb:alt+d")
	def script_react(self, gesture):
		self._kind = "reaction"
		def ready(token, anchor):
			wx.CallAfter(self._reactionDialog, token, anchor)
		self._begin(gesture, ready)

	def _reactionDialog(self, token, anchor):
		spec = _chooseReaction()
		if spec is None:
			return
		# let the browser window take focus back before hovering
		self._later(120, token, self._hoverThen, token, anchor, lambda: self._beginReaction(token, spec, anchor), "all")

	def _beginReaction(self, token, spec, anchor):
		"""A message holds one reaction of yours: if you already reacted with
		another emoji, that one is taken off first (pressing an emoji you already
		gave removes it), then the new one is added."""
		chips = []

		def done(_result):
			self._search = None
			old = _myReaction(anchor, chips)
			if old is not None and _charOfSpec(old) and _charOfSpec(old).replace("\ufe0f", "") != (_charOfSpec(spec) or "").replace("\ufe0f", ""):
				def addNew():
					self._later(450, token, self._hoverThen, token, anchor, lambda: self._doReaction(token, spec, anchor), "all", True)
				self._doReaction(token, old, anchor, addNew)
			else:
				self._doReaction(token, spec, anchor)

		self._run(_collectNearby(anchor, chips, None, CLICK_ROLES, 400, 60, 4), done)

	def _reacted(self, token, label):
		then, self._then = self._then, None
		if then is not None:
			then()
		else:
			ui.message("You reacted with %s." % label)
			self._finish(token, True)

	def _saveSuccess(self, label):
		"""Test aid: with reports on, a reaction that worked also leaves a short report."""
		try:
			if not _opt("makeReports") or self._anchor is None:
				return
			lines = ["Reason: the reaction %s worked" % label]
			try:
				lines += _facts(self._anchor)
			except Exception:
				lines.append("(the facts could not be collected)")
			lines += list(self._trace)
			_saveReport(lines, "success", _numberedPath("success"))
		except Exception:
			log.debugWarning("weavesShortcuts: success report failed", exc_info=True)

	def _doReaction(self, token, spec, anchor, then=None):
		self._then = then
		self._panelField = None
		self._kbDone = -1
		if self._tries == 0:
			self._trace = []
		if _ensureFocus(anchor):
			self._trace.append("try %d: the page had lost the keyboard focus; it was given back" % self._tries)
		label, quick, qprefer = spec[0], spec[1], spec[2]
		react, rprefer = PATTERNS["react"], PREFER["react"]
		out = []

		def stop(c):
			if _pick(c, quick, qprefer, EMOJI_ROLES) is not None:
				return True
			# the quick emoji sit next to the opener: finish that part, then stop
			opener = _pick(c, MORE_REACT, None, CLICK_ROLES) or _pick(c, react, rprefer, CLICK_ROLES)
			return opener is not None and c[-1].dist > opener.dist

		def done(_result):
			self._search = None
			hit = _pick(out, quick, qprefer, EMOJI_ROLES)
			if hit is not None:
				if _activate(hit.node):
					self._reacted(token, label)
				else:
					self._missing(token, anchor, lambda: self._doReaction(token, spec, anchor, then), "Could not press %s." % label)
				return
			# not among the quick buttons: open the app's emoji panel and pick it there
			opener = _pick(out, MORE_REACT, None, CLICK_ROLES) or _pick(out, react, rprefer, CLICK_ROLES)
			try:
				self._trace.append("try %d: opener chosen: %s; buttons seen: %s" % (self._tries,
					("%r %s" % (_lightName(opener.node), opener.node.location)) if opener is not None else "none",
					"; ".join("%r %s" % (c.text[:24], c.node.location) for c in out if c.role in CLICK_ROLES)[:700]))
			except Exception:
				pass

			def open_(node):
				if node is None:
					self._missing(token, anchor, lambda: self._doReaction(token, spec, anchor, then),
						"Could not find the reaction buttons for this message.")
				elif not (_clickReal(node) if (self._tries >= 3 and self._tries % 2 == 1) else _activate(node)):
					self._missing(token, anchor, lambda: self._doReaction(token, spec, anchor, then), "Could not open the emoji panel.")
				else:
					self._trace.append("try %d: pressed %r at %s with %s" % (self._tries, _lightName(node), _locationOf(node),
						"a real click" if (self._tries >= 3 and self._tries % 2 == 1) else "the default action"))
					self._panelStart = time.time()
					self._trace.append("try %d: opener before: %s" % (self._tries, _openerFacts(node)))
					self._later(700, token, lambda n=node, t=self._tries: self._trace.append(
						"try %d: opener 0.7 s after pressing: %s" % (t, _openerFacts(n))))
					self._later(MENU_DELAY_MS, token, self._pickFromPanel, token, anchor, spec, 0)

			if opener is not None:
				open_(opener.node)
			else:
				def byPlace(bar):
					self._search = None
					open_(bar["reactions"] if bar else None)
				self._run(_hoverBar(anchor), byPlace, 4.0)

		self._run(_collectNearby(anchor, out, stop), done)

	def _pickFromPanel(self, token, anchor, spec, attempt, polls=0):
		"""attempt 0: just look in the panel. attempt n: the n-th search word was
		typed into the panel's search box; the results are looked at again and again
		until they appear (polls)."""
		if attempt == 0 and polls == 0:
			spec = _panelSpec(spec)
			if self._trace is not None:
				self._trace.append("panel: looking for the button labelled %r; search words %r" % (
					_panelLabel(_charOfSpec(spec) or "") , _keywordsOf(spec)))
		label, quick, qprefer = spec[0], spec[1], spec[2]
		keywords = _keywordsOf(spec)
		out = []
		def done(node):
			self._search = None
			if node is None and attempt >= 1:
				if polls < MAX_POLLS and time.time() - self._typedAt < SEARCH_RESULT_SECONDS:
					# the panel has not filtered yet: look again shortly
					self._later(POLL_MS, token, self._pickFromPanel, token, anchor, spec, attempt, polls + 1)
					return
				if node is None and self._kbDone != attempt and _noMouseOrAny():
					# last resort: the panel's own keyboard use - Down from the search box
					# goes to the first result, Right to the next ones
					self._kbDone = attempt
					self._trace.append("typed %r: not found by looking; trying the panel's keyboard use" % keywords[attempt - 1])
					self._kbStep(token, anchor, spec, label, attempt, 0)
					return
			if node is not None:
				self._trace.append("panel: pressing the button labelled %r" % _emojiText(node)[:40])
				if _activate(node):
					self._reacted(token, label)
				else:
					# the panel was rebuilt under us: close it and start again
					self._closePopup()
					self._missing(token, anchor, lambda: self._doReaction(token, spec, anchor, self._then), "Could not press %s." % label)
				return
			if attempt >= 1:
				self._trace.append("typed %r; not found in the panel; buttons seen: %s" % (keywords[attempt - 1],
					"; ".join("%r %s" % (c.text[:24], getattr(c.node, "location", None)) for c in out if c.role in EMOJI_ROLES)[:1200]))
			if attempt >= len(keywords):
				self._closePopup()
				then, self._then = self._then, None
				if then is not None:
					then()   # taking the old reaction off did not work: still add the new one
					return
				self._failed(token, "%s is not available in the Weaves emoji panel." % label)
				return
			# not visible in the panel: use the panel's own search box
			if self._panelField is None:
				self._panelField = self._focusedField(out)   # the panel often puts the cursor there itself
			if self._panelField is not None:
				self._searchPanel(token, anchor, spec, self._panelField, attempt + 1)
			else:
				def gotField(field):
					self._search = None
					if attempt == 0 and (field is None or not _amongEmoji(field)):
						# the panel (or its search box) is not on the page yet: it may take a moment
						if polls == 0 or polls == PANEL_POLLS:
							try:
								f = api.getFocusObject()
								fs = "%s %r" % (f.role, _lightName(f))
							except Exception:
								fs = "?"
							self._trace.append("poll %d: no usable search box; %d candidates; focus: %s" % (polls, len(out), fs))
							self._trace.append("  candidates: " + "; ".join("%s %r %s" % (c.role, c.text[:20], getattr(c.node, "location", None))
								for c in out[:60])[:1500])
						if not (polls < PANEL_POLLS and time.time() - self._panelStart < PANEL_MAX_SECONDS) and polls > 0:
							self._trace.append("giving up after %d polls; candidates: " % polls + "; ".join(
								"%s %r %s" % (c.role, c.text[:20], getattr(c.node, "location", None)) for c in out[:60])[:1500])
						if polls < PANEL_POLLS and time.time() - self._panelStart < PANEL_MAX_SECONDS:
							self._later(PANEL_POLL_MS, token, self._pickFromPanel, token, anchor, spec, 0, polls + 1)
						elif self._tries >= RETRIES + (2 if _noMouse() else 0):
							self._noSearchBox(token, anchor)
						else:
							self._wantTail = True   # the report then shows what the end of the page holds (the panel)
							self._closePopup()   # a second click on More reactions would only close it
							self._missing(token, anchor, lambda: self._doReaction(token, spec, anchor, self._then),
								"Could not open the emoji panel.")
						return
					self._searchPanel(token, anchor, spec, field, attempt + 1)
				self._run(_findField(out), gotField, 3.0)

		finder = lambda c: _pick(c, quick, qprefer, EMOJI_ROLES)
		if attempt >= 1 and self._panelField is not None:
			# a word was typed into the panel's search box: look in the panel itself
			gen = _panelThenPopup(self._panelField, anchor, out, finder, PANEL_ROLES,
				self._trace if polls in (1, 5) else None, wide=polls >= 4 and self._kbDone != attempt)
		else:
			gen = _findInPopup(anchor, out, finder, PANEL_ROLES, 1500, True)
		self._run(gen, done, (POPUP_TIMEOUT if attempt == 0 else 3.0) if polls == 0 else 2.5)

	def _kbStep(self, token, anchor, spec, label, attempt, n):
		_sendKey("downArrow" if n == 0 else "rightArrow")
		self._later(220, token, self._kbLook, token, anchor, spec, label, attempt, n)

	def _kbLook(self, token, anchor, spec, label, attempt, n):
		try:
			obj = api.getFocusObject()
			text = _emojiText(obj) if obj is not None and obj.role in EMOJI_ROLES else ""
		except Exception:
			obj, text = None, ""
		if n < 3:
			self._trace.append("keyboard step %d: focus is %r" % (n, text[:40]))
		if text and spec[1].search(text):
			self._trace.append("keyboard step %d: pressing %r" % (n, text[:40]))
			if _activate(obj):
				self._reacted(token, label)
				return
			_sendKey("enter")
			self._later(300, token, self._reacted, token, label)
			return
		if text and n < 15:
			self._kbStep(token, anchor, spec, label, attempt, n + 1)
			return
		# keyboard use did not lead to it: carry on with the normal ending
		self._pickFromPanel(token, anchor, spec, attempt, MAX_POLLS + 1)

	def _focusedField(self, out):
		"""The search box that has the focus, but only if it belongs to the emoji
		panel (the page has other search boxes, such as the chat list's)."""
		try:
			obj = api.getFocusObject()
			if obj is None or obj == self._focus or obj.role not in FIELD_ROLES:
				return None
			name = _fieldText(obj)
			if NOT_SEARCH.search(name) or not SEARCH_NAME.search(name):
				return None
			mine = _landmarkOf(obj)
			if mine is None:
				return None
			buttons = [c for c in out if c.role in CLICK_ROLES and _looksLikeEmoji(c.text)][:12]
			for b in buttons:
				if _landmarkOf(b.node) == mine and _amongEmoji(obj):
					return obj
			return None
		except Exception:
			return None

	def _noSearchBox(self, token, anchor):
		self._wantTail = True
		self._closePopup()
		self._failed(token, "Could not find the search box of the emoji panel.")

	def _searchPanel(self, token, anchor, spec, field, attempt):
		self._search = None
		if field is None or not _amongEmoji(field):
			# no search box, or one that is not the emoji panel's (the chat list's, say): never type there
			self._noSearchBox(token, anchor)
			return
		self._panelField = field
		self._mute("all")
		try:
			field.setFocus()
		except Exception:
			log.debugWarning("weavesShortcuts: focusing the search box failed", exc_info=True)
			self._closePopup()
			self._failed(token, "Could not use the search box of the emoji panel.")
			return
		self._later(SEARCH_TYPE_DELAY_MS, token, self._typeSearch, token, anchor, spec, attempt)

	def _typeSearch(self, token, anchor, spec, attempt):
		self._mute("all")
		try:
			f = api.getFocusObject()
			ok = f is not None and f.role in FIELD_ROLES and self._panelField is not None and f == self._panelField
		except Exception:
			ok = False
		if not ok:
			# the focus is not in the emoji panel's search box: typing would land somewhere else
			self._closePopup()
			self._failed(token, "Could not use the search box of the emoji panel.")
			return
		if attempt > 1:
			_selectAll()   # replace the previous word
		self._typedAt = time.time()
		_typeText(_keywordsOf(spec)[attempt - 1])
		self._later(SEARCH_RESULT_DELAY_MS, token, self._pickFromPanel, token, anchor, spec, attempt)

	@scriptHandler.script(
		description="Test: save a report of the hover buttons showing on the Weaves page right now",
		gesture="kb:NVDA+control+shift+h",
	)
	def script_hoverReport(self, gesture):
		ui.message("Making a hover report.")
		self._checkAfterSwitch(manual=True)

	@scriptHandler.script(
		description="Turn on or off: Chrome starts with the Weaves hover setting, also when another add-on opens it (works without a mouse)",
		gesture="kb:NVDA+control+shift+c",
	)
	def script_chromeLaunch(self, gesture):
		try:
			text = _toggleLaunch()
		except Exception as e:
			text = "Could not change it (%s)" % type(e).__name__
		ui.message(text)

	@scriptHandler.script(
		description="Make a Chrome shortcut on the Desktop that works with the Weaves hover buttons even without a mouse",
	)
	def script_chromeShortcut(self, gesture):
		import threading
		ui.message("Making the Chrome for Weaves shortcut. Please wait.")

		def work():
			try:
				path, why = _makeChromeShortcut()
			except Exception as e:
				path, why = None, type(e).__name__
			if path:
				text = ("Done. The shortcut Chrome for Weaves is on the Desktop. Close Chrome completely, "
					"then start Chrome from that shortcut. Weaves then works even without a mouse.")
			else:
				text = "Could not make it: %s." % why
			wx.CallAfter(ui.message, text)
		threading.Thread(target=work, daemon=True).start()
