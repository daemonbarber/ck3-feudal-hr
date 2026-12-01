# Adventurer HR: Recruit Aptitudes

Whenever a tooltip says someone **will join your camp/court** (any event,
decision or interaction that hires someone), the line gets an underlined
**Aptitudes** link. Hover it (click-lock the tooltip first) to see how good that
character would be in each of your positions:

```
Aptitudes                              Recruit Preview
Open positions
 • Bodyguard: Average
 • Stooge: Poor
Filled positions
 • Second: Good  upgrade over Godric (Average)

Hold Ctrl to compare with all filled positions
```

- **Open** lists positions you could appoint them to right now, best fit first.
- **Filled** shows only positions where the recruit would be an upgrade over the
  current holder. Hold **Ctrl** to also see the ones where they'd be worse or
  equal. Filled positions are listed in court-window order.
- Only positions the recruit is actually eligible for are listed, using vanilla's
  own candidate check (`would_be_valid_for_court_position`), so qualification
  gates such as the Quartermaster's Stewardship requirement apply.
- Nothing is added to ordinary character tooltips, and no vanilla event files
  are replaced.

## How it works

- Event option tooltips only render the game's built-in nested tooltip types
  (`localization/english/tooltip_structs_l_english.yml`). One of them,
  `GAME_TRAIT`, takes a character:
  `#TOOLTIP:GAME_TRAIT,<trait>,<character id>`.
- The mod adds a dummy trait, `advhr_aptitudes`. It is never given to anyone
  and is hidden from the encyclopedia and ruler designer. Its dynamic
  description is the report, with root = the recruit (`ROOT.GetCharacter`) and
  `GetPlayer` = you.
- Each report line is a customizable-localization check,
  `[GetPlayer.Custom2('advhr_…', ROOT.GetCharacter.Self)]`. It returns the line,
  or nothing.
- The vanilla hire line `ADD_COURTIER_TO_MY_COURT` is replaced (in
  `localization/replace/`) with the same text plus the link.
- `gui/advhr_trait_tooltip.gui` is a copy of vanilla's `character_trait_tooltip`
  template. It hides the dummy trait's icon and shows "Recruit Preview" instead
  of "Lifestyle Trait". Every other trait renders as in vanilla.

## Caveats

- Aptitude is shown **before** hiring. A few small bonuses only apply once the
  character is in your court: the *Professional Workforce* perk's +5 skill on
  hire, the camp party's recruitment boost, and employer-based aptitude perks
  such as *Local Inspection*. The real aptitude after hiring can be slightly higher.
- Hires that vanilla script performs inside a hidden block, or describes with
  its own custom text, don't show the "will join" line, so they get no link.
- Conflicts:
  - another mod replacing the `ADD_COURTIER_TO_MY_COURT` text, or
  - a UI mod whose own `character_trait_tooltip` template loads after this one.

## Rebuilding after a game patch

Everything except `tools/` and `descriptor.mod` is generated from the game files:

```
python tools/generate.py "D:/Steam/steamapps/common/Crusader Kings III/game"
```

Positions added by other mods can be included with `--mod <mod folder>`
(repeatable). For example, Camp Legacy's Camp Elder:

```
python tools/generate.py --mod "D:/Steam/steamapps/workshop/content/1158310/3790532585"
```

Only do this for mods you always run alongside this one. Their position types
are referenced by name, and the game logs errors if they are missing.
