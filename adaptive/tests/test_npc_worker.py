import asyncio
from pathlib import Path
import tempfile
import threading
import unittest

from companion.npc_worker import NpcWorker, NpcWorkerError, RuntimeResources, fixture_model, shared_runtime_factory
from game_agents.npc_personality import PersonalityCatalog
from game_agents.player_context import snapshot_for_event
from game_agents.schemas import GameEvent

NOW=1790000000


def event(sequence=1):
    return GameEvent(kind="npc_dialogue",save_id="fixture",session="a"*32+"-0",epoch=1,sequence=sequence,
                     rom={"motivation":1,"quest":1})


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_client_created_used_closed_on_one_owned_thread(self):
        calls=[]
        class Runtime:
            def invoke(self,e,s):
                calls.append(("invoke",threading.get_ident()));return "ok"
            def close(self): calls.append(("close",threading.get_ident()))
        def factory():
            calls.append(("create",threading.get_ident()))
            return RuntimeResources(Runtime(),lambda:calls.append(("client",threading.get_ident())))
        worker=NpcWorker(factory)
        self.assertEqual(await worker.invoke(event(),None),"ok")
        await worker.close();await worker.close()
        self.assertEqual([a for a,_ in calls],["create","invoke","close","client"])
        self.assertEqual(len({b for _,b in calls}),1)
        self.assertNotEqual(calls[0][1],threading.get_ident())
        with self.assertRaisesRegex(NpcWorkerError,"closed"):
            await worker.invoke(event(2),None)

    async def test_timeout_keeps_lease_and_unknown_event_never_retries(self):
        entered,release=threading.Event(),threading.Event()
        calls=[]
        class Runtime:
            def invoke(self,e,s):
                calls.append(e.sequence);entered.set();release.wait(2);return "late"
            def close(self): calls.append("closed")
        worker=NpcWorker(Runtime)
        try:
            with self.assertRaises(TimeoutError):
                await worker.invoke(event(),None,timeout=.02)
            self.assertTrue(entered.is_set())
            with self.assertRaisesRegex(NpcWorkerError,"busy"):
                await worker.invoke(event(2),None)
            with self.assertRaisesRegex(NpcWorkerError,"unknown"):
                await worker.invoke(event(),None)
            closing=asyncio.create_task(worker.close())
            await asyncio.sleep(.01)
            self.assertFalse(closing.done())
            release.set();await closing
            self.assertEqual(calls,[1,"closed"])
        finally:
            release.set();await worker.close()

    async def test_cancelled_wait_does_not_cancel_running_provider_or_double_close(self):
        entered,release=threading.Event(),threading.Event()
        calls=[]
        class Runtime:
            def invoke(self,e,s):
                calls.append(1);entered.set();release.wait(2);return "late"
            def close(self): calls.append(2)
        worker=NpcWorker(Runtime)
        task=asyncio.create_task(worker.invoke(event(),None))
        for _ in range(100):
            if entered.is_set(): break
            await asyncio.sleep(.001)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        with self.assertRaisesRegex(NpcWorkerError,"busy"):
            await worker.invoke(event(2),None)
        release.set();await worker.close()
        self.assertEqual(calls,[1,2])

    async def test_actual_shared_sdk_fixture_and_sqlite_survive_owned_thread_lifecycle(self):
        with tempfile.TemporaryDirectory() as root:
            catalog=PersonalityCatalog.create(Path(root)/"profiles.json",world_id="local-world",seed=4)
            e=event()
            snapshot=snapshot_for_event(e,branch_id="original",revision=1,observed_at=NOW,
                                       personality_profile=catalog.select(e.npc_id))
            worker=NpcWorker(shared_runtime_factory(Path(root)/"runtime",model_factory=fixture_model,
                model_id="fixture/helix-npc",personality_catalog=catalog,clock=lambda:NOW))
            try:
                result=await worker.invoke(e,snapshot)
                self.assertEqual(result["route"],"npc")
                self.assertEqual(await worker.invoke(e,snapshot),result)
            finally:
                await worker.close()

    async def test_factory_failure_is_not_retried(self):
        calls=[]
        def fail(): calls.append(1);raise ValueError("private provider body")
        worker=NpcWorker(fail)
        with self.assertRaisesRegex(NpcWorkerError,"dispatch_failed"):
            await worker.invoke(event(),None)
        with self.assertRaisesRegex(NpcWorkerError,"dispatch_failed"):
            await worker.invoke(event(2),None)
        with self.assertRaisesRegex(NpcWorkerError,"close_failed"):
            await worker.close()
        self.assertEqual(calls,[1])


if __name__ == "__main__":
    unittest.main()
