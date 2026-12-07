# Acceptance for 0.1.0 — PRD §13, item by item

Each row was run against the test node named in it; a row says PASS only because that node passed in the same run that produced this file. Item 16 has no node: it needs a real study, not a fixture.

| §13 | Verdict | What the item demands | Proof |
|---|---|---|---|
| 1 | PASS | init --host github, hf or both produces the same manifest except [host], and check exits 0 | `tests/test_init_new.py::test_host_modes_differ_only_in_host_and_card` |
| 2 | PASS | a frozen Claim edited afterwards is refused on the anchor | `tests/test_claims_probes.py::test_changed_body_for_a_frozen_revision_is_refused` |
| 3 | PASS | a confirmatory run from a dirty tree is refused | `tests/test_check_doctor.py::test_check_fails_on_a_confirmatory_run_from_a_dirty_tree` |
| 4 | PASS | changed pin bytes fail naming the pin and printing both fingerprints | `tests/test_use_cases_matrix.py::test_use_case[B1]` |
| 5 | PASS | invalidating a parent pin invalidates its descendants (the runs consume those) | `tests/test_pins.py::test_invalidation_cascades_to_child_and_grandchild` |
| 6 | PASS | a refuted probe invalidates the runs, Findings and Verdicts that depended on it | `tests/test_claims_probes.py::test_refuting_a_pin_probe_cascades_to_run_finding_and_verdict` |
| 7 | PASS | a Verdict above its weakest Finding's tier is refused | `tests/test_validate.py::test_verdict_above_its_weakest_finding_is_an_error` |
| 8 | PASS | a Finding over an exploratory run cannot be attested | `tests/test_validate.py::test_finding_over_an_exploratory_run_cannot_be_attested` |
| 9 | PASS | publish with a local-only Finding output is refused and names it | `tests/test_release_retire.py::test_publish_refuses_a_local_only_finding_output` |
| 10 | PASS | publish with the README at the wrong stage is refused and names the stage | `tests/test_release_retire.py::test_publish_refuses_a_readme_at_the_wrong_stage_naming_the_stage` |
| 11 | PASS | retire with one unreplicated pin is refused and names it | `tests/test_release_retire.py::test_retire_refuses_a_single_copy_pin_then_retires_once_it_is_durable` |
| 12 | PASS | a run manifest edited after its Release is detected by digest | `tests/test_release_retire.py::test_publish_refuses_a_drifted_run_manifest` |
| 13 | PASS | deleting the catalogue index and rebuilding reproduces it byte-for-byte | `tests/test_catalog.py::test_delete_and_rebuild_reproduces_the_index_byte_for_byte` |
| 14 | PASS | two repositories claiming one id are reported, neither authoritative | `tests/test_catalog.py::test_duplicate_id_is_reported_and_both_rows_render` |
| 15 | PASS | reopen restores an active Thesis with its history intact | `tests/test_release_retire.py::test_reopen_returns_a_retired_thesis_to_active_and_keeps_the_history` |
| 16 | NOT PROVEN | an agent given a card and the repository completes a confirmatory run and Findings table | the pilot study (card t_9108b2c3) |
| 17 | PASS | init refuses a product workspace and names the boundary | `tests/test_init_new.py::test_init_refuses_a_david_workspace` |
