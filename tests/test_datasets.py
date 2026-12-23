"""Dataset separation (S16 declaration, S17 resolution): the second half.

Every test copies the conformance fixture, declares ``[[dataset]]`` entries in
the copy and drives the real code paths — :mod:`julian.pins`,
:mod:`julian.validate` and the CLI through :class:`click.testing.CliRunner`.
Nothing here touches the network: the offline paths are proved with a socket
guard, and a remote read is not part of this card.

The properties held down here are the card's acceptance criteria:

* each ``DS.*`` finding has one fixture that produces it by code, never by
  message text;
* the resolver answers in S17's order and never moves a byte;
* ``data status`` is offline and read-only, exits 0 for an absent dataset and
  names the ``data fetch`` command;
* ``check`` exits 0 with the bytes absent and 2 when a member is missing from a
  present dataset;
* local verification is first-class: an adopted checkout hashes every member,
  a corrupted byte is ``PIN.MISMATCH`` naming the member and the root, and no
  socket is opened.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import socket
import tomllib

import pytest
import tomlkit
from click.testing import CliRunner

from julian import manifest, pins, validate
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"
HEX = "a" * 64

#: The declared dataset most tests use; its revision is a commit-looking id so
#: the materialised cache is keyed the way S17 requires.
DATASET = """

[[dataset]]
id = "raw"
repo = "hf:gamagambogam/res-marbles-towhee"
role = "captured"
revision = "3f9c1ab"
visibility = "public"
"""

#: The pin in that dataset: one single-file member, relative to the dataset root.
MEMBER = "tape/bars-1s.csv"
PAYLOAD = b"time,mid\n00:00:01,100.5\n00:00:02,100.75\n"


# --- helpers ---------------------------------------------------------------


def _study(tmp_path: pathlib.Path) -> pathlib.Path:
    """A writable copy of the conformance fixture."""
    root = tmp_path / "study"
    shutil.copytree(FIXTURE, root)
    return root


def _home(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """A throw-away data home: no test may read the operator's own."""
    home = tmp_path / "datahome"
    monkeypatch.setenv("JULIAN_DATA_HOME", str(home))
    return home


def _append(root: pathlib.Path, text: str) -> None:
    """Append a TOML fragment to the study manifest."""
    path = root / "RESEARCH.toml"
    current = path.read_text(encoding="utf-8")
    path.write_text(current.rstrip("\n") + "\n" + text, encoding="utf-8", newline="\n")


def _declare(root: pathlib.Path, **overrides: str) -> None:
    """Declare the ``raw`` dataset, applying ``overrides`` to one member."""
    fields = {
        "id": "raw",
        "repo": "hf:gamagambogam/res-marbles-towhee",
        "role": "captured",
        "revision": "3f9c1ab",
        "visibility": "public",
    }
    fields.update(overrides)
    lines = "\n[[dataset]]\n" + "".join(
        f'{key} = "{value}"\n' for key, value in fields.items()
    )
    _append(root, lines)


def _checkout(directory: pathlib.Path, member: str = MEMBER, payload: bytes = PAYLOAD):
    """Write one member into a dataset checkout."""
    target = directory / member
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return directory


def _add_dataset_pin(
    root: pathlib.Path, checkout: pathlib.Path, name: str = "raw_5d", member: str = MEMBER
) -> str:
    """Record one pin on ``raw``, hashed at ``checkout``; return its sha256."""
    diagnostics = pins.add(
        root, name, [member], dataset="raw", data_root=checkout, fidelity="1 s bars"
    )
    assert diagnostics == [], diagnostics
    parsed = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    entry = next(item for item in parsed["data"] if item["name"] == name)
    assert entry["dataset"] == "raw"
    return entry["sha256"]


def _manifest(root: pathlib.Path) -> bytes:
    return (root / "RESEARCH.toml").read_bytes()


def _parsed(root: pathlib.Path) -> dict:
    return tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _declaration_codes(root: pathlib.Path) -> list[str]:
    """The ``DS.*`` codes for the study's declaration, sorted."""
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    return sorted(_codes(pins.declaration_findings(document)))


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _snapshot(root: pathlib.Path) -> dict[str, bytes]:
    """Every file under ``root`` by relative path, for a read-only assertion."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture()
def no_network(monkeypatch: pytest.MonkeyPatch):
    """Fail the test if any code path opens a socket."""

    def boom(*args, **kwargs):
        raise AssertionError("a socket was opened: S17 paths must stay offline")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


# --- S16: the declaration through the existing registries ------------------


def test_dataset_entry_is_a_registered_array_of_tables() -> None:
    assert manifest.ENTRY_REQUIRED["dataset"] == (
        "id",
        "repo",
        "role",
        "revision",
        "visibility",
    )
    assert manifest.ENTRY_ID_KEY["dataset"] == "id"


def test_a_declared_dataset_validates_clean() -> None:
    text = (
        pathlib.Path(FIXTURE, "RESEARCH.toml").read_text(encoding="utf-8") + DATASET
    )
    assert manifest.validate_shape(tomlkit.parse(text)) == []


def test_a_declared_dataset_still_requires_every_key() -> None:
    broken = DATASET.replace('repo = "hf:gamagambogam/res-marbles-towhee"\n', "")
    text = pathlib.Path(FIXTURE, "RESEARCH.toml").read_text(encoding="utf-8") + broken
    codes = _codes(manifest.validate_shape(tomlkit.parse(text)))
    assert "MANIFEST.MISSING" in codes


def test_an_empty_revision_is_a_warning_not_a_shape_error(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root, revision="")
    document, _ = manifest.load(root / "RESEARCH.toml")
    shape = _codes(manifest.validate_shape(document))
    assert "MANIFEST.MISSING" not in shape
    assert "DS.REVISION_UNRECORDED" in _declaration_codes(root)


def test_two_datasets_each_read_by_a_pin_are_readable(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root)
    _declare(root, id="ref", repo="hf:other/ref-set", role="reference", revision="9ab12cd")
    first = _checkout(tmp_path / "raw-checkout")
    second = _checkout(tmp_path / "ref-checkout", member="ref/x.csv")
    _add_dataset_pin(root, first, name="raw_5d")
    assert (
        pins.add(
            root,
            "ref_set",
            ["ref/x.csv"],
            dataset="ref",
            data_root=second,
        )
        == []
    )

    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == []
    assert manifest.validate_shape(document) == []
    index = pins.declaration_index(document)
    assert set(index) == {"raw", "ref"}
    assert pins.dataset_of(pins._known(document, "raw_5d")) == "raw"
    assert pins.dataset_of(pins._known(document, "ref_set")) == "ref"
    assert pins.dataset_of(pins._known(document, "tape_raw")) == pins.SELF


# --- S16: one fixture per DS.* finding -------------------------------------


def test_ds_role_names_an_unknown_role(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root, role="scrubbed")

    document, _ = manifest.load(root / "RESEARCH.toml")
    diagnostics = pins.declaration_findings(document)

    assert "DS.ROLE" in _codes(diagnostics)
    assert diagnostics[0].subject == "raw"


def test_ds_identity_refuses_a_path(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root, repo="/Users/kevin/data/raw")

    assert "DS.IDENTITY" in _declaration_codes(root)


def test_ds_identity_refuses_an_empty_identity(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root, repo="")

    codes = _declaration_codes(root)
    assert "DS.IDENTITY" in codes
    # The registered required-key check owns the emptiness too.
    document, _ = manifest.load(root / "RESEARCH.toml")
    assert "MANIFEST.MISSING" in _codes(manifest.validate_shape(document))


def test_ds_unknown_names_a_pin_on_an_undeclared_dataset(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _append(
        root,
        '\n[[data]]\nname = "ghost_pin"\ncollection = false\n'
        f'sha256 = "{HEX}"\nbytes = 1\ncomplete = true\nfidelity = ""\n'
        'replicated = false\nverified = false\nremote = ""\ndataset = "ghost"\n',
    )

    document, _ = manifest.load(root / "RESEARCH.toml")
    diagnostics = [
        diagnostic
        for diagnostic in pins.declaration_findings(document)
        if diagnostic.code == "DS.UNKNOWN"
    ]

    assert diagnostics and diagnostics[0].subject == "ghost_pin"
    assert "ghost" in diagnostics[0].hint


def test_ds_remote_derived_refuses_dataset_and_remote(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root)
    _append(
        root,
        '\n[[data]]\nname = "both_pin"\ncollection = false\n'
        f'sha256 = "{HEX}"\nbytes = 1\ncomplete = true\nfidelity = ""\n'
        'replicated = false\nverified = false\nremote = "hf:o/r/x"\ndataset = "raw"\n',
    )

    assert "DS.REMOTE_DERIVED" in _declaration_codes(root)


def test_ds_dup_id_uses_the_existing_duplicate_check(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root)
    _declare(root, repo="hf:other/second")

    document, _ = manifest.load(root / "RESEARCH.toml")
    diagnostics = manifest.validate_shape(document)

    assert _codes(diagnostics) == ["DS.DUP_ID"]
    assert diagnostics[0].is_error


def test_ds_revision_unrecorded_is_a_warning(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root, revision="")
    document, _ = manifest.load(root / "RESEARCH.toml")
    diagnostics = [
        diagnostic
        for diagnostic in pins.declaration_findings(document)
        if diagnostic.code == "DS.REVISION_UNRECORDED"
    ]

    assert diagnostics and not diagnostics[0].is_error


# --- S17: one resolver, four roots (plus adoption) -------------------------


def test_resolve_self_is_the_repository_root(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    resolved, kind, findings = pins.resolve(root, pins.SELF)

    assert resolved == root.resolve()
    assert kind == "self"
    assert findings == []


def test_resolve_absent_dataset_is_absent(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "elsewhere"))
    shutil.rmtree(tmp_path / "elsewhere")

    resolved, kind, findings = pins.resolve(root, "raw")

    assert resolved is None
    assert kind == pins.ABSENT
    assert findings == []


def test_resolve_finds_a_sibling_checkout(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "cached-for-the-pin"))
    shutil.rmtree(tmp_path / "cached-for-the-pin")
    sibling = _checkout(tmp_path / "res-marbles-towhee")

    resolved, kind, findings = pins.resolve(root, "raw")

    assert resolved == sibling.resolve()
    assert kind == "sibling"
    assert findings == []


def test_resolve_finds_the_materialised_cache(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    cache = _checkout(home / "datasets" / "gamagambogam" / "res-marbles-towhee" / "3f9c1ab")

    resolved, kind, _ = pins.resolve(root, "raw")

    assert resolved == cache.resolve()
    assert kind == "cache"


def test_resolve_never_keys_the_cache_by_a_label(tmp_path: pathlib.Path, monkeypatch) -> None:
    """A tag/branch name cannot resolve offline, so it is not used as a key."""
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root, revision="main")
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    _checkout(home / "datasets" / "gamagambogam" / "res-marbles-towhee" / "main")

    resolved, kind, _ = pins.resolve(root, "raw")

    assert resolved is None
    assert kind == pins.ABSENT


def test_adoption_wins_over_cache_and_sibling(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    _checkout(home / "datasets" / "gamagambogam" / "res-marbles-towhee" / "3f9c1ab")
    _checkout(tmp_path / "res-marbles-towhee")
    adopted = _checkout(tmp_path / "reviewer-clone")

    assert pins.adopt(root, "raw", adopted) == []
    resolved, kind, findings = pins.resolve(root, "raw")

    assert resolved == adopted.resolve()
    assert kind == "adopted"
    assert _codes(findings) == ["DS.MULTIPLE_ROOTS"]


def test_two_matching_roots_warn_and_name_the_winner(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    cache = _checkout(home / "datasets" / "gamagambogam" / "res-marbles-towhee" / "3f9c1ab")
    _checkout(tmp_path / "res-marbles-towhee")

    resolved, kind, findings = pins.resolve(root, "raw")

    assert resolved == cache.resolve()
    assert kind == "cache"
    assert _codes(findings) == ["DS.MULTIPLE_ROOTS"]
    assert str(cache.resolve()) in findings[0].hint


def test_an_explicit_data_root_fails_hard_and_never_falls_through(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    _checkout(tmp_path / "res-marbles-towhee")  # the sibling that would match

    resolved, kind, findings = pins.resolve(
        root, "raw", data_root=tmp_path / "does-not-exist"
    )

    assert resolved is None
    assert kind == "data-root"
    assert _codes(findings) == ["DS.DATA_ROOT"]
    assert findings[0].is_error


def test_an_explicit_data_root_wins(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    explicit = _checkout(tmp_path / "explicit")

    resolved, kind, findings = pins.resolve(root, "raw", data_root=explicit)

    assert resolved == explicit.resolve()
    assert kind == "data-root"
    assert findings == []


# --- adoption: resolution, not materialisation -----------------------------


def test_adopt_writes_the_data_home_and_not_the_manifest(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "reviewer-clone")
    before = _manifest(root)

    assert pins.adopt(root, "raw", checkout) == []

    assert _manifest(root) == before
    assert pins.adoptions(home) == {
        "hf:gamagambogam/res-marbles-towhee": checkout.resolve()
    }
    text = (home / "adopted.toml").read_text(encoding="utf-8")
    assert str(checkout.resolve()) in text
    assert "hf:gamagambogam/res-marbles-towhee" in text


def test_forget_removes_the_mapping_and_is_idempotent(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    pins.adopt(root, "raw", _checkout(tmp_path / "clone"))

    assert pins.forget(root, "raw") == []
    assert pins.adoptions(home) == {}
    assert pins.forget(root, "raw") == []


def test_adopt_refuses_an_unknown_dataset_or_a_missing_path(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)

    unknown = pins.adopt(root, "ghost", tmp_path)
    assert _codes(unknown) == ["DS.UNKNOWN"]
    missing = pins.adopt(root, "raw", tmp_path / "nope")
    assert _codes(missing) == ["DS.ADOPT"]


def test_the_data_home_never_reaches_the_manifest(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    pins.adopt(root, "raw", _checkout(tmp_path / "clone"))
    pins.forget(root, "raw")

    assert str(home) not in (root / "RESEARCH.toml").read_text(encoding="utf-8")


# --- pin add --dataset -----------------------------------------------------


def test_pin_add_hashes_at_the_dataset_root(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    pins.adopt(root, "raw", checkout)

    digest = _add_dataset_pin(root, checkout)

    assert digest == hashlib.sha256(PAYLOAD).hexdigest()
    # The bytes are not in the study, so a self-dataset verification would fail.
    assert not (root / MEMBER).exists()
    assert pins.verify(root, "raw_5d", dataset_root=checkout) == []


def test_pin_add_records_the_dataset_key_only_for_a_declared_dataset(
    tmp_path: pathlib.Path,
) -> None:
    root = _study(tmp_path)
    assert pins.add(root, "self_pin", ["data/tape_1s/bars-1s.csv"]) == []
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "clone"))

    parsed = _parsed(root)
    entries = {entry["name"]: entry for entry in parsed["data"]}
    assert "dataset" not in entries["self_pin"]
    assert entries["raw_5d"]["dataset"] == "raw"


def test_pin_add_defaults_to_the_dataset_pin_directory(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """S16's ``path = "data/raw_5d"`` and S20's one-directory-per-pin layout:
    a dataset pin needs no --path, and the directory is pinned file by file."""
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    (checkout / "data" / "raw_5d").mkdir(parents=True)
    (checkout / "data" / "raw_5d" / "a.csv").write_bytes(b"a\n")
    (checkout / "data" / "raw_5d" / "b.csv").write_bytes(b"b\n")
    pins.adopt(root, "raw", checkout)

    assert pins.add(root, "raw_5d", dataset="raw") == []

    entry = {item["name"]: item for item in _parsed(root)["data"]}["raw_5d"]
    assert entry["collection"] is True
    assert entry["paths"] == ["data/raw_5d/a.csv", "data/raw_5d/b.csv"]
    assert pins.verify(root, "raw_5d", dataset_root=checkout) == []


def test_a_directory_member_expands_to_the_same_members_members_reads(
    tmp_path: pathlib.Path,
) -> None:
    root = _study(tmp_path)
    assert pins.add(root, "directory_pin", ["data/tape_raw"]) == []

    parsed = {item["name"]: item for item in _parsed(root)["data"]}
    assert parsed["directory_pin"]["paths"] == list(
        ("data/tape_raw/part-000.csv", "data/tape_raw/part-001.csv")
    )
    assert parsed["directory_pin"]["sha256"] == parsed["tape_raw"]["sha256"]
    assert parsed["directory_pin"]["bytes"] == parsed["tape_raw"]["bytes"]


def test_pin_add_refuses_remote_with_a_dataset(tmp_path: pathlib.Path) -> None:
    root = _study(tmp_path)
    _declare(root)
    before = _manifest(root)

    diagnostics = pins.add(
        root,
        "both",
        [MEMBER],
        dataset="raw",
        data_root=_checkout(tmp_path / "clone"),
        remote="hf:o/r/x",
    )

    assert _codes(diagnostics) == ["DS.REMOTE_DERIVED"]
    assert _manifest(root) == before


def test_pin_add_refuses_an_unknown_or_absent_dataset(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    before = _manifest(root)

    unknown = pins.add(root, "p", [MEMBER], dataset="ghost")
    assert _codes(unknown) == ["DS.UNKNOWN"]
    assert _manifest(root) == before

    _declare(root)
    declared = _manifest(root)
    absent = pins.add(root, "p2", [MEMBER], dataset="raw")
    assert _codes(absent) == ["PIN.LOCAL_ABSENT"]
    assert "julian data fetch raw" in absent[0].hint
    assert _manifest(root) == declared


def test_cli_pin_add_dataset(tmp_path: pathlib.Path, monkeypatch) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    monkeypatch.chdir(root)
    runner = CliRunner()

    assert runner.invoke(main, ["data", "adopt", "raw", str(checkout)]).exit_code == 0
    added = runner.invoke(
        main, ["pin", "add", "raw_5d", "--path", MEMBER, "--dataset", "raw"]
    )
    assert added.exit_code == 0, _stderr(added)
    assert _parsed(root)["data"][-1]["dataset"] == "raw"

    refused = runner.invoke(
        main,
        [
            "pin",
            "add",
            "again",
            "--path",
            MEMBER,
            "--dataset",
            "raw",
            "--remote",
            "hf:o/r/x",
        ],
    )
    assert refused.exit_code == 2
    assert "DS.REMOTE_DERIVED" in _stderr(refused)


# --- data status -----------------------------------------------------------


def test_data_status_on_an_absent_dataset_exits_zero_and_names_fetch(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "status"])

    assert result.exit_code == 0, _stderr(result)
    assert "raw" in result.output
    assert "revision 3f9c1ab" in result.output
    assert "root: absent" in result.output
    assert "julian data fetch raw" in result.output
    assert "PIN.LOCAL_ABSENT" in result.output


def test_data_status_names_the_root_that_won(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "status", "--dataset", "raw"])

    assert result.exit_code == 0, _stderr(result)
    assert f"root: {checkout.resolve()} (adopted)" in result.output
    assert f"pin raw_5d: present" in result.output
    assert str(len(PAYLOAD)) in result.output


def test_data_status_is_read_only(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    before_study = _snapshot(root)
    home.mkdir(parents=True, exist_ok=True)
    before_home = _snapshot(home)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "status"])

    assert result.exit_code == 0, _stderr(result)
    assert _snapshot(root) == before_study
    assert _snapshot(home) == before_home


def test_data_status_exits_two_when_a_member_is_missing(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    (checkout / MEMBER).unlink()
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "status"])

    assert result.exit_code == 2
    assert "PIN.MISSING" in _stderr(result)
    assert "pin raw_5d: missing" in result.output


def test_data_status_json_reports_each_dataset(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "status", "--json"])

    assert result.exit_code == 0, _stderr(result)
    payload = json.loads(result.output)
    rows = {row["id"]: row for row in payload["datasets"]}
    assert set(rows) == {pins.SELF, "raw"}
    assert rows["raw"]["root"] == checkout.resolve().as_posix()
    assert rows["raw"]["pins"][0]["state"] == "present"
    assert rows["raw"]["kind"] == "adopted"


# --- check and the verb-graded severity ------------------------------------


def test_check_exits_zero_with_the_dataset_absent(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["check"])

    assert result.exit_code == 0, _stderr(result)
    assert "PIN.LOCAL_ABSENT" in result.output
    assert "1 pin(s) not re-hashed" in result.output


def test_check_json_carries_the_rehash_count(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["check", "--json"])

    assert result.exit_code == 0, _stderr(result)
    payload = json.loads(result.output)
    assert payload["not_rehashed"]["count"] == 1
    assert payload["not_rehashed"]["pins"] == ["raw_5d"]


def test_check_exits_two_when_a_present_dataset_lost_a_member(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    (checkout / MEMBER).unlink()
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["check"])

    assert result.exit_code == 2
    assert "PIN.MISSING" in _stderr(result)


def test_gate_grades_an_absent_dataset_as_an_error(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")

    facts, problems = validate.load_facts(root)
    assert facts is not None and problems == []
    blocking = validate.gate(facts, "release")

    absent = [diagnostic for diagnostic in blocking if diagnostic.code == "PIN.LOCAL_ABSENT"]
    assert absent and absent[0].is_error
    assert "julian data fetch raw" in absent[0].hint


def test_check_grades_the_same_fact_as_a_warning(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")

    diagnostics = validate.check(root)

    absent = [diagnostic for diagnostic in diagnostics if diagnostic.code == "PIN.LOCAL_ABSENT"]
    assert absent and not absent[0].is_error


def test_run_record_refuses_an_absent_dataset(tmp_path: pathlib.Path, monkeypatch, no_network) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    run_dir = root / "runs" / "R_DS_1"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.toml").write_text(
        'id = "R_DS_1"\nclass = "exploratory"\nclaim = ""\ncode_rev = "abc1234"\n'
        'tree = "clean"\nslice_sha256 = "' + HEX + '"\noutputs_sha256 = "' + HEX + '"\n'
        'state = "recorded"\npins = ["raw_5d"]\ntier = "proxy"\nablations = []\n',
        encoding="utf-8",
    )
    before = _snapshot(root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["run", "record", "R_DS_1"])

    assert result.exit_code == 2
    assert "PIN.LOCAL_ABSENT" in _stderr(result)
    assert "julian data fetch raw" in _stderr(result)
    assert _snapshot(root) == before


# --- local verification is first-class (S17) -------------------------------


def test_pin_verify_hashes_every_member_of_an_adopted_checkout(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["pin", "verify", "raw_5d"])

    assert result.exit_code == 0, _stderr(result)
    assert str(checkout.resolve()) in result.output


def test_a_corrupted_byte_names_the_member_and_the_root(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    pins.adopt(root, "raw", checkout)
    (checkout / MEMBER).write_bytes(b"corrupted\n")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["pin", "verify", "raw_5d"])

    assert result.exit_code == 2
    stderr = _stderr(result)
    assert "PIN.MISMATCH" in stderr
    assert MEMBER in stderr
    assert str(checkout.resolve()) in stderr


def test_pin_verify_errors_when_the_dataset_is_absent(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "temp"))
    shutil.rmtree(tmp_path / "temp")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["pin", "verify", "raw_5d"])

    assert result.exit_code == 2
    assert "PIN.LOCAL_ABSENT" in _stderr(result)


# --- the conformance fixture is still the back-compat proof ----------------


def test_the_conformance_fixture_still_validates_and_checks_clean(
    monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    monkeypatch.chdir(FIXTURE)

    document, problems = manifest.load(FIXTURE / "RESEARCH.toml")
    assert problems == []
    assert manifest.validate_shape(document) == []
    assert [diagnostic for diagnostic in validate.check(FIXTURE) if diagnostic.is_error] == []
    # No dataset is declared; nothing resolves anywhere but `self`.
    assert pins.declaration_index(document) == {}
    assert pins.dataset_of(pins._known(document, "tape_raw")) == pins.SELF


# --- dataset add: declaring a dataset without hand-editing the manifest ----


def _declare_cli(runner: CliRunner, *extra: str):
    return runner.invoke(
        main,
        [
            "dataset",
            "add",
            "raw",
            "--repo",
            "hf:gamagambogam/res-marbles-towhee",
            "--role",
            "captured",
            "--revision",
            "3f9c1ab",
            "--visibility",
            "private",
            *extra,
        ],
    )


def test_dataset_add_writes_the_declaration_and_the_study_checks_clean(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    monkeypatch.chdir(root)

    result = _declare_cli(CliRunner())

    assert result.exit_code == 0, _stderr(result)
    assert "raw declared in RESEARCH.toml" in result.output
    assert _parsed(root)["dataset"] == [
        {
            "id": "raw",
            "repo": "hf:gamagambogam/res-marbles-towhee",
            "role": "captured",
            "revision": "3f9c1ab",
            "visibility": "private",
        }
    ]
    assert [diagnostic for diagnostic in validate.check(root) if diagnostic.is_error] == []


def test_dataset_add_keeps_the_comments_it_did_not_write(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    monkeypatch.chdir(root)
    before = (root / "RESEARCH.toml").read_text(encoding="utf-8")

    assert _declare_cli(CliRunner()).exit_code == 0

    after = (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\n"))


def test_dataset_add_refuses_a_duplicate_id_and_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    before = _manifest(root)
    monkeypatch.chdir(root)

    result = _declare_cli(CliRunner())

    assert result.exit_code == 2
    assert "DS.DUP_ID" in _stderr(result)
    assert _manifest(root) == before


def test_dataset_add_refuses_the_reserved_self_id_and_a_malformed_id(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    before = _manifest(root)
    monkeypatch.chdir(root)
    runner = CliRunner()

    for ident in ("self", "Raw 5", "raw/one"):
        result = runner.invoke(
            main,
            [
                "dataset",
                "add",
                ident,
                "--repo",
                "hf:gamagambogam/res-marbles-towhee",
                "--role",
                "captured",
                "--revision",
                "3f9c1ab",
                "--visibility",
                "private",
            ],
        )
        assert result.exit_code == 2, (ident, result.output)
        assert "DS.DECLARE" in _stderr(result), ident

    assert _manifest(root) == before


def test_dataset_add_reports_an_invalid_role_and_identity_by_the_contract_codes(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)

    role = pins.declare(
        root,
        "raw",
        repo="hf:gamagambogam/res-marbles-towhee",
        role="scrubbed",
        revision="3f9c1ab",
        visibility="public",
    )
    assert _codes(role) == ["DS.ROLE"]

    absolute = pins.declare(
        root,
        "raw",
        repo=str(tmp_path),
        role="captured",
        revision="3f9c1ab",
        visibility="public",
    )
    assert _codes(absolute) == ["DS.IDENTITY"]
    assert _manifest(root) == (FIXTURE / "RESEARCH.toml").read_bytes()


def test_dataset_add_writes_an_empty_revision_with_the_contract_warning(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "dataset",
            "add",
            "raw",
            "--repo",
            "hf:gamagambogam/res-marbles-towhee",
            "--role",
            "captured",
            "--visibility",
            "public",
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    assert "DS.REVISION_UNRECORDED" in result.output
    assert _parsed(root)["dataset"][0]["revision"] == ""


def test_dataset_add_refuses_a_role_or_visibility_outside_the_enum(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    before = _manifest(root)
    monkeypatch.chdir(root)
    runner = CliRunner()

    for option, value in (("--role", "scrubbed"), ("--visibility", "internal")):
        argv = [
            "dataset",
            "add",
            "raw",
            "--repo",
            "hf:gamagambogam/res-marbles-towhee",
            "--role",
            "captured",
            "--revision",
            "3f9c1ab",
            "--visibility",
            "private",
        ]
        argv[argv.index(option) + 1] = value
        result = runner.invoke(main, argv)
        assert result.exit_code == 2, (option, result.output)

    assert _manifest(root) == before


def test_the_dataset_group_requires_a_subcommand(tmp_path: pathlib.Path) -> None:
    result = CliRunner().invoke(main, ["dataset"])

    assert result.exit_code == 2
    assert "a subcommand is required: add" in _stderr(result)


# --- data adopt: a directory that cannot satisfy the pins is a diagnostic ---


def test_adopt_refuses_a_directory_holding_none_of_the_pins_paths(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "clone"))
    wrong = tmp_path / "docs"
    wrong.mkdir()
    (wrong / "notes.md").write_text("not the dataset\n", encoding="utf-8")

    findings = pins.adopt(root, "raw", wrong)

    assert _codes(findings) == ["DS.ADOPT"]
    assert findings[0].is_error
    assert MEMBER in findings[0].hint
    assert pins.adoptions(home) == {}


def test_a_refused_adoption_keeps_the_mapping_it_had(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    good = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, good)
    assert pins.adopt(root, "raw", good) == []
    wrong = tmp_path / "elsewhere"
    wrong.mkdir()

    findings = pins.adopt(root, "raw", wrong)

    assert _codes(findings) == ["DS.ADOPT"]
    assert pins.adoptions(home) == {
        "hf:gamagambogam/res-marbles-towhee": good.resolve()
    }


def test_adopt_warns_when_the_directory_holds_only_some_of_the_members(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "temp")
    (checkout / "tape" / "bars-5m.csv").write_bytes(PAYLOAD)
    assert pins.add(
        root,
        "raw_5d",
        ["tape/bars-1s.csv", "tape/bars-5m.csv"],
        dataset="raw",
        data_root=checkout,
        fidelity="1 s and 5 m bars",
    ) == []
    partial = tmp_path / "partial-clone"
    (partial / "tape").mkdir(parents=True)
    (partial / "tape" / "bars-1s.csv").write_bytes(PAYLOAD)

    findings = pins.adopt(root, "raw", partial)

    assert _codes(findings) == ["DS.ADOPT"]
    assert not findings[0].is_error
    assert "tape/bars-5m.csv" in findings[0].hint
    assert pins.adoptions(home) == {
        "hf:gamagambogam/res-marbles-towhee": partial.resolve()
    }


def test_adopt_checks_nothing_until_the_dataset_records_a_pin(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    empty = tmp_path / "empty-clone"
    empty.mkdir()

    assert pins.adopt(root, "raw", empty) == []
    assert pins.adoptions(home) == {
        "hf:gamagambogam/res-marbles-towhee": empty.resolve()
    }


def test_data_adopt_refuses_an_unusable_root_with_exit_two(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    home = _home(tmp_path, monkeypatch)
    _declare(root)
    _add_dataset_pin(root, _checkout(tmp_path / "clone"))
    wrong = tmp_path / "docs"
    wrong.mkdir()
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "adopt", "raw", str(wrong)])

    assert result.exit_code == 2
    assert "DS.ADOPT" in _stderr(result)
    assert pins.adoptions(home) == {}


def test_data_adopt_records_a_usable_root_and_prints_the_warning(
    tmp_path: pathlib.Path, monkeypatch, no_network
) -> None:
    root = _study(tmp_path)
    _home(tmp_path, monkeypatch)
    _declare(root)
    checkout = _checkout(tmp_path / "clone")
    _add_dataset_pin(root, checkout)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["data", "adopt", "raw", str(checkout)])

    assert result.exit_code == 0, _stderr(result)
    assert "raw adopted at" in result.output
