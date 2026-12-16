"""Native-semantic counterfactual corpus; typed captures are fixtures, not ROM proof."""
from pathlib import Path
import struct
import tempfile
import unittest

from companion.native_trainer_context import NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_service import decode_snapshot
from game_agents.quest_program import structure_signature
from tests.test_quest_program_service import BUILD, snapshot
from tests.test_quest_program_director_backend import training_context


def native_case(*, seq, kind="hp", hp=10, pp=12, max_pp=35, founder=1, known_founder=True,
                station=None, place=None, flags=None, condition=0):
    raw = bytearray(snapshot(seq=seq))
    if kind == "lab":
        place = (2, 5) if place is None else place
        flags = 71 if flags is None else flags
        station = 0 if station is None else station
    else:
        place = (75, 2) if place is None else place
        flags = 0 if flags is None else flags
        station = (0xB3 if kind == "hp" else 0xB4) if station is None else station
    struct.pack_into("<II", raw, 7*4, *place)
    struct.pack_into("<I", raw, 14*4, founder)
    sample = int(flags not in {0, 0xffffffff} and not flags & 8)
    struct.pack_into("<5I", raw, 15*4, flags, condition, sample, 0, station)
    struct.pack_into("<I", raw, 22*4, 1 if known_founder and founder in {1, 3} else 0)
    struct.pack_into("<I", raw, 128+5*4, hp)
    struct.pack_into("<I", raw, 128+10*4, 1 | pp << 16)
    struct.pack_into("<I", raw, 128+19*4, max_pp)
    return decode_snapshot(bytes(raw), BUILD, "corpus")


PAIRS = (
    ("hp_need", {}, {"hp": 12}),
    ("pp_need", {"kind": "pp"}, {"kind": "pp", "pp": 35}),
    ("founder_fainted", {}, {"founder": 3, "hp": 0}),
    ("founder_boxed", {}, {"founder": 2}),
    ("founder_absent", {}, {"founder": 4}),
    ("founder_identity", {}, {"founder": 5, "known_founder": False}),
    ("installed_station", {"pp": 35}, {"pp": 35, "station": 0xB4}),
    ("actual_location", {}, {"place": (2, 1)}),
    ("field_evidence", {"kind": "lab"}, {"kind": "lab", "flags": 1}),
    ("sample_domain_unknown", {"kind": "lab"}, {"kind": "lab", "flags": 0xffffffff}),
    ("preliminary_record", {"kind": "lab", "flags": 7}, {"kind": "lab", "flags": 71}),
    ("controlled_result", {"kind": "lab", "flags": 79, "condition": 1}, {"kind": "lab", "flags": 79, "condition": 2}),
    ("sample_already_used", {"kind": "lab", "flags": 71}, {"kind": "lab", "flags": 79, "condition": 1}),
    ("installation_committed", {"kind": "lab", "flags": 79, "condition": 1}, {"kind": "lab", "flags": 95, "condition": 1}),
    ("actual_max_pp", {"kind": "pp", "pp": 35, "max_pp": 56}, {"kind": "pp", "pp": 35, "max_pp": 35}),
)


class NativeSemanticCorpusTests(unittest.TestCase):
    def test_sixteen_paired_captures_seven_graphs_and_three_native_consequence_classes(self):
        with tempfile.TemporaryDirectory() as directory:
            backend = director_qualification_backend(build_sha256=BUILD, state_dir=Path(directory), world_id="fixture", capability_mask=1022)
            signatures, classes, results = set(), set(), {}
            sequence = 0
            for name, first, second in PAIRS:
                paired = []
                for parameters in (first, second):
                    sequence += 1
                    captured = native_case(seq=sequence, **parameters)
                    context = trainer_context_from_snapshot(captured,
                        scope=NativeContextScope(world_id="fixture", session_id="corpus"), observed_at=1790000000)
                    try:
                        candidate = backend(captured, slot=0, language="en", trainer_context=context)
                    except ValueError as error:
                        self.assertIn(str(error), {"no_feasible_candidate", "companion_unavailable", "prepared_sample_unavailable"})
                        paired.append(None)
                    else:
                        program, _ = backend.archive.lookup(candidate.records.program_sha256)
                        signature = structure_signature(program)
                        signatures.add(signature)
                        classes.update(n.outcome for n in program.nodes if n.op == "end")
                        paired.append(signature)
                results[name] = paired
                self.assertNotEqual(*paired, name)
            captured = native_case(seq=sequence+1, kind="lab", flags=0)
            scope = NativeContextScope(world_id="fixture", session_id="corpus")
            candidate = backend(captured, slot=0, language="en", trainer_context=training_context(captured, scope))
            program, _ = backend.archive.lookup(candidate.records.program_sha256)
            signatures.add(structure_signature(program))
            classes.update(n.outcome for n in program.nodes if n.op == "end")
            unavailable = native_case(seq=sequence+2, kind="lab", flags=0)
            with self.assertRaisesRegex(ValueError, "no_feasible_candidate"):
                backend(unavailable, slot=0, language="en", trainer_context=training_context(unavailable, scope, available=False))
            results["native_training_eligibility"] = [candidate.records.program_sha256, None]
            self.assertGreaterEqual(len(signatures), 7)
            self.assertEqual(classes, {"installation", "care", "training"})
            self.assertEqual(len(results), 16)


if __name__ == "__main__":
    unittest.main()
