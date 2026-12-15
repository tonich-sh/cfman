
import os
import sys
import pwd
import base64
import getpass
import hashlib
import select
import logging
from typing import Union

from paramiko.client import SSHClient, MissingHostKeyPolicy, RejectPolicy
from paramiko.config import SSH_PORT
from paramiko.agent import AgentRequestHandler
from paramiko.ssh_exception import (
    AuthenticationException,
    BadAuthenticationType,
    SSHException,
)
from paramiko.transport import ServiceRequestingTransport

from . import BaseConnection


MAX_PASSWORD_ATTEMPTS = 3
_PASSWORD_CACHE = {}


def clear_password_cache():
    _PASSWORD_CACHE.clear()


def _is_auth_failure(exc):
    if isinstance(exc, AuthenticationException):
        return True
    return (
        isinstance(exc, SSHException)
        and str(exc) == 'No authentication methods available'
    )


def _password_auth_allowed(exc):
    if isinstance(exc, BadAuthenticationType):
        allowed = exc.allowed_types or []
        return 'password' in allowed or 'keyboard-interactive' in allowed
    return True


class AskHostKeyPolicy(MissingHostKeyPolicy):
    """Ask operator to accept unknown host key and save it to known_hosts."""

    def __init__(self, known_hosts=None):
        if known_hosts is None:
            known_hosts = os.path.expanduser('~/.ssh/known_hosts')
        self.known_hosts = known_hosts

    def missing_host_key(self, client, hostname, key):
        if not sys.stdin.isatty():
            raise SSHException(
                "Server {!r} not found in known_hosts and stdin is not a "
                "terminal; add its key to known_hosts or run interactively "
                "with --accept-new-host".format(hostname)
            )
        digest = hashlib.sha256(key.asbytes()).digest()
        fingerprint = 'SHA256:' + base64.b64encode(digest).decode().rstrip('=')
        answer = input(
            "The authenticity of host {!r} can't be established.\n"
            "{} key fingerprint is {}.\n"
            "Are you sure you want to continue connecting (yes/no)? ".format(
                hostname, key.get_name(), fingerprint
            )
        )
        if answer.strip().lower() not in ('yes', 'y'):
            raise SSHException(
                "Host key for {!r} rejected".format(hostname)
            )
        self.save_host_key(client, hostname, key)

    def save_host_key(self, client, hostname, key):
        client.get_host_keys().add(hostname, key.get_name(), key)
        directory = os.path.dirname(self.known_hosts)
        if directory:
            os.makedirs(directory, mode=0o700, exist_ok=True)
        line = '{} {} {}\n'.format(
            hostname, key.get_name(), key.get_base64()
        )
        fd = os.open(
            self.known_hosts,
            os.O_WRONLY | os.O_APPEND | os.O_CREAT,
            0o600,
        )
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)


class ParamikoConnection(BaseConnection):

    def __init__(self, **kwargs):
        self._kwargs = kwargs
        self._ssh: Union[SSHClient, None] = None
        self._accept_new_host = kwargs.get('accept_new_host', False)
        self._forward_agent = kwargs.get('forward_agent', False)
        self._ask_password = kwargs.get('ask_password', False)

        self.host = None
        self.user = pwd.getpwuid(os.getuid()).pw_name
        self._port = SSH_PORT
        host = kwargs.get('host')
        if host:
            splitted = host.split('@')
            host = splitted.pop(-1)
            if splitted:
                self.user = splitted[-1]
            splitted = host.split(':')
            host = splitted.pop(0)
            if splitted:
                self._port = int(splitted[0])
        self.host = host

    def _new_client(self):
        ssh = SSHClient()
        ssh.load_system_host_keys()
        if self._accept_new_host:
            ssh.set_missing_host_key_policy(AskHostKeyPolicy())
        else:
            ssh.set_missing_host_key_policy(RejectPolicy())
        return ssh

    def _connect_client(self, ssh, password=None):
        timeout = self._kwargs.get('timeout')
        kwargs = {
            'allow_agent': True,
            'timeout': timeout,
            'transport_factory': ServiceRequestingTransport,
        }
        if password is not None:
            kwargs.update(
                password=password,
                allow_agent=False,
                look_for_keys=False,
            )
        ssh.connect(
            self.host,
            self._port,
            self.user,
            **kwargs
        )

    def _connect_with_keys(self):
        self._ssh = self._new_client()
        try:
            self._connect_client(self._ssh)
        except BaseException:
            self._ssh.close()
            self._ssh = None
            raise

    def _connect_with_password(self, password, cache_key):
        self._ssh = self._new_client()
        try:
            self._connect_client(self._ssh, password=password)
        except BaseException:
            self._ssh.close()
            self._ssh = None
            raise
        _PASSWORD_CACHE[cache_key] = password

    def _password_prompt(self, retry=False):
        host = self.host
        if self._port != SSH_PORT:
            host = '{}:{}'.format(host, self._port)
        target = '{}@{}'.format(self.user, host)
        if retry:
            return (
                'Permission denied, please try again.\n'
                'Password for {}: '.format(target)
            )
        return 'Password for {}: '.format(target)

    def connect(self):
        logging.getLogger('paramiko').setLevel(logging.ERROR)
        cache_key = (self.user, self.host, self._port)
        if self._ask_password:
            if not sys.stdin.isatty():
                raise SSHException(
                    'Cannot ask password for {}@{}: stdin is not a '
                    'terminal'.format(self.user, self.host)
                )
            password = _PASSWORD_CACHE.get(cache_key)
            if password is not None:
                try:
                    self._connect_with_password(password, cache_key)
                    return
                except AuthenticationException as exc:
                    _PASSWORD_CACHE.pop(cache_key, None)
                    if not _password_auth_allowed(exc):
                        raise
            for attempt in range(MAX_PASSWORD_ATTEMPTS):
                password = getpass.getpass(
                    self._password_prompt(retry=attempt > 0)
                )
                try:
                    self._connect_with_password(password, cache_key)
                    return
                except AuthenticationException as exc:
                    if (
                        attempt + 1 >= MAX_PASSWORD_ATTEMPTS
                        or not _password_auth_allowed(exc)
                    ):
                        raise
            return

        try:
            self._connect_with_keys()
            return
        except SSHException as exc:
            if not _is_auth_failure(exc) or not _password_auth_allowed(exc):
                raise
            if not sys.stdin.isatty():
                raise

        password = _PASSWORD_CACHE.get(cache_key)
        if password is not None:
            try:
                self._connect_with_password(password, cache_key)
                return
            except AuthenticationException as exc:
                if not _password_auth_allowed(exc) or not sys.stdin.isatty():
                    raise
                _PASSWORD_CACHE.pop(cache_key, None)

        for attempt in range(MAX_PASSWORD_ATTEMPTS):
            password = getpass.getpass(
                self._password_prompt(retry=attempt > 0)
            )
            try:
                self._connect_with_password(password, cache_key)
                return
            except AuthenticationException as exc:
                if (
                    attempt + 1 >= MAX_PASSWORD_ATTEMPTS
                    or not _password_auth_allowed(exc)
                ):
                    raise

    def close(self):
        pass

    def connected(self):
        pass

    def exec_command(self, cmd):
        transport = self._ssh.get_transport()
        ch = transport.open_session()
        if self._forward_agent:
            AgentRequestHandler(ch)
        ch.exec_command(cmd)

        stdin = ''
        stdout = ''
        stderr = ''
        size = 1024 * 1024
        # TODO: write stdin to channel
        while True:

            r, w, x = select.select([ch], [], [], 1)

            if len(r):
                if ch in r:
                    while True:
                        data = ch.recv_stderr(size)
                        if not data:
                            break
                        stderr += data.decode(errors='replace')
                        # for line in data.decode(errors='replace').splitlines():
                        #     print(line.strip())
                    while True:
                        data = ch.recv(size)
                        if not data:
                            break
                        stdout += data.decode(errors='replace')
                        # for line in data.decode(errors='replace').splitlines():
                        #     print(line.strip())

            if ch.exit_status_ready():
                break

        return stdin, stdout, stderr, ch.recv_exit_status()

    def put_file(self, local, remote):
        is_file_object = hasattr(local, 'seek') and callable(local.seek)
        sftp = self._ssh.open_sftp()
        if is_file_object:
            sftp.putfo(local, remote)
        else:
            sftp.put(local, remote)
        return remote

    def fetch_file(self, remote, local):
        is_file_object = hasattr(local, 'seek') and callable(local.seek)
        sftp = self._ssh.open_sftp()
        if is_file_object:
            sftp.getfo(remote, local)
        else:
            sftp.get(remote, local)
        return remote

    def put_dir(self, local_path, remote_path):
        assert os.path.isdir(local_path)
        sftp = self._ssh.open_sftp()
        if os.path.basename(local_path):
            strip = os.path.dirname(local_path)
        else:
            strip = os.path.dirname(os.path.dirname(local_path))

        remote_paths = []

        for context, dirs, files in os.walk(local_path):
            rcontext = context.replace(strip, '', 1)
            rcontext = rcontext.replace(os.sep, '/')
            rcontext = rcontext.lstrip('/')
            rcontext = os.path.join(remote_path, rcontext)

            exists = False
            try:
                s = sftp.lstat(rcontext)
                exists = True
            except FileNotFoundError:
                pass

            if not exists:
                sftp.mkdir(rcontext)

            for d in dirs:
                n = os.path.join(rcontext, d)
                exists = False
                try:
                    s = sftp.lstat(rcontext)
                    exists = True
                except FileNotFoundError:
                    pass
                if not exists:
                    sftp.mkdir(n)
            for f in files:
                local_path = os.path.join(context, f)
                n = os.path.join(rcontext, f)
                p = sftp.put(local_path, n)
                remote_paths.append(p)

        return remote_paths

    # def fetch_dir(self):
    #     pass

    def stat(self, remote):
        sftp = self._ssh.open_sftp()
        return sftp.lstat(remote)
