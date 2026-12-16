import asyncio
import json
from pathlib import Path
import subprocess
import sys
import socket
import time
import tempfile
import unittest
from unittest.mock import patch

from companion.protocol import Request
from companion.server import Companion
from companion.settings import SettingsStore
from companion.shared_npc import SharedNpcDialogue
from game_agents.npc_personality import PersonalityCatalog


class SharedNpcTests(unittest.IsolatedAsyncioTestCase):
    def test_sigterm_closes_idle_client_and_drains_owned_worker(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            PersonalityCatalog.create(root/'catalog.json',world_id='local-world',seed=1)
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
            process=subprocess.Popen([sys.executable,'-m','companion','--port',str(port),
                '--npc-runtime','shared','--npc-personalities',str(root/'catalog.json'),
                '--memory-db',str(root/'memory.sqlite')],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
            try:
                deadline=time.monotonic()+15
                while True:
                    if process.poll() is not None:self.fail(process.stderr.read()[-500:])
                    try:
                        connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                    except OSError:
                        if time.monotonic()>deadline:self.fail('fixture service did not become ready')
                        time.sleep(.02)
                with connection:
                    # Keep an unfinished request open, as an idle emulator does.
                    connection.sendall(b'GBA1|REQ|')
                    time.sleep(.05)
                    process.terminate()
                    self.assertEqual(process.wait(timeout=3),0)
                    connection.settimeout(1)
                    self.assertEqual(connection.recv(64),b'')
            finally:
                if process.poll() is None:process.kill();process.wait(timeout=3)
                process.stderr.close()
    async def test_async_provider_receives_voice_text_without_generic_thread_pool(self):
        received=[]
        async def selected(request,utterance):
            received.append((request,utterance));return "Ready."
        service=Companion(lambda request:"wrong",async_provider=selected)
        request=Request("a"*32+"-1",1,1,1,1,1)
        with patch("companion.server.asyncio.to_thread",side_effect=AssertionError("generic worker forbidden")):
            self.assertEqual(await service.generate(request,lambda:True,"Inspect the water."),"Ready.")
        self.assertEqual(received,[(request,"Inspect the water.")])

    async def test_pt_profile_and_utterance_use_shared_runtime_with_explicit_limited_context(self):
        from genetics.trainer import TrainerStore
        from game_agents.player_context import inspect_human_message
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            settings=SettingsStore(root/"settings.json")
            catalog=PersonalityCatalog.create(root/"catalog.json",world_id="local-world",seed=9)
            trainer=TrainerStore(root/"trainer.sqlite3")
            profile=trainer.create({"display_name":"Lia","sharing":["display_name"]})
            trainer.close()
            captured=[]
            import companion.shared_npc as module
            original=module.fixture_model
            def model():
                result=original()
                old=result._generate
                def generate(messages,*args,**kwargs):
                    captured.append(inspect_human_message(messages[-1])["context"])
                    return old(messages,*args,**kwargs)
                object.__setattr__(result,"_generate",generate)
                return result
            with patch.object(module,"fixture_model",model):
                provider=SharedNpcDialogue(root/"runtime",personality_catalog=catalog,settings=settings,
                    save_id="fixture",language="pt-BR",trainer_db=root/"trainer.sqlite3",trainer_id=profile["trainer_id"])
                try:
                    text=await provider(Request("a"*32+"-1",1,1,2,1,1),"Quero observar a água.")
                    self.assertEqual(text,"Observe a água antes de escolher.")
                finally:
                    await provider.close()
            self.assertEqual(captured[0]["current_state"]["coverage"],"selected_legacy_event_fields")
            self.assertIn("inventory",captured[0]["current_state"]["unavailable_domains"])
            self.assertEqual(captured[0]["player"]["selected_facts"]["display_name"],"Lia")
            self.assertEqual(captured[0]["binding"]["language"],"pt-BR")

    def test_cli_refuses_shared_live_before_credentials_or_dispatch(self):
        result=subprocess.run([sys.executable,"-m","companion","--mode","openrouter","--npc-runtime","shared",
                               "--npc-personalities","/missing.json"],capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertIn("--npc-live-config",result.stderr)
        self.assertNotIn("Traceback",result.stderr)


if __name__ == "__main__":
    unittest.main()
