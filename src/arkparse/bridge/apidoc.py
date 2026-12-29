"""A readable page out of an AsyncAPI 3 file, for the mods that take commands over RCON (`asyncapi.yaml` here is the bridge's).

    python -m arkparse.bridge.apidoc asyncapi.yaml [asyncapi.html | asyncapi.md]

One HTML file that needs nothing from anywhere else, and the same as Markdown, which GitHub shows by itself. Without a target it writes both.
It needs PyYAML to read the file, and `check` needs jsonschema; arkparse itself needs neither.

What the page expects of the file, besides AsyncAPI 3:

- An operation with ``action: receive`` is a command (its id is the command's word), one with ``action: send`` an event. ``tags`` make the groups.
- ``payload`` of a message: the arguments, or the JSON of an answer. A schema of ``components/schemas`` with a ``title`` gets its own place on the page, and is linked to.
- ``x-lines`` on a message: the real line of each of its ``examples``, in that order.
- ``x-since`` on a message or a property: the version it came with. ``x-errors`` on an operation: its error codes; ``x-error-codes`` at the top: what each means.
- ``x-rows`` on a schema: how rows are packed into one text: ``[{kind, means, cells: [{name, means, pattern}], example}]``.
- ``x-common: true`` on a message: an answer of every command. It is shown once, with its channel, and not again at each command.
"""
from __future__ import annotations

import copy
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Set, Tuple, Union

Json = Dict[str, Any]


# -- reading ------------------------------------------------------------------------------

def load(path: Union[str, Path]) -> Json:
    try:
        import yaml
    except ImportError as e:
        raise ImportError("reading an AsyncAPI file needs PyYAML: pip install pyyaml") from e
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def find(spec: Json, ref: str) -> Any:
    """What a ``#/a/b`` reference points at. KeyError when there is nothing."""
    at: Any = spec
    if not ref.startswith("#/"):
        raise KeyError(ref)
    for step in ref[2:].split("/"):
        step = step.replace("~1", "/").replace("~0", "~")
        try:
            at = at[int(step)] if isinstance(at, list) else at[step]
        except (KeyError, IndexError, ValueError, TypeError):
            raise KeyError(ref) from None
    return at


def _at(spec: Json, node: Any) -> Any:
    while isinstance(node, dict) and "$ref" in node:
        node = find(spec, node["$ref"])
    return node


def whole(spec: Json, schema: Any, strict: bool = False, _open: Tuple[str, ...] = ()) -> Any:
    """A schema with its references filled in and its ``allOf`` put together into one object.
    `strict`: names a schema doesn't tell of are refused, so that a forgotten one shows."""
    if isinstance(schema, list):
        return [whole(spec, s, strict, _open) for s in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        ref = schema["$ref"]
        if ref in _open:                                  # a schema that holds itself: anything goes from there
            return {}
        return whole(spec, find(spec, ref), strict, _open + (ref,))
    if "allOf" in schema:
        one = {k: copy.deepcopy(v) for k, v in schema.items() if k != "allOf"}
        for part in schema["allOf"]:
            part = whole(spec, part, False, _open)
            for k, v in part.items():
                if k == "properties":
                    one[k] = {**v, **one.get(k, {})}
                elif k == "required":
                    one[k] = [*v, *(r for r in one.get(k, []) if r not in v)]
                else:
                    one.setdefault(k, v)
        return whole(spec, one, strict, _open)
    forms = [k for k in ("oneOf", "anyOf") if strict and "properties" in schema and any("properties" in (_at(spec, p) or {}) for p in schema.get(k, []))]
    for k in forms:                                       # names beside a choice belong to each form of it
        forms_of = [whole(spec, p, False, _open) for p in schema[k]]
        schema = {**schema, k: [{**p, "properties": {**schema["properties"], **p["properties"]}} if "properties" in p else p for p in forms_of]}
    if forms:
        schema = {k: v for k, v in schema.items() if k not in ("properties", "additionalProperties")}
    out = {}
    for k, v in schema.items():
        if k in ("properties", "patternProperties"):
            out[k] = {n: whole(spec, s, strict, _open) for n, s in v.items()}
        elif k in ("items", "additionalProperties", "not", "anyOf", "oneOf"):
            out[k] = whole(spec, v, strict, _open)
        else:
            out[k] = v
    if strict and "properties" in out and "additionalProperties" not in out and "patternProperties" not in out:
        out["additionalProperties"] = False
    return out


def operations(spec: Json, action: str) -> Dict[str, Json]:
    """The commands ("receive") or the events ("send") of the file, by id."""
    return {k: o for k, o in spec.get("operations", {}).items() if o.get("action") == action}


def messages(spec: Json, operation: Json, reply: bool = False) -> List[Json]:
    """The messages of an operation, or of its reply; all of the channel's when it names none."""
    part = _at(spec, operation.get("reply", {})) if reply else operation
    if not part:
        return []
    found = part.get("messages")
    if found is None:
        found = list(_at(spec, part.get("channel", {})).get("messages", {}).values())
    return [_at(spec, m) for m in found]


def names(spec: Json, schema: Any) -> Set[str]:
    """Every name on the first level of an object, whatever form of it has it."""
    s = whole(spec, schema)
    found = set(s.get("properties", {}))
    for key in ("oneOf", "anyOf"):
        for part in s.get(key, []):
            found |= names(spec, part)
    return found


def _refs(node: Any, path: str = "") -> Iterator[Tuple[str, str]]:
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield path, node["$ref"]
        for k, v in node.items():
            if k not in ("example", "examples", "default", "const", "enum"):
                yield from _refs(v, f"{path}/{k}")
    elif isinstance(node, list):
        for n, v in enumerate(node):
            yield from _refs(v, f"{path}/{n}")


def check(spec: Json) -> List[str]:
    """What the official schema of AsyncAPI doesn't see: references to nothing, examples that don't fit (a name the payload doesn't tell
    of counts as well), lines without an example, error codes nobody explains."""
    import jsonschema
    bad = []
    for path, ref in _refs(spec):
        try:
            find(spec, ref)
        except KeyError:
            bad.append(f"{path}: nothing at {ref}")
    if bad:
        return bad
    every = [(f"channels/{c}/{k}", _at(spec, m)) for c, ch in spec.get("channels", {}).items() for k, m in _at(spec, ch).get("messages", {}).items()]
    for where, m in every:
        shown = m.get("examples", [])
        if "x-lines" in m and len(m["x-lines"]) != len(shown):
            bad.append(f"{where}: {len(m['x-lines'])} lines for {len(shown)} examples")
        if "payload" not in m:
            continue
        judge = jsonschema.Draft7Validator(whole(spec, m["payload"], strict=True))
        for n, example in enumerate(shown):
            for e in judge.iter_errors(example.get("payload")):
                bad.append(f"{where}, example {n + 1}: {'/'.join(map(str, e.absolute_path)) or 'payload'}: {e.message[:300]}")
    known = spec.get("x-error-codes")
    if known is not None:
        for k, o in spec.get("operations", {}).items():
            bad += [f"operations/{k}: error code {c} isn't explained" for c in o.get("x-errors", []) if c not in known]
    return bad


# -- writing ------------------------------------------------------------------------------

esc = html.escape


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _inline(text: str) -> str:
    """`code`, **bold**, *slanted* and [links](#there); everything else is text."""
    codes: List[str] = []

    def keep(m: "re.Match[str]") -> str:              # code is set aside, so that nothing in it is read as a mark
        codes.append(f"<code>{esc(m[1])}</code>")
        return f"\0{len(codes) - 1}\0"
    text = esc(re.sub(r"`([^`]+)`", keep, text.replace("\0", "")))
    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+|#[\w-]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub("\0(\\d+)\0", lambda m: codes[int(m[1])], text)


def _cells(row: str) -> List[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))]


def _table(head: List[str], rows: List[List[str]], cls: str = "") -> str:
    """Cells are HTML already."""
    top = "".join(f"<th>{h}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="wide"><table class="{cls}"><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table></div>'


def markdown(text: Optional[str], level: int = 3) -> str:
    """The Markdown that descriptions use: paragraphs, headings, lists, tables and fenced code. `level`: of its highest heading."""
    out: List[str] = []
    lines = (text or "").strip("\n").split("\n")
    n = 0
    while n < len(lines):
        line = lines[n]
        if not line.strip():
            n += 1
        elif line.startswith("```"):
            end = next((k for k in range(n + 1, len(lines)) if lines[k].startswith("```")), len(lines))
            out.append(_code("\n".join(lines[n + 1:end])))
            n = end + 1
        elif re.match(r"#+ ", line):
            title = line.lstrip("#").strip()
            depth = min(6, level + len(line) - len(line.lstrip("#")) - 1)
            out.append(f'<h{depth} id="{_slug(title)}">{_inline(title)}</h{depth}>')
            n += 1
        elif line.lstrip().startswith("|") and n + 1 < len(lines) and re.fullmatch(r"[\s|:-]+", lines[n + 1]):
            end = n + 2
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            out.append(_table([_inline(c) for c in _cells(line)], [[_inline(c) for c in _cells(r)] for r in lines[n + 2:end]]))
            n = end
        elif re.match(r"([-*]|\d+\.) ", line):
            tag = "ol" if line[0].isdigit() else "ul"
            items: List[str] = []
            while n < len(lines) and lines[n].strip():
                start = re.match(r"([-*]|\d+\.) (.*)", lines[n])
                if start:
                    items.append(start[2])
                else:
                    items[-1] += " " + lines[n].strip()
                n += 1
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{tag}>")
        else:
            end = n + 1
            while end < len(lines) and lines[end].strip() and not re.match(r"#+ |```|\||[-*] |\d+\. ", lines[end]):
                end += 1
            out.append(f"<p>{_inline(' '.join(p.strip() for p in lines[n:end]))}</p>")
            n = end
    return "".join(out)


def _code(text: str) -> str:
    return f'<pre tabindex="0"><code>{esc(text)}</code></pre>'


def _since(node: Mapping[str, Any]) -> str:
    return f' <span class="since">since {esc(str(node["x-since"]))}</span>' if node.get("x-since") else ""


class _Page:
    def __init__(self, spec: Json) -> None:
        self.spec = spec
        self.shapes = {k: s for k, s in spec.get("components", {}).get("schemas", {}).items() if isinstance(s, dict) and s.get("title")}

    # schemas
    def shape_of(self, schema: Any) -> Optional[str]:
        """The name of the shared shape this schema refers to, if it is one with its own place on the page."""
        ref = schema.get("$ref", "") if isinstance(schema, dict) else ""
        name = ref.rpartition("/")[2]
        return name if ref.startswith("#/components/schemas/") and name in self.shapes else None

    def kind(self, schema: Any) -> str:
        """The type in words, as HTML."""
        shape = self.shape_of(schema)
        if shape:
            return f'<a href="#shape-{_slug(shape)}">{esc(self.shapes[shape]["title"])}</a>'
        s = _at(self.spec, schema)
        if not isinstance(s, dict):
            return "anything"
        if "allOf" in s:
            inner = [p for p in map(self.shape_of, s["allOf"]) if p]
            return f'<a href="#shape-{_slug(inner[0])}">{esc(self.shapes[inner[0]]["title"])}</a> and more' if inner else "object"
        for key in ("oneOf", "anyOf"):
            parts = [p for p in s.get(key, []) if set(p) != {"required"}]
            if parts:
                return " or ".join(dict.fromkeys(self.kind(p) for p in parts))
        if "const" in s:
            return f"<code>{esc(self.value(s['const']))}</code>"
        if "enum" in s:
            return " | ".join(f"<code>{esc(self.value(v))}</code>" for v in s["enum"])
        types = s.get("type", "object" if "properties" in s else "anything")
        words = []
        for t in types if isinstance(types, list) else [types]:
            if t == "array":
                many = s.get("items")
                fixed = f"{s['minItems']} " if s.get("minItems") and s.get("minItems") == s.get("maxItems") else ""
                words.append(f"list of {fixed}{self.kind(many)}{'s' if fixed and many.get('type') in ('number', 'integer') else ''}" if isinstance(many, dict) else "list")
            elif t == "object" and isinstance(s.get("additionalProperties"), dict) and not s.get("properties"):
                words.append(f"object: name to {self.kind(s['additionalProperties'])}")
            else:
                words.append({"integer": "whole number", "string": "text", "boolean": "true or false"}.get(t, t))
        return " or ".join(words)

    @staticmethod
    def value(v: Any) -> str:
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)

    def limits(self, s: Json) -> str:
        said = []
        low, high = s.get("minimum"), s.get("maximum")
        if low is not None and high is not None:
            said.append(f"{low} to {high}")
        elif low is not None:
            said.append(f"{low} or more")
        elif high is not None:
            said.append(f"{high} at most")
        if "exclusiveMinimum" in s:
            said.append(f"above {s['exclusiveMinimum']}")
        if "default" in s:
            said.append(f"default <code>{esc(self.value(s['default']))}</code>")
        return ", ".join(said)

    def rows(self, schema: Any, before: str = "", depth: int = 0) -> Iterator[Tuple[str, Any, Json, bool]]:
        """(path, schema as it stands, schema itself, needed) of everything in an object, nested ones too; shared shapes are left closed."""
        s = _at(self.spec, schema)
        if "allOf" in s:
            s = {"properties": {k: v for p in s["allOf"] if not self.shape_of(p) for k, v in _at(self.spec, p).get("properties", {}).items()},
                 "required": [r for p in s["allOf"] for r in _at(self.spec, p).get("required", [])]}
        for name, sub in s.get("properties", {}).items():
            inner = _at(self.spec, sub)
            yield before + name, sub, inner, name in s.get("required", [])
            if depth > 6 or self.shape_of(sub):
                continue
            if "properties" in inner or "allOf" in inner:
                yield from self.rows(inner, f"{before}{name}.", depth + 1)
            many = inner.get("items")
            if isinstance(many, dict) and not self.shape_of(many):
                many = _at(self.spec, many)
                if "properties" in many or "allOf" in many:
                    yield from self.rows(many, f"{before}{name}[].", depth + 1)

    def packed(self, schema: Json) -> str:
        """``x-rows``: rows packed into one text."""
        out = []
        for row in schema.get("x-rows", []):
            out.append(f"<h5>{esc(str(row.get('kind', 'Row')))}</h5>{markdown(row.get('means'))}")
            out.append(_table(["Cell", "Meaning", "Looks like"], [[f"<code>{esc(str(c.get('name', '')))}</code>", _inline(str(c.get("means", ""))),
                                                                  f"<code>{esc(str(c['pattern']))}</code>" if c.get("pattern") else ""] for c in row.get("cells", [])]))
            if row.get("example") is not None:
                out.append(_code(self.value(row["example"])))
        return "".join(out)

    def schema(self, schema: Any, arguments: bool = False, described: bool = False) -> str:
        """`described`: its description stands above already."""
        s = _at(self.spec, schema)
        if not isinstance(s, dict):
            return ""
        out = []
        shape = self.shape_of(schema)
        if shape:
            return f"<p>{self.kind(schema)}</p>"
        choices = [p for p in s.get("oneOf", s.get("anyOf", [])) if set(p) != {"required"}]
        if choices and all(map(self.shape_of, choices)):
            out.append(f"<p>One of these:</p><ul>{''.join(f'<li>{self.kind(p)}</li>' for p in choices)}</ul>")
            choices = []
        for n, part in enumerate(choices):
            title = _at(self.spec, part).get("title") if not self.shape_of(part) else None
            out.append(f"<h5>{esc(title or f'Form {n + 1}')}</h5>{markdown(_at(self.spec, part).get('description')) if title else ''}{self.schema(part, arguments)}")
        only = ([part.get("required", []) for part in s.get("anyOf", []) if set(part) == {"required"}])
        if only:
            out.append("<p>Needs " + " or ".join(" and ".join(f"<code>{esc(r)}</code>" for r in names) for names in only) + ".</p>")
        base = [p for p in s.get("allOf", []) if self.shape_of(p)]
        if base:
            out.append(f"<p>Everything of {', '.join(map(self.kind, base))}, and:</p>")
        rows = []
        for path, sub, inner, needed in self.rows(schema):
            mark = ' <span class="need">required</span>' if arguments and needed else "" if arguments or needed else ' <span class="maybe">not always</span>'
            limits = self.limits(inner)
            many = inner.get("items") if isinstance(inner.get("items"), dict) else {}
            said = sub.get("description") or ("" if self.shape_of(sub) else inner.get("description", ""))
            rows.append([f"<code>{esc(path)}</code>{mark}", f'{self.kind(sub)}{f"<br><small>{limits}</small>" if limits else ""}',
                         f"{markdown(said)}{_since({**inner, **sub})}{self.packed(inner)}{self.packed(many)}"])
        if rows:
            out.append(_table(["Argument" if arguments else "Name", "Type", "Meaning"], rows, "fields"))
        elif not s.get("oneOf") and not s.get("anyOf") and not base:
            if s.get("description") and s.get("type") != "object" and not described:
                out.append(f"<p>{self.kind(schema)}: {_inline(s['description'])}</p>")
            elif s.get("type") not in (None, "object"):
                out.append(f"<p>{self.kind(schema)}</p>")
        return "".join(out) + self.packed(s)

    # messages
    def examples(self, message: Json) -> List[str]:
        """Its lines when the file has them, else the examples as JSON."""
        if message.get("x-lines"):
            return [str(line) for line in message["x-lines"]]
        return [self.value(e["payload"]) for e in message.get("examples", []) if "payload" in e]

    @staticmethod
    def pairs(asked: List[str], said: List[str]) -> List[List[str]]:
        """The answers to each line: those with its id (``ScriptCommand AB <id> ..`` and ``[AB] <id> ..``)."""
        ids = [(line.split() + [""] * 3)[2] for line in asked]
        return [[a for a in said if a.startswith("[") and a.split()[1:2] == [i]] for i in ids]

    def command(self, name: str, op: Json) -> str:
        asked, answers = messages(self.spec, op), messages(self.spec, op, reply=True)
        since = next((m for m in (op, *asked) if m.get("x-since")), {})
        out = [f'<article class="item" id="{_slug(name)}"><h3><code>{esc(name)}</code>{_since(since)}</h3>',
               f'<p class="sum">{_inline(op.get("summary", ""))}</p>', markdown(op.get("description"), 4)]
        for m in asked:
            fields = self.schema(m.get("payload", {}), arguments=True)
            if len(asked) > 1:
                out.append(f"<h4>{esc(m.get('title') or m.get('name') or 'Message')}{_since(m)}</h4>{markdown(m.get('summary'), 5)}")
            out.append(markdown(m.get("description"), 4) + (f"{'' if len(asked) > 1 else '<h4>Arguments</h4>'}{fields}" if fields else "<p>No arguments.</p>"))
        lines = [line for m in asked for line in self.examples(m)]
        said = [line for m in answers if not m.get("x-common") for line in self.examples(m)]
        for m in answers:
            if m.get("x-common"):
                continue
            title = m.get("title") or "Answer"
            out.append(f"<h4>{esc(title)}{_since(m)}</h4>{markdown(m.get('description') or m.get('summary'), 5)}{self.schema(m.get('payload', {}))}")
        if op.get("x-errors"):
            link = lambda c: f'<a href="#errors"><code>{esc(c)}</code></a>'
            out.append(f'<p><strong>Errors:</strong> {", ".join(map(link, op["x-errors"]))}</p>')
        if lines:
            box = lambda cls, text: f'<pre class="{cls}" tabindex="0"><code>{esc(text)}</code></pre>'
            fits = self.pairs(lines, said)
            out.append(f"<h4>Example{'s' if len(lines) > 1 else ''}</h4>" + "".join(f'<div class="talk">{box("in", q)}{"".join(box("out", a) for a in fits[n])}</div>' for n, q in enumerate(lines)))
            said = [a for a in said if not any(a in f for f in fits)]
        if said:
            out.append("<h4>Example answers</h4>" + "".join(f'<pre class="out" tabindex="0"><code>{esc(a)}</code></pre>' for a in said))
        return "".join(out) + "</article>"

    def event(self, name: str, op: Json) -> str:
        sent = messages(self.spec, op)
        since = next((m for m in (op, *sent) if m.get("x-since")), {})
        out = [f'<article class="item" id="event-{_slug(name)}"><h3><code>{esc(self.called(name, op))}</code>{_since(since)}</h3>',
               f'<p class="sum">{_inline(op.get("summary", ""))}</p>', markdown(op.get("description"), 4)]
        for m in sent:
            if len(sent) > 1:
                out.append(f"<h4>{esc(m.get('title') or m.get('name') or 'Message')}{_since(m)}</h4>")
            out.append(markdown(m.get("description"), 5) + self.schema(m.get("payload", {})))
            out += [f'<pre class="out" tabindex="0"><code>{esc(line)}</code></pre>' for line in self.examples(m)]
        return "".join(out) + "</article>"

    def called(self, name: str, op: Json) -> str:
        """An event goes by the name of its message: its id can't always be that, as a command may have it."""
        sent = messages(self.spec, op) if op.get("action") == "send" else []
        return (sent[0].get("name") if len(sent) == 1 else None) or name

    def groups(self, ops: Dict[str, Json]) -> List[Tuple[str, Dict[str, Json]]]:
        """By their first tag, in the order of the file."""
        out: Dict[str, Dict[str, Json]] = {}
        for k, o in ops.items():
            tag = _at(self.spec, o["tags"][0]).get("name", "") if o.get("tags") else ""
            out.setdefault(tag, {})[k] = o
        return list(out.items())

    def html(self) -> str:
        spec, info = self.spec, self.spec["info"]
        commands, events = self.groups(operations(spec, "receive")), self.groups(operations(spec, "send"))
        menu, body = [], []

        def section(at: str, title: str, inside: str) -> None:
            body.append(f'<section id="{at}"><h2>{esc(title)}</h2>{inside}</section>')

        intro = info.get("description") or ""
        for title in re.findall(r"^# (.+)$", intro, re.M):
            menu.append(f'<a href="#{_slug(title)}">{esc(title)}</a>')
        about = ""
        for name, ch in ((n, _at(spec, c)) for n, c in spec.get("channels", {}).items()):
            common = [m for m in (_at(spec, m) for m in ch.get("messages", {}).values()) if m.get("x-common")]
            if not ch.get("description") and not common:
                continue
            title = ch.get("title") or name
            menu.append(f'<a href="#{_slug(title)}">{esc(title)}</a>')
            about += f'<h2 id="{_slug(title)}">{esc(title)}</h2>{markdown(ch.get("description"))}' + "".join(
                f"<h3>{esc(m.get('title') or m.get('name') or 'Message')}{_since(m)}</h3>{markdown(m.get('description') or m.get('summary'), 4)}{self.schema(m.get('payload', {}))}"
                + "".join(f'<pre class="out" tabindex="0"><code>{esc(line)}</code></pre>' for line in self.examples(m)) for m in common)
        body.append(f'<section class="intro">{markdown(intro, 2)}{about}</section>')
        for what, title, groups, draw, pre in (("commands", "Commands", commands, self.command, ""), ("events", "Events", events, self.event, "event-")):
            if not groups:
                continue
            inside = []
            menu.append(f'<a href="#{what}"><strong>{title}</strong></a>')
            for tag, ops in groups:
                links = "".join(f'<a class="to" href="#{pre}{_slug(k)}"><code>{esc(self.called(k, o))}</code></a>' for k, o in ops.items())
                menu.append(f"<details open><summary>{esc(tag or title)}</summary>{links}</details>")
                rows = [[f'<a href="#{pre}{_slug(k)}"><code>{esc(self.called(k, o))}</code></a>', _inline(o.get("summary", ""))] for k, o in ops.items()]
                inside.append(f'<div class="group">{f"<h3>{esc(tag)}</h3>" if tag else ""}{_table(["Command" if what == "commands" else "Event", "What it does" if what == "commands" else "When it comes"], rows, "index")}'
                              + "".join(draw(k, o) for k, o in ops.items()) + "</div>")
            section(what, title, "".join(inside))
        if self.shapes:
            menu.append('<a href="#shapes"><strong>Shared parts</strong></a>')
            section("shapes", "Shared parts", "".join(
                f'<article class="item" id="shape-{_slug(k)}"><h3>{esc(s["title"])}</h3>{markdown(s.get("description"), 4)}{self.schema(s, described=True)}</article>' for k, s in self.shapes.items()))
        if spec.get("x-error-codes"):
            menu.append('<a href="#errors"><strong>Errors</strong></a>')
            section("errors", "Errors", _table(["Code", "Meaning"], [[f"<code>{esc(str(c))}</code>", _inline(str(t))] for c, t in spec["x-error-codes"].items()]))
        title = f"{info['title']} {info['version']}"
        return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{esc(title)}</title>\n<style>{CSS}</style></head>\n<body>'
                f'<header><h1>{esc(info["title"])}</h1><span>version {esc(str(info["version"]))}</span></header><div class="page"><nav aria-label="On this page">'
                f'<input id="filter" type="search" placeholder="Filter" aria-label="Filter the menu">{"".join(menu)}</nav><main>\n' + "\n".join(body) + f"\n</main></div>\n<script>{SCRIPT}</script></body></html>\n")


CSS = """
:root{color-scheme:light dark;--bg:#fff;--side:#eef1f4;--ink:#1c242d;--dim:#56636f;--line:#d5dce3;--link:#24598a;--code:#f0f3f6;--head:#25303b;--in:#25303b;--in-ink:#eaf0f5}
@media(prefers-color-scheme:dark){:root{--bg:#171d24;--side:#1e262f;--ink:#e3e9ee;--dim:#9dabb8;--line:#344150;--link:#9cc4e6;--code:#222c37;--head:#10151a;--in:#0f1419;--in-ink:#dfe7ee}}
*{box-sizing:border-box;min-width:0}html{scroll-padding-top:16px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 "Segoe UI",system-ui,sans-serif}
header{background:var(--head);color:#eef3f7;padding:22px max(20px,3vw);display:flex;flex-wrap:wrap;gap:4px 16px;align-items:baseline}
h1{font-size:28px;line-height:1.15;margin:0}header span{color:#b4c2cf}
.page{display:grid;grid-template-columns:250px minmax(0,1fr)}
nav{background:var(--side);padding:18px 12px 40px 20px;position:sticky;top:0;height:100vh;overflow:auto;font-size:15px}
nav a{display:block;padding:3px 6px;text-decoration:none;color:var(--ink)}nav a:hover{text-decoration:underline}
nav summary{padding:4px 6px;color:var(--dim);cursor:pointer}nav .to{padding-left:22px}nav .to code{background:none;padding:0}
nav input{width:100%;font:inherit;font-size:16px;padding:7px 9px;margin-bottom:10px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink)}
main{padding:8px max(20px,3vw) 80px;max-width:1120px}
h2{font-size:26px;line-height:1.2;margin:44px 0 12px}h3{font-size:20px;margin:28px 0 6px}h4{font-size:16px;margin:20px 0 6px}h5{font-size:15px;margin:14px 0 4px}
p,ul,ol{margin:8px 0;max-width:75ch}a{color:var(--link)}
.item{border-top:1px solid var(--line);padding:6px 0 26px}.item>h3{font-size:22px}.item>h3 code{background:none;padding:0}.sum{font-size:17px}
code{font:.92em Consolas,ui-monospace,monospace;background:var(--code);padding:1px 4px;border-radius:4px;overflow-wrap:anywhere}
pre{background:var(--code);padding:11px 13px;border-radius:7px;margin:8px 0;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.45}pre code{background:none;padding:0;font-size:14px}
pre.in{background:var(--in);color:var(--in-ink)}.talk{margin:10px 0 18px}.talk pre{margin:0;border-radius:0}.talk pre:first-child{border-radius:7px 7px 0 0}.talk pre:last-child{border-radius:0 0 7px 7px}.talk pre:only-child{border-radius:7px}
.wide{overflow-x:auto;margin:8px 0}table{border-collapse:collapse;width:100%;font-size:15px}
th{text-align:left;color:var(--dim);font-weight:600}th,td{padding:7px 14px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
.fields td:first-child{width:27%}.fields td:nth-child(2){width:25%}.index td:first-child{width:170px}td p,td ul{margin:0 0 4px}td .wide{margin:4px 0}td td:first-child{width:auto!important}
.since,.need,.maybe{font-size:13px;font-weight:400;white-space:nowrap;color:var(--dim)}.need{color:var(--link);font-weight:600}small{font-size:13px;color:var(--dim)}
a:focus-visible,input:focus-visible,pre:focus-visible,summary:focus-visible{outline:2px solid var(--link);outline-offset:1px}
@media(max-width:800px){.page{grid-template-columns:minmax(0,1fr)}nav{position:static;height:auto;max-height:45vh}}
@media(max-width:600px){.fields thead{display:none}.fields,.fields>tbody,.fields>tbody>tr,.fields>tbody>tr>td{display:block;width:100%!important}.fields>tbody>tr>td{border:0;padding:2px 0}.fields>tbody>tr{border-bottom:1px solid var(--line);padding:8px 0}}
@media print{nav{display:none}.page{display:block}}
"""

SCRIPT = """{const box=document.getElementById('filter');box.addEventListener('input',()=>{const q=box.value.trim().toLowerCase();
for(const a of document.querySelectorAll('nav .to'))a.hidden=!a.textContent.toLowerCase().includes(q);
for(const d of document.querySelectorAll('nav details'))d.hidden=!d.querySelector('.to:not([hidden])')})}"""


def page(spec: Json) -> str:
    """The whole page as text."""
    return _Page(spec).html()


# -- the same page as Markdown -------------------------------------------------------------

class _Node:
    def __init__(self, tag: str, attrs: Mapping[str, Optional[str]]) -> None:
        self.tag, self.attrs = tag, attrs
        self.inside: List[Union["_Node", str]] = []

    def text(self) -> str:
        return "".join(c if isinstance(c, str) else c.text() for c in self.inside)

    def all(self, *tags: str) -> Iterator["_Node"]:
        for c in self.inside:
            if isinstance(c, _Node):
                if c.tag in tags:
                    yield c
                yield from c.all(*tags)


class _Tree(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("", {})
        self.open = [self.root]
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        node = _Node(tag, dict(attrs))
        self.open[-1].inside.append(node)
        if tag not in ("br", "meta", "input"):
            self.open.append(node)

    def handle_endtag(self, tag: str) -> None:
        if self.open[-1].tag != tag:
            raise ValueError(f"</{tag}> where <{self.open[-1].tag}> is open")
        self.open.pop()

    def handle_data(self, data: str) -> None:
        self.open[-1].inside.append(data)


class _Markdown:
    """Writes the tags `_Page` uses as GitHub's Markdown."""

    def __init__(self) -> None:
        self.seen: Set[str] = set()

    def inline(self, node: _Node, cell: bool = False) -> str:
        out = []
        for c in node.inside:
            if isinstance(c, str):
                text = re.sub(r"([\\`*\[\]<>|~]|(?<!\w)_|_(?!\w)|&(?=[#\w]+;))", r"\\\1", re.sub(r"\s+", " ", c))
                out.append(text)
            elif c.tag == "code":
                text = c.text().replace("\n", " ")
                if not text.strip():
                    continue
                fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
                pad = " " if text[:1] == "`" or text[-1:] == "`" else ""
                out.append(f"{fence}{pad}{text.replace('|', chr(92) + '|') if cell else text}{pad}{fence}")
            elif c.tag in ("strong", "em"):
                mark = "**" if c.tag == "strong" else "*"
                out.append(f"{mark}{self.inline(c, cell)}{mark}")
            elif c.tag == "a":
                out.append(f"[{self.inline(c, cell)}]({c.attrs.get('href')})")
            elif c.tag == "br":
                out.append("<br>" if cell else "\n")
            elif c.tag == "span":
                out.append(f"*({self.inline(c, cell)})*" if c.attrs.get("class") in ("since", "need", "maybe") else self.inline(c, cell))
            else:
                out.append(self.inline(c, cell))
        return "".join(out)

    def cell(self, node: _Node) -> Tuple[str, List[_Node]]:
        """What a cell can hold, and what must stand below the table: tables and code of several lines, with their headings."""
        parts: List[str] = []
        below: List[_Node] = []
        run = _Node("", {})

        def flush() -> None:
            text = self.inline(run, True).strip()
            if text:
                parts.append(text)
            run.inside = []
        for c in node.inside:
            tag = c.tag if isinstance(c, _Node) else ""
            if below or tag in ("div", "pre", "h5"):
                below.append(c if isinstance(c, _Node) else _Node("p", {}))
            elif tag in ("p", "ul", "ol"):
                flush()
                assert isinstance(c, _Node)
                parts += [self.inline(c, True).strip()] if tag == "p" else [f"• {self.inline(i, True).strip()}" for i in c.all("li")]
            else:
                run.inside.append(c)
        flush()
        return "<br>".join(parts), below

    def table(self, node: _Node) -> str:
        own = [r for part in node.inside if isinstance(part, _Node) for r in part.inside if isinstance(r, _Node)]       # not those of a table in a cell
        head, *rows = [[c for c in r.inside if isinstance(c, _Node)] for r in own]
        lines = ["| " + " | ".join(self.inline(c, True) for c in head) + " |", "|" + " --- |" * len(head)]
        after = []
        for r in rows:
            cells = []
            for c in r:
                text, below = self.cell(c)
                if below:
                    name = next(r[0].all("code"), r[0]).text()
                    text += ("<br>" if text else "") + "*(see below the table)*"
                    after.append(f"**`{name}`:**\n\n" + "\n\n".join(self.blocks(below)))
                cells.append(text)
            lines.append("| " + " | ".join(cells) + " |")
        return "\n\n".join(["\n".join(lines), *after])

    @staticmethod
    def fence(text: str) -> str:
        mark = "`" * max(3, max(map(len, re.findall("`+", text)), default=0) + 1)
        return f"{mark}\n{text}\n{mark}"

    def heading(self, node: _Node, at: Optional[str]) -> str:
        """GitHub makes an anchor out of the heading; where the page's links use another one, it is put above."""
        own = re.sub(r"[^\w\- ]", "", node.text().strip().lower()).replace(" ", "-")
        free, self.seen = own not in self.seen, self.seen | {own}
        return (f'<a id="{at}"></a>\n\n' if at and not (own == at and free) else "") + "#" * int(node.tag[1]) + " " + self.inline(node).strip().replace("#", "\\#")

    def blocks(self, nodes: List[Any], at: Optional[str] = None) -> List[str]:
        """`at`: the id of what holds them; it goes to the first heading."""
        out: List[str] = []
        for c in nodes:
            if isinstance(c, str):
                if c.strip():
                    out.append(self.inline(_wrap(c)).strip())
            elif re.fullmatch(r"h\d", c.tag):
                out.append(self.heading(c, c.attrs.get("id") or at))
                at = None
            elif c.tag == "p":
                out.append(self.inline(c).strip())
            elif c.tag in ("ul", "ol"):
                out.append("\n".join(f"{'-' if c.tag == 'ul' else f'{n}.'} {self.inline(i).strip()}" for n, i in enumerate(c.all("li"), 1)))
            elif c.tag == "pre":
                out.append(self.fence(c.text()))
            elif c.tag == "table":
                out.append(self.table(c))
            elif c.attrs.get("class") == "talk":
                out.append(self.fence("\n".join(p.text() for p in c.all("pre"))))
            else:
                out += self.blocks(c.inside, c.attrs.get("id") or at)
                at = None
        return [b for b in out if b]


def _wrap(text: str) -> _Node:
    node = _Node("p", {})
    node.inside.append(text)
    return node


def markdown_page(spec: Json) -> str:
    """The whole page as Markdown, for GitHub."""
    root, write = _Tree(page(spec)).root, _Markdown()
    menu, main_part = next(root.all("nav")), next(root.all("main"))
    top = " · ".join(write.inline(_only(c)).replace("**", "") for c in menu.inside if isinstance(c, _Node) and c.tag == "a")
    info = spec["info"]
    return "\n\n".join([f"# {info['title']}", f"Version {info['version']}", f"**Contents:** {top}", *write.blocks(main_part.inside)]) + "\n"


def _only(node: _Node) -> _Node:
    one = _Node("", {})
    one.inside.append(node)
    return one


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 2):
        print("python -m arkparse.bridge.apidoc <file.yaml> [page.html | page.md]")
        return 2
    source = Path(args[0])
    spec = load(source)
    for target in [Path(args[1])] if len(args) == 2 else [source.with_suffix(".html"), source.with_suffix(".md")]:
        target.write_text(markdown_page(spec) if target.suffix == ".md" else page(spec), encoding="utf-8", newline="\n")
        print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
