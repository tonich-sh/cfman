
from typing import Optional

from cfman.cmdbuilder.commands import nft
from cfman.executor.context import Context
from cfman.joblib.nft import (
    chain_for_rule, chain_matches_rule, has_chain, has_rule, has_table,
    table_for_chain,
)


def _ensure_table(ctx: Context, _table: nft.Table):
    if not has_table(ctx, _table):
        assert ctx.run(nft.Nft().add(_table)).ok


def _ensure_chain(ctx: Context, _chain: nft.Chain):
    if has_chain(ctx, _chain):
        return
    _ensure_table(ctx, table_for_chain(_chain))
    assert ctx.run(nft.Nft().add(_chain)).ok


def table(ctx: Context, _table: nft.Table):
    _ensure_table(ctx, _table)


def chain(ctx: Context, _chain: nft.Chain):
    _ensure_chain(ctx, _chain)


def rule(ctx: Context, _rule: nft.Rule, chain: Optional[nft.Chain] = None):
    target = chain_for_rule(_rule)
    if chain is not None:
        if not isinstance(chain, nft.Chain) or not chain_matches_rule(chain, _rule):
            raise ValueError('nft chain does not match rule: {!r}'.format(chain))
        target = chain
    _ensure_chain(ctx, target)
    if not has_rule(ctx, _rule):
        assert ctx.run(nft.Nft().add(_rule)).ok
