"""Production-C inventory/receipt tests; no claim of compiled-ROM playability."""
from pathlib import Path
import importlib.util
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from tests.test_rom_helix_quest import native_source as quest_source

ROOT = Path(__file__).resolve().parents[1]

def native_source(*, offline=False):
    """Inventory-only callers retain their own scheduler/SaveBlock2 scaffolding.

    offline=True also compiles the production native scheduler and real model.
    """
    source = quest_source()
    source = source.replace('struct SaveBlock1 {', '''
#define BAG_ITEMS_COUNT 30
#define BAG_KEYITEMS_COUNT 30
#define ITEM_HELIX_READER 874
#define ITEM_HELIX_MEDIUM 875
struct ItemSlot { u16 itemId, quantity; };
struct Bag { struct ItemSlot items[30], keyItems[30]; };
struct SaveBlock1 { struct Bag bag;''', 1)
    source += r'''
static bool labFullItems, labFullKeys, labFailAdd, labFailRemove;
static u16 labAddCalls, labRemoveCalls;
static struct ItemSlot *LabMockPocket(u16 item) { return item==874 ? save1.bag.keyItems : save1.bag.items; }
static bool32 CheckBagHasItem(u16 item,u16 count) { return LabMockPocket(item)[0].itemId==item && LabMockPocket(item)[0].quantity>=count; }
static u16 CountTotalItemQuantityInBag(u16 item) { return LabMockPocket(item)[0].itemId==item ? LabMockPocket(item)[0].quantity : 0; }
static bool32 CheckBagHasSpace(u16 item,u16 count) { (void)count;return !(item==874 ? labFullKeys : labFullItems); }
static bool32 AddBagItem(u16 item,u16 count) {
    labAddCalls++; if(labFailAdd && item==875)return FALSE;
    struct ItemSlot *s=LabMockPocket(item);s[0].itemId=item;s[0].quantity+=count;return TRUE;
}
static bool32 RemoveBagItem(u16 item,u16 count) {
    labRemoveCalls++;if(labFailRemove||!CheckBagHasItem(item,count))return FALSE;
    LabMockPocket(item)[0].quantity-=count;return TRUE;
}
'''
    if offline:
        source = source.replace('static struct { u32 dexNavChain; } save3;',
            'static struct { u32 dexNavChain; struct {u32 namespace[3];} helixUniversal; } save3;')
        source += OFFLINE_SCAFFOLD
    paths = ['game/include/helix_lab_items.h', 'game/src/helix_lab_items.c']
    if offline:
        paths[0:0] = ['game/include/helix_indicator_model.h', 'game/src/helix_indicator_model.c']
    for path in paths:
        text = (ROOT/path).read_text()
        if not offline and path.endswith('helix_lab_items.c'):
            text = text.split('// Native offline execution.', 1)[0]
        source += '\n'+'\n'.join(line for line in text.splitlines()
                                 if not line.startswith('#include')).replace(r'\p',r'\f')
    return source

OFFLINE_SCAFFOLD = r'''
static struct {u8 playerTrainerId[4];} labSave2;
static typeof(labSave2) *gSaveBlock2Ptr=&labSave2;
#define NUM_TASKS 16
#define B_BUTTON 2
static struct {u16 newKeys;} gMain;
#define JOY_NEW(key) (gMain.newKeys & (key))
struct LabOfflineTask {bool isActive;void (*func)(u8);int16_t data[16];};
static struct LabOfflineTask gTasks[NUM_TASKS];
static u16 labCreateCalls,labDestroyCalls,labResumeCalls;
static bool32 FuncIsActiveTask(void (*func)(u8)) {
    for(u8 i=0;i<NUM_TASKS;i++)if(gTasks[i].isActive&&gTasks[i].func==func)return TRUE;
    return FALSE;
}
static u8 CreateTask(void (*func)(u8),u8 priority) {
    assert(priority==8);labCreateCalls++;
    for(u8 i=0;i<NUM_TASKS;i++)if(!gTasks[i].isActive){
        memset(&gTasks[i],0,sizeof(gTasks[i]));gTasks[i].isActive=TRUE;gTasks[i].func=func;return i;
    }
    assert(0);return 0;
}
static void DestroyTask(u8 id) {assert(gTasks[id].isActive);gTasks[id].isActive=FALSE;labDestroyCalls++;}
static void ScriptContext_Enable(void) {labResumeCalls++;}
'''

CASES = r'''
static void LabTestPlace(u16 role) {
    save1.location.mapGroup=75;save1.location.mapNum=role==1?2:0;
    targetX=7+(role==1?4:20);targetY=7+(role==1?5:14);
}
static void LabTestBegin(u16 recipe) {
    PrepareSignalFounder(recipe);memset(&save1.bag,0,sizeof(save1.bag));
    LabWrite(0);ClearHelixLabItemsPreview();LabTestPlace(1);
    save1.vars[255]=0x52DF;save1.flags[6]=0x27;save1.flags[7]=0x61;
    labFullItems=labFullKeys=labFailAdd=labFailRemove=FALSE;labAddCalls=labRemoveCalls=0;
}
static void LabTestAction(u16 action,u16 result) {
    gSpecialVar_0x8006=action;CommitHelixLabItemsAction();assert(gSpecialVar_Result==result);
}
static void LabTestPrepared(u16 recipe,u16 condition,u16 prediction) {
    LabTestBegin(recipe);LabTestAction(1,1);assert(LabRaw()==0x7001);
    LabTestPlace(2);LabTestAction(2,1);assert(LabRaw()==0x7003);
    LabTestPlace(1);LabTestAction(condition+2,1);LabTestAction(prediction+4,1);
    assert(HelixLabItemsValidateRequest(0x7003,condition,prediction));
}
static void LabTestWords(void) {
    const u16 finals[2][4]={{0x7057,0x7067,0x705B,0x706B},{0x70D7,0x70E7,0x70DB,0x70EB}};
    for(u16 recipe=1;recipe<=2;recipe++) {
        LabTestBegin(recipe);u16 valid=0;
        for(u32 word=0;word<65536;word++) {
            u16 expected=word==0?0:word==0x7001?1:word==0x7003?2:0xFFFF;
            for(u16 i=0;i<4;i++)if(word==finals[recipe-1][i])expected=3;
            LabWrite(word);struct SaveBlock1 before=save1;GetHelixLabItemsState();
            assert(gHelixLabItemsView.stage==expected);assert(!memcmp(&before,&save1,sizeof(save1)));
            if(expected!=0xFFFF)valid++;
            else {LabTestAction(1,0);assert(LabRaw()==word);}
        }
        assert(valid==7);
    }
}
static void LabTestRoutes(void) {
    for(u16 recipe=1;recipe<=2;recipe++)for(u16 c=1;c<=2;c++)for(u16 p=1;p<=2;p++) {
        LabTestPrepared(recipe,c,p);
        struct Pokemon before[2][PARTY_SIZE];memcpy(before,gParties,sizeof(before));
        assert(!HelixLabItemsApplyResult(0x7003,c,p,3-c));assert(labRemoveCalls==0);
        assert(HelixLabItemsApplyResult(0x7003,c,p,c));
        assert(LabRaw()==(0x7043|(c<<2)|(p<<4)|((recipe-1)<<7)));
        assert(CountTotalItemQuantityInBag(875)==0&&CountTotalItemQuantityInBag(874)==1);
        assert(labAddCalls==2&&labRemoveCalls==1);
        assert(!memcmp(before,gParties,sizeof(before)));
        assert(save1.vars[255]==0x52DF&&save1.flags[6]==0x27&&save1.flags[7]==0x61);
        assert(!HelixLabItemsApplyResult(0x7003,c,p,c));LabTestAction(1,0);
        assert(labRemoveCalls==1&&labAddCalls==2);
        ClearHelixLabItemsPreview();GetHelixLabItemsState();assert(gHelixLabItemsView.stage==3);
        assert(gHelixLabItemsView.condition==c&&gHelixLabItemsView.prediction==p);
        for(u16 language=0;language<2;language++)for(u16 page=23;page<=25;page++) {
            gHelixSettingsView.language=language;gSpecialVar_0x8005=page;BufferHelixLabItemsText();
            // Optional explanations span multiple short pages; the native buffer
            // and this harness both hold 0x3E8 bytes. Pixel bounds are checked separately.
            assert(strlen((const char*)gStringVar4)>20&&strlen((const char*)gStringVar4)<sizeof(gStringVar4));
        }
    }
}
static void LabTestFailures(void) {
    for(u16 full=0;full<3;full++) {
        LabTestBegin(1);labFullItems=full==0;labFullKeys=full==1;labFailAdd=full==2;
        struct Bag before=save1.bag;LabTestAction(1,0);
        assert(LabRaw()==0&&!memcmp(&before,&save1.bag,sizeof(before)));
    }
    LabTestBegin(1);save1.vars[255]=0x5207;LabTestAction(1,0);assert(labAddCalls==0);
    for(u16 bad=0;bad<8;bad++) {
        LabTestPrepared(1,1,2);
        if(bad==0)ClearHelixLabItemsPreview();
        if(bad==1)LabTestPlace(2);
        if(bad==2)save1.vars[255]=0x5207;
        if(bad==3)LabMockPocket(875)[0].quantity=0;
        if(bad==4)LabMockPocket(874)[0].quantity=0;
        if(bad==5)gParties[0][0].hp=0;
        if(bad==6)gParties[0][0].box.xp++;
        if(bad==7)LabWrite(0x7001);
        struct Bag before=save1.bag;u16 raw=LabRaw();
        assert(!HelixLabItemsApplyResult(0x7003,1,2,1));
        assert(LabRaw()==raw&&!memcmp(&before,&save1.bag,sizeof(before))&&labRemoveCalls==0);
    }
    LabTestPrepared(1,1,2);labFailRemove=TRUE;
    assert(!HelixLabItemsApplyResult(0x7003,1,2,1));assert(LabRaw()==0x7003);
    assert(CountTotalItemQuantityInBag(875)==1);
    labFailRemove=FALSE;assert(HelixLabItemsApplyResult(0x7003,1,2,1));
}
static void LabTestEvents(void) {
    const u16 yes[]={1}, no[]={0};
    for(u16 recipe=1;recipe<=2;recipe++) {
        LabTestBegin(recipe);LabEvent(LAB_ENTRY_MIRA,1,no);assert(!LabRaw()&&!labAddCalls);
        LabEvent(LAB_ENTRY_MIRA,1,yes);assert(LabRaw()==0x7001&&labAddCalls==2);
        LabTestPlace(2);LabEvent(LAB_ENTRY_ADA,0,NULL);assert(LabRaw()==0x7003);
        LabTestPlace(1);
        const u16 cancel1[]={127},cancel2[]={0,127},cancel3[]={0,1,0};
        LabEvent(LAB_ENTRY_MIRA,1,cancel1);LabEvent(LAB_ENTRY_MIRA,2,cancel2);
        LabEvent(LAB_ENTRY_MIRA,3,cancel3);assert(LabRaw()==0x7003&&!labRemoveCalls);
        const u16 execute[]={recipe-1,1,1};
        labEventCancelAt=1;LabEvent(LAB_ENTRY_MIRA,3,execute);assert(LabRaw()==0x7003&&!labRemoveCalls);
        labEventCancelAt=0;labEventNoTask=TRUE;LabEvent(LAB_ENTRY_MIRA,3,execute);
        assert(LabRaw()==0x7003&&!labRemoveCalls);
        labEventNoTask=FALSE;LabEvent(LAB_ENTRY_MIRA,3,execute);assert(gHelixLabItemsView.stage==3&&labRemoveCalls==1);
        LabEvent(LAB_ENTRY_MIRA,0,NULL);assert(labRemoveCalls==1&&labAddCalls==2);
        LabTestPlace(2);LabEvent(LAB_ENTRY_ADA,0,NULL);assert(labRemoveCalls==1);
    }
}
static void NativeTick(void) {
    for(u8 i=0;i<NUM_TASKS;i++)
        if(gTasks[i].isActive&&gTasks[i].func==Task_HelixLabNativeSimulation)gTasks[i].func(i);
}
static void NativeBegin(u16 recipe,u16 condition,u16 prediction) {
    memset(gTasks,0,sizeof(gTasks));memset(&labSave2,0,sizeof(labSave2));memset(&save3,0,sizeof(save3));
    labSave2.playerTrainerId[0]=0xA5;save3.helixUniversal.namespace[0]=0x11223344;
    gMain.newKeys=0;labCreateCalls=labDestroyCalls=labResumeCalls=0;
    LabTestPrepared(recipe,condition,prediction);
    StartHelixLabNativeSimulation();assert(gSpecialVar_Result==99&&labCreateCalls==1);
}
static void NativeNotConsumed(u16 raw,u16 code) {
    assert(LabRaw()==raw&&CountTotalItemQuantityInBag(875)==1&&CountTotalItemQuantityInBag(874)==1);
    assert(labRemoveCalls==0&&gHelixLabNativeLastResult==code&&gSpecialVar_Result==0);
    assert(labDestroyCalls==1&&labResumeCalls==1&&!FuncIsActiveTask(Task_HelixLabNativeSimulation));
}
static void NativeValid(void) {
    for(u16 r=1;r<=2;r++)for(u16 c=1;c<=2;c++)for(u16 p=1;p<=2;p++) {
        NativeBegin(r,c,p);struct SignalSnapshot before;TakeSignalSnapshot(&before);
        for(u16 frame=1;frame<90;frame++){NativeTick();assert(!labRemoveCalls&&!labResumeCalls);}
        NativeTick();assert(gHelixLabNativeLastResult==1&&gSpecialVar_Result==1);
        assert(LabRaw()==(0x7043|(c<<2)|(p<<4)|((r-1)<<7)));
        assert(CountTotalItemQuantityInBag(875)==0&&CountTotalItemQuantityInBag(874)==1&&labRemoveCalls==1);
        assert(labDestroyCalls==1&&labResumeCalls==1);
        before.save.flags[8]=save1.flags[8];before.save.flags[9]=save1.flags[9];before.save.bag=save1.bag;
        AssertSignalSnapshot(&before);
        StartHelixLabNativeSimulation();NativeTick();assert(gSpecialVar_Result==0&&labRemoveCalls==1&&labCreateCalls==1);
    }
}
static void NativeCancel(void) {
    for(u16 lastFrame=1;lastFrame<=90;lastFrame++) {
        NativeBegin(1,1,2);
        for(u16 frame=1;frame<lastFrame;frame++)NativeTick();
        gMain.newKeys=B_BUTTON;NativeTick();NativeNotConsumed(0x7003,2);
        for(u16 language=0;language<2;language++) {
            gHelixSettingsView.language=language;gSpecialVar_0x8005=11;BufferHelixLabItemsText();
            assert(!strcmp((const char*)gStringVar4,(const char*)sLabPages[12][language]));
        }
        gMain.newKeys=0;NativeTick();assert(!labRemoveCalls&&labResumeCalls==1);
    }
}
static void NativeStale(void) {
    // Every byte of save/lineage identity is bound, not just its first word.
    for(u16 byte=0;byte<68;byte++) {
        NativeBegin(1,2,1);
        if(byte<4)labSave2.playerTrainerId[byte]^=1;
        else if(byte<16)((u8*)save3.helixUniversal.namespace)[byte-4]^=1;
        else save1.filler1[byte-16]^=1;
        NativeTick();NativeNotConsumed(0x7003,3);
    }
    for(u16 mutation=0;mutation<9;mutation++) {
        NativeBegin(2,2,2);
        if(mutation==0)gParties[0][0].box.xp++;
        if(mutation==1)LabWrite(0x7001);
        if(mutation==2)gParties[0][0].hp=0;
        if(mutation==3)LabTestPlace(2);
        if(mutation==4)save1.vars[255]=0x5207;
        if(mutation==5)ClearHelixLabItemsPreview();
        if(mutation==6)LabMockPocket(874)[0].quantity=0;
        if(mutation==7)LabMockPocket(875)[0].quantity=0;
        if(mutation==8)gHelixLabItemsView.prediction=1;
        struct Bag bag=save1.bag;u16 raw=LabRaw();NativeTick();
        assert(LabRaw()==raw&&!memcmp(&bag,&save1.bag,sizeof(bag))&&!labRemoveCalls);
        assert(gHelixLabNativeLastResult==3&&labDestroyCalls==1&&labResumeCalls==1);
    }
    NativeBegin(1,1,1);labFailRemove=TRUE;
    for(u16 frame=0;frame<90;frame++)NativeTick();
    assert(LabRaw()==0x7003&&CountTotalItemQuantityInBag(875)==1&&gHelixLabNativeLastResult==3);
    assert(labRemoveCalls==1&&labResumeCalls==1);
}
static void NativeCapacity(void) {
    NativeBegin(1,1,1);typeof(sLabNativeContext) context=sLabNativeContext;
    StartHelixLabNativeSimulation();assert(gSpecialVar_Result==0&&labCreateCalls==1);
    assert(!memcmp(&context,&sLabNativeContext,sizeof(context)));
    for(u16 frame=0;frame<90;frame++)NativeTick();assert(labRemoveCalls==1);
    LabTestPrepared(1,1,1);memset(gTasks,0,sizeof(gTasks));
    for(u16 i=0;i<NUM_TASKS;i++){gTasks[i].isActive=TRUE;gTasks[i].data[0]=100+i;}
    struct LabOfflineTask before[NUM_TASKS];memcpy(before,gTasks,sizeof(before));
    u16 calls=labCreateCalls;StartHelixLabNativeSimulation();
    assert(gSpecialVar_Result==0&&gHelixLabNativeLastResult==5&&labCreateCalls==calls&&!labRemoveCalls);
    assert(!memcmp(before,gTasks,sizeof(before)));memset(gTasks,0,sizeof(gTasks));
}
int main(int argc,char **argv) {
    assert(argc==2);
    if(!strcmp(argv[1],"words"))LabTestWords();
    else if(!strcmp(argv[1],"routes"))LabTestRoutes();
    else if(!strcmp(argv[1],"failures"))LabTestFailures();
    else if(!strcmp(argv[1],"events"))LabTestEvents();
    else if(!strcmp(argv[1],"native-valid"))NativeValid();
    else if(!strcmp(argv[1],"native-cancel"))NativeCancel();
    else if(!strcmp(argv[1],"native-stale"))NativeStale();
    else if(!strcmp(argv[1],"native-capacity"))NativeCapacity();
    else assert(0);
    return 0;
}
'''

def event_driver():
    source=(ROOT/'game/data/scripts/helix_lab_items.inc').read_text()
    labels,commands={},[]
    for raw in source.splitlines():
        line=raw.split('@',1)[0].strip()
        if not line:continue
        if line.endswith(':'):labels[line.rstrip(':')]=len(commands)
        else:
            op,_,args=line.partition(' ')
            commands.append((op,[s.strip() for s in args.split(',')]))
    def value(v):
        if v=='YES':return '1'
        if v=='VAR_RESULT':return 'gSpecialVar_Result'
        if re.fullmatch(r'VAR_0x800[5-9]',v):return v.replace('VAR_','gSpecialVar_')
        if v.isdigit():return v
        raise AssertionError(v)
    cases=[]
    for i,(op,args) in enumerate(commands):
        if op in ('lock','lockall'):body='labEventLocked=TRUE;'
        elif op=='releaseall':body='labEventLocked=FALSE;'
        elif op in ('faceplayer','closemessage','waitmessage','message'):body=''
        elif op=='setvar':body=f'{value(args[0])}={value(args[1])};'
        elif op=='goto':body=f'pc={labels[args[0]]};continue;'
        elif op in ('goto_if_eq','goto_if_ne'):
            operator='==' if op.endswith('eq') else '!='
            body=f'if({value(args[0])}{operator}{value(args[1])}){{pc={labels[args[2]]};continue;}}'
        elif op=='call':body=f'assert(depth<8);stack[depth++]={i+1};pc={labels[args[0]]};continue;'
        elif op=='return':body='assert(depth);pc=stack[--depth];continue;'
        elif op=='end':body='assert(!depth&&!labEventLocked&&!labEventPending&&!gHelixLabItemsView.prepared);assert(index==count);return;'
        elif op=='msgbox':
            body='assert(index<count);gSpecialVar_Result=answers[index++];' if args[1]=='MSGBOX_YESNO' else ''
        elif op=='waitstate':body='''if(labEventPending){labEventPending=FALSE;
            for(u16 frame=1;frame<=90;frame++){
                gMain.newKeys=frame==labEventCancelAt?B_BUTTON:0;
                for(u8 task=0;task<NUM_TASKS;task++)if(gTasks[task].isActive)gTasks[task].func(task);
            }
            gMain.newKeys=0;assert(!FuncIsActiveTask(Task_HelixLabNativeSimulation));}'''
        elif op=='special':
            if args[0]=='StartHelixLabNativeSimulation':body='''
                if(labEventNoTask)for(u8 task=0;task<NUM_TASKS;task++)gTasks[task].isActive=TRUE;
                StartHelixLabNativeSimulation();labEventPending=gSpecialVar_Result==99;
                if(labEventNoTask)memset(gTasks,0,sizeof(gTasks));'''
            else:
                assert args[0] in {'GetHelixLabItemsState','ClearHelixLabItemsPreview','GetHelixRegionState',
                    'CommitHelixLabItemsAction','BufferHelixLabItemsText','ShowHelixLabItemsMenu'}
                body=args[0]+'();'
                if args[0]=='ShowHelixLabItemsMenu':body+='assert(index<count);gSpecialVar_Result=answers[index++];'
        else:raise AssertionError(op)
        cases.append(f'case {i}: {body} pc={i+1};break;')
    defines='\n'.join(f'#define LAB_ENTRY_{label.rsplit("_",1)[-1].upper()} {pc}'
                      for label,pc in labels.items() if label.startswith('HelixLabItems_EventScript_'))
    return defines+'''
static bool labEventLocked,labEventPending,labEventNoTask;
static u16 labEventCancelAt;
static void LabEvent(u16 pc,u16 count,const u16 *answers) {
    u16 stack[8],depth=0,index=0;
    for(u32 steps=0;steps<1000;steps++)switch(pc){
'''+ '\n'.join(cases)+'''\n default:assert(0);}
    assert(0);
}
'''

class LabItemsNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='helix-lab-native-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.binary=Path(cls.temp.name)/'cases'
        path=Path(cls.temp.name)/'cases.c';path.write_text(native_source(offline=True)+'\n'+event_driver()+CASES)
        result=subprocess.run([shutil.which('clang'),'-std=gnu17','-Wall','-Wextra','-Werror',
            '-Wno-unused-variable','-Wno-unused-function','-Wno-unused-parameter','-fsanitize=undefined',
            '-fno-sanitize-recover=all','-O1',str(path),'-o',str(cls.binary)],capture_output=True,text=True)
        if result.returncode:raise AssertionError(result.stderr)

    def case(self,name):
        result=subprocess.run([str(self.binary),name],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_all_words_each_founder_are_independently_allowlisted(self):self.case('words')
    def test_eight_outcomes_cost_once_preserve_identity_and_read_offline(self):self.case('routes')
    def test_full_bag_partial_grant_stale_preview_and_missing_inputs_are_atomic(self):self.case('failures')
    def test_actual_scripts_refusal_cancellations_native_no_task_and_replay(self):self.case('events')
    def test_native_eight_outcomes_after_90_frames_use_real_model_and_preserve_identity(self):self.case('native-valid')
    def test_native_cancellation_wins_at_every_preparation_frame(self):self.case('native-cancel')
    def test_native_save_lineage_context_and_material_are_revalidated(self):self.case('native-stale')
    def test_native_task_capacity_duplicate_and_replay_preserve_others(self):self.case('native-capacity')

    def test_new_npcs_have_walkable_approaches_and_do_not_overlap(self):
        import json
        for name,xy,approach,width in [('HelixResearchPost',(4,5),(4,6),12),('HelixFieldVillage',(20,14),(20,15),32)]:
            data=json.loads((ROOT/'game/data/maps'/name/'map.json').read_text())
            objects=data['object_events']
            self.assertEqual(sum((o['x'],o['y'])==xy for o in objects),1)
            payload=(ROOT/'game/data/layouts'/name/'map.bin').read_bytes()
            tiles=struct.unpack('<'+'H'*(len(payload)//2),payload)
            for x,y in [xy,approach]:self.assertEqual((tiles[y*width+x]>>10)&3,0)
            self.assertNotIn(approach,[(o['x'],o['y']) for o in objects])

    def test_native_text_fits_actual_font_and_names_fit_bag(self):
        font=(ROOT/'game/src/fonts.c').read_text()
        widths=[int(v) for v in re.findall(r'\d+',re.search(r'gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};',font,re.S)[1])]
        chars={}
        for line in (ROOT/'game/charmap.txt').read_text().splitlines():
            m=re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b",line)
            if m:chars[m[1].replace(r"\'","'")]=int(m[2],16)
        src=(ROOT/'game/src/helix_lab_items.c').read_text()
        src='\n'.join(s for s in src.splitlines() if not s.startswith('#include'))
        for literal in re.findall(r'"((?:[^"\\]|\\.)*)"',src):
            for line in re.split(r'\\[npl]|\$',literal):
                if line:self.assertLessEqual(8+sum(widths[chars[c]] for c in line),208,line)
        descriptions=src.split('const u8 *HelixLabItemsItemDescription',1)[1]
        for literal in re.findall(r'"((?:[^"\\]|\\.)*)"',descriptions):
            for line in re.split(r'\\n',literal):
                # Actual Bag description window is 14 tiles and starts at x=3.
                self.assertLessEqual(3+sum(widths[chars[c]] for c in line),112,line)

    def test_candidate_patch_has_only_reviewed_items_and_no_capture_mutation(self):
        spec=importlib.util.spec_from_file_location('helix_lab_patch',ROOT/'scripts/helix_lab_items_patch.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        self.assertIn('StartHelixLabNativeSimulation',module.EVENTS)
        self.assertEqual(module.EVENTS.count('special StartHelixLabNativeSimulation'),1)
        self.assertNotIn('special StartHelixLabSimulation',module.EVENTS)
        self.assertIn('goto_if_ne VAR_RESULT, YES, HelixLabItems_Cancelled\n\tsetvar VAR_0x8005, 10',module.EVENTS)
        self.assertEqual(module.narrative_fixture()['provider_requests'],0)
        self.assertNotIn('battle_script_commands.c',(ROOT/'scripts/helix_lab_items_patch.py').read_text())

if __name__=='__main__':unittest.main()
