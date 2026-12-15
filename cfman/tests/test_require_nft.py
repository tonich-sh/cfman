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
