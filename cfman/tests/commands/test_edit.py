
from cfman.cmdbuilder.commands import edit
from cfman.cmdbuilder.compiler import compiler


def test_sed_replace():
    sed = edit.Sed('/tmp/test1').replace('test1', 'test2')
    s, params = compiler(sed, None)
    assert s == 'sed s/test1/test2/g -i /tmp/test1'


def test_sed_delete():
    sed = edit.Sed('/tmp/test1').delete('test')
    s, params = compiler(sed, None)
    assert s == 'sed /test/d -i /tmp/test1'


def test_sed_replace_and_delete():
    sed = edit.Sed('/tmp/test1').replace('a', 'b').delete('c')
    s, params = compiler(sed, None)
    assert s == 'sed s/a/b/g /c/d -i /tmp/test1'


def test_sed_without_path():
    sed = edit.Sed().replace('a', 'b')
    s, params = compiler(sed, None)
    assert s == 'sed s/a/b/g'
