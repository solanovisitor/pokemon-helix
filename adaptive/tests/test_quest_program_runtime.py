from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from companion.dynamic_history import decode_ring, observed_events
from companion.native_trainer_context import NativeContextScope, trainer_context_from_snapshot
from companion.quest_program_director_backend import director_qualification_backend
from companion.quest_program_runtime import ControllerOfferRuntime
from companion.quest_program_service import decode_snapshot, wrap_records
from tests.test_quest_program_director_backend import lab_wire, ring
from tests.test_quest_program_service import BUILD


class ControllerRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.scope = NativeContextScope(world_id="fixture", session_id="runtime", native_epoch=1)

    def context(self, snapshot, *, day=20000):
        return trainer_context_from_snapshot(snapshot, scope=self.scope, observed_at=day * 86400)

    def test_native_events_queue_without_model_and_daily_dispatch_is_idempotent(self):
        backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.path, world_id="fixture")
        captured = decode_snapshot(lab_wire(), BUILD, "isolated")
        context = self.context(captured)
        initial = backend(captured, slot=0, language="en", trainer_context=context)
        self.assertEqual([j[:2] for j in backend.runtime.jobs(context)], [("daily", "published"), ("requested", "published")])
        calls = backend.offline_model._calls
        # An actual decoded native event queues work; it does not dispatch on a frame/history callback.
        observed = decode_ring(ring(epoch=1, mutation=2, serial=1, instance=b"i" * 16))
        observed = replace(observed, store_id=captured.storage.store_id,
                           events=(replace(observed.events[0], kind=4),))
        backend.record_history(captured.storage, observed, captured.branch_id, session_id="runtime")
        backend.record_history(captured.storage, observed, captured.branch_id, session_id="runtime")
        self.assertEqual(backend.offline_model._calls, calls)
        self.assertEqual([j[:2] for j in backend.runtime.jobs(context)].count(("event", "queued")), 1)
        # Same request is exact replay, including frozen novelty inputs.
        self.assertEqual(backend(captured, slot=0, language="en", trainer_context=context), initial)
        self.assertEqual(backend.offline_model._calls, calls)
        self.assertEqual([j[:2] for j in backend.runtime.jobs(context)].count(("event", "queued")), 1)
        later = decode_snapshot(lab_wire(seq=2), BUILD, "isolated")
        next_context = self.context(later, day=20001)
        next_context = next_context.model_copy(update={"recent_events": observed_events(observed, next_context.provenance),
            "unavailable_domains": tuple(v for v in next_context.unavailable_domains if v != "events")})
        backend(later, slot=0, language="en", trainer_context=next_context)
        self.assertEqual([j[:2] for j in backend.runtime.jobs(context)].count(("daily", "published")), 2)
        self.assertEqual([j[:2] for j in backend.runtime.jobs(context)].count(("event", "published")), 1)
        # Scope changes cannot consume old-incarnation event jobs.
        other = context.model_copy(update={"provenance": context.provenance.model_copy(update={"native_epoch": 2})})
        self.assertEqual(backend.runtime.jobs(other), ())

    def test_native_goal_correction_persists_and_changes_only_future_offer_order(self):
        backend = director_qualification_backend(build_sha256=BUILD, state_dir=self.path, world_id="fixture")
        initial = decode_snapshot(lab_wire(), BUILD, "isolated")
        old = backend(initial, slot=0, language="en", trainer_context=self.context(initial))
        wire = wrap_records(old.records, serial=1, instance_id=b"p" * 16, program_revision=1)
        current = decode_snapshot(lab_wire(seq=2, active=wire), BUILD, "isolated")
        backend.successor(current, slot=0, language="en", trainer_context=self.context(current),
            package_sha256=old.records.program_sha256, checkpoint=0, committed_effect_mask=0, goal=2)
        restarted = director_qualification_backend(build_sha256=BUILD, state_dir=self.path, world_id="fixture")
        fresh = decode_snapshot(lab_wire(seq=3), BUILD, "isolated")
        proposal = restarted(fresh, slot=0, language="en", trainer_context=self.context(fresh))
        program, _ = restarted.archive.lookup(proposal.records.program_sha256)
        self.assertEqual(program.nodes[0].choices[0].label.en, "Change sensor")
        self.assertEqual(restarted.runtime.preference(self.context(fresh)), 2)
        self.assertEqual(restarted.archive.lookup(old.records.program_sha256)[0].nodes[0].choices[0].label.en, "Stable guide")
        active = wrap_records(proposal.records, serial=1, instance_id=b"q" * 16, program_revision=1)
        revised = decode_snapshot(lab_wire(seq=4, active=active), BUILD, "isolated")
        restarted.successor(revised, slot=0, language="en", trainer_context=self.context(revised),
            package_sha256=proposal.records.program_sha256, checkpoint=0, committed_effect_mask=0, goal=1)
        self.assertEqual(restarted.runtime.preference(self.context(revised)), 1)
        foreign = self.context(revised).model_copy(update={"provenance": self.context(revised).provenance.model_copy(update={"branch_id": "other"})})
        self.assertEqual(restarted.runtime.preference(foreign), 0)


if __name__ == "__main__":
    unittest.main()
