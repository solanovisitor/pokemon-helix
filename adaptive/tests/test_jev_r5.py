"""v3 training contracts, pure public preferences and actual native C guards.

These fixtures do not establish Protect mechanics or playable ROM acceptance.
"""
from copy import deepcopy
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from companion import jev_r5_snapshot as snapshot
from companion.jev_r5_coach import make_request
from companion.jev_r5_policy import pressure_slot, pressure_scores, accuracy_setup_useful, opponent_slot, coach_slot
from companion.jev_r5_forecast import lookup
from companion.jev_field import decode_snapshot as decode_field
from companion.jev_snapshot import decode_snapshot as old_decode
from tests.test_jev_snapshot import wire, rehash
from tests.test_jev_catalog import catalog_wire
from tests.test_jev_field import wire as field_wire
from tests import test_jev_native_snapshot as observer
from tests import test_jev_tactics_native as tactics
from tests import test_jev_opponent_native as opponent

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'jev/r5/native'


def training_wire(founder=1, turn=0):
    raw = wire()
    raw[55] = 3
    raw[52] = raw[64 + 49] = founder
    raw[128 + 49] = 6
    struct.pack_into('<H', raw, 32, turn)
    struct.pack_into('<H', raw, 128, 1580)
    struct.pack_into('<4H', raw, 80, *snapshot.TRAINING_KITS[founder])
    struct.pack_into('<4H', raw, 144, *snapshot.TRAINING_OPPONENT['moves'])
    raw[100:103] = bytes((12, 15, 10) if founder == 1 else (12, 9, 10))
    raw[164:167] = bytes((12, 1, 10))
    raw[88:92] = bytes((35, 25, 30, 10))
    raw[152:156] = bytes((25, 30, 10, 10))
    rehash(raw)
    return raw


class TrainingContracts(unittest.TestCase):
    def test_explicit_policy_keeps_old_decoders_closed_and_old_contexts_identical(self):
        for original in (wire(), catalog_wire(4), catalog_wire(5)):
            self.assertEqual(snapshot.decode_snapshot(original), old_decode(original))
        for founder in (1, 2):
            raw = training_wire(founder)
            with self.assertRaises(ValueError): old_decode(raw)
            state = snapshot.decode_snapshot(raw)
            self.assertEqual(snapshot.public_projection(state)['knowledge_policy'], snapshot.TRAINING_KNOWLEDGE_POLICY)
            self.assertEqual(len(snapshot.legal_candidates(state)), 4)
        with self.assertRaises(ValueError): decode_field(field_wire(6, policy=3))

    def test_raw_engine_counter_history_and_no_hidden_choice(self):
        raw = training_wire()
        raw[115] = 255
        raw[127] = 1
        rehash(raw)
        state = snapshot.decode_snapshot(raw)
        state['rng'] = 123
        state['battlers'][1]['chosen_move'] = 182
        public = snapshot.public_projection(state)
        self.assertEqual(public['self']['protect_counter_raw'], 255)
        self.assertTrue(public['self']['last_resulting_was_protect'])
        self.assertEqual(public['rng'], 'unknown')
        self.assertNotIn('chosen_move', public['opponent'])
        raw[127] = 2; rehash(raw)
        with self.assertRaises(ValueError): snapshot.decode_snapshot(raw)

    def test_wrong_kit_identity_types_ability_duration_or_policy_refused(self):
        for offset, value in ((177, 5), (144, 33), (80, 93), (170, 36), (164, 3), (124, 2), (100, 21), (55, 2)):
            raw = training_wire(); raw[offset] = value; rehash(raw)
            with self.subTest(offset=offset), self.assertRaises(ValueError): snapshot.decode_snapshot(raw)

    def test_pp_mask_counter_hash_and_forecast_refusal(self):
        raw = training_wire(); raw[91] = 0; raw[50] = raw[114] = 7; rehash(raw)
        state = snapshot.decode_snapshot(raw)
        self.assertEqual(len(snapshot.legal_candidates(state)), 3)
        digest = snapshot.public_state_hash(state)
        raw[115] = 1; rehash(raw)
        self.assertNotEqual(digest, snapshot.public_state_hash(snapshot.decode_snapshot(raw)))
        self.assertFalse(lookup(state)['available'])
        with self.assertRaises(ValueError): lookup(state, corpus={'old': 'r4'})

    def test_native_coach_request_uses_public_rhythm_and_engine_warning(self):
        for founder in (1, 2):
            state, request = make_request(training_wire(founder), build='a'*64, branch='r5', session='b'*32, adapter_epoch=1)
            self.assertEqual(coach_slot(state), 2)
            protect = next(c for c in request.candidates if c.facts['move_id'] == 182)
            self.assertEqual(protect.facts['priority'], 4)
            self.assertIn('may fail', protect.explanation_en)
            state = snapshot.decode_snapshot(training_wire(founder, 1))
            self.assertEqual(coach_slot(state), 3)
            state['battlers'][0]['last_resulting_was_protect'] = True
            self.assertIn(coach_slot(state), (0, 1))


class PublicPolicy(unittest.TestCase):
    def test_illuminate_blocks_control_objective_but_does_not_ban_mud_damage(self):
        state = snapshot.decode_snapshot(training_wire(turn=1))
        player, brisa = state['battlers']
        self.assertFalse(accuracy_setup_useful(player))
        self.assertNotEqual(opponent_slot(state), 2)
        player['types'] = [9, 14, 10]
        self.assertEqual(opponent_slot(state), 2)  # Ground damages a doubly weak target.
        self.assertFalse(accuracy_setup_useful(player))
        player['ability'] = 0
        self.assertTrue(accuracy_setup_useful(player))
        player['types'][0] = 3
        self.assertFalse(accuracy_setup_useful(player))
        player['types'] = [1, 1, 10]; player['stages'][6] = 5
        self.assertFalse(accuracy_setup_useful(player))

    def test_stages_types_legal_slots_and_public_rhythm_change_choices(self):
        state = snapshot.decode_snapshot(training_wire(turn=1))
        player, brisa = state['battlers']
        brisa['types'] = [12, 12, 10]
        player['types'] = [1, 1, 10]
        self.assertEqual(pressure_slot(brisa, player, 15), 0)
        brisa['stages'][4] = 0
        self.assertEqual(pressure_slot(brisa, player, 15), 1)
        player['stages'][2] = 12
        self.assertEqual(pressure_slot(brisa, player, 15), 0)
        brisa['pp'][0] = 0
        self.assertEqual(pressure_slot(brisa, player, 14), 1)
        state['turn'] = 0
        self.assertEqual(opponent_slot(state), 3)
        brisa['pp'][3] = 0; state['opponent_legal_mask'] = 6
        self.assertNotEqual(opponent_slot(state), 3)

    def test_every_choice_is_legal_without_editing_public_state(self):
        for founder in (1, 2):
            for turn in range(4):
                for mask in range(1, 16):
                    state = snapshot.decode_snapshot(training_wire(founder, turn))
                    state['opponent_legal_mask'] = mask
                    for slot in range(4):
                        if not mask & 1 << slot: state['battlers'][1]['pp'][slot] = 0
                    before = deepcopy(state)
                    choice = opponent_slot(state)
                    self.assertTrue(mask & 1 << choice)
                    self.assertEqual(before, state)

    def test_matchup_rows_come_from_pinned_engine(self):
        from companion.jev_r5_policy import TYPE_ROWS
        source = (ROOT / 'game/src/data/types_info.h').read_text()
        for name, ident in (('NORMAL', 1), ('WATER', 12), ('GROUND', 5)):
            row = re.search(r'\[TYPE_' + name + r'\]\s*=\s*\{([^}]+)\}', source).group(1)
            values = tuple(2 if item.strip() == '______' else round(float(re.search(r'X\(([^)]+)\)', item).group(1)) * 2)
                           for item in row.split(',') if item.strip())
            self.assertEqual(TYPE_ROWS[ident], values)


NATIVE_MAIN = r'''
u16 gLastResultingMoves[4];
static bool32 trainingActive;
bool32 HelixTrainingIsActive(void) { return trainingActive; }
u16 HelixTrainingOpponentIdentity(void) {return trainingActive?6:0;}
bool32 HelixExpansionBattleIsActive(void) { return FALSE; }
u16 HelixExpansionOpponentIdentity(void) {return 0;}
u16 HelixPractice_Style(void) {return HELIX_OPPONENT_TACTICAL;}
static u32 emitted,emittedTarget;
void BtlController_EmitTwoReturnValues(u32 a,u32 b,u32 c,u32 d) {(void)a;(void)b;(void)c;emitted++;emittedTarget=d>>8;}
static void TrainingSetup(u16 founder) {
 Fixture();practiceActive=TRUE;trainingActive=TRUE;
 gTrainer.opponentA=TRAINER_HELIX_PRACTICE;gHelixGenesisResolvedBattlers[0]=founder;
 gHelixGenesisResolvedBattlers[1]=0;
 const u16 own[4]={MOVE_TACKLE,MOVE_WATER_GUN,MOVE_HARDEN,MOVE_PROTECT};
 const u16 foe[4]={MOVE_WATER_GUN,MOVE_QUICK_ATTACK,MOVE_MUD_SLAP,MOVE_PROTECT};
 memcpy(gBattleMons[0].moves,own,sizeof(own));memcpy(gBattleMons[1].moves,foe,sizeof(foe));
 gBattleMons[0].types[0]=12;gBattleMons[0].types[1]=15;gBattleMons[0].types[2]=10;
 gBattleMons[1].species=1580;gBattleMons[1].types[0]=12;gBattleMons[1].types[1]=1;gBattleMons[1].types[2]=10;
 memset(gLastResultingMoves,0,sizeof(gLastResultingMoves));
 tick();assert(gHelixDecisionSnapshot.status==1&&gHelixDecisionSnapshot.knowledgePolicy==3);
}
static void TrainingChecks(void) {
 for(u16 founder=1;founder<=2;founder++) {
  TrainingSetup(founder);assert(HelixOpponentGetLegalMask(1)==15);
  assert(HelixOpponentSelectSlot(HELIX_OPPONENT_TACTICAL,15)==3);
  assert(HelixOpponentChooseMove(1)==HELIX_OPPONENT_EMITTED&&emittedTarget==1);
  Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.available&&gHelixTacticsView.selectedSlot==2);
  assert(strstr((const char*)printed,"BRISA: Protect"));Handle(B_BUTTON,1);
  gBattleResults.battleTurnCounter=1;tick();assert(HelixOpponentSelectSlot(HELIX_OPPONENT_TACTICAL,15)!=2);
  Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.available&&gHelixTacticsView.selectedSlot==3);Handle(B_BUTTON,1);
  gBattleMons[0].volatiles.consecutiveMoveUses=3;gLastResultingMoves[0]=MOVE_PROTECT;tick();
  assert(gHelixDecisionSnapshot.battlers[0].protectUses==3&&gHelixDecisionSnapshot.battlers[0].lastResultingWasProtect==1);
  Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.selectedSlot<2);Handle(B_BUTTON,1);
  gHelixForecastLease=(struct HelixForecastLease){33,44,1,HELIX_FORECAST_LEASE_MAGIC};
  assert(!HelixForecastBegin((const struct HelixDecisionSnapshot*)&gHelixDecisionSnapshot,0,0));
  gBattleMons[0].pp[3]=0;tick();assert(gHelixDecisionSnapshot.legalMask==7);
  gBattleMons[0].moves[2]=MOVE_GROWL;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_BAD_MOVE);
  TrainingSetup(founder);gBattleMons[0].volatiles.encoreTimer=1;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_VOLATILE);
  TrainingSetup(founder);trainingActive=FALSE;tick();assert(gHelixDecisionSnapshot.status==2);
 }
 trainingActive=FALSE;Fixture();tick();assert(gHelixDecisionSnapshot.knowledgePolicy==1&&gHelixDecisionSnapshot.status==1);
 gBattleMons[0].moves[0]=MOVE_PROTECT;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_BAD_MOVE);
}
int main(void) {TrainingChecks();return 0;}
'''


class NativeTraining(unittest.TestCase):
    def test_native_observer_policy_coach_and_forecast_guards(self):
        with tempfile.TemporaryDirectory(prefix='jev-r5-native-') as directory:
            tmp = Path(directory); (tmp/'constants').mkdir()
            declaration, _ = observer.volatile_cases()
            stub = re.sub(r'struct Volatiles \{[^}]+\};', declaration, observer.STUB)
            stub = stub.replace('u8 inBattle;', 'u8 inBattle;u16 newKeys;')
            stub = stub.replace('struct BattleStruct {', 'struct BattleStruct {u8 descriptionSubmenu;struct {u8 viewing;} zmove;')
            stub = stub.replace('#endif', tactics.UI_STUB + '\n#endif')
            stub += opponent.EXTRA_STUB
            stub += '\n#define MOVE_PROTECT 182\nextern u16 gLastResultingMoves[4];\n'
            (tmp/'global.h').write_text(stub)
            (tmp/'helix_tactical_training.h').write_text('bool32 HelixTrainingIsActive(void);\nu16 HelixTrainingOpponentIdentity(void);\n')
            (tmp/'helix_content_expansion.h').write_text('bool32 HelixExpansionBattleIsActive(void);\nu16 HelixExpansionOpponentIdentity(void);\n')
            for name in ('battle.h','battle_controllers.h','battle_setup.h','helix_genesis.h','constants/items.h','constants/trainers.h',
                         'battle_message.h','helix_preferences.h','main.h','menu.h','move.h','pokemon.h','string_util.h','text.h','window.h','constants/moves.h'):
                (tmp/name).write_text('#include "global.h"\n')
            ui = tactics.UI.split('int main(', 1)[0]
            ui = ui.replace('case 33:return', 'case 182:return (const u8*)"PROTECT";case 33:return')
            (tmp/'main.c').write_text(observer.HARNESS+'\n#include "helix_opponent.h"\n'+ui+NATIVE_MAIN)
            result = subprocess.run([shutil.which('clang'), '-std=gnu17','-Wall','-Wextra','-Werror','-Wno-unused-function','-O1',
                '-DHELIX_EXPANSION_CATALOG_ENABLED=1','-fsanitize=undefined','-fno-sanitize-recover=all','-I',str(tmp),'-I',str(NATIVE),'-I',str(ROOT/'jev/native'),
                str(tmp/'main.c'),*[str(NATIVE/name) for name in ('helix_decisions.c','helix_opponent.c','helix_tactics.c','helix_forecast.c','helix_tactical_policy.c')],'-o',str(tmp/'test')],
                text=True,capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            result = subprocess.run([str(tmp/'test')], text=True,capture_output=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
