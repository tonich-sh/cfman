
from shlex import split

import pytest

from cfman.cmdbuilder.commands import nft
from cfman.cmdbuilder.compiler import CompileException, compiler


def compile_cmd(cmd):
    s, params = compiler(cmd, None)
    assert params == []
    return s


def test_nft_list_ruleset():
    cmd = nft.Nft().numeric().handle().list_ruleset()
    assert compile_cmd(cmd) == "nft -n -a 'list ruleset'"


def test_nft_list_tables():
    assert compile_cmd(nft.Nft().list_tables()) == "nft 'list tables'"
    assert compile_cmd(nft.Nft().list_tables('inet')) == "nft 'list tables inet'"


def test_nft_list_and_flush_objects():
    table = nft.Table('inet', 'filter')
    chain = nft.Chain('inet', 'filter', 'input')
    set_ = nft.Set('inet', 'filter', 'ports', 'inet_service')

    assert compile_cmd(nft.Nft().list_table(table)) == "nft 'list table inet filter'"
    assert compile_cmd(nft.Nft().list_chain(chain)) == "nft 'list chain inet filter input'"
    assert compile_cmd(nft.Nft().list_set(set_)) == "nft 'list set inet filter ports'"
    assert compile_cmd(nft.Nft().flush_ruleset()) == "nft 'flush ruleset'"
    assert compile_cmd(nft.Nft().flush_table(table)) == "nft 'flush table inet filter'"
    assert compile_cmd(nft.Nft().flush_chain(chain)) == "nft 'flush chain inet filter input'"
    assert compile_cmd(nft.Nft().flush_set(set_)) == "nft 'flush set inet filter ports'"


def test_nft_add_table():
    cmd = nft.Nft().add(nft.Table('inet', 'filter'))
    assert compile_cmd(cmd) == "nft 'add table inet filter'"


def test_nft_add_chain():
    cmd = (
        nft.Nft().add(
            nft.Chain('inet', 'filter', 'input')
            .type('filter').hook('input').priority(0).policy('accept')
        )
    )
    assert compile_cmd(cmd) == (
        "nft 'add chain inet filter input "
        "{ type filter hook input priority 0; policy accept; }'"
    )
    argv = split(compile_cmd(cmd))
    assert argv[0] == 'nft'
    assert len(argv) == 2
    assert argv[1].startswith('add chain inet filter input {')


def test_nft_add_regular_chain():
    cmd = nft.Nft().add(nft.Chain('ip', 'filter', 'custom'))
    assert compile_cmd(cmd) == "nft 'add chain ip filter custom'"


def test_nft_add_netdev_chain():
    cmd = nft.Nft().add(
        nft.Chain('netdev', 'filter', 'ingress')
        .type('filter').hook('ingress').device('eth0').priority(0)
    )
    assert compile_cmd(cmd) == (
        "nft 'add chain netdev filter ingress "
        "{ type filter hook ingress device eth0 priority 0; }'"
    )


def test_nft_chain_requires_complete_base():
    cmd = nft.Nft().add(nft.Chain('inet', 'filter', 'input').type('filter').hook('input'))
    with pytest.raises(CompileException):
        compile_cmd(cmd)


def test_nft_add_rule():
    rule = (
        nft.Rule('inet', 'filter', 'input')
        .iif('eth0')
        .expr('ip saddr', '10.0.0.0/8')
        .expr('tcp dport', 22)
        .counter()
        .accept()
        .comment('ssh')
    )
    cmd = nft.Nft().add(rule)
    assert compile_cmd(cmd) == (
        "nft 'add rule inet filter input iif eth0 ip saddr 10.0.0.0/8 "
        "tcp dport 22 counter accept comment \"ssh\"'"
    )


def test_nft_rule_expressions_and_statements():
    rule = (
        nft.Rule('inet', 'filter', 'input')
        .oif('eth1')
        .expr('tcp dport', [22, 80, 443])
        .not_expr('ip saddr', '192.168.1.0/24')
        .limit('10/second', burst=5)
        .log('allowed')
        .jump('other')
    )
    cmd = nft.Nft().add(rule)
    assert compile_cmd(cmd) == (
        "nft 'add rule inet filter input oif eth1 tcp dport { 22, 80, 443 } "
        "ip saddr != 192.168.1.0/24 limit rate 10/second burst 5 packets "
        "log prefix \"allowed\" jump other'"
    )


def test_nft_rule_verdicts_and_raw():
    rule = (
        nft.Rule('ip', 'filter', 'output')
        .expr('iifname', 'eth*')
        .raw('ct state established,related')
        .return_()
    )
    assert compile_cmd(nft.Nft().add(rule)) == (
        "nft 'add rule ip filter output iifname \"eth*\" ct state established,related return'"
    )

    rule = (
        nft.Rule('inet', 'filter', 'input')
        .expr('tcp dport', 25)
        .reject('icmp type port-unreachable')
        .comment('no smtp')
    )
    assert compile_cmd(nft.Nft().add(rule)) == (
        "nft 'add rule inet filter input tcp dport 25 "
        "reject with icmp type port-unreachable comment \"no smtp\"'"
    )


def test_nft_rule_counter_with_values():
    rule = nft.Rule('inet', 'filter', 'input').counter(10, 1000).drop()
    assert compile_cmd(nft.Nft().add(rule)) == (
        "nft 'add rule inet filter input counter packets 10 bytes 1000 drop'"
    )


def test_nft_rule_set_values_and_raw_value():
    rule = (
        nft.Rule('inet', 'filter', 'input')
        .expr('ip saddr', {'10.0.0.2', '10.0.0.1'})
        .expr('ip daddr', nft.Raw('10.0.0.0/8'))
        .goto('next')
    )
    assert compile_cmd(nft.Nft().add(rule)) == (
        "nft 'add rule inet filter input ip saddr { 10.0.0.1, 10.0.0.2 } "
        "ip daddr 10.0.0.0/8 goto next'"
    )


def test_nft_rule_comment_stays_one_argument():
    text = "x'; touch /tmp/pwn; echo 'a; flush ruleset; b"
    cmd = nft.Nft().add(
        nft.Rule('inet', 'filter', 'input').accept().comment(text)
    )
    s = compile_cmd(cmd)
    argv = split(s)
    assert argv == [
        'nft',
        'add rule inet filter input accept comment "{}"'.format(text),
    ]


def test_nft_rule_rejects_double_quote_and_control_in_comment():
    for text in ['a"b', 'a\nb', 'a\x00b']:
        cmd = nft.Nft().add(nft.Rule('inet', 'filter', 'input').accept().comment(text))
        with pytest.raises(CompileException):
            compile_cmd(cmd)


def test_nft_create_objects():
    assert compile_cmd(nft.Nft().create(nft.Table('inet', 'filter'))) == (
        "nft 'create table inet filter'"
    )
    assert compile_cmd(nft.Nft().create(nft.Chain('inet', 'filter', 'input'))) == (
        "nft 'create chain inet filter input'"
    )
    assert compile_cmd(nft.Nft().create(nft.Set('inet', 'filter', 'ports', 'inet_service'))) == (
        "nft 'create set inet filter ports { type inet_service; }'"
    )
    rule = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().create(rule))


def test_nft_rule_location():
    rule = nft.Rule('inet', 'filter', 'input').handle(5).expr('tcp dport', 22).accept()
    assert compile_cmd(nft.Nft().add(rule)) == (
        "nft 'add rule inet filter input handle 5 tcp dport 22 accept'"
    )
    assert compile_cmd(nft.Nft().insert(rule)) == (
        "nft 'insert rule inet filter input handle 5 tcp dport 22 accept'"
    )

    rule = nft.Rule('inet', 'filter', 'input').index(0).expr('tcp dport', 22).accept()
    assert compile_cmd(nft.Nft().insert(rule)) == (
        "nft 'insert rule inet filter input index 0 tcp dport 22 accept'"
    )


def test_nft_replace_and_delete_rule_require_handle():
    rule = nft.Rule('inet', 'filter', 'input').handle(5).expr('tcp dport', 22).accept()
    assert compile_cmd(nft.Nft().replace(rule)) == (
        "nft 'replace rule inet filter input handle 5 tcp dport 22 accept'"
    )
    assert compile_cmd(nft.Nft().delete(rule)) == (
        "nft 'delete rule inet filter input handle 5'"
    )
    assert compile_cmd(nft.Nft().destroy(rule)) == (
        "nft 'destroy rule inet filter input handle 5'"
    )

    no_handle = nft.Rule('inet', 'filter', 'input').expr('tcp dport', 22).accept()
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().delete(no_handle))
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().replace(no_handle))


def test_nft_delete_and_destroy_objects():
    table = nft.Table('inet', 'filter')
    chain = nft.Chain('inet', 'filter', 'input')
    set_ = nft.Set('inet', 'filter', 'ports', 'inet_service')
    element = nft.Element('inet', 'filter', 'ports').elements(22, 80)

    assert compile_cmd(nft.Nft().delete(table)) == "nft 'delete table inet filter'"
    assert compile_cmd(nft.Nft().delete(chain)) == "nft 'delete chain inet filter input'"
    assert compile_cmd(nft.Nft().delete(set_)) == "nft 'delete set inet filter ports'"
    assert compile_cmd(nft.Nft().delete(element)) == (
        "nft 'delete element inet filter ports { 22, 80 }'"
    )
    assert compile_cmd(nft.Nft().destroy(table)) == "nft 'destroy table inet filter'"
    assert compile_cmd(nft.Nft().destroy(chain)) == "nft 'destroy chain inet filter input'"
    assert compile_cmd(nft.Nft().destroy(set_)) == "nft 'destroy set inet filter ports'"


def test_nft_set():
    cmd = nft.Nft().add(
        nft.Set('inet', 'filter', 'ports', 'inet_service')
        .flags('interval', 'timeout')
        .timeout('1h')
        .gc_interval('10s')
        .size(65535)
        .policy('performance')
        .auto_merge()
    )
    assert compile_cmd(cmd) == (
        "nft 'add set inet filter ports { type inet_service; "
        "flags interval, timeout; timeout 1h; gc-interval 10s; size 65535; "
        "policy performance; auto-merge; }'"
    )
    argv = split(compile_cmd(cmd))
    assert argv[0] == 'nft' and len(argv) == 2


def test_nft_set_compound_type():
    cmd = nft.Nft().add(nft.Set('inet', 'filter', 'addrs', 'ipv4_addr . inet_service'))
    assert compile_cmd(cmd) == (
        "nft 'add set inet filter addrs { type ipv4_addr . inet_service; }'"
    )


def test_nft_element():
    cmd = nft.Nft().add(nft.Element('inet', 'filter', 'ports').elements(22, 80, 443))
    assert compile_cmd(cmd) == (
        "nft 'add element inet filter ports { 22, 80, 443 }'"
    )
    cmd = nft.Nft().add(nft.Element('inet', 'filter', 'ports').elements([22, 80]))
    assert compile_cmd(cmd) == "nft 'add element inet filter ports { 22, 80 }'"
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().add(nft.Element('inet', 'filter', 'ports')))


def test_nft_identifiers_are_validated():
    bad_values = [
        nft.Table('inet', 'filter; flush ruleset'),
        nft.Table('inet', '1filter'),
        nft.Table('inet', 'filter name'),
        nft.Table('inet', 'filter"name'),
        nft.Table('badfamily', 'filter'),
        nft.Chain('inet', 'filter', 'in;put'),
        nft.Set('inet', 'filter', 'bad set', 'inet_service'),
    ]
    for table in bad_values:
        with pytest.raises(CompileException):
            compile_cmd(nft.Nft().add(table))


def test_nft_file_and_interactive():
    assert compile_cmd(nft.Nft().check().file('/etc/nftables.conf')) == (
        "nft -c -f /etc/nftables.conf"
    )
    assert compile_cmd(nft.Nft().file('/etc/nft rules.conf')) == (
        "nft -f '/etc/nft rules.conf'"
    )
    assert compile_cmd(nft.Nft().interactive()) == "nft -i"


def test_nft_global_options():
    cmd = (
        nft.Nft()
        .define('ssh_port', 22)
        .includepath('/etc/nftables.d')
        .debug('netlink')
        .json()
        .list_ruleset()
    )
    assert compile_cmd(cmd) == (
        "nft --define ssh_port=22 --includepath /etc/nftables.d "
        "--debug netlink -j 'list ruleset'"
    )


def test_nft_raw_command():
    s = compile_cmd(nft.Nft().numeric().raw('list flowtables'))
    assert s == "nft -n 'list flowtables'"
    assert split(s) == ['nft', '-n', 'list flowtables']


def test_nft_command_conflicts_and_empty():
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft())
    with pytest.raises(CompileException):
        nft.Nft().file('/etc/nftables.conf').list_ruleset()
    with pytest.raises(CompileException):
        nft.Nft().list_ruleset().file('/etc/nftables.conf')
    with pytest.raises(CompileException):
        nft.Nft().list_ruleset().raw('flush ruleset')


def test_nft_unsupported_operations():
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().insert(nft.Table('inet', 'filter')))
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().replace(nft.Table('inet', 'filter')))
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().flush_table(nft.Chain('inet', 'filter', 'input')))
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().add(object()))
    with pytest.raises(CompileException):
        compile_cmd(nft.Nft().add(nft.Rule('inet', 'filter', 'input')))
