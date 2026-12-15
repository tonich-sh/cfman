
from typing import Optional

from cfman.cmdbuilder.commands import nft
from cfman.executor.context import Context
from cfman.joblib.nft import chain_for_rule, chain_matches_rule, has_chain, has_rule


def _ensure_chain(ctx: Context, _chain: nft.Chain):
    if not has_chain(ctx, _chain):
        assert ctx.run(nft.Nft().add(_chain)).ok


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
