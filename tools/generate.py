"""Generate Feudal HR from the game files.

Every "X will join your court/camp" line in a tooltip (the game's own text for
add_courtier, so it covers any event, decision or interaction that hires
someone) gets an underlined "Aptitudes" link. Hovering it opens a nested
tooltip listing the recruit's aptitude for each of your positions, split into
open and filled positions, best fit first. Filled positions are compared
against whoever currently holds them.

How it works (all proven in game, CK3 1.21):
- Event option tooltips only render the game's built-in nested tooltip types
  (localization/english/tooltip_structs_l_english.yml), not arbitrary loc keys.
  GAME_TRAIT takes a character: #TOOLTIP:GAME_TRAIT,<trait>,<character id>.
- So a dummy trait (never assigned) carries the report. Its description is
  dynamic with root = the character from the link (the recruit), and reads
  [ROOT.GetCharacter] for the recruit and [GetPlayer] for you.
- Each line is a customizable-localization call made on you with the recruit
  as scope:second: [GetPlayer.Custom2('advhr_...', ROOT.GetCharacter.Self)].
  It returns the line, or nothing if it doesn't apply.
- A copy of vanilla's trait tooltip template hides the dummy trait's icon and
  replaces its category label; every other trait renders as before.

Writes:
  common/scripted_triggers/advhr_generated_triggers.txt   per-position checks
  common/customizable_localization/advhr_generated_custom_loc.txt
  common/traits/advhr_traits.txt                           the dummy trait
  gui/advhr_trait_tooltip.gui                              template copy
  localization/english/advhr_generated_l_english.yml
  localization/replace/english/advhr_replace_l_english.yml vanilla line + link

Re-run after a game patch:
  python tools/generate.py ["<CK3>/game"]

Positions from other mods (writes a separate patch mod, see write_patch):
  python tools/generate.py ["<CK3>/game"] --mod <mod folder> [--mod ...]

A position file with the same name as a vanilla one replaces it, as in the
game. The patch also rebuilds the appoint window, so full-time positions the
mods add to court_position_does_not_already_have_a_job_trigger show up under
Current officers. The patch references those mods' positions by name, so it should only be
enabled together with them.
"""
import argparse
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import pdx  # noqa: E402
import joinbonus  # noqa: E402
import appoint  # noqa: E402

MOD_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Tried in order when no game folder is given.
GAME_CANDIDATES = [
    r'C:\Program Files (x86)\Steam\steamapps\common\Crusader Kings III\game',
    r'C:\Program Files\Steam\steamapps\common\Crusader Kings III\game',
    r'D:\Steam\steamapps\common\Crusader Kings III\game',
    r'D:\SteamLibrary\steamapps\common\Crusader Kings III\game',
    r'E:\SteamLibrary\steamapps\common\Crusader Kings III\game',
]

# Where the launcher looks for mods.
USER_MOD_DIR = os.path.join(os.path.expanduser('~'), 'Documents', 'Paradox Interactive',
                            'Crusader Kings III', 'mod')
PATCH_FOLDER = 'feudal_hr_extra_positions'
PATCH_NAME = 'Feudal HR: Extra Positions'
POSITIONS_DIR = os.path.join('common', 'court_positions', 'types')

LEVELS = [4, 3, 2, 1, 0]  # aptitude levels, best first
TRAIT = 'advhr_aptitudes'
GUEST_TRAIT = 'advhr_aptitudes_guest'  # same report, headed by a guest warning
TRAIT_FLAG = 'advhr_tooltip_trait'

# Vanilla loc keys previewing someone joining your court (present tense only;
# the past-tense versions are after-the-fact notifications) -> trait to link.
HIRE_KEYS = {
    'ADD_COURTIER_TO_MY_COURT': TRAIT,  # add_courtier: "X will join your court"
    'I_GET_A_VISITOR': GUEST_TRAIT,     # add_visiting_courtier: "X moves to stay at your court" (a guest)
    'ENTERS_MY_SERVICE': TRAIT,         # "X joins your court"
    # add_companion: "Recruit X to the travel entourage". Someone recruited to
    # your entourage also joins your court and can be appointed.
    'ADD_COMPANION_EFFECT': TRAIT,
    'I_ADD_COMPANION_EFFECT': TRAIT,    # "You recruit X to your travel entourage"
}
# The Recruit to Court/Camp interaction (recruit_guest_interaction) for your
# guests: its description gets the link.
RECRUIT_DESC_KEY = 'recruit_guest_interaction_desc'


def link(trait, character):
    """Text appended to a vanilla line: an underlined link opening the report."""
    return f' (#TOOLTIP:GAME_TRAIT,{trait},[{character}.GetID] #L Aptitudes#!#!)'

# In the trait description: the recruit, passed to every Custom2 call.
RECRUIT_ARG = 'ROOT.GetCharacter.Self'

NL = '\\n'  # a literal \n inside a loc string

OUT_TRIGGERS = os.path.join(MOD_ROOT, 'common', 'scripted_triggers', 'advhr_generated_triggers.txt')
OUT_VALUES = os.path.join(MOD_ROOT, 'common', 'script_values', 'advhr_generated_values.txt')
OUT_CUSTOM_LOC = os.path.join(MOD_ROOT, 'common', 'customizable_localization', 'advhr_generated_custom_loc.txt')
OUT_TRAIT = os.path.join(MOD_ROOT, 'common', 'traits', 'advhr_traits.txt')
OUT_GUI = os.path.join(MOD_ROOT, 'gui', 'advhr_trait_tooltip.gui')
OUT_TEXTICONS = os.path.join(MOD_ROOT, 'gui', 'advhr_texticons.gui')
OUT_LOC = os.path.join(MOD_ROOT, 'localization', 'english', 'advhr_generated_l_english.yml')
OUT_APPOINT_GUI = os.path.join(MOD_ROOT, 'gui', 'window_court_position_appoint.gui')
OUT_APPOINT_LOC = os.path.join(MOD_ROOT, 'localization', 'english', 'advhr_appoint_l_english.yml')
OUT_REPLACE = os.path.join(MOD_ROOT, 'localization', 'replace', 'english', 'advhr_replace_l_english.yml')

HEADER = ('# GENERATED by tools/generate.py - do not edit by hand.\n'
          '# Re-run the generator after a game patch.\n\n')


# --------------------------------------------------------------------------
# Court positions
# --------------------------------------------------------------------------

def collect_position_files(game, mods):
    """filename -> path, with later sources replacing earlier ones."""
    files = {}
    for root in [game] + mods:
        for path in glob.glob(os.path.join(root, POSITIONS_DIR, '*.txt')):
            files[os.path.basename(path)] = path
    return [files[name] for name in sorted(files)]


def sort_order(block):
    val = pdx.get(block, 'sort_order', '0')
    if isinstance(val, list):  # scripted value: use its base
        val = pdx.get(val, 'value', '0')
    try:
        return int(float(val))
    except ValueError:
        return 0


# Domicile building -> the game concept naming its kind ("Camp Upgrade",
# "Estate Building"...), shown after the building's name in the breakdown.
BUILDING_CONCEPT = {}
# Domicile types whose building concept isn't simply <type>_building.
DOMICILE_CONCEPT_ALIASES = {'merchant_company': 'company_building'}


def game_concepts(game):
    """Names of the game concepts in the English loc (game_concept_<name>)."""
    names = set()
    pat = re.compile(r'^ game_concept_([a-z_]+):', re.M)
    for path in glob.glob(os.path.join(game, 'localization', 'english', '**', '*.yml'), recursive=True):
        names.update(pat.findall(open(path, encoding='utf-8-sig').read()))
    return names


def load_positions(game, mods):
    positions = {}
    buildings, types = joinbonus.domicile_buildings([game] + mods)
    concepts = game_concepts(game)
    for b, t in types.items():
        concept = DOMICILE_CONCEPT_ALIASES.get(t, f'{t}_building')
        BUILDING_CONCEPT[b] = concept if concept in concepts else 'domicile_building'
    for path in collect_position_files(game, mods):
        for key, op, val in pdx.parse_file(path):
            if op != '=' or not isinstance(val, list):
                continue
            apt = pdx.get(val, 'aptitude')
            groups, terms, flags, warnings = (joinbonus.extract(apt) if isinstance(apt, list)
                                              else ([], [], [], []))
            for t in terms + flags:
                kind, ident = t['ident'] or (None, None)
                t['candidates'] = buildings.get(ident, []) if kind == 'domicile' else []
            positions[key] = {  # later definitions replace earlier ones
                'key': key,
                'sort_order': sort_order(val),
                'source': os.path.relpath(path, os.path.dirname(path) + '/../../..'),
                'groups': groups,  # whole terms, summed into the join bonus
                'terms': terms,    # one per bonus, for the breakdown
                'flags': flags,
                'bp': joinbonus.breakpoints(val),
                'warnings': warnings,
            }
    # Highest sort_order first, as in the court positions window.
    return sorted(positions.values(), key=lambda p: (-p['sort_order'], p['key']))


# --------------------------------------------------------------------------
# Scripted triggers (root = you, scope:advhr_recruit = the recruit)
# --------------------------------------------------------------------------

def gen_triggers(positions):
    out = [HEADER,
           '# All triggers: root = the employer, scope:advhr_recruit = the character being hired.\n'
           '# would_be_valid_for_court_position is the code check vanilla uses for not-yet-hired\n'
           "# candidates (guests, pool characters); it runs the position's own validity rules.\n\n"]
    for p in positions:
        k = p['key']
        out.append(f'# {p["source"]}\n')
        out.append(f'advhr_cand_{k}_trigger = {{\n'
                   f'\tscope:advhr_recruit = {{\n'
                   f'\t\twould_be_valid_for_court_position = {{ court_position = {k} employer = root }}\n'
                   f'\t}}\n}}\n')
        out.append(f'advhr_open_{k}_trigger = {{\n'
                   f'\tcan_employ_court_position_type = {k}\n'
                   f'\tadvhr_cand_{k}_trigger = yes\n}}\n')
        out.append(f'advhr_filled_{k}_trigger = {{\n'
                   f'\temploys_court_position = {k}\n'
                   f'\tNOT = {{ can_employ_court_position_type = {k} }}\n'
                   f'\tadvhr_cand_{k}_trigger = yes\n}}\n')
        if p['terms']:
            out.append(join_triggers(p))
            better = ''.join(f'\t\tAND = {{ advhr_eff{t}_{k}_trigger = yes '
                             f'court_position:{k} = {{ aptitude:{k} < {t} }} }}\n' for t in range(1, 5))
            out.append(f'advhr_better_{k}_trigger = {{\n'
                       f'\tadvhr_filled_{k}_trigger = yes\n'
                       f'\tOR = {{\n{better}\t}}\n}}\n\n')
        else:
            if p['flags']:
                out.append(flag_triggers(p))
            out.append(f'advhr_better_{k}_trigger = {{\n'
                       f'\tadvhr_filled_{k}_trigger = yes\n'
                       f'\tcourt_position:{k} = {{ aptitude:{k} < scope:advhr_recruit.aptitude:{k} }}\n}}\n\n')
    for kind in ('open', 'filled', 'better'):
        out.append(f'advhr_any_{kind}_trigger = {{\n\tOR = {{\n')
        out.extend(f'\t\tadvhr_{kind}_{p["key"]}_trigger = yes\n' for p in positions)
        out.append('\t}\n}\n\n')
    # Some listed position has a join bonus (for the "Hold Ctrl" hint).
    out.append('advhr_any_jb_trigger = {\n\tOR = {\n')
    for p in positions:
        if p['terms']:
            k = p['key']
            out.append(f'\t\tAND = {{ scope:advhr_recruit = {{ NOT = {{ {jb_value(k)} = 0 }} }} '
                       f'OR = {{ advhr_open_{k}_trigger = yes advhr_filled_{k}_trigger = yes }} }}\n')
        elif p['flags']:
            k = p['key']
            out.append(f'\t\tAND = {{ advhr_jbx_{k}_trigger = yes '
                       f'OR = {{ advhr_open_{k}_trigger = yes advhr_filled_{k}_trigger = yes }} }}\n')
    out.append('\t}\n}\n\n')
    return ''.join(out)


# --------------------------------------------------------------------------
# Join bonuses (see tools/joinbonus.py)
# --------------------------------------------------------------------------

def flag_triggers(p):
    """Joining changes something we can't put a number on: per term, whether
    its conditions hold for you but not for their current employer (gain) or
    the other way round (loss)."""
    k = p['key']
    out = []
    for i, f in enumerate(p['flags']):
        mine = joinbonus.flag_condition(f['limits'], mine=True)
        theirs = joinbonus.flag_condition(f['limits'], mine=False)
        out.append(f'advhr_jbx_{k}_{i}_gain_trigger = {{\n\tscope:advhr_recruit = {{\n{mine}\n'
                   f'NOT = {{\n{theirs}\n}}\n\t}}\n}}\n')
        out.append(f'advhr_jbx_{k}_{i}_loss_trigger = {{\n\tscope:advhr_recruit = {{\n{theirs}\n'
                   f'NOT = {{\n{mine}\n}}\n\t}}\n}}\n')
    alts = ''.join(f'\t\tadvhr_jbx_{k}_{i}_{d}_trigger = yes\n'
                   for i in range(len(p['flags'])) for d in ('gain', 'loss'))
    out.append(f'advhr_jbx_{k}_trigger = {{\n\tOR = {{\n{alts}\t}}\n}}\n')
    return ''.join(out)


def jb_value(k, i=None):
    return f'advhr_jb_{k}' if i is None else f'advhr_jb_{k}_{i}'


def gen_values(positions):
    out = [HEADER,
           '# Aptitude bonuses that depend on the employer, copied from each position\'s\n'
           '# aptitude formula by tools/joinbonus.py. Evaluated in the recruit\'s scope, with\n'
           '# scope:advhr_employer = you and scope:advhr_recruit = the recruit saved.\n'
           '# Each value is a copied term with you as employer, minus the same term as it\n'
           '# applies to the recruit now.\n'
           '#   advhr_jbg_<position>_<n>  one term (if/else chain); advhr_jb_<position> = their sum\n'
           '#   advhr_jb_<position>_<n>   one bonus of a term, for the breakdown lines\n\n']

    def diff(name, block):
        mine = joinbonus.serialize(joinbonus.rewrite(block, mine=True), 2)
        theirs = joinbonus.serialize(joinbonus.rewrite(block, mine=False), 2)
        return (f'{name} = {{\n'
                f'\tadd = {{\n\t\tvalue = 0\n{mine}\t}}\n'
                f'\tsubtract = {{\n\t\tvalue = 0\n{theirs}\t}}\n}}\n')

    for p in positions:
        k = p['key']
        if not p['terms']:
            continue
        out.append(f'# {p["source"]}\n')
        for j, group in enumerate(p['groups']):
            out.append(diff(f'advhr_jbg_{k}_{j}', group))
        total = ''.join(f'\tadd = advhr_jbg_{k}_{j}\n' for j in range(len(p['groups'])))
        out.append(f'{jb_value(k)} = {{\n\tvalue = 0\n{total}}}\n')
        for i, term in enumerate(p['terms']):
            out.append(diff(jb_value(k, i), term['block']))
        out.append('\n')
    return ''.join(out)


def level_trigger(p, pred):
    """Trigger body: the recruit's level and net bonus satisfy pred(shown, may, L, n)."""
    k, var = p['key'], jb_value(p['key'])
    alts = []
    for L in range(5):
        cond = joinbonus.range_condition(var, joinbonus.ranges(L, p['bp'], pred))
        if cond == '':
            continue
        lvl = f'scope:advhr_recruit.aptitude:{k} = {L}'
        alts.append(f'AND = {{ {lvl} }}' if cond is None else
                    f'AND = {{ {lvl} scope:advhr_recruit = {{ {cond} }} }}')
    if not alts:
        return '\talways = no\n'
    return '\tOR = {\n' + ''.join(f'\t\t{a}\n' for a in alts) + '\t}\n'


def join_triggers(p):
    """Shown level (eff0-4), level change, uncertainty and direction for one position."""
    k = p['key']
    out = []
    for t in range(5):
        out.append(f'advhr_eff{t}_{k}_trigger = {{\n'
                   + level_trigger(p, lambda s, m, L, n, t=t: s == t) + '}\n')
    out.append(f'advhr_chg_{k}_trigger = {{\n' + level_trigger(p, lambda s, m, L, n: s != L) + '}\n')
    out.append(f'advhr_may_{k}_trigger = {{\n' + level_trigger(p, lambda s, m, L, n: m) + '}\n')
    out.append(f'advhr_jup_{k}_trigger = {{ scope:advhr_recruit = {{ {jb_value(k)} > 0 }} }}\n')
    out.append(f'advhr_jdown_{k}_trigger = {{ scope:advhr_recruit = {{ {jb_value(k)} < 0 }} }}\n')
    return ''.join(out)


# --------------------------------------------------------------------------
# Customizable localization (root = you, scope:second = the recruit)
# --------------------------------------------------------------------------

SETUP = 'setup_scope = { save_scope_as = advhr_employer scope:second = { save_scope_as = advhr_recruit } }'


def custom_loc(name, entries):
    """entries: list of (setup, trigger_lines, loc_key). A fallback to the empty key is added."""
    out = [f'{name} = {{\n\ttype = character\n']
    for setup, trigger, key in entries:
        out.append('\ttext = {\n')
        out.append(f'\t\t{setup}\n')
        out.append('\t\ttrigger = {\n' + ''.join(f'\t\t\t{t}\n' for t in trigger) + '\t\t}\n')
        out.append(f'\t\tlocalization_key = {key}\n\t}}\n')
    out.append('\ttext = {\n\t\tfallback = yes\n\t\tlocalization_key = advhr_empty\n\t}\n}\n')
    return ''.join(out)


def gen_custom_loc(positions):
    out = [HEADER,
           '# Called from the dummy trait description as\n'
           f"#   [GetPlayer.Custom2('<name>', {RECRUIT_ARG})]\n"
           '# root = you (the employer), scope:second = the recruit.\n'
           '# Each returns one line of the report, or an empty string.\n\n']

    out.append(custom_loc('advhr_hdr_open', [
        (SETUP, ['advhr_any_open_trigger = yes'], 'advhr_open_header')]))
    # Filled header: with Ctrl held, whenever anything is filled; otherwise only if
    # the recruit is an upgrade somewhere (the only filled lines shown then).
    out.append(custom_loc('advhr_hdr_filled_all', [
        (SETUP, ['advhr_any_filled_trigger = yes', 'advhr_any_open_trigger = yes'], 'advhr_filled_header_spaced'),
        (SETUP, ['advhr_any_filled_trigger = yes'], 'advhr_filled_header')]))
    out.append(custom_loc('advhr_hdr_filled_up', [
        (SETUP, ['advhr_any_better_trigger = yes', 'advhr_any_open_trigger = yes'], 'advhr_filled_header_spaced'),
        (SETUP, ['advhr_any_better_trigger = yes'], 'advhr_filled_header')]))
    # "Hold Ctrl" hint, shown (without Ctrl) whenever something is filled or a
    # line has a join-bonus marker.
    spaced = 'OR = { advhr_any_open_trigger = yes advhr_any_better_trigger = yes }'
    out.append(custom_loc('advhr_hint_filled', [
        (SETUP, ['advhr_any_filled_trigger = yes', 'advhr_any_jb_trigger = yes', spaced], 'advhr_ctrl_hint_both_spaced'),
        (SETUP, ['advhr_any_filled_trigger = yes', 'advhr_any_jb_trigger = yes'], 'advhr_ctrl_hint_both'),
        (SETUP, ['advhr_any_filled_trigger = yes', spaced], 'advhr_ctrl_hint_spaced'),
        (SETUP, ['advhr_any_filled_trigger = yes'], 'advhr_ctrl_hint'),
        (SETUP, ['advhr_any_jb_trigger = yes', spaced], 'advhr_ctrl_hint_jb_spaced'),
        (SETUP, ['advhr_any_jb_trigger = yes'], 'advhr_ctrl_hint_jb')]))
    out.append(custom_loc('advhr_hdr_none', [
        (SETUP, ['NOR = { advhr_any_open_trigger = yes advhr_any_filled_trigger = yes }'], 'advhr_none')]))
    out.append('\n')

    for p in positions:
        k = p['key']
        for lvl in LEVELS:
            # Cheapest checks first. With join bonuses, sorted by the level shown.
            level = (f'advhr_eff{lvl}_{k}_trigger = yes' if p['terms'] else
                     f'scope:advhr_recruit.aptitude:{k} = {lvl}')
            out.append(custom_loc(f'advhr_o{lvl}_{k}', [
                (SETUP, [f'can_employ_court_position_type = {k}', level,
                         f'advhr_cand_{k}_trigger = yes'], f'advhr_open_{k}')]))
        # Filled positions are few, so they are listed in position order (not
        # sorted by aptitude), which keeps the report string a fraction of the size.
        setup = ('setup_scope = { save_scope_as = advhr_employer scope:second = { save_scope_as = advhr_recruit } '
                 f'court_position:{k} ?= {{ save_scope_as = advhr_holder }} }}')
        base = [f'employs_court_position = {k}',
                f'advhr_filled_{k}_trigger = yes',
                'exists = scope:advhr_holder']
        if p['terms']:
            # Compare the level shown (with join bonus) against the holder's.
            def cmp(op):
                return ('OR = { ' + ' '.join(f'AND = {{ advhr_eff{t}_{k}_trigger = yes '
                                             f'scope:advhr_holder.aptitude:{k} {op} {t} }}'
                                             for t in range(5)) + ' }')
            better, worse, same = cmp('<'), cmp('>'), cmp('=')
        else:
            better = f'scope:advhr_recruit.aptitude:{k} > scope:advhr_holder.aptitude:{k}'
            worse = f'scope:advhr_recruit.aptitude:{k} < scope:advhr_holder.aptitude:{k}'
            same = f'scope:advhr_recruit.aptitude:{k} = scope:advhr_holder.aptitude:{k}'
        # Upgrades: always shown.
        out.append(custom_loc(f'advhr_fb_{k}', [
            (setup, base + [better], f'advhr_filled_better_{k}')]))
        # Worse / same: only called while Ctrl is held.
        out.append(custom_loc(f'advhr_fx_{k}', [
            (setup, base + [worse], f'advhr_filled_worse_{k}'),
            (setup, base + [same], f'advhr_filled_same_{k}')]))
        if p['terms']:
            out.append(join_custom_loc(p))
        elif p['flags']:
            out.append(flag_custom_loc(p))
    return ''.join(out)


def label_custom_locs(k, items):
    """Labels naming the domicile building behind a bonus: the one your
    domicile (gain) or the recruit's current lord's (loss) actually has."""
    out = []
    for i, item in enumerate(items):
        if not item['candidates']:
            continue
        fallback = (SETUP, ['always = yes'], f'advhr_lblfb_{k}_{i}')
        out.append(custom_loc(f'advhr_lblg_{k}_{i}', [
            (SETUP, [f'scope:advhr_employer.domicile ?= {{ has_domicile_building = {b} }}'], f'advhr_dbl_{b}')
            for b in item['candidates']] + [fallback]))
        out.append(custom_loc(f'advhr_lbll_{k}_{i}', [
            (SETUP, [f'scope:advhr_recruit = {{ OR = {{ employer.domicile ?= {{ has_domicile_building = {b} }} '
                     f'liege.domicile ?= {{ has_domicile_building = {b} }} }} }}'], f'advhr_dbl_{b}')
            for b in item['candidates']] + [fallback]))
    return ''.join(out)


def flag_custom_loc(p):
    """Positions whose join bonus can't be computed: a marker (Ctrl: a short
    note) and, in the breakdown, which sources are gained or lost."""
    k = p['key']
    out = [custom_loc(f'advhr_sx_{k}', [(SETUP, [f'advhr_jbx_{k}_trigger = yes'], f'advhr_sx_{k}_flag')]),
           custom_loc(f'advhr_sxc_{k}', [(SETUP, [f'advhr_jbx_{k}_trigger = yes'], f'advhr_sxc_{k}_up')]),
           label_custom_locs(k, p['flags'])]
    for i in range(len(p['flags'])):
        out.append(custom_loc(f'advhr_src_{k}_{i}', [
            (SETUP, [f'advhr_jbx_{k}_{i}_gain_trigger = yes'], f'advhr_src_gain_{k}_{i}'),
            (SETUP, [f'advhr_jbx_{k}_{i}_loss_trigger = yes'], f'advhr_src_loss_{k}_{i}')]))
    return ''.join(out)


# A loc data function evaluating a script value doesn't see the custom loc's
# saved scopes (tested: always 0), so the setup computes the value and saves it
# with save_scope_value_as; the text reads it back by name from the top scope
# (SCOPE.GetValue; a bare advhr_value.GetValue is not a data function).
VALUE_TEXT = "[SCOPE.GetValue('advhr_value')|0]"
# The number format has no plus sign, so gains get one written in front.
GAIN_TEXT = f'#P +{VALUE_TEXT}#!'
LOSS_TEXT = f'#N {VALUE_TEXT}#!'


def value_setup(value):
    return ('setup_scope = { save_scope_as = advhr_employer scope:second = { save_scope_as = advhr_recruit '
            f'save_scope_value_as = {{ name = advhr_value value = {value} }} }} }}')


def join_custom_loc(p):
    """Level shown, its suffix, and the source lines of the nested breakdown."""
    k = p['key']
    out = [custom_loc(f'advhr_lv_{k}', [
        (SETUP, [f'advhr_eff{t}_{k}_trigger = yes'], f'advhr_lv{t}') for t in LEVELS])]
    entries = []
    for d in ('up', 'down'):
        for now in (True, False):
            for may in (True, False):
                trig = [f'advhr_j{d}_{k}_trigger = yes',
                        f'advhr_chg_{k}_trigger = {"yes" if now else "no"}',
                        f'advhr_may_{k}_trigger = {"yes" if may else "no"}']
                entries.append((value_setup(jb_value(k)), trig, sx_key(k, d, now, may)))
    out.append(custom_loc(f'advhr_sx_{k}', entries))
    # Compact form (Ctrl not held): just a marker linking to the breakdown.
    out.append(custom_loc(f'advhr_sxc_{k}', [
        (SETUP, [f'advhr_jup_{k}_trigger = yes'], f'advhr_sxc_{k}_up'),
        (SETUP, [f'advhr_jdown_{k}_trigger = yes'], f'advhr_sxc_{k}_down')]))
    out.append(label_custom_locs(k, p['terms']))
    for i in range(len(p['terms'])):
        v = jb_value(k, i)
        out.append(custom_loc(f'advhr_src_{k}_{i}', [
            (value_setup(v), [f'scope:advhr_recruit = {{ {v} > 0 }}'], f'advhr_src_gain_{k}_{i}'),
            (value_setup(v), [f'scope:advhr_recruit = {{ {v} < 0 }}'], f'advhr_src_loss_{k}_{i}')]))
    return ''.join(out)


def sx_key(k, direction, now, may):
    return f'advhr_sx_{k}_{direction}' + ('_now' if now else '') + ('_may' if may else '')


# --------------------------------------------------------------------------
# Localization
# --------------------------------------------------------------------------

def expr(name):
    return f"GetPlayer.Custom2('{name}', {RECRUIT_ARG})"


def call(name):
    return f'[{expr(name)}]'


def ctrl_only(name):
    """Line shown only while Ctrl is held (IsCtrlDown updates live in tooltips)."""
    return f"[Select_CString( IsCtrlDown, {expr(name)}, '' )]"


def gen_loc(positions):
    report = [call('advhr_hdr_open')]
    report += [call(f'advhr_o{lvl}_{p["key"]}') for lvl in LEVELS for p in positions]
    report += [f"[Select_CString( IsCtrlDown, {expr('advhr_hdr_filled_all')}, {expr('advhr_hdr_filled_up')} )]"]
    for p in positions:
        report += [call(f'advhr_fb_{p["key"]}'), ctrl_only(f'advhr_fx_{p["key"]}')]
    report += [f"[Select_CString( IsCtrlDown, '', {expr('advhr_hint_filled')} )]"]
    report += [call('advhr_hdr_none')]

    out = ['l_english:\n',
           ' # GENERATED by tools/generate.py - edit the templates there, not this file.\n',
           f' {TRAIT}_name:0 "Aptitudes"\n',
           f' {TRAIT}_label:0 "Recruit Preview"\n',
           f' {TRAIT}_desc:0 "A character\'s aptitude for each of your positions."\n',
           f' advhr_report:0 "{"".join(report)}"\n',
           f' {TRAIT}_character_desc:0 "$advhr_report$"\n',
           f' {GUEST_TRAIT}_character_desc:0 "#X @warning_icon! Arrives as a guest.#! '
           f'Recruiting them will cost gold.{NL}{NL}$advhr_report$"\n',
           ' advhr_empty:0 ""\n',
           ' advhr_open_header:0 "#bold Open positions#!"\n',
           f' advhr_filled_header:0 "#bold Filled positions#!"\n',
           f' advhr_filled_header_spaced:0 "{NL}{NL}#bold Filled positions#!"\n',
           ' advhr_none:0 "#weak Not eligible for any of your positions#!"\n',
           f' advhr_ctrl_hint:0 "#weak Hold Ctrl to compare with all filled positions#!"\n',
           f' advhr_ctrl_hint_spaced:0 "{NL}{NL}$advhr_ctrl_hint$"\n',
           f' advhr_ctrl_hint_both:0 "#weak Hold Ctrl to compare with all filled positions and see bonuses after joining (@{MARKER_ICON}!)#!"\n',
           f' advhr_ctrl_hint_both_spaced:0 "{NL}{NL}$advhr_ctrl_hint_both$"\n',
           f' advhr_ctrl_hint_jb:0 "#weak Hold Ctrl to see bonuses after joining (@{MARKER_ICON}!)#!"\n',
           f' advhr_ctrl_hint_jb_spaced:0 "{NL}{NL}$advhr_ctrl_hint_jb$"\n']
    for p in positions:
        k = p['key']
        bullet = f'{NL}$EFFECT_LIST_BULLET$'
        name = f"[GetCourtPositionType('{k}').GetName]"
        mine = f"[advhr_recruit.GetCourtPositionAptitude( GetCourtPositionType('{k}') )]"
        if p['terms']:
            # Nested calls: the level shown (with join bonus) and its suffix.
            mine = (f"[GetPlayer.Custom2('advhr_lv_{k}', advhr_recruit.Self)]"
                    f"[Select_CString( IsCtrlDown, GetPlayer.Custom2('advhr_sx_{k}', advhr_recruit.Self), "
                    f"GetPlayer.Custom2('advhr_sxc_{k}', advhr_recruit.Self) )]")
        elif p['flags']:
            # Level stays the game's own; only a marker / note is added.
            mine += (f"[Select_CString( IsCtrlDown, GetPlayer.Custom2('advhr_sx_{k}', advhr_recruit.Self), "
                     f"GetPlayer.Custom2('advhr_sxc_{k}', advhr_recruit.Self) )]")
        theirs = (f"[advhr_holder.GetShortUIName] "
                  f"([advhr_holder.GetCourtPositionAptitude( GetCourtPositionType('{k}') )])")
        out.append(f' advhr_open_{k}:0 "{bullet}{name}: {mine}"\n')
        out.append(f' advhr_filled_better_{k}:0 "{bullet}{name}: {mine} #P upgrade#! #weak over#! {theirs}"\n')
        out.append(f' advhr_filled_worse_{k}:0 "{bullet}{name}: {mine} #N worse#! #weak than#! {theirs}"\n')
        out.append(f' advhr_filled_same_{k}:0 "{bullet}{name}: {mine} #weak same as#! {theirs}"\n')
    out += join_loc(positions)
    return ''.join(out)


LEVEL_NAMES = ['terrible', 'poor', 'average', 'good', 'excellent']


def jb_trait(k):
    return f'advhr_jb_{k}'


def join_loc(positions):
    out = [' # Join bonuses\n',
           ' advhr_jb_name:0 "After Joining"\n',
           ' advhr_jb_desc:0 "Aptitude bonuses from your court that a recruit gets once they join."\n',
           ' advhr_jb_footer:0 "#weak Bonuses your court gives this position, minus any they already get '
           'where they are now.#!"\n']
    out += [f' advhr_lv{t}:0 "$aptitude_{LEVEL_NAMES[t]}$"\n' for t in range(5)]
    for p in positions:
        k = p['key']
        if p['flags']:
            link_ = f"#TOOLTIP:GAME_TRAIT,{jb_trait(k)},[advhr_recruit.GetID] #L may change#!#! after joining"
            out.append(f' advhr_sx_{k}_flag:0 " #weak (#!{link_}#weak )#!"\n')
            out.append(f' advhr_sxc_{k}_up:0 " #TOOLTIP:GAME_TRAIT,{jb_trait(k)},[advhr_recruit.GetID] '
                       f'@{MARKER_ICON}!#!"\n')
            name = f"[GetCourtPositionType('{k}').GetName]"
            body = f'#bold {name} after joining your court#!'
            body += ''.join(f"[GetPlayer.Custom2('advhr_src_{k}_{i}', {RECRUIT_ARG})]" for i in range(len(p['flags'])))
            out.append(f' {jb_trait(k)}_character_desc:0 "{body}{NL}{NL}$advhr_jb_footer$"\n')
            for i, f in enumerate(p['flags']):
                gain, loss = term_labels(k, i, f)
                out.append(f' advhr_src_gain_{k}_{i}:0 "{NL}$EFFECT_LIST_BULLET$#P Gains#! {gain}"\n')
                out.append(f' advhr_src_loss_{k}_{i}:0 "{NL}$EFFECT_LIST_BULLET$#N Loses#! {loss}"\n')
                if f['candidates']:
                    out.append(f' advhr_lblfb_{k}_{i}:0 "{desc_text(f)}"\n')
            continue
        if not p['terms']:
            continue
        now = f"[advhr_recruit.GetCourtPositionAptitude( GetCourtPositionType('{k}') )]"
        for d in ('up', 'down'):
            number = GAIN_TEXT if d == 'up' else LOSS_TEXT
            link_ = f"#TOOLTIP:GAME_TRAIT,{jb_trait(k)},[advhr_recruit.GetID] #L {number}#!#! after joining"
            for has_now in (True, False):
                for may in (True, False):
                    parts = ([f'{now} now'] if has_now else []) + [link_]
                    if may:
                        parts.append('may be higher' if d == 'up' else 'may be lower')
                    text = ' #weak (#!' + '#weak , #!'.join(parts) + '#weak )#!'
                    out.append(f' {sx_key(k, d, has_now, may)}:0 "{text}"\n')
        # Marker: vanilla's alert icon (the one on the appoint window's
        # "Powerful agent" warning), linking to the breakdown.
        for d in ('up', 'down'):
            out.append(f' advhr_sxc_{k}_{d}:0 " #TOOLTIP:GAME_TRAIT,{jb_trait(k)},[advhr_recruit.GetID] '
                       f'@{MARKER_ICON}!#!"\n')
        name = f"[GetCourtPositionType('{k}').GetName]"
        body = f'#bold {name} after joining your court#!'
        body += ''.join(f"[GetPlayer.Custom2('advhr_src_{k}_{i}', {RECRUIT_ARG})]" for i in range(len(p['terms'])))
        out.append(f' {jb_trait(k)}_character_desc:0 "{body}{NL}{NL}$advhr_jb_footer$"\n')
        for i, term in enumerate(p['terms']):
            gain, loss = term_labels(k, i, term)
            out.append(f' advhr_src_gain_{k}_{i}:0 "{NL}$EFFECT_LIST_BULLET${GAIN_TEXT} {gain}"\n')
            out.append(f' advhr_src_loss_{k}_{i}:0 "{NL}$EFFECT_LIST_BULLET${LOSS_TEXT} {loss}"\n')
            if term['candidates']:
                out.append(f' advhr_lblfb_{k}_{i}:0 "{desc_text(term)}"\n')
    for b in sorted({b for p in positions for t in p['terms'] + p['flags'] for b in t['candidates']}):
        out.append(f' advhr_dbl_{b}:0 "{building_label(b)}"\n')
    return out


def desc_text(term):
    return f'${term["descs"][0]}$' if term['descs'] else 'Other'


def building_label(b):
    """Linked domicile building name, then its kind as plain text."""
    concept = BUILDING_CONCEPT.get(b, 'domicile_building')
    return f'{link_text("domicile_building", b)} $game_concept_{concept}$'


def link_text(kind, key):
    """A link to the game's own tooltip for what grants a bonus."""
    if kind == 'perk':
        return f"#TOOLTIP:PERK,{key} #L [GetPerk('{key}').GetName( GetPlayer )]#!#!"
    if kind == 'dynasty_perk':
        return f"#TOOLTIP:DYNASTY_PERK,{key} #L [GetDynastyPerk('{key}').GetName]#!#!"
    if kind == 'building':
        return f"#TOOLTIP:BUILDING,{key} #L [GetBuildingType('{key}').GetTypeName]#!#!"
    if kind == 'domicile_building':
        return f"#TOOLTIP:DOMICILE_BUILDING,{key} #L [GetDomicileBuilding('{key}').GetName]#!#!"
    return None


def term_labels(k, i, term):
    """Label text for a gained and a lost bonus. A domicile parameter can come
    from several buildings, so its label is a custom loc that picks the one
    your domicile (gain) or their employer's (loss) actually has."""
    if term['candidates']:
        return (f"[GetPlayer.Custom2('advhr_lblg_{k}_{i}', advhr_recruit.Self)]",
                f"[GetPlayer.Custom2('advhr_lbll_{k}_{i}', advhr_recruit.Self)]")
    kind, key = term['ident'] or (None, None)
    if kind == 'domicile_building':
        text = building_label(key)
    else:
        text = link_text(kind, key) if kind != 'domicile' else None
    return (text or desc_text(term),) * 2


def find_loc(game, key):
    """(key with version, vanilla text) from any English loc file."""
    pat = re.compile(rf'^ ({re.escape(key)}:\d*) "(.*)"\s*$', re.M)
    for path in glob.glob(os.path.join(game, 'localization', 'english', '**', '*.yml'), recursive=True):
        m = pat.search(open(path, encoding='utf-8-sig').read())
        if m:
            return m.group(1), m.group(2)
    sys.exit(f'{key} not found in the game localization')


def gen_replace(game):
    out = ['l_english:\n',
           ' # GENERATED by tools/generate.py. Vanilla text plus the Aptitudes link.\n']
    for hire_key, trait in HIRE_KEYS.items():
        key, vanilla = find_loc(game, hire_key)
        if 'TARGET_CHARACTER' not in vanilla:
            sys.exit(f'{hire_key} no longer uses TARGET_CHARACTER; the link needs it')
        out.append(f' {key} "{vanilla}{link(trait, "TARGET_CHARACTER")}"\n')
    # Recruit to Camp/Court: vanilla description plus the link.
    key, vanilla = find_loc(game, RECRUIT_DESC_KEY)
    if 'recipient' not in vanilla:
        sys.exit(f'{RECRUIT_DESC_KEY} no longer uses recipient; the link needs it')
    out.append(f' {key} "{vanilla}{link(TRAIT, "recipient")}"\n')
    return ''.join(out)


# --------------------------------------------------------------------------
# Trait and GUI
# --------------------------------------------------------------------------

def gen_trait(positions):
    def trait(key, name=f'{TRAIT}_name', generic=f'{TRAIT}_desc'):
        return f'''\
{key} = {{
	category = lifestyle
	shown_in_encyclopedia = no
	shown_in_ruler_designer = no
	name = {name}
	flag = {TRAIT_FLAG} # gui/advhr_trait_tooltip.gui hides the icon and replaces the category label
	icon = diligent.dds # only visible if that GUI tweak is not active
	desc = {{
		first_valid = {{
			triggered_desc = {{
				trigger = {{ NOT = {{ exists = this }} }}
				desc = {generic}
			}}
			desc = {key}_character_desc
		}}
	}}
}}
'''
    return (HEADER +
            '# Dummy traits, never given to anyone. Their tooltips are the nested "Aptitudes"\n'
            '# tooltip opened from a hire line: #TOOLTIP:GAME_TRAIT,<trait>,<character id>.\n'
            '# Root scope of the dynamic desc is the character from that link (the recruit).\n'
            f'# {GUEST_TRAIT} is used for guest arrivals and adds a guest warning.\n\n'
            + trait(TRAIT) + '\n' + trait(GUEST_TRAIT) + '\n'
            + '# advhr_jb_<position>: nested breakdown of the join bonus for one position.\n\n'
            + '\n'.join(trait(jb_trait(p['key']), 'advhr_jb_name', 'advhr_jb_desc')
                        for p in positions if p['terms'] or p['flags']))


def gen_gui(game):
    src = os.path.join(game, 'gui', 'shared', 'cooltip.gui')
    text = open(src, encoding='utf-8-sig').read()
    start = text.index('template character_trait_tooltip {')
    end = text.index('container = {', start)
    tpl = text[start:end].rstrip() + '\n'

    flag = f"Trait.HasFlag( '{TRAIT_FLAG}' )"
    icon = '\t\tblockoverride "header_additions" {\n\t\t\thbox = {\n'
    label = 'text = "[Trait.GetTraitCategoryLabel]"'
    if icon not in tpl or label not in tpl:
        sys.exit('character_trait_tooltip changed in cooltip.gui; update gen_gui()')
    tpl = tpl.replace(icon, icon + f'\t\t\t\tvisible = "[Not( {flag} )]"\n', 1)
    tpl = tpl.replace(label, f"text = \"[Select_CString( {flag}, Localize( '{TRAIT}_label' ), "
                             "Trait.GetTraitCategoryLabel )]\"", 1)
    return ('# GENERATED by tools/generate.py from vanilla gui/shared/cooltip.gui.\n'
            '# Copy of the character_trait_tooltip template with two changes for traits\n'
            f'# flagged {TRAIT_FLAG}: the icon is hidden and the category label is\n'
            '# replaced. Every other trait renders exactly as in vanilla.\n\n' + tpl)


MARKER_ICON = 'advhr_alert_icon'


def gen_texticons(game):
    """A smaller copy of vanilla's alert_icon for the join-bonus marker."""
    text = open(os.path.join(game, 'gui', 'texticons.gui'), encoding='utf-8-sig').read()
    m = re.search(r'icon = alert_icon\s+iconsize = \{\s+texture = ("[^"]+")', text)
    if not m:
        sys.exit('alert_icon not found in gui/texticons.gui; update gen_texticons()')
    return ('# GENERATED by tools/generate.py: vanilla alert_icon at a smaller size.\n\n'
            f'texticon = {{\n\ticon = {MARKER_ICON}\n\ticonsize = {{\n'
            f'\t\ttexture = {m.group(1)}\n\t\tsize = {{ 18 18 }}\n\t\toffset = {{ 0 4 }}\n'
            '\t\tfontsize = 16\n\t}\n}\n')


# --------------------------------------------------------------------------

def write(path, text, bom=True):
    """CK3 script/loc/gui files want UTF-8 with BOM; .mod descriptors don't."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8-sig' if bom else 'utf-8', newline='\n') as f:
        f.write(text)


def find_game(path):
    if path:
        candidates = [path]
    else:
        candidates = GAME_CANDIDATES
    for c in candidates:
        if os.path.isdir(os.path.join(c, POSITIONS_DIR)):
            return c
    sys.exit('CK3 game folder not found. Pass it as the first argument, e.g.\n'
             '  python tools/generate.py "<Steam>/steamapps/common/Crusader Kings III/game"')


def descriptor_value(folder, key):
    """A value from a mod folder's descriptor.mod, or None."""
    path = os.path.join(folder, 'descriptor.mod')
    if not os.path.isfile(path):
        return None
    m = re.search(rf'^{key}\s*=\s*"([^"]*)"', open(path, encoding='utf-8-sig').read(), re.M)
    return m.group(1) if m else None


def write_patch(out_dir, game, positions, mods):
    """A small mod that replaces the position-list files of the main mod.

    Only these files depend on the list of positions: five for the
    Aptitudes report (with the join bonuses), and the appoint window, which lists full-time positions
    (including any the other mods add) for Current officers. A file at the same
    path in a mod that loads later replaces the main mod's copy; listing the
    main mod as a dependency makes the launcher load the patch after it.
    """
    main_name = descriptor_value(MOD_ROOT, 'name')
    version = descriptor_value(MOD_ROOT, 'version') or '0.1.0'
    supported = descriptor_value(MOD_ROOT, 'supported_version') or '*'
    included = [descriptor_value(m, 'name') or os.path.basename(os.path.normpath(m)) for m in mods]

    files = {
        os.path.relpath(OUT_TRIGGERS, MOD_ROOT): gen_triggers(positions),
        os.path.relpath(OUT_CUSTOM_LOC, MOD_ROOT): gen_custom_loc(positions),
        os.path.relpath(OUT_LOC, MOD_ROOT): gen_loc(positions),
        os.path.relpath(OUT_VALUES, MOD_ROOT): gen_values(positions),
        os.path.relpath(OUT_TRAIT, MOD_ROOT): gen_trait(positions),
        os.path.relpath(OUT_APPOINT_GUI, MOD_ROOT): appoint.gen_window(game, appoint.job_positions(game, mods)),
    }
    for rel, text in files.items():
        write(os.path.join(out_dir, rel), text)

    descriptor = (f'version="{version}"\n'
                  'tags={\n\t"Gameplay"\n\t"Interface"\n}\n'
                  f'name="{PATCH_NAME}"\n'
                  f'dependencies={{\n\t"{main_name}"\n}}\n'
                  f'supported_version="{supported}"\n')
    write(os.path.join(out_dir, 'descriptor.mod'), descriptor, bom=False)
    # The launcher finds mods through a .mod file next to the mod folder.
    launcher_file = os.path.join(os.path.dirname(os.path.abspath(out_dir)),
                                 os.path.basename(os.path.normpath(out_dir)) + '.mod')
    write(launcher_file, descriptor + f'path="{os.path.abspath(out_dir).replace(os.sep, "/")}"\n', bom=False)

    print(f'Patch written to {os.path.abspath(out_dir)}')
    print(f'  includes positions from: {", ".join(included)}')
    print(f'Enable "{PATCH_NAME}" in the launcher, directly below "{main_name}".')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('game', nargs='?', help='CK3 game folder (the one containing common/); found automatically '
                                           'in the usual Steam locations')
    ap.add_argument('--mod', action='append', default=[],
                    help='other mod folder to add court positions from (repeatable); writes a patch mod')
    ap.add_argument('--patch-dir', default=os.path.join(USER_MOD_DIR, PATCH_FOLDER),
                    help=f'where to write the patch (default: {os.path.join(USER_MOD_DIR, PATCH_FOLDER)})')
    args = ap.parse_args()

    game = find_game(args.game)
    for m in args.mod:
        if not os.path.isdir(m):
            sys.exit(f'Mod folder not found: {m}')
    positions = load_positions(game, args.mod)
    print(f'{game}\n{len(positions)} court position types, '
          f'{sum(1 for p in positions if p["terms"])} with join bonuses')
    for p in positions:
        for w in p['warnings']:
            print(f'  {p["key"]}: {w}')

    if args.mod:
        write_patch(args.patch_dir, game, positions, args.mod)
        return

    write(OUT_TRIGGERS, gen_triggers(positions))
    write(OUT_CUSTOM_LOC, gen_custom_loc(positions))
    write(OUT_TRAIT, gen_trait(positions))
    write(OUT_VALUES, gen_values(positions))
    write(OUT_GUI, gen_gui(game))
    write(OUT_TEXTICONS, gen_texticons(game))
    write(OUT_LOC, gen_loc(positions))
    write(OUT_REPLACE, gen_replace(game))
    jobs = appoint.job_positions(game)
    write(OUT_APPOINT_GUI, appoint.gen_window(game, jobs))
    write(OUT_APPOINT_LOC, appoint.gen_loc())
    print(f'{len(jobs)} full-time position types')
    for path in (OUT_TRIGGERS, OUT_VALUES, OUT_CUSTOM_LOC, OUT_TRAIT, OUT_GUI, OUT_TEXTICONS, OUT_LOC, OUT_REPLACE,
                 OUT_APPOINT_GUI, OUT_APPOINT_LOC):
        print('wrote', os.path.relpath(path, MOD_ROOT))


if __name__ == '__main__':
    main()
