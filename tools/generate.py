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
OUT_CUSTOM_LOC = os.path.join(MOD_ROOT, 'common', 'customizable_localization', 'advhr_generated_custom_loc.txt')
OUT_TRAIT = os.path.join(MOD_ROOT, 'common', 'traits', 'advhr_traits.txt')
OUT_GUI = os.path.join(MOD_ROOT, 'gui', 'advhr_trait_tooltip.gui')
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


def load_positions(game, mods):
    positions = {}
    for path in collect_position_files(game, mods):
        for key, op, val in pdx.parse_file(path):
            if op != '=' or not isinstance(val, list):
                continue
            positions[key] = {  # later definitions replace earlier ones
                'key': key,
                'sort_order': sort_order(val),
                'source': os.path.relpath(path, os.path.dirname(path) + '/../../..'),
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
        out.append(f'advhr_better_{k}_trigger = {{\n'
                   f'\tadvhr_filled_{k}_trigger = yes\n'
                   f'\tcourt_position:{k} = {{ aptitude:{k} < scope:advhr_recruit.aptitude:{k} }}\n}}\n\n')
    for kind in ('open', 'filled', 'better'):
        out.append(f'advhr_any_{kind}_trigger = {{\n\tOR = {{\n')
        out.extend(f'\t\tadvhr_{kind}_{p["key"]}_trigger = yes\n' for p in positions)
        out.append('\t}\n}\n\n')
    return ''.join(out)


# --------------------------------------------------------------------------
# Customizable localization (root = you, scope:second = the recruit)
# --------------------------------------------------------------------------

SETUP = 'setup_scope = { scope:second = { save_scope_as = advhr_recruit } }'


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
    # "Hold Ctrl" hint, shown (without Ctrl) whenever something is filled.
    out.append(custom_loc('advhr_hint_filled', [
        (SETUP, ['advhr_any_filled_trigger = yes',
                 'OR = { advhr_any_open_trigger = yes advhr_any_better_trigger = yes }'], 'advhr_ctrl_hint_spaced'),
        (SETUP, ['advhr_any_filled_trigger = yes'], 'advhr_ctrl_hint')]))
    out.append(custom_loc('advhr_hdr_none', [
        (SETUP, ['NOR = { advhr_any_open_trigger = yes advhr_any_filled_trigger = yes }'], 'advhr_none')]))
    out.append('\n')

    for p in positions:
        k = p['key']
        for lvl in LEVELS:
            # Cheapest checks first.
            out.append(custom_loc(f'advhr_o{lvl}_{k}', [
                (SETUP, [f'can_employ_court_position_type = {k}',
                         f'scope:advhr_recruit.aptitude:{k} = {lvl}',
                         f'advhr_cand_{k}_trigger = yes'], f'advhr_open_{k}')]))
        # Filled positions are few, so they are listed in position order (not
        # sorted by aptitude), which keeps the report string a fraction of the size.
        setup = ('setup_scope = { scope:second = { save_scope_as = advhr_recruit } '
                 f'court_position:{k} ?= {{ save_scope_as = advhr_holder }} }}')
        base = [f'employs_court_position = {k}',
                f'advhr_filled_{k}_trigger = yes',
                'exists = scope:advhr_holder']
        # Upgrades: always shown.
        out.append(custom_loc(f'advhr_fb_{k}', [
            (setup, base + [f'scope:advhr_recruit.aptitude:{k} > scope:advhr_holder.aptitude:{k}'],
             f'advhr_filled_better_{k}')]))
        # Worse / same: only called while Ctrl is held.
        out.append(custom_loc(f'advhr_fx_{k}', [
            (setup, base + [f'scope:advhr_recruit.aptitude:{k} < scope:advhr_holder.aptitude:{k}'],
             f'advhr_filled_worse_{k}'),
            (setup, base + [f'scope:advhr_recruit.aptitude:{k} = scope:advhr_holder.aptitude:{k}'],
             f'advhr_filled_same_{k}')]))
    return ''.join(out)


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
           f' advhr_ctrl_hint_spaced:0 "{NL}{NL}#weak Hold Ctrl to compare with all filled positions#!"\n']
    for p in positions:
        k = p['key']
        bullet = f'{NL}$EFFECT_LIST_BULLET$'
        name = f"[GetCourtPositionType('{k}').GetName]"
        mine = f"[advhr_recruit.GetCourtPositionAptitude( GetCourtPositionType('{k}') )]"
        theirs = (f"[advhr_holder.GetShortUIName] "
                  f"([advhr_holder.GetCourtPositionAptitude( GetCourtPositionType('{k}') )])")
        out.append(f' advhr_open_{k}:0 "{bullet}{name}: {mine}"\n')
        out.append(f' advhr_filled_better_{k}:0 "{bullet}{name}: {mine} #P upgrade#! #weak over#! {theirs}"\n')
        out.append(f' advhr_filled_worse_{k}:0 "{bullet}{name}: {mine} #N worse#! #weak than#! {theirs}"\n')
        out.append(f' advhr_filled_same_{k}:0 "{bullet}{name}: {mine} #weak same as#! {theirs}"\n')
    return ''.join(out)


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

def gen_trait():
    def trait(key):
        return f'''\
{key} = {{
	category = lifestyle
	shown_in_encyclopedia = no
	shown_in_ruler_designer = no
	name = {TRAIT}_name
	flag = {TRAIT_FLAG} # gui/advhr_trait_tooltip.gui hides the icon and replaces the category label
	icon = diligent.dds # only visible if that GUI tweak is not active
	desc = {{
		first_valid = {{
			triggered_desc = {{
				trigger = {{ NOT = {{ exists = this }} }}
				desc = {TRAIT}_desc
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
            + trait(TRAIT) + '\n' + trait(GUEST_TRAIT))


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

    Only these four files depend on the list of positions: three for the
    Aptitudes report, and the appoint window, which lists full-time positions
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
    print(f'Enable "{PATCH_NAME}" in the launcher, below "{main_name}".')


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
    print(f'{game}\n{len(positions)} court position types')

    if args.mod:
        write_patch(args.patch_dir, game, positions, args.mod)
        return

    write(OUT_TRIGGERS, gen_triggers(positions))
    write(OUT_CUSTOM_LOC, gen_custom_loc(positions))
    write(OUT_TRAIT, gen_trait())
    write(OUT_GUI, gen_gui(game))
    write(OUT_LOC, gen_loc(positions))
    write(OUT_REPLACE, gen_replace(game))
    jobs = appoint.job_positions(game)
    write(OUT_APPOINT_GUI, appoint.gen_window(game, jobs))
    write(OUT_APPOINT_LOC, appoint.gen_loc())
    print(f'{len(jobs)} full-time position types')
    for path in (OUT_TRIGGERS, OUT_CUSTOM_LOC, OUT_TRAIT, OUT_GUI, OUT_LOC, OUT_REPLACE,
                 OUT_APPOINT_GUI, OUT_APPOINT_LOC):
        print('wrote', os.path.relpath(path, MOD_ROOT))


if __name__ == '__main__':
    main()
