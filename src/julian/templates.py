"""The hermetic ``res-v3`` scaffold and the ``new`` object templates.

PRD §2.1 fixes the shapes a repository can take. The manifest is identical in
every mode; only ``[host]`` and the dataset card (``--host hf`` keeps the whole
thesis on HuggingFace, so the README carries YAML front matter) change.

Two owner rulings narrow the scaffold below the PRD's prose:

* a research repository is never a david workspace, so ``init`` refuses a target
  that holds ``.david/`` or ``docs/requirements/`` and the scaffold writes
  neither (nor ``AGENTS.md``);
* julian writes no ``docs/`` directory at all: every markdown file it scaffolds
  lives under ``notes/`` and ``README.md`` is the only root markdown (GitHub
  renders it, and a HuggingFace dataset card must be the root README).

The scaffold is hermetic: ``run.py`` is copied into the repository and imports
nothing but the standard library, so a generated repository keeps working with
``julian`` uninstalled. Nothing in this module imports ``tomlkit`` — the
manifest seam stays in :mod:`julian.manifest`.
"""

from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from julian import SCHEMA, TEMPLATE_VERSION, __version__, readme
from julian.model import LIFECYCLE

#: PRD §2.1, exactly.
HOST_MODES = ("github", "hf", "both")

#: PRD §9 ``new``, exactly (the group help test pins this set).
KINDS = (
    "claim",
    "probe",
    "pin",
    "run",
    "dependency",
    "finding",
    "verdict",
    "review",
    "release",
    "doc",
)

#: Kinds that append an array-of-tables entry to ``RESEARCH.toml`` (PRD §8).
MANIFEST_KINDS: dict[str, str] = {
    "claim": "claim",
    "probe": "probe",
    "pin": "data",
    "dependency": "requires",
    "finding": "finding",
    "verdict": "verdict",
    "review": "review",
}

#: Kinds that live as their own file: a run manifest or prose.
FILE_KINDS = ("run", "doc")

_RES_ID = re.compile(r"^RES-(\d{3})$")


class ScaffoldError(ValueError):
    """A request the PRD does not allow: bad slug, bad id, occupied target."""


#: PRD §9: the slug is the directory name and the citation key.
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def check_slug(slug: str) -> str:
    """Return ``slug`` when it matches the PRD pattern, else raise.

    ``init`` refuses a slug rather than silently rewriting it: the directory
    name is the citation key, so a typo must surface where it was typed.
    """
    if not SLUG_PATTERN.match(slug):
        raise ScaffoldError(
            f"slug must match {SLUG_PATTERN.pattern} (lowercase letters, digits "
            f"and single hyphens), not {slug!r}"
        )
    return slug


def res_id_number(res_id: str) -> int:
    match = _RES_ID.match(res_id)
    if match is None:
        raise ScaffoldError(f"id must look like RES-001, not {res_id!r}")
    return int(match.group(1))


def next_res_id(seen: Iterable[str]) -> str:
    """The next free ``RES-XXX`` given the ids already in use."""
    numbers = [int(m.group(1)) for m in map(_RES_ID.match, seen) if m is not None]
    return f"RES-{(max(numbers) + 1) if numbers else 1:03d}"


def catalogue_path() -> Path:
    """The local catalogue ``init`` mints the next id from (PRD §11)."""
    return Path.home() / ".config" / "julian" / "repos.toml"


def _ids_in(node: Any) -> Iterable[str]:
    """Every ``id = "RES-NNN"`` value in a parsed catalogue, at any depth."""
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key == "id" and isinstance(value, str):
                yield value
            else:
                yield from _ids_in(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _ids_in(item)


def catalogue_ids(path: Path) -> list[str]:
    """The ``RES-NNN`` ids recorded in the local catalogue.

    The catalogue is derived and may be absent: a missing, unreadable or
    malformed file means "nothing to read", never a failure — ``init`` mints
    ``RES-001`` and the repository is still created offline.
    """
    try:
        with path.open("rb") as handle:
            parsed = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [value for value in _ids_in(parsed) if _RES_ID.match(value)]


#: Paths that mark a *product* workspace. A research repository is never one.
BOUNDARY_PATHS = (".david", "docs/requirements")


def david_boundary(target: Path) -> str:
    """The product-workspace path ``target`` holds, or ``""`` when it holds none."""
    for relative in BOUNDARY_PATHS:
        if (target / relative).exists():
            return relative
    return ""


def _toml_str(value: str) -> str:
    """A TOML basic string; JSON escaping is a strict subset for our values."""
    return json.dumps(value, ensure_ascii=False)


def host_table(host: str, slug: str, res_id: str, data_repo: str = "") -> dict[str, str]:
    """PRD §2.1: the only block that differs between the three host modes."""
    if host not in HOST_MODES:
        raise ScaffoldError(f"host must be one of {', '.join(HOST_MODES)}, not {host!r}")
    stem = f"{res_id.lower()}-{slug}"
    if host == "github":
        code, data = f"github:{stem}", data_repo or f"hf:{stem}"
    elif host == "hf":
        code, data = f"hf:{stem}", data_repo or f"hf:{stem}/data/"
    else:
        code, data = f"github:{stem}", data_repo or f"hf:{stem}"
    return {"mode": host, "code": code, "data": data}


def manifest_text(
    *,
    slug: str,
    title: str,
    host: str,
    res_id: str,
    created: str,
    data_repo: str = "",
    tool_version: str = __version__,
) -> str:
    """Render ``RESEARCH.toml`` (PRD §8). Comments are deliberate."""
    hosts = host_table(host, slug, res_id, data_repo)
    return f"""# julian manifest — one thesis, one repository, one file (schema {SCHEMA}).
# Comments survive every rewrite: julian edits this file through tomlkit.
schema   = {SCHEMA}
id       = {_toml_str(res_id)}
slug     = {_toml_str(slug)}
title    = {_toml_str(title)}
thesis   = "exploring"
template = {_toml_str(TEMPLATE_VERSION)}
tool     = {_toml_str(f"julian {tool_version}")}
created  = {_toml_str(created)}

[host]
# Transport is out of scope (PRD 2.2): these strings record intent and move no bytes.
mode = {_toml_str(hosts["mode"])}
code = {_toml_str(hosts["code"])}
data = {_toml_str(hosts["data"])}

# Code roots the study owns (PRD 2): doctor treats them as managed, like notes/.
# [study]
# code = ["src/", "tests/", "fixtures/"]

# Objects append below; `julian new <kind>` writes the next free id. The block
# under this comment is the shape of each, commented out because an empty
# manifest is a valid one: a Thesis may hold zero Claims while exploring.
#
# [[claim]]                      # one table per revision; `freeze` fills protocol/anchor/sha256
# id = "C1"
# rev = 1
# state = "draft"
# statement = "one falsifiable sentence"
# falsifier = "the observation that would refute it"
# decision = "the rule that decides accept / refute / inconclusive"
# protocol = ""
# anchor = ""
# sha256 = ""
# supersedes = ""
#
# [[probe]]
# id = "P1"
# subject = "pin:<name> | dependency:<id> | thesis"
# question = "what the apparatus check answers"
# state = "declared"
# result = ""
# evidence_sha256 = ""
#
# [[data]]
# name = "cap2_20261016"
# collection = false
# sha256 = "<64 hex of the bytes or the collection manifest>"
# bytes = 0
# complete = false
# gaps = []
# fidelity = "0.1 s bbo, venue 1 s sweep"
# formats = {{}}
# parents = []
# producer = ""
# replicated = false
# verified = false
# remote = "hf:owner/{res_id.lower()}-{slug}/data/cap2/"
#
# [[run]]
# id = "20261207T101500Z-ab12"
# class = "confirmatory"
# claim = "C1@rev1"
# code_rev = "a1b2c3d"
# tree = "clean"
# slice_sha256 = "<64 hex of window/universe/filters/seed>"
# pins = []
# tier = "proxy"
# ablations = []
# outputs_sha256 = "<64 hex>"
# state = "recorded"
# verifies = ""
# supersedes = ""
# why = ""
#
# [[release]]
# id = "r1"
# at = "2026-12-09"
# claims = ["C1@rev1"]
# artifact = "hf:owner/{res_id.lower()}-{slug}/releases/r1.json"
# manifests = {{}}
# readme_sha256 = "<64 hex of the README as published>"
# state = "published"
"""


#: A YAML plain scalar: ordinary tags stay unquoted, exactly as before.
_PLAIN_TAG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@/+-]*$")


def _yaml_tag(value: str) -> str:
    """Quote a tag only when YAML would read it as something else."""
    return value if _PLAIN_TAG.match(value) else json.dumps(value, ensure_ascii=False)


def _card_tags(slug: str, tags: Iterable[str] | None) -> list[str]:
    """The dataset-card tag list: the fixed three, then the metadata, sorted.

    The first three keep the order the scaffold always wrote, so a thesis that
    never ran ``attach`` gets a byte-identical card.
    """
    values = ["research", "julian", slug]
    seen = set(values)
    for tag in sorted({str(item) for item in (tags or ()) if str(item).strip()}):
        if tag not in seen:
            seen.add(tag)
            values.append(tag)
    return values


def card_front_matter(
    slug: str,
    title: str,
    host: str,
    tags: Iterable[str] | None = None,
) -> str:
    """The HuggingFace dataset card. Empty on ``--host github``.

    ``tags`` is the metadata ``attach`` recorded; ``research``, ``julian`` and
    the slug stay, and the list is sorted and de-duplicated.
    """
    if host != "hf":
        return ""
    return (
        "---\n"
        f"pretty_name: {json.dumps(title, ensure_ascii=False)}\n"
        "tags:\n"
        + "".join(f"  - {_yaml_tag(tag)}\n" for tag in _card_tags(slug, tags))
        + "---\n\n"
    )


#: The delimiter that opens and closes a dataset-card front matter block.
_FRONT_MATTER = "---"


def _split_front_matter(text: str) -> tuple[str, str] | None:
    """Split a leading ``---`` block: ``(front matter, body)`` or ``None``."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != _FRONT_MATTER:
        return None
    for index in range(1, len(lines)):
        if lines[index].rstrip("\r\n") in (_FRONT_MATTER, "..."):
            return "".join(lines[: index + 1]), "".join(lines[index + 1 :])
    return None


def _tag_block(tags: list[str]) -> list[str]:
    """The ``tags:`` key written as a block list, one item per line."""
    return ["tags:\n"] + [f"  - {_yaml_tag(tag)}\n" for tag in tags]


def _read_tag_block(lines: list[str], start: int) -> list[str]:
    """The values under a ``tags:`` key written as a block list."""
    if lines[start].strip() != "tags:":
        return []
    values: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("- "):
            break
        values.append(stripped[2:].strip())
    return values


def _merged_tags(slug: str, tags: Iterable[str], existing: list[str]) -> list[str]:
    """The card's tags: what it had, then the metadata, de-duplicated, sorted."""
    values = ["research", "julian", slug]
    seen = set(values)
    for tag in [*existing, *sorted({str(item) for item in tags if str(item).strip()})]:
        text = str(tag).strip()
        if text and text not in seen:
            seen.add(text)
            values.append(text)
    return values


def _front_matter_with_tags(
    front: str, *, slug: str, title: str, tags: Iterable[str]
) -> str:
    """Replace the ``tags:`` block of one front-matter document."""
    lines = front.splitlines(keepends=True)
    if len(lines) < 3 or lines[0].rstrip("\r\n") != _FRONT_MATTER:
        return card_front_matter(slug, title, "hf", tags)
    if lines[-1].rstrip("\r\n") not in (_FRONT_MATTER, "..."):
        return card_front_matter(slug, title, "hf", tags)
    start = None
    for index in range(1, len(lines) - 1):
        stripped = lines[index].strip()
        if stripped == "tags:" or stripped.startswith("tags:"):
            start = index
            break
    if start is None:
        insert_at = 1
        for index in range(1, len(lines) - 1):
            if lines[index].strip().startswith("pretty_name:"):
                insert_at = index + 1
                break
        block = _tag_block(_merged_tags(slug, tags, []))
        return "".join(lines[:insert_at]) + "".join(block) + "".join(lines[insert_at:])
    existing = _read_tag_block(lines, start)
    end = start + 1
    while end < len(lines) - 1 and lines[end].strip().startswith("- "):
        end += 1
    return (
        "".join(lines[:start])
        + "".join(_tag_block(_merged_tags(slug, tags, existing)))
        + "".join(lines[end:])
    )


def update_readme_tags(
    readme: str, *, slug: str, title: str, tags: Iterable[str]
) -> str:
    """Return ``readme`` with the dataset-card tags updated; the body is untouched.

    A README with no front-matter block gains one at the top and keeps its body
    verbatim; one that has a block gets its ``tags:`` list replaced and every
    other line left alone.
    """
    split = _split_front_matter(readme)
    if split is None:
        return card_front_matter(slug, title, "hf", tags) + readme
    front, body = split
    return _front_matter_with_tags(front, slug=slug, title=title, tags=tags) + body


def readme_text(*, slug: str, title: str, host: str, res_id: str, created: str) -> str:
    """The *exploring* stage of PRD §7: question, method, status, owner, links.

    The only root markdown julian writes: GitHub renders it, and a HuggingFace
    dataset card must be the root README. No results, no numbers.
    """
    return card_front_matter(slug, title, host) + f"""# {title}

<!-- julian:readme-stage exploring -->

## Abstract

TODO: the question this thesis asks, in one paragraph. No numbers, no results.

## Method

TODO: the planned approach, and why it can answer the question.

## Status

exploring — {res_id}, created {created}. No Claim is frozen yet.

## Owner and dates

Owner: TODO. Started {created}. Last reviewed {created}.

## Links

- Manifest: `RESEARCH.toml` (schema {SCHEMA}, template {TEMPLATE_VERSION})
- Thesis notes: `notes/thesis.md`
- State document: `notes/HANDOVER.md`
- Run records: `runs/`
"""


#: The placeholder line each stage section carries until its author writes it.
#: Headings come from :data:`julian.readme.STAGE_SECTIONS`; the sections whose
#: sentence changes with the stage are chosen by :func:`_stage_placeholder`.
_STAGE_PLACEHOLDERS: dict[str, str] = {
    "Claims and protocol": (
        "TODO: each frozen Claim revision, its falsifier and its decision rule (`C1@rev1`)."
    ),
    "Data": "TODO: the pins, their fingerprints and their completeness (PRD §6.6).",
    "How to reproduce": "TODO: the claim revision, code revision, pins and slice a run binds.",
    "Current evidence": (
        "TODO: provisional findings, each labelled with its Finding id; no unlabelled conclusions."
    ),
    "Results": (
        "TODO: one line per Claim verdict — claim, verdict, tier, and what it does not"
        " establish (`C1` — `V1`, accepted, proxy)."
    ),
    "Reproduction": "TODO: the exact claim revision, code revision, pins and slice.",
    "Limitations": "TODO: what the attested findings do not establish.",
    "Citation": "TODO: the citable form — release id and date.",
    "Final record": "TODO: the release artifact pointer (`REL1`).",
    "Superseded-by": "TODO: the release that supersedes this thesis, or `none`.",
    "Links": (
        "- Manifest: `RESEARCH.toml` (schema {schema}, template {template})\n"
        "- Thesis notes: `notes/thesis.md`\n"
        "- State document: `notes/HANDOVER.md`\n"
        "- Run records: `runs/`"
    ),
}


def _stage_placeholder(stage: str, name: str, *, res_id: str, created: str) -> str:
    """The placeholder line for section ``name`` of the ``stage`` skeleton."""
    if name == "Abstract":
        if stage in ("concluded", "retired"):
            return (
                "Replace this paragraph with the answer: the verdict, its tier and its limits."
            )
        return "TODO: the question this thesis asks, in one paragraph. No numbers, no results."
    if name == "Method":
        if stage in ("concluded", "retired"):
            return "TODO: the approach, and why it answers the question."
        if stage == "active":
            return "TODO: the approach, and why it can answer the question."
        return "TODO: the planned approach, and why it can answer the question."
    if name == "Status":
        if stage == "exploring":
            return f"exploring — {res_id}, created {created}. No Claim is frozen yet."
        return f"{stage} — {res_id}, created {created}."
    if name == "Owner and dates":
        return f"Owner: TODO. Started {created}. Last reviewed {created}."
    if name == "Data" and stage in ("concluded", "retired"):
        return "TODO: the pins, their provenance, gaps and fidelity."
    return _STAGE_PLACEHOLDERS[name].format(schema=SCHEMA, template=TEMPLATE_VERSION)


def _existing_front_matter(readme_text_value: str) -> str:
    """The leading ``---`` block of ``readme_text_value`` as written, or ``""``."""
    if not readme_text_value:
        return ""
    split = _split_front_matter(readme_text_value)
    if split is None:
        return ""
    front = split[0]
    return front if front.endswith("\n\n") else front + "\n"


def stage_readme_text(
    *,
    stage: str,
    slug: str,
    title: str,
    host: str,
    res_id: str,
    created: str,
    existing: str = "",
) -> str:
    """The README section skeleton for one thesis stage (PRD §7).

    ``stage`` is a thesis state or a stage name (``pivoted`` renders ``active``);
    headings and their order come from :data:`julian.readme.STAGE_SECTIONS`, so
    the skeleton is exactly the section set ``julian check`` demands for that
    stage. ``existing`` is the current README: its leading front-matter block is
    kept verbatim when it has one, so a re-render never drops the dataset-card
    tags ``attach`` recorded.
    """
    resolved = readme.STAGE_BY_THESIS.get(stage, stage)
    if resolved not in readme.STAGE_SECTIONS:
        raise ScaffoldError(
            f"no README stage for {stage!r}; expected one of "
            + ", ".join(readme.STAGE_BY_THESIS)
        )
    title = title or slug
    blocks = [f"# {title}", f"<!-- julian:readme-stage {resolved} -->"]
    for name in readme.STAGE_SECTIONS[resolved]:
        if name == "Title":
            continue
        body = _stage_placeholder(resolved, name, res_id=res_id, created=created)
        blocks.append(f"## {name}\n\n{body}")
    front = _existing_front_matter(existing) or card_front_matter(slug, title, host)
    return front + "\n\n".join(blocks) + "\n"


def handover_text(*, slug: str, title: str, res_id: str, created: str) -> str:
    """``notes/HANDOVER.md``: the state document a fresh context resumes from.

    It carries no results — the README is the only front page (PRD §7) — and
    records what the next context needs: where we are, the next step, what is
    open, what was verified, and the handles to the evidence.
    """
    return f"""# HANDOVER — {title}

<!-- julian:handover -->

State document for a fresh context. It carries no results: the README is the
only front page (PRD 7).

fresh_against = ""

## Where we are

{res_id} was scaffolded on {created}; the thesis is *exploring* and no Claim is
frozen. Nothing has been run yet.

## Next step

1. Write the question into `README.md` under Abstract.
2. Fill `notes/thesis.md`: the question and the decision rule.
3. `julian new claim`, then fill its statement, falsifier and decision rule.

## Open questions

- TODO: what would make this thesis not worth pursuing?

## Verified

Nothing yet: no Run and no Release, so there is nothing to verify.

## Handles

- Manifest: `RESEARCH.toml`
- Runs: `runs/`
- Records: TODO: dataset pin names, run ids and release ids as they appear
"""


def thesis_text(*, slug: str, title: str, res_id: str, created: str) -> str:
    """``notes/thesis.md``: the long-form argument, non-authoritative prose."""
    return f"""# Thesis — {title}

<!-- Non-authoritative prose: the README is the only front page (PRD 7). -->

{res_id}, opened {created} as `{slug}`. This file holds the argument that does
not fit the README: why the question matters, what is already known, and what
would change our mind. No results belong here; a result is a Run and a Finding.

## The question

TODO: one question, phrased so an answer could refute it.

## Why it matters

TODO: the decision this changes, and for whom.

## What is already known

TODO: prior work, with a link for each claim. Mark anything unverified.

## Decision rule

TODO: the rule that decides accept / refute / inconclusive for the first Claim,
written before the first confirmatory run so it cannot be fitted afterwards.

## What would change our mind

TODO: the observation that ends the thesis early.
"""


def makefile_text() -> str:
    # Tabs, not spaces: make recipes need a leading tab.
    return """# Hermetic scaffold: the runner is local, the tool is optional.
.PHONY: all run check

all: check

check:
\t@if command -v julian >/dev/null 2>&1; then julian check; \\
\telse echo "julian is not installed; run the manifest checks where it is"; fi

run:
\t@python run.py --class exploratory -- python -c "print('replace me with a script')"
"""


def gitignore_text() -> str:
    return """__pycache__/
*.py[cod]
.venv/
.pytest_cache/
*.tmp
.DS_Store
"""


RUN_PY = '''#!/usr/bin/env python3
"""Record one immutable run for this repository.

Copied by ``julian init``; never imported from julian. Standard library only, so
this file keeps working with julian uninstalled (PRD 2.1, 9).

    python run.py --class exploratory -- python experiments/first_look.py
    python run.py --class confirmatory --claim C1@rev1 --pin capture --tier proxy \\
        -- python experiments/test.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
CLASSES = ("exploratory", "confirmatory", "verification")
TIERS = ("proxy", "replicated", "direct")


def git(*args: str) -> str:
    try:
        done = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
        )
    except OSError:
        return ""
    if done.returncode != 0:
        return ""
    return done.stdout.strip()


def code_rev() -> str:
    return git("rev-parse", "--verify", "HEAD") or "unknown"


def tree_state() -> str:
    if not git("rev-parse", "--is-inside-work-tree"):
        return "unknown"
    return "dirty" if git("status", "--porcelain") else "clean"


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_digest(root: Path) -> str:
    """SHA-256 over sorted relative paths, sizes and contents; dir or file."""
    if not root.exists():
        return hashlib.sha256(b"").hexdigest()
    if root.is_file():
        return file_digest(root)
    digest = hashlib.sha256()
    for child in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(child.relative_to(root).as_posix().encode())
        digest.update(b"\\0")
        digest.update(file_digest(child).encode())
        digest.update(b"\\n")
    return digest.hexdigest()


def new_run_id() -> str:
    """``YYYYMMDDTHHMMSSZ-xxxx``: sortable, UTC, four random hex characters."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return stamp + "-" + secrets.token_hex(2)


def quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def quoted_list(values: list[str]) -> str:
    return "[" + ", ".join(quoted(v) for v in values) + "]"


def manifest_text(**fields: object) -> str:
    return (
        "# Immutable run record. `julian run record` indexes this file.\\n"
        f'id = {quoted(str(fields["id"]))}\\n'
        f'class = {quoted(str(fields["class"]))}\\n'
        f'claim = {quoted(str(fields["claim"]))}\\n'
        f'code_rev = {quoted(str(fields["code_rev"]))}\\n'
        f'tree = {quoted(str(fields["tree"]))}\\n'
        f'slice_sha256 = {quoted(str(fields["slice_sha256"]))}\\n'
        f'pins = {quoted_list(list(fields["pins"]))}\\n'
        f'tier = {quoted(str(fields["tier"]))}\\n'
        'ablations = []\\n'
        f'outputs_sha256 = {quoted(str(fields["outputs_sha256"]))}\\n'
        f'state = {quoted(str(fields["state"]))}\\n'
        f'verifies = {quoted(str(fields["verifies"]))}\\n'
        f'supersedes = {quoted(str(fields["supersedes"]))}\\n'
        f'why = {quoted(str(fields["why"]))}\\n'
    )


def fail(message: str) -> int:
    print("run.py: " + message, file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record one immutable run.")
    parser.add_argument("--class", dest="run_class", choices=CLASSES, default="exploratory")
    parser.add_argument("--claim", default="", help="C1@rev2; required for confirmatory runs")
    parser.add_argument("--pin", action="append", default=[], dest="pins")
    parser.add_argument("--tier", choices=TIERS, default="proxy")
    parser.add_argument("--slice", action="append", default=[], dest="slices",
                        help="Text or path defining the read slice (window/universe/filters/seed)")
    parser.add_argument("--outputs", default="outputs",
                        help="Output directory, relative to runs/<id>/ (default: outputs)")
    parser.add_argument("--verifies", default="", help="The confirmatory run a verification verifies")
    parser.add_argument("--supersedes", default="")
    parser.add_argument("--why", choices=("", "cosmetic", "bug"), default="")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        return fail("a command is required after --")

    if args.run_class == "confirmatory":
        if not args.claim:
            return fail("a confirmatory run must name a frozen claim revision (--claim C1@rev2)")
        state = tree_state()
        if state != "clean":
            return fail(
                "a confirmatory run needs a clean tree; the working tree is " + state
            )
    if args.run_class == "verification" and not args.verifies:
        return fail("a verification run must name exactly one source run (--verifies)")

    run_id = new_run_id()
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    outputs = run_dir / args.outputs

    slice_source = "\\n".join(args.slices) if args.slices else " ".join(command)
    slice_digest = hashlib.sha256(slice_source.encode()).hexdigest()

    try:
        completed = subprocess.run(command, cwd=ROOT)
        returncode = completed.returncode
    except FileNotFoundError:
        return fail("command not found: " + command[0])

    record = manifest_text(
        id=run_id,
        **{"class": args.run_class},
        claim=args.claim,
        code_rev=code_rev(),
        tree=tree_state(),
        slice_sha256=slice_digest,
        pins=args.pins,
        tier=args.tier,
        outputs_sha256=tree_digest(outputs),
        state="recorded" if returncode == 0 else "failed",
        verifies=args.verifies,
        supersedes=args.supersedes,
        why=args.why,
    )
    target = run_dir / "manifest.toml"
    # Path.write_text's newline= argument is Python 3.10+; a scaffolded research
    # repo may run this with the interpreter it already has, so open() is used
    # instead. Everything in this file must stay 3.8-compatible.
    with target.open("w", encoding="utf-8", newline="\\n") as handle:
        handle.write(record)
    print(target.relative_to(ROOT).as_posix())
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())
'''


def render(
    slug: str,
    title: str,
    host: str,
    res_id: str,
    data_repo: str = "",
    created: str = "",
    tool_version: str = __version__,
) -> dict[str, str]:
    """Return ``{relative path: text}`` for a new repository (PRD §2.1).

    Pure: no I/O, no clock, no ``julian`` import inside the rendered files. The
    same arguments always produce the same bytes; ``created`` defaults to today
    only because a caller that omits it has no other date to offer.
    """
    title = title or slug
    created = created or created_today()
    files = {
        "RESEARCH.toml": manifest_text(
            slug=slug,
            title=title,
            host=host,
            res_id=res_id,
            created=created,
            data_repo=data_repo,
            tool_version=tool_version,
        ),
        "README.md": readme_text(
            slug=slug, title=title, host=host, res_id=res_id, created=created
        ),
        "notes/thesis.md": thesis_text(
            slug=slug, title=title, res_id=res_id, created=created
        ),
        "notes/HANDOVER.md": handover_text(
            slug=slug, title=title, res_id=res_id, created=created
        ),
        "run.py": RUN_PY,
        "Makefile": makefile_text(),
        ".gitignore": gitignore_text(),
    }
    return files


def scaffold(
    *,
    slug: str,
    title: str,
    host: str,
    res_id: str,
    created: str,
    data_repo: str = "",
    tool_version: str = __version__,
) -> dict[str, str]:
    """Keyword form of :func:`render`, kept for callers that name every field."""
    return render(
        slug,
        title,
        host,
        res_id,
        data_repo=data_repo,
        created=created,
        tool_version=tool_version,
    )


# --- `julian new` ----------------------------------------------------------


def _id_prefix(kind: str) -> str:
    return {
        "claim": "C",
        "probe": "P",
        "run": "R",
        "dependency": "D",
        "finding": "F",
        "verdict": "V",
        "review": "RV",
        "release": "REL",
        "doc": "DOC",
    }[kind]


def initial_state(kind: str) -> str:
    """The state a new object starts in, read from ``model.LIFECYCLE``.

    The lifecycle is ordered, so its first key is the initial state; nothing
    here hard-codes a state name that the model could change.
    """
    states = LIFECYCLE.get(kind)
    if not states:
        raise ScaffoldError(f"{kind!r} has no lifecycle")
    return next(iter(states))


def next_kind_id(kind: str, used: Iterable[str]) -> str:
    """The next free id for a kind: ``C1``, ``C2`` … ``r1``, ``DOC1``."""
    prefix = _id_prefix(kind)
    numbers = []
    for value in used:
        match = re.fullmatch(re.escape(prefix) + r"(\d+)", value)
        if match:
            numbers.append(int(match.group(1)))
    number = (max(numbers) + 1) if numbers else 1
    return f"{prefix}{number}"


def used_ids(entries: Iterable[Mapping[str, Any]], kind: str) -> list[str]:
    """The ids already taken inside one manifest array (``data`` uses ``name``).

    ``[[requires]]`` carries no id in the PRD §8 shape (``kind``/``repo``/
    ``release``/``sha256``), so its position in the array is its id: D1, D2 …
    """
    if kind == "dependency":
        return [f"D{index}" for index in range(1, len(list(entries)) + 1)]
    key = "name" if kind == "pin" else "id"
    return [
        str(entry.get(key, ""))
        for entry in entries
        if isinstance(entry, Mapping) and entry.get(key)
    ]


def manifest_entry(
    kind: str,
    ident: str,
    *,
    title: str = "",
    created: str = "",
    name: str = "",
    dependency_kind: str = "release",
    revision: int = 1,
    supersedes: str = "",
    run: str = "",
    claim: str = "",
    tier: str = "",
    findings: Iterable[str] = (),
    outcome: str = "",
) -> str:
    """Render the TOML fragment ``new <kind>`` appends to ``RESEARCH.toml``."""
    title = title or "TODO"
    if kind == "claim":
        return f"""
[[claim]]
id = {_toml_str(ident)}
rev = {revision}
state = "draft"
statement = {_toml_str(title)}
falsifier = "TODO: the observation that would refute the statement."
decision = "TODO: the rule that decides accept / refute / inconclusive."
protocol = ""
anchor = ""
sha256 = ""
supersedes = {_toml_str(supersedes)}
"""
    if kind == "probe":
        return f"""
[[probe]]
id = {_toml_str(ident)}
subject = "thesis"
question = {_toml_str(title)}
state = "declared"
result = ""
evidence_sha256 = ""
"""
    if kind == "pin":
        pin_name = name or "TODO_name"
        return f"""
[[data]]
name = {_toml_str(pin_name)}
collection = false
sha256 = ""
bytes = 0
complete = false
gaps = []
fidelity = {_toml_str(title)}
formats = {{}}
parents = []
producer = ""
replicated = false
verified = false
remote = ""
"""
    if kind == "dependency":
        return f"""
[[requires]]
kind = {_toml_str(dependency_kind)}
repo = "TODO: github:owner/repo"
release = "TODO: r1"
sha256 = ""
"""
    if kind == "finding":
        return f"""
[[finding]]
id = {_toml_str(ident)}
run = {_toml_str(run or "TODO: run id")}
claim = {_toml_str(claim or "TODO: C1@rev1")}
state = "provisional"
tier = {_toml_str(tier or "proxy")}
statement = {_toml_str(title)}
ablations = []
sample = {{}}
exclusions = []
outputs = []
"""
    if kind == "verdict":
        cited = ", ".join(_toml_str(item) for item in findings)
        return f"""
[[verdict]]
id = {_toml_str(ident)}
claim = {_toml_str(claim or "TODO: C1@rev1")}
state = "proposed"
outcome = {_toml_str(outcome)}
tier = {_toml_str(tier or "proxy")}
establishes = {_toml_str(title)}
does_not_establish = "TODO: what the evidence cannot support."
findings = [{cited}]
"""
    if kind == "review":
        return f"""
[[review]]
id = {_toml_str(ident)}
subject = "TODO: claim, run or probe id"
severity = "error"
state = "open"
note = {_toml_str(title)}
"""
    raise ScaffoldError(f"{kind!r} is not a manifest kind")


def file_artifact(
    kind: str,
    ident: str,
    *,
    created: str,
    title: str = "",
    run_class: str = "exploratory",
) -> tuple[str, str]:
    """Return ``(relative path, text)`` for a kind that lives outside the manifest."""
    if kind == "run":
        path = f"runs/{ident}/manifest.toml"
        text = f"""# Run skeleton: `python run.py ...` writes a complete record; `julian run record` indexes it.
id = {_toml_str(ident)}
class = {_toml_str(run_class)}
claim = ""
code_rev = "unknown"
tree = "unknown"
slice_sha256 = ""
pins = []
tier = "proxy"
ablations = []
outputs_sha256 = ""
state = "recorded"
verifies = ""
supersedes = ""
why = ""
"""
        return path, text
    if kind == "doc":
        path = f"notes/{ident}-untitled.md"
        text = f"""# {ident} — {title or "untitled"}

<!-- Non-authoritative prose: the README is the only front page (PRD 7). -->
"""
        return path, text
    raise ScaffoldError(f"{kind!r} is not a file kind")


# --- `julian data init`: the dataset repository scaffold (S20) --------------

#: The header key every rendered ``MANIFEST.json`` carries: the study owns the
#: record and a dataset repository only mirrors it. Rendered first, because the
#: sentence exists to stop the file being read as a second declaration.
DATASET_SOURCE_OF_TRUTH = (
    "RESEARCH.toml in the study repository is the source of truth: this file is "
    "a template rendered by `julian data init`, and a change belongs in the study"
)

#: The comment every rendered dataset card carries, right under the metadata
#: block. `data init --refresh` recognises the directory it rendered by this
#: line, so a refresh never mistakes an operator's own README.md for a
#: scaffold; the sentence also tells the operator that the prose is julian's
#: and belongs in the study. An HTML comment, so the Hub renders no trace of it.
DATASET_CARD_MARKER = (
    "<!-- julian data init: generated file; it is re-rendered with "
    "`julian data init --refresh`, so change the study, never this prose -->"
)

#: The only paths beside ``data/<pin>/MANIFEST.json`` a refresh may rewrite.
#: ``COLUMNS.md`` is the operator's column dictionary and a member under
#: ``data/`` is a byte file: neither is ever julian's to overwrite (S20).
REFRESH_FILES = (".gitattributes", "README.md")

#: Rendered files that belong to the operator once written: ``--refresh``
#: skips them instead of re-rendering, and no flag ever overwrites them.
OPERATOR_FILES = ("COLUMNS.md",)

#: Compression suffixes stack onto the extension before them: a member named
#: ``bars.jsonl.gz`` has one member suffix (``.jsonl.gz``), not two formats.
_COMPOUND_SUFFIXES = frozenset({".gz", ".bz2", ".xz", ".zst", ".zip"})

#: What a pin name may be when it becomes one directory under ``data/``: a
#: single visible component, so a pin named ``../elsewhere`` cannot escape the
#: directory the operator named.
DATASET_DIR_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")


def _scaffold_text(value: Any) -> str:
    """A manifest scalar as the stripped string a template writes."""
    if value is None:
        return ""
    return str(value).strip()


def _scaffold_list(value: Any) -> list[str]:
    """A manifest list as stripped strings; a bare scalar counts as one entry."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    try:
        items = list(value)
    except TypeError:
        return [str(value).strip()]
    return [str(item).strip() for item in items if str(item).strip()]


def _scaffold_map(value: Any) -> dict[str, str]:
    """A manifest table as ``{key: stripped string}``, in file order."""
    if not hasattr(value, "items"):
        return {}
    return {str(key): str(item).strip() for key, item in value.items()}


def dataset_entries(document: Any) -> dict[str, Any]:
    """``{id: entry}`` for every ``[[dataset]]`` in manifest order (S16)."""
    entries = document.get("dataset") if hasattr(document, "get") else None
    index: dict[str, Any] = {}
    for entry in entries or ():
        if not hasattr(entry, "get"):
            continue
        ident = _scaffold_text(entry.get("id"))
        if ident and ident not in index:
            index[ident] = entry
    return index


def dataset_pin_entries(document: Any, dataset_id: str) -> list[Any]:
    """The ``[[data]]`` entries that name ``dataset_id``, in manifest order."""
    entries = document.get("data", []) if hasattr(document, "get") else []
    found: list[Any] = []
    for entry in entries or ():
        if not hasattr(entry, "get"):
            continue
        if _scaffold_text(entry.get("dataset")) == dataset_id:
            found.append(entry)
    return found


def pin_members(entry: Any) -> list[str]:
    """The member paths a pin records, in order; a recorded directory is not walked.

    A collection added by :mod:`julian.pins` records its members in ``paths``;
    a manifest written by hand records one ``path``. The scaffold has no dataset
    root to read — it is rendering a skeleton, not a checkout — so it names
    exactly what the study recorded and expands nothing.
    """
    explicit = entry.get("paths") if hasattr(entry, "get") else None
    if explicit:
        return _scaffold_list(explicit)
    recorded = _scaffold_text(entry.get("path") if hasattr(entry, "get") else "")
    return [recorded] if recorded else []


def member_suffix(member: str) -> str:
    """The suffix LFS tracks for ``member``: ``.parquet``, ``.jsonl.gz``, ``.zst``."""
    suffixes = Path(member).suffixes
    if not suffixes:
        return ""
    last = suffixes[-1].lower()
    if last in _COMPOUND_SUFFIXES and len(suffixes) >= 2:
        return (suffixes[-2] + suffixes[-1]).lower()
    return last


def lfs_patterns(members: Iterable[str]) -> list[str]:
    """One ``*<suffix>`` glob per member suffix actually present, sorted."""
    patterns = {f"*{suffix}" for suffix in map(member_suffix, members) if suffix}
    return sorted(patterns)


def gitattributes_text(members: Iterable[str]) -> str:
    """``.gitattributes``: the LFS filter line for each member suffix present.

    The patterns derive from the dataset's own pinned members, never from a
    list of formats julian would be guessing at. Nothing here runs git: this is
    a file, and ``git lfs install`` is printed as a next step by the CLI.
    """
    header = (
        "# LFS filters for the suffixes this dataset's pins record (S20).\n"
        "# `git lfs install` once per machine; this file only declares the patterns.\n"
    )
    patterns = lfs_patterns(members)
    if not patterns:
        return header + "# No pinned member is recorded, so no pattern is derived yet.\n"
    return header + "".join(
        f"{pattern} filter=lfs diff=lfs merge=lfs -text\n" for pattern in patterns
    )


def data_directory(name: str) -> str:
    """``data/<name>`` for a pin name, refusing a name that is not one segment."""
    if not DATASET_DIR_NAME.match(name or ""):
        raise ScaffoldError(
            f"pin name {name!r} cannot name a directory under data/: a directory "
            "name is letters, digits, '.', '_' and '-', and starts with a letter, "
            "a digit or '_'"
        )
    return f"data/{name}"


def _data_files(directory: str, members: Iterable[str]) -> list[str]:
    """The ``data_files`` globs for one pin: one per member suffix present."""
    patterns = lfs_patterns(members)
    if patterns:
        return [f"{directory}/{pattern}" for pattern in patterns]
    return [f"{directory}/**"]


def is_pin_manifest(path: str) -> bool:
    """True for the ``data/<pin>/MANIFEST.json`` path julian renders for a pin.

    One path component for the pin, so ``data/a/b/MANIFEST.json`` is not a
    render: a pin name is one directory name (``data_directory`` refuses more).
    """
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == "data" and parts[2] == "MANIFEST.json"


def refresh_files(files: Mapping[str, str]) -> dict[str, str]:
    """The part of a render a ``--refresh`` rewrites, and what it refuses to.

    A refresh re-renders only julian's own files — the dataset card, the LFS
    declarations and one ``MANIFEST.json`` per pin the study records now.
    ``COLUMNS.md`` is in the render but is the operator's column dictionary, so
    a refresh skips it; anything else that is neither generated-and-refreshable
    nor known to be the operator's is a refusal rather than a file to overwrite
    (S20: the write set is exactly ``README.md``, ``.gitattributes`` and
    ``data/<pin>/MANIFEST.json``).
    """
    writes: dict[str, str] = {}
    for path, text in files.items():
        if path in REFRESH_FILES or is_pin_manifest(path):
            writes[path] = text
        elif path in OPERATOR_FILES:
            continue
        else:
            raise ScaffoldError(
                f"refusing to refresh {path!r}: a refresh rewrites only"
                f" {', '.join(sorted(REFRESH_FILES))} and data/<pin>/MANIFEST.json;"
                f" the operator owns {', '.join(OPERATOR_FILES)} and every"
                " member under data/"
            )
    return writes


def study_tags(document: Any) -> list[str]:
    """Every string the study's ``[tags]`` table records (``attach``'s values)."""
    table = document.get("tags") if hasattr(document, "get") else None
    if not hasattr(table, "items"):
        return []
    values: list[str] = []
    for _, recorded in table.items():
        values.extend(_scaffold_list(recorded))
    return values


def dataset_card_text(
    *,
    title: str,
    slug: str,
    dataset_id: str,
    repo: str,
    revision: str,
    pins: Iterable[Mapping[str, Any]],
    tags: Iterable[str] | None = None,
) -> str:
    """``README.md``: the HuggingFace dataset card for the scaffold (S20).

    ``configs[]`` is one config per pin — the layout the scaffold writes, never
    a data contract julian would have to understand. The licence is the one fact
    a study does not record, so it is a template a human fills in. The metadata
    block is closed with a second ``---``: without it the Hub reads no card at
    all (``cardData: null``), which is what a live upload showed. No
    ``size_categories`` is emitted on purpose — the Hub's enum has no "unknown"
    value, and a bogus one invalidates the whole block; the operator is told the
    accepted values in the prose instead.
    """
    pins = list(pins)
    front = (
        "---\n"
        f"pretty_name: {json.dumps(title, ensure_ascii=False)}\n"
        "license: other\n"
        'license_name: "other"\n'
        "tags:\n"
        + "".join(f"  - {_yaml_tag(tag)}\n" for tag in _card_tags(slug, tags))
        + "configs:\n"
    )
    configs = ""
    for pin in pins:
        configs += f"  - config_name: {_yaml_tag(str(pin['name']))}\n    data_files:\n"
        configs += "".join(
            f"      - {json.dumps(pattern, ensure_ascii=False)}\n"
            for pattern in pin["data_files"]
        )

    where = f"at revision `{revision}`" if revision else "whose revision the study does not record"
    example = f"data/{pins[0]['name']}/<member>" if pins else "data/<pin>/<member>"
    rows = "".join(
        f"| {pin['name']} | {len(pin['members'])} | {pin['size']} | {pin['sha256'] or 'unrecorded'} |\n"
        for pin in pins
    )
    body = f"""
{DATASET_CARD_MARKER}

# {title} — dataset `{dataset_id}`

This repository holds the bytes the study `{slug}` pins for dataset `{dataset_id}` (`{repo}`
{where}). The study's `RESEARCH.toml` is the source of truth: this repository mirrors its pins
and defines none of them.

## Pins

| pin | members | bytes | sha256 |
|---|---|---|---|
{rows}
## Layout

julian writes one directory under `data/` per pin, each with a `MANIFEST.json` template
pre-filled from the study's record. `.gitattributes` in this repository already declares the LFS
filter for every member suffix the pins record, and `COLUMNS.md` is the column dictionary to fill
in.

The study's pin paths are relative to this repository's root, so a pin on this dataset spells the
whole path from here — `data/<pin>/<member>`, e.g. `{example}` — and `julian data adopt {dataset_id}
<path>` points at this directory, never at a subdirectory of it.

The card deliberately carries no `size_categories`: julian does not know the dataset's size class,
and the Hub accepts only its own values. Add one yourself once it is known — `n<1K`, `1K<n<10K`,
`10K<n<100K`, `100K<n<1M`, `1M<n<10M` or `n>10M`.

The licence is declared as `license: other` / `license_name: other` because a study does not record
one; the Hub requires a lowercase slug there, so replace `other` with your licence's slug
(`mit`, `apache-2.0`, …) before publishing.

## Next steps

1. `git lfs install` — install the LFS filters once on this machine. julian never runs git.
2. Move the pinned members into their `data/<pin>/` directories and fill `COLUMNS.md`.
3. Commit. The study records the revision it reads, so a change here is a new revision there.
"""
    return front + configs + "---\n" + body


def columns_text(*, dataset_id: str, pins: Iterable[Mapping[str, Any]]) -> str:
    """``COLUMNS.md``: the column dictionary template, one row per pin.

    julian records pins, bytes and digests; it does not own column semantics,
    so nothing here is read back by julian and every row is a TODO.
    """
    rows = "".join(
        f"| {pin['name']} | TODO | TODO | TODO | TODO |\n" for pin in pins
    )
    return f"""# Column dictionary — dataset `{dataset_id}`

One row per column the pins ship. julian records pins, bytes and digests; it does not own
column semantics, so every entry below is a template. The study's `RESEARCH.toml` stays the
source of truth for what the dataset is.

| pin | column | dtype | unit | description |
|---|---|---|---|---|
{rows}"""


def dataset_manifest_text(
    *,
    dataset_id: str,
    repo: str,
    revision: str,
    role: str,
    pin: str,
    path: str,
    collection: bool,
    sha256: str,
    size: int,
    complete: bool,
    gaps: Iterable[str],
    fidelity: str,
    formats: Mapping[str, str],
    members: Iterable[str],
) -> str:
    """``data/<pin>/MANIFEST.json``: the study's record for one pin, as a template.

    Every value is copied from the ``[[data]]`` entry — the digest is the pin's,
    not a per-member guess — and the header key says which file is
    authoritative. Indented JSON with a trailing newline, so a diff of a
    regenerated file is readable.
    """
    payload = {
        "source_of_truth": DATASET_SOURCE_OF_TRUTH,
        "dataset": dataset_id,
        "repo": repo,
        "revision": revision,
        "role": role,
        "pin": pin,
        "path": path,
        "collection": collection,
        "sha256": sha256,
        "bytes": size,
        "complete": complete,
        "gaps": list(gaps),
        "fidelity": fidelity,
        "formats": dict(formats),
        "members": list(members),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def dataset_init_files(document: Any, dataset_id: str) -> dict[str, str]:
    """Return ``{relative path: text}`` for a dataset repository scaffold (S20).

    Pure: it reads the manifest it is handed and nothing else — no clock, no
    filesystem, no machine fact — so the same study always renders the same
    bytes. The layout derives from the pins: one ``data/<pin>/`` directory each,
    ``configs[]`` one per pin, and the LFS patterns from the suffixes of the
    members those pins record.

    Raises :class:`ScaffoldError` for a dataset the manifest does not declare
    and for a dataset with no pins: a scaffold with nothing to mirror would be
    a second, empty record pretending to be one.
    """
    ident = (dataset_id or "").strip()
    declared = dataset_entries(document)
    if ident not in declared:
        listed = ", ".join(declared) if declared else "none"
        raise ScaffoldError(
            f"no [[dataset]] entry with id {ident!r} in RESEARCH.toml; declared: {listed}"
        )
    entry = declared[ident]
    pins = dataset_pin_entries(document, ident)
    if not pins:
        raise ScaffoldError(
            f"dataset {ident!r} has no [[data]] pins: nothing to derive a layout from"
        )

    slug = _scaffold_text(document.get("slug"))
    title = _scaffold_text(document.get("title")) or slug
    repo = _scaffold_text(entry.get("repo"))
    revision = _scaffold_text(entry.get("revision"))
    role = _scaffold_text(entry.get("role"))

    files: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    every_member: list[str] = []
    for pin_entry in pins:
        name = _scaffold_text(pin_entry.get("name"))
        directory = data_directory(name)
        members = pin_members(pin_entry)
        every_member.extend(members)
        try:
            size = int(pin_entry.get("bytes") or 0)
        except (TypeError, ValueError):
            size = 0
        sha256 = _scaffold_text(pin_entry.get("sha256"))
        files[f"{directory}/MANIFEST.json"] = dataset_manifest_text(
            dataset_id=ident,
            repo=repo,
            revision=revision,
            role=role,
            pin=name,
            path=_scaffold_text(pin_entry.get("path")),
            collection=bool(pin_entry.get("collection")),
            sha256=sha256,
            size=size,
            complete=bool(pin_entry.get("complete")),
            gaps=_scaffold_list(pin_entry.get("gaps")),
            fidelity=_scaffold_text(pin_entry.get("fidelity")),
            formats=_scaffold_map(pin_entry.get("formats")),
            members=members,
        )
        rows.append(
            {
                "name": name,
                "members": members,
                "size": size,
                "sha256": sha256,
                "data_files": _data_files(directory, members),
            }
        )

    files["README.md"] = dataset_card_text(
        title=title,
        slug=slug,
        dataset_id=ident,
        repo=repo,
        revision=revision,
        pins=rows,
        tags=study_tags(document),
    )
    files["COLUMNS.md"] = columns_text(dataset_id=ident, pins=rows)
    files[".gitattributes"] = gitattributes_text(every_member)
    return files


def created_today() -> str:
    return datetime.now(timezone.utc).date().isoformat()
