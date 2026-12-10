"""Bounded JSON inputs and SQLite record operations shared by service commands."""
from collections.abc import Mapping
import math
import re
from unicodedata import normalize

from runtime.errors import BusinessError


_MISSING = object()
_CODE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,59}$')


def expect(body, fields):
    if not isinstance(body, Mapping):
        raise BusinessError('Expected an object', 400, code='invalid_record')
    unknown = sorted(set(body) - set(fields))
    if unknown:
        raise BusinessError('Unknown fields: ' + ', '.join(unknown), 400, code='unknown_fields')


def read(body, key, policy='text', default=_MISSING):
    value = body.get(key, _MISSING)
    if value is _MISSING:
        if default is not _MISSING:
            return default
        raise BusinessError(f'{key} is required', 400, code='missing_field')
    kind, *limit = policy.split(':')
    if kind == 'code':
        if isinstance(value, str) and _CODE.fullmatch(value):
            return value
    elif kind == 'flag':
        if type(value) is bool:
            return int(value)
        if type(value) is int and value in (0, 1):
            return value
    elif kind in {'int', 'real'}:
        valid_type = type(value) is int or (kind == 'real' and type(value) is float)
        if valid_type and float(limit[0]) <= value <= float(limit[1]) and math.isfinite(value):
            return value
    elif kind == 'choice':
        if value in limit:
            return value
    elif kind == 'text':
        if isinstance(value, str):
            cleaned = ' '.join(normalize('NFC', value).split())
            if 1 <= len(cleaned) <= 500 and cleaned.isprintable():
                return cleaned
    raise BusinessError(f'{key} does not match {kind}', 400, code='invalid_field')


def terms(text):
    normalized = normalize('NFKD', text.casefold())
    folded = ''.join(char for char in normalized if not char.isspace() or char == ' ')
    return frozenset(re.findall(r"[^\W_]+", ''.join(c for c in folded if not 0x300 <= ord(c) <= 0x36F)))


def rows(conn, statement, values=()):
    return [dict(row) for row in conn.execute(statement, values)]


def pick(conn, table, code):
    row = conn.execute(f'SELECT * FROM {table} WHERE code=?', (code,)).fetchone()
    return dict(row) if row else None


def require(conn, table, code, *, live=False):
    row = pick(conn, table, code)
    if row is None:
        raise BusinessError(f'Unknown {table} reference {code}', 404, code='unknown_reference')
    if live and row['withdrawn']:
        raise BusinessError(f'Withdrawn {table} reference {code}', code='withdrawn_reference')
    return row


def active(conn, table):
    return rows(conn, f'SELECT * FROM {table} WHERE withdrawn=0 ORDER BY code')
