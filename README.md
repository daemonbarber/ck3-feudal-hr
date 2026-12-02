# Feudal HR: Recruit Aptitudes

For Crusader Kings III 1.21.

This mod adds an **Aptitudes** link to the "will join your court" (or camp)
line of any hiring option. Hover it to see how the recruit would do in each of
your positions:

![The Aptitudes tooltip on a tavern recruit](docs/aptitudes_tooltip.png)

Open positions are sorted best fit first. Filled positions only show up when the
recruit would beat whoever has the job now; hold Ctrl to see the rest. Positions
the recruit doesn't qualify for are left out.

Aptitude bonuses the recruit gains or loses by joining you (your estate or
camp upgrades, perks, house aspirations, being your friend, minus anything
their current lord gives them) are marked with an alert icon. Hover the icon
for the list of bonuses, or hold Ctrl to see the change on every line, e.g.
"Good (Average now, +30 after joining)". A new level is only shown when it is
certain; otherwise the line says the level may be higher or lower.

![The After Joining breakdown for a Personal Physician](docs/after_joining_tooltip.png)

Recruits who arrive as guests ("moves to stay at your camp") get a warning that
recruiting a guest costs gold. Guests already in your court get the link on
their Recruit button too.

When you appoint someone to a position, a **Current officers** link next to the
sort button lists the people already holding a full-time position, with their
current role and aptitude and how they'd do in the new one. They'd have to be
removed from their current position first.

![The Current officers tooltip in the appoint window](docs/current_officers_tooltip.png)

## Things to know

- **Bonuses after joining are read from the position formulas.** The mod
  copies only the parts of each aptitude formula that depend on the employer.
  If another mod changes those parts, the note can be off unless you build the
  Extra Positions patch with it (see below). The main level shown before the
  bonus is always the game's own. Skill changes a recruit gets from joining
  aren't counted.
- **Most hires get the link.** If you find one that doesn't, open an issue or
  leave a comment on the Workshop page.
- **Compatibility.** The mod replaces the vanilla "will join your court",
  "moves to stay at your court", "joins your court" and travel entourage
  recruit texts, the Recruit to Court/Camp description, the trait tooltip
  layout and the court position appoint window. If another mod changes the
  same thing, whichever loads last wins: you lose the Aptitudes link on those
  lines, the Recruit Preview look of the tooltip, the Current officers link, or
  the other mod's change. Nothing breaks beyond that, so load this mod before
  such mods to keep their changes.

## Positions from other mods

Only vanilla positions are included. If another mod adds positions or changes
how existing positions' aptitude is calculated, you can build a small patch
that includes them, so the bonuses after joining match that mod's formulas.
You'll need [Python](https://www.python.org/downloads/) and a copy of this
repository (**Code → Download ZIP** on GitHub). From the repository folder, run:

```
python tools/generate.py --mod "<path to the other mod>"
```

Repeat `--mod` for each mod you want to include. Workshop mods are in
`steamapps/workshop/content/1158310/<mod id>`.

This creates **Feudal HR: Extra Positions** in your CK3 mod folder. Enable
it in the launcher directly below this mod, and only together with the mods it
was built from. Rebuild it when you add or remove one of them.

If CK3 isn't installed in the usual Steam folder, pass the game folder first:

```
python tools/generate.py "<Steam>/steamapps/common/Crusader Kings III/game" --mod "<path to the other mod>"
```

## For modders

### What the mod overrides

Most of the mod lives in its own files with an `advhr_` prefix and can't
conflict with anything. These are the parts that replace vanilla content, and
so can clash with other mods:

| What | Where | Vanilla source |
| --- | --- | --- |
| Hire lines with the Aptitudes link: `ADD_COURTIER_TO_MY_COURT`, `I_GET_A_VISITOR`, `ENTERS_MY_SERVICE`, `ADD_COMPANION_EFFECT`, `I_ADD_COMPANION_EFFECT`, `recruit_guest_interaction_desc` | `localization/replace/english/advhr_replace_l_english.yml` | the same keys in `localization/english` |
| `character_trait_tooltip` template | `gui/advhr_trait_tooltip.gui` | `gui/shared/cooltip.gui` |
| Court position appoint window (whole file) | `gui/window_court_position_appoint.gui` | the same file |

The bonuses after joining are copies of parts of vanilla's position formulas
(`common/court_positions/types`), in `common/script_values/advhr_generated_values.txt`.
They don't replace anything, but if your mod changes those formulas, build the
Extra Positions patch with it (see above) so the copies match.

### How it works

The game files are generated from vanilla by `tools/generate.py`; the
docstrings in `tools/` explain each part. A few details that aren't obvious:

- Event option tooltips only render the game's built-in nested tooltip types,
  so the report is the tooltip of a dummy trait (`advhr_aptitudes`, never given
  to anyone), opened with `#TOOLTIP:GAME_TRAIT,advhr_aptitudes,<character id>`.
- `gui/advhr_trait_tooltip.gui` is a copy of vanilla's `character_trait_tooltip`
  template that hides that trait's icon and category label. Other traits are
  untouched.
- Each line of the report is a customizable localization call on the player
  with the recruit as the second scope. Eligibility uses vanilla's
  `would_be_valid_for_court_position`.
- Bonuses after joining (`tools/joinbonus.py`): each position's aptitude
  formula is scanned for statements that check `liege`, `employer` or
  `liege_or_court_owner` from the character's own scope. Those statements are
  copied twice into script values, once pointed at the player and once
  unchanged, and the difference is the bonus. They're split per `desc` so each
  source gets its own line. Since only the aptitude level is available to
  script, the level shown changes only when the bonus is at least the distance
  between the level boundaries involved.
- Values computed in a custom localization's `setup_scope` (with
  `save_scope_value_as`) are read in its text with `[SCOPE.GetValue('name')]`;
  `MakeScope.ScriptValue` doesn't see the saved scopes.
- The Extra Positions patch replaces the files that depend on the list of
  positions (`advhr_generated_triggers.txt`, `advhr_generated_values.txt`,
  `advhr_generated_custom_loc.txt`, `advhr_generated_l_english.yml`,
  `advhr_traits.txt` and the appoint window) and depends on this mod so it
  loads after it.
- GUI files can't call scripted triggers, so the appoint window has the list
  of full-time positions written into it. The generator reads it from
  vanilla's `court_position_does_not_already_have_a_job_trigger`, or from the
  other mods' versions of it when building the patch.
