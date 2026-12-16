"""Real inactive UI/task wrapper plus storage/interpreter, with engine doubles."""
from pathlib import Path
import shutil,subprocess,tempfile,unittest
from tests.test_dynamic_native import SCAFFOLD,CASES as BASE_CASES
from tests.test_successor_adapter_native import stripped
ROOT=Path(__file__).resolve().parents[1]
SUPPLEMENT=r'''
static u8 gStringVar1[256];
static u32 successorBusy;
static bool32 HelixSuccessorBusy(void) {return successorBusy;}
#define STR_CONV_MODE_LEFT_ALIGN 0
static void ConvertIntToDecimalStringN(u8 *out,u32 n,u32 mode,u32 digits)
{(void)mode;(void)digits;sprintf((char *)out,"%u",n);}
static void StringExpandPlaceholders(u8 *out,const u8 *in) {StringCopy(out,in);}
'''
CASES=r'''
static void Prepare(void)
{
    Setup();HelixHistoryAfterLoad(Store(),gSaveCounter,gMain.vblankCounter1);
    assert(!HelixContentStorage_BindSave(Store(),++gSaveCounter));
    HelixHistorySaved(Store(),gSaveCounter,gMain.vblankCounter1);
    gSpecialVar_0x8007=sSlot;gSpecialVar_0x800A=1;
}
static void Answer(void)
{
    struct HelixHistoryMailbox m=gHelixDynamicHistoryMailbox;
    m.state=1;m.archiveAck=1;m.result=m.resultMutation=m.resultGeneration=0;
    m.requestCrc=HelixHistoryRequestCrc(&m);gHelixDynamicHistoryMailbox=m;
    gTasks[0].func(0);
    assert(gSpecialVar_Result==1 && !gTasks[0].isActive && gHelixDynamicHistoryMailbox.state==4);
}
static void ExplicitConsent(void)
{
    struct HelixContentStorage before;Prepare();before=*Store();
    ShowHelixInactiveMenu();assert(gSpecialVar_Result==99 && menus==1);
    BeginHelixInactive();assert(gSpecialVar_Result==1 && gTasks[0].isActive);
    Answer();assert(!memcmp(&before,Store(),256));
    locale=0;BufferHelixInactiveReview();assert(gSpecialVar_Result==1 && strstr((char *)gStringVar4,"Store project"));
    assert(!strcmp((char *)gStringVar1,"1"));
    locale=1;BufferHelixInactiveReview();assert(strstr((char *)gStringVar4,"Guardar projeto"));
    gSpecialVar_Result=0;ConfirmHelixInactive();assert(!gSpecialVar_Result && !memcmp(&before,Store(),256));
    BeginHelixInactive();Answer();gSpecialVar_Result=1;ConfirmHelixInactive();
    assert(gSpecialVar_Result==1 && !Store()->slots[sSlot].status && Store()->archiveCount==1 && !nativeCommits);
    BufferHelixInactiveResult();assert(strstr((char *)gStringVar4,"Salve o jogo"));
}
static void CancelAndBusy(void)
{
    struct HelixContentStorage before;Prepare();before=*Store();
    successorBusy=1;BeginHelixInactive();assert(!gSpecialVar_Result);successorBusy=0;
    BeginHelixInactive();joyNew=B_BUTTON;gTasks[0].func(0);joyNew=0;
    assert(!gTasks[0].isActive && !HelixHistoryBusy() && !memcmp(&before,Store(),256));
    BeginHelixInactive();gHelixDynamicHistoryMailbox.state=5;gTasks[0].func(0);
    assert(!gTasks[0].isActive && !HelixHistoryBusy() && !memcmp(&before,Store(),256));
    BeginHelixInactive();gMain.vblankCounter1+=1800;gTasks[0].func(0);
    assert(!gTasks[0].isActive && !HelixHistoryBusy() && !memcmp(&before,Store(),256));
    gSpecialVar_0x800A=2;BeginHelixInactive();assert(!gSpecialVar_Result && !memcmp(&before,Store(),256));
    BufferHelixInactiveResult();assert(strstr((char *)gStringVar4,"Save first"));
}
int main(int argc,char **argv) {assert(argc==2);if(atoi(argv[1]))CancelAndBusy();else ExplicitConsent();return 0;}
'''
class InactiveAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc=shutil.which('cc')
        if not cc:raise unittest.SkipTest('C compiler unavailable')
        cls.directory=tempfile.TemporaryDirectory(prefix='inactive-adapter-');folder=Path(cls.directory.name);cls.binary=folder/'test'
        actual=stripped(ROOT/'gameplay/native/helix_dynamic_inactive.c')
        for name in ('Store','Finish','Wait'):actual=actual.replace(name+'(', 'Inactive'+name+'(')
        actual=actual.replace('CreateTask(Wait,','CreateTask(InactiveWait,')
        base=BASE_CASES[:BASE_CASES.index('static void ReadOnly(void)')]
        source=folder/'test.c';source.write_text(SCAFFOLD+SUPPLEMENT+stripped(ROOT/'gameplay/native/helix_dynamic.h')
            +stripped(ROOT/'gameplay/native/helix_dynamic.c')+actual+base+CASES)
        cmd=[cc,'-std=c11','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all',
            '-DHELIX_CONTENT_STORAGE_HOST','-I',str(ROOT/'gameplay/native'),str(source)]
        cmd += [str(ROOT/'gameplay/native'/n) for n in ('helix_content_storage.c','helix_quest_program.c','helix_quest_choice_page.c','helix_dynamic_history.c')]
        r=subprocess.run(cmd+['-o',str(cls.binary)],capture_output=True,text=True)
        if r.returncode:raise AssertionError(r.stderr)
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def case(self,n):
        r=subprocess.run([str(self.binary),str(n)],capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stderr)
    def test_native_bilingual_review_explicit_consent_no_resource_effect(self):self.case(0)
    def test_busy_B_disconnect_timeout_and_occupied_restore_slot_refuse(self):self.case(1)
