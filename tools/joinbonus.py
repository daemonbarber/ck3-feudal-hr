"""Aptitude bonuses that depend on the employer ("join bonuses").

The game only exposes a recruit's aptitude level, computed with their current
liege/employer. Terms in a position's aptitude formula that look at the liege
or employer (estate upgrades, camp buildings, house aspirations, perks...) are
therefore evaluated against whoever the recruit serves now, not against you.

For each position this module copies only those terms out of the aptitude
block, twice:
  mine   - liege/employer pointed at you (scope:advhr_employer)
  theirs - unchanged, i.e. the recruit's current liege/employer
and the report shows the difference. Everything else in the formula (skills,
traits...) is never copied: the shown level stays the game's own, and the
difference only decides whether a level change is certain.

A term is a top-level statement of the aptitude block (an if / else_if / else
chain counts as one) that mentions the liege or employer in the recruit's own
scope. Parts of a term that don't depend on the employer are identical in both
copies and cancel out.
"""
import re

import pdx

EMPLOYER = 'scope:advhr_employer'
RECRUIT = 'scope:advhr_recruit'

# Links from the recruit to whoever employs them, as used in aptitude formulas.
# scope:liege is left alone: the game doesn't say whether it sets it when
# computing aptitude, so the term is the same in both copies (no bonus shown).
EMPLOYER_LINKS = ('liege_or_court_owner', 'liege', 'employer')
_LINK_RE = re.compile(r'^(?:' + '|'.join(EMPLOYER_LINKS) + r')(?=$|\.)')

# Keys whose block stays in the current scope.
SAME_SCOPE = {
    'if', 'else_if', 'else', 'limit', 'trigger_if', 'trigger_else_if', 'trigger_else',
    'AND', 'OR', 'NOT', 'NOR', 'NAND', 'add', 'subtract', 'multiply', 'divide', 'min', 'max',
    'value', 'modulo', 'round', 'floor', 'ceiling', 'custom_tooltip', 'custom_description',
    'calc_true_if', 'switch', 'fixed_range', 'integer_range',
}
# Keys that change scope (their block is about someone/something else).
SCOPE_PREFIXES = ('scope:', 'any_', 'every_', 'random_', 'ordered_', 'var:', 'local_var:', 'global_var:')

CHAIN = ('if', 'else_if', 'else')
SCALING = ('multiply', 'divide', 'min', 'max', 'modulo', 'round', 'floor', 'ceiling')


def changes_scope(key):
    """True if a block under this key is evaluated in another scope."""
    if key is None or key in SAME_SCOPE:
        return False
    if '.' in key or key.startswith(SCOPE_PREFIXES) or _LINK_RE.match(key):
        return True
    # A trigger with arguments (opinion = { target = liege ... }) keeps the scope;
    # a plain link (culture = { ... }, capital_province = { ... }) doesn't. Links
    # are lower-case words that aren't known triggers; we can't tell them apart
    # without the game's docs, so treat any other block as a scope change unless
    # it is a known argument-taking trigger.
    return key not in ARG_TRIGGERS


# Triggers that take a block of arguments in the current scope. Only matters if
# one of them mentions the employer; extend when the generator reports one.
ARG_TRIGGERS = {
    'opinion', 'reverse_opinion', 'has_relation_flag', 'is_target_in_variable_list',
    'has_opinion_modifier', 'reverse_has_opinion_modifier', 'would_be_valid_for_court_position',
}


def _rewrite_token(tok, root_scope, mine):
    if not isinstance(tok, str):
        return tok
    if tok == 'root' or tok.startswith('root.'):
        return RECRUIT + tok[4:]
    if mine and root_scope:
        m = _LINK_RE.match(tok)
        if m:
            return EMPLOYER + tok[m.end():]
    return tok


def rewrite(block, mine, root_scope=True):
    """Copy of a parsed block with employer links pointed at you (mine) and
    root pointed at the recruit (both copies, so the caller's root doesn't matter)."""
    out = []
    for key, op, val in block:
        new_key = _rewrite_token(key, root_scope, mine)
        if isinstance(val, list):
            inner_root = root_scope and not changes_scope(key)
            out.append((new_key, op, rewrite(val, mine, inner_root)))
        else:
            out.append((new_key, op, _rewrite_token(val, root_scope, mine)))
    return out


def mentions_employer(block, root_scope=True):
    for key, _, val in block:
        if root_scope and isinstance(key, str) and _LINK_RE.match(key):
            return True
        if isinstance(val, list):
            if mentions_employer(val, root_scope and not changes_scope(key)):
                return True
        elif root_scope and isinstance(val, str) and _LINK_RE.match(val):
            return True
    return False


def uses_prev_at_root(block, root_scope=True):
    for key, _, val in block:
        if root_scope and (key == 'prev' or val == 'prev' or
                           (isinstance(key, str) and key.startswith('prev.')) or
                           (isinstance(val, str) and val.startswith('prev.'))):
            return True
        if isinstance(val, list) and uses_prev_at_root(val, root_scope and not changes_scope(key)):
            return True
    return False


def scales_running_total(stmt_block):
    """A min/max/multiply... directly inside an if body acts on the whole running
    total in the original formula, which a copied term can't reproduce."""
    for key, _, val in stmt_block:
        if key in SCALING:
            return True
        if key in CHAIN and isinstance(val, list) and scales_running_total(val):
            return True
    return False


def descs(block):
    """desc loc keys in a block, in order, without duplicates."""
    found = []
    for key, _, val in block:
        if key == 'desc' and isinstance(val, str) and val not in found:
            found.append(val)
        elif isinstance(val, list):
            found += [d for d in descs(val) if d not in found]
    return found


def chains(aptitude):
    """Top-level statements, with if/else_if/else chains grouped."""
    groups = []
    for item in aptitude:
        if item[0] in ('else_if', 'else') and groups and groups[-1][0][0] in CHAIN:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def extract(aptitude):
    """(terms, warnings) for one aptitude block. Each term: {'block', 'descs'}."""
    terms, warnings = [], []
    groups = chains(aptitude)
    for i, group in enumerate(groups):
        if not mentions_employer(group):
            continue
        if group[0][0] in SCALING or scales_running_total(group):
            warnings.append('a term scales the running total; skipped')
            continue
        if uses_prev_at_root(group):
            warnings.append('a term uses prev; skipped')
            continue
        # Anything after it that rescales the total would rescale the bonus too.
        # The one case we can follow: "if <recruit-only condition>: multiply by
        # 0" (e.g. incapable), which just zeroes the bonus when it applies.
        later = [g for g in groups[i + 1:] if _rescales(g)]
        zeroes = [_zeroing_limit(g) for g in later]
        if any(z is None for z in zeroes):
            warnings.append('the total is multiplied after a term; skipped')
            continue
        for part in split_by_desc(group):
            if zeroes:
                part['block'] = [('if', '=', [('limit', '=', [('NOR', '=', [x for z in zeroes for x in z])])]
                                  + part['block'])]
            terms.append(part)
    return terms, warnings


def _zeroing_limit(group):
    """The condition of 'if = { limit = {...} multiply = 0 }' when it doesn't
    involve the employer, as a list of AND-ed triggers; else None."""
    if len(group) != 1 or group[0][0] != 'if' or not isinstance(group[0][2], list):
        return None
    body = group[0][2]
    limit = pdx.get(body, 'limit')
    rest = [s for s in body if s[0] != 'limit']
    if not isinstance(limit, list) or mentions_employer(limit) or len(rest) != 1:
        return None
    key, _, val = rest[0]
    value = pdx.get(val, 'value') if isinstance(val, list) else val
    if key != 'multiply' or value not in ('0', '0.0'):
        return None
    return [('AND', '=', limit)]


def _rescales(group):
    """A top-level statement that multiplies or divides the running total,
    directly or inside an if/else (e.g. the Stooge's camp building x1.25)."""
    def inner(block):
        for key, _, val in block:
            if key in ('multiply', 'divide'):
                return True
            if key in CHAIN and isinstance(val, list) and inner(val):
                return True
        return False
    return inner(group)


def split_by_desc(block):
    """One term per desc (source label) in the block, so each report line is
    labelled by the bonus that actually applies (a friend / best friend /
    soulmate chain is three lines, not one labelled with the first).

    Each copy keeps the whole if/else structure but only the add/subtract
    blocks carrying that desc; adds without a desc go with the first one. The
    copies sum to the original, since aptitude terms are plain additions."""
    labels = descs(block)
    if len(labels) <= 1:
        return [{'block': block, 'descs': labels}]
    return [{'block': _keep_desc(block, d, d == labels[0]), 'descs': [d]} for d in labels]


def _keep_desc(block, label, is_default):
    out = []
    for key, op, val in block:
        if key in ('add', 'subtract'):
            own = pdx.get(val, 'desc') if isinstance(val, list) else None
            if own is not None:
                keep = own == label
            elif isinstance(val, list) and descs(val):
                out.append((key, op, _keep_desc(val, label, is_default)))
                continue
            else:
                keep = is_default
            if keep:
                out.append((key, op, val))
        elif isinstance(val, list) and key != 'limit':
            out.append((key, op, _keep_desc(val, label, is_default)))
        else:
            out.append((key, op, val))
    return out


def serialize(block, indent=1):
    out = []
    tab = '\t' * indent
    for key, op, val in block:
        if isinstance(val, list):
            head = f'{key} {op} ' if key is not None else ''
            out.append(f'{tab}{head}{{\n{serialize(val, indent + 1)}{tab}}}\n')
        elif op is None:
            out.append(f'{tab}{key}\n')
        else:
            out.append(f'{tab}{key} {op} {val}\n')
    return ''.join(out)


def breakpoints(block):
    """Lower bounds of levels 1-4 (Poor..Excellent)."""
    val = pdx.get(block, 'aptitude_level_breakpoints')
    if isinstance(val, list):
        nums = [float(k) for k, _, _ in val if k is not None]
        if len(nums) == 4:
            return nums
    return [20.0, 40.0, 60.0, 80.0]


# --------------------------------------------------------------------------
# Levels. The game only tells us the recruit's level L, not their score s, so
# s is somewhere in [B_L, B_L+1). With a net bonus n the new score is in
# [B_L + n, B_L+1 + n). We show the lowest level that range can give for a
# gain (highest for a loss), and flag when the real one may be further off.
# --------------------------------------------------------------------------

INF = float('inf')


def _bounds(L, bp):
    lower = bp[L - 1] if L >= 1 else -INF
    upper = bp[L] if L <= 3 else INF
    return lower, upper


def outcome(L, n, bp):
    """(shown level, may be further off) for current level L and net bonus n."""
    lower, upper = _bounds(L, bp)
    le = lambda x: sum(b <= x for b in bp)  # level of a score x
    lt = lambda x: sum(b < x for b in bp)   # level of a score just below x
    if n > 0:
        shown = le(lower + n) if lower > -INF else L
        best = lt(upper + n) if upper < INF else 4
        return max(shown, L), best > max(shown, L)
    if n < 0:
        shown = lt(upper + n) if upper < INF else L
        worst = le(lower + n) if lower > -INF else 0
        return min(shown, L), worst < min(shown, L)
    return L, False


def _segments(bp):
    """Pieces of the n axis on which outcome() is constant, as
    (lo, lo_incl, hi, hi_incl, sample)."""
    pts = sorted({0.0} | {a - b for a in bp for b in bp})
    segs = [(-INF, False, pts[0], False, pts[0] - 1)]
    for i, p in enumerate(pts):
        segs.append((p, True, p, True, p))
        nxt = pts[i + 1] if i + 1 < len(pts) else INF
        segs.append((p, False, nxt, False, (p + nxt) / 2 if nxt < INF else p + 1))
    return segs


def ranges(L, bp, pred):
    """Merged n ranges where pred(shown, may, L, n) holds."""
    out = []
    for lo, li, hi, hi_i, sample in _segments(bp):
        shown, may = outcome(L, sample, bp)
        if not pred(shown, may, L, sample):
            continue
        if out and out[-1][2] == lo and (out[-1][3] or li):
            out[-1] = (out[-1][0], out[-1][1], hi, hi_i)
        else:
            out.append((lo, li, hi, hi_i))
    return out


def _num(x):
    return str(int(x)) if float(x).is_integer() else f'{x:g}'


def range_condition(var, rngs):
    """Trigger text: var in any of the ranges ('' = never, None = always)."""
    parts = []
    for lo, li, hi, hi_i in rngs:
        if lo == -INF and hi == INF:
            return None
        if lo == hi:
            parts.append(f'{var} = {_num(lo)}')
            continue
        c = []
        if lo > -INF:
            c.append(f'{var} {">=" if li else ">"} {_num(lo)}')
        if hi < INF:
            c.append(f'{var} {"<=" if hi_i else "<"} {_num(hi)}')
        parts.append(' '.join(c) if len(c) == 1 else 'AND = { ' + ' '.join(c) + ' }')
    if not parts:
        return ''
    return parts[0] if len(parts) == 1 else 'OR = { ' + ' '.join(parts) + ' }'
