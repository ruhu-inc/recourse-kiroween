#!/usr/bin/env python3
"""Check the roadmap spec's own records (roadmap task 2.1).

Run from anywhere: python3 scripts/check_roadmap.py [--root DIR]

Checks (each prints PASS or FAIL; any FAIL exits 1):
  trace-criteria   Old spec trace: every old criterion R01.1 to R38.9 has exactly one row; each row
                   names existing specs and requirements and is not MISSING.
  trace-tasks      The same for old tasks 1.1 to 12.17 (the home names existing specs and tasks).
  reverse-trace    Every `_Traces to old spec_` and `_Old task_` reference in a spec names an old
                   criterion or task that exists.
  open-questions   Every `## Open questions` item of every feature spec is in the roadmap index
                   exactly once, and every index row points at an existing question.
  edges            implementation-plan.json agrees with the cross-spec table in roadmap/design.md,
                   the cross-spec edges have no cycle, and no edge is left "not modelled".
  milestones       Each milestone's exit tasks, feeding tasks and gates exist; the milestone table
                   in design.md matches the plan; no milestone is recorded Met before its
                   dependencies (Property 2).
  evidence         Each evidence file the roadmap or operations spec cites exists, is a JSON object
                   and has the common fields; gate records have the EvidenceRecord fields.

The old spec (public-platform) is deleted, so the authoritative list of old criteria and tasks is
frozen in scripts/old_spec_frozen.json (see its "produced_by" field). Standard library only. This
checks planning data and the presence and shape of evidence files; it is not evidence that any
check or milestone passed.
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent
FROZEN_NAME = "old_spec_frozen.json"
PLAN_REL = ".kiro/specs/roadmap/implementation-plan.json"
DESIGN_REL = ".kiro/specs/roadmap/design.md"

DATE_KEYS = {"date", "reviewed_on", "reviewed_at", "observed_at", "verified_at", "checked_at"}
SCOPE_KEYS = {"scope", "checks", "schema", "status"}
LIMIT_KEYS = {"boundaries", "limitations", "limits", "remaining", "remaining_gates"}
GATE_FIELDS = ("schema", "gate", "kind", "build", "checked_at", "checked_by", "outcome", "stale_if")
GATE_KINDS = {"local", "deployed", "live", "review", "approval", "pilot"}
GATE_OUTCOMES = {"pass", "fail", "blocked", "not_run"}


def load_sync():
    spec = importlib.util.spec_from_file_location("sync_implementation_plan", HERE / "sync_implementation_plan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Context:
    """Everything the checks read, loaded once from one root."""

    def __init__(self, root, frozen_path=None):
        self.root = Path(root)
        self.plan = json.loads((self.root / PLAN_REL).read_text())
        self.frozen = json.loads(Path(frozen_path or self.root / "scripts" / FROZEN_NAME).read_text())
        self.design = (self.root / DESIGN_REL).read_text()
        self.short = {key: Path(rel).name for key, rel in self.plan["specs"].items()}
        self.long_to_short = {v: k for k, v in self.short.items()}
        sync = load_sync()
        self.tasks = {}  # short -> (leaf ids, all ids)
        for key, rel in self.plan["specs"].items():
            leaves, ids, _ = sync.parse_tasks(self.root / rel)
            self.tasks[key] = (leaves, ids)
        self._reqs = {}

    def spec_dir(self, key):
        return self.root / self.plan["specs"][key]

    def requirements(self, key):
        """{requirement number: set of criterion numbers} for one spec."""
        if key not in self._reqs:
            text = (self.spec_dir(key) / "requirements.md").read_text()
            found, current = {}, None
            for line in text.splitlines():
                head = re.match(r"### Requirement (\d+)\b", line)
                if head:
                    current = int(head.group(1))
                    found[current] = set()
                    continue
                if line.startswith("## "):
                    current = None
                item = re.match(r"(\d+)\. ", line)
                if item and current is not None:
                    found[current].add(int(item.group(1)))
            self._reqs[key] = found
        return self._reqs[key]

    def section(self, heading, level="###"):
        """Text of a design.md section from its heading to the next heading of the same or a higher level."""
        start = self.design.index(heading)
        stop = len(self.design)
        for match in re.finditer(r"(?m)^(#{1,%d}) " % len(level), self.design[start + len(heading):]):
            stop = start + len(heading) + match.start()
            break
        return self.design[start:stop]


def table_rows(text):
    for line in text.splitlines():
        if line.startswith("|") and not re.match(r"\|[-| ]+\|$", line):
            yield [c.strip() for c in line.strip().strip("|").split("|")]


def strip_parens(text):
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"\([^()]*\)", "", text)
    return text


def expand(key, token, ctx):
    """Expand a task token (a group, a task, N.x or a range A to B) of one spec into leaf ids; None if unknown."""
    leaves, ids = ctx.tasks[key]
    if token.endswith(".x"):
        token = token[:-2]
    if token not in ids:
        return None
    return {t for t in leaves if t == token or t.startswith(token + ".")} or {token}


def order(task_id):
    return tuple(int(p) for p in task_id.split("."))


# --------------------------------------------------------------------------- trace

def carried_segments(cell, ctx):
    """Yield (spec key, [requirement tokens]) for a 'Carried by' cell; raise ValueError on text it cannot read."""
    for segment in cell.split(";"):
        segment = strip_parens(segment).strip()
        match = re.fullmatch(r"([a-z]+)((?: \d+(?:\.\d+)?)?(?:, \d+(?:\.\d+)?)*)", segment)
        if not match:
            raise ValueError(f"cannot read '{segment}'")
        key = match.group(1)
        if key == "backlog":  # a pointer to an old task kept as backlog
            for number in re.findall(r"\d+\.\d+", match.group(2)):
                if number not in ctx.frozen["tasks"]:
                    raise ValueError(f"backlog names old task {number}, which does not exist")
            yield key, []
            continue
        if key not in ctx.short:
            raise ValueError(f"unknown spec '{key}'")
        yield key, re.findall(r"\d+(?:\.\d+)?", match.group(2))


def check_trace_criteria(ctx):
    errors = []
    frozen = ctx.frozen["criteria"]
    text = ctx.section("### Acceptance criteria R01 to R38")
    rows = [r for r in table_rows(text) if re.fullmatch(r"R\d\d\.\d+", r[0])]
    ids = [r[0] for r in rows]
    for item in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"{item}: appears {ids.count(item)} times in the trace table")
    for item in [i for i in frozen if i not in ids]:
        errors.append(f"{item}: no row in the trace table")
    for item in sorted(set(ids) - set(frozen)):
        errors.append(f"{item}: row for a criterion the old spec never had")
    for row in rows:
        old = row[0]
        if len(row) < 4:
            errors.append(f"{old}: row has {len(row)} cells, expected 4 or 5")
            continue
        status = row[3]
        if not status or "MISSING" in status.upper():
            errors.append(f"{old}: status is '{status}'")
        try:
            for key, numbers in carried_segments(row[2], ctx):
                for number in numbers:
                    req, _, crit = number.partition(".")
                    reqs = ctx.requirements(key)
                    if int(req) not in reqs:
                        errors.append(f"{old}: {key} has no Requirement {req}")
                    elif crit and int(crit) not in reqs[int(req)]:
                        errors.append(f"{old}: {key} Requirement {req} has no criterion {crit}")
        except ValueError as exc:
            errors.append(f"{old}: Carried by: {exc}")
    return errors


def top_level_parens(text):
    """Spans (start, end) of the outermost bracketed parts of a string."""
    spans, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                spans.append((start, i + 1))
    return spans


NUMBER = r"\d+(?:\.(?:\d+|x))?"
NUMBER_LIST = r"(?:\s*(?:,|and|to|–|-)?\s*" + NUMBER + r")+"


def numbers_in(text):
    """Expand '1 to 4, 6', '22–24' and '8.1 to 8.3' into [(token, last-or-None)] items."""
    items = []
    for match in re.finditer(r"(" + NUMBER + r")(?:\s*(?:to|–|-)\s*(\d+(?:\.\d+)?))?", text):
        items.append((match.group(1), match.group(2)))
    return items


def parse_home(cell, ctx):
    """Read a 'New home' cell into [(spec, 'task' or 'req', first, last)] plus a list of problems."""
    refs, problems = [], []
    names = sorted(set(ctx.short) | {"backlog"}, key=len, reverse=True)
    spans = top_level_parens(cell)
    inside = lambda i: any(a <= i < b for a, b in spans)
    pattern = re.compile(r"\b(" + "|".join(names) + r")\b|\btasks?\b|\bReq(?:uirements?)?\b")
    current, kind = None, "req"
    pos = 0
    for match in pattern.finditer(cell):
        if inside(match.start()) or match.start() < pos:
            continue
        word = match.group(0)
        tail = cell[match.end():]
        if match.group(1):
            current, kind = match.group(1), "req"
        elif word.startswith("task"):
            kind = "task"
        else:
            kind = "req"
        lead = re.match(r"\s*(?:tasks?|Req(?:uirements?)?)?" + NUMBER_LIST, tail)
        if match.group(1) and tail.lstrip().startswith(("task", "Req")):
            continue  # the keyword that follows is matched on its own
        if lead:
            text = lead.group(0)
            for first, last in numbers_in(text):
                refs.append((current, kind, first, last))
            pos = match.end() + lead.end()
        elif match.group(1) and current not in ctx.short and current != "backlog":
            problems.append(f"unknown spec '{current}'")
        # a bracket right after the list may hold 'tasks 3.2, 5.3'
        rest = cell[pos if lead else match.end():].lstrip()
        paren = re.match(r"\(tasks? ([^()]*)\)", rest)
        if paren and current:
            for first, last in numbers_in(re.match(r"[^;]*", paren.group(1)).group(0)):
                refs.append((current, "task", first, last))
    if not refs and not any(re.search(r"\b" + n + r"\b", strip_parens(cell)) for n in names):
        problems.append(f"names no spec in '{cell}'")
    return refs, problems


def check_ref(ctx, key, kind, first, last):
    """Return an error text, or None when the task or requirement exists."""
    if key == "backlog":
        return None if (last is None and first in ctx.frozen["tasks"]) or last else f"backlog names old task {first}, which does not exist"
    if kind == "task":
        if last:
            if not parse_range(ctx, key, first, last):
                return f"{key} has no tasks {first} to {last}"
        elif not expand(key, first, ctx):
            return f"{key} has no task {first}"
        return None
    reqs = ctx.requirements(key)
    numbers = []
    if last and "." not in first:
        numbers = list(range(int(first), int(last) + 1))
    elif "." in first:
        req, _, crit = first.partition(".")
        if int(req) not in reqs:
            return f"{key} has no Requirement {req}"
        return None if int(crit) in reqs[int(req)] else f"{key} Requirement {req} has no criterion {crit}"
    else:
        numbers = [int(first)]
    for n in numbers:
        if n not in reqs:
            return f"{key} has no Requirement {n}"
    return None


def parse_range(ctx, key, first, last):
    leaves, _ = ctx.tasks[key]
    lo, hi = order(first), order(last)
    if "." not in first:
        return {t for t in leaves if lo[0] <= order(t)[0] <= hi[0]}
    return {t for t in leaves if lo <= order(t) <= hi}


def check_trace_tasks(ctx):
    errors = []
    frozen = ctx.frozen["tasks"]
    text = ctx.design[ctx.design.index("### Old tasks 1.1 to 12.17"):]
    text = text.split("\n## ")[0]
    rows = [r for r in table_rows(text) if re.fullmatch(r"\d+\.\d+", r[0])]
    ids = [r[0] for r in rows]
    for item in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"old task {item}: appears {ids.count(item)} times")
    for item in [i for i in frozen if i not in ids]:
        errors.append(f"old task {item}: no row in the trace table")
    for item in sorted(set(ids) - set(frozen)):
        errors.append(f"old task {item}: row for a task the old spec never had")
    for row in rows:
        if len(row) < 4:
            errors.append(f"old task {row[0]}: row has {len(row)} cells, expected 4 or 5")
            continue
        home, status = row[2], row[3]
        if not status or "MISSING" in status.upper():
            errors.append(f"old task {row[0]}: status is '{status}'")
        if not home:
            errors.append(f"old task {row[0]}: no new home")
            continue
        if home.strip().lower() == "none":
            continue
        refs, problems = parse_home(home.replace("`", ""), ctx)
        errors += [f"old task {row[0]}: {p}" for p in problems]
        for key, kind, first, last in refs:
            problem = check_ref(ctx, key, kind, first, last)
            if problem:
                errors.append(f"old task {row[0]}: {problem}")
    return errors


def check_reverse_trace(ctx):
    errors = []
    criteria, tasks = set(ctx.frozen["criteria"]), set(ctx.frozen["tasks"])
    groups = {c.split(".")[0] for c in criteria}
    for key in ctx.short:
        folder = ctx.spec_dir(key)
        for name in ("requirements.md", "design.md", "tasks.md"):
            path = folder / name
            if not path.is_file():
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                where = f"{key}/{name}:{number}"
                if "_Traces to old spec:" in line:
                    body = line.split("_Traces to old spec:", 1)[1]
                    for ref in re.findall(r"\bR(\d\d(?:\.\d+)?)\b", body):
                        if ("R" + ref) not in criteria and ("R" + ref) not in groups:
                            errors.append(f"{where}: old criterion R{ref} does not exist")
                    for chunk in re.findall(r"old tasks? (\d+\.\d+(?:(?:,| and|, and) \d+\.\d+)*)", body):
                        for task in re.findall(r"\d+\.\d+", chunk):
                            if task not in tasks:
                                errors.append(f"{where}: old task {task} does not exist")
                old = re.search(r"_Old tasks?: ([^_]*)_", line)
                if old and name == "tasks.md":
                    for task in re.findall(r"\b\d+\.\d+\b", old.group(1)):
                        if task not in tasks:
                            errors.append(f"{where}: old task {task} does not exist")
    return errors


# --------------------------------------------------------------------------- open questions

def check_open_questions(ctx):
    errors = []
    actual = {}
    for key in ctx.short:
        if key == "roadmap":
            continue
        text = (ctx.spec_dir(key) / "requirements.md").read_text()
        if "\n## Open questions" not in text:
            errors.append(f"{key}: no '## Open questions' section")
            continue
        body = text.split("\n## Open questions", 1)[1].split("\n## ", 1)[0]
        numbers = [int(n) for n in re.findall(r"(?m)^(\d+)\. \*\*", body)]
        if numbers != list(range(1, len(numbers) + 1)):
            errors.append(f"{key}: open questions are not numbered 1..n in order: {numbers}")
        actual[key] = set(numbers)
    text = (ctx.root / ".kiro/specs/roadmap/requirements.md").read_text().split("\n## Open questions", 1)[1]
    seen = {}
    active = False
    for row in table_rows(text):
        if row[:2] == ["Question", "Where"]:
            active = True
            continue
        if row[0] == "#":
            active = False
        if not active or len(row) != 3:
            continue
        cell = row[1]
        pieces = re.split(r"\b(" + "|".join(sorted(ctx.short, key=len, reverse=True)) + r")\b", cell)
        if len(pieces) == 1:
            errors.append(f"index row '{row[0][:50]}': Where cell '{cell}' names no spec")
        for i in range(1, len(pieces), 2):
            lead = re.match(r"\s*((?:Q\d+(?:,\s*|\s+and\s+)?)+)", pieces[i + 1])
            numbers = re.findall(r"Q(\d+)", lead.group(1)) if lead else []
            if not numbers:
                errors.append(f"index row '{row[0][:50]}': '{pieces[i]}' has no question number")
            for n in numbers:
                seen.setdefault((pieces[i], int(n)), []).append(row[0][:50])
    for key, wanted in actual.items():
        for n in sorted(wanted):
            hits = seen.get((key, n), [])
            if len(hits) != 1:
                errors.append(f"{key} Q{n}: listed {len(hits)} times in the index (expected 1)")
    for (key, n), rows in seen.items():
        if key in actual and n not in actual[key]:
            errors.append(f"index row '{rows[0]}': {key} has no open question {n}")
    counts = re.search(r"Counts: ([^.]*)\.", text)
    if counts:
        stated = {k: int(v) for k, v in re.findall(r"([a-z]+) (\d+)", counts.group(1))}
        for key, wanted in actual.items():
            if stated.get(key) != len(wanted):
                errors.append(f"index count line says {key} {stated.get(key)}, the spec has {len(wanted)}")
    return errors


# --------------------------------------------------------------------------- edges and milestones

def expand_edge_side(refs, ctx, where, errors):
    out = set()
    for ref in refs:
        key, _, token = ref.partition(":")
        if key not in ctx.tasks:
            errors.append(f"{where}: unknown spec in {ref}")
            continue
        leaves = expand(key, token, ctx)
        if not leaves:
            errors.append(f"{where}: {key} has no task or group {token}")
            continue
        out |= {f"{key}:{t}" for t in leaves}
    return out


def design_edge_rows(ctx):
    text = ctx.section("### Cross-spec dependencies")
    start = text.index("Edges between specs.")
    long_names = {name: key for name, key in ctx.long_to_short.items()}
    rows = []
    for row in table_rows(text[start:]):
        if len(row) != 3 or row[0].startswith("From"):
            continue
        sides = []
        for cell in row[:2]:
            cell = strip_parens(cell)
            tokens = set()
            for match in re.finditer(r"`([a-z-]+)`((?:[ ,]+(?:and )?\d+(?:\.\d+)?(?: to \d+(?:\.\d+)?)?)*)", cell):
                name, rest = match.group(1), match.group(2)
                key = name if name in ctx.short else long_names.get(name)
                if not key:
                    continue
                for number in re.finditer(r"(\d+(?:\.\d+)?)(?: to (\d+(?:\.\d+)?))?", rest):
                    first, last = number.groups()
                    if last:
                        lo, hi = order(first), order(last)
                        if "." not in first:
                            found = {t for t in ctx.tasks[key][0] if lo[0] <= order(t)[0] <= hi[0]}
                        else:
                            found = {t for t in ctx.tasks[key][0] if lo <= order(t) <= hi}
                        tokens |= {f"{key}:{t}" for t in found}
                    else:
                        leaves = expand(key, first, ctx) or set()
                        tokens |= {f"{key}:{t}" for t in leaves}
            sides.append(tokens)
        rows.append((row[0], row[1], sides[0], sides[1]))
    return rows


def find_cycle(edges):
    graph = {}
    for src, dst in edges:
        graph.setdefault(src, set()).add(dst)
    state = {}

    def visit(node, path):
        state[node] = 1
        for nxt in sorted(graph.get(node, ())):
            if state.get(nxt) == 1:
                return path + [node, nxt]
            if nxt not in state:
                found = visit(nxt, path + [node])
                if found:
                    return found
        state[node] = 2
        return None

    for node in sorted(graph):
        if node not in state:
            found = visit(node, [])
            if found:
                return found
    return None


def check_edges(ctx):
    errors = []
    plan = ctx.plan
    if plan.get("not_modelled_edges"):
        errors.append(f"not_modelled_edges still lists {len(plan['not_modelled_edges'])} edges")
    expanded = []
    for edge in plan["cross_spec_edges"]:
        where = f"edge {edge['from']} -> {edge['to']}"
        src = expand_edge_side(edge["from"], ctx, where, errors)
        dst = expand_edge_side(edge["to"], ctx, where, errors)
        expanded.append((edge, src, dst))
        if src & dst:
            errors.append(f"{where}: a task is on both sides")
    cycle = find_cycle([(a, b) for _, s, d in expanded for a in s for b in d])
    if cycle:
        errors.append("cross-spec edges form a cycle: " + " -> ".join(cycle))
    for edge in plan.get("backlog_edges", []):
        expand_edge_side(edge["from"], ctx, "backlog edge", errors)
        for item in edge["to_backlog"]:
            if item not in {c.split(".")[0] if "." not in item else c for c in ctx.frozen["criteria"]}:
                errors.append(f"backlog edge: {item} is not an old criterion")
    # plan and design agree: every plan edge sits inside one design row, and each row is the union of its edges
    rows = design_edge_rows(ctx)
    matched = {i: ([], []) for i in range(len(rows))}
    for edge, src, dst in expanded:
        homes = [i for i, (_, _, rs, rd) in enumerate(rows) if src <= rs and dst <= rd]
        if not homes:
            errors.append(f"plan edge {edge['from']} -> {edge['to']} has no row in design.md 'Edges between specs'")
        for i in homes:
            matched[i][0].append(src)
            matched[i][1].append(dst)
    backlog_rows = 0
    for i, (left, right, rs, rd) in enumerate(rows):
        if "backlog" in right:
            backlog_rows += 1
            continue
        got_s = set().union(*matched[i][0]) if matched[i][0] else set()
        got_d = set().union(*matched[i][1]) if matched[i][1] else set()
        if not (rs or rd):
            continue  # a row about no task (for example "any real-user data") is a note, not an edge
        if got_s != rs or got_d != rd:
            errors.append(f"design.md row '{left[:40]} -> {right[:40]}' differs from the plan edges "
                          f"(only in design: {sorted((rs - got_s) | (rd - got_d))})")
    if backlog_rows != len(plan.get("backlog_edges", [])):
        errors.append(f"design.md has {backlog_rows} backlog rows, the plan {len(plan.get('backlog_edges', []))}")
    return errors


def scenario_ids(text):
    out = set()
    for prefix, a, b in re.findall(r"\b(RDA|A|B)(\d\d)(?:\s*(?:-|to|–)\s*(?:RDA|A|B)?(\d\d))?", text):
        out |= {(prefix, n) for n in range(int(a), int(b or a) + 1)}
    return out


def check_milestones(ctx):
    errors = []
    plan = ctx.plan
    requirements = set(ctx.requirements("roadmap"))
    valid_scenarios = ({("A", n) for n in range(1, 17)} | {("RDA", n) for n in range(1, 25)}
                       | {("B", n) for n in range(1, 29)})
    old_tasks = set(ctx.frozen["tasks"])
    table = {}
    section = ctx.section("### Milestones")
    for row in table_rows(section):
        match = re.match(r"\*\*(M\d+)\*\*", row[0])
        if match and len(row) >= 4:
            table[match.group(1)] = row
    for milestone in plan["milestones"]:
        mid = milestone["id"]
        for task in milestone["old_exit_tasks"]:
            if task not in old_tasks:
                errors.append(f"{mid}: exit task {task} is not an old task")
        for ref in milestone["feeds"]:
            key, _, token = ref.partition(":")
            if key not in ctx.tasks or token not in ctx.tasks[key][1]:
                errors.append(f"{mid}: feeding task {ref} does not exist")
        gates = milestone["gates"]
        for num in re.findall(r"Requirements? ([\d, \-]+)", gates):
            for part in re.split(r",\s*", num.strip(" ,")):
                lo, _, hi = part.partition("-")
                for n in range(int(lo), int(hi or lo) + 1):
                    if n not in requirements:
                        errors.append(f"{mid}: gate names roadmap Requirement {n}, which does not exist")
        for prefix, n in scenario_ids(gates) - valid_scenarios:
            errors.append(f"{mid}: gate names scenario {prefix}{n:02d}, which is not a defined scenario")
        row = table.get(mid)
        if row is None:
            errors.append(f"{mid}: no row in design.md 'Milestones'")
        else:
            exits = [t.strip() for t in row[1].split(",")]
            if exits != milestone["old_exit_tasks"]:
                errors.append(f"{mid}: design.md exit items {exits} differ from the plan {milestone['old_exit_tasks']}")
    for mid in set(table) - {m["id"] for m in plan["milestones"]}:
        if int(mid[1:]) <= 7:
            errors.append(f"{mid}: in design.md but not in the plan")
    # Property 2: nothing is recorded Met before its dependencies
    status = {}
    state = ctx.design.split("## Current state and gaps", 1)[-1]
    for row in table_rows(state.split("### Gates")[0]):
        if re.fullmatch(r"M\d+", row[0]) and len(row) > 1:
            status[row[0]] = row[1].replace("*", "").strip()
    for milestone in plan["milestones"]:
        if status.get(milestone["id"]) == "Met":
            for dep in milestone["depends_on"]:
                if status.get(dep) != "Met":
                    errors.append(f"{milestone['id']} is recorded Met but {dep} is {status.get(dep)}")
    return errors


# --------------------------------------------------------------------------- evidence

def cited_evidence(ctx):
    names = set()
    for key in ("roadmap", "operations"):
        for name in ("requirements.md", "design.md", "tasks.md"):
            text = (ctx.spec_dir(key) / name).read_text()
            for match in re.finditer(r"backend/evidence/([A-Za-z0-9][A-Za-z0-9._-]*\.json)", text):
                names.add(match.group(1))
    ops = (ctx.spec_dir("operations") / "design.md").read_text()
    if "### Evidence file shapes" in ops:
        body = ops.split("### Evidence file shapes", 1)[1].split("\n## ", 1)[0].split("\n### ", 1)[0]
        for match in re.finditer(r"`([a-z0-9][a-z0-9._-]*\.json)`", body):
            names.add(match.group(1))
    return sorted(names)


def check_evidence(ctx):
    errors = []
    folder = ctx.root / "backend" / "evidence"
    for name in cited_evidence(ctx):
        path = folder / name
        if not path.is_file():
            errors.append(f"{name}: cited by the roadmap or operations spec but not in backend/evidence/")
            continue
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            errors.append(f"{name}: not valid JSON ({exc})")
            continue
        if not isinstance(data, dict):
            errors.append(f"{name}: not a JSON object")
            continue
        keys = set(data)
        nested = any(isinstance(v, dict) and set(v) & DATE_KEYS for v in data.values())
        if not keys & DATE_KEYS and not nested:
            errors.append(f"{name}: no date field (one of {sorted(DATE_KEYS)})")
        if not keys & SCOPE_KEYS:
            errors.append(f"{name}: says nothing about what it covers (none of {sorted(SCOPE_KEYS)})")
        flags = [k for k, v in data.items() if v is False]
        if not keys & LIMIT_KEYS and not flags:
            errors.append(f"{name}: no limits block ({sorted(LIMIT_KEYS)}) and no false claim flag such as deployed: false")
    gate_files = sorted(folder.glob("gate-*.json")) + sorted((folder / "gates").glob("*.json"))
    for path in gate_files:
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            errors.append(f"{path.name}: not valid JSON ({exc})")
            continue
        missing = [f for f in GATE_FIELDS if f not in data]
        if missing:
            errors.append(f"{path.name}: gate record lacks {missing}")
            continue
        if data["schema"] != "recourse-gate-evidence-v1":
            errors.append(f"{path.name}: schema is {data['schema']}")
        if data["kind"] not in GATE_KINDS:
            errors.append(f"{path.name}: kind {data['kind']} is not one of {sorted(GATE_KINDS)}")
        if data["outcome"] not in GATE_OUTCOMES:
            errors.append(f"{path.name}: outcome {data['outcome']} is not one of {sorted(GATE_OUTCOMES)}")
        if data["kind"] == "local" and (data.get("deployed") is True or data.get("live") is True):
            errors.append(f"{path.name}: a local record claims deployed or live evidence")
        if data["outcome"] in ("fail", "blocked") and not data.get("error_class"):
            errors.append(f"{path.name}: outcome {data['outcome']} without error_class")
        if not isinstance(data["stale_if"], list):
            errors.append(f"{path.name}: stale_if is not a list")
    return errors


CHECKS = (
    ("trace-criteria", check_trace_criteria),
    ("trace-tasks", check_trace_tasks),
    ("reverse-trace", check_reverse_trace),
    ("open-questions", check_open_questions),
    ("edges", check_edges),
    ("milestones", check_milestones),
    ("evidence", check_evidence),
)


def run(root=DEFAULT_ROOT, frozen_path=None):
    """Run every check; return {name: [error, ...]}."""
    ctx = Context(root, frozen_path)
    return {name: check(ctx) for name, check in CHECKS}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="repository root (default: this script's parent)")
    args = parser.parse_args()
    results = run(args.root)
    failed = 0
    for name, errors in results.items():
        if errors:
            failed += 1
            print(f"FAIL {name}: {len(errors)} problem(s)")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"PASS {name}")
    print("This checks planning records and the shape of evidence files, not that any check or milestone passed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
