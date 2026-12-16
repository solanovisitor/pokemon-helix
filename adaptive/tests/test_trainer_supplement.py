"""Actual supplement decoders/Lua/native getter contract, without emulation."""
from pathlib import Path
import importlib.util
import shutil
import struct
import subprocess
import tempfile
import unittest
from test_native_trainer_context import ring
from test_quest_program_service import BUILD,snapshot
from test_jev_snapshot import wire
from test_jev_replay import ring_wire
from companion.quest_program_service import decode_snapshot
from companion.native_trainer_context import trainer_context_from_snapshot
from companion.trainer_supplement import *
import test_dynamic_history_lua as lua_fixtures

ROOT=Path(__file__).resolve().parents[1]


def extras_wire(*,soul=2,training=None):
    raw=bytearray(268)
    available=(7 if soul else 6)|(0 if training is None else 8|(16 if training else 0))
    struct.pack_into('<12I',raw,0,2,0x31585448,1,268,1,123,10,99,soul,123,50,available)
    raw[48:64]=b's'*16;struct.pack_into('<HH',raw,64,77,5);struct.pack_into('<I',raw,264,2)
    return bytes(raw)


def supplement_wire(*,flags=7,soul=2):
    raw=bytearray(WIRE_SIZE)
    struct.pack_into('<8I',raw,0,0x31535854,1,WIRE_SIZE,1,1,100,flags,0)
    raw[32:48]=b's'*16
    if flags&1:raw[64:332]=extras_wire(soul=soul)
    if flags&2:raw[332:528]=bytes(wire())
    if flags&4:raw[528:2244]=ring_wire()
    return bytes(raw)


class SupplementTests(unittest.TestCase):
    def setUp(self):self.snapshot=decode_snapshot(snapshot(),BUILD,'isolated')
    def test_actual_soul_pc_coins_and_committed_replay_reach_public_packet(self):
        supplement=decode_supplement(supplement_wire(),self.snapshot,native_epoch=1)
        context=apply_supplement(trainer_context_from_snapshot(self.snapshot),supplement)
        self.assertEqual(context.inventory.coins,123)
        self.assertEqual(context.inventory.quantity(77),1)
        self.assertEqual(context.inventory.quantity(77,include_pc=True),6)
        self.assertEqual(context.declared_playstyle.value,'caring')
        self.assertFalse(context.declared_playstyle.is_genetic_inference)
        public=context.project()
        self.assertEqual(public['jev']['committed_replay'][0]['chosen_action_id'],'move:0')
        self.assertIsNone(public['jev']['state'])
        self.assertEqual(public['party'][0]['hp'],10)
        self.assertFalse(public['jev']['forecast_available'])
        self.assertNotIn('snapshot_wire_hex',str(public));self.assertNotIn('replay_ring_hex',str(public))
        self.assertNotIn('inventory.pc',context.unavailable_fields)
    def test_missing_torn_and_wrong_epoch_remain_unknown_or_rejected(self):
        absent=decode_supplement(supplement_wire(flags=0),self.snapshot,native_epoch=1)
        context=apply_supplement(trainer_context_from_snapshot(self.snapshot),absent)
        self.assertIsNone(context.jev);self.assertIsNone(context.declared_playstyle)
        self.assertIn('preferences',context.unavailable_domains)
        for offset in (16,32,64,64+264):
            raw=bytearray(supplement_wire());raw[offset]^=1
            with self.subTest(offset=offset),self.assertRaises(ValueError):decode_supplement(bytes(raw),self.snapshot,native_epoch=1)
        raw=bytearray(supplement_wire());raw[528]^=1
        unknown=decode_supplement(bytes(raw),self.snapshot,native_epoch=1)
        self.assertIn('jev.replay_unsupported',unknown.unavailable)
        self.assertFalse(unknown.jev.public()['committed_replay'])
    def test_all_declared_choices_stay_exact_without_invented_rankings(self):
        for soul,name in ((1,'curious'),(2,'caring'),(3,'unhurried')):
            ctx=apply_supplement(trainer_context_from_snapshot(self.snapshot),decode_supplement(supplement_wire(soul=soul),self.snapshot,native_epoch=1))
            self.assertEqual(ctx.declared_playstyle.value,name)
            self.assertEqual(ctx.preferences,())
        ctx=apply_supplement(trainer_context_from_snapshot(self.snapshot),decode_supplement(supplement_wire(soul=0),self.snapshot,native_epoch=1))
        self.assertIsNone(ctx.declared_playstyle)
    def test_exact_descriptor_required(self):
        verify_extras_descriptor(struct.pack('<12I',*EXTRAS_DESCRIPTOR))
        with self.assertRaises(ValueError):verify_extras_descriptor(bytes(48))

    def test_training_availability_requires_explicit_native_gate(self):
        for training in (None,False,True):
            raw=bytearray(supplement_wire());raw[64:332]=extras_wire(training=training)
            ctx=apply_supplement(trainer_context_from_snapshot(self.snapshot),decode_supplement(bytes(raw),self.snapshot,native_epoch=1))
            self.assertEqual('training_available' in ctx.progress.equipment,training is True)
            self.assertEqual('progress.training_eligibility' in ctx.unavailable_fields,training is None)

    def test_actual_r5_public_training_replay_accepts_only_committed_legal_records(self):
        from test_jev_r5 import training_wire
        raw=bytearray(supplement_wire());before=bytes(training_wire(turn=1))
        raw[332:528]=before
        replay=bytearray(ring_wire(outcome=0));replay[16:212]=before
        struct.pack_into('<I5H2B',replay,212,1,182,182,10,10,2,0,1)
        raw[528:]=replay
        context=apply_supplement(trainer_context_from_snapshot(self.snapshot),decode_supplement(bytes(raw),self.snapshot,native_epoch=1))
        public=context.project()['jev']
        self.assertEqual(public['committed_replay'][0]['chosen_action_id'],'move:3')
        self.assertIsNone(public['state'])
        self.assertFalse(public['forecast_available'])
        self.assertNotIn('protect_counter_raw',str(public))
        self.assertNotIn('opponent_next_action',str(public))
        replay[16+211]=0;raw[528:]=replay
        unsupported=decode_supplement(bytes(raw),self.snapshot,native_epoch=1)
        self.assertIn('jev.replay_unsupported',unsupported.unavailable)
        self.assertFalse(unsupported.jev.public()['committed_replay'])

    def test_six_party_sixteen_events_eight_replays_keep_dependency_budget(self):
        from companion.dynamic_history import decode_ring,observed_events
        from companion.native_trainer_context import NativeContextScope
        from game_agents.trainer_context import canonical
        context=trainer_context_from_snapshot(self.snapshot,scope=NativeContextScope(native_epoch=1),observed_at=1)
        values={name:getattr(context,name) for name in type(context).model_fields};member=context.party[0]
        values['party']=tuple(type(member).model_validate(member.model_dump()|{'slot':i,'individual_id':member.individual_id+str(i)}) for i in range(6))
        values['selected_companion']=type(context.selected_companion)(individual_id=member.individual_id+'0',location='party')
        values['recent_events']=observed_events(decode_ring(ring(last=40,kinds=(2,)*16)),context.provenance)
        values['unavailable_domains']=('jev','preferences')
        context=TrainerGameContext.model_validate(values)
        raw=bytearray(supplement_wire());raw[528:]=ring_wire(serial=8,count=8)
        context=apply_supplement(context,decode_supplement(bytes(raw),self.snapshot,native_epoch=1))
        payload=context.project(required_items=(77,88))
        self.assertLessEqual(len(canonical(payload).encode()),16384)
        self.assertEqual(payload['inventory']['dependencies'],[{'item_id':77,'quantity':1},{'item_id':88,'quantity':0}])
        self.assertEqual(len(payload['party']),6)
        self.assertGreater(payload['projection_omissions']['older_replay_events'],0)


class SupplementLuaTests(unittest.TestCase):
    # Inherit only emulator setup; parent behavior remains checked in its suite.
    def setUp(self):
        lua_fixtures.DynamicHistoryLuaTests.setUp(self);self.lua.execute('dynamicHistoryStop()')
        mem=self.lua.globals().mem
        for address,raw in ((0x02005000,extras_wire()),(0x02005200,bytes(wire())),(0x02005400,ring_wire())):
            for i,b in enumerate(raw):mem[address+i]=b
        from companion.jev_snapshot import DESCRIPTOR
        for address,values in ((0x08002000,EXTRAS_DESCRIPTOR),(0x08002100,DESCRIPTOR),(0x08002200,(0x3152564A,1,1716,212,8,16,1712,196))):
            for i,b in enumerate(struct.pack('<'+str(len(values))+'I',*values)):mem[address+i]=b
        self.lua.execute('TRAINER_SUPPLEMENT_CONFIG={extras=0x02005000,extras_descriptor=0x08002000,jev=0x02005200,jev_descriptor=0x08002100,replay=0x02005400,replay_descriptor=0x08002200,history_ring=0x02003000,rom_crc32="01020304"}')
        self.lua.execute((ROOT/'bridge/trainer_supplement.lua').read_text())
    def test_exact_public_packet_without_writes_sockets_or_inference(self):
        self.lua.globals().historyHex=ring().hex()
        self.lua.execute('frames(14);packet=trainerSupplementContext(1,historyHex);assert(#packet==4488);assert(#writes==0);assert(connects==1)')
        supplement=decode_supplement(bytes.fromhex(self.lua.globals().packet),decode_snapshot(snapshot(),BUILD,'isolated'),native_epoch=1)
        self.assertEqual(supplement.extras.soul,2)
        self.assertEqual(len(supplement.jev.public()['committed_replay']),1)
    def test_torn_replay_not_used_and_changed_epoch_cannot_reuse_cached_packet(self):
        self.lua.globals().historyHex=ring().hex()
        self.lua.execute('frames(4);put32(0x02005400,3);frames(14);packet=trainerSupplementContext(1,historyHex)')
        supplement=decode_supplement(bytes.fromhex(self.lua.globals().packet),decode_snapshot(snapshot(),BUILD,'isolated'),native_epoch=1)
        self.assertFalse(supplement.jev.public()['committed_replay'])
        self.lua.execute('put32(0x02003018,2);assert(trainerSupplementContext(1,historyHex)==nil)')

class ExtrasNativeTests(unittest.TestCase):
    def test_actual_native_capture_calls_validated_getters_and_reads_all_pc_slots(self):
        cc=shutil.which('cc')
        if not cc:self.skipTest('C compiler unavailable')
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory)
            (d/'global.h').write_text('''#ifndef GLOBAL_H\n#define GLOBAL_H\n#include <stdint.h>\n#include <string.h>\ntypedef uint32_t u32;typedef uint32_t bool32;typedef uint16_t u16;typedef uint8_t u8;\n#define EWRAM_DATA\n#define PC_ITEMS_COUNT 50\n#define STATIC_ASSERT(x,n) _Static_assert(x,#n)\nstruct ItemSlot{u16 itemId,quantity;};struct SaveBlock1{struct ItemSlot pcItems[50];};extern struct SaveBlock1 *gSaveBlock1Ptr;struct Main{u32 vblankCounter1;};extern struct Main gMain;\n#endif\n''')
            (d/'coins.h').write_text('u16 GetCoins(void);\n')
            (d/'main.h').write_text('/* Main is declared in the bounded test global.h. */\n')
            (d/'helix_genesis.h').write_text('u16 HelixGenesisSoul(void);\n')
            (d/'harness.c').write_text('''#include "helix_trainer_extras.h"\n#include <assert.h>\nstruct SaveBlock1 storage,*gSaveBlock1Ptr=&storage;struct Main gMain={99};u32 HelixDynamicTrainingAvailable(void){return 1;}u16 GetCoins(void){return 123;}u16 HelixGenesisSoul(void){return 2;}int main(void){u8 id[16]={1};storage.pcItems[49].itemId=77;storage.pcItems[49].quantity=5;HelixTrainerExtrasCapture(3,1234,9,id);assert(gHelixTrainerExtras.snapshotSequence==3);assert(gHelixTrainerExtras.soul==2);assert(gHelixTrainerExtras.coins==123);assert(gHelixTrainerExtras.pc[49].quantity==5);assert(gHelixTrainerExtras.publication==gHelixTrainerExtras.publicationEnd);assert(gHelixTrainerExtras.available==31);return 0;}\n''')
            subprocess.run([cc,'-std=gnu11','-Wall','-Wextra','-Werror','-I',str(d),'-I',str(ROOT/'gameplay/native'),
                str(ROOT/'gameplay/native/helix_trainer_extras.c'),str(d/'harness.c'),'-o',str(d/'test')],check=True,capture_output=True)
            subprocess.run([str(d/'test')],check=True,capture_output=True)


if __name__=='__main__':unittest.main()
