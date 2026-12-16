"""Eight-move public catalogue and production native guards; not engine evidence."""
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from companion.jev_coach import make_request
from companion.jev_field import decode_battle_tail, decode_snapshot as decode_field
from companion.jev_snapshot import (CATALOG_KNOWLEDGE_POLICY, MOVE_FACTS, OPTIONAL_OPPONENTS,
    decode_snapshot, legal_candidates, public_projection, public_state_hash)
from tests.test_jev_snapshot import wire, rehash
from tests.test_jev_field import wire as field_wire, battle as field_battle
from tests import test_jev_native_snapshot as observer
from tests import test_jev_tactics_native as tactics
from tests import test_jev_opponent_native as opponent

ROOT = Path(__file__).resolve().parents[1]


def catalog_wire(identity=4):
    raw = wire()
    raw[55] = 2
    raw[128 + 49] = identity
    struct.pack_into('<H', raw, 128, OPTIONAL_OPPONENTS[identity]['species'])
    struct.pack_into('<4H', raw, 144, *OPTIONAL_OPPONENTS[identity]['moves'])
    raw[164:167] = bytes(OPTIONAL_OPPONENTS[identity]['types'])
    rehash(raw)
    return raw


class CatalogueTests(unittest.TestCase):
    def test_exact_pinned_move_facts_priority_category_and_effect(self):
        self.assertEqual(set(MOVE_FACTS), {33, 45, 55, 93, 98, 106, 129, 189})
        self.assertEqual((MOVE_FACTS[98]['priority'], MOVE_FACTS[98]['power'], MOVE_FACTS[98]['category']), (1, 40, 'physical'))
        self.assertEqual((MOVE_FACTS[189]['type'], MOVE_FACTS[189]['power'], MOVE_FACTS[189]['category']), (5, 20, 'special'))
        source = (ROOT / 'game/src/data/moves_info.h').read_text()
        for name, move, priority in [('QUICK_ATTACK', 98, 1), ('MUD_SLAP', 189, 0)]:
            block = source.split('[MOVE_' + name + '] =', 1)[1].split('\n    [MOVE_', 1)[0]
            self.assertIn('.priority = ' + str(priority), block)
            self.assertIn('.power = ' + str(MOVE_FACTS[move]['power']), block)
            self.assertIn('.accuracy = 100', block)
        self.assertIn('.accuracy = 1,', source.split('[MOVE_MUD_SLAP] =', 1)[1].split('\n    [MOVE_', 1)[0])

    def test_policy_two_binds_two_exact_four_slot_opponents(self):
        for identity in (4, 5):
            state = decode_snapshot(catalog_wire(identity))
            public = public_projection(state)
            self.assertEqual(public['knowledge_policy'], CATALOG_KNOWLEDGE_POLICY)
            self.assertIn(OPTIONAL_OPPONENTS[identity]['name'], public['disclosure'])
            self.assertEqual(len(public['opponent']['moves']), 4)
            self.assertNotIn('personality', str(public))
            self.assertNotEqual(public_state_hash(state), public_state_hash(decode_snapshot(wire())))
        for offset, value in [(55, 1), (177, 3), (128, 0), (144, 55), (150, 182), (164, 0)]:
            raw = catalog_wire();raw[offset] = value;rehash(raw)
            with self.subTest(offset=offset), self.assertRaises(ValueError): decode_snapshot(raw)

    def test_later_turn_accuracy_stages_low_pp_and_unsupported_mechanics(self):
        raw = catalog_wire()
        raw[64 + 28 + 6] = 5
        raw[128 + 24 + 1] = 0
        raw[51] = raw[128 + 50] = 13
        struct.pack_into('<H', raw, 32, 2)
        struct.pack_into('<H', raw, 128 + 52, 189)
        rehash(raw)
        state = decode_snapshot(raw)
        self.assertEqual(state['battlers'][0]['stages'][6], 5)
        self.assertEqual(state['opponent_legal_mask'], 13)
        raw[128 + 24 + 1] = 1;rehash(raw)
        with self.assertRaises(ValueError):decode_snapshot(raw)
        for move in [182, 116, 115, 113, 50, 227]:
            raw = catalog_wire();struct.pack_into('<H', raw, 64 + 16, move);rehash(raw)
            with self.subTest(move=move), self.assertRaises(ValueError):decode_snapshot(raw)

    def test_legal_candidates_and_advice_disclose_priority_and_bounded_accuracy(self):
        raw = catalog_wire()
        struct.pack_into('<4H', raw, 64 + 16, 98, 189, 55, 106);rehash(raw)
        candidates = legal_candidates(decode_snapshot(raw))
        self.assertEqual([c['priority'] for c in candidates], [1, 0, 0, 0])
        _, request = make_request(raw, build='a'*64, branch='catalog', session='b'*32, adapter_epoch=1)
        self.assertEqual(request.candidates[0].facts['priority'], 1)
        self.assertEqual(request.candidates[1].facts['effect'], 'damage_and_lower_accuracy_one_stage_on_success')
        self.assertIn('immunity', request.candidates[1].explanation_en)

    def test_field_policy_two_requires_public_opponent_identity_and_kit(self):
        for identity in (4, 5):
            raw = bytearray(field_battle())
            struct.pack_into('<H', raw, 6, identity)
            struct.pack_into('<4H', raw, 40, *OPTIONAL_OPPONENTS[identity]['moves'])
            state = decode_field(field_wire(6, policy=2))
            public = decode_battle_tail(bytes(raw), state)
            self.assertEqual(public['knowledge_policy'], CATALOG_KNOWLEDGE_POLICY)
            self.assertEqual(public['opponent']['moves'][1]['priority'], 1)
            with self.assertRaises(ValueError):decode_battle_tail(bytes(raw), decode_field(field_wire(6)))
            raw[6] = 3
            with self.assertRaises(ValueError):decode_battle_tail(bytes(raw), state)
        with self.assertRaises(ValueError):decode_field(field_wire(1, policy=2))


NATIVE = r'''
static u16 HelixPractice_Style(void) { return HELIX_OPPONENT_TACTICAL; }
void BtlController_EmitTwoReturnValues(u32 a,u32 b,u32 c,u32 d) {(void)a;(void)b;(void)c;(void)d;assert(0);}
static void CatalogSetup(u16 identity) {
 Setup(1,0);practiceActive=TRUE;gTrainer.opponentA=TRAINER_HELIX_PRACTICE;
 expansionIdentity=identity;expansionAuthenticated=TRUE;gHelixGenesisResolvedBattlers[1]=0;
 const u16 first[4]={MOVE_TACKLE,MOVE_QUICK_ATTACK,MOVE_MUD_SLAP,MOVE_HARDEN};
 const u16 second[4]={MOVE_WATER_GUN,MOVE_QUICK_ATTACK,MOVE_MUD_SLAP,MOVE_SWIFT};
 memcpy(gBattleMons[1].moves,identity==4?first:second,sizeof(first));gBattleMons[1].species=identity==4?1579:1580;
 tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_READY);
 assert(gHelixDecisionSnapshot.knowledgePolicy==2&&gHelixDecisionSnapshot.battlers[1].resolved==identity);
 assert(gHelixGenesisResolvedBattlers[1]==0); // projection never edits original resolver
}
static void Catalog(void) {
 for(u16 identity=4;identity<=5;identity++) {
  CatalogSetup(identity);assert(HelixOpponentGetLegalMask(1)==15);
  assert(HelixOpponentSelectSlot(HELIX_OPPONENT_AGGRESSIVE,15)==1);
  assert(HelixOpponentSelectSlot(HELIX_OPPONENT_TACTICAL,15)==2);
  gBattleMons[0].statStages[STAT_ACC]=5;gBattleResults.battleTurnCounter=2;gBattleMons[1].pp[1]=0;
  tick();assert(gHelixDecisionSnapshot.status==1&&gHelixDecisionSnapshot.opponentLegalMask==13);
  assert(gHelixDecisionSnapshot.battlers[0].stages[STAT_ACC]==5);
  assert(HelixOpponentGetLegalMask(1)==13&&HelixOpponentSelectSlot(HELIX_OPPONENT_TACTICAL,13)!=2);
  externalAvailable=TRUE;Handle(SELECT_BUTTON,1);
  assert(externalRequest.policyVersion==2&&externalTail.reserved==identity);
  Handle(B_BUTTON,1);
  gHelixForecastLease=(struct HelixForecastLease){33,44,1,HELIX_FORECAST_LEASE_MAGIC};
  assert(HelixForecastBegin((const struct HelixDecisionSnapshot *)&gHelixDecisionSnapshot,0,0));HelixForecastCancel();
  expansionAuthenticated=FALSE;tick();assert(gHelixDecisionSnapshot.status==HELIX_DECISION_UNSUPPORTED);
  assert(!HelixOpponentGetLegalMask(1));Handle(SELECT_BUTTON,1);assert(!gHelixTacticsView.available);Handle(B_BUTTON,1);
 }
 CatalogSetup(4);gBattleMons[0].types[1]=TYPE_FLYING;
 assert(HelixOpponentSelectSlot(HELIX_OPPONENT_TACTICAL,15)!=2);
 for(u16 move=0;move<6;move++) {
  const u16 unsupported[6]={182,116,115,113,50,227};CatalogSetup(5);gBattleMons[1].moves[0]=unsupported[move];
  tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_BAD_MOVE);assert(!HelixOpponentGetLegalMask(1));
 }
 CatalogSetup(4);gBattleMons[0].statStages[STAT_ACC]=0;gBattleMons[1].pp[2]=1;tick();
 assert(gHelixDecisionSnapshot.status==1&&HelixOpponentGetLegalMask(1)==15);
 gBattleMons[1].pp[2]=0;tick();assert(gHelixDecisionSnapshot.opponentLegalMask==11);
 gBattleMons[1].volatiles.encoreTimer=1;tick();assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_VOLATILE);
}
#undef HelixDecisionsPublish
static void PublicationFrame(void) {
 for(u16 identity=4;identity<=5;identity++) {
  CatalogSetup(identity);expansionAdvance=3;expansionCalls=0;
  u32 before=gMain.vblankCounter1;
  // Model VBlank interrupts during the real owner/profile authentication.
  HelixDecisionsPublish(0,2);
  assert(expansionCalls==1&&gMain.vblankCounter1==before+3);
  assert(gHelixDecisionSnapshot.frame==gMain.vblankCounter1);
  expansionAdvance=0;externalAvailable=FALSE;
  Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.available);Handle(B_BUTTON,1);
  // The consumer's exact-frame freshness guard must remain strict.
  gMain.vblankCounter1++;Handle(SELECT_BUTTON,1);
  assert(!gHelixTacticsView.available);Handle(B_BUTTON,1);
  expansionAuthenticated=FALSE;HelixDecisionsPublish(0,2);
  assert(gHelixDecisionSnapshot.unsupported&HELIX_DECISION_BAD_INDIVIDUAL);
 }
}
int main(void) {Catalog();PublicationFrame();return 0;}
'''


class NativeCatalogueTests(unittest.TestCase):
    def test_authenticated_profiles_later_turn_masks_priority_styles_advice_and_forecast(self):
        with tempfile.TemporaryDirectory(prefix='jev-catalog-native-') as directory:
            tmp = Path(directory);(tmp/'constants').mkdir()
            declaration, _ = observer.volatile_cases()
            stub = re.sub(r'struct Volatiles \{[^}]+\};', declaration, observer.STUB)
            stub = stub.replace('u8 inBattle;', 'u8 inBattle;u16 newKeys;')
            stub = stub.replace('struct BattleStruct {', 'struct BattleStruct {u8 descriptionSubmenu;struct {u8 viewing;} zmove;')
            stub = stub.replace('#endif', tactics.UI_STUB + '\n#endif')
            stub += opponent.EXTRA_STUB.replace('u16 HelixPractice_Style(void);', 'static u16 HelixPractice_Style(void);')
            # Production opponent.c requires an external definition across units.
            stub = stub.replace('static u16 HelixPractice_Style(void);', 'u16 HelixPractice_Style(void);')
            (tmp/'global.h').write_text(stub)
            (tmp/'helix_content_expansion.h').write_text('bool32 HelixExpansionBattleIsActive(void);\nu16 HelixExpansionOpponentIdentity(void);\n')
            for name in ('battle.h','battle_controllers.h','battle_setup.h','helix_genesis.h','constants/items.h','constants/trainers.h',
                         'battle_message.h','helix_preferences.h','main.h','menu.h','move.h','pokemon.h','string_util.h','text.h','window.h','constants/moves.h'):
                (tmp/name).write_text('#include "global.h"\n')
            harness = observer.HARNESS.replace('static bool32 practiceActive;', '''static bool32 practiceActive,expansionAuthenticated;
static u16 expansionIdentity;
static u32 expansionAdvance,expansionCalls;
bool32 HelixExpansionBattleIsActive(void) {return expansionAuthenticated;}
u16 HelixExpansionOpponentIdentity(void) {expansionCalls++;gMain.vblankCounter1+=expansionAdvance;return expansionAuthenticated?expansionIdentity:0;}''')
            harness = harness.replace(' practiceActive=FALSE;', ' practiceActive=FALSE;expansionAuthenticated=FALSE;expansionIdentity=0;')
            ui = tactics.UI.split('int main(', 1)[0]
            ui = ui.replace('request->policyVersion==1', '(request->policyVersion==1||request->policyVersion==2)')
            native = NATIVE.replace('static u16 HelixPractice_Style(void)', 'u16 HelixPractice_Style(void)')
            (tmp/'main.c').write_text(harness+'\n#include "helix_opponent.h"\n'+ui+native)
            binary = tmp/'catalog'
            result = subprocess.run([shutil.which('clang'),'-std=gnu17','-Wall','-Wextra','-Werror','-Wno-unused-function','-O1',
                '-DHELIX_EXPANSION_CATALOG_ENABLED=1','-fsanitize=undefined','-fno-sanitize-recover=all','-I',str(tmp),'-I',str(ROOT/'jev/native'),
                str(tmp/'main.c'),*[str(ROOT/'jev/native'/name) for name in ('helix_decisions.c','helix_opponent.c','helix_tactics.c','helix_forecast.c')],'-o',str(binary)],
                text=True,capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            result = subprocess.run([str(binary)],text=True,capture_output=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
