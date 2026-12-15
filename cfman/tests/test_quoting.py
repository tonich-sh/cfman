
import random
from enum import Enum
from pathlib import Path
from shlex import split

import pytest

from cfman.cmdbuilder.cmd import Cmd, LongOpt, Prefix
from cfman.cmdbuilder.commands import edit, file, sudo
from cfman.cmdbuilder.compiler import CompileException, compiler


def test_str_quoted():
    c = Cmd('echo', 'a; touch /tmp/pwn')
    s, params = compiler(c, None)
    assert split(s) == ['echo', 'a; touch /tmp/pwn']


def test_path_quoted():
    c = file.Cat(Path('/tmp/report; id'))
    s, params = compiler(c, None)
    assert split(s) == ['cat', '/tmp/report; id']


def test_enum_quoted():
    class Database(Enum):
        KEY = 'passwd; id'

    c = Cmd('getent', Database.KEY)
    s, params = compiler(c, None)
    assert split(s) == ['getent', 'passwd; id']


def test_prefix_quoted():
    p = Prefix('!', LongOpt('--proto', 'tcp', delim=' '))
    s, params = compiler(p, None)
    assert split(s) == ['!', '--proto', 'tcp']


def test_shell_path_injection():
    c = file.Rm('/tmp/x; touch /tmp/pwn').force()
    s, params = compiler(c, None)
    assert s == "rm -f /tmp/'x; touch '/tmp/pwn"
    assert split(s) == ['rm', '-f', '/tmp/x; touch /tmp/pwn']


def test_shell_path_glob():
    c = file.Rm('/tmp/ok*.log')
    s, params = compiler(c, None)
    assert s == 'rm /tmp/ok*.log'


def test_shell_path_glob_with_spaces():
    c = file.Rm('my files/*.txt')
    s, params = compiler(c, None)
    assert s == "rm 'my files'/*.txt"
    assert split(s) == ['rm', 'my files/*.txt']


def test_shell_path_special_chars():
    path = "/tmp/a$b'c\"d`e\\f g"
    c = file.Rm(path)
    s, params = compiler(c, None)
    assert split(s) == ['rm', path]


def test_shell_path_cyrillic():
    c = file.Rm('/var/отчёт 2026.txt')
    s, params = compiler(c, None)
    assert split(s) == ['rm', '/var/отчёт 2026.txt']


def test_shell_path_newline():
    c = file.Rm('/tmp/a\nb')
    s, params = compiler(c, None)
    assert split(s) == ['rm', '/tmp/a\nb']


def test_shell_path_leading_dash():
    c = file.Rm('-rf /')
    s, params = compiler(c, None)
    assert split(s) == ['rm', './-rf /']


def test_shell_path_leading_glob():
    c = file.Rm('*.log')
    s, params = compiler(c, None)
    assert s == 'rm ./*.log'


def test_shell_path_nul():
    with pytest.raises(CompileException):
        compiler(file.Rm('/tmp/a\x00b'), None)


def test_su_command_injection():
    c = sudo.Su('www').command(file.Cat(Path('/tmp/$(id)')))
    s, params = compiler(c, None)
    # \"'\"' sequences are shell-escaped single quotes from shlex.quote
    assert s == "su -c 'cat '\"'\"'/tmp/$(id)'\"'\"'' www"
    argv = split(s)
    assert argv[0] == 'su' and argv[1] == '-c' and argv[-1] == 'www'
    # the inner command must survive a second shell parse, $(id) stays literal
    assert split(argv[2]) == ['cat', '/tmp/$(id)']


def test_sed_injection():
    c = edit.Sed('/tmp/test1').replace("a'; touch /tmp/pwn; '", 'b')
    s, params = compiler(c, None)
    argv = split(s)
    # sed, expression, -i, path: the expression stays a single argument
    assert argv[0] == 'sed'
    assert argv[1] == "s/a'; touch \\/tmp\\/pwn; '/b/g"
    assert argv[2:] == ['-i', '/tmp/test1']


FUZZ_ALPHABET = (
    [chr(c) for c in range(32, 127)]
    + list('абвёъАЯé中')
    + ['\n', '\t', '\x01']
)


def _random_string(rng):
    return ''.join(rng.choice(FUZZ_ALPHABET) for _ in range(rng.randint(1, 24)))


def _fuzz_enum(value):
    return Enum('FuzzValue', {'KEY': value}).KEY


def test_fuzz_quoting_roundtrip():
    # for random strings compilation followed by shell parsing
    # must give exactly the original arguments
    rng = random.Random(20261215)
    for _ in range(2000):
        s = _random_string(rng)

        # plain string argument
        compiled, _params = compiler(Cmd('echo', s), None)
        assert split(compiled) == ['echo', s]

        # pathlib.Path argument (pathlib normalizes the path itself)
        compiled, _params = compiler(file.Cat(Path(s)), None)
        assert split(compiled) == ['cat', str(Path(s))]

        # enum value argument
        compiled, _params = compiler(Cmd('getent', _fuzz_enum(s)), None)
        assert split(compiled) == ['getent', s]

        # option value argument
        compiled, _params = compiler(Cmd('tar', LongOpt('--file', s, delim=' ')), None)
        assert split(compiled) == ['tar', '--file', s]

        # su -c: the inner command must survive a second shell parse
        compiled, _params = compiler(sudo.Su('user').command(Cmd('echo', s)), None)
        argv = split(compiled)
        assert argv[0] == 'su' and argv[1] == '-c' and argv[-1] == 'user'
        assert split(argv[2]) == ['echo', s]

        # sed: the expression must stay a single argument
        compiled, _params = compiler(edit.Sed('/tmp/f').replace(s, s), None)
        argv = split(compiled)
        assert argv[0] == 'sed'
        assert argv[2:] == ['-i', '/tmp/f']
        pattern = s.replace('/', r'\/')
        repl = s.replace('/', r'\/').replace('(', r'\(').replace(')', r'\)')
        assert argv[1] == 's/{}/{}/g'.format(pattern, repl)

        # shell path: any filename is a single argument, glob chars stay active
        compiled, _params = compiler(file.Rm(s), None)
        argv = split(compiled)
        assert argv[0] == 'rm'
        assert argv[1:] == ['./' + s if s.startswith(('*', '-')) else s]
