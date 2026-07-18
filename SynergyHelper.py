import math
import re
import sys
import traceback

import Level
import Spells
import Equipment as EquipmentContent

# Spells and equipment that grant purity, clarity, or a similar effect
PROTECTION_SPELLS = [
	"Purity",
	"Immolate",
	"Storm Walk",
	"Choir of Angels",
	"Lightning Halo",
]

PROTECTION_EQUIPMENT = [
	"Crisis Charm",
	"Flagellant's Cup",
	"Robes of Virtuous Sin",
	"Channeler's Focus",
	"Veilpiercer's Monocle",
	"Vial of Ambrosia",
]

NO_SYNERGY_LINE = "No trigger synergies found among the available spells and equipment."

# Strips [text] and [text:color] markup down to its display text
MARKUP_RE = re.compile(r"\[([^\[\]:]*?)(?::[^\[\]]*)?\]")
# Matches the casting phrasings used by trigger effects: "cast X", "casts your X", "recast X"...
# "you cast X" / "When you cast X" describe the player casting and are filtered out at the match site.
CAST_RE = re.compile(r"\b(?:re)?casts?\s+(?:your\s+)?")


def find_main_module():
	candidates = [sys.modules.get('__main__'), sys.modules.get('RiftWizard3')]
	candidates.extend(sys.modules.values())
	for module in candidates:
		if module is not None and hasattr(module, 'PyGameView') and hasattr(module, 'cached_size'):
			return module
	return None

RW = find_main_module()


def resolve(desc, fmt=None):
	if not desc: return ""
	try:
		return Level.resolve_text(desc, fmt)
	except Exception:
		try:
			return Level.resolve_text(desc)
		except Exception:
			return ""


def get_object_text(obj):
	# All text describing what a spell or piece of equipment does: base description plus every upgrade
	texts = []
	try:
		texts.append(resolve(obj.get_description(), obj.fmt_dict()))
	except Exception:
		texts.append(resolve(getattr(obj, 'description', "")))
	for upg in getattr(obj, 'spell_upgrades', []):
		try:
			texts.append(resolve(upg.get_description(), upg.fmt_dict()))
		except Exception:
			texts.append(resolve(getattr(upg, 'description', "")))
	return "\n".join(t for t in texts if t)


def find_cast_targets(text, names_by_first, own_name):
	# Find every available spell name that this text casts via a trigger
	text = MARKUP_RE.sub(r"\1", text).lower()
	found = set()
	for m in CAST_RE.finditer(text):
		if text[max(0, m.start() - 4):m.start()] == "you ":
			continue  # "you cast X" is the player casting, not a trigger
		window = text[m.end():m.end() + 60]
		if not window: continue
		for name in names_by_first.get(window[0], ()):
			if not window.startswith(name): continue
			after = window[len(name):len(name) + 1]
			if after and (after.isalnum() or after == "'"): continue  # partial word
			if name == own_name: continue
			found.add(name)
	return found


def markup_name(info):
	display, color = info['display'], info['color']
	if '[' in display or ']' in display or ':' in display:
		return display
	return "[%s:%s]" % (display, color)


def first_tag_key(obj):
	tags = getattr(obj, 'tags', None)
	if tags: return tags[0].name.lower()
	return 'default'


def build_synergy_lines(spells, items):
	info = {}
	for e in items:
		info[e.name.lower()] = {'display': e.name, 'color': first_tag_key(e), 'spell': False, 'level': 0}
	for s in spells:
		info[s.name.lower()] = {'display': s.name, 'color': first_tag_key(s), 'spell': True, 'level': getattr(s, 'level', 0) or 0}

	target_names = [s.name.lower() for s in spells]
	names_by_first = {}
	for n in target_names:
		names_by_first.setdefault(n[0], []).append(n)
	for bucket in names_by_first.values():
		bucket.sort(key=len, reverse=True)

	edges = {}
	for src in list(spells) + list(items):
		own = src.name.lower()
		try:
			targets = find_cast_targets(get_object_text(src), names_by_first, own)
		except Exception:
			continue
		if targets:
			edges[own] = targets

	def order_key(name):
		d = info[name]
		return (0 if d['spell'] else 1, d['level'], d['display'].lower())

	for src in edges:
		edges[src] = sorted(edges[src], key=order_key)

	all_targets = set()
	for targets in edges.values():
		all_targets.update(targets)

	sources = sorted(edges, key=order_key)
	covered = set()

	def make_line(start):
		sequence = []
		seen = set()
		def walk(node):
			if node in seen: return
			seen.add(node)
			covered.add(node)
			sequence.append(markup_name(info[node]))
			for target in edges.get(node, []):
				walk(target)
		walk(start)
		return " > ".join(sequence)

	lines = []
	for src in sources:
		if src in all_targets: continue  # will appear inside another chain
		lines.append(make_line(src))
	for src in sources:
		if src in covered: continue  # cycles with no root
		lines.append(make_line(src))
	return lines


def build_protection_lines(spells, items):
	by_name = {}
	for e in items:
		by_name[e.name] = e
	for s in spells:
		by_name[s.name] = s

	def collect(wanted):
		group = []
		for name in wanted:
			obj = by_name.get(name)
			if obj is None: continue
			group.append(markup_name({'display': obj.name, 'color': first_tag_key(obj)}))
		return group

	spell_group = collect(PROTECTION_SPELLS)
	item_group = collect(PROTECTION_EQUIPMENT)
	lines = spell_group[:]
	if spell_group and item_group: lines.append("")
	lines.extend(item_group)
	return lines


# The synergy scan only reruns when the available pools change (new game, restrictions applied, etc.)
_cache = {'key': None, 'chains': None, 'protection': None}

def get_synergy_content(view):
	game = getattr(view, 'game', None)
	spells = getattr(game, 'all_player_spells', None) if game else None
	items = getattr(game, 'all_player_items', None) if game else None

	if spells:
		items = items or []
		key = (tuple(s.name for s in spells), tuple(e.name for e in items))
	else:
		key = 'full pool'

	if _cache['key'] != key:
		if not spells:
			spells = Spells.make_player_spells()
			items = EquipmentContent.make_all_items()
		_cache['chains'] = build_synergy_lines(spells, items)
		_cache['protection'] = build_protection_lines(spells, items)
		_cache['key'] = key
	return _cache['chains'], _cache['protection']


def build_sections(view):
	chains, protection = get_synergy_content(view)

	layout = view.get_how_to_play_page_layout()
	title_font, title_linesize, body_font, body_linesize, margin_x, title_y, body_y, body_width, footer_top = layout
	max_rows = max(5, (footer_top - body_y) // body_linesize)

	def rows_for(line):
		if not line: return 1
		try:
			px = RW.cached_size(body_font, MARKUP_RE.sub(r"\1", line))
		except Exception:
			return 1
		return max(1, int(math.ceil(px / max(1.0, body_width * 0.9))))

	# Blocks are kept together across page breaks; the Protection header stays with its first entry
	blocks = []
	for line in (chains if chains else [NO_SYNERGY_LINE]):
		blocks.append([line])
	if protection:
		blocks.append(["", "Protection:", protection[0]])
		for line in protection[1:]:
			blocks.append([line])

	pages = []
	cur, used = [], 0
	for block in blocks:
		rows = sum(rows_for(l) for l in block)
		if used and used + rows > max_rows:
			pages.append(cur)
			cur, used = [], 0
		for line in block:
			if not cur and line == "": continue  # no blank lines at the top of a page
			cur.append(line)
			used += rows_for(line)
	if cur: pages.append(cur)

	sections = []
	for i, page in enumerate(pages):
		title = "SYNERGIES:" if i == 0 else "SYNERGIES (%d):" % (i + 1)
		sections.append((title, ["\n".join(page)]))
	return sections


_error_reported = False

def install():
	if RW is None:
		print("SynergyHelper: could not find the main game module, mod disabled")
		return

	cls = RW.PyGameView
	if getattr(cls, '_synergy_helper_patched', False): return
	base_sections = cls.get_how_to_play_source_sections

	def get_how_to_play_source_sections(self):
		sections = list(base_sections(self))
		try:
			sections.extend(build_sections(self))
		except Exception:
			global _error_reported
			if not _error_reported:
				_error_reported = True
				print("SynergyHelper: failed to build synergy pages")
				traceback.print_exc()
		return sections

	cls.get_how_to_play_source_sections = get_how_to_play_source_sections
	cls._synergy_helper_patched = True

install()
