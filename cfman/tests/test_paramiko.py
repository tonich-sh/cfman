import builtins
import os
import sys

import pytest
from paramiko.client import RejectPolicy
from paramiko.ssh_exception import SSHException

from cfman.executor.connector import paramiko as paramiko_connector
from cfman.executor.connector.paramiko import (
    AskHostKeyPolicy,
    ParamikoConnection,
)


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
