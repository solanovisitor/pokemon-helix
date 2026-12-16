"""Compile actual native captures after the candidate-only refactor, with UBSan."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import tempfile
import unittest

from test_dynamic_native import SCAFFOLD

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def body(path):
    return "\n".join(line for line in path.read_text().splitlines() if not line.startswith("#include"))


CASES = r'''
static void Setup(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 id[16]={3};
    memset(&save1,0,sizeof(save1));memset(&save2,0,sizeof(save2));memset(&save3,0,sizeof(save3));
    memset((void *)&gHelixDynamicMailbox,0,sizeof(gHelixDynamicMailbox));
    memset((void *)&gHelixTrainerExtras,0,sizeof(gHelixTrainerExtras));
    memset(&gHelixTrainerSnapshot,0xa5,sizeof(gHelixTrainerSnapshot));
    gPartiesCount[0]=1;gParties[0][0].box.fields[MON_DATA_HP]=17;
    gParties[0][0].box.fields[MON_DATA_MAX_HP]=27;
    save2.playerTrainerId[0]=5;save1.pcItems[49]=(struct ItemSlot){77,9};
    save3.helixUniversal.namespace[0]=3;save1.money=321;
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(HelixContentStorage_Migrate(Store(),save1.helixContentStorage,256,&geometry,id,7)==HELIX_STORAGE_OK);
    HelixHistoryAfterLoad(Store(),7,20);
    gMain.vblankCounter1=44;gMain.inBattle=0;successorBusy=0;owner=1;
    gAiBridgeMailbox.epoch=13;gAiBridgeMailbox.request=24;gAiBridgeMailbox.npc=3;
    gAiBridgeMailbox.motivation=1;gAiBridgeMailbox.quest=2;
    gHelixDynamicMailbox.sequence=8;
    HelixNpcContextReset();
}
static void Fresh(void)
{
    struct SaveBlock1 before;struct HelixTrainerSnapshot old;
    struct HelixTrainerExtras extras;struct HqpProgram scratch;
    Setup();before=save1;old=gHelixTrainerSnapshot;extras=gHelixTrainerExtras;
    memset((void *)&gHelixDynamicMailbox.program,0x5a,sizeof(scratch));scratch=gHelixDynamicMailbox.program;
    HelixNpcContextCapture();
    assert(gHelixNpcContext.available==1 && gHelixNpcContext.sequence==9);
    assert(gHelixNpcContext.epoch==13 && gHelixNpcContext.request==24 && gHelixNpcContext.npc==3);
    assert(gHelixNpcContext.publishBegin==2 && gHelixNpcContext.publishEnd==2);
    assert(gHelixNpcContext.historyPublication==gHelixDynamicEventRing.publishBegin);
    assert(gHelixNpcContext.nativeEpoch==gHelixDynamicEventRing.epoch);
    assert(gHelixNpcContext.snapshot.party[0][5]==17 && gHelixNpcContext.snapshot.header[11]==321);
    assert(gHelixNpcContext.extras.pc[49].quantity==9 && gHelixNpcContext.extras.soul==2);
    assert(gHelixNpcContext.extras.snapshotSequence==9 && gHelixNpcContext.extras.publication==2);
    assert(!memcmp(&before,&save1,sizeof(before)) && !memcmp(&old,&gHelixTrainerSnapshot,sizeof(old)));
    assert(!memcmp(&extras,(const void *)&gHelixTrainerExtras,sizeof(extras)));
    assert(!memcmp(&scratch,(const void *)&gHelixDynamicMailbox.program,sizeof(scratch)));
    /* A later dialogue observes current HP/inventory; earlier memory is stale. */
    gParties[0][0].box.fields[MON_DATA_HP]=7;save1.pcItems[49].quantity=4;gAiBridgeMailbox.request++;
    HelixNpcContextCapture();assert(gHelixNpcContext.sequence==10 && gHelixNpcContext.publishBegin==4);
    assert(gHelixNpcContext.snapshot.party[0][5]==7 && gHelixNpcContext.extras.pc[49].quantity==4);
    assert(gHelixNpcContext.request==25 && !nativeCommits);
    /* Existing HDY/HNS captures keep their original separate destination. */
    assert(Capture(11));assert(gHelixTrainerSnapshot.header[3]==11 && gHelixTrainerExtras.snapshotSequence==11);
    assert(gHelixNpcContext.sequence==10);
    locale=0;BufferHelixNpcConversation();assert(strstr((char *)gStringVar4,"journey"));
    locale=1;BufferHelixNpcConversation();assert(strstr((char *)gStringVar4,"jornada"));
    BufferHelixNpcUnavailable();assert(strstr((char *)gStringVar4,"Meu trabalho"));
}
static void Refusals(void)
{
    u32 slot;const u8 instance[16]={1},pin[32]={2};struct SaveBlock1 before;
    Setup();memset(save1.helixContentStorage,0,256);owner=0;before=save1;
    HelixNpcContextCapture();assert(!gHelixNpcContext.available && gHelixDynamicMailbox.sequence==8);
    assert(!memcmp(&before,&save1,sizeof(before)));
    Setup();memset(save1.helixContentStorage,0,256);save1.helixContentStorage[255]=1;before=save1;
    HelixNpcContextCapture();assert(!gHelixNpcContext.available && gHelixDynamicMailbox.sequence==8);
    assert(!memcmp(&before,&save1,sizeof(before)));
    Setup();Store()->crc^=1;before=save1;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    assert(!memcmp(&before,&save1,sizeof(before)));
    Setup();gHelixDynamicMailbox.state=1;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    assert(gHelixDynamicMailbox.sequence==8 && gHelixDynamicMailbox.state==1);
    Setup();successorBusy=1;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    Setup();gHelixDynamicMailbox.sequence=0xffffffffu;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    Setup();assert(HelixContentStorage_Admit(Store(),1,instance,pin,1,&slot)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_StageEffect(Store(),slot,1,0,2,3)==HELIX_STORAGE_OK);
    before=save1;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    assert(!memcmp(&before,&save1,sizeof(before)) && gHelixDynamicMailbox.sequence==8);
    Setup();gMain.inBattle=1;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    Setup();gPartiesCount[0]=7;HelixNpcContextCapture();assert(!gHelixNpcContext.available);
    assert(AllZero((const void *)&gHelixNpcContext.snapshot,2912+268));
}
static void LoadAndInvalidation(void)
{
    Setup();HelixNpcContextCapture();assert(gHelixNpcContext.available);
    HelixDynamicAfterLoad();assert(AllZero((const void *)&gHelixNpcContext,sizeof(gHelixNpcContext)));
    HelixNpcContextCapture();assert(gHelixNpcContext.available && gHelixNpcContext.nativeEpoch==gHelixDynamicEventRing.epoch);
    gHelixDynamicMailbox.state=1;gAiBridgeMailbox.request++;
    HelixNpcContextCapture();assert(!gHelixNpcContext.available && gHelixNpcContext.request==25);
    assert(AllZero((const void *)&gHelixNpcContext.snapshot,2912+268));
    assert(gHelixNpcContext.publishBegin==gHelixNpcContext.publishEnd);
}
static void FirstLegacyConversation(void)
{
    u32 epoch;struct SaveBlock1 before;struct SaveBlock2 before2;struct SaveBlock3 before3;
    Setup();memset(save1.helixContentStorage,0,256);HelixDynamicAfterLoad();
    epoch=gHelixDynamicEventRing.epoch;before=save1;before2=save2;before3=save3;
    assert(gHelixDynamicEventRing.count==1);
    HelixNpcContextCapture();assert(gHelixNpcContext.available);
    assert(HelixContentStorage_Validate(Store())==HELIX_STORAGE_OK);
    assert(Store()->mutationRevision==1 && Store()->savedMutationRevision==0 && Store()->savedGeneration==7);
    assert(gHelixNpcContext.nativeEpoch==epoch+1 && gHelixDynamicEventRing.epoch==epoch+1);
    assert(gHelixNpcContext.historyPublication==gHelixDynamicEventRing.publishBegin);
    assert(!gHelixDynamicEventRing.count && !gHelixDynamicEventRing.lastSequence);
    assert(!memcmp(Store()->storeId,(const void *)gHelixDynamicEventRing.storeId,16));
    assert(!memcmp((const void *)gHelixNpcContext.snapshot.storage,Store(),256));
    assert(!memcmp(&before,&save1,offsetof(struct SaveBlock1,helixContentStorage)));
    assert(!memcmp(&before2,&save2,sizeof(save2)) && !memcmp(&before3,&save3,sizeof(save3)));
    assert(!nativeCommits && !gHelixDynamicMailbox.state);
    HelixNpcContextCapture();assert(gHelixNpcContext.available && gHelixNpcContext.nativeEpoch==epoch+1);
    assert(!gHelixDynamicEventRing.count && !gHelixDynamicEventRing.lastSequence);
}
int main(int argc,char **argv)
{
    assert(argc==2);
    switch(atoi(argv[1])) {case 0:Fresh();break;case 1:Refusals();break;case 2:LoadAndInvalidation();break;case 3:FirstLegacyConversation();break;default:abort();}
    return 0;
}
'''


class NpcContextNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("cc")
        if not cc:
            raise unittest.SkipTest("C compiler unavailable")
        cls.directory = tempfile.TemporaryDirectory(prefix="helix-npc-context-")
        game = Path(cls.directory.name)
        (game / "src").mkdir()
        for name in ("helix_dynamic", "helix_trainer_extras"):
            shutil.copyfile(ROOT / "gameplay/native" / (name + ".c"), game / "src" / (name + ".c"))
        (game / "src/ai_bridge.c").write_text('#include "ai_bridge.h"\nvoid request(void) {\n    gAiBridgeMailbox.status = AI_BRIDGE_REQUEST;\n}\n')
        module("personalized_context_wiring").wire_trainer_extras(game)
        module("personalized_npc_context_wiring").wire_npc_context(game)
        cls.bridge = (game / "src/ai_bridge.c").read_text()
        scaffold = SCAFFOLD.replace('struct ItemSlot {u16 itemId,quantity;};', '')
        scaffold = scaffold.replace('struct SaveBlock1 {', 'struct ItemSlot {u16 itemId,quantity;};\nstruct SaveBlock1 {')
        scaffold = scaffold.replace('u8 existing[15556];', 'struct ItemSlot pcItems[50];u8 existing[15356];')
        scaffold += '''
        #define PC_ITEMS_COUNT 50
        static u32 successorBusy=0;
        static bool32 HelixSuccessorBusy(void) {return successorBusy;}
        static void HelixReplayReset(void) {}
        static u16 GetCoins(void) {return 123;}
        static u16 HelixGenesisSoul(void) {return 2;}
        bool32 HelixDynamicTrainingAvailable(void) {return TRUE;}
        static struct {u32 epoch,request;u16 npc,motivation,quest;} gAiBridgeMailbox;
        '''
        headers = ''.join(body(ROOT / "gameplay/native" / name) + '\n' for name in (
            "helix_dynamic.h", "helix_trainer_extras.h", "helix_npc_context.h"))
        actual = ''.join(body(path) + '\n' for path in (
            game / "src/helix_dynamic.c", game / "src/helix_trainer_extras.c", ROOT / "gameplay/native/helix_npc_context.c"))
        actual = actual.replace(r"\p", r"\f").replace(r"\l", r"\n")
        source = game / "test.c"
        source.write_text(scaffold + headers + actual + CASES)
        cls.binary = game / "test"
        result = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
            "-fno-sanitize-recover=all", "-DHELIX_CONTENT_STORAGE_HOST", "-I", str(ROOT / "gameplay/native"), str(source),
            *[str(ROOT / "gameplay/native" / (name + ".c")) for name in ("helix_content_storage", "helix_quest_program", "helix_quest_choice_page", "helix_dynamic_history")],
            "-o", str(cls.binary)], capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, number):
        result = subprocess.run([str(self.binary), str(number)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_current_values_and_independent_destinations(self): self.run_case(0)
    def test_invalid_busy_pending_and_exhausted_cannot_publish_or_mutate(self): self.run_case(1)
    def test_load_and_later_refusal_remove_previous_observation(self): self.run_case(2)
    def test_first_legacy_conversation_binds_history_without_game_effect_or_save_event(self): self.run_case(3)
    def test_request_binding_precedes_request_publication(self):
        self.assertIn('HelixNpcContextCapture();\n    gAiBridgeMailbox.status = AI_BRIDGE_REQUEST;', self.bridge)

    def test_authored_sites_keep_identity_and_exact_handlers_after_opt_in(self):
        frozen = ROOT / 'artifacts/plan004/candidate-05/game'
        if not frozen.exists():
            self.skipTest('Retained authored candidate05 source unavailable')
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            for path in ('src', 'include/constants', 'data/scripts', 'data/maps/LittlerootTown'):
                (game / path).mkdir(parents=True)
            for path in ('src/ai_bridge.c', 'include/constants/ai_bridge.h', 'data/specials.inc',
                         'data/scripts/helix_expedition.inc', 'data/scripts/helix_interview.inc',
                         'data/maps/LittlerootTown/scripts.inc'):
                shutil.copyfile(frozen / path, game / path)
            before = {name: (game / 'data/scripts' / name).read_text() for name in ('helix_expedition.inc', 'helix_interview.inc')}
            ivo_before = (game / 'data/maps/LittlerootTown/scripts.inc').read_text()
            module('personalized_npc_sites_wiring').wire_npc_sites(game)
            for name, label, npc in (('helix_expedition.inc', 'HelixExpedition_EventScript_Mira', 5),
                                      ('helix_interview.inc', 'HelixInterview_EventScript_Ada', 6)):
                after = (game / 'data/scripts' / name).read_text()
                original_tail = before[name].split(label + '::\n', 1)[1]
                self.assertEqual(after.split(label + '_Authored:\n', 1)[1], original_tail)
                self.assertIn(f'goto_if_ne VAR_RESULT, YES, {label}_UseAuthored', after)
                self.assertIn(f'setvar VAR_0x8004, {npc}\n\tspecial RequestLabDialogue\n\twaitstate', after)
                self.assertIn(f'goto_if_eq VAR_RESULT, 3, {label}_SharedEnd', after)
                self.assertIn('special BufferHelixNpcUnavailable', after)
            self.assertIn('npc > AI_NPC_ADA', (game / 'src/ai_bridge.c').read_text())
            ivo = (game / 'data/maps/LittlerootTown/scripts.inc').read_text()
            entry = 'LittlerootTown_EventScript_Boy'
            original = ivo_before.split(entry + '::\n', 1)[1]
            self.assertEqual(ivo.split(entry + '_Authored:\n', 1)[1], original)
            wrapper = ivo.split(entry + '::\n', 1)[1].split(entry + '_Authored:\n', 1)[0]
            # Established founders take GetHelixSignalRoute. Shared dialogue must
            # be reachable before that diversion and retain native NPC identity1.
            self.assertIn('special GetHelixSignalRoute', original)
            self.assertIn('special RequestIvoDialogue\n\twaitstate', wrapper)
            self.assertNotIn('special RequestLabDialogue', wrapper)
            self.assertIn(f'goto_if_ne VAR_RESULT, YES, {entry}_UseAuthored', wrapper)
            self.assertIn(f'goto_if_eq VAR_RESULT, 3, {entry}_SharedEnd', wrapper)
            self.assertIn(f'{entry}_SharedEnd:\n\tspecial EndAiDialogue\n\tclosemessage\n\treleaseall\n\tend', wrapper)
            self.assertNotIn('setvar', wrapper)


if __name__ == "__main__":
    unittest.main()
