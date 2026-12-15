
import re

from cfman.cmdbuilder.commands.nft import Chain, Nft, Rule, Table
from cfman.executor.context import Context


_HANDLE_RE = re.compile(r'\s+#\s*handle\s+\d+\s*$')
_QUOTED_RE = re.compile(r'"(?:\\.|[^"\\])*"')
_COUNTER_RE = re.compile(r'\bcounter\s+packets\s+\d+\s+bytes\s+\d+\b')
_SIMPLE_STRING_RE = re.compile(r'^[A-Za-z0-9_./:@+-]+$')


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


def _normalize_counters(text):
    parts = _QUOTED_RE.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = _COUNTER_RE.sub('counter', parts[index])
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
    return _normalize_counters(''.join(out).strip())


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
