"""CI-006: the shared registers merge row by row, keep their formatting, and refuse real conflicts."""
import importlib.util
import json
import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("merge_registers", os.path.join(ROOT, ".github", "scripts", "merge_registers.py"))
mr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mr)

HEAD = "area,table,column,sensitivity_class,why,source_file\n"
ROW = 'core,{t},{c},internal,"Why, with a comma.",blueprint/core/x.sql\n'


def rows(*tc):
    return HEAD + "".join(ROW.format(t=t, c=c) for t, c in tc)


def test_csv_both_append():
    base = rows(("a", "1"))
    out = mr.merge_csv(base, rows(("a", "1"), ("b", "1")), rows(("a", "1"), ("c", "1")))
    assert out == rows(("a", "1"), ("c", "1"), ("b", "1"))  # main's row goes after its neighbour, before ours


def test_csv_theirs_inserted_after_its_neighbour():
    base = rows(("a", "1"), ("z", "1"))
    out = mr.merge_csv(base, rows(("a", "1"), ("z", "1"), ("zz", "1")), rows(("a", "1"), ("b", "1"), ("z", "1")))
    assert out == rows(("a", "1"), ("b", "1"), ("z", "1"), ("zz", "1"))


def test_csv_same_row_changed_both_sides_conflicts():
    base = rows(("a", "1"))
    ours = base.replace("internal", "public")
    theirs = base.replace("internal", "confidential")
    with pytest.raises(mr.Conflict):
        mr.merge_csv(base, ours, theirs)


def test_csv_same_row_added_twice_differently_conflicts():
    base = rows(("a", "1"))
    with pytest.raises(mr.Conflict):
        mr.merge_csv(base, base + ROW.format(t="b", c="1"), base + ROW.format(t="b", c="1").replace("internal", "public"))


DOC = """{
  "title": "T",
  "modules": [
    {
      "id": "one", "name": "One",
      "does": ["a", "b", "c"]
    },
    {
      "id": "two", "name": "Two",
      "does": ["x"]
    }
  ],
  "edges": [
    { "from": "one", "to": "two", "label": "l" }
  ]
}
"""


def test_json_both_add_modules_and_keep_formatting():
    three = ',\n    {\n      "id": "three", "name": "Three",\n      "does": []\n    }'
    four = ',\n    {\n      "id": "four", "name": "Four",\n      "does": []\n    }'
    anchor = '      "does": ["x"]\n    }'
    ours, theirs = DOC.replace(anchor, anchor + three), DOC.replace(anchor, anchor + four)
    out = mr.merge_json(DOC, ours, theirs)
    assert [m["id"] for m in json.loads(out)["modules"]] == ["one", "two", "three", "four"]
    assert out.startswith(ours[:ours.index(three)])  # untouched text kept byte for byte


def test_json_append_and_edit_in_one_list():
    ours = DOC.replace('"c"]', '"c", "d"]')
    theirs = DOC.replace('"a", ', '"a2", ')
    out = json.loads(mr.merge_json(DOC, ours, theirs))
    assert out["modules"][0]["does"] == ["a2", "b", "c", "d"]


def test_json_both_append_to_one_list():
    out = json.loads(mr.merge_json(DOC, DOC.replace('["x"]', '["x", "y"]'), DOC.replace('["x"]', '["x", "z"]')))
    assert out["modules"][1]["does"] == ["x", "y", "z"]


def test_json_new_member_and_edges():
    ours = DOC.replace('"label": "l" }', '"label": "l" },\n    { "from": "two", "to": "one", "label": "m" }')
    theirs = DOC.replace('"id": "two", "name": "Two",', '"id": "two", "name": "Two", "item": "CI-006",')
    out = json.loads(mr.merge_json(DOC, ours, theirs))
    assert len(out["edges"]) == 2 and out["modules"][1]["item"] == "CI-006"


def test_json_same_scalar_changed_both_sides_conflicts():
    with pytest.raises(mr.Conflict):
        mr.merge_json(DOC, DOC.replace('"Two"', '"Deux"'), DOC.replace('"Two"', '"Zwei"'))


def test_json_removed_one_side_changed_other_conflicts():
    gone = DOC.replace(',\n    {\n      "id": "two", "name": "Two",\n      "does": ["x"]\n    }', "")
    with pytest.raises(mr.Conflict):
        mr.merge_json(DOC, gone, DOC.replace('["x"]', '["x", "y"]'))


@pytest.mark.parametrize("path", sorted(mr.REGISTERS))
def test_real_register_merges_with_itself(path):
    text = open(os.path.join(ROOT, path), encoding="utf-8").read()
    assert mr.MERGERS[mr.REGISTERS[path]](text, text, text) == text


def test_unexplained_in_a_repo(tmp_path):
    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t"); git("config", "user.name", "t")
    p = tmp_path / "security" / "sensitivity" / "register.csv"
    p.parent.mkdir(parents=True)
    p.write_text(rows(("a", "1"))); git("add", "-A"); git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    p.write_text(rows(("a", "1"), ("b", "1"))); git("commit", "-qam", "main")
    main = git("rev-parse", "HEAD")
    git("checkout", "-qb", "pr", base)
    p.write_text(rows(("a", "1"), ("c", "1"))); git("commit", "-qam", "pr")
    pr = git("rev-parse", "HEAD")
    assert subprocess.run(["git", "-C", str(tmp_path), "merge", "-q", main], capture_output=True).returncode != 0
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert mr.main([]) == 0
        git("commit", "-qm", "merged")
        good = git("rev-parse", "HEAD")
        path = "security/sensitivity/register.csv"
        assert mr.unexplained(base, pr, main, good, [path, "other.txt"]) == ["other.txt"]
        p.write_text(rows(("a", "1"), ("c", "1"), ("b", "1"), ("evil", "1"))); git("commit", "-qam", "extra row")
        assert mr.unexplained(base, pr, main, "HEAD", [path]) == [path]
    finally:
        os.chdir(cwd)


# Review cases: a merge must never duplicate, resurrect or silently pick between values.
@pytest.mark.parametrize("base, ours, theirs", [
    ('{"p": ["x"]}', '{"p": ["x", "E", "F"]}', '{"p": ["x", "E"]}'),                      # same entry appended twice
    ('{"m": [{"id": "x"}, {"id": "y"}]}', '{"m": [{"id": "n"}, {"id": "x"}, {"id": "y"}]}',
     '{"m": [{"id": "x"}, {"id": "y"}, {"id": "n"}]}'),                                   # same id added in two places
    ('{"p": ["a", "b", "c", "d"]}', '{"p": ["b", "a", "c", "d"]}', '{"p": ["b", "c", "d", "a"]}'),
    ('{"m": [{"id": "a"}, {"id": "b", "v": 1}, {"id": "c"}, {"id": "d"}]}',
     '{"m": [{"id": "a"}, {"id": "c"}, {"id": "d"}]}',
     '{"m": [{"id": "a"}, {"id": "c"}, {"id": "d"}, {"id": "b", "v": 2}]}'),              # deleted vs moved+changed
    ('{"m": [{"id": "x"}]}', '{"m": [{"id": "x"}, {"id": "n", "a": 1}]}',
     '{"m": [{"id": "x"}, {"id": "n", "b": 2}]}'),                                        # same id, different content
    ('{"a": 0}', '{"a": 0, "k": 1}', '{"a": 0, "k": null}'),
    ('{"k": 1}', '{"k": 2}', '{"k": true}'),
])
def test_json_review_cases_conflict(base, ours, theirs):
    with pytest.raises(mr.Conflict):
        mr.merge_json(base, ours, theirs)


def test_json_same_entry_appended_by_both_is_kept_once():
    out = json.loads(mr.merge_json('{"p": ["x"]}', '{"p": ["x", "E"]}', '{"p": ["x", "E"]}'))
    assert out["p"] == ["x", "E"]


def test_csv_keeps_odd_characters_and_refuses_multiline_records():
    odd = HEAD + 'core,a,1,internal,"form\x0cfeed",x.sql\n'
    assert mr.merge_csv(odd, odd, odd) == odd
    multi = HEAD + 'core,a,1,internal,"two\nlines",x.sql\n'
    with pytest.raises(mr.Conflict):
        mr.merge_csv(multi, multi, multi)


def test_unexplained_refuses_crlf_and_exec_bit(tmp_path):
    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t"); git("config", "user.name", "t"); git("config", "core.autocrlf", "false")
    path = "security/sensitivity/register.csv"
    p = tmp_path / path
    p.parent.mkdir(parents=True)
    p.write_bytes(rows(("a", "1")).encode()); git("add", "-A"); git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert mr.unexplained(base, base, base, "HEAD", [path]) == []
        p.write_bytes(rows(("a", "1")).replace("\n", "\r\n").encode()); git("commit", "-qam", "crlf")
        assert mr.unexplained(base, base, base, "HEAD", [path]) == [path]
        p.write_bytes(rows(("a", "1")).encode()); git("add", path); git("update-index", "--chmod=+x", path); git("commit", "-qm", "exec")
        assert mr.unexplained(base, base, base, "HEAD", [path]) == [path]
    finally:
        os.chdir(cwd)
