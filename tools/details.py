"""Game-data helpers for the aptitude report: aptitude formula copies, aptitude
levels and effect-on-you text, read straight from the game files.

- FormulaCopier copies a position's aptitude formula (and every script value
  it uses that refers to the employer) with employer/liege links pointed at
  you (scope:advhr_liege), so the result is what the aptitude would be once
  hired, including your perks and relations.
- effect_lines() writes the effect on you at each aptitude level from the
  position's scaling_employer_modifiers / base_employer_modifier and the
  game's modifier format definitions.
"""
import glob
import os
import re

import pdx

LEVEL_NAMES = ['terrible', 'poor', 'average', 'good', 'excellent']
DEFAULT_BREAKPOINTS = [20, 40, 60, 80]

# Links that point at the employer once someone is hired. In the copies they
# point at you instead. (Not preceded by ':' or '.', so e.g. scope:foo.liege is
# left alone; scope:liege is handled separately.)
EMPLOYER_LINK_RE = re.compile(r'(?<![\w:.$@])(employer|liege_or_court_owner|liege)(?![\w:])')
SCOPE_LIEGE_RE = re.compile(r'\bscope:liege\b')
LIEGE_SCOPE = 'scope:advhr_liege'

# Modifier display-name keys that follow neither MOD_<UPPER_KEY> nor <key>.
MODIFIER_NAME_KEYS = {
    'enemy_hostile_scheme_success_chance_max_add': 'MOD_ENEMY_HOSTILE_SCHEME_SUCCESS_MAX_ADD',
    'enemy_hostile_scheme_success_chance_add': 'MOD_ENEMY_HOSTILE_SCHEME_SUCCESS_ADD',
    'build_speed': 'MOD_BUILDING_CONSTRUCTION_SPEED',
    'holding_build_speed': 'MOD_HOLDING_CONSTRUCTION_SPEED',
    'domicile_build_speed': 'MOD_DOMICILE_CONSTRUCTION_SPEED',
    'great_project_build_speed': 'MOD_GREAT_PROJECT_CONSTRUCTION_SPEED',
    'court_grandeur_baseline_add': 'MOD_COURT_GRANDEUR_BASELINE',
    'different_faith_popular_opinion_mult': 'MOD_POPULAR_OPINION_DIFFERENT_FAITH_MULT',
    'character_capital_county_monthly_prosperity_growth_add': 'MOD_CHARACTER_CAPITAL_MONTHLY_PROSPERITY_GROWTH_ADD',
}
# No vanilla display name found: the mod supplies one (loc key advhr_mod_<key>).
MODIFIER_CUSTOM_NAMES = {
    'monthly_legitimacy_add': 'Monthly [legitimacy|E]',
    'cultural_head_fascination_mult': 'Cultural Head [cultural_fascination|E]',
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
    pat = re.compile(re.escape(key) + r'\s*=\s*\{')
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
            if m and not (raw[i - 1].isalnum() or raw[i - 1] == '_'):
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

    @staticmethod
    def _employer_refs(body):
        return EMPLOYER_LINK_RE.search(body) or SCOPE_LIEGE_RE.search(body)

    def needs_copy(self, name, seen=()):
        if name not in self._needs:
            if name in seen:
                return False
            body = self.sv[name]
            self._needs[name] = bool(self._employer_refs(body)) or any(
                self.needs_copy(r, seen + (name,)) for r in self._refs(body))
        return self._needs[name]

    def rewrite(self, body):
        body = SCOPE_LIEGE_RE.sub(LIEGE_SCOPE, body)
        body = EMPLOYER_LINK_RE.sub(LIEGE_SCOPE, body)
        for ref in self._refs(body):
            if self.needs_copy(ref):
                new = f'advhr_sv_{ref}'
                if new not in self.copies:
                    self.copies[new] = None  # reserve before recursing
                    self.copies[new] = self.rewrite(self.sv[ref])
                body = re.sub(r'\b' + ref + r'\b', new, body)
        return body


def breakpoints(raw_pos):
    block = child_block(raw_pos, 'aptitude_level_breakpoints')
    if block:
        nums = [int(float(n)) for n in re.findall(r'-?\d+(?:\.\d+)?', block)]
        if len(nums) == 4:
            return nums
    return DEFAULT_BREAKPOINTS


# --------------------------------------------------------------------------
# Effect text
# --------------------------------------------------------------------------

class EffectWriter:
    def __init__(self, game):
        self.formats = load_modifier_formats(game)
        self.loc_keys = load_loc_keys(game)
        self.unresolved = set()

    def name(self, key):
        for cand in (MODIFIER_NAME_KEYS.get(key), 'MOD_' + key.upper(), key):
            if cand and cand in self.loc_keys:
                return f'${cand}$'
        if key in MODIFIER_CUSTOM_NAMES:
            return f'$advhr_mod_{key}$'
        self.unresolved.add(key)
        return key

    def line(self, key, value):
        fmt = self.formats.get(key, {})
        v = float(value)
        pct = fmt.get('percent') == 'yes'
        shown = v * 100 if pct else v
        decimals = int(fmt.get('decimals', '0' if (pct or fmt.get('already_percent') == 'yes') else '1'))
        num = f'{shown:+.{decimals}f}' + ('%' if pct or fmt.get('already_percent') == 'yes' else '')
        good = {'good': v > 0, 'bad': v < 0}.get(fmt.get('color'))
        colour = '#V' if good is None else ('#P' if good else '#N')
        prefix = fmt.get('prefix')
        prefix = f'${prefix}$ ' if prefix and prefix in self.loc_keys else ''
        return f'$EFFECT_LIST_BULLET${prefix}{self.name(key)}: {colour} {num}#!'

    def _flat(self, block):
        if not block:
            return []
        return [(k, v) for k, _, v in pdx.parse(block[1:-1]) if k and not isinstance(v, list)]

    def lines_per_level(self, raw_pos):
        """Loc text for the effect on you at each aptitude level (0..4)."""
        scaling = child_block(raw_pos, 'scaling_employer_modifiers')
        levels = dict((k, v) for k, _, v in pdx.parse(scaling[1:-1]) if isinstance(v, list)) if scaling else {}
        base = self._flat(child_block(raw_pos, 'base_employer_modifier'))
        m = re.search(r'^\s*custom_employer_modifier_description\s*=\s*(\w+)', raw_pos, re.M)
        custom = m.group(1) if m else None

        out, last = [], []
        for name in LEVEL_NAMES:
            # A level that isn't defined uses the highest defined level below it.
            if name in levels:
                last = [(k, v) for k, _, v in levels[name] if k and not isinstance(v, list)]
            lines = [self.line(k, v) for k, v in base + last]
            if custom:
                key = f'{custom}_{name}' if f'{custom}_{name}' in self.loc_keys else custom
                lines.append(f'${key}$')
            out.append(NL.join(lines) if lines else '#weak No direct effect on you#!')
        return out
