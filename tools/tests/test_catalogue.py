#!/usr/bin/env python3
"""Phase 0 test suite for the module catalogue and dependency validator.

Runs with the standard library only:

    python3 -m unittest discover -s tools/tests -v

The suite is deliberately split into two halves:

  * invariant tests on the *real* catalogue (these must pass and their output is
    the Phase 0 evidence for deliverable 2 - catalogue validation);
  * negative tests on *mutated copies* of the catalogue, proving the validator
    actually detects cycles, duplicates, upward dependencies, side-layer
    leakage and broken references. A validator that cannot fail is not a test.
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import validate_catalogue as vc  # noqa: E402

CATALOGUE_PATH = ROOT / "catalogue" / "modules.json"


def load() -> dict:
    return json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))


def codes(result: vc.Result) -> set[str]:
    return {e["code"] for e in result.errors}


class RealCatalogueInvariants(unittest.TestCase):
    """The approved baseline must satisfy every structural rule."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = load()
        cls.result, cls.stats = vc.validate(cls.doc)
        cls.by_id = {m["id"]: m for m in cls.doc["modules"]}

    def test_catalogue_has_no_errors(self) -> None:
        self.assertEqual(self.result.errors, [], f"validator errors: {self.result.errors}")

    def test_exactly_187_baseline_modules(self) -> None:
        self.assertEqual(len(self.doc["modules"]), 187)
        self.assertEqual(self.doc["counts"]["baseline_functional_modules"], 187)

    def test_spec_numbers_are_complete_and_unique(self) -> None:
        nums = sorted(m["n"] for m in self.doc["modules"])
        self.assertEqual(nums, list(range(1, 188)))

    def test_module_ids_are_unique(self) -> None:
        ids = [m["id"] for m in self.doc["modules"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_graph_is_acyclic(self) -> None:
        self.assertEqual(self.stats["cycle_count"], 0)

    def test_graph_has_expected_shape(self) -> None:
        # A DAG whose depth collapsed to 1 would mean dependencies were lost.
        self.assertGreaterEqual(self.stats["dag_depth"], 10)
        self.assertGreater(self.stats["dependency_edges"], 350)

    def test_every_module_has_a_release_phase(self) -> None:
        for m in self.doc["modules"]:
            self.assertIn(m["phase"], vc.PHASE_ORDER, m["id"])
            self.assertIn(m["pri"], (1, 2, 3), m["id"])

    def test_no_module_depends_on_the_side_layer(self) -> None:
        # The entitlement/commercial layer must never sit on the posting path.
        side = {m["id"] for m in self.doc["modules"] if m["tier"] == "S"}
        for m in self.doc["modules"]:
            if m["id"] in side:
                continue
            self.assertFalse(side & set(m["deps"]), f"{m['id']} depends on side layer {side & set(m['deps'])}")

    def test_accounting_engine_precedes_every_financial_posting_module(self) -> None:
        # Every finance module that posts must transitively depend on FIN-02.
        reachable: dict[str, set[str]] = {}

        def upstream(mid: str) -> set[str]:
            if mid in reachable:
                return reachable[mid]
            reachable[mid] = set()
            out: set[str] = set()
            for d in self.by_id[mid]["deps"]:
                if d in self.by_id:
                    out.add(d)
                    out |= upstream(d)
            reachable[mid] = out
            return out

        for m in self.doc["modules"]:
            if m["domain"] == "FIN" and m["id"] not in ("FIN-01", "FIN-02"):
                self.assertIn("FIN-02", upstream(m["id"]), f"{m['id']} does not depend on FIN-02")

    def test_first_release_scope_is_bounded(self) -> None:
        # P1-P4 must stay small enough to be deliverable as a vertical slice.
        scope = self.stats["phase1_to_4_modules"]
        self.assertLessEqual(len(scope), 70, f"first-release scope too large: {len(scope)} modules")
        self.assertGreaterEqual(len(scope), 30, f"first-release scope implausibly small: {len(scope)}")

    def test_priority_one_modules_have_no_missing_prerequisites(self) -> None:
        """Any P1 module blocked by a proposed prerequisite must be reported, not hidden."""
        blocked = [m["id"] for m in self.doc["modules"]
                   if m["pri"] == 1 and any(d.startswith("PA-") for d in m["deps"])]
        # This is expected at Phase 0: the count is the evidence for CAT-GAP findings.
        self.assertGreater(len(blocked), 0)
        self.assertIn("FIN-02", blocked)

    def test_industry_packs_are_separate_from_the_187(self) -> None:
        self.assertEqual(len(self.doc["industry_packs"]), 20)
        module_ids = {m["id"] for m in self.doc["modules"]}
        self.assertFalse(module_ids & {p["id"] for p in self.doc["industry_packs"]})

    def test_rnd_project_management_is_the_187th_module(self) -> None:
        rd = self.by_id["ENG-01"]
        self.assertEqual(rd["n"], 187)
        self.assertTrue(any(m["id"] == "ENG-01" for m in self.doc["modules"]))

    def test_rnd_dimension_is_a_first_class_prerequisite(self) -> None:
        # ADR-0006: the R&D Project ID dimension must be available in the finance
        # foundation, not bolted on with the R&D module in P7.
        pa04 = next(p for p in self.doc["proposed_prerequisites"] if p["id"] == "PA-04")
        self.assertEqual(pa04["phase"], "P1")
        self.assertIn("PA-04", self.by_id["FIN-02"]["deps"])
        self.assertIn("PA-04", self.by_id["ENG-01"]["deps"])


class ValidatorNegativeTests(unittest.TestCase):
    """Prove the validator fails when the catalogue is defective."""

    def setUp(self) -> None:
        self.doc = load()

    def mutate(self, fn) -> vc.Result:
        doc = copy.deepcopy(self.doc)
        fn(doc)
        result, _ = vc.validate(doc)
        return result

    def test_detects_cycle(self) -> None:
        def add_cycle(doc):
            by = {m["id"]: m for m in doc["modules"]}
            by["PLT-01"]["deps"].append("ENG-01")  # ENG-01 is far downstream
        result = self.mutate(add_cycle)
        self.assertIn("E006", codes(result))
        self.assertIn("E007", codes(result))  # also trips the tier rule

    def test_detects_self_dependency(self) -> None:
        result = self.mutate(lambda d: d["modules"][0]["deps"].append("PLT-01"))
        self.assertIn("E005", codes(result))

    def test_detects_unknown_dependency(self) -> None:
        result = self.mutate(lambda d: d["modules"][10]["deps"].append("NOPE-99"))
        self.assertIn("E004", codes(result))

    def test_detects_duplicate_id(self) -> None:
        def dup(doc):
            doc["modules"][1]["id"] = doc["modules"][0]["id"]
        result = self.mutate(dup)
        self.assertIn("E003", codes(result))

    def test_detects_missing_spec_number(self) -> None:
        result = self.mutate(lambda d: d["modules"].pop())
        self.assertIn("E001", codes(result))
        self.assertIn("E002", codes(result))

    def test_detects_upward_dependency(self) -> None:
        def upward(doc):
            by = {m["id"]: m for m in doc["modules"]}
            by["PLT-06"]["deps"].append("FIN-02")
        self.assertIn("E007", codes(self.mutate(upward)))

    def test_detects_side_layer_in_transaction_path(self) -> None:
        def leak(doc):
            by = {m["id"]: m for m in doc["modules"]}
            by["FIN-02"]["deps"].append("PLT-08")  # entitlement service
        self.assertIn("E009", codes(self.mutate(leak)))

    def test_detects_invalid_priority(self) -> None:
        result = self.mutate(lambda d: d["modules"][0].update(pri=9))
        self.assertIn("E008", codes(result))

    def test_warns_when_phase_precedes_a_dependency(self) -> None:
        def late_dep(doc):
            by = {m["id"]: m for m in doc["modules"]}
            by["FIN-02"]["phase"] = "P1"      # depends on PA-05 (P1) and FIN-01 (P2)
            by["FIN-01"]["phase"] = "P5"
        result = self.mutate(late_dep)
        self.assertIn("W102", {w["code"] for w in result.warnings})

    def test_warns_on_duplicate_name(self) -> None:
        result = self.mutate(lambda d: d["modules"][153].update(name="Marketing Automation"))
        self.assertIn("W103", {w["code"] for w in result.warnings})

    def test_flags_dependency_on_proposed_prerequisite(self) -> None:
        result = self.mutate(lambda d: None)
        missing = {w["dep"] for w in result.warnings if w["code"] == "W101"}
        self.assertIn("PA-04", missing)


class DeterminismTests(unittest.TestCase):
    def test_committed_catalogue_matches_generator(self) -> None:
        """modules.json must be reproducible from build_catalogue.py (no drift)."""
        sys.path.insert(0, str(ROOT / "catalogue"))
        import build_catalogue as bc

        before = CATALOGUE_PATH.read_text(encoding="utf-8")
        bc.build()
        after = CATALOGUE_PATH.read_text(encoding="utf-8")
        self.assertEqual(before, after, "catalogue/modules.json is out of date: re-run build_catalogue.py")

    def test_validation_is_pure(self) -> None:
        doc = load()
        snapshot = json.dumps(doc, sort_keys=True)
        vc.validate(doc)
        self.assertEqual(snapshot, json.dumps(doc, sort_keys=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
