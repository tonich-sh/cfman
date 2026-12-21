
import re

from shlex import quote

from ..compiler import CompileException, compiler
from ..cmd import Cmd, LongOpt


FAMILIES = frozenset(['ip', 'ip6', 'inet', 'arp', 'bridge', 'netdev'])

# Fixed ports keep rules independent of the target's /etc/services.
PORT_SSH = 22
PORT_DHCP_SERVER = 67
PORT_DHCP_CLIENT = 68
PORT_HTTP = 80
PORT_NTP = 123
PORT_HTTPS = 443
PORT_DHCPV6_CLIENT = 546
PORT_DHCPV6_SERVER = 547
PORT_DOCKER_TLS = 2376
PORT_SWARM_MANAGER = 2377
PORT_VXLAN = 4789
PORT_SWARM_GOSSIP = 7946
PORT_DOCKER_METRICS = 9323

ND_HOP_LIMIT = 255

_IDENT_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_./-]*$')
_SAFE_VALUE_RE = re.compile(r'^[A-Za-z0-9_./:@+-]+$')


def _family(value):
    if not isinstance(value, str) or value not in FAMILIES:
        raise CompileException('unsupported nft family: {!r}'.format(value))
    return value


def _ident(value, what='identifier'):
    if not isinstance(value, str) or not _IDENT_RE.match(value):
        raise CompileException('invalid nft {}: {!r}'.format(what, value))
    return value


def _syntax(value, what='expression'):
    if not isinstance(value, str):
        raise CompileException('invalid nft {}: {!r}'.format(what, value))
    if '\x00' in value:
        raise CompileException('NUL character in nft {}'.format(what))
    value = value.strip()
    if not value:
        raise CompileException('empty nft {}'.format(what))
    return value


def _string(value):
    if not isinstance(value, str):
        raise CompileException('invalid nft string: {!r}'.format(value))
    if '\x00' in value:
        raise CompileException('NUL character in nft string')
    if '"' in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise CompileException('unsupported character in nft string: {!r}'.format(value))
    return '"{}"'.format(value)


def _value(value):
    if isinstance(value, Raw):
        return _syntax(value._text)
    if isinstance(value, bool):
        raise CompileException('unsupported nft value: {!r}'.format(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if _SAFE_VALUE_RE.match(value):
            return value
        return _string(value)
    if isinstance(value, (list, tuple, set, frozenset)):
        if not value:
            raise CompileException('empty nft value list')
        values = value
        if isinstance(value, (set, frozenset)):
            values = sorted(value, key=lambda item: _value(item))
        return '{{ {} }}'.format(', '.join(_value(item) for item in values))
    raise CompileException('unsupported nft value: {!r}'.format(value))


class Raw:
    """Raw nft syntax. The text is trusted and inserted as is."""
    __slots__ = ['_text']

    def __init__(self, text):
        self._text = text


class Table:
    __slots__ = ['_family', '_name']

    def __init__(self, family, name):
        self._family = family
        self._name = name

    def _render_ref(self):
        return 'table {} {}'.format(_family(self._family), _ident(self._name, 'table name'))

    def _render(self):
        return self._render_ref()


class Chain:
    __slots__ = ['_family', '_table', '_name', '_type', '_hook',
                 '_priority', '_policy', '_device']

    def __init__(self, family, table, name):
        self._family = family
        self._table = table
        self._name = name
        self._type = None
        self._hook = None
        self._priority = None
        self._policy = None
        self._device = None

    def type(self, value):
        self._type = value
        return self

    def hook(self, value):
        self._hook = value
        return self

    def priority(self, value):
        self._priority = value
        return self

    def policy(self, value):
        self._policy = value
        return self

    def device(self, value):
        self._device = value
        return self

    def _render_ref(self):
        return 'chain {} {} {}'.format(
            _family(self._family),
            _ident(self._table, 'table name'),
            _ident(self._name, 'chain name'),
        )

    def _render(self):
        opts = []
        has_base = any(value is not None for value in (
            self._type, self._hook, self._priority, self._device
        ))
        if has_base:
            if self._type is None or self._hook is None or self._priority is None:
                raise CompileException('nft base chain requires type, hook and priority')
            base = 'type {} hook {}'.format(
                _ident(self._type, 'chain type'),
                _ident(self._hook, 'chain hook'),
            )
            if self._device is not None:
                base += ' device ' + _value(self._device)
            base += ' priority ' + _value(self._priority)
            opts.append(base)
        if self._policy is not None:
            opts.append('policy ' + _ident(self._policy, 'chain policy'))
        if not opts:
            return self._render_ref()
        return '{} {{ {}; }}'.format(self._render_ref(), '; '.join(opts))


class Rule:
    __slots__ = ['_family', '_table', '_chain', '_items',
                 '_location_kind', '_location_value']

    def __init__(self, family, table, chain):
        self._family = family
        self._table = table
        self._chain = chain
        self._items = []
        self._location_kind = None
        self._location_value = None

    def expr(self, selector, value, negated=False):
        self._items.append(('expr', selector, value, negated))
        return self

    def not_expr(self, selector, value):
        return self.expr(selector, value, negated=True)

    def raw(self, text):
        self._items.append(('raw', text))
        return self

    def iif(self, name):
        return self.expr('iif', name)

    def oif(self, name):
        return self.expr('oif', name)

    def iifname(self, name):
        return self.expr('iifname', name)

    def oifname(self, name):
        return self.expr('oifname', name)

    def counter(self, packets=None, bytes=None):
        if (packets is None) != (bytes is None):
            raise CompileException('counter packets and bytes must be set together')
        if packets is None:
            self._items.append(('raw', 'counter'))
        else:
            self._items.append(('counter', packets, bytes))
        return self

    def accept(self):
        self._items.append(('raw', 'accept'))
        return self

    def drop(self):
        self._items.append(('raw', 'drop'))
        return self

    def reject(self, with_=None):
        self._items.append(('reject', with_))
        return self

    def jump(self, chain):
        self._items.append(('jump', 'jump', chain))
        return self

    def goto(self, chain):
        self._items.append(('jump', 'goto', chain))
        return self

    def return_(self):
        self._items.append(('raw', 'return'))
        return self

    def continue_(self):
        self._items.append(('raw', 'continue'))
        return self

    def log(self, prefix=None):
        self._items.append(('log', prefix))
        return self

    def limit(self, rate, over=False, burst=None):
        self._items.append(('limit', rate, over, burst))
        return self

    def comment(self, text):
        self._items.append(('comment', text))
        return self

    def handle(self, value):
        self._set_location('handle', value)
        return self

    def index(self, value):
        self._set_location('index', value)
        return self

    def _set_location(self, kind, value):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise CompileException('invalid nft rule {}: {!r}'.format(kind, value))
        self._location_kind = kind
        self._location_value = value

    def _render_head(self):
        return 'rule {} {} {}'.format(
            _family(self._family),
            _ident(self._table, 'table name'),
            _ident(self._chain, 'chain name'),
        )

    def _render_location(self):
        if self._location_kind is None:
            return ''
        return ' {} {}'.format(self._location_kind, self._location_value)

    def _render_items(self):
        rendered = []
        for item in self._items:
            kind = item[0]
            if kind == 'expr':
                _, selector, value, negated = item
                op = ' != ' if negated else ' '
                rendered.append(_syntax(selector, 'rule expression') + op + _value(value))
            elif kind == 'raw':
                rendered.append(_syntax(item[1], 'rule expression'))
            elif kind == 'counter':
                rendered.append('counter packets {} bytes {}'.format(
                    _value(item[1]), _value(item[2])
                ))
            elif kind == 'reject':
                text = 'reject'
                if item[1] is not None:
                    text += ' with ' + _syntax(item[1], 'reject expression')
                rendered.append(text)
            elif kind == 'jump':
                _, keyword, chain = item
                rendered.append('{} {}'.format(keyword, _ident(chain, 'chain name')))
            elif kind == 'log':
                text = 'log'
                if item[1] is not None:
                    text += ' prefix ' + _string(item[1])
                rendered.append(text)
            elif kind == 'limit':
                _, rate, over, burst = item
                parts = ['limit', 'rate']
                if over:
                    parts.append('over')
                parts.append(_value(rate))
                if burst is not None:
                    parts.extend(['burst', _value(burst), 'packets'])
                rendered.append(' '.join(parts))
            elif kind == 'comment':
                rendered.append('comment ' + _string(item[1]))
        if not rendered:
            raise CompileException('nft rule has no expressions or statements')
        return ' '.join(rendered)

    def _render(self, location=True):
        text = self._render_head()
        if location:
            text += self._render_location()
        return text + ' ' + self._render_items()

    def _render_add(self):
        return self._render(location=True)

    def _render_replace(self):
        if self._location_kind != 'handle':
            raise CompileException('nft replace rule requires handle')
        return self._render(location=True)

    def _render_delete(self):
        if self._location_kind != 'handle':
            raise CompileException('nft delete rule requires handle')
        return self._render_head() + self._render_location()


class Set:
    __slots__ = ['_family', '_table', '_name', '_type', '_flags',
                 '_timeout', '_gc_interval', '_size', '_policy', '_auto_merge']

    def __init__(self, family, table, name, type):
        self._family = family
        self._table = table
        self._name = name
        self._type = type
        self._flags = []
        self._timeout = None
        self._gc_interval = None
        self._size = None
        self._policy = None
        self._auto_merge = False

    def flags(self, *flags):
        self._flags.extend(flags)
        return self

    def timeout(self, value):
        self._timeout = value
        return self

    def gc_interval(self, value):
        self._gc_interval = value
        return self

    def size(self, value):
        self._size = value
        return self

    def policy(self, value):
        self._policy = value
        return self

    def auto_merge(self, on=True):
        self._auto_merge = on
        return self

    def _render_ref(self):
        return 'set {} {} {}'.format(
            _family(self._family),
            _ident(self._table, 'table name'),
            _ident(self._name, 'set name'),
        )

    def _render(self):
        opts = ['type ' + _syntax(self._type, 'set type')]
        if self._flags:
            opts.append('flags ' + ', '.join(
                _ident(flag, 'set flag') for flag in self._flags
            ))
        if self._timeout is not None:
            opts.append('timeout ' + _value(self._timeout))
        if self._gc_interval is not None:
            opts.append('gc-interval ' + _value(self._gc_interval))
        if self._size is not None:
            opts.append('size ' + _value(self._size))
        if self._policy is not None:
            opts.append('policy ' + _ident(self._policy, 'set policy'))
        if self._auto_merge:
            opts.append('auto-merge')
        return '{} {{ {}; }}'.format(self._render_ref(), '; '.join(opts))


class Element:
    __slots__ = ['_family', '_table', '_name', '_elements']

    def __init__(self, family, table, name):
        self._family = family
        self._table = table
        self._name = name
        self._elements = []

    def elements(self, *values):
        if len(values) == 1 and isinstance(values[0], (list, tuple, set, frozenset)):
            values = tuple(values[0])
        self._elements = list(values)
        return self

    def _render_head(self):
        return 'element {} {} {}'.format(
            _family(self._family),
            _ident(self._table, 'table name'),
            _ident(self._name, 'set name'),
        )

    def _render(self):
        if not self._elements:
            raise CompileException('nft element has no values')
        return '{} {{ {} }}'.format(
            self._render_head(),
            ', '.join(_value(value) for value in self._elements),
        )


class Nft(Cmd):
    __slots__ = ['_mode', '_file', '_operation']

    def __init__(self):
        super(Nft, self).__init__('nft')
        self._mode = 'command'
        self._file = None
        self._operation = None

    # Global options:

    def numeric(self):
        self._opts.append('-n')
        return self

    def handle(self):
        self._opts.append('-a')
        return self

    def stateless(self):
        self._opts.append('-s')
        return self

    def terse(self):
        self._opts.append('-t')
        return self

    def service(self):
        self._opts.append('-S')
        return self

    def reversedns(self):
        self._opts.append('-N')
        return self

    def guid(self):
        self._opts.append('-u')
        return self

    def numeric_priority(self):
        self._opts.append('-y')
        return self

    def numeric_protocol(self):
        self._opts.append('-p')
        return self

    def numeric_time(self):
        self._opts.append('-T')
        return self

    def check(self):
        self._opts.append('-c')
        return self

    def echo(self):
        self._opts.append('-e')
        return self

    def json(self):
        self._opts.append('-j')
        return self

    def optimize(self):
        self._opts.append('-o')
        return self

    def define(self, name, value):
        self._opts.append(LongOpt('--define', '{}={}'.format(name, value), delim=' '))
        return self

    def includepath(self, path):
        self._opts.append(LongOpt('--includepath', path, delim=' '))
        return self

    def debug(self, level):
        self._opts.append(LongOpt('--debug', level, delim=' '))
        return self

    # Input modes and raw commands:

    def raw(self, command):
        self._set_operation('raw', command)
        return self

    def file(self, path):
        if self._mode != 'command' or self._operation is not None:
            raise CompileException('nft command conflicts with file input mode')
        self._mode = 'file'
        self._file = path
        return self

    def interactive(self):
        if self._mode != 'command' or self._operation is not None:
            raise CompileException('nft command conflicts with interactive mode')
        self._mode = 'interactive'
        return self

    def _set_operation(self, *operation):
        if self._mode != 'command':
            raise CompileException('nft command conflicts with input mode')
        if self._operation is not None:
            raise CompileException('nft command is already set')
        self._operation = operation

    # Ruleset commands:

    def add(self, obj):
        self._set_operation('add', obj)
        return self

    def create(self, obj):
        self._set_operation('create', obj)
        return self

    def insert(self, obj):
        self._set_operation('insert', obj)
        return self

    def replace(self, obj):
        self._set_operation('replace', obj)
        return self

    def delete(self, obj):
        self._set_operation('delete', obj)
        return self

    def destroy(self, obj):
        self._set_operation('destroy', obj)
        return self

    def list_ruleset(self):
        self._set_operation('list_ruleset')
        return self

    def list_tables(self, family=None):
        self._set_operation('list_tables', family)
        return self

    def list_table(self, table):
        self._set_operation('list_table', table)
        return self

    def list_chain(self, chain):
        self._set_operation('list_chain', chain)
        return self

    def list_set(self, set_):
        self._set_operation('list_set', set_)
        return self

    def flush_ruleset(self):
        self._set_operation('flush_ruleset')
        return self

    def flush_table(self, table):
        self._set_operation('flush_table', table)
        return self

    def flush_chain(self, chain):
        self._set_operation('flush_chain', chain)
        return self

    def flush_set(self, set_):
        self._set_operation('flush_set', set_)
        return self

    def _render_command(self):
        operation = self._operation
        kind = operation[0]
        if kind == 'raw':
            return _syntax(operation[1], 'command')
        if kind == 'add':
            return 'add ' + self._render_add(operation[1])
        if kind == 'create':
            obj = operation[1]
            if isinstance(obj, Rule):
                raise CompileException('nft create does not support rules')
            return 'create ' + self._render_add(obj)
        if kind == 'insert':
            obj = operation[1]
            if not isinstance(obj, Rule):
                raise CompileException('nft insert supports only rules')
            return 'insert ' + obj._render_add()
        if kind == 'replace':
            obj = operation[1]
            if not isinstance(obj, Rule):
                raise CompileException('nft replace supports only rules')
            return 'replace ' + obj._render_replace()
        if kind in ('delete', 'destroy'):
            return '{} {}'.format(kind, self._render_delete(operation[1]))
        if kind == 'list_ruleset':
            return 'list ruleset'
        if kind == 'list_tables':
            command = 'list tables'
            family = operation[1]
            if family is not None:
                command += ' ' + _family(family)
            return command
        if kind == 'flush_ruleset':
            return 'flush ruleset'
        if kind in ('list_table', 'list_chain', 'list_set'):
            classes = {'list_table': Table, 'list_chain': Chain, 'list_set': Set}
            names = {'list_table': 'table', 'list_chain': 'chain', 'list_set': 'set'}
            obj = operation[1]
            self._expect(obj, classes[kind], names[kind])
            return 'list ' + obj._render_ref()
        if kind in ('flush_table', 'flush_chain', 'flush_set'):
            classes = {'flush_table': Table, 'flush_chain': Chain, 'flush_set': Set}
            names = {'flush_table': 'table', 'flush_chain': 'chain', 'flush_set': 'set'}
            obj = operation[1]
            self._expect(obj, classes[kind], names[kind])
            return 'flush ' + obj._render_ref()
        raise CompileException('unknown nft operation: {!r}'.format(kind))

    @staticmethod
    def _expect(obj, cls, what):
        if not isinstance(obj, cls):
            raise CompileException('expected nft {}, got {!r}'.format(what, obj))

    def _render_add(self, obj):
        if isinstance(obj, (Table, Chain, Rule, Set, Element)):
            return obj._render()
        raise CompileException('unsupported nft object: {!r}'.format(obj))

    def _render_delete(self, obj):
        if isinstance(obj, (Table, Chain, Set)):
            return obj._render_ref()
        if isinstance(obj, Rule):
            return obj._render_delete()
        if isinstance(obj, Element):
            return obj._render()
        raise CompileException('unsupported nft object: {!r}'.format(obj))


@compiler.when(Nft)
def compile_nft(compiler, cmd: Nft, ctx, state):
    state.opts.append(quote(cmd.cmd))
    for opt in cmd.opts:
        compiler(opt, ctx, state)

    if cmd._mode == 'file':
        state.opts.append(quote('-f'))
        state.opts.append(quote(str(cmd._file)))
    elif cmd._mode == 'interactive':
        state.opts.append(quote('-i'))
    else:
        if cmd._operation is None:
            raise CompileException('nft command is not specified')
        state.opts.append(quote(cmd._render_command()))
