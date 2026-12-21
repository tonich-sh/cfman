import pytest

from cfman.cmdbuilder.commands import nft
from cfman.cmdbuilder.compiler import compiler
from cfman.executor.context import Result
from cfman.joblib import require


TABLE_LIST = "nft 'list table inet filter'"
TABLE_ADD = "nft 'add table inet filter'"
CHAIN_LIST = "nft 'list chain inet filter input'"
CHAIN_ADD = "nft 'add chain inet filter input'"
RULE_LIST = "nft -n -a 'list chain inet filter input'"
RULE_ADD = "nft 'add rule inet filter input tcp dport 22 accept'"

EMPTY_CHAIN = """table inet filter {
\tchain input {
\t\ttype filter hook input priority 0; policy accept;
\t}
}
"""


class FakeContext:
    def __init__(self, responses):
        self.commands = []
        self.responses = list(responses)

    def run(self, cmd, **kwargs):
        line, params = compiler(cmd, None)
        assert params == []
        self.commands.append(line)
        expected, result = self.responses.pop(0)
        assert line == expected
        return result


def test_require_nft_table_exists():
    table = nft.Table('inet', 'filter')
    ctx = FakeContext([
        (TABLE_LIST, Result()),
    ])

    require.nft.table(ctx, table)

    assert ctx.commands == [TABLE_LIST]


def test_require_nft_table_creates_missing_table():
    table = nft.Table('inet', 'filter')
    ctx = FakeContext([
        (TABLE_LIST, Result(return_code=1)),
        (TABLE_ADD, Result()),
    ])

    require.nft.table(ctx, table)

    assert ctx.commands == [TABLE_LIST, TABLE_ADD]


def test_require_nft_chain_exists():
    chain = nft.Chain('inet', 'filter', 'input')
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
    ])

    require.nft.chain(ctx, chain)

    assert ctx.commands == [CHAIN_LIST]


def test_require_nft_chain_creates_missing_chain_in_existing_table():
    chain = nft.Chain('inet', 'filter', 'input')
    ctx = FakeContext([
        (CHAIN_LIST, Result(return_code=1)),
        (TABLE_LIST, Result()),
        (CHAIN_ADD, Result()),
    ])

    require.nft.chain(ctx, chain)

    assert ctx.commands == [CHAIN_LIST, TABLE_LIST, CHAIN_ADD]


def test_require_nft_chain_creates_missing_chain_and_table():
    chain = nft.Chain('inet', 'filter', 'input')
    ctx = FakeContext([
        (CHAIN_LIST, Result(return_code=1)),
        (TABLE_LIST, Result(return_code=1)),
        (TABLE_ADD, Result()),
        (CHAIN_ADD, Result()),
    ])

    require.nft.chain(ctx, chain)

    assert ctx.commands == [CHAIN_LIST, TABLE_LIST, TABLE_ADD, CHAIN_ADD]


def test_require_nft_chain_creates_base_chain():
    chain = (
        nft.Chain('inet', 'filter', 'input')
        .type('filter').hook('input').priority(0).policy('accept')
    )
    ctx = FakeContext([
        (CHAIN_LIST, Result(return_code=1)),
        (TABLE_LIST, Result(return_code=1)),
        (TABLE_ADD, Result()),
        (
            "nft 'add chain inet filter input "
            "{ type filter hook input priority 0; policy accept; }'",
            Result(),
        ),
    ])

    require.nft.chain(ctx, chain)

    assert ctx.commands == [
        CHAIN_LIST,
        TABLE_LIST,
        TABLE_ADD,
        "nft 'add chain inet filter input "
        "{ type filter hook input priority 0; policy accept; }'",
    ]


def test_require_nft_rule_exists():
    rule = (
        nft.Rule('inet', 'filter', 'input')
        .iif('eth0')
        .expr('tcp dport', 22)
        .counter()
        .accept()
        .comment('ssh # handle 5')
    )
    stdout = """table inet filter {
\tchain input {
\t\ttype filter hook input priority 0; policy accept;
\t\tiif "eth0" tcp dport 22 counter packets 10 bytes 1000 accept comment "ssh # handle 5" # handle 7
\t}
}
"""
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stdout=stdout)),
    ])

    require.nft.rule(ctx, rule)

    assert ctx.commands == [CHAIN_LIST, RULE_LIST]


def test_require_nft_rule_adds_missing_rule():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stdout=EMPTY_CHAIN)),
        (RULE_ADD, Result()),
    ])

    require.nft.rule(ctx, rule)

    assert ctx.commands == [CHAIN_LIST, RULE_LIST, RULE_ADD]


def test_require_nft_rule_creates_missing_chain_and_table():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    ctx = FakeContext([
        (CHAIN_LIST, Result(return_code=1)),
        (TABLE_LIST, Result(return_code=1)),
        (TABLE_ADD, Result()),
        (CHAIN_ADD, Result()),
        (RULE_LIST, Result(stdout=EMPTY_CHAIN)),
        (RULE_ADD, Result()),
    ])

    require.nft.rule(ctx, rule)

    assert ctx.commands == [
        CHAIN_LIST, TABLE_LIST, TABLE_ADD, CHAIN_ADD, RULE_LIST, RULE_ADD,
    ]


def test_require_nft_rule_creates_base_chain():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    chain = (
        nft.Chain('inet', 'filter', 'input')
        .type('filter').hook('input').priority(0).policy('accept')
    )
    add_base_chain = (
        "nft 'add chain inet filter input "
        "{ type filter hook input priority 0; policy accept; }'"
    )
    ctx = FakeContext([
        (CHAIN_LIST, Result(return_code=1)),
        (TABLE_LIST, Result(return_code=1)),
        (TABLE_ADD, Result()),
        (add_base_chain, Result()),
        (RULE_LIST, Result(stdout=EMPTY_CHAIN)),
        (RULE_ADD, Result()),
    ])

    require.nft.rule(ctx, rule, chain=chain)

    assert ctx.commands == [
        CHAIN_LIST, TABLE_LIST, TABLE_ADD, add_base_chain, RULE_LIST, RULE_ADD,
    ]


def test_require_nft_rule_rejects_mismatched_chain():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    chain = nft.Chain('inet', 'filter', 'output')
    ctx = FakeContext([])

    with pytest.raises(ValueError):
        require.nft.rule(ctx, rule, chain=chain)

    assert ctx.commands == []


def test_require_nft_rule_rejects_non_chain():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    ctx = FakeContext([])

    with pytest.raises(ValueError):
        require.nft.rule(ctx, rule, chain='input')

    assert ctx.commands == []


def test_require_nft_rule_reports_listing_failure():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stderr='permission denied', return_code=1)),
    ])

    with pytest.raises(RuntimeError, match='permission denied'):
        require.nft.rule(ctx, rule)

    assert ctx.commands == [CHAIN_LIST, RULE_LIST]


def test_require_nft_rule_asserts_add_failure():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stdout=EMPTY_CHAIN)),
        (RULE_ADD, Result(return_code=1)),
    ])

    with pytest.raises(AssertionError):
        require.nft.rule(ctx, rule)


def test_has_rule_does_not_match_substring():
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    stdout = """table inet filter {
\tchain input {
\t\ttcp dport 220 accept # handle 1
\t}
}
"""
    ctx = FakeContext([
        (RULE_LIST, Result(stdout=stdout)),
    ])

    from cfman.joblib.nft import has_rule

    assert not has_rule(ctx, rule)


def test_has_rule_preserves_counter_text_in_comment():
    rule = (
        nft.Rule('inet', 'filter', 'input')
        .expr('tcp dport', 22)
        .counter()
        .accept()
        .comment('counter packets 1 bytes 2')
    )
    stdout = """table inet filter {
\tchain input {
\t\ttcp dport 22 counter packets 5 bytes 50 accept comment "counter packets 1 bytes 2" # handle 1
\t}
}
"""
    ctx = FakeContext([
        (RULE_LIST, Result(stdout=stdout)),
    ])

    from cfman.joblib.nft import has_rule

    assert has_rule(ctx, rule)


@pytest.mark.parametrize('named, numeric', [
    ('ct state related,established accept', 'ct state 0x2,0x4 accept'),
    ('ct state invalid drop', 'ct state 0x00000001 drop'),
    ('ct state { new, established } accept', 'ct state { 0x2, 0x8 } accept'),
    ('ct status dnat oifname "br-*" accept', 'ct status 0x20 oifname "br-*" accept'),
    ('meta nfproto ipv4 udp sport 67 accept', 'meta nfproto 2 udp sport 67 accept'),
    ('meta nfproto ipv6 meta l4proto tcp accept', 'meta nfproto 10 meta l4proto 6 accept'),
    ('ip protocol { ah, esp } accept', 'ip protocol { 50, 51 } accept'),
    ('ip6 nexthdr != esp drop', 'ip6 nexthdr != 50 drop'),
    ('icmp type { echo-request, destination-unreachable } accept', 'icmp type { 3, 8 } accept'),
    ('icmpv6 type echo-request accept', 'icmpv6 type 128 accept'),
    ('ip6 hoplimit 255 icmpv6 type nd-router-advert accept', 'ip6 hoplimit 255 icmpv6 type 134 accept'),
    ('icmpv6 type { mld-listener-done, 143 } accept', 'icmpv6 type { 132, 143 } accept'),
])
def test_require_nft_matches_numeric_output(named, numeric):
    rule = nft.Rule('inet', 'filter', 'input').raw(named)
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stdout=f'  {numeric} # handle 42\n')),
    ])

    require.nft.rule(ctx, rule)
    assert ctx.commands == [CHAIN_LIST, RULE_LIST]


@pytest.mark.parametrize('wanted, existing', [
    ('ct status snat accept', 'ct status 0x20 accept'),
    ('ct state new accept', 'ct state 0x2 accept'),
    ('ct state established,related accept', 'ct state { 0x2, 0x4 } accept'),
    ('icmp type echo-request accept', 'icmp type 128 accept'),
    ('icmpv6 type echo-request accept', 'icmpv6 type 8 accept'),
    ('ip protocol esp accept', 'ip protocol != 50 accept'),
    ('ip protocol { esp, ah } accept', 'ip protocol { 50, 6 } accept'),
    ('ip protocol unknown accept', 'ip protocol 0 accept'),
    ('iifname "esp" accept', 'iifname "50" accept'),
    ('accept comment "ct state new"', 'accept comment "ct state 0x8"'),
    ('log prefix "ip protocol esp"', 'log prefix "ip protocol 50"'),
])
def test_has_rule_keeps_distinct_expressions(wanted, existing):
    from cfman.joblib.nft import has_rule

    rule = nft.Rule('inet', 'filter', 'input').raw(wanted)
    ctx = FakeContext([(RULE_LIST, Result(stdout=existing))])
    assert not has_rule(ctx, rule)


def test_require_nft_adds_original_symbolic_rule():
    rule = nft.Rule('inet', 'filter', 'input').expr('ip protocol', ['esp', 'ah']).accept()
    add = "nft 'add rule inet filter input ip protocol { esp, ah } accept'"
    ctx = FakeContext([
        (CHAIN_LIST, Result()),
        (RULE_LIST, Result(stdout='ip protocol { 6, 17 } accept')),
        (add, Result()),
    ])

    require.nft.rule(ctx, rule)
    assert ctx.commands == [CHAIN_LIST, RULE_LIST, add]
