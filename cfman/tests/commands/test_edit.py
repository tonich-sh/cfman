
from cfman.cmdbuilder.commands import edit
from cfman.cmdbuilder.compiler import compiler


def test_sed():
    sed = edit.Sed('test1', 'test2', '/tmp/test1')
    s, params = compiler(sed, None)
    assert s == 'sed s/test1/test2/g -i /tmp/test1'
