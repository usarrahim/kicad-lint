import pytest

from kicad_lint.read.sexpr import SExprError, child, children, flag, parse, text_of


def test_nested_lists_and_strings():
    node = parse('(a (b "x y" 1.5) (b "") (c))')
    assert node == ["a", ["b", "x y", "1.5"], ["b", ""], ["c"]]
    assert len(children(node, "b")) == 2
    assert child(node, "c") == ["c"]
    assert child(node, "missing") is None


def test_escapes_in_strings():
    assert parse(r'(t "say \"hi\"\nback\\slash")')[1] == 'say "hi"\nback\\slash'


def test_brackets_inside_strings_do_not_count():
    assert parse('(t "a) (b" (u 1))') == ["t", "a) (b", ["u", "1"]]


def test_text_of_uses_the_default():
    node = parse('(symbol (unit 2) (name "x"))')
    assert text_of(node, "unit") == "2"
    assert text_of(node, "mirror", "none") == "none"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("(p hide)", True), ("(p (hide yes))", True), ("(p (hide no))", False), ("(p)", False)],
)
def test_flags_of_all_kicad_versions(text, expected):
    assert flag(parse(text), "hide") is expected


@pytest.mark.parametrize("text", ["", "(a (b)", "a)", "()"])
def test_broken_files_raise(text):
    with pytest.raises(SExprError):
        parse(text)
