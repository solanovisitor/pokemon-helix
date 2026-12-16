"""Real authored practice Finish + new native staged receipt under UBSan."""
from pathlib import Path
import importlib.util, shutil, subprocess, tempfile, unittest
from tests import test_helix_training_restore as authored
ROOT=Path(__file__).resolve().parents[1]
def stripped(name):
    return '\n'.join(line for line in (ROOT/name).read_text().splitlines() if not line.startswith('#include'))
def source():
    code=authored.source().split('int main(int argc,char **argv)')[0]
    code=code.replace('struct SaveBlock1 { u32 money;', 'struct SaveBlock1 { u32 helixContentStorage[64];u32 money;',1)
    code+='\n#define HELIX_CONTENT_STORAGE_HOST\n'+stripped('gameplay/native/helix_content_storage.h')+'\n'+stripped('gameplay/native/helix_quest_program.h')+'\n'+stripped('gameplay/native/helix_dynamic_history.h')
    code+='\n'+stripped('gameplay/native/helix_content_storage.c')
    code+=r'''
static u32 gSaveCounter=7;
static struct {u32 sequence;} gHelixDynamicMailbox={5};
static struct HqpProgram resident;
static u32 currentNode,attempts;
static struct HqpProgram *HelixDynamicResident(void){return &resident;}
static u32 HelixDynamicResidentSlot(void){return 0;}
static u32 HelixDynamicResidentNode(void){return currentNode;}
static bool32 HelixDynamicProgramBound(void){
 struct HelixContentStorage *s=(void *)gSaveBlock1Ptr->helixContentStorage;
 return currentNode<resident.nodeCount && !HelixContentStorage_Validate(s)
 && s->slots[0].serial==resident.serial && s->slots[0].programRevision==resident.revision
 && s->slots[0].segmentOrdinal==HqpSegment(&resident)
 && !memcmp(s->slots[0].instanceId,resident.instance,16)&&!memcmp(s->slots[0].contentHash,resident.package,32);
}
static bool32 HelixTrainingIsActive(void){return HelixPractice_IsActive()&&HelixPractice_ExpansionKit()==6;}
void HelixHistoryRecord(const struct HelixContentStorage *s,u32 gen,u32 frame,u32 slot,u32 node,u32 kind,u32 result,u32 choice,u32 src,u32 effect){
 (void)s;(void)gen;(void)frame;(void)slot;(void)node;(void)result;(void)choice;(void)src;(void)effect;
 assert(kind==HELIX_HISTORY_ATTEMPT);attempts++;
}
'''
    code+='\n'+stripped('gameplay/native/helix_dynamic_training.c')
    code+=r'''
static void Setup(void){
 PracticeBegin(1);HelixDynamicTrainingReset();kitAllowed=TRUE;attempts=0;currentNode=0;gSaveCounter=7;gHelixDynamicMailbox.sequence=5;
 memset(&resident,0,sizeof(resident));resident.nodeCount=2;resident.serial=1;resident.revision=1;resident.crc=123;
 resident.instance[0]=2;resident.package[0]=3;resident.nodes[0].op=HQP_ACTION;resident.nodes[0].capability=9;
 const u8 zero[256]={0},id[16]={1};u32 slot;struct HelixContentLegacyGeometry geo={15568,3884,1624,34144,{0}};
 memcpy(geo.layoutHash,gHelixContentLegacyLayoutHash,32);
 assert(!HelixContentStorage_Migrate(Store(),zero,256,&geo,id,7));
 assert(!HelixContentStorage_AdmitAt(Store(),0,1,resident.instance,resident.package,1,&slot));
}
static u32 Commit(void *unused){(void)unused;return HelixDynamicTrainingCommit();}
static void Outcomes(void){
 for(u32 outcome=1;outcome<=4;outcome++){
  Setup();struct Preserved old;SaveOld(&old);struct HelixPracticeSave before=save3.helixPractice;
  u32 mutation=Store()->mutationRevision;
  assert(HelixDynamicTrainingAvailable());assert(Store()->mutationRevision==mutation&&!attempts);
  BeginHelixDynamicTraining();assert(gSpecialVar_Result==1&&sTraining.phase==1&&attempts==1);
  assert(Store()->slots[0].pendingEffect==0&&!Store()->slots[0].committedEffects[0]);
  assert(!HelixDynamicTrainingCommit());
  PracticeRunBattle(outcome==4?B_OUTCOME_FORFEITED:outcome);FinishHelixDynamicTraining();
  Preserved(&old);assert(!memcmp(&before,&save3.helixPractice,sizeof(before)));
  if(outcome==1){assert(gSpecialVar_Result==1&&HelixDynamicTrainingAvailable());
   assert(!HelixContentStorage_CommitEffect(Store(),0,1,0,resident.crc,5,Commit,NULL));
   assert(Store()->slots[0].committedEffects[0]==1&&!sTraining.phase);
   assert(HelixContentStorage_CommitEffect(Store(),0,1,0,resident.crc,5,Commit,NULL)==HELIX_STORAGE_ALREADY);
   BeginHelixDynamicTraining();assert(gSpecialVar_Result==2&&attempts==1);
  } else {assert(!gSpecialVar_Result&&!Store()->slots[0].committedEffects[0]);
   assert(Store()->slots[0].pendingEffect==255&&!sTraining.phase);}
 }
}
static void StaleRun(void){
 for(u32 mode=0;mode<7;mode++){
  Setup();struct Preserved old;SaveOld(&old);BeginHelixDynamicTraining();assert(gSpecialVar_Result==1);
  PracticeRunBattle(B_OUTCOME_WON);
  if(mode==0)resident.package[0]++;
  if(mode==1)gHelixDynamicMailbox.sequence++;
  if(mode==2)gSaveCounter++;
  if(mode==3)currentNode++;
  if(mode==4){Store()->mutationRevision++;Store()->crc=HelixContentStorage_Crc(Store());}
  if(mode==5)HelixDynamicTrainingReset();
  if(mode==6){sPractice.phase=PRACTICE_STARTED;sPractice.outcome=0;gHelixPracticeView.outcome=B_OUTCOME_WON;}
  FinishHelixDynamicTraining();assert(!gSpecialVar_Result&&!Store()->slots[0].committedEffects[0]);Preserved(&old);
 }
}
static void Refusal(void){
 for(u32 mode=0;mode<6;mode++){
  Setup();struct Preserved old;SaveOld(&old);
  if(mode==0)kitAllowed=FALSE;
  if(mode==1)Store()->mutationRevision=0xfffffffcu;
  if(mode==2)targetX++;
  if(mode==3)gPartiesCount[0]=2;
  if(mode==4)gMain.inBattle=TRUE;
  if(mode==5)resident.nodes[0].argument=1;
  Store()->crc=HelixContentStorage_Crc(Store());BeginHelixDynamicTraining();
  assert(!gSpecialVar_Result&&!sTraining.phase&&!attempts&&!Store()->slots[0].committedEffects[0]);
  if(mode!=3)Preserved(&old);
 }
}
static void SegmentedWin(void){
 Setup();struct Preserved old;SaveOld(&old);
 resident.version=2;resident.reserved2=1;resident.revision=2;
 Store()->slots[0].segmentOrdinal=1;Store()->slots[0].programRevision=2;
 Store()->crc=HelixContentStorage_Crc(Store());
 assert(HelixDynamicProgramBound());BeginHelixDynamicTraining();assert(gSpecialVar_Result==1&&attempts==1);
 PracticeRunBattle(B_OUTCOME_WON);FinishHelixDynamicTraining();assert(gSpecialVar_Result==1);Preserved(&old);
 struct HelixContentStorage before=*Store();
 assert(HelixContentStorage_CommitEffect(Store(),0,1,0,resident.crc,5,Commit,NULL)==HELIX_STORAGE_STALE);
 assert(!memcmp(&before,Store(),256)&&sTraining.phase==2);
 assert(!HelixContentStorage_CommitSegmentEffect(Store(),0,1,1,0,resident.crc,5,Commit,NULL));
 assert(Store()->slots[0].committedEffects[0]==1&&!sTraining.phase);
 assert(HelixContentStorage_CommitSegmentEffect(Store(),0,1,1,0,resident.crc,5,Commit,NULL)==HELIX_STORAGE_ALREADY);
 BeginHelixDynamicTraining();assert(gSpecialVar_Result==2&&attempts==1);Preserved(&old);
}
int main(int argc,char **argv){assert(argc==2);if(!strcmp(argv[1],"outcomes"))Outcomes();else if(!strcmp(argv[1],"stale"))StaleRun();else if(!strcmp(argv[1],"segment"))SegmentedWin();else Refusal();return 0;}
'''
    return code
class DynamicTrainingNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.temp.cleanup)
        path=Path(cls.temp.name)/'training.c';path.write_text(source());cls.binary=path.with_suffix('')
        result=subprocess.run([shutil.which('clang'),'-std=gnu17','-Wall','-Wextra','-Werror','-Wno-unused-variable','-Wno-unused-parameter','-Wno-unused-function','-fsanitize=undefined','-fno-sanitize-recover=all','-O1','-DHELIX_PRACTICE_STYLES_ENABLED=1',str(path),str(ROOT/'gameplay/native/helix_quest_program.c'),'-o',str(cls.binary)],capture_output=True,text=True)
        if result.returncode:raise AssertionError(result.stderr)
    def case(self,name):
        r=subprocess.run([str(self.binary),name],capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_authored_win_commits_once_loss_draw_run_restore_without_receipt(self):self.case('outcomes')
    def test_changed_pin_owner_generation_cursor_and_forged_view_refuse(self):self.case('stale')
    def test_no_battle_before_eligibility_headroom_and_successful_prepare(self):self.case('refusal')
    def test_segment_one_win_restores_party_and_legacy_receipt_cannot_consume_new_effect(self):self.case('segment')
