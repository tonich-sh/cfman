
import re

from cfman.cmdbuilder.commands.nft import Chain, Nft, Rule, Table
from cfman.executor.context import Context


_HANDLE_RE = re.compile(r'\s+#\s*handle\s+\d+\s*$')
# Keep quoted tokens in the odd slots of re.split.
_QUOTED_RE = re.compile(r'("(?:\\.|[^"\\])*")')
_COUNTER_RE = re.compile(r'\bcounter\s+packets\s+\d+\s+bytes\s+\d+\b')
_SIMPLE_STRING_RE = re.compile(r'^[A-Za-z0-9_./:@+-]+$')


# nft -n prints symbolic values as numbers, including hexadecimal ct flags.
# The same name can denote different numbers for different selectors.
_PROTOCOLS = {
    'icmp': 1, 'igmp': 2, 'tcp': 6, 'udp': 17, 'gre': 47, 'esp': 50,
    'ah': 51, 'ipv6-icmp': 58, 'icmpv6': 58, 'sctp': 132,
}
_SYMBOLS = {
    'ct state': {'invalid': 1, 'established': 2, 'related': 4, 'new': 8, 'untracked': 64},
    'ct status': {
        'expected': 1, 'seen-reply': 2, 'assured': 4, 'confirmed': 8,
        'snat': 16, 'dnat': 32, 'dying': 512,
    },
    'meta nfproto': {'ipv4': 2, 'ipv6': 10},
    'ip protocol': _PROTOCOLS,
    'ip6 nexthdr': _PROTOCOLS,
    'meta l4proto': _PROTOCOLS,
    'icmp type': {
        'echo-reply': 0, 'destination-unreachable': 3, 'source-quench': 4,
        'redirect': 5, 'echo-request': 8, 'router-advertisement': 9,
        'router-solicitation': 10, 'time-exceeded': 11, 'parameter-problem': 12,
        'timestamp-request': 13, 'timestamp-reply': 14, 'info-request': 15,
        'info-reply': 16, 'address-mask-request': 17, 'address-mask-reply': 18,
    },
    'icmpv6 type': {
        'destination-unreachable': 1, 'packet-too-big': 2, 'time-exceeded': 3,
        'parameter-problem': 4, 'echo-request': 128, 'echo-reply': 129,
        'mld-listener-query': 130, 'mld-listener-report': 131,
        'mld-listener-done': 132, 'mld-listener-reduction': 132,
        'nd-router-solicit': 133, 'nd-router-advert': 134,
        'nd-neighbor-solicit': 135, 'nd-neighbor-advert': 136,
        'nd-redirect': 137, 'router-renumbering': 138, 'ind-neighbor-solicit': 141,
        'ind-neighbor-advert': 142, 'mld2-listener-report': 143,
    },
}
_VALUES = r'[\w-]+(?:,\s*[\w-]+)*'
_SYMBOL_EXPR = re.compile(
    r'(?<!\S)(' + '|'.join(map(re.escape, _SYMBOLS)) + r') '
    r'((?:!= |== )?)(\{\s*' + _VALUES + r'\s*\}|' + _VALUES + r')(?=\s|$)'
)


def _normalize_symbols(match):
    selector, operator, values = match.groups()
    symbols = _SYMBOLS[selector]
    numbers = []
    for value in values.strip('{} ').split(','):
        value = value.strip()
        if value in symbols:
            numbers.append(symbols[value])
        else:
            try:
                numbers.append(int(value, 0))
            except ValueError:
                return match.group()
    # Anonymous sets and comma-separated flag lists have distinct syntax.
    normalized = ','.join(map(str, sorted(numbers)))
    if values.startswith('{'):
        normalized = '{' + normalized + '}'
    return selector + ' ' + operator + normalized


def table_for_chain(chain: Chain) -> Table:
    return Table(chain._family, chain._table)


def chain_for_rule(rule: Rule) -> Chain:
    return Chain(rule._family, rule._table, rule._chain)


def chain_matches_rule(chain: Chain, rule: Rule) -> bool:
    return (
        chain._family == rule._family
        and chain._table == rule._table
        and chain._name == rule._chain
    )


def _strip_handle(line):
    return _HANDLE_RE.sub('', line)


def _normalize_expressions(text):
    parts = _QUOTED_RE.split(text)
    for index in range(0, len(parts), 2):
        part = _COUNTER_RE.sub('counter', parts[index])
        parts[index] = _SYMBOL_EXPR.sub(_normalize_symbols, part)
    return ''.join(parts)


def _normalize_rule(text):
    out = []
    pending_space = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if pending_space and out:
                out.append(' ')
            pending_space = False
            j = i + 1
            escaped = False
            while j < len(text):
                current = text[j]
                if escaped:
                    escaped = False
                elif current == '\\':
                    escaped = True
                elif current == '"':
                    break
                j += 1
            if j < len(text):
                token = text[i:j + 1]
                content = token[1:-1]
                if _SIMPLE_STRING_RE.match(content):
                    out.append(content)
                else:
                    out.append(token)
                i = j + 1
                continue
            out.append(ch)
            i += 1
        elif ch.isspace():
            pending_space = True
            i += 1
        else:
            if pending_space and out:
                out.append(' ')
            pending_space = False
            out.append(ch)
            i += 1
    return _normalize_expressions(''.join(out).strip())


def has_table(ctx: Context, table: Table) -> bool:
    return ctx.run(Nft().list_table(table)).ok


def has_chain(ctx: Context, chain: Chain) -> bool:
    return ctx.run(Nft().list_chain(chain)).ok


def has_rule(ctx: Context, rule: Rule) -> bool:
    res = ctx.run(Nft().numeric().handle().list_chain(chain_for_rule(rule)))
    if not res.ok:
        raise RuntimeError(
            'failed to list nft chain {!r}: {}'.format(rule._chain, res.stderr.strip())
        )
    expected = _normalize_rule(rule._render_items())
    for line in res.stdout.splitlines():
        if _normalize_rule(_strip_handle(line)) == expected:
            return True
    return False
