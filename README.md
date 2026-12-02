# Feudal HR: Recruit Aptitudes

For Crusader Kings III 1.21.

This mod adds an **Aptitudes** link to the "will join your court" (or camp)
line of any hiring option. Hover it to see how the recruit would do in each of
your positions:

![The Aptitudes tooltip on a tavern recruit](docs/aptitudes_tooltip.png)

Open positions are sorted best fit first. Filled positions only show up when the
recruit would beat whoever has the job now; hold Ctrl to see the rest. Positions
the recruit doesn't qualify for are left out.

Some events bring people in as guests ("moves to stay at your camp") rather
than hiring them, and recruiting a guest costs gold. Their tooltip warns you of
that. Guests already in your court get the link on their Recruit button too.

When you appoint someone to a position, a **Current officers** link next to the
sort button lists the people already holding a full-time position, with their
current role and aptitude and how they'd do in the new one. They'd have to be
removed from their current position first.

![The Current officers tooltip in the appoint window](docs/current_officers_tooltip.png)

## Things to know

- **Aptitude can end up a little higher once they're hired.** Bonuses from
  your perks (Local Inspection, Professional Workforce and so on) and the camp
  party only kick in after they join.
- **A few hires don't get the link.** Some events hire people without showing
  the usual "will join your court" line.
- **Compatibility.** The mod replaces the vanilla "will join your court",
  "moves to stay at your court", "joins your court" and travel entourage
  recruit texts, the Recruit to Court/Camp description, the trait tooltip
  layout and the court position appoint window. Another mod that changes any
  of them will conflict with it.

## Positions from other mods

Only vanilla positions are included. If another mod adds positions, you can
build a small patch that adds them. You'll need
[Python](https://www.python.org/downloads/) and a copy of this repository
(**Code → Download ZIP** on GitHub). From the repository folder, run:

```
python tools/generate.py --mod "<path to the other mod>"
```

Repeat `--mod` for each mod you want to include. Workshop mods are in
`steamapps/workshop/content/1158310/<mod id>`.

This creates **Feudal HR: Extra Positions** in your CK3 mod folder. Enable
it in the launcher below this mod, and only together with the mods it was built
from. Rebuild it when you add or remove one of them.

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
- The Extra Positions patch replaces the four files that depend on the list
  of positions (`advhr_generated_triggers.txt`,
  `advhr_generated_custom_loc.txt`, `advhr_generated_l_english.yml` and the
  appoint window) and depends on this mod so it loads after it.
- GUI files can't call scripted triggers, so the appoint window has the list
  of full-time positions written into it. The generator reads it from
  vanilla's `court_position_does_not_already_have_a_job_trigger`, or from the
  other mods' versions of it when building the patch.
