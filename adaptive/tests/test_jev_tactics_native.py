"""Execute actual optional coach C with UBSan and byte guards for engine state.

UI rendering is stubbed; font dimensions use target assets. ROM screenshots remain
an independent acceptance gate. This test never executes a battle action.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import test_jev_native_snapshot as observer

ROOT = Path(__file__).resolve().parents[1]
UI_STUB = r'''
#define _(x) x
#define A_BUTTON 1
#define B_BUTTON 2
#define SELECT_BUTTON 4
#define DPAD_RIGHT 16
#define DPAD_LEFT 32
#define R_BUTTON 256
#define JOY_NEW(key) (gMain.newKeys & (key))
#define B_WIN_MOVE_DESCRIPTION 24
#define PIXEL_FILL(value) (value)
#define COPYWIN_GFX 2
#define COPYWIN_FULL 3
#define STR_CONV_MODE_LEFT_ALIGN 0
extern void *gSaveBlock3Ptr;
u16 HelixPreferences_LoadLanguage(void);
const u8 *GetMoveName(u32 move);
u32 GetMovePower(u32 move);
u8 *StringCopy(u8 *dst,const u8 *src);
u8 *StringAppend(u8 *dst,const u8 *src);
u8 *ConvertIntToDecimalStringN(u8 *dst,u32 value,u32 mode,u32 digits);
void FillWindowPixelBuffer(u8 window,u8 value);
void ClearStdWindowAndFrame(u8 window,bool8 copy);
void CopyWindowToVram(u8 window,u8 mode);
void LoadMessageBoxAndBorderGfx(void);
void DrawStdWindowFrame(u8 window,bool8 copy);
void BattlePutTextOnWindow(const u8 *text,u8 window);
'''

UI = r'''
#include "helix_tactics.h"
#include "helix_field_decisions.h"
#include <stdio.h>
void *gSaveBlock3Ptr=(void*)1;
static u16 language;
static u32 drawn,hidden,powerOverride;
static bool32 clearedTilemapNeedsUpload;
static bool32 externalAvailable;
static u16 externalDecision,externalSource;
static u32 published,cancelled;
static struct HelixFieldDecisionSnapshot externalRequest;
static struct HelixFieldBattleTail externalTail;
bool32 HelixFieldPublishExternal(struct HelixFieldDecisionSnapshot *request,const struct HelixFieldBattleTail *tail,u16 frames) {
 assert(request->kind==7&&request->policyVersion==1&&frames==30&&tail->battler==0&&tail->style==0);
 assert(request->legalMask==(tail->playerLegalMask<<11)&&request->stateHash==gHelixDecisionSnapshot.stateHash);
 assert(request->fallbackId>=11&&request->fallbackId<=14&&(request->legalMask&(1u<<request->fallbackId)));
 if(!externalAvailable)return FALSE;
 request->sequence=request->sequenceEnd=2;request->requestId=++published;
 request->publishedFrame=gMain.vblankCounter1;request->deadlineFrame=gMain.vblankCounter1+frames;
 externalRequest=*request;externalTail=*tail;return TRUE;
}
u16 HelixFieldPollExternal(const struct HelixFieldDecisionSnapshot *request,u16 *source) {
 assert(!memcmp(request,&externalRequest,sizeof(*request)));*source=externalSource;
 if(gMain.vblankCounter1>=request->deadlineFrame)return 65535;
 return externalDecision;
}
void HelixFieldCancelExternal(const struct HelixFieldDecisionSnapshot *request) {
 assert(!memcmp(request,&externalRequest,sizeof(*request)));cancelled++;
}
static u8 printed[160];
u16 HelixPreferences_LoadLanguage(void){return language;}
const u8 *GetMoveName(u32 move) {
 switch(move){case 33:return (const u8*)"TACKLE";case 55:return (const u8*)"WATER GUN";case 93:return (const u8*)"CONFUSION";
 case 45:return (const u8*)"GROWL";case 106:return (const u8*)"HARDEN";case 129:return (const u8*)"SWIFT";default:assert(0);return 0;}
}
u32 GetMovePower(u32 move){if(powerOverride)return powerOverride;switch(move){case 33:case 55:return 40;case 93:return 50;case 129:return 60;default:return 0;}}
u8 *StringCopy(u8 *dst,const u8 *src){strcpy((char*)dst,(const char*)src);return dst+strlen((const char*)dst);}
u8 *StringAppend(u8 *dst,const u8 *src){return StringCopy(dst+strlen((const char*)dst),src);}
u8 *ConvertIntToDecimalStringN(u8 *dst,u32 value,u32 mode,u32 digits){(void)mode;assert(digits==3&&value<=999);sprintf((char*)dst,"%u",value);return dst+strlen((const char*)dst);}
void FillWindowPixelBuffer(u8 window,u8 value){assert(window==24&&value==0);}
void ClearStdWindowAndFrame(u8 window,bool8 copy){assert(window==24&&!copy);hidden++;clearedTilemapNeedsUpload=TRUE;}
void CopyWindowToVram(u8 window,u8 mode){
 assert(window==24&&(mode==COPYWIN_GFX||mode==COPYWIN_FULL));
 // Native ClearStdWindowAndFrame(FALSE) edits the CPU tilemap. GFX-only
 // upload leaves its old frame visible around the newly cleared pixels.
 if(clearedTilemapNeedsUpload){assert(mode==COPYWIN_FULL);clearedTilemapNeedsUpload=FALSE;}
}
void LoadMessageBoxAndBorderGfx(void){}
void DrawStdWindowFrame(u8 window,bool8 copy){assert(window==24&&!copy);}
void BattlePutTextOnWindow(const u8 *text,u8 window){assert(window==24&&strlen((const char*)text)<sizeof(printed));strcpy((char*)printed,(const char*)text);drawn++;}
static void Handle(u16 keys,bool32 expected) {
 struct Inputs before;struct HelixDecisionSnapshot snapshot=gHelixDecisionSnapshot;
 gMain.newKeys=keys;Capture(&before);assert(HelixTacticsHandleInput(0)==expected);Unchanged(&before);
 assert(!memcmp((const void*)&gHelixDecisionSnapshot,&snapshot,sizeof(snapshot)));
 assert(!clearedTilemapNeedsUpload);
}
static void Setup(u16 founder,u16 lang) {
 Fixture();HelixTacticsReset();practiceActive=FALSE;gHelixGenesisResolvedBattlers[0]=founder;language=lang;drawn=hidden=powerOverride=0;
 externalAvailable=FALSE;externalDecision=externalSource=0;published=cancelled=0;
 memset((void*)&gHelixForecastLease,0,sizeof(gHelixForecastLease));
 tick();assert(gHelixDecisionSnapshot.status==1);
}
static void Flow(void) {
 for(u16 founder=1;founder<=2;founder++)for(u16 lang=0;lang<=1;lang++) {
  Setup(founder,lang);Handle(0,0);Handle(SELECT_BUTTON,1);
  assert(gHelixTacticsView.active&&gHelixTacticsView.available&&gHelixTacticsView.source==1&&gHelixTacticsView.language==lang);
  assert(gHelixTacticsView.selectedSlot==2&&gHelixTacticsView.move==93&&gHelixTacticsView.power==50&&gHelixTacticsView.pp==22);
  assert(strstr((const char*)printed,lang?"CONFUSÃO":"CONFUSION"));
  assert(strstr((const char*)printed,lang?"R: amostras":"R: samples"));
  assert(strstr((const char*)printed,"LOCAL:")&&strstr((const char*)printed,"A/B:"));
  assert(drawn==1);Handle(DPAD_RIGHT,1);assert(gHelixTacticsView.active&&drawn==1);
  Handle(A_BUTTON,1);assert(!gHelixTacticsView.active&&gHelixTacticsView.lastExit==HELIX_TACTICS_EXIT_ACCEPT&&hidden==1);
  Handle(0,0);Handle(SELECT_BUTTON,1);Handle(B_BUTTON,1);
  assert(!gHelixTacticsView.active&&gHelixTacticsView.lastExit==HELIX_TACTICS_EXIT_DECLINE&&hidden==2);
  Handle(SELECT_BUTTON,1);Handle(SELECT_BUTTON,1);assert(!gHelixTacticsView.active&&hidden==3);
  Handle(SELECT_BUTTON,1);struct Inputs before;Capture(&before);HelixTacticsReset();Unchanged(&before);
  assert(!gHelixTacticsView.magic&&!gHelixTacticsView.active&&hidden==4&&!clearedTilemapNeedsUpload);
 }
}
static void Unsupported(void) {
 for(u16 which=0;which<8;which++) {
  Setup(1,which%2);
  if(which==0){gBattleMons[0].status1=1;tick();}
  if(which==1){memset(gBattleMons[0].pp,0,4);tick();}
  if(which==2){gBattleMons[0].moves[0]=999;tick();}
  if(which==3){gHelixDecisionSnapshot.sequenceEnd++;}
  if(which==4){gHelixDecisionSnapshot.magic=0;}
  if(which==5){gMain.vblankCounter1++;}
  if(which==6){gHelixDecisionSnapshot.stateHash++;}
  if(which==7){powerOverride=1000;}
  // Corrupt-snapshot checks use direct input byte guard because Coherent()
  // deliberately asserts the observer snapshot itself is valid.
  struct Inputs before;gMain.newKeys=SELECT_BUTTON;Capture(&before);
  assert(HelixTacticsHandleInput(0));struct Inputs after;Capture(&after);assert(!memcmp(&before,&after,sizeof(before)));
  assert(gHelixTacticsView.active&&!gHelixTacticsView.available&&strstr((const char*)printed,which%2?"sem conselho":"unavailable"));
  gMain.newKeys=B_BUTTON;assert(HelixTacticsHandleInput(0));assert(!gHelixTacticsView.active);
 }
 Setup(1,0);gBattleStruct->descriptionSubmenu=1;Handle(SELECT_BUTTON,0);assert(!drawn);
 gBattleStruct->descriptionSubmenu=0;gBattleStruct->zmove.viewing=1;Handle(SELECT_BUTTON,0);assert(!drawn);
 gBattleStruct->zmove.viewing=0;gTrainer.opponentA=999;Handle(SELECT_BUTTON,0);assert(!drawn);
}
static void Stale(void) {
 for(u16 which=0;which<8;which++) {
  Setup(1,0);Handle(SELECT_BUTTON,1);
  if(which==0){gBattleMons[0].pp[2]--;tick();}
  if(which==1){gBattleMons[1].hp--;tick();}
  if(which==2){gBattleMons[1].status1=1;tick();}
  if(which==3){HelixDecisionsBeginBattle();tick();}
  if(which==4){gBattleResults.battleTurnCounter++;tick();}
  if(which==5){gBattleMons[0].pp[2]--; /* changed after observer publication */}
  if(which==6){gBattleMons[1].hp--; /* changed after observer publication */}
  if(which==7){gMain.vblankCounter1++; /* stale observer lease */}
  Handle(A_BUTTON,1);assert(!gHelixTacticsView.active&&gHelixTacticsView.lastExit==HELIX_TACTICS_EXIT_STALE);
 }
 Setup(1,0);Handle(SELECT_BUTTON,1);gBattleControllerExecFlags=0;Handle(A_BUTTON,0);assert(!gHelixTacticsView.active);
}
static void Choice(void) {
 Setup(2,0);gBattleMons[0].pp[2]=0;tick();Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.selectedSlot==0);
 Handle(B_BUTTON,1);gBattleMons[0].pp[0]=0;tick();Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.selectedSlot==1);
 Handle(B_BUTTON,1);gBattleMons[0].pp[1]=0;tick();Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.selectedSlot==3&&gHelixTacticsView.power==0);
 Handle(B_BUTTON,1);gSaveBlock3Ptr=0;Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.language==0);
 Handle(B_BUTTON,1);Setup(1,0);TRAINER_BATTLE_PARAM.opponentA=856;practiceActive=TRUE;
 Handle(SELECT_BUTTON,1);assert(gHelixTacticsView.active&&gHelixTacticsView.available);
 Handle(B_BUTTON,1);practiceActive=FALSE;Handle(SELECT_BUTTON,0);assert(!gHelixTacticsView.active);
}
static void Remote(void) {
 for(u16 lang=0;lang<=1;lang++)for(u16 source=1;source<=2;source++) {
  Setup(1,lang);externalAvailable=TRUE;Handle(SELECT_BUTTON,1);
  assert(gHelixTacticsView.active&&!gHelixTacticsView.available&&gHelixTacticsView.source==4&&published==1&&!cancelled);
  assert(externalTail.playerLegalMask==15&&externalTail.opponentLegalMask==15&&externalTail.turn==gBattleResults.battleTurnCounter);
  assert(!memcmp(externalTail.battlers[0].moves,gBattleMons[0].moves,8));
  Handle(A_BUTTON,1);assert(gHelixTacticsView.active&&gHelixTacticsView.source==4&&!cancelled);
  externalDecision=12;externalSource=source;gMain.vblankCounter1++;tick();Handle(0,1);
  assert(gHelixTacticsView.active&&gHelixTacticsView.available&&gHelixTacticsView.selectedSlot==1&&cancelled==1);
  assert(gHelixTacticsView.source==(source==1?3:2));
  assert(strstr((const char*)printed,source==1?"FIXTURE:":"JEV:"));
  Handle(A_BUTTON,1);assert(!gHelixTacticsView.active&&cancelled==1);
 }
 for(u16 mode=0;mode<7;mode++) {
  Setup(2,mode%2);externalAvailable=TRUE;Handle(SELECT_BUTTON,1);
  if(mode==0){Handle(B_BUTTON,1);assert(!gHelixTacticsView.active&&cancelled==1);externalDecision=12;Handle(0,0);continue;}
  if(mode==1){gBattleMons[0].pp[0]--;tick();Handle(0,1);assert(!gHelixTacticsView.active&&cancelled==1);continue;}
  if(mode==2){gMain.vblankCounter1+=30;tick();}
  if(mode==3)externalDecision=65535;
  if(mode==4)externalDecision=40;
  if(mode==5){externalDecision=12;externalSource=3;}
  if(mode==6){externalDecision=12;externalSource=0;}
  Handle(0,1);assert(gHelixTacticsView.available&&gHelixTacticsView.source==1&&gHelixTacticsView.selectedSlot==2&&cancelled==1);
  Handle(B_BUTTON,1);assert(!gHelixTacticsView.active&&cancelled==1);
 }
 Setup(1,0);externalAvailable=TRUE;Handle(SELECT_BUTTON,1);HelixTacticsReset();assert(cancelled==1&&!gHelixTacticsView.active);
}

static void SampleReply(void) {
 struct HelixForecastRequest r=gHelixForecastRequest;struct HelixForecastReply p={0};
 p.sequence=p.sequenceEnd=2;p.magic=HELIX_FORECAST_MAGIC;p.version=1;p.size=96;
 p.requestId=r.requestId;p.battleEpoch=r.battleEpoch;p.revision=r.revision;p.stateHash=r.stateHash;
 p.snapshotSequence=r.snapshotSequence;p.deadlineFrame=r.deadlineFrame;p.sessionTag=r.sessionTag;p.adapterEpoch=r.adapterEpoch;
 p.selfSlot=r.selfSlot;p.opponentSlot=r.opponentSlot;p.status=1;p.n=256;
 for(u16 i=0;i<4;i++)p.counts[i]=64;
 p.selfLossMax=r.snapshot.battlers[0].hp;p.opponentLossMax=r.snapshot.battlers[1].hp;p.evidenceTag[0]=999;
 gHelixForecastReply=p;
}
static void Forecast(void) {
 for(u16 lang=0;lang<2;lang++) {
  Setup(1,lang);Handle(SELECT_BUTTON,1);Handle(R_BUTTON,1);
  assert(gHelixTacticsForecastView.active&&gHelixTacticsForecastView.status==2&&!gHelixForecastRequest.status);
  assert(strstr((const char*)printed,lang?"sem amostra exata":"no exact sample"));
  Handle(B_BUTTON,1);assert(gHelixTacticsView.active&&!gHelixTacticsForecastView.active);
  gHelixForecastLease=(struct HelixForecastLease){11,22,1,HELIX_FORECAST_LEASE_MAGIC};Handle(R_BUTTON,1);
  assert(gHelixTacticsForecastView.active&&gHelixTacticsForecastView.status==0&&gHelixForecastRequest.status==1);
  assert(gHelixForecastRequest.selfSlot==2&&gHelixForecastRequest.opponentSlot==0);
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==0);SampleReply();Handle(0,1);
  assert(gHelixTacticsForecastView.status==1&&gHelixTacticsForecastView.sample.n==256&&!gHelixForecastRequest.status);
  assert(strstr((const char*)printed,"n=256")&&strstr((const char*)printed,lang?"Se oponente:":"If foe:"));
  assert(strstr((const char*)printed,lang?"CONFUSÃO":"CONFUSION"));
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==1&&strstr((const char*)printed,"0-20"));
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==2&&strstr((const char*)printed,lang?"Ninguém: 64":"Neither: 64")&&strstr((const char*)printed,lang?"Só você: 64":"Player only: 64"));
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==3&&strstr((const char*)printed,lang?"Só oponente: 64":"Opponent only: 64")&&strstr((const char*)printed,lang?"Ambos: 64":"Both: 64"));
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==4&&strstr((const char*)printed,"A/B:"));
  Handle(R_BUTTON,1);assert(gHelixTacticsForecastView.page==0);
  Handle(DPAD_RIGHT,1);assert(gHelixTacticsForecastView.opponentSlot==1&&gHelixForecastRequest.opponentSlot==1&&gHelixTacticsForecastView.status==0);
  Handle(DPAD_LEFT,1);assert(gHelixForecastRequest.opponentSlot==0);
  Handle(A_BUTTON,1);assert(gHelixTacticsView.active&&!gHelixTacticsForecastView.active&&!gHelixForecastRequest.status);
  Handle(A_BUTTON,1);assert(!gHelixTacticsView.active);
 }
 for(u16 mode=0;mode<4;mode++) {
  Setup(2,0);gHelixForecastLease=(struct HelixForecastLease){33,44,1,HELIX_FORECAST_LEASE_MAGIC};
  Handle(SELECT_BUTTON,1);Handle(R_BUTTON,1);SampleReply();
  if(mode==0){gHelixForecastReply.counts[0]++;Handle(0,1);assert(gHelixTacticsForecastView.status==2);}
  if(mode==1){gMain.vblankCounter1+=30;tick();Handle(0,1);assert(gHelixTacticsForecastView.status==2);}
  if(mode==2){gBattleMons[1].hp--;tick();Handle(0,1);assert(!gHelixTacticsView.active&&!gHelixTacticsForecastView.active);}
  if(mode==3){Handle(SELECT_BUTTON,1);assert(!gHelixTacticsView.active&&!gHelixTacticsForecastView.active);}
  assert(!gHelixForecastRequest.status);
 }
 Setup(1,0);gBattleMons[1].pp[0]=gBattleMons[1].pp[1]=0;tick();Handle(SELECT_BUTTON,1);
 gHelixForecastLease=(struct HelixForecastLease){55,66,1,HELIX_FORECAST_LEASE_MAGIC};Handle(R_BUTTON,1);
 assert(gHelixForecastRequest.opponentSlot==2);Handle(DPAD_LEFT,1);assert(gHelixForecastRequest.opponentSlot==3);
}

int main(int argc,char **argv){assert(argc==2);if(!strcmp(argv[1],"flow"))Flow();else if(!strcmp(argv[1],"unavailable"))Unsupported();else if(!strcmp(argv[1],"stale"))Stale();else if(!strcmp(argv[1],"choice"))Choice();else if(!strcmp(argv[1],"remote"))Remote();else if(!strcmp(argv[1],"forecast"))Forecast();else assert(0);return 0;}
'''


class TacticsNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler=shutil.which('clang')
        if compiler is None:raise AssertionError('clang required for native tactics checks')
        cls.temp=tempfile.TemporaryDirectory(prefix='jev-tactics-native-');cls.addClassCleanup(cls.temp.cleanup)
        tmp=Path(cls.temp.name);(tmp/'constants').mkdir()
        declaration,_=observer.volatile_cases()
        stub=re.sub(r'struct Volatiles \{[^}]+\};',declaration,observer.STUB)
        stub=stub.replace('u8 inBattle;','u8 inBattle;u16 newKeys;')
        stub=stub.replace('struct BattleStruct {','struct BattleStruct {u8 descriptionSubmenu;struct {u8 viewing;} zmove;')
        stub=stub.replace('#endif',UI_STUB+'\n#endif')
        (tmp/'global.h').write_text(stub)
        for name in ('battle.h','battle_controllers.h','battle_setup.h','helix_genesis.h','constants/items.h','constants/trainers.h',
                     'battle_message.h','helix_preferences.h','main.h','menu.h','move.h','pokemon.h','string_util.h','text.h','window.h','constants/moves.h'):
            (tmp/name).write_text('#include "global.h"\n')
        (tmp/'main.c').write_text(observer.HARNESS+UI)
        cls.binary=tmp/'test'
        result=subprocess.run([compiler,'-std=gnu17','-Wall','-Wextra','-Werror','-Wno-unused-function','-O1',
            '-fsanitize=undefined','-fno-sanitize-recover=all','-I',str(tmp),'-I',str(ROOT/'jev/native'),
            str(tmp/'main.c'),str(ROOT/'jev/native/helix_decisions.c'),str(ROOT/'jev/native/helix_tactics.c'),str(ROOT/'jev/native/helix_forecast.c'),'-o',str(cls.binary)],
            capture_output=True,text=True,timeout=30)
        if result.returncode:raise AssertionError(result.stderr)

    def case(self,name):
        result=subprocess.run([str(self.binary),name],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_both_founders_languages_acknowledge_decline_return_without_action(self):self.case('flow')
    def test_unsupported_empty_corrupt_and_nested_native_menus(self):self.case('unavailable')
    def test_pp_status_hp_turn_epoch_and_frame_expire_advice_without_executing(self):self.case('stale')
    def test_legal_deterministic_tie_and_single_status_move(self):self.case('choice')
    def test_optional_30_frame_advice_sources_cancel_timeout_and_stale(self):self.case('remote')

    def test_exact_engine_sample_pages_assumptions_cancel_stale_and_no_action(self):self.case('forecast')

    def test_authored_text_fits_existing_native_narrow_window(self):
        font=(ROOT/'game/src/fonts.c').read_text()
        widths=[int(value) for value in re.findall(r'\d+',re.search(r'gFontNarrowLatinGlyphWidths\[\] = \{(.*?)\};',font,re.S)[1])]
        from game_agents.npc_quest_generator import _native_widths
        normal=_native_widths()
        # Existing Helix font aliases preserve accents with the base glyph width.
        mapping={}
        for raw in (ROOT/'game/charmap.txt').read_text().splitlines():
            match=re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b",raw)
            if match:mapping[match[1].replace(r"\'","'")]=int(match[2],16)
        import unicodedata
        def width(char):
            code=mapping[char]
            if widths[code]==0 and char!=' ':
                base=unicodedata.normalize('NFD',char)[0];code=mapping.get(base,code)
            return widths[code]
        texts=re.findall(r'_\("((?:[^"\\]|\\.)*)"\)',(ROOT/'jev/native/helix_tactics.c').read_text())
        for text in texts:
            for line in text.split(r'\n'):
                self.assertFalse(set(line)-normal.keys(),line)
                self.assertLessEqual(sum(width(c) for c in line),144,line)
        for line in ('ENGINE samples n=256 R:page', 'MOTOR amostras n=256 R:pag', 'Perda de HP / n=256 R:pag', 'Contagens KO / n=256 R:pag', 'Se oponente: JATO D’ÁGUA'.replace('’', "'"), 'Opponent: 999-999', 'Só oponente: 256'):
            self.assertLessEqual(sum(width(c) for c in line),144,line)
        for move in ('CONFUSION','CONFUSÃO','WATER GUN',"JATO D'ÁGUA",'ENDURECER'):
            line=move+' PP255 PWR999'
            self.assertLessEqual(sum(width(c) for c in line),144,line)


if __name__=='__main__':unittest.main()
