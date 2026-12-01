"""Per-position aptitude detail tooltips (proof of concept).

For each position in DETAIL_POSITIONS, the Aptitudes trait tooltip gets a row
"<Position>: <level> (hover for details)". Hovering it shows vanilla's court
window aptitude tooltip (court_position_aptitude_breakdown_tooltip), fed with:

- a copy of the position's aptitude formula as a named script value, with
  employer/liege links pointed at you (scope:advhr_liege), so the breakdown
  is what it would be once hired, including your perks and relations;
- the effect on you at that aptitude level, written from the position's
  scaling_employer_modifiers and the game's modifier format definitions.

Scope conventions:
  advhr_apt_<pos> (script value)   root = recruit, scope:advhr_liege = you
  custom loc advhr_lvl/eff/show_*  root = you,     scope:second = recruit
"""
import glob
import os
import re

import pdx

DETAIL_POSITIONS = ['bodyguard_court_position']

LEVEL_NAMES = ['terrible', 'poor', 'average', 'good', 'excellent']
DEFAULT_BREAKPOINTS = [20, 40, 60, 80]

# Links that point at the employer once someone is hired. In the copies they
# point at you instead. (Not preceded by ':' so scope:liege is left alone.)
EMPLOYER_LINK_RE = re.compile(r'(?<![\w:.$@])(employer|liege_or_court_owner|liege)(?![\w:])')

# Modifier display-name keys that don't follow MOD_<UPPER_KEY>.
MODIFIER_NAME_KEYS = {
    'enemy_hostile_scheme_success_chance_max_add': 'MOD_ENEMY_HOSTILE_SCHEME_SUCCESS_MAX_ADD',
}

NL = '\\n'


# --------------------------------------------------------------------------
# Raw block extraction (keeps comments/strings intact for verbatim copies)
# --------------------------------------------------------------------------

def _block_end(text, open_idx):
    """Index just past the '}' matching the '{' at open_idx."""
    depth, i, in_q = 0, open_idx, False
    while i < len(text):
        ch = text[i]
        if in_q:
            if ch == '"':
                in_q = False
        elif ch == '"':
            in_q = True
        elif ch == '#':
            nl = text.find('\n', i)
            i = len(text) if nl < 0 else nl
            continue
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError('unbalanced braces')


def top_level_blocks(text):
    """name -> raw text of '{ ... }' for every top-level 'name = {'."""
    out = {}
    for m in re.finditer(r'^([A-Za-z0-9_.]+)\s*=\s*\{', text, re.M):
        open_idx = m.end() - 1
        out[m.group(1)] = text[open_idx:_block_end(text, open_idx)]
    return out


def child_block(raw, key):
    """Raw '{ ... }' of the first direct child 'key = {' inside a raw block."""
    depth, i, in_q = 0, 0, False
    pat = re.compile(r'\b' + re.escape(key) + r'\s*=\s*\{')
    while i < len(raw):
        ch = raw[i]
        if in_q:
            in_q = ch != '"'
        elif ch == '"':
            in_q = True
        elif ch == '#':
            nl = raw.find('\n', i)
            i = len(raw) if nl < 0 else nl
            continue
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
        elif depth == 1:
            m = pat.match(raw, i)
            if m and (i == 0 or not (raw[i - 1].isalnum() or raw[i - 1] == '_')):
                open_idx = m.end() - 1
                return raw[open_idx:_block_end(raw, open_idx)]
        i += 1
    return None


def read(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read()


# --------------------------------------------------------------------------
# Game data
# --------------------------------------------------------------------------

def load_raw_positions(position_files):
    raw = {}
    for path in position_files:
        raw.update(top_level_blocks(read(path)))
    return raw


def load_script_values(game):
    values = {}
    for path in sorted(glob.glob(os.path.join(game, 'common', 'script_values', '*.txt'))):
        values.update(top_level_blocks(read(path)))
    return values


def load_modifier_formats(game):
    formats = {}
    for path in sorted(glob.glob(os.path.join(game, 'common', 'modifier_definition_formats', '*.txt'))):
        for key, op, val in pdx.parse_file(path):
            if isinstance(val, list):
                formats[key] = dict((k, v) for k, _, v in val if not isinstance(v, list))
    return formats


def load_loc_keys(game):
    keys = set()
    for path in glob.glob(os.path.join(game, 'localization', 'english', '**', '*.yml'), recursive=True):
        keys.update(re.findall(r'^ ([\w.\-]+):\d* "', read(path), re.M))
    return keys


# --------------------------------------------------------------------------
# Aptitude formula copies
# --------------------------------------------------------------------------

class FormulaCopier:
    """Copies an aptitude block and every script value it (transitively) uses
    that refers to the employer, rewriting those links to scope:advhr_liege."""

    def __init__(self, script_values):
        self.sv = script_values
        self.copies = {}       # new name -> body
        self._needs = {}

    def _refs(self, body):
        return [t for t in set(re.findall(r'\b[a-z_][a-z0-9_]*\b', body)) if t in self.sv]

    def needs_copy(self, name, seen=()):
        if name not in self._needs:
            if name in seen:
                return False
            body = self.sv[name]
            self._needs[name] = bool(EMPLOYER_LINK_RE.search(body)) or any(
                self.needs_copy(r, seen + (name,)) for r in self._refs(body))
        return self._needs[name]

    def rewrite(self, body):
        body = EMPLOYER_LINK_RE.sub('scope:advhr_liege', body)
        for ref in self._refs(body):
            if self.needs_copy(ref):
                new = f'advhr_sv_{ref}'
                if new not in self.copies:
                    self.copies[new] = None  # reserve before recursing
                    self.copies[new] = self.rewrite(self.sv[ref])
                body = re.sub(r'\b' + ref + r'\b', new, body)
        return body


# --------------------------------------------------------------------------
# Effect text
# --------------------------------------------------------------------------

def format_modifier(key, value, formats, loc_keys):
    fmt = formats.get(key, {})
    v = float(value)
    shown = v * 100 if fmt.get('percent') == 'yes' else v
    decimals = int(fmt.get('decimals', '0' if fmt.get('already_percent') == 'yes' else '1'))
    num = f'{shown:+.{decimals}f}' + ('%' if 'percent' in fmt or fmt.get('already_percent') == 'yes' else '')
    good = {'good': v > 0, 'bad': v < 0}.get(fmt.get('color'))
    colour = '#V' if good is None else ('#P' if good else '#N')

    name_key = MODIFIER_NAME_KEYS.get(key, 'MOD_' + key.upper())
    name = f'${name_key}$' if name_key in loc_keys else key
    prefix = fmt.get('prefix')
    prefix = f'${prefix}$ ' if prefix and prefix in loc_keys else ''
    return f'$EFFECT_LIST_BULLET${prefix}{name}: {colour} {num}#!'


def level_modifiers(raw_pos):
    """[block or None] * 5; a missing level uses the highest defined level below it."""
    block = child_block(raw_pos, 'scaling_employer_modifiers')
    if not block:
        return [None] * 5
    parsed = dict((k, v) for k, _, v in pdx.parse(block[1:-1]) if isinstance(v, list))
    out, last = [], None
    for name in LEVEL_NAMES:
        last = parsed.get(name, last)
        out.append(last)
    return out


def breakpoints(raw_pos):
    block = child_block(raw_pos, 'aptitude_level_breakpoints')
    if block:
        nums = [int(float(n)) for n in re.findall(r'-?\d+(?:\.\d+)?', block)]
        if len(nums) == 4:
            return nums
    return DEFAULT_BREAKPOINTS


def custom_description(raw_pos):
    m = re.search(r'^\s*custom_employer_modifier_description\s*=\s*(\w+)', raw_pos, re.M)
    return m.group(1) if m else None


# --------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------

def generate(game, position_files, custom_loc):
    """Returns dict with 'script_values', 'custom_loc', 'loc', 'gui'."""
    raw = load_raw_positions(position_files)
    copier = FormulaCopier(load_script_values(game))
    formats = load_modifier_formats(game)
    loc_keys = load_loc_keys(game)

    sv, cl, loc, rows = [], [], [], []
    setup = ('setup_scope = { save_scope_as = advhr_liege '
             'scope:second = { save_scope_as = advhr_recruit } }')
    for k in DETAIL_POSITIONS:
        pos = raw[k]
        apt = child_block(pos, 'aptitude')
        bps = breakpoints(pos)

        sv.append(f'# Copy of {k} aptitude (root = recruit, scope:advhr_liege = you)\n'
                  f'advhr_apt_{k} = {copier.rewrite(apt)}\n\n')

        # Level label and effect text, highest level first.
        def by_level(prefix):
            entries = []
            for lvl in range(4, 0, -1):
                entries.append((setup, [f'scope:advhr_recruit = {{ advhr_apt_{k} >= {bps[lvl - 1]} }}'],
                                f'{prefix}{lvl}'))
            entries.append((setup, ['always = yes'], f'{prefix}0'))
            return entries

        cl.append(custom_loc(f'advhr_lvl_{k}', [(s, t, f'aptitude_{LEVEL_NAMES[int(key[-1])]}')
                                               for s, t, key in by_level('x')]))
        cl.append(custom_loc(f'advhr_eff_{k}', by_level(f'advhr_eff_{k}_')))
        cl.append(custom_loc(f'advhr_show_{k}', [
            (setup, [f'OR = {{ advhr_open_{k}_trigger = yes advhr_filled_{k}_trigger = yes }}'], 'advhr_yes')]))

        mods = level_modifiers(pos)
        extra = custom_description(pos)
        for lvl in range(5):
            lines = [format_modifier(mk, mv, formats, loc_keys)
                     for mk, _, mv in (mods[lvl] or []) if not isinstance(mv, list)]
            if extra:
                lines.append(f'${extra}$')
            loc.append(f' advhr_eff_{k}_{lvl}:0 "{NL.join(lines)}"\n')

        lvl_call = f"[GetPlayer.Custom2('advhr_lvl_{k}', Character.Self)]"
        name = f"[GetCourtPositionType('{k}').GetName]"
        loc.append(f' advhr_row_{k}:0 "$EFFECT_LIST_BULLET${name}: {lvl_call} #weak (hover for details)#!"\n')
        loc.append(f' advhr_header_{k}:0 "{name} [aptitude|e]: {lvl_call}"\n')
        loc.append(f' advhr_effects_{k}:0 "[GetPlayer.Custom2(\'advhr_eff_{k}\', Character.Self)]"\n')

        rows.append(f'''\
				hbox = {{
					layoutpolicy_horizontal = expanding
					visible = "[Not( StringIsEmpty( GetPlayer.Custom2( 'advhr_show_{k}', Character.Self ) ) )]"
					text_single = {{
						text = "advhr_row_{k}"
						fonttintcolor = "[TooltipInfo.GetTintColor]"
						using = tooltip_below
						tooltipwidget = {{
							court_position_aptitude_breakdown_tooltip = {{
								datacontext = "[GuiScope.SetRoot( Character.MakeScope ).AddScope( 'advhr_liege', GetPlayer.MakeScope ).GetScriptValueBreakdown( 'advhr_apt_{k}' )]"
								blockoverride "header_text" {{
									text = "advhr_header_{k}"
								}}
								blockoverride "modifier_list" {{
									text = "advhr_effects_{k}"
								}}
							}}
						}}
					}}
					expand = {{}}
				}}
''')

    for name, body in copier.copies.items():
        sv.append(f'# Copy of vanilla {name[len("advhr_sv_"):]} with employer/liege -> scope:advhr_liege\n'
                  f'{name} = {body}\n\n')
    loc.append(' advhr_yes:0 "yes"\n')
    loc.append(' advhr_details_header:0 "#S Details#!"\n')

    gui = ('''\
			vbox = {
				name = "advhr_details"
				layoutpolicy_horizontal = expanding
				visible = "[Trait.HasFlag( 'advhr_tooltip_trait' )]"
				allow_outside = yes

				spacer = {
					size = { 10 10 }
				}

				text_label_left = {
					layoutpolicy_horizontal = expanding
					text = "advhr_details_header"
					fonttintcolor = "[TooltipInfo.GetTintColor]"
				}

''' + ''.join(rows) + '''\
			}

''')
    return {'script_values': ''.join(sv), 'custom_loc': ''.join(cl), 'loc': ''.join(loc), 'gui': gui}
