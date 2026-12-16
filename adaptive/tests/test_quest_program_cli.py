"""Real -m process identity/SQLite/SDK transport regression; no paid provider."""
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from test_quest_program_service import BUILD,snapshot
from companion.quest_program_service import validate_payload

ROOT=Path(__file__).resolve().parents[1]


class QualificationCliTests(unittest.TestCase):
    def test_actual_director_cli_respects_build_mask_and_native_training_unknown_false_true(self):
        from test_native_trainer_context import ring
        from test_trainer_supplement import supplement_wire,extras_wire
        for mask in (510,1022):
            with self.subTest(mask=mask),tempfile.TemporaryDirectory() as directory:
                temp=Path(directory)
                manifest=temp/'build.json'
                manifest.write_text(json.dumps({'rom_sha256':BUILD,'helix_dynamic_capabilities':mask}))
                with socket.socket() as reserved:
                    reserved.bind(('127.0.0.1',0));port=reserved.getsockname()[1]
                with (temp/'service.log').open('w+') as log:
                    process=subprocess.Popen([sys.executable,'-m','companion.quest_program_service',
                        '--candidate-build',str(manifest),'--director-qualification','--store',str(temp/'programs.sqlite'),
                        '--port',str(port)],cwd=ROOT,stdout=log,stderr=log)
                    try:
                        connection=None;deadline=time.monotonic()+10
                        while time.monotonic()<deadline and process.poll() is None:
                            try:connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                            except OSError:time.sleep(.02)
                        self.assertIsNotNone(connection,'Director CLI did not start')
                        with connection:
                            connection.settimeout(10)
                            reader=connection.makefile('rb')
                            raw=bytearray(snapshot());struct.pack_into('<II',raw,28,2,5)
                            struct.pack_into('<3I',raw,60,71,0,1)
                            for training in (None,False,True):
                                with self.subTest(mask=mask,training=training):
                                    supplement=bytearray(supplement_wire(flags=1))
                                    supplement[64:332]=extras_wire(training=training)
                                    branch='training-'+str(training)
                                    request=f'HDY1|REQ|1|en|{branch}|0|{raw.hex()}|cli-session|{ring().hex()}|{supplement.hex()}\n'.encode()
                                    connection.sendall(request);response=reader.readline()
                                    self.assertTrue(response.startswith(b'HDY1|PROGRAM|1|'),response[:120])
                                    payload=bytes.fromhex(response.decode().strip().split('|')[4])
                                    metadata=validate_payload(payload,capabilities=mask)
                                    caps={payload[81+16*i] for i in range(metadata['node_count'])}
                                    self.assertEqual(9 in caps,mask==1022 and training is True)
                                    # A duplicate request uses the immutable cache on this same real process.
                                    connection.sendall(request);self.assertEqual(reader.readline(),response)
                            reader.close()
                    finally:
                        process.terminate()
                        try:process.wait(timeout=5)
                        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                        log.seek(0);self.assertNotIn('decoded_native_snapshot_required',log.read())

    def test_actual_module_cli_decodes_context_and_rehydrates_over_one_socket(self):
        for source in ('--fixture-qualification','--sdk-fixture-qualification','--director-qualification'):
            with self.subTest(source=source),tempfile.TemporaryDirectory() as directory:
                temp=Path(directory)
                manifest=temp/'build.json';manifest.write_text(json.dumps({'rom_sha256':BUILD}))
                with socket.socket() as reserved:
                    reserved.bind(('127.0.0.1',0));port=reserved.getsockname()[1]
                with (temp/'service.log').open('w+') as log:
                    process=subprocess.Popen([sys.executable,'-m','companion.quest_program_service',
                        '--candidate-build',str(manifest),source,'--store',str(temp/'programs.sqlite'),
                        '--port',str(port)],cwd=ROOT,stdout=log,stderr=log)
                    try:
                        connection=None;deadline=time.monotonic()+10
                        while time.monotonic()<deadline and process.poll() is None:
                            try:connection=socket.create_connection(('127.0.0.1',port),timeout=.2);break
                            except OSError:time.sleep(.02)
                        self.assertIsNotNone(connection,'CLI did not start')
                        with connection:
                            connection.settimeout(10)
                            reader=connection.makefile('rb')
                            raw=bytearray(snapshot());struct.pack_into('<II',raw,28,75,2);struct.pack_into('<I',raw,76,0xB3)
                            responses=[]
                            for _ in range(2):
                                connection.sendall(f'HDY1|REQ|1|en|isolated|0|{raw.hex()}\n'.encode())
                                response=reader.readline();responses.append(response)
                                self.assertTrue(response.startswith(b'HDY1|PROGRAM|1|'),response[:100])
                            self.assertEqual(responses[0],responses[1])
                            reader.close()
                    finally:
                        process.terminate()
                        try:process.wait(timeout=5)
                        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                        log.seek(0)
                        contents=log.read()
                        self.assertNotIn('decoded_native_snapshot_required',contents)


if __name__=='__main__':unittest.main()
