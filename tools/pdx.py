"""Minimal Paradox script parser.

parse() turns CK3 script text into a list of (key, op, value) tuples, where
value is a string token or a nested list of the same shape. Comments are dropped. Good enough for database
files such as court positions; not a full implementation of the language.
"""
import re

_OPS = ('=', '>=', '<=', '>', '<', '!=', '?=', '==')
_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|[{}]|[<>!?=]?=|[<>]|[^\s{}=<>!?"#]+')


def _tokenize(text):
    out = []
    for line in text.splitlines():
        # Strip comments that are not inside quotes.
        buf, in_q = [], False
        for ch in line:
            if ch == '"':
                in_q = not in_q
            if ch == '#' and not in_q:
                break
            buf.append(ch)
        out.extend(_TOKEN_RE.findall(''.join(buf)))
    return out


def parse(text):
    tokens = _tokenize(text)
    pos = 0

    def block():
        nonlocal pos
        items = []
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == '}':
                pos += 1
                return items
            pos += 1
            if pos < len(tokens) and tokens[pos] in _OPS:
                op = tokens[pos]
                pos += 1
                val = tokens[pos]
                pos += 1
                if val == '{':
                    val = block()
                items.append((tok, op, val))
            elif tok == '{':
                items.append((None, None, block()))
            else:
                items.append((tok, None, None))  # bare value in a list
        return items

    return block()


def parse_file(path):
    with open(path, encoding='utf-8-sig') as f:
        return parse(f.read())


def get(block, key, default=None):
    for k, _, v in block:
        if k == key:
            return v
    return default

