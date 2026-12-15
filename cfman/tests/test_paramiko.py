import builtins
import os
import pwd
import sys

import pytest
from paramiko.client import RejectPolicy
from paramiko.ssh_exception import (
    AuthenticationException,
    BadAuthenticationType,
    SSHException,
)

from cfman.executor.connector import paramiko as paramiko_connector
from cfman.executor.connector.paramiko import (
    AskHostKeyPolicy,
    ParamikoConnection,
)


@pytest.fixture(autouse=True)
def clear_password_cache():
    paramiko_connector.clear_password_cache()
    yield
    paramiko_connector.clear_password_cache()


class TtyStdin(object):

    def isatty(self):
        return True


class NonTtyStdin(object):

    def isatty(self):
        return False


class FakeKey(object):

    def asbytes(self):
        return b'test-key'

    def get_name(self):
        return 'ssh-ed25519'

    def get_base64(self):
        return 'AAAA'


class FakeHostKeys(object):

    def __init__(self):
        self.entries = []

    def add(self, hostname, keytype, key):
        self.entries.append((hostname, keytype, key))


class FakeClient(object):

    def __init__(self):
        self.host_keys = FakeHostKeys()

    def get_host_keys(self):
        return self.host_keys


def local_user():
    return pwd.getpwuid(os.getuid()).pw_name


def test_default_user_is_local_os_user():
    conn = ParamikoConnection(host='example.com')
    assert conn.user == local_user()


def test_explicit_user_overrides_default():
    conn = ParamikoConnection(host='root@example.com:2222')
    assert conn.user == 'root'
    assert conn.host == 'example.com'
    assert conn._port == 2222


def make_connection(monkeypatch, **kwargs):
    created = {}

    class FakeSSHClient(object):

        def __init__(self):
            created['client'] = self
            self.policy = None

        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            self.policy = policy

        def connect(self, *args, **connect_kwargs):
            pass

    monkeypatch.setattr(paramiko_connector, 'SSHClient', FakeSSHClient)
    conn = ParamikoConnection(host='example.com', **kwargs)
    conn.connect()
    return conn, created['client']


def test_default_policy_rejects_unknown_hosts(monkeypatch):
    conn, client = make_connection(monkeypatch)
    assert isinstance(client.policy, RejectPolicy)


def test_accept_new_host_uses_ask_policy(monkeypatch):
    conn, client = make_connection(monkeypatch, accept_new_host=True)
    assert isinstance(client.policy, AskHostKeyPolicy)


def test_ask_policy_non_interactive_fails(monkeypatch, tmp_path):
    class NonTtyStdin(object):
        def isatty(self):
            return False

    monkeypatch.setattr(sys, 'stdin', NonTtyStdin())
    known_hosts = tmp_path / 'known_hosts'
    policy = AskHostKeyPolicy(str(known_hosts))
    with pytest.raises(SSHException):
        policy.missing_host_key(FakeClient(), 'example.com', FakeKey())
    assert not known_hosts.exists()


def test_ask_policy_accepts_and_saves_key(monkeypatch, tmp_path):
    class TtyStdin(object):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    monkeypatch.setattr(builtins, 'input', lambda prompt: 'yes')
    known_hosts = tmp_path / 'ssh' / 'known_hosts'
    client = FakeClient()
    policy = AskHostKeyPolicy(str(known_hosts))
    policy.missing_host_key(client, 'example.com', FakeKey())
    assert client.host_keys.entries == [
        ('example.com', 'ssh-ed25519', client.host_keys.entries[0][2])
    ]
    assert known_hosts.read_text() == 'example.com ssh-ed25519 AAAA\n'
    assert os.stat(known_hosts).st_mode & 0o077 == 0


def test_ask_policy_rejects_on_no(monkeypatch, tmp_path):
    class TtyStdin(object):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    monkeypatch.setattr(builtins, 'input', lambda prompt: 'no')
    known_hosts = tmp_path / 'known_hosts'
    policy = AskHostKeyPolicy(str(known_hosts))
    with pytest.raises(SSHException):
        policy.missing_host_key(FakeClient(), 'example.com', FakeKey())
    assert not known_hosts.exists()


def test_agent_forwarding_is_opt_in(monkeypatch):
    handlers = []
    monkeypatch.setattr(
        paramiko_connector, 'AgentRequestHandler',
        lambda channel: handlers.append(channel),
    )
    monkeypatch.setattr(
        paramiko_connector.select, 'select',
        lambda *args, **kwargs: ([], [], []),
    )

    class FakeChannel(object):

        def exec_command(self, cmd):
            pass

        def exit_status_ready(self):
            return True

        def recv_exit_status(self):
            return 0

    class FakeTransport(object):
        def open_session(self):
            return FakeChannel()

    class FakeSSH(object):
        def get_transport(self):
            return FakeTransport()

    conn = ParamikoConnection(host='example.com')
    conn._ssh = FakeSSH()
    conn.exec_command('ls')
    assert handlers == []

    conn = ParamikoConnection(host='example.com', forward_agent=True)
    conn._ssh = FakeSSH()
    conn.exec_command('ls')
    assert len(handlers) == 1


def make_scripted_client(monkeypatch, connect):
    created = []

    class FakeSSHClient(object):

        def __init__(self):
            self.closed = False
            self.policy = None
            created.append(self)

        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            self.policy = policy

        def connect(self, host, port, user, **kwargs):
            connect(self, host, port, user, kwargs)

        def close(self):
            self.closed = True

    monkeypatch.setattr(paramiko_connector, 'SSHClient', FakeSSHClient)
    return created


def test_password_prompt_after_key_failure(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        if 'password' not in kwargs:
            raise AuthenticationException('Authentication failed.')

    clients = make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or 'secret',
    )

    conn = ParamikoConnection(host='example.com')
    conn.connect()

    assert clients[0].closed is True
    assert clients[1].closed is False
    assert len(calls) == 2
    assert 'password' not in calls[0]
    assert calls[0]['allow_agent'] is True
    assert calls[1]['password'] == 'secret'
    assert calls[1]['allow_agent'] is False
    assert calls[1]['look_for_keys'] is False
    assert prompts == ['Password for {}@example.com: '.format(local_user())]


def test_password_cache_is_per_host_user_port(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        if 'password' not in kwargs:
            raise AuthenticationException('Authentication failed.')

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or 'secret',
    )

    ParamikoConnection(host='root@example.com').connect()
    ParamikoConnection(host='root@example.com').connect()
    assert prompts == ['Password for root@example.com: ']
    assert [call.get('password') for call in calls] == [
        None, 'secret', None, 'secret'
    ]

    ParamikoConnection(host='root@example.com:2222').connect()
    assert prompts == [
        'Password for root@example.com: ',
        'Password for root@example.com:2222: ',
    ]


def test_password_not_prompted_without_tty(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', NonTtyStdin())

    def connect(client, host, port, user, kwargs):
        raise AuthenticationException('Authentication failed.')

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt),
    )

    with pytest.raises(AuthenticationException):
        ParamikoConnection(host='example.com').connect()
    assert prompts == []


def test_wrong_password_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        if kwargs.get('password') == 'right':
            return
        raise AuthenticationException('Authentication failed.')

    make_scripted_client(monkeypatch, connect)
    answers = iter(['wrong', 'right'])
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or next(answers),
    )

    ParamikoConnection(host='example.com').connect()

    assert prompts[0] == 'Password for {}@example.com: '.format(local_user())
    assert prompts[1].startswith('Permission denied, please try again.')
    assert len(prompts) == 2
    assert calls[-1]['password'] == 'right'


def test_wrong_password_stops_after_max_attempts(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        raise AuthenticationException('Authentication failed.')

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or 'wrong',
    )

    with pytest.raises(AuthenticationException):
        ParamikoConnection(host='example.com').connect()
    assert len(prompts) == paramiko_connector.MAX_PASSWORD_ATTEMPTS
    assert len(calls) == paramiko_connector.MAX_PASSWORD_ATTEMPTS + 1


def test_host_key_rejection_does_not_prompt_password(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        raise SSHException("Host key for 'example.com' rejected")

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt),
    )

    with pytest.raises(SSHException):
        ParamikoConnection(host='example.com').connect()
    assert prompts == []
    assert len(calls) == 1


def test_unsupported_password_auth_does_not_prompt(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        raise BadAuthenticationType(
            'Bad authentication type', ['publickey']
        )

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt),
    )

    with pytest.raises(BadAuthenticationType):
        ParamikoConnection(host='example.com').connect()
    assert prompts == []
    assert len(calls) == 1


def test_no_auth_methods_prompts_password(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise SSHException('No authentication methods available')

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or 'secret',
    )

    ParamikoConnection(host='example.com').connect()
    assert prompts == ['Password for {}@example.com: '.format(local_user())]
    assert calls[1]['password'] == 'secret'


def test_stale_cached_password_reprompts(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    current = {'password': 'old'}
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)
        if kwargs.get('password') == current['password']:
            return
        raise AuthenticationException('Authentication failed.')

    make_scripted_client(monkeypatch, connect)
    answers = iter(['old', 'new'])
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or next(answers),
    )

    ParamikoConnection(host='example.com').connect()
    current['password'] = 'new'
    ParamikoConnection(host='example.com').connect()

    assert len(prompts) == 2
    assert calls[-1]['password'] == 'new'


def test_ask_password_flag_skips_key_auth(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', TtyStdin())
    calls = []

    def connect(client, host, port, user, kwargs):
        calls.append(kwargs)

    make_scripted_client(monkeypatch, connect)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt) or 'secret',
    )

    conn = ParamikoConnection(
        host='user@example.com:2222', ask_password=True
    )
    conn.connect()

    assert len(calls) == 1
    assert calls[0]['password'] == 'secret'
    assert calls[0]['allow_agent'] is False
    assert calls[0]['look_for_keys'] is False
    assert prompts == ['Password for user@example.com:2222: ']


def test_ask_password_flag_requires_tty(monkeypatch):
    monkeypatch.setattr(sys, 'stdin', NonTtyStdin())
    created = make_scripted_client(monkeypatch, lambda *args: None)
    prompts = []
    monkeypatch.setattr(
        paramiko_connector.getpass,
        'getpass',
        lambda prompt: prompts.append(prompt),
    )

    with pytest.raises(SSHException):
        ParamikoConnection(
            host='example.com', ask_password=True
        ).connect()
    assert prompts == []
    assert created == []
