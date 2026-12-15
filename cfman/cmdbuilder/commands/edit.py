
from shlex import quote

from ..compiler import compiler
from .file import BasePathCmd


def _escape(text):
    """Escape sed expression delimiters."""
    return text.replace('/', r'\/')


class Replace:
    __slots__ = ['_pat', '_repl']

    def __init__(self, pattern, replacement):
        self._pat = pattern
        self._repl = replacement

    def expression(self):
        # escape sed delimiters and special replacement chars, the whole
        # expression is quoted for the shell by the compiler
        pattern = _escape(self._pat)
        repl = _escape(self._repl).replace('(', r'\(').replace(')', r'\)')
        return 's/{}/{}/g'.format(pattern, repl)


class Delete:
    __slots__ = ['_pat']

    def __init__(self, pattern):
        self._pat = pattern

    def expression(self):
        return '/{}/d'.format(_escape(self._pat))


class Sed(BasePathCmd):
    __slots__ = ['_exprs']

    def __init__(self, path=None):
        super().__init__('sed', path)
        self._exprs = []

    def replace(self, pattern, replacement):
        """s/pattern/replacement/g"""
        self._exprs.append(Replace(pattern, replacement))
        return self

    def delete(self, pattern):
        """/pattern/d"""
        self._exprs.append(Delete(pattern))
        return self

    @property
    def opts(self):
        return self._opts


@compiler.when(Sed)
def compile_sed(compiler, cmd, ctx, state):
    state.opts.append(quote(cmd.cmd))
    for opt in cmd.opts:
        compiler(opt, ctx, state)
    # sed expressions come before the file arguments
    for expr in cmd._exprs:
        state.opts.append(quote(expr.expression()))
    if cmd._path:
        state.opts.append('-i')
        state.opts.append(quote(cmd._path))
