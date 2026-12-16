"""Execute the new practice lifecycle in C; ROM routes separately prove gameplay."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tests import test_jev_practice_native as base

ROOT = Path(__file__).resolve().parents[1]


def source():
    code = base.native_source()
    original = base.exp.stripped('jev/native/helix_practice.c')
    replacement = base.exp.stripped('expansion/r5/native/helix_practice.c')
    stubs = r'''
#undef HELIX_EXPANSION_CATALOG_ENABLED
#undef HelixExpansionBattleIsActive
#define HELIX_EXPANSION_CATALOG_ENABLED 1
#define HELIX_TRAINING_PROFILE 6
#define HELIX_TRAINING_STYLE_REQUEST 7
// The host stub holds 256 symbolic flags; map this tested flag into that space.
#define TRAINER_FLAGS_START (50 - TRAINER_HELIX_PRACTICE)
static bool kitAllowed = TRUE;
static bool32 HelixTrainingInstallKit(void) {
    if (!kitAllowed) return FALSE;
    ((u8*)&gParties[0][0])[sizeof(struct Pokemon)-1] ^= 0x5A;
    return TRUE;
}
static bool32 HelixTrainingCreateOpponent(struct Pokemon *party) {return HelixGenesisPreparePracticeParty(party);}
static u16 HelixTrainingOpponentIdentity(void) {return 6;}
static bool32 HelixExpansionCreateOpponent(struct Pokemon *party,u16 id) {(void)id;return HelixGenesisPreparePracticeParty(party);}
static bool32 HelixExpansionBattleIsActive(void) {return TRUE;}
static void HelixExpansionRecordWin(u16 id) {(void)id;assert(0);}
'''
    code = code.replace(original, stubs + replacement)
    cases = base.CASES[:base.CASES.index('int main(')]
    training = r'''
static void TrainingRestore(void) {
    for (u16 founder=1;founder<=2;founder++)for(u16 outcome=1;outcome<=3;outcome++) {
        PracticeBegin(founder);
        const u16 answers[]={1,0,1};PracticeEvent(1,3,answers);
        FlagSet(50);struct Preserved old;SaveOld(&old);
        struct HelixPracticeSave receipt=save3.helixPractice;
        u32 stamp=save3.helixPracticeExerciseStamp;
        gSpecialVar_0x8004=7;PrepareHelixPractice();
        assert(gSpecialVar_Result==1&&sPractice.expansionKit==6);
        assert(memcmp(old.party,gParties[0],sizeof(old.party)));
        PracticeRunBattle(outcome);FlagClear(50);FinishHelixPractice();assert(gSpecialVar_Result==1);
        Preserved(&old);
        assert(!memcmp(&receipt,&save3.helixPractice,sizeof(receipt)));
        assert(stamp==save3.helixPracticeExerciseStamp);
        FinishHelixPractice();assert(!gSpecialVar_Result);Preserved(&old);
    }
}
static void TrainingRefusal(void) {
    PracticeBegin(1);struct Preserved old;SaveOld(&old);kitAllowed=FALSE;
    gSpecialVar_0x8004=7;PrepareHelixPractice();assert(!gSpecialVar_Result&&!sPractice.phase);
    Preserved(&old);assert(!save3.helixPractice.completed);
}
int main(int argc,char **argv) {
    assert(argc==2);
    if(!strcmp(argv[1],"restore"))TrainingRestore();
    else if(!strcmp(argv[1],"refusal"))TrainingRefusal();else assert(0);
    return 0;
}
'''
    return code + base.event_driver() + cases + training


class TrainingRestoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='helix-r5-training-')
        cls.addClassCleanup(cls.temp.cleanup)
        path = Path(cls.temp.name) / 'training.c'
        path.write_text(source())
        cls.binary = path.with_suffix('')
        result = subprocess.run([shutil.which('clang'), '-std=gnu17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-variable', '-Wno-unused-parameter', '-Wno-unused-function',
            '-fsanitize=undefined', '-fno-sanitize-recover=all', '-O1',
            '-DHELIX_PRACTICE_STYLES_ENABLED=1', str(path), '-o', str(cls.binary)],
            capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr)

    def run_case(self, name):
        result = subprocess.run([str(self.binary), name], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_both_founders_all_outcomes_restore_without_receipt(self):
        self.run_case('restore')

    def test_failed_temporary_kit_refuses_without_effect(self):
        self.run_case('refusal')

    def test_actual_kit_constructor_handles_reordered_moves_and_refuses_extra_party(self):
        production = (ROOT / 'expansion/r5/native/helix_tactical_training.c').read_text()
        function = production[production.index('bool32 HelixTrainingInstallKit(void)'):production.index('#define PAIR')]
        stub = r'''
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef uint32_t u32;typedef bool bool32;
#define TRUE true
#define FALSE false
#define B_TRAINER_PLAYER 0
#define HELIX_INSPECT_PARTY 1
#define MOVE_TACKLE 33
#define MOVE_WATER_GUN 55
#define MOVE_HARDEN 106
#define MOVE_PROTECT 182
struct BoxPokemon {uint32_t identity;};
struct Pokemon {struct BoxPokemon box;uint16_t moves[4];};
static struct Pokemon gParties[1][6];static unsigned gPartiesCount[1];
static bool owner=true;static int inspect=1;
static bool Owner(void){return owner;}
static int HelixGenesisInspect(struct BoxPokemon *b){b->identity=17;return inspect;}
static void SetMonMoveSlot(struct Pokemon *p,unsigned move,unsigned slot){p->moves[slot]=move;}
'''
        cases = r'''
int main(void){
 gPartiesCount[0]=1;gParties[0][0].box.identity=17;
 memcpy(gParties[0][0].moves,(uint16_t[]){129,33,55,106},8);
 assert(HelixTrainingInstallKit());
 assert(!memcmp(gParties[0][0].moves,(uint16_t[]){33,55,106,182},8));
 assert(gParties[0][0].box.identity==17);
 struct Pokemon before[6];memcpy(before,gParties[0],sizeof(before));
 for(unsigned count=0;count<=7;count++){if(count==1)continue;gPartiesCount[0]=count;
  assert(!HelixTrainingInstallKit());assert(!memcmp(before,gParties[0],sizeof(before)));}
 gPartiesCount[0]=1;owner=false;assert(!HelixTrainingInstallKit());
 owner=true;inspect=0;assert(!HelixTrainingInstallKit());
 inspect=1;gParties[0][0].box.identity=18;assert(!HelixTrainingInstallKit());
 return 0;
}
'''
        path = Path(self.temp.name) / 'constructor.c'
        binary = path.with_suffix('')
        path.write_text(stub + function + cases)
        compiled = subprocess.run([shutil.which('clang'), '-std=gnu17', '-Wall', '-Werror',
            '-fsanitize=undefined', '-fno-sanitize-recover=all', str(path), '-o', str(binary)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
