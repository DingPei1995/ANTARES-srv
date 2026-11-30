# -*- coding: utf-8 -*-
"""
Low-level reader for the COOX binary project files
(.view, .cbvi, .cview, .cbus, .lay, .eng).

The format is COOX's own serialization. It is NOT documented; everything here
was worked out by looking at the bytes. The reader is therefore a *scanner*:
it looks for the records it understands and skips the rest.

What is understood
    S <u16 len> <bytes>            string
    R <u16> R <u16> 01 <i32 n> ... multilingual string ({lang: text})
    [ <i32>   W <u8>   V <argb>    int, boolean, colour
    P                              null
    ` <java serialization>         a serialized Java object (font, icon...)
    node record:  <i32 id> 00000000 S name <u16 gx> <u16 gy> 0000 <type> <kind>
                  followed, for graphical nodes, by 4 doubles: x, y, w, h
    property table ("GSISE"): ids, names, types and links of the parameters
    NODELINK: parameter -> bean property / child parameter / action argument
    PATHID pairs: connections between nodes (event wiring)

Each parse_* function returns plain dicts and lists (JSON-friendly).
"""
import re
import struct

IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp")
_IDENT = re.compile(r"^[A-Za-z_#$][\w#$]*$")
_NODE_ANCHOR = re.compile(rb"(?=\x00\x00\x00\x00S\x00)", re.S)
_CLASS = re.compile(rb"\x01S\x00(.)([a-z_][\w]*(?:\.[\w$]+)+)S\x00", re.S)
_FILE = re.compile(rb"S\x00(.)([\w .\-]+\.(?:cbvi|cview|cbus))", re.S)
_INSTANCE = re.compile(rb"S\x00.(ser_mot_\w+)(?:Q\x00\x06PATHID|R..)S\x00.(\d+)", re.S)
_EDGE = re.compile(rb"(?:Q\x00\x06PATHID|R..)S\x00[\x01-\x06](\d+)R..S\x00[\x01-\x06](\d+)", re.S)
_FONT = re.compile(rb"S\x00[\x03-\x30]([A-Za-z][A-Za-z0-9 \-]*)V(....)\x00\x00\x00([\x04-\x60])([\x00\x01])..([\x00-\x03])([\x00-\x03])", re.S)
_JAVA_STR = re.compile(rb"t\x00([\x01-\x7f])", re.S)


def _i32(b, p):
    return struct.unpack(">i", b[p:p + 4])[0]


def _text(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def read_str(b, p):
    """String at p ('S' tag). Returns (text, end) or None."""
    if p + 3 > len(b) or b[p] != 0x53:
        return None
    n = struct.unpack(">H", b[p + 1:p + 3])[0]
    if p + 3 + n > len(b):
        return None
    return _text(b[p + 3:p + 3 + n]), p + 3 + n


def read_ml(b, p):
    """Multilingual string whose inner map starts at p: R <u16> 01 <i32 n> (S lang S text)*.
    Returns (dict, end) or None."""
    if p + 8 > len(b) or b[p] != 0x52 or b[p + 3] != 0x01:
        return None
    n = _i32(b, p + 4)
    if not 0 <= n <= 6:
        return None
    q, out = p + 8, {}
    for _ in range(n):
        lang = read_str(b, q)
        if lang is None or len(lang[0]) != 2:
            return None
        val = read_str(b, lang[1])
        if val is None:
            return None
        out[lang[0]] = val[0]
        q = val[1]
    return out, q


def read_value(b, p):
    """A tagged value at p. Returns (value, end) or None when the tag is unknown."""
    if p >= len(b):
        return None
    t = b[p]
    if t == 0x50:                                   # P  null
        return None, p + 1
    if t == 0x53:                                   # S  string
        return read_str(b, p)
    if t == 0x5B:                                   # [  int
        return _i32(b, p + 1), p + 5
    if t == 0x57:                                   # W  boolean
        return bool(b[p + 1]), p + 2
    if t == 0x56:                                   # V  colour ARGB
        return "#%02x%02x%02x" % (b[p + 2], b[p + 3], b[p + 4]), p + 5
    if t == 0x51:                                   # Q  class definition, then a multilingual string
        t, p = 0x52, p + struct.unpack(">H", b[p + 1:p + 3])[0]
    if t == 0x52:                                   # R  multilingual string
        ml = read_ml(b, p + 3)
        if ml is None:
            return None
        return ml[0].get("en", ""), ml[1]
    return None


def _skip_class_tag(b, p):
    """Skip 'Q <u16 len> name' (class definition) or 'R <u16>' (class reference)."""
    if b[p] == 0x51:
        return p + 3 + struct.unpack(">H", b[p + 1:p + 3])[0]
    if b[p] == 0x52:
        return p + 3
    return None


def read_link(b, p):
    """NODELINK at p. Returns ({kind, name, type}, end) or None."""
    q = _skip_class_tag(b, p)
    if q is None or b[q:q + 2] != b"\x02\x01":
        return None
    kind = read_str(b, q + 2)
    if kind is None:
        return None
    name = read_value(b, kind[1])
    if name is None:
        return None
    typ = read_value(b, name[1])
    if typ is None:
        return None
    return {"kind": kind[0], "name": name[0], "type": typ[0]}, typ[1]


def read_map(b, p, value_reader):
    """'R <u16> 01 <i32 n>' then n times ('[' key, value). Returns (dict, end) or None."""
    if p + 8 > len(b) or b[p] != 0x52 or b[p + 3] != 0x01:
        return None
    n = _i32(b, p + 4)
    if not 0 <= n <= 400:
        return None
    q, out = p + 8, {}
    for _ in range(n):
        if q >= len(b) or b[q] != 0x5B:
            return None
        key = _i32(b, q + 1)
        val = value_reader(b, q + 5)
        if val is None:
            return None
        out[key] = val[0]
        q = val[1]
    return out, q


# --------------------------------------------------------------------------
# property table
# --------------------------------------------------------------------------
def parse_property_table(b):
    """The "GSISE" table: the parameters of a model/visual/view.
    Returns {"props": [{id, name, type, links: [{node, kind, name}]}]} or None."""
    for m in re.finditer(rb"S\x00\x05GSISE\x00\x00", b):
        p = m.end() + 2                                # i32 after the string
        if b[p] != 0x52 or b[p + 3] != 0x01:
            continue
        try:
            n = _i32(b, p + 4)
            q, ids = p + 8, []
            for _ in range(n):
                ids.append(_i32(b, q + 1))
                q += 5
            k = _i32(b, q)
            deps = [_i32(b, q + 4 + 4 * i) for i in range(k)]
            q += 4 + 4 * k
            names, types = [], []
            for target in (names, types):
                cnt = _i32(b, q)
                q += 4
                for _ in range(cnt):
                    s = read_str(b, q)
                    target.append(s[0])
                    q = s[1]
            cnt = _i32(b, q)
            q += 4
            links = []
            for _ in range(cnt):
                slots = _i32(b, q)
                q += 4
                row = []
                for j in range(slots):
                    if b[q] == 0x50:
                        q += 1
                        continue
                    link = read_link(b, q)
                    if link is None:
                        raise ValueError("bad link")
                    q = link[1]
                    row.append(dict(link[0], node=deps[j] if j < len(deps) else None))
                links.append(row)
        except (ValueError, TypeError, IndexError, struct.error):
            continue
        props = []
        for i, pid in enumerate(ids):
            props.append({"id": pid,
                          "name": names[i] if i < len(names) else "",
                          "type": types[i] if i < len(types) else "",
                          "links": links[i] if i < len(links) else []})
        return {"props": props}
    return None


# --------------------------------------------------------------------------
# nodes
# --------------------------------------------------------------------------
def _scan_nodes(b):
    """All node records: id, name, type byte, kind byte, geometry, body offset."""
    nodes = []
    for m in _NODE_ANCHOR.finditer(b):
        a = m.start()
        s = read_str(b, a + 4)
        if s is None or not s[0] or a < 4:
            continue
        name, t = s
        if t + 8 > len(b) or b[t + 4:t + 6] != b"\x00\x00":
            continue
        if not all(32 <= ord(c) < 127 for c in name):
            continue
        nid = _i32(b, a - 4)
        if not (0 < nid < 10 ** 6 or (nid == 0 and b[a - 5] == 0x50)):
            continue                                   # e.g. a font name after zero padding
        node = {"id": nid, "name": name, "ntype": b[t + 6], "kind": b[t + 7],
                "start": a - 4, "body": t + 8, "geom": None}
        if node["ntype"] == 1 and node["kind"] == 2 and t + 40 <= len(b):
            g = struct.unpack(">4d", b[t + 8:t + 40])
            if (all(v == v and -1e5 < v < 1e5 and (v == 0 or abs(v) > 1e-3) for v in g)
                    and g[2] > 0 and g[3] > 0):
                node["geom"] = [round(v, 1) for v in g]
                node["body"] = t + 40
        nodes.append(node)
    for i, node in enumerate(nodes):
        node["end"] = nodes[i + 1]["start"] if i + 1 < len(nodes) else len(b)
    return nodes


def _parse_ogp(b, node):
    """Graphic primitive: rectangle, line, text, image, frame."""
    lo, hi = node["body"], node["end"]
    out = {"type": "graphic", "shape": None}
    m = re.compile(rb"P.{7}P.{7}\x01\x00\x00\x00([\x00-\x40])", re.S).search(b, lo, hi)
    if m:
        out["shape"] = m.group(1)[0]
        half = b"\x3f\xe0" + b"\x00" * 6                # two doubles 0.5, 0.5
        p = b.find(half + half, m.end(), m.end() + 28)
        p = p + 16 if p >= 0 else m.end() + 24
        if p + 14 < hi and b[p + 9] == 0x56:
            out["border_style"] = b[p]
            out["line_width"] = struct.unpack(">d", b[p + 1:p + 9])[0]
            out["line_color"] = read_value(b, p + 9)[0]
            if b[p + 14] == 0 and b[p + 15] == 0x56:
                out["fill_color"] = read_value(b, p + 15)[0]
    font = None
    for fm in _FONT.finditer(b, lo, hi):
        if fm.group(1).lower() in (b"none",):
            continue
        font = fm
        break
    tail = lo
    if font:
        out["font"] = {"family": _text(font.group(1)),
                       "color": "#%02x%02x%02x" % tuple(font.group(2)[1:4]),
                       "size": font.group(3)[0],
                       "bold": bool(font.group(4)[0]),
                       "halign": font.group(5)[0], "valign": font.group(6)[0]}
        tail = font.end()
        if b[tail:tail + 1] == b"R":
            ml = read_ml(b, tail + 3)
            if ml:
                out["text"] = ml[0].get("en", "")
                tail = ml[1]
    img = re.compile(rb"S\x00(.)([^\x00-\x1f]+?\.(?:png|jpg|jpeg|gif|bmp))(?=[\x00S])",
                     re.S | re.I).search(b, lo, font.start() if font else hi)
    if img and img.group(1)[0] == len(img.group(2)):
        out["image"] = _text(img.group(2))
    action = _find_action(b, tail, hi)
    if action:
        out["action"] = action
    return out


def _parse_bean(b, node):
    """A Java bean (SOLEIL widget): class name and property values."""
    lo, hi = node["body"], node["end"]
    cm = _CLASS.search(b, lo, hi)
    out = {"type": "bean", "class": None, "props": {}}
    stop = hi
    if cm and cm.group(1)[0] == len(cm.group(2)):
        out["class"] = _text(cm.group(2))
        stop = cm.start()
    p = lo
    while p < stop:
        p = b.find(b"S\x00", p, stop)
        if p < 0:
            break
        s = read_str(b, p)
        if s is None or s[1] >= stop + 1 or not _IDENT.match(s[0]) or s[0] in ("en", "fr"):
            p += 1
            continue
        name, q = s
        if b[q] == 0x60:                               # serialized Java object
            nxt = b.find(b"S\x00", q, stop)
            blob = b[q:nxt if nxt > 0 else stop]
            strings = []
            for jm in _JAVA_STR.finditer(blob):
                n = jm.group(1)[0]
                raw = blob[jm.end():jm.end() + n]
                if len(raw) == n and all(32 <= c < 127 for c in raw) and not raw.endswith(b";"):
                    strings.append(_text(raw))
            ints = None
            xp = blob.rfind(b"xp")
            if xp > 0 and xp + 10 <= len(blob):
                ints = [_i32(blob, xp + 2), _i32(blob, xp + 6)]
            out["props"][name] = {"java": strings, "ints": ints}
            p = q + 1
            continue
        val = read_value(b, q) if b[q] in (0x51, 0x52, 0x57, 0x5B, 0x56) else None
        if val is None:
            p += 1
            continue
        out["props"][name] = val[0]
        p = val[1]
    return out


def _parse_component(b, node):
    """A placed visual model (.cview), equipment visual (.cbvi) or instance (.cbus)."""
    lo, hi = node["body"], node["end"]
    params, end = None, lo
    for m in re.compile(rb"R..\x01....\[", re.S).finditer(b, lo, hi):
        got = read_map(b, m.start(), read_value)
        if got and got[0]:
            params, end = got
            break
    fm = _FILE.search(b, end, hi)
    if not fm or fm.group(1)[0] != len(fm.group(2)):
        return None
    out = {"type": "component", "file": _text(fm.group(2)),
           "params": {str(k): v for k, v in (params or {}).items()}}
    im = _INSTANCE.search(b, fm.end(), hi)
    if im:
        out["instance"] = "%s:%s" % (_text(im.group(1)), _text(im.group(2)))
    return out


_ACTION_NAME = re.compile(r"^[A-Z]+(_[A-Z]+)+$")


def _find_action(b, lo, hi):
    """First string that is an action name (VIEW_SWITCH, OPEN_VISUAL...) and its target."""
    p = lo
    while True:
        p = b.find(b"S\x00", p, hi)
        if p < 0:
            return None
        s = read_str(b, p)
        if s and _ACTION_NAME.match(s[0]):
            out = {"type": s[0]}
            nxt = read_str(b, s[1])
            if nxt and nxt[0]:
                out["target"] = nxt[0]
            return out
        p += 1


def _parse_action(b, node):
    lo, hi = node["body"], node["end"]
    found = _find_action(b, lo, min(hi, lo + 40))
    if not found:
        return None
    out = {"type": "action", "action": found["type"]}
    if "target" in found:
        out["target"] = found["target"]
    return out


def _parse_param_node(b, node):
    """Links from the parent equipment model's properties (in a .cbvi)."""
    p = node["body"] - 1                               # the 'kind' byte position
    if b[p:p + 4] != b"P\x00\x00\x00":
        return {}
    def inner(bb, q):
        return read_map(bb, q, read_link)
    got = read_map(b, p + 4, inner)
    if not got:
        return {}
    return {str(pid): [dict(link, node=nid) for nid, link in targets.items()]
            for pid, targets in got[0].items()}


def parse_file(path):
    """Parse one COOX file. Returns a dict with nodes, properties, links, edges."""
    with open(path, "rb") as fh:
        b = fh.read()
    out = {"nodes": [], "props": [], "business_links": {}, "edges": [], "title": ""}
    table = parse_property_table(b)
    if table:
        out["props"] = table["props"]
    for node in _scan_nodes(b):
        rec = None
        if node["ntype"] == 1 and node["geom"] is not None:
            first = b[node["body"]]
            if first == 0x26:
                rec = _parse_ogp(b, node)
            elif first == 0x04:
                rec = _parse_bean(b, node)
            else:
                rec = _parse_component(b, node)
                if rec is None:                        # Passerelle beans start differently
                    rec = _parse_bean(b, node)
                    if rec["class"] is None:
                        rec = None
        elif node["ntype"] == 1 and node["kind"] == 9:
            rec = _parse_action(b, node)
        elif node["ntype"] == 0x0E and node["name"] == "Param":
            out["business_links"] = _parse_param_node(b, node)
        if rec is not None:
            rec.update(id=node["id"], name=node["name"], geom=node["geom"])
            out["nodes"].append(rec)
    out["layers"] = sorted({_text(m.group(1)) for m in re.finditer(rb"S\x00.(res_layer_\w+)", b)})
    out["edges"] = sorted({(int(m.group(1)), int(m.group(2))) for m in _EDGE.finditer(b)})
    # title: the last non-empty multilingual string of the file
    for m in reversed(list(re.finditer(rb"R..\x01\x00\x00\x00[\x01-\x06]S\x00\x02en", b))):
        ml = read_ml(b, m.start())
        if ml and ml[0].get("en"):
            out["title"] = ml[0]["en"]
            break
    return out
