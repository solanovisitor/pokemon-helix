"""Production field-research C + HCS receipts under UBSan; not ROM acceptance."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def native(path: str) -> str:
    checkout = os.environ.get("HELIX_FIELD_RESEARCH_NATIVE")
    source = (Path(checkout) / path if checkout else ROOT / "jev/native" / Path(path).name).read_text()
    return "\n".join(line for line in source.splitlines() if not line.startswith("#include")).replace(r"\p", r"\f").replace(r"\l", r"\n")


SCAFFOLD = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;
typedef int16_t s16; typedef bool bool32;
#define TRUE true
#define FALSE false
#define EWRAM_DATA
#define STATIC_ASSERT(c,n) _Static_assert(c,#n)
#define ARRAY_COUNT(a) (sizeof(a)/sizeof((a)[0]))
#define COMPOUND_STRING(x) ((const u8 *)(x))
#define PARTY_SIZE 6
#define B_TRAINER_PLAYER 0
#define NUM_TASKS 16
#define MULTI_BRINEY_ON_DEWFORD 7
#define SPECIES_HELIX_FOUNDER_ONE 100
#define SPECIES_HELIX_FOUNDER_TWO 101
#define ITEM_ORAN_BERRY 520
enum { HELIX_SIGNAL_READY=1,HELIX_SIGNAL_FAINTED,HELIX_SIGNAL_BOXED,HELIX_SIGNAL_MISSING,HELIX_SIGNAL_PENDING };
enum { MON_DATA_SPECIES=1,MON_DATA_PERSONALITY,MON_DATA_MOVE1,MON_DATA_PP1 };
struct BoxPokemon {u32 personality,ot;u16 species,moves[4];u8 pp[4],opaque[58];};
STATIC_ASSERT(sizeof(struct BoxPokemon)==80,BoxExtent);
struct Pokemon {struct BoxPokemon box;u16 hp,maxHp;};
struct SaveBlock1 {u8 filler1[52];struct {u8 mapGroup,mapNum;} location;};
struct SaveBlock2 {u8 playerTrainerId[4];};
struct SaveBlock3 {struct {u8 namespace[12];} helixUniversal;u8 unrelated[1472];struct HelixExpeditionSave helixExpedition;u8 tail[76];};
static struct SaveBlock1 save1,*gSaveBlock1Ptr=&save1;
static struct SaveBlock2 save2,*gSaveBlock2Ptr=&save2;
static struct SaveBlock3 save3,*gSaveBlock3Ptr=&save3;
static struct Pokemon gParties[1][6];static u8 gPartiesCount[1];
static struct {bool inBattle;} gMain;
static struct {u16 language;} gHelixSettingsView;
static struct {bool isActive;} gTasks[NUM_TASKS];
static u16 gSpecialVar_Result,gSpecialVar_0x8004,gSpecialVar_0x8005,gSpecialVar_0x8006,gSpecialVar_0x8007,gSpecialVar_0x8008,gSpecialVar_0x8009;
static u8 gStringVar1[256],gStringVar4[1024];
static u32 gHelixGenesisPersonalities[2]={111,222};
static const u8 gHelixGenesisProfileHashes[2][32]={{1},{2}};
static u16 targetX,targetY,berries,founderSlot;
static bool ownerValid,bagSpace,bagCommit,founderPresent;
struct MenuAction {const u8 *text;void *dummy[1];};
struct HelixIndicatorAssayResult {u16 control,span;};
static bool HelixGenesisCanContinue(void){return ownerValid;}
static u16 HelixGenesisStage(void){return 6;}
static u16 HelixSignalInspect(struct BoxPokemon *out){
 if(!ownerValid||!founderPresent)return HELIX_SIGNAL_MISSING;
 *out=gParties[0][founderSlot].box;
 return gParties[0][founderSlot].hp?HELIX_SIGNAL_READY:HELIX_SIGNAL_FAINTED;
}
static u32 GetBoxMonData(struct BoxPokemon *m,u16 f){return f==MON_DATA_SPECIES?m->species:m->personality;}
static u32 GetMonData(struct Pokemon *m,u16 f){assert(f==MON_DATA_MOVE1||f==MON_DATA_PP1);return f==MON_DATA_MOVE1?m->box.moves[0]:m->box.pp[0];}
static void SetMonData(struct Pokemon *m,u16 f,const void *v){assert(f==MON_DATA_PP1);m->box.pp[0]=*(const u32 *)v;}
static void GetXYCoordsOneStepInFrontOfPlayer(s16 *x,s16 *y){*x=targetX;*y=targetY;}
static bool CheckBagHasItem(u16 item,u16 count){assert(item==ITEM_ORAN_BERRY&&count==1);return berries!=0;}
static bool CheckBagHasSpace(u16 item,u16 count){assert(item==ITEM_ORAN_BERRY&&count==1);return bagSpace;}
static bool AddBagItem(u16 item,u16 count){assert(item==ITEM_ORAN_BERRY&&count==1);if(!bagSpace||!bagCommit)return false;berries++;return true;}
static bool HelixIndicatorSignal(u16 value,u16 *out){assert(value==500);*out=50;return true;}
static bool HelixIndicatorAssay(u16 a,u16 b,struct HelixIndicatorAssayResult *out){assert(a==b&&(a==1||a==2));out->control=10;out->span=a==1?3:8;return true;}
static const u8 *GetMoveName(u16 move){assert(move);return (const u8 *)"TACKLE";}
static void StringCopy(u8 *to,const u8 *from){strcpy((char *)to,(const char *)from);}
static void StringExpandPlaceholders(u8 *to,const u8 *from){StringCopy(to,from);}
static void DrawMultichoiceMenuInternal(u16 a,u16 b,u16 c,bool d,u16 e,const struct MenuAction *f,u16 g){}
'''


CASES = r'''
static void Place(u16 place){
 if(place==4){save1.location.mapGroup=2;save1.location.mapNum=5;targetX=14;targetY=8;return;}
 save1.location.mapGroup=75;save1.location.mapNum=place==1?2:1;
 targetX=place==1?11:place==2?12:24;targetY=place==1?12:place==2?30:14;
}
static void Action(u16 action){gSpecialVar_0x8006=action;PrepareHelixExpeditionAction();assert(gSpecialVar_Result==1);CommitHelixExpeditionAction();assert(gSpecialVar_Result==1);}
static void Begin(u16 founder,u16 branch){
 memset(&save1,0,sizeof(save1));memset(&save2,0,sizeof(save2));memset(&save3,0,sizeof(save3));
 memset(gParties,0,sizeof(gParties));memset(&gMain,0,sizeof(gMain));
 memset(save1.filler1,45,52);memset(save3.unrelated,73,sizeof(save3.unrelated));memset(save3.tail,31,sizeof(save3.tail));
 save2.playerTrainerId[0]=55;save3.helixUniversal.namespace[0]=77;
 berries=0;ownerValid=bagSpace=bagCommit=founderPresent=true;founderSlot=1;gPartiesCount[0]=2;
 gParties[0][1].box.personality=gHelixGenesisPersonalities[founder-1];gParties[0][1].box.species=99+founder;
 gParties[0][1].box.ot=23;gParties[0][1].box.moves[0]=33;gParties[0][1].box.pp[0]=30;
 gParties[0][1].hp=18;gParties[0][1].maxHp=22;
 gParties[0][0]=gParties[0][1];gParties[0][0].box.ot=99;
 ClearHelixExpeditionPreview();Place(1);Action(1);Place(2);Action(2);Place(3);Action(3);
 Place(4);Action(4);Action(4+branch);Action(7);assert(save3.helixExpedition.version==1);
}
static void Research(u16 cap){assert(HelixFieldResearchAvailable(cap,0));assert(HelixFieldResearchPrepare(cap,0));assert(HelixFieldResearchCommit(cap,0));}
static void Preserved(const struct HelixExpeditionSave *old){
 struct HelixExpeditionSave actual=save3.helixExpedition,expected=*old;
 actual.version=expected.version;actual.revision=expected.revision;actual.crc=expected.crc;
 memcpy(actual.reserved,expected.reserved,8);assert(!memcmp(&actual,&expected,64));
}
static void Lifecycle(void){
 for(u16 founder=1;founder<=2;founder++)for(u16 branch=1;branch<=2;branch++){
  Begin(founder,branch);struct SaveBlock3 before=save3;struct Pokemon unrelated=gParties[0][0];
  Place(branch+1);Research(11);Preserved(&before.helixExpedition);
  assert(save3.helixExpedition.version==2&&save3.helixExpedition.reserved[0]==1);
  assert(save3.helixExpedition.reserved[1]==branch&&ResearchCount(&save3.helixExpedition,2)==1);
  assert(gParties[0][1].box.pp[0]==28&&!memcmp(&unrelated,&gParties[0][0],sizeof(unrelated)));
  assert(!HelixFieldResearchAvailable(11,0));assert(!HelixFieldResearchCommit(11,0));
  struct HelixExpeditionSave loaded=save3.helixExpedition,read;
  ClearHelixExpeditionPreview();save3.helixExpedition=loaded;assert(HelixExpeditionRead(&read));
  Place(4);Research(12);Preserved(&before.helixExpedition);assert(berries==1);
  assert(!save3.helixExpedition.reserved[0]&&ResearchCount(&save3.helixExpedition,4)==1);
  assert(!HelixFieldResearchCommit(12,0));
  Place(branch+1);Research(11);Place(4);assert(!HelixFieldResearchAvailable(12,0));
  berries=0;Research(12);assert(berries==1&&ResearchCount(&save3.helixExpedition,4)==2);
  assert(!memcmp(before.unrelated,save3.unrelated,sizeof(before.unrelated)));
  assert(!memcmp(before.tail,save3.tail,sizeof(before.tail)));
 }
}
static void Migration(void){
 Begin(1,1);struct HelixExpeditionSave original=save3.helixExpedition,read;
 for(u16 byte=0;byte<8;byte++)for(u16 value=1;value<256;value++){
  save3.helixExpedition=original;save3.helixExpedition.reserved[byte]=value;
  save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);
  struct SaveBlock3 before=save3;assert(!HelixExpeditionRead(&read));assert(!HelixFieldResearchPrepare(11,0));assert(!memcmp(&before,&save3,sizeof(before)));
 }
 save3.helixExpedition=original;Place(2);Research(11);original=save3.helixExpedition;
 for(u16 version=0;version<256;version++)if(version!=2){
  save3.helixExpedition=original;save3.helixExpedition.version=version;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);assert(!HelixExpeditionRead(&read));
 }
 for(u16 byte=0;byte<64;byte++)for(u16 bit=0;bit<8;bit++){
  save3.helixExpedition=original;((u8 *)&save3.helixExpedition)[byte]^=1u<<bit;assert(!HelixExpeditionRead(&read));
 }
 save3.helixExpedition=original;save3.helixExpedition.reserved[4]=2;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);assert(!HelixExpeditionRead(&read));
}
static void Guards(void){
 for(u16 which=0;which<11;which++){
  Begin(1,1);Place(2);assert(HelixFieldResearchPrepare(11,0));
  if(which==0)ClearHelixExpeditionPreview();
  if(which==1)gParties[0][1].box.pp[0]=1;
  if(which==2)gParties[0][1].box.moves[0]=34;
  if(which==3)gParties[0][1].hp=0;
  if(which==4)Place(3);
  if(which==5)save2.playerTrainerId[0]++;
  if(which==6)save3.helixUniversal.namespace[0]++;
  if(which==7)save1.filler1[0]++;
  if(which==8)ownerValid=false;
  if(which==9)founderPresent=false;
  if(which==10)gMain.inBattle=true;
  struct SaveBlock3 before=save3;struct Pokemon mons[6];memcpy(mons,gParties[0],sizeof(mons));
  assert(!HelixFieldResearchCommit(11,0));assert(!memcmp(&before,&save3,sizeof(before)));assert(!memcmp(mons,gParties[0],sizeof(mons)));
 }
 Begin(1,1);Place(2);assert(!HelixFieldResearchPrepare(11,1));assert(!HelixFieldResearchPrepare(13,0));
 Research(11);Place(4);assert(HelixFieldResearchPrepare(12,0));bagSpace=false;
 struct HelixExpeditionSave before=save3.helixExpedition;assert(!HelixFieldResearchCommit(12,0));assert(!memcmp(&before,&save3.helixExpedition,64)&&!berries);
 bagSpace=true;assert(HelixFieldResearchPrepare(12,0));bagCommit=false;assert(!HelixFieldResearchCommit(12,0));assert(!memcmp(&before,&save3.helixExpedition,64)&&!berries);
 bagCommit=true;save3.helixExpedition.revision=65535;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);assert(!HelixFieldResearchPrepare(12,0));
}
static void Capture(void){
 u32 h[32]={0};Begin(1,1);Place(2);HelixFieldResearchCapture(h);
 assert(h[23]==HELIX_FIELD_RESEARCH_MAGIC&&h[26]==0&&h[27]==0&&h[28]==0&&h[29]==63&&h[30]==33&&h[31]==30);
 Research(11);memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(h[26]==1&&h[27]==1&&h[31]==28);
 Place(4);Research(12);memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(h[26]==0&&h[27]==1&&h[28]==1&&h[29]==79);
 save3.helixExpedition.revision=65535;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);
 memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(h[29]==207);
 save3.helixExpedition.crc^=1;memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(h[23]==HELIX_FIELD_RESEARCH_MAGIC);for(u16 i=26;i<32;i++)assert(!h[i]);
}
static void LastCycle(void){
 for(u16 founder=1;founder<=2;founder++)for(u16 branch=1;branch<=2;branch++){
  u32 h[32]={0};Begin(founder,branch);Place(branch+1);
  save3.helixExpedition.revision=65534;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);
  struct SaveBlock3 before=save3;u8 pp=gParties[0][founderSlot].box.pp[0];
  assert(!HelixFieldResearchAvailable(11,0));assert(!HelixFieldResearchPrepare(11,0));
  assert(!HelixFieldResearchCommit(11,0));assert(!memcmp(&before,&save3,sizeof(before)));
  assert(pp==gParties[0][founderSlot].box.pp[0]);HelixFieldResearchCapture(h);assert(h[29]&128);
  save3.helixExpedition.revision=65533;save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);
  memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(!(h[29]&128));
  assert(HelixFieldResearchPrepare(11,0));ClearHelixExpeditionPreview();assert(!HelixFieldResearchCommit(11,0));
  assert(save3.helixExpedition.revision==65533&&gParties[0][founderSlot].box.pp[0]==pp);
  Research(11);assert(save3.helixExpedition.revision==65534&&save3.helixExpedition.reserved[0]==1);
  before=save3;
  const u16 legacyActions[]={2,8,9,10};
  for(u16 i=0;i<ARRAY_COUNT(legacyActions);i++){
   Place(legacyActions[i]==8?3:2);gSpecialVar_0x8006=legacyActions[i];
   PrepareHelixExpeditionAction();assert(!gSpecialVar_Result);
   CommitHelixExpeditionAction();assert(!gSpecialVar_Result);
   assert(!memcmp(&before,&save3,sizeof(before)));
  }
  Place(4);memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(!(h[29]&128));
  before=save3;assert(HelixFieldResearchPrepare(12,0));ClearHelixExpeditionPreview();
  assert(!HelixFieldResearchCommit(12,0));assert(!memcmp(&before,&save3,sizeof(before))&&!berries);
  Research(12);assert(save3.helixExpedition.revision==65535&&!save3.helixExpedition.reserved[0]&&berries==1);
  assert(gParties[0][founderSlot].box.pp[0]==pp-2);
  struct HelixExpeditionSave read;assert(HelixExpeditionRead(&read));
  memset(h,0,sizeof(h));HelixFieldResearchCapture(h);assert(h[29]&128);
  Place(branch+1);assert(!HelixFieldResearchAvailable(11,0));assert(!HelixFieldResearchCommit(12,0));
 }
}
static u32 CommitResearch(void *value){return HelixFieldResearchCommit(*(u16 *)value,0);}
static void Receipt(void){
 struct HelixContentStorage store={0};u8 id[16]={1},hash[32]={2};u32 slot;u16 cap=11;
 store.magic=HELIX_CONTENT_STORAGE_MAGIC;store.version=5;store.bytes=256;store.mutationRevision=1;store.nextSerial=1;store.storeId[0]=1;store.crc=HelixContentStorage_Crc(&store);
 assert(HelixContentStorage_Admit(&store,1,id,hash,1,&slot)==HELIX_STORAGE_OK);
 Begin(1,1);Place(2);assert(HelixFieldResearchPrepare(11,0));
 assert(HelixContentStorage_StageSegmentEffect(&store,slot,1,0,0,7,9)==HELIX_STORAGE_OK);
 assert(HelixContentStorage_CommitSegmentEffect(&store,slot,1,0,0,7,9,CommitResearch,&cap)==HELIX_STORAGE_OK);
 struct HelixExpeditionSave before=save3.helixExpedition;u8 pp=gParties[0][1].box.pp[0];
 assert(HelixContentStorage_CommitSegmentEffect(&store,slot,1,0,0,7,9,CommitResearch,&cap)==HELIX_STORAGE_ALREADY);
 assert(!memcmp(&before,&save3.helixExpedition,64)&&pp==gParties[0][1].box.pp[0]);
 Place(4);cap=12;assert(HelixFieldResearchPrepare(12,0));
 assert(HelixContentStorage_StageSegmentEffect(&store,slot,1,0,1,7,10)==HELIX_STORAGE_OK);
 assert(HelixContentStorage_CommitSegmentEffect(&store,slot,1,0,1,7,10,CommitResearch,&cap)==HELIX_STORAGE_OK);
 assert(HelixContentStorage_CommitSegmentEffect(&store,slot,1,0,1,7,10,CommitResearch,&cap)==HELIX_STORAGE_ALREADY&&berries==1);
 assert(HelixContentStorage_BindSave(&store,42)==HELIX_STORAGE_OK);
 struct HelixContentStorage ordinary=store;ClearHelixExpeditionPreview();store=ordinary;
 assert(HelixContentStorage_CancelPending(&store)==HELIX_STORAGE_ALREADY);
 assert(HelixContentStorage_CommitSegmentEffect(&store,slot,1,0,1,7,10,CommitResearch,&cap)==HELIX_STORAGE_ALREADY&&berries==1);
}
int main(int argc,char **argv){assert(argc==2);switch(atoi(argv[1])){case 0:Lifecycle();break;case 1:Migration();break;case 2:Guards();break;case 3:Capture();break;case 4:Receipt();break;case 5:LastCycle();break;default:assert(0);}return 0;}
'''


class FieldResearchNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("clang") or shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("C compiler unavailable")
        cls.tmp = tempfile.TemporaryDirectory(prefix="field-research-native-")
        directory = Path(cls.tmp.name)
        native_root = Path(os.environ["HELIX_FIELD_RESEARCH_NATIVE"]) if "HELIX_FIELD_RESEARCH_NATIVE" in os.environ else ROOT
        storage_header = native_root / ("include/helix_content_storage.h" if native_root != ROOT else "gameplay/native/helix_content_storage.h")
        storage_source = native_root / ("src/helix_content_storage.c" if native_root != ROOT else "gameplay/native/helix_content_storage.c")
        text = '#define HELIX_CONTENT_STORAGE_HOST\n#include "helix_content_storage.h"\n'
        text += "#include <stdbool.h>\ntypedef bool bool32;\n" + native("include/helix_expedition.h") + SCAFFOLD
        text += native("src/helix_expedition.c") + CASES
        source = directory / "test.c"
        source.write_text(text)
        cls.binary = directory / "test"
        completed = subprocess.run([compiler, "-std=c11", "-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-DHELIX_CONTENT_STORAGE_HOST", "-I", str(storage_header.parent), str(source), str(storage_source), "-o", str(cls.binary)], text=True, capture_output=True)
        if completed.returncode:
            raise AssertionError(completed.stdout + completed.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_case(self, index: int):
        result = subprocess.run([str(self.binary), str(index)], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_both_founders_and_research_branches_renew_without_rewriting_original_study(self):
        self.run_case(0)

    def test_strict_v1_reserved_audit_v2_shape_and_corruption(self):
        self.run_case(1)

    def test_cancellation_stale_founder_resource_location_full_bag_and_exhaustion(self):
        self.run_case(2)

    def test_context_reports_actual_cargo_resources_and_unknown_save(self):
        self.run_case(3)

    def test_production_hcs_commit_receipts_survive_copy_and_refuse_duplicate_rewards(self):
        self.run_case(4)

    def test_final_cycle_reserves_processing_revision_and_cancel_spends_nothing(self):
        self.run_case(5)

    def test_new_bilingual_native_confirmations_fit_actual_font(self):
        from game_agents.npc_quest_generator import _native_widths
        widths = _native_widths()
        source = native("src/helix_expedition.c").split("void HelixFieldResearchBuffer(", 1)[1].split("static const u8 *const sExpPages", 1)[0]
        strings = re.findall(r'EXP_PAIR\(\s*"((?:[^"\\]|\\.)*)",\s*"((?:[^"\\]|\\.)*)"\)', source)
        self.assertEqual(len(strings), 5)
        for pair in strings:
            for literal in pair:
                literal = literal.replace("{STR_VAR_1}", "W" * 16)
                for line in re.split(r"\\[nflp]|\$", literal):
                    if line:
                        self.assertFalse(set(line) - widths.keys(), line)
                        self.assertLessEqual(8 + sum(widths[c] for c in line), 208, line)
