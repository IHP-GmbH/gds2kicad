# SPDX-License-Identifier: GPL-3.0-or-later
"""The handout drawn from a source file's classic view.

``chiplet_to_kicad_sch.py --handout DIR --view VIEW`` writes
the classic handout of ``die_handout`` (``chiplet_dies.kicad_sym``,
``chiplet_system.kicad_sym``, their ``sym-lib-table``, a project) with a sheet
that is already drawn: the sheet a source file reads back from. Imported with
no edit, it changes nothing in the file; what is left to draw is what the file
leaves open.

The view says everything the sheet says. packaging-flow writes it from the
source file, with the function that also reads the sheet back, so this module
reads no source file and knows none of its rules. A view is
``{"view": "classic/1", "body_form": "1.4", "body": {...}, "bare": [...],
"stamp": "sheet-digest/..."}``;
``body`` is the body of a classic connectivity form of ``body_form``, 1.3 or
1.4:

- ``symbols``: a die as ``ref`` (its instance id), ``part`` ``{lib:
  chiplet_dies, name: <top cell>}``, ``fields`` ``Die``, ``Method``,
  ``Thickness_um`` (empty where the file leaves them open) and ``pins``; an
  external entry as ``ref`` ``J<n>``, ``part`` ``{lib: chiplet_system, name:
  EXT_PAD}``, ``fields`` ``Edge`` and ``pins`` ``["1"]``.
- ``nets``: every net by the name the import reads and its endpoints.
- ``rails``: the nets drawn with power symbols, by class and volts.
- ``open``: pins drawn with a no-connect flag.

``bare`` lists the die pins drawn unwired, the student's to wire, and
``stamp`` is the source file's stamp, from the same read as the body.

``ref``, ``part``, ``fields`` and ``pins`` are the view's; ``value`` and
``footprint`` are the drawing's (a die's top cell and its footprint; EXT_PAD
and none), and a view that states either otherwise is refused. A symbol's
other keys are not read. Each die folder is read where its ``Die`` names it,
from the working directory (the source file's folder), and drawn as
``die_handout`` draws it; the view's top cell and pins must be the folder's.
Every die pin is on one net, open or bare, and every external entry is on one
net.

A rail's endpoints each get the rail's power symbol, every other net a global
label on each endpoint. The dies stand in a row, the external entries in a
column below them; nothing reads the placement back.

The stamp goes into title-block comment 2 (``sheet_stamp``). A
view that cannot be drawn is refused (``malformed_view``, one record per
reason), as is a die folder (``die_handout``'s codes), a name KiCad would not
carry verbatim (``unmappable_name``); nothing is
written unless the whole handout can be. A rerun writes the same bytes, and a
handout file that differs from what would be written is never overwritten.
"""

import json
import os
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

import chiplet_to_kicad_sch as c
import die_handout as dh
import sexpr_io as sx
import sheet_stamp
from _vendor.chiplet_format_io.sheet_names import SHEET_NAME_WORDS, is_sheet_name

VIEW = "classic/1"
#: The form versions a body is read at. 1.4 adds ``instance_id``, which the
#: drawing writes as the ``ref`` (so it must equal it), so both draw alike.
BODY_FORMS = ("1.3", "1.4")
_KEYS = ("view", "body_form", "body", "bare", "stamp")
DIE_FIELDS = ("Die", "Method", "Thickness_um")
PAD_FIELDS = ("Edge",)
_CLASSES = {"power": "SUPPLY", "ground": "GND"}
_EXT = "#EXT"       # the column of external entries, placed as one carrier


class _Malformed(Exception):
    """The view cannot be drawn, for the reason given; ``ending`` tells the
    reader what to do, :data:`WHAT_TO_DO` unless the reason knows better."""

    def __init__(self, reason, ending=None):
        super().__init__(reason)
        self.ending = ending


#: The end of every malformed_view message: no person writes a view.
WHAT_TO_DO = ("packaging-flow writes this file; if nobody edited it, packaging-flow and "
              "gds2kicad are from different releases.")
#: The end of the one reason a die folder unlike its view gives.
FOLDER_CHANGED = ("The die folder may have changed since packaging-flow wrote this view; "
                  "have packaging-flow write the view again.")


def _malformed_view(path, reason, **where) -> dict:
    return c._refusal("malformed_view",
                      f"cannot read the view {path}: {reason}. "
                      f"{getattr(reason, 'ending', None) or WHAT_TO_DO}", **where)


class ViewSymbol(NamedTuple):
    ref: str
    lib: str
    name: str
    fields: Dict[str, str]
    pins: Tuple[str, ...]
    stated: Dict[str, str]          # the view's value and footprint, where it states them


class View(NamedTuple):
    dies: List[ViewSymbol]                      # by ref, natural order
    pads: List[ViewSymbol]
    nets: Dict[str, List[Tuple[str, str]]]      # name -> endpoints
    rails: Dict[str, Tuple[str, Optional[str]]]  # name -> (class, volts)
    open: frozenset
    bare: frozenset
    stamp: str


def _endpoints(value, what) -> List[Tuple[str, str]]:
    if not isinstance(value, list) or not all(
            isinstance(e, list) and len(e) == 2 and all(isinstance(x, str) for x in e)
            for e in value):
        raise _Malformed(f"{what} is not a list of [ref, pin] pairs")
    return [tuple(e) for e in value]


def _strings(value, what) -> Dict[str, str]:
    if not isinstance(value, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise _Malformed(f"{what} is not a JSON object with text values")
    return dict(value)


def _symbol(row) -> ViewSymbol:
    if not isinstance(row, dict) or not isinstance(row.get("ref"), str):
        raise _Malformed(f"a symbol has no ref: {row!r}")
    ref = row["ref"]
    part = row.get("part")
    if not isinstance(part, dict) or not all(isinstance(part.get(k), str)
                                             for k in ("lib", "name")):
        raise _Malformed(f"symbol {ref} has no part {{lib, name}}")
    fields = _strings(row.get("fields"), f"the fields of {ref}")
    pins = row.get("pins")
    if not isinstance(pins, list) or not all(isinstance(p, str) for p in pins) \
            or len(set(pins)) != len(pins):
        raise _Malformed(f"the pins of {ref} are not a list of distinct pin numbers")
    stated = _strings({k: row[k] for k in ("value", "footprint") if k in row},
                      f"the value and footprint of {ref}")
    if row.get("instance_id", ref) != ref:
        raise _Malformed(f"symbol {ref} has instance_id {row['instance_id']!r}; in a view "
                         "the instance id equals the ref")
    symbol = ViewSymbol(ref, part["lib"], part["name"], fields, tuple(pins), stated)
    if (symbol.lib, symbol.name) == (c.SYSTEM_LIB, c.EXT_PAD):
        if set(fields) != set(PAD_FIELDS) or symbol.pins != ("1",):
            raise _Malformed(f"external entry {ref} has fields {sorted(fields)} and pins "
                             f"{list(pins)}, not Edge and the one pin 1")
        _drawing(symbol, c.EXT_PAD, "", entry=True)
    elif symbol.lib == c.HANDOUT_LIB:
        if set(fields) != set(DIE_FIELDS) or not fields["Die"]:
            raise _Malformed(f"die {ref} has fields {sorted(fields)}, not "
                             f"{', '.join(DIE_FIELDS)} with a Die")
    else:
        raise _Malformed(f"symbol {ref} is a {symbol.lib}:{symbol.name}, which is neither "
                         f"a {c.HANDOUT_LIB} die nor a {c.SYSTEM_LIB}:{c.EXT_PAD}")
    return symbol


def _rails(rows) -> Dict[str, Tuple[str, Optional[str]]]:
    if not isinstance(rows, list):
        raise _Malformed("rails is not a list")
    rails = {}
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        cls, volts = (row.get("class"), row.get("volts")) if isinstance(row, dict) else (0, 0)
        if not isinstance(name, str) or not isinstance(cls, str) or cls not in _CLASSES \
                or not (volts is None or isinstance(volts, str)) \
                or (cls == "ground" and volts is not None):
            raise _Malformed(f"rail {row!r} is not {{name, class power or ground, volts "
                             "(text, or null; null on a ground)}}")
        if name in rails:
            raise _Malformed(f"rail {name} is listed twice")
        rails[name] = (cls, volts)
    return rails


def _drawing(symbol: ViewSymbol, value: str, footprint: str, entry: bool = False) -> None:
    """Refuse a value or footprint the view states otherwise than the drawing:
    a die's comes from its folder, an external entry's is fixed."""
    for key, drawn in (("value", value), ("footprint", footprint)):
        if symbol.stated.get(key, drawn) == drawn:
            continue
        stated = f"symbol {symbol.ref} states {key} {symbol.stated[key]!r}, and "
        if entry:
            raise _Malformed(stated + f"an external entry's {key} is always {drawn!r}; "
                             "the view does not set it")
        raise _Malformed(stated + f"the die folder gives {drawn!r}; the {key} comes from the "
                         "die folder, not from the view")


def _parse(doc) -> View:
    if not isinstance(doc, dict):
        raise _Malformed("it is not a JSON object")
    if doc.get("view") != VIEW:
        raise _Malformed(f"its view key is {doc.get('view')!r}, not {VIEW!r}")
    if set(doc) != set(_KEYS):
        raise _Malformed(f"it has the keys {sorted(doc)}, not {', '.join(_KEYS)}")
    if not sheet_stamp.is_stamp(doc["stamp"]):
        raise _Malformed(sheet_stamp.not_a_stamp(doc["stamp"]))
    if doc["body_form"] not in BODY_FORMS:
        raise _Malformed(f"its body follows form {doc['body_form']!r}, and this tool draws "
                         f"forms {' and '.join(BODY_FORMS)}")
    body = doc["body"]
    if not isinstance(body, dict):
        raise _Malformed("its body is not a JSON object")
    if not isinstance(body.get("symbols"), list) or not isinstance(body.get("nets"), list):
        raise _Malformed("its body lacks the symbols list or the nets list")
    symbols = [_symbol(row) for row in body["symbols"]]
    refs = [s.ref for s in symbols]
    if len(set(refs)) != len(refs):
        raise _Malformed("two symbols share a ref")
    nets: Dict[str, List[Tuple[str, str]]] = {}
    for row in body["nets"]:
        name = row.get("name") if isinstance(row, dict) else None
        if not isinstance(name, str) or name in nets:
            raise _Malformed(f"a net has no name of its own: {row!r}")
        nets[name] = _endpoints(row.get("endpoints"), f"the endpoints of net {name}")
    rails = _rails(body.get("rails", []))
    opened = _endpoints(body.get("open", []), "open")
    bare = _endpoints(doc["bare"], "bare")
    for name in rails:
        if name not in nets:
            raise _Malformed(f"rail {name} is no net of the view")
    pins = {s.ref: set(s.pins) for s in symbols}
    told: Dict[Tuple[str, str], str] = {}
    for what, eps in [*((f"net {n}", e) for n, e in nets.items()),
                      ("open", opened), ("bare", bare)]:
        for ref, pin in eps:
            if pin not in pins.get(ref, ()):
                raise _Malformed(f"{what} names pin {pin} of {ref}, which no symbol of the "
                                 "view has")
            if (ref, pin) in told:
                raise _Malformed(f"pin {pin} of {ref} is on {told[(ref, pin)]} and on {what}")
            told[(ref, pin)] = what
    for s in symbols:
        for pin in s.pins:
            what = told.get((s.ref, pin))
            if s.lib == c.SYSTEM_LIB and not (what or "").startswith("net "):
                raise _Malformed(f"external entry {s.ref} is on no net")
            if what is None:
                raise _Malformed(f"pin {pin} of {s.ref} is on no net, not open and not bare")
    order = sorted(symbols, key=lambda s: c._natural(s.ref))
    return View([s for s in order if s.lib == c.HANDOUT_LIB],
                [s for s in order if s.lib == c.SYSTEM_LIB],
                nets, rails, frozenset(opened), frozenset(bare), doc["stamp"])


def load_view(path) -> View:
    """The view at ``path``, or :class:`_Malformed`."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise _Malformed(str(exc))
    return _parse(doc)


def _names(view: View) -> List[dict]:
    """A ref or a net name KiCad would not carry verbatim."""
    out = []
    for s in view.dies + view.pads:
        if not c._is_ident(s.ref):
            out.append(c._refusal("unmappable_name", f"symbol ref {s.ref!r} is not a "
                                  f"{c.IDENT_RULE}", field="ref", value=s.ref))
    for name in view.nets:
        if not is_sheet_name(name):
            out.append(c._refusal("unmappable_name", f"net name {name!r} is not a "
                                  f"{SHEET_NAME_WORDS}; KiCad would not carry it verbatim as "
                                  "a label", field="net", value=name))
    return out


def _dies(view: View, path) -> Tuple[Dict[str, dh.Drawn], List[dict]]:
    """Each die drawn from its folder, by ref, and the refusals."""
    drawn: Dict[str, dh.Drawn] = {}
    refusals: List[dict] = []
    folder_of: Dict[str, str] = {}
    for s in view.dies:
        die = s.fields["Die"]
        if ".." in Path(die).parts:
            refusals.append(c._refusal(
                "die_folder", f"die folder {die!r} cannot be a Die field: its path leaves "
                "the source file's folder. Keep the die folder under that folder.",
                folder=die, component=s.ref))
            continue
        try:
            why = dh._path_rule(die)
            if why:
                raise dh._Refused("die_folder", f"its path {die!r} cannot be a Die field: {why}")
            d = dh.draw(Path(die), die)
        except dh._Refused as exc:
            refusals.append(c._refusal(exc.code, f"die folder {die}: {exc}", folder=die,
                                       component=s.ref, **exc.where))
            continue
        pins = {t.name for t in d.model.terminals}
        try:
            if d.cell != s.name or pins != set(s.pins):
                raise _Malformed(f"die {s.ref} is {s.name} with pins {sorted(s.pins)}, and "
                                 f"its folder {die} holds {d.cell} with {sorted(pins)}",
                                 ending=FOLDER_CHANGED)
            _drawing(s, d.cell, d.footprint)
        except _Malformed as exc:
            refusals.append(_malformed_view(path, exc, component=s.ref))
            continue
        if folder_of.setdefault(d.cell, die) != die:
            refusals.append(c._refusal(
                "top_cell_drawn_twice",
                f"die folders {folder_of[d.cell]} and {die} share top cell {d.cell}; one "
                "library symbol names one folder, so hand out one of them",
                folder=die, other_folder=folder_of[d.cell], value=d.cell))
            continue
        drawn[s.ref] = d
    return drawn, refusals


class _Sheet:
    """The drawn sheet, item by item; ``uid`` keys every uuid by ``name``."""

    def __init__(self, view: View, drawn: Dict[str, dh.Drawn], name: str):
        self.view, self.drawn, self.name = view, drawn, name
        self.sheet = c.uid("handout", name)
        self.net_of = {ep: n for n, eps in view.nets.items() for ep in eps}
        self.items: List[list] = []
        self.power = 0

    def _symbol(self, lib_id, at, key, props, pins, ref) -> list:
        x, y = at
        return ["symbol", ["lib_id", c._q(lib_id)],
                ["at", sx.num(x), sx.num(y), "0"], ["unit", "1"],
                ["exclude_from_sim", "no"], ["in_bom", "yes"],
                ["on_board", "yes"], ["dnp", "no"],
                ["uuid", c._q(c.uid("symbol", *key))],
                *props,
                *(["pin", c._q(p), ["uuid", c._q(c.uid("pin", *key, p))]] for p in pins),
                ["instances", ["project", c._q(self.name),
                               ["path", c._q(f"/{self.sheet}"),
                                ["reference", c._q(ref)], ["unit", "1"]]]]]

    def _rail(self, end, side, net, *key) -> None:
        """A wire out from ``end`` to the rail's power symbol."""
        cls, volts = self.view.rails[net]
        name = _CLASSES[cls]
        sign = -1 if side == "left" else 1
        x, y = end[0] + sign * c.WIRE, end[1]
        self.power += 1
        ref = f"#PWR{self.power:02d}"
        up = 1 if name == "SUPPLY" else -1          # the graphic's side, library frame
        value_y = y - up * (c.GRID + 1.27)
        props = [c._prop("Reference", ref, (x, y + up * c.GRID), hide=True),
                 c._prop("Value", net, (x, value_y)),
                 c._prop("Footprint", "", (x, y), hide=True),
                 c._prop("Datasheet", "", (x, y), hide=True)]
        if name == "SUPPLY":
            props.append(c._prop("Volts", volts or "", (x, value_y - c.GRID), show_name=True))
        self.items.append(c._wire(end, (x, y), *key))
        self.items.append(self._symbol(f"{c.SYSTEM_LIB}:{name}", (x, y), ("power", *key),
                                       props, ["1"], ref))

    def _hookup(self, end, side, ref, pin) -> None:
        net = self.net_of.get((ref, pin))
        if net in self.view.rails:
            self._rail(end, side, net, ref, pin)
        elif net is not None or (ref, pin) in self.view.open:
            self.items += c._hookup(*end, side, net, ref, pin)

    def node(self) -> list:
        view, drawn = self.view, self.drawn
        models = {s.ref: c.Die(s.ref, s.name, drawn[s.ref].model.terminals)
                  for s in view.dies}
        shapes = {ref: dh.shape_of(m, self.net_of) for ref, m in models.items()}
        row = [models[s.ref] for s in view.dies]
        below = []
        if view.pads:
            ext = c.Die(_EXT, _EXT, [c.Terminal(p.ref, p.ref, "passive", "left")
                                     for p in view.pads], kind="carrier")
            shapes[_EXT] = c._pad_column(ext, ext.terminals,
                                         {(_EXT, p.ref): self.net_of[(p.ref, "1")]
                                          for p in view.pads})
            below = [ext]
        origins, page_w, page_h = c._place(row + below, shapes, rows=[row, below])

        for s in view.dies:
            d, (ox, oy) = drawn[s.ref], origins[s.ref]
            ref_at, value_at = c.field_places((ox, oy))
            below_y = oy + d.shape.half_h + c.GRID
            props = [c._prop("Reference", s.ref, ref_at),
                     c._prop("Value", d.cell, value_at),
                     c._prop("Footprint", d.footprint, (ox, oy), hide=True),
                     c._prop("Datasheet", "", (ox, oy), hide=True),
                     c._prop("Description", "chiplet die", (ox, oy), hide=True),
                     c._prop("Die", s.fields["Die"], (ox, below_y), hide=True),
                     c._prop("Method", s.fields["Method"], (ox, below_y), show_name=True),
                     c._prop("Thickness_um", s.fields["Thickness_um"],
                             (ox, below_y + c.GRID), show_name=True)]
            self.items.append(self._symbol(f"{c.HANDOUT_LIB}:{d.cell}", (ox, oy), (s.ref,),
                                           props, [t.name for t in d.model.terminals],
                                           s.ref))
            for t in d.model.terminals:
                px, py, _angle = d.shape.pins[t.name]
                side = "left" if px < 0 else "right"
                self._hookup((ox + px, oy - py), side, s.ref, t.name)

        for p in view.pads:
            ox, oy = origins[_EXT]
            px, py, _angle = shapes[_EXT].pins[p.ref]
            at, end = (ox + px + c.PAD_OFFSET, oy - py), (ox + px, oy - py)
            x, y = at
            ref_at, value_at = c.field_places(at, c.PAD_HALF)
            props = [c._prop("Reference", p.ref, ref_at),
                     c._prop("Value", c.EXT_PAD, value_at, hide=True),
                     c._prop("Footprint", "", at, hide=True),
                     c._prop("Datasheet", "", at, hide=True),
                     c._prop("Edge", p.fields["Edge"], (x, y + c.PAD_HALF + 3.81),
                             show_name=True)]
            self.items.append(self._symbol(f"{c.SYSTEM_LIB}:{c.EXT_PAD}", at, (p.ref,),
                                           props, ["1"], p.ref))
            self._hookup(end, "left", p.ref, "1")

        cells = sorted({d.cell: d for d in drawn.values()}.items())
        used = {_CLASSES[cls] for cls, _v in view.rails.values()}
        lib_symbols = ["lib_symbols",
                       *(d.symbol(lib=c.HANDOUT_LIB) for _cell, d in cells),
                       *(dh._power_symbol(n, lib=c.SYSTEM_LIB) for n in dh._POWER if n in used),
                       *([c.ext_pad_symbol("", name=f"{c.SYSTEM_LIB}:{c.EXT_PAD}")]
                         if view.pads else [])]
        title = ["title_block", ["title", c._q(self.name)],
                 ["comment", sheet_stamp.COMMENT, c._q(view.stamp)]]
        return ["kicad_sch",
                ["version", c.SCH_VERSION],
                ["generator", c._q(c.GENERATOR)],
                ["generator_version", c._q(c.GENERATOR_VERSION)],
                ["uuid", c._q(self.sheet)],
                c._paper(page_w, page_h),
                title,
                lib_symbols,
                *self.items,
                ["sheet_instances", ["path", c._q("/"), ["page", c._q("1")]]],
                ["embedded_fonts", "no"]]


def view_handout(view_path, out_dir, name: Optional[str] = None) -> dict:
    """Write the handout of the view at ``view_path`` into ``out_dir``; see
    the module. ``name`` is the project and the sheet, the output directory's
    own name unless given. Returns file name -> sha256, or raises
    ``SchematicRefused`` listing every refusal, with nothing written."""
    out_dir = Path(out_dir)
    refusals: List[dict] = []
    if name is None:
        try:
            name = out_dir.resolve().name
        except (OSError, ValueError) as exc:
            raise c.SchematicRefused(refusals + [c._refusal(
                "handout_dir", f"cannot read the directory {out_dir}: {exc}")])
    if not c._is_ident(name):
        refusals.append(c._refusal("unmappable_name", f"project name {name!r} is not a "
                                   f"{c.IDENT_RULE}", field="project", value=name))
    try:
        view = load_view(view_path)
    except _Malformed as exc:
        view = None
        refusals.append(_malformed_view(view_path, exc))
    files: Dict[str, str] = {}
    if view is not None:
        refusals += _names(view)
        drawn, errors = _dies(view, view_path)
        refusals += errors
        if not refusals:
            sheet = _Sheet(view, drawn, name)
            text = sx.dumps(sheet.node()) + "\n"
            system = [*(dh._power_symbol(n) for n in dh._POWER), c.ext_pad_symbol("")]
            files = {dh.SYSTEM_LIB_FILE: c.symbol_library(system),
                     c.HANDOUT_LIB_FILE: c.symbol_library(
                         [d.symbol() for _cell, d in sorted(
                             {d.cell: d for d in drawn.values()}.items())]),
                     c.LIB_TABLE: c._table_text(*dh._LIBS),
                     **c.project_files(name, sheet.sheet, text)}
    return c.write_handout(out_dir, files, refusals, dh._LIBS)


def command(ap, args) -> int:
    """``--view`` is a handout, never a .chiplet drawing."""
    if args.dies:
        ap.error("--view and --dies are two handouts; give one")
    if args.ext_pad_um is not None:
        ap.error("--ext-pad-um goes with --dies")
    if args.chiplet or args.pins:
        ap.error("--view draws the handout from the view alone: it takes no --chiplet "
                 "and no --pins")
    if args.out or args.svg or args.report or args.setup or args.setup_spec \
            or args.setup_only or args.check:
        ap.error("--handout writes no sheet and no report")
    if args.handout is None:
        ap.error("--view needs --handout: a view is only drawn as a handout")
    try:
        files = view_handout(args.view, args.handout, name=args.name)
    except c.SchematicRefused as exc:
        return dh._print_refusals(exc.refusals)
    for fname in files:
        print(os.path.join(args.handout, fname))
    return c.EXIT_WRITTEN
