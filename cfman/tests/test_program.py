
from cfman.executor import job
from cfman.executor import program as program_module
from cfman.executor.program import Program


def test_parse_global_opts():
    program = Program()
    opts, tail = program.parse_global_opts(*['--hosts', 'root@deploy,root@test'])
    assert opts.hosts == 'root@deploy,root@test'
    assert opts.accept_new_host is False
    assert opts.forward_agent is False
    assert opts.ask_password is False


def test_parse_global_opts_security_flags():
    program = Program()
    opts, tail = program.parse_global_opts(
        '--accept-new-host', '-A', '-P', '--hosts', 'example.com'
    )
    assert opts.accept_new_host is True
    assert opts.forward_agent is True
    assert opts.ask_password is True
    assert opts.hosts == 'example.com'


def test_run_passes_ask_password_to_remote(monkeypatch):
    seen = []

    class FakeRemote(object):

        def __init__(self, host, **kwargs):
            seen.append((host, kwargs))

    monkeypatch.setattr(program_module, 'Remote', FakeRemote)

    @job.job
    def test_ask_password_job(ctx):
        pass

    program = Program()
    program.run([
        '--ask-password',
        '--hosts', 'user@example.com',
        'cfman.tests.test_program.test_ask_password_job',
    ])
    assert seen == [(
        'user@example.com',
        {
            'accept_new_host': False,
            'forward_agent': False,
            'ask_password': True,
        },
    )]


def test_parse_job_opts():
    job.registry = {'job1': job.Job(lambda x: None), 'job2': job.Job(lambda x: None)}
    program = Program()
    opts = program.parse_job_opts(*['job1', '--env=dev', 'job2', '--env=prod'])
    assert opts == {'job1': ['--env=dev'], 'job2': ['--env=prod']}


def test_run_a_decorated_job():

    a = 5

    @job.job
    def test1(ctx):
        nonlocal a
        a = 10

    program = Program()
    program.run(['cfman.tests.test_program.test1'])
    assert a == 10
