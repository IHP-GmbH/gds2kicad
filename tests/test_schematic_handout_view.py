# SPDX-License-Identifier: GPL-3.0-or-later
"""view_handout: the handout drawn from a source file's classic view.

Hermetic: the view and its die folders are written into tmp_path for the
test, and the working directory is the folder a source file would sit in. The
drawn sheet is read back with the classic reader's native read. One view is
packaging-flow's own: a copy of chiplet-spec's classic view fixture, frozen in
tests/data/frozen/classic_view and named file by file in classic_view.SOURCE.
"""

import ast
import copy
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import chiplet_to_kicad_sch as g  # noqa: E402
import die_handout as dh  # noqa: E402
import kicad_sch_to_connectivity as reader  # noqa: E402
import sexpr_io as sx  # noqa: E402
import view_handout as vh  # noqa: E402
from test_schematic_handout_dies import _folder  # noqa: E402

STAMP = "sheet-digest/1:" + "0123456789abcdef" * 4
FROZEN = Path(__file__).resolve().parent / "data" / "frozen" / "classic_view"

# A two-lane port D, a supply and a ground, an open EN, an external OUT and
# a spare pin the file states nowhere.
TX = [("D0", "D", 0, "signal", "output"), ("D1", "D", 1, "signal", "output"),
      ("VDD", "VDD", 0, "power", "bidir"), ("VSS", "VSS", 0, "ground", "bidir"),
      ("EN", "EN", 0, "signal", "input"), ("OUT", "OUT", 0, "signal", "output"),
      ("SPARE", "SPARE", 0, "signal", "input")]
RX = [("D0", "D", 0, "signal", "input"), ("D1", "D", 1, "signal", "input"),
      ("VDD", "VDD", 0, "power", "bidir"), ("VSS", "VSS", 0, "ground", "bidir"),
      ("IN", "IN", 0, "signal", "input")]


def _die(ref, cell, pins, method="", thickness=""):
    return {"ref": ref, "part": {"lib": "chiplet_dies", "name": cell},
            "fields": {"Die": f"dies/{cell}", "Method": method, "Thickness_um": thickness},
            "pins": pins}


def _pad(ref, edge):
    return {"ref": ref, "part": {"lib": "chiplet_system", "name": "EXT_PAD"},
            "fields": {"Edge": edge}, "pins": ["1"]}


VIEW = {
    "view": "classic/1", "body_form": "1.3",
    "body": {
        "symbols": [_die("U1", "TX", ["D0", "D1", "VDD", "VSS", "EN", "OUT", "SPARE"]),
                    _die("U2", "RX", ["D0", "D1", "VDD", "VSS", "IN"], "flip_chip", "750"),
                    _pad("J1", "north"), _pad("J2", "east")],
        "nets": [{"name": "D0", "endpoints": [["U1", "D0"], ["U2", "D0"]]},
                 {"name": "D1", "endpoints": [["U1", "D1"], ["U2", "D1"]]},
                 {"name": "VDD", "endpoints": [["U1", "VDD"], ["U2", "VDD"], ["J1", "1"]]},
                 {"name": "VSS", "endpoints": [["U1", "VSS"], ["U2", "VSS"]]},
                 {"name": "DOUT", "endpoints": [["U1", "OUT"], ["J2", "1"]]}],
        "rails": [{"name": "VDD", "class": "power", "volts": "1.2"},
                  {"name": "VSS", "class": "ground", "volts": None}],
        "open": [["U1", "EN"]]},
    "bare": [["U1", "SPARE"], ["U2", "IN"]],
    "stamp": STAMP,
}


@pytest.fixture
def src(tmp_path, monkeypatch):
    """The folder a source file sits in: its die folders, and the cwd."""
    _folder(tmp_path / "dies" / "TX", "TX", TX)
    _folder(tmp_path / "dies" / "RX", "RX", RX)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write(src, view, name="view.json"):
    path = src / name
    path.write_text(json.dumps(view), encoding="utf-8")
    return path


def _draw(src, view=VIEW, out="system"):
    vh.view_handout(_write(src, view), src / out)
    return src / out


def _read(out, name="system"):
    return reader.read_form_native(
        out / f"{name}.kicad_sch", None, out / "form.json",
        library=out / g.HANDOUT_LIB_FILE, system_library=out / "chiplet_system.kicad_sym",
        mode="classic")


def _eps(rows):
    return sorted(sorted(map(tuple, r)) for r in rows)


def _drawn(form, view=VIEW):
    """What criterion 2 compares: per symbol ref, part, the fields the view
    states and pins; the named nets; rails; open. The form also carries KiCad's
    own fields (Footprint, Datasheet, Description), which are the drawing's,
    and an auto-named net of one pin for each pin left unwired."""
    keys = {s["ref"]: set(s["fields"]) for s in view["body"]["symbols"]}
    return {"symbols": sorted((s["ref"], s["part"]["lib"], s["part"]["name"],
                               sorted((k, v) for k, v in s["fields"].items()
                                      if k in keys.get(s["ref"], ())),
                               sorted(s["pins"]))
                              for s in form["symbols"]),
            "nets": {n["name"]: sorted(map(tuple, n["endpoints"])) for n in form["nets"]
                     if not n["auto_named"]},
            "rails": sorted((r["name"], r["class"], r["volts"]) for r in form["rails"]),
            "open": sorted(map(tuple, form["open"]))}


def _expected(view):
    body = view["body"]
    return {"symbols": sorted((s["ref"], s["part"]["lib"], s["part"]["name"],
                               sorted(s["fields"].items()), sorted(s["pins"]))
                              for s in body["symbols"]),
            "nets": {n["name"]: sorted(map(tuple, n["endpoints"])) for n in body["nets"]},
            "rails": sorted((r["name"], r["class"], r["volts"]) for r in body["rails"]),
            "open": sorted(map(tuple, body["open"]))}


def _collapse(view):
    """The red: a port's lanes drawn under the port's own net name."""
    red = copy.deepcopy(view)
    nets = red["body"]["nets"]
    lanes = [n for n in nets if n["name"] in ("D0", "D1")]
    nets[:] = [n for n in nets if n not in lanes]
    nets.append({"name": "D", "endpoints": [e for n in lanes for e in n["endpoints"]]})
    return red


# ------------------------------------------------------------------ J1a

def test_the_drawing_reads_back_as_the_view(src):
    form = _read(_draw(src))
    assert form["refusals"] == []
    assert _drawn(form) == _expected(VIEW)


def _source_sums():
    lines = FROZEN.with_name("classic_view.SOURCE").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("# chiplet-spec ")
    return {name: digest for digest, name in (line.split("  ", 1) for line in lines[1:])}


def test_the_frozen_copy_is_what_its_source_file_names():
    held = {p.relative_to(FROZEN).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in FROZEN.rglob("*") if p.is_file()}
    assert held == _source_sums()


def test_the_frozen_view_reads_back(tmp_path, monkeypatch):
    src = tmp_path / "source"
    shutil.copytree(FROZEN, src)
    monkeypatch.chdir(src)
    view = json.loads((src / "view.json").read_text(encoding="utf-8"))
    form = _read(_draw(src, view))
    assert form["refusals"] == []
    assert _drawn(form, view) == _expected(view)
    alone = {tuple(n["endpoints"][0]) for n in form["nets"]
             if n["auto_named"] and len(n["endpoints"]) == 1}
    assert view["bare"] and all(tuple(p) in alone and p not in form["open"]
                                for p in view["bare"])
    assert form["front_end"]["sheet_digest"] == view["stamp"]


def _as_written(view):
    """The view as packaging-flow writes it: form 1.4, a method always stated
    and a thickness left open, an external net named <instance>_<port> and an
    unplaced entry with an empty Edge."""
    four = _as_1_4(view)
    u1 = four["body"]["symbols"][0]
    u1["fields"]["Method"] = "flip_chip"
    four["body"]["symbols"][3]["fields"]["Edge"] = ""
    for net in four["body"]["nets"]:
        if net["name"] == "DOUT":
            net["name"] = "U1_OUT"
    return four


def test_the_view_as_written_reads_back(src):
    view = _as_written(VIEW)
    form = _read(_draw(src, view))
    assert form["refusals"] == []
    assert _drawn(form, view) == _expected(view)


def _die_named_j1(view):
    """A die whose id is J1: the entries skip it and are J2 and J3."""
    text = json.dumps(view)
    for old, new in (('"J2"', '"J3"'), ('"J1"', '"J2"'), ('"U1"', '"J1"')):
        text = text.replace(old, new)
    return json.loads(text)


def test_a_die_named_like_an_entry_reads_back(src):
    view = _die_named_j1(_as_written(VIEW))
    assert [s["ref"] for s in view["body"]["symbols"]] == ["J1", "U2", "J2", "J3"]
    form = _read(_draw(src, view))
    assert form["refusals"] == []
    assert _drawn(form, view) == _expected(view)


def test_bare_pins_are_on_no_net_and_unflagged(src):
    form = _read(_draw(src))
    alone = {tuple(n["endpoints"][0]) for n in form["nets"]
             if n["auto_named"] and len(n["endpoints"]) == 1}
    flagged = {tuple(e) for e in form["open"]}
    for pin in map(tuple, VIEW["bare"]):
        assert pin in alone and pin not in flagged


def test_red_lane_names_collapsed_fail_the_nets_equality(src):
    """Drawn from a view whose lanes carry the port's name, the sheet reads
    back with one net D where the view has D0 and D1."""
    form = _read(_draw(src, _collapse(VIEW)))
    assert _drawn(form)["nets"] != _expected(VIEW)["nets"]
    assert "D" in _drawn(form)["nets"] and "D0" not in _drawn(form)["nets"]


def test_byte_equal_twice(src):
    out = _draw(src)
    first = {p.name: p.read_bytes() for p in out.iterdir()}
    for p in out.iterdir():
        p.unlink()
    out.rmdir()
    _draw(src)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == first
    again = vh.view_handout(src / "view.json", out)
    assert set(again) == set(first)


# ------------------------------------------------------------------ J3

def _comment_2(sheet):
    tree = sx.parse(sheet.read_text(encoding="utf-8"))
    block = sx.find(tree, "title_block")
    return [str(c[2]) for c in sx.find_all(block, "comment") if str(c[1]) == "2"]


def test_the_stamp_is_comment_2_and_the_sheet_digest(src):
    out = _draw(src)
    assert _comment_2(out / "system.kicad_sch") == [STAMP]
    assert _read(out)["front_end"]["sheet_digest"] == STAMP


@pytest.mark.parametrize("stamp", ["sheet-digest/7:" + "f" * 64,
                                   "sheet-digest/12:" + "0123456789abcdef" * 4])
def test_a_stamp_of_any_version_is_written_as_given(src, stamp):
    out = _draw(src, {**VIEW, "stamp": stamp})
    assert _comment_2(out / "system.kicad_sch") == [stamp]
    assert _read(out)["front_end"]["sheet_digest"] == stamp


def test_a_die_folder_handout_has_no_comment_2_and_no_key(src):
    out = src / "dies_only"
    folder = _folder(out / "dies" / "TX", "TX", TX)
    dh.die_handout([folder], out, 80, name="dies_only")
    sheet = out / "dies_only.kicad_sch"
    assert _comment_2(sheet) == []
    form = reader.read_form_native(
        sheet, None, out / "form.json", library=out / g.HANDOUT_LIB_FILE,
        system_library=out / "chiplet_system.kicad_sym", mode="classic")
    assert "sheet_digest" not in form["front_end"]


def test_a_comment_2_that_is_no_stamp_is_a_note(src, capsys):
    out = _draw(src)
    sheet = out / "system.kicad_sch"
    text = sheet.read_text(encoding="utf-8")
    sheet.write_text(text.replace(f'(comment 2 "{STAMP}")', '(comment 2 "my notes")'),
                     encoding="utf-8")
    assert _comment_2(sheet) == ["my notes"]
    assert "sheet_digest" not in _read(out)["front_end"]
    code = reader.main([str(sheet), str(out / "form.json"), "--classic", "--native",
                        "--library", str(out / g.HANDOUT_LIB_FILE),
                        "--system-library", str(out / "chiplet_system.kicad_sym")])
    assert code == reader.EXIT_WRITTEN
    err = capsys.readouterr().err
    assert "Title-block comment 2 of system.kicad_sch is 'my notes', which is not a stamp." \
        in err


# ------------------------------------------------------------------ J5

@pytest.mark.parametrize("stamp", [
    "sheet-digest/1:" + "0123456789ABCDEF" * 4,     # upper-case hex
    "sheet-digest/1:" + "0" * 63,                   # 63 digits
    "sheet-digest/0:" + "0" * 64,                   # version 0
    "sha256:" + "0" * 64,                           # another form
    None,                                           # not text
])
def test_a_bad_stamp_is_a_malformed_view_and_nothing_written(src, stamp):
    [(code, message)] = _malformed(src, {**VIEW, "stamp": stamp})
    assert code == "malformed_view"
    assert message == (f"cannot read the view {src / 'view.json'}: its stamp {stamp!r} is not "
                       "a stamp. A stamp reads sheet-digest/<version>:<64 lower-case hex "
                       "digits>. packaging-flow writes this file; if nobody edited it, "
                       "packaging-flow and gds2kicad are from different releases.")


@pytest.mark.parametrize("cls", [["power"], {"power": 1}, 0])
def test_a_rail_class_that_is_no_text_is_a_malformed_view(src, cls):
    view = copy.deepcopy(VIEW)
    view["body"]["rails"][0]["class"] = cls
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view" and "class power or ground" in message


def test_a_view_without_a_stamp_is_refused(src):
    view = {k: v for k, v in VIEW.items() if k != "stamp"}
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view" and "it has the keys" in message


def test_the_command_line_writes_the_handout(src):
    view = _write(src, VIEW)
    code = g.main(["--handout", "system", "--view", str(view)])
    assert code == g.EXIT_WRITTEN
    assert _comment_2(src / "system" / "system.kicad_sch") == [STAMP]


def test_the_name_is_given_for_a_handout_written_elsewhere(src):
    """packaging-flow names the handout after the file when the folder it
    writes into is not named so; the bytes are those of a folder named so."""
    view = _write(src, VIEW)
    assert g.main(["--handout", "system", "--view", str(view)]) == g.EXIT_WRITTEN
    named = {p.name: p.read_bytes() for p in (src / "system").iterdir()}
    assert g.main(["--handout", "tmp_out", "--view", str(view),
                   "--name", "system"]) == g.EXIT_WRITTEN
    assert {p.name: p.read_bytes() for p in (src / "tmp_out").iterdir()} == named


def test_there_is_no_stamp_option(src, capsys):
    with pytest.raises(SystemExit):
        g.main(["--handout", "system", "--view", str(_write(src, VIEW)), "--stamp", STAMP])
    assert "unrecognized arguments: --stamp" in capsys.readouterr().err


# ------------------------------------------------------------ malformed

def _malformed(src, view):
    with pytest.raises(g.SchematicRefused) as exc:
        _draw(src, view)
    assert not (src / "system").exists()
    return [(r["code"], r["message"]) for r in exc.value.refusals]


def test_a_flat_view_is_refused(src):
    flat = {"view": "classic/1", **VIEW["body"], "bare": VIEW["bare"], "stamp": STAMP}
    [(code, message)] = _malformed(src, flat)
    assert code == "malformed_view"
    assert message.startswith(f"cannot read the view {src / 'view.json'}: it has the keys")


def _as_1_4(view):
    """The same body at form 1.4: each symbol gains its ``instance_id``."""
    four = copy.deepcopy(view)
    four["body_form"] = "1.4"
    for symbol in four["body"]["symbols"]:
        symbol["instance_id"] = symbol["ref"]
    return four


def test_body_form_1_3_and_1_4_draw_byte_equal(src):
    out = _draw(src)
    three = {p.name: p.read_bytes() for p in out.iterdir()}
    for p in out.iterdir():
        p.unlink()
    _draw(src, _as_1_4(VIEW))
    assert {p.name: p.read_bytes() for p in out.iterdir()} == three


def test_red_a_reader_of_1_3_only_refuses_the_1_4_view(src, monkeypatch):
    monkeypatch.setattr(vh, "BODY_FORMS", ("1.3",))
    [(code, message)] = _malformed(src, _as_1_4(VIEW))
    assert code == "malformed_view" and "follows form '1.4'" in message


def test_an_instance_id_unlike_the_ref_is_refused(src):
    view = _as_1_4(VIEW)
    view["body"]["symbols"][0]["instance_id"] = "U9"
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view"
    assert "symbol U1 has instance_id 'U9'; in a view the instance id equals the ref." \
        in message


def test_another_body_form_is_refused(src):
    [(code, message)] = _malformed(src, {**VIEW, "body_form": "1.5"})
    assert code == "malformed_view" and "follows form '1.5'" in message


def test_a_pin_in_no_block_is_refused(src):
    view = copy.deepcopy(VIEW)
    view["bare"] = [["U1", "SPARE"]]
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view"
    assert message.endswith("pin IN of U2 is on no net, not open and not bare. "
                            + vh.WHAT_TO_DO)


def test_a_pin_in_two_blocks_is_refused(src):
    view = copy.deepcopy(VIEW)
    view["body"]["open"].append(["U1", "SPARE"])
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view" and "pin SPARE of U1 is on open and on bare" in message


@pytest.mark.parametrize("key,value", [("value", "ECHO"), ("footprint", "chiplet:X")])
def test_a_stated_value_or_footprint_unlike_the_drawing_is_refused(src, key, value):
    view = copy.deepcopy(VIEW)
    view["body"]["symbols"][0][key] = value
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view"
    assert f"states {key} {value!r}, and the die folder gives" in message
    assert f"the {key} comes from the die folder, not from the view." in message


@pytest.mark.parametrize("key,value,drawn", [("value", "PAD", "EXT_PAD"),
                                             ("footprint", "chiplet:X", "")])
def test_an_external_entry_states_no_value_or_footprint_of_its_own(src, key, value, drawn):
    view = copy.deepcopy(VIEW)
    view["body"]["symbols"][2][key] = value
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view"
    assert (f"symbol J1 states {key} {value!r}, and an external entry's {key} is always "
            f"{drawn!r}; the view does not set it. packaging-flow writes this file") in message
    assert "die folder" not in message


def test_a_stated_value_like_the_drawing_is_taken(src):
    view = copy.deepcopy(VIEW)
    view["body"]["symbols"][0]["value"] = "TX"
    view["body"]["symbols"][2].update(value="EXT_PAD", footprint="")
    assert _drawn(_read(_draw(src, view))) == _expected(VIEW)


def test_a_view_unlike_its_die_folder_is_refused(src):
    view = copy.deepcopy(VIEW)
    view["body"]["symbols"][0]["pins"].append("EXTRA")
    view["bare"].append(["U1", "EXTRA"])
    [(code, message)] = _malformed(src, view)
    assert code == "malformed_view" and "its folder dies/TX holds TX with" in message
    assert message.endswith("The die folder may have changed since packaging-flow wrote this "
                            "view; have packaging-flow write the view again.")
    assert "different releases" not in message


def test_a_die_outside_the_source_folder_is_refused(src):
    view = copy.deepcopy(VIEW)
    view["body"]["symbols"][0]["fields"]["Die"] = "../dies/TX"
    [(code, message)] = _malformed(src, view)
    assert (code, message) == ("die_folder", "die folder '../dies/TX' cannot be a Die "
                               "field: its path leaves the source file's folder. Keep the "
                               "die folder under that folder.")


def test_a_document_that_is_no_view_names_its_view_key(src):
    [(code, message)] = _malformed(src, {**VIEW, "view": "classic/2"})
    assert code == "malformed_view"
    assert ": its view key is 'classic/2', not 'classic/1'. packaging-flow writes" in message


def test_view_without_handout_is_a_usage_error(src, capsys):
    with pytest.raises(SystemExit):
        g.main(["--view", str(_write(src, VIEW))])
    assert "--view needs --handout: a view is only drawn as a handout" \
        in capsys.readouterr().err


def test_a_document_that_is_no_json_object_says_so(src):
    [(code, message)] = _malformed(src, [VIEW])
    assert (code, message) == ("malformed_view", f"cannot read the view {src / 'view.json'}: "
                               f"it is not a JSON object. {vh.WHAT_TO_DO}")


def test_the_view_handout_uses_no_private_name_of_die_handout():
    """What both handouts share is die_handout's public surface, not its insides."""
    tree = ast.parse(Path(vh.__file__).read_text(encoding="utf-8"))
    aliases = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
               for a in n.names if a.name == "die_handout"}
    used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id in aliases}
    used |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
             and n.module == "die_handout" for a in n.names}
    assert aliases and not sorted(u for u in used if u.startswith("_"))
