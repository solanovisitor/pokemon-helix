"""Actual native negotiation adapter, real core and explicit engine stubs."""
from pathlib import Path
import shutil,subprocess,tempfile,unittest
from tests.test_dynamic_native import SCAFFOLD,CASES as BASE_CASES
ROOT=Path(__file__).resolve().parents[1]
SUPPLEMENT=r'''
static u16 gSpecialVar_0x8009;
static u8 gStringVar1[256],gStringVar2[256];
#define STR_CONV_MODE_LEFT_ALIGN 0
static void ConvertIntToDecimalStringN(u8 *out,u32 n,u32 mode,u32 digits)
{(void)mode;(void)digits;sprintf((char *)out,"%u",n);}
static void StringExpandPlaceholders(u8 *out,const u8 *in) {StringCopy(out,in);}
'''
ACCESS=r'''
struct HqpProgram *HelixDynamicResident(void) {return &sProgram;}
u32 HelixDynamicResidentSlot(void) {return sSlot;}
bool32 HelixDynamicCaptureForSuccessor(u32 sequence) {return CurrentProgramBound() && Capture(sequence);}
void HelixDynamicSuccessorAccepted(void) {sCursor.node=Store()->slots[sSlot].checkpoint;sCursor.status=HQP_WAITING;sCursor.transitions=0;}
'''
CASES=r'''
static struct HqpProgram candidate;
static struct HelixContentStorage before;
static void Prepare(void)
{
    Setup();HelixSuccessorAfterLoad();
    sProgram.nodeCount=4;
    sProgram.nodes[0]=(struct HqpNode){HQP_CHOICE,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,1,0};
    sProgram.nodes[1]=(struct HqpNode){HQP_ACTION,4,2,HQP_EXIT,0,2,1,0,0,0,0};
    sProgram.nodes[2]=(struct HqpNode){HQP_ACTION,5,3,HQP_EXIT,0,2,0,0,0,0,0};
    sProgram.nodes[3]=(struct HqpNode){HQP_END,0,HQP_EXIT,HQP_EXIT,0,2,0,0,0,0,0};
    sProgram.choiceCount=1;sProgram.choices[0]=(struct HqpChoice){1,0,0,2,0};sProgram.crc=HqpChecksum(&sProgram);
    candidate=sProgram;candidate.revision=2;candidate.package[0]=3;
    candidate.nodes[1].argument=2;candidate.nodes[2].capability=6;candidate.crc=HqpChecksum(&candidate);
    before=*Store();gSpecialVar_0x8009=2;
}
static void Publish(void)
{
    memcpy((void *)&gHelixDynamicMailbox.program,&candidate,sizeof(candidate));
    gHelixSuccessorMailbox.responseCrc=candidate.crc;gHelixSuccessorMailbox.state=2;
}
static void Approve(void)
{
    Prepare();GetHelixSuccessorAvailable();assert(gSpecialVar_Result==1);
    BeginHelixSuccessor();assert(gSpecialVar_Result==1 && gHelixSuccessorMailbox.state==1);
    assert(gHelixDynamicMailbox.state==0 && gHelixSuccessorMailbox.sequence==12 && gHelixTrainerSnapshot.header[3]==12);
    assert(!memcmp(&sProgram,(const void *)&gHelixDynamicMailbox.program,sizeof(sProgram)));
    Publish();gTasks[0].func(0);assert(gSpecialVar_Result==1 && !gTasks[0].isActive);
    BufferHelixSuccessorReview();assert(gSpecialVar_Result==1 && !strcmp((char *)gStringVar1,"1"));
    assert(strstr((char *)gStringVar2,"change sensor") && !memcmp(Store(),&before,sizeof(before)));
    gSpecialVar_Result=1;AcceptHelixSuccessor();assert(gSpecialVar_Result==1 && gHelixSuccessorMailbox.state==4);
    assert(Store()->slots[sSlot].programRevision==2 && Store()->slots[sSlot].checkpoint==0);
    assert(!nativeCommits && !memcmp(&sProgram,&candidate,sizeof(candidate)) && Store()->nextSerial==2);
}
static void DeclineAndTamper(void)
{
    Prepare();BeginHelixSuccessor();Publish();gTasks[0].func(0);CancelHelixSuccessor();
    assert(!HelixSuccessorBusy() && !memcmp(Store(),&before,sizeof(before)) && sProgram.revision==1);
    Prepare();BeginHelixSuccessor();Publish();gHelixSuccessorMailbox.goal=0;gTasks[0].func(0);
    assert(!gSpecialVar_Result && !memcmp(Store(),&before,sizeof(before)) && sProgram.revision==1);
    Prepare();gSpecialVar_0x8009=3;BeginHelixSuccessor();Publish();gTasks[0].func(0);
    assert(!gSpecialVar_Result && !memcmp(Store(),&before,sizeof(before)));
    Prepare();BeginHelixSuccessor();Publish();gTasks[0].func(0);gSpecialVar_Result=0;AcceptHelixSuccessor();
    assert(!memcmp(Store(),&before,sizeof(before)) && sProgram.revision==1);
}
static void WaitAndMenus(void)
{
    Prepare();ShowHelixSuccessorMenu();assert(gSpecialVar_Result==99 && menus==1);
    locale=1;ShowHelixSuccessorGoals();assert(gSpecialVar_Result==99 && menus==2);
    BeginHelixSuccessor();gTasks[0].data[0]=600;gTasks[0].func(0);
    assert(!gSpecialVar_Result && !HelixSuccessorBusy() && !memcmp(Store(),&before,sizeof(before)));
    Prepare();BeginHelixSuccessor();joyNew=B_BUTTON;gTasks[0].func(0);joyNew=0;
    assert(!gSpecialVar_Result && !memcmp(Store(),&before,sizeof(before)));
    Prepare();BeginHelixSuccessor();Publish();HelixSuccessorAfterLoad();
    assert(!HelixSuccessorBusy() && !gHelixSuccessorMailbox.magic && sProgram.revision==1);
}
static void BackgroundPlanning(void)
{
    Prepare();BeginHelixSuccessor();gHelixSuccessorMailbox.state=6;gTasks[0].func(0);
    assert(gSpecialVar_Result==2 && !gTasks[0].isActive && !HelixSuccessorBusy());
    assert(!memcmp(Store(),&before,sizeof(before)) && sProgram.revision==1 && !nativeCommits);
    BeginHelixSuccessor();assert(gSpecialVar_Result==1);Publish();gTasks[0].func(0);
    BufferHelixSuccessorReview();assert(gSpecialVar_Result==1);
    gSpecialVar_Result=1;AcceptHelixSuccessor();assert(Store()->slots[sSlot].programRevision==2);
    Prepare();BeginHelixSuccessor();gHelixSuccessorMailbox.state=6;joyNew=B_BUTTON;gTasks[0].func(0);joyNew=0;
    assert(gSpecialVar_Result==0 && !memcmp(Store(),&before,sizeof(before)));
}
int main(int argc,char **argv) {void (*cases[])(void)={Approve,DeclineAndTamper,WaitAndMenus,BackgroundPlanning};assert(argc==2);cases[atoi(argv[1])]();return 0;}
'''
def stripped(path):
    return '\n'.join(line for line in path.read_text().splitlines() if not line.startswith('#include')).replace(r'\p',r'\f').replace(r'\l',r'\n')+'\n'
class NativeSuccessorAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc=shutil.which('cc')
        if not cc:raise unittest.SkipTest('No C compiler')
        cls.directory=tempfile.TemporaryDirectory(prefix='successor-adapter-');folder=Path(cls.directory.name);cls.binary=folder/'test'
        actual=stripped(ROOT/'gameplay/native/helix_dynamic_successor.c').replace('Store(', 'SuccessorStore(').replace('Finish(', 'SuccessorFinish(')
        base=BASE_CASES[:BASE_CASES.index('static void ReadOnly(void)')]
        source=folder/'test.c';source.write_text(SCAFFOLD+'\n#include "helix_quest_successor.h"\n'+SUPPLEMENT
            +stripped(ROOT/'gameplay/native/helix_dynamic.h')+stripped(ROOT/'gameplay/native/helix_dynamic_successor.h')
            +stripped(ROOT/'gameplay/native/helix_dynamic.c')+ACCESS+actual+base+CASES)
        cmd=[cc,'-std=c11','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all','-DHELIX_CONTENT_STORAGE_HOST','-I',str(ROOT/'gameplay/native'),str(source)]
        cmd += [str(ROOT/'gameplay/native'/name) for name in ('helix_content_storage.c','helix_quest_program.c','helix_quest_choice_page.c','helix_quest_successor.c','helix_dynamic_history.c')]
        result=subprocess.run(cmd+['-o',str(cls.binary)],capture_output=True,text=True)
        if result.returncode:raise AssertionError(result.stderr)
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def case(self,n):
        result=subprocess.run([str(self.binary),str(n)],capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
    def test_snapshot_lease_review_and_explicit_approval(self):self.case(0)
    def test_decline_tampered_goal_resource_limit_and_missing_consent_preserve_pin(self):self.case(1)
    def test_menus_timeout_cancel_and_load_release_proposal(self):self.case(2)
    def test_background_planning_releases_and_reentry_still_requires_consent(self):self.case(3)
