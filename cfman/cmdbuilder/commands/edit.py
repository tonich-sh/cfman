
from shlex import quote

from ..compiler import compiler
from .file import BasePathCmd


class Sed(BasePathCmd):
    __slots__ = ['_pat', '_repl', '_case', '_limit']

    def __init__(self, pattern, replacement, path=None):
        super().__init__('sed', path)
        self._pat = pattern
        self._repl = replacement
        self._limit = None

    def pattern(self, pattern):
        self._pat = pattern
        return self

    def repalcement(self, replacement):
        self._repl = replacement
        return self

    # def limit(self, limit):
    #     self._limit = limit
    #     return self

    @property
    def opts(self):
        _opts = self._opts
        # if not self._path:
        #     _opts.append('-i')
        return _opts


@compiler.when(Sed)
def compile_sed(compiler, cmd, ctx, state):
    """

    :param compiler:
    :param cmd:
    :type cmd: Sed
    :param ctx:
    :param state:
    :return:
    """
    state.opts.append(quote(cmd.cmd))
    for opt in cmd.opts:
        compiler(opt, ctx, state)
    pattern = cmd._pat
    repl = cmd._repl
    # escape sed delimiters and special replacement chars, the whole
    # expression is quoted for the shell below
    for char in "/":
        pattern = pattern.replace(char, r'\%s' % char)
        repl = repl.replace(char, r'\%s' % char)
    for char in "()":
        repl = repl.replace(char, r'\%s' % char)
    # if limit:
    #     limit = r'/%s/ ' % limit
    expr = 's/{}/{}/g'.format(pattern, repl)
    state.opts.append(quote(expr))
    if cmd._path:
        state.opts.append('-i')
        state.opts.append(quote(cmd._path))
