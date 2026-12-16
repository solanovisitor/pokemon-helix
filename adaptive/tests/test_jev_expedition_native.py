"""Execute the new production C and authored event flow under UBSan.

This is a host-compiled native test, not mGBA/save-file acceptance.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import test_helix_lab_items_native as lab

ROOT = Path(__file__).resolve().parents[1]


def stripped(path):
    return '\n'.join(line for line in (ROOT/path).read_text().splitlines()
                     if not line.startswith('#include')).replace(r'\p', r'\f')


def native_source():
    source = lab.native_source(offline=True)
    old = 'static struct { u32 dexNavChain; struct {u32 namespace[3];} helixUniversal; } save3;'
    assert source.count(old) == 1
    source = source.replace(old, stripped('jev/native/helix_expedition.h') + '''
struct SaveBlock3 { u32 dexNavChain; struct {u32 namespace[3];} helixUniversal;
    u8 helixInterview[4]; struct HelixExpeditionSave helixExpedition;
}; static struct SaveBlock3 save3;''')
    # Production BoxPokemon ABI has eighty bytes; test unknown bytes as well.
    old_mon = 'u8 dynamaxLevel,teraType; u8 nickname[11];'
    assert source.count(old_mon) == 1
    source = source.replace(old_mon, old_mon+' u8 expeditionOpaque[48];')
    source = '#define MON_DATA_PERSONALITY 999\n' + source
    source = source.replace('case MON_DATA_SPECIES: return mon->species;',
        'case MON_DATA_PERSONALITY: return mon->personality;\n    case MON_DATA_SPECIES: return mon->species;')
    # The shared expedition translation unit also contains the versioned field
    # research handler. Legacy tests never invoke those resource operations;
    # their real PP/inventory behavior is exercised in test_field_research_native.
    source = source.replace('static struct {u16 newKeys;} gMain;',
        'static struct {u16 newKeys;bool inBattle;u32 vblankCounter1;} gMain;')
    source += '''
#define ITEM_ORAN_BERRY 520
#define MON_DATA_MOVE1 200
#define MON_DATA_PP1 210
static u8 gPartiesCount[2];
static const u8 *GetMoveName(u16 move) {(void)move;return (const u8 *)"TACKLE";}
'''
    source += '\nvoid StartHelixFieldAdvice(void);void BufferHelixFieldAdvice(void);void ClearHelixFieldAdvice(void);\n'
    source += '#ifndef FIELD_ADVICE_TEST\nvoid StartHelixFieldAdvice(void){gSpecialVar_Result=0;}\nvoid BufferHelixFieldAdvice(void){}\nvoid ClearHelixFieldAdvice(void){}\n#endif\n'
    return source + '\nSTATIC_ASSERT(sizeof(struct BoxPokemon)==80, ExpeditionBoxExtent);\n' + stripped('jev/native/helix_expedition.c')


def event_driver(source_paths=('jev/native/helix_expedition.inc',)):
    labels, commands = {}, []
    for raw in '\n'.join((ROOT/path).read_text() for path in source_paths).splitlines():
        line = raw.split('@', 1)[0].strip()
        if not line:
            continue
        if line.endswith(':'):
            name = line.rstrip(':')
            assert name not in labels
            labels[name] = len(commands)
        else:
            op, _, args = line.partition(' ')
            commands.append((op, [part.strip() for part in args.split(',')]))
    def value(text):
        if text == 'YES': return '1'
        if text == 'VAR_RESULT': return 'gSpecialVar_Result'
        if re.fullmatch('VAR_0x800[4-9]', text): return text.replace('VAR_', 'gSpecialVar_')
        if text.isdigit(): return text
        raise AssertionError(text)
    old = {'HelixInterview_EventScript_Mira': 1, 'HelixRegion_EventScript_Shelter': 2,
           'HelixRegion_EventScript_Exposure': 3, 'HelixJevProjects_EventScript_Director': 4, 'HelixGenesisLab_Followup': 5, 'HelixGenesisLab_Analysis': 6}
    cases = []
    for i, (op, args) in enumerate(commands):
        if op in ('lock', 'lockall'): body = 'locked=TRUE;'
        elif op == 'releaseall': body = 'locked=FALSE;'
        elif op in ('faceplayer', 'closemessage'): body = ''
        elif op == 'setvar': body = f'{value(args[0])}={value(args[1])};'
        elif op == 'goto':
            body = (f'assert(!locked&&index==count);oldRoute={old[args[0]]};return;' if args[0] in old and args[0] not in labels
                    else f'pc={labels[args[0]]};continue;')
        elif op in ('goto_if_eq', 'goto_if_ne'):
            cmp = '==' if op.endswith('eq') else '!='
            body = f'if({value(args[0])}{cmp}{value(args[1])}){{pc={labels[args[2]]};continue;}}'
        elif op == 'call': body = f'assert(depth<8);stack[depth++]={i+1};pc={labels[args[0]]};continue;'
        elif op == 'return': body = 'assert(depth);pc=stack[--depth];continue;'
        elif op == 'special':
            body = args[0]+'();'
            if args[0] in ('ShowHelixExpeditionMenu', 'ShowHelixJevProjectsMenu'): body += 'menu=gSpecialVar_Result==99;'
        elif op == 'waitstate':
            body = '''if(menu){menu=FALSE;assert(index<count);gSpecialVar_Result=answers[index++];}
                else {assert(warpPending);warpPending=FALSE;}'''
        elif op == 'msgbox': body = 'assert(index<count);gSpecialVar_Result=answers[index++];' if args[1]=='MSGBOX_YESNO' else ''
        elif op == 'showmonpic': body = 'assert(!portrait&&gSpecialVar_0x8009);portrait=TRUE;portraitCount++;'
        elif op == 'hidemonpic': body = 'assert(portrait);portrait=FALSE;'
        elif op == 'warp':
            destination = 1 if args[0] == 'MAP_HELIX_RESEARCH_POST' else 2 if args[0] == 'MAP_HELIX_SHELTER_TRAIL' else 3
            assert args[1:] == {1: ['5','8'], 2: ['5','22'], 3: ['10','17']}[destination]
            body = f'assert(!warpPending);warpPending=TRUE;warpDestination={destination};'
        elif op == 'end':
            body = 'assert(!locked&&!menu&&!portrait&&!depth&&!warpPending&&!sExpPreview.action&&index==count);return;'
        else: raise AssertionError(op)
        cases.append(f'case {i}: {body} pc={i+1};break;')
    defines = '\n'.join(f'#define EXP_ENTRY_{name.upper()} {labels["HelixExpedition_EventScript_"+name]}'
                        for name in ('Mira', 'Shelter', 'Exposure', 'Station'))
    if 'HelixJevProjects_EventScript_Terminal' in labels:
        defines += '\n#define PROJECT_ENTRY_TERMINAL '+str(labels['HelixJevProjects_EventScript_Terminal'])
        defines += '\n#define PROJECT_ENTRY_DIRECTOR '+str(labels['HelixJevProjects_EventScript_Director'])
    return defines + '''
static u16 portraitCount,oldRoute,warpDestination;
static void ExpEvent(u16 pc,u16 count,const u16 *answers) {
    u16 stack[8],depth=0,index=0;bool locked=FALSE,menu=FALSE,portrait=FALSE,warpPending=FALSE;
    for(u16 steps=0;steps<1000;steps++)switch(pc){
''' + '\n'.join(cases) + '\ndefault:assert(0);}\nassert(0);}\n'


CASES = r'''
static void ExpPlace(u16 place) {
    if(place==4){save1.location.mapGroup=2;save1.location.mapNum=5;targetX=14;targetY=8;return;}
    save1.location.mapGroup=75;save1.location.mapNum=place==1?2:1;
    targetX=place==1?11:place==2?12:24;targetY=place==1?12:place==2?30:14;
}
static void ExpBegin(u16 recipe) {
    PrepareSignalFounder(recipe);memset(&save3,0,sizeof(save3));
    memset(&labSave2,0,sizeof(labSave2));memset(gTasks,0,sizeof(gTasks));
    labSave2.playerTrainerId[0]=77;save3.helixUniversal.namespace[0]=0x10203040;
    memcpy(save3.helixInterview,"old!",4);ClearHelixExpeditionPreview();ExpPlace(1);
    portraitCount=oldRoute=warpDestination=0;
}
static void ExpCommit(u16 action,bool result) {
    gSpecialVar_0x8006=action;CommitHelixExpeditionAction();assert(gSpecialVar_Result==result);
    assert(!sExpPreview.action&&!gHelixExpeditionView.prepared);
}
static void ExpAction(u16 action,bool result) {
    gSpecialVar_0x8006=action;PrepareHelixExpeditionAction();
    assert(gSpecialVar_Result==result);ExpCommit(action,result);
}
static void ExpObserved(u16 recipe) {
    ExpBegin(recipe);ExpAction(1,1);ExpPlace(2);ExpAction(2,1);ExpPlace(3);ExpAction(3,1);ExpPlace(4);
}
static void ExpRecords(void) {
    struct HelixExpeditionSave valid,read;
    ExpBegin(1);assert(HelixExpeditionRead(&read)&&!read.flags);
    for(u16 byte=0;byte<64;byte++)for(u16 value=1;value<256;value++) {
        memset(&save3.helixExpedition,0,64);((u8*)&save3.helixExpedition)[byte]=value;
        struct SaveBlock3 before=save3;assert(!HelixExpeditionRead(&read));assert(!memcmp(&before,&save3,sizeof(save3)));
    }
    for(u16 recipe=1;recipe<=2;recipe++) {
        ExpObserved(recipe);ExpAction(4,1);ExpAction(recipe+4,1);ExpAction(7,1);
        valid=save3.helixExpedition;
        for(u16 byte=0;byte<64;byte++)for(u16 value=0;value<256;value++) {
            save3.helixExpedition=valid;((u8*)&save3.helixExpedition)[byte]=value;
            assert(HelixExpeditionRead(&read)==(value==((u8*)&valid)[byte]));
        }
        save3.helixExpedition=valid;save3.helixExpedition.flags=1|32;
        save3.helixExpedition.crc=RecordCrc(&save3.helixExpedition);assert(!HelixExpeditionRead(&read));
    }
}
static void ExpStale(void) {
    for(u16 which=0;which<8;which++)for(u16 byte=0;byte<(which==0?80:which==1?64:which==2?52:which==3?12:which==4?4:1);byte++) {
        ExpBegin(1);gSpecialVar_0x8006=1;PrepareHelixExpeditionAction();assert(gSpecialVar_Result==1);
        if(which==0)((u8*)&gParties[0][0].box)[byte]^=1;
        if(which==1)((u8*)&save3.helixExpedition)[byte]^=1;
        if(which==2)save1.filler1[byte]^=1;
        if(which==3)((u8*)save3.helixUniversal.namespace)[byte]^=1;
        if(which==4)labSave2.playerTrainerId[byte]^=1;
        if(which==5)targetX++;
        if(which==6)gParties[0][0].hp=0;
        if(which==7)ClearHelixExpeditionPreview();
        struct SaveBlock3 before=save3;ExpCommit(1,0);assert(!memcmp(&before,&save3,sizeof(save3)));
    }
}
static void ExpRoutes(void) {
    for(u16 recipe=1;recipe<=2;recipe++)for(u16 condition=1;condition<=2;condition++)for(u16 language=0;language<=1;language++) {
        ExpBegin(recipe);gHelixSettingsView.language=language;
        struct Pokemon mons[2][PARTY_SIZE];memcpy(mons,gParties,sizeof(mons));u8 genesis[52];memcpy(genesis,save1.filler1,52);
        u16 vars[256];memcpy(vars,save1.vars,sizeof(vars));struct Bag bag=save1.bag;
        const u16 begin[]={1,1};ExpEvent(EXP_ENTRY_MIRA,2,begin);assert(save3.helixExpedition.flags==1);
        ExpPlace(2);const u16 observe[]={1,1};ExpEvent(EXP_ENTRY_SHELTER,2,observe);assert(save3.helixExpedition.flags==3);
        // Persisted cooldown works after all ephemeral state is discarded.
        ClearHelixExpeditionPreview();ExpAction(2,0);
        ExpPlace(3);ExpEvent(EXP_ENTRY_EXPOSURE,2,observe);assert(save3.helixExpedition.flags==7&&portraitCount==2);
        ExpPlace(1);struct SaveBlock3 directed=save3;const u16 directions[]={1};ExpEvent(EXP_ENTRY_MIRA,1,directions);
        assert(!memcmp(&directed,&save3,sizeof(save3)));ExpAction(4,0);ExpAction(5,0);ExpAction(6,0);ExpAction(7,0);
        ExpPlace(4);const u16 assay[]={1,1,condition-1,1,1};ExpEvent(EXP_ENTRY_STATION,5,assay);
        assert(save3.helixExpedition.flags==95&&save3.helixExpedition.singleReading==50);
        assert(save3.helixExpedition.condition==condition&&save3.helixExpedition.control==10);
        assert(save3.helixExpedition.span==(condition==1?3:8)&&!save3.helixExpedition.sampleAvailable);
        struct HelixExpeditionSave finished=save3.helixExpedition;
        ExpAction(condition+4,0);ExpAction(1,0);assert(!memcmp(&finished,&save3.helixExpedition,64));
        ExpPlace(3);const u16 use[]={1,1};ExpEvent(EXP_ENTRY_EXPOSURE,2,use);
        assert(save3.helixExpedition.flags==127&&warpDestination==condition);
        finished=save3.helixExpedition;ExpEvent(EXP_ENTRY_EXPOSURE,2,use);
        assert(!memcmp(&finished,&save3.helixExpedition,64));
        // RAM reconstruction retains result; no old state/identity/inventory effects.
        ClearHelixExpeditionPreview();GetHelixExpeditionState();assert(gHelixExpeditionView.flags==127);
        assert(!memcmp(mons,gParties,sizeof(mons))&&!memcmp(genesis,save1.filler1,52));
        assert(!memcmp(vars,save1.vars,sizeof(vars))&&!memcmp(&bag,&save1.bag,sizeof(bag)));
        assert(!memcmp(save3.helixInterview,"old!",4));GetHelixCrossState();assert(gSpecialVar_Result==9);
    }
}
static void ExpCancel(void) {
    const u16 no[]={1,0},menuCancel[]={127},later[]={3};
    ExpBegin(1);struct SaveBlock3 before=save3;
    ExpEvent(EXP_ENTRY_MIRA,2,no);ExpEvent(EXP_ENTRY_MIRA,1,menuCancel);ExpEvent(EXP_ENTRY_MIRA,1,later);
    assert(!memcmp(&before,&save3,sizeof(save3)));
    ExpAction(1,1);ExpPlace(2);before=save3;ExpEvent(EXP_ENTRY_SHELTER,2,no);assert(!memcmp(&before,&save3,sizeof(save3)));
    ExpObserved(1);before=save3;ExpEvent(EXP_ENTRY_STATION,2,no);assert(!memcmp(&before,&save3,sizeof(save3)));
    ExpAction(4,1);before=save3;const u16 sampleNo[]={1,0,0};ExpEvent(EXP_ENTRY_STATION,3,sampleNo);
    assert(!memcmp(&before,&save3,sizeof(save3))&&save3.helixExpedition.sampleAvailable);
    const u16 conditionCancel[]={1,127};ExpEvent(EXP_ENTRY_STATION,2,conditionCancel);assert(!memcmp(&before,&save3,sizeof(save3)));
    ExpAction(5,1);before=save3;ExpEvent(EXP_ENTRY_STATION,2,no);assert(!memcmp(&before,&save3,sizeof(save3)));
    ExpAction(7,1);ExpPlace(3);before=save3;ExpEvent(EXP_ENTRY_EXPOSURE,2,no);assert(!memcmp(&before,&save3,sizeof(save3))&&!warpDestination);
}
static void ExpStation(void) {
    ExpBegin(1);ExpPlace(4);memset(save1.filler1,0,52);
    ExpEvent(EXP_ENTRY_STATION,0,NULL);assert(oldRoute==6&&!save3.helixExpedition.flags);
    ExpObserved(1);struct SaveBlock3 before=save3;const u16 old[]={0},cancel[]={127},later[]={2};
    ExpEvent(EXP_ENTRY_STATION,1,old);assert(oldRoute==6&&!memcmp(&before,&save3,sizeof(save3)));
    ExpEvent(EXP_ENTRY_STATION,1,cancel);ExpEvent(EXP_ENTRY_STATION,1,later);assert(!memcmp(&before,&save3,sizeof(save3)));
    for(u16 column=14;column<=15;column++) {
        ExpObserved(1);targetX=column;gSpecialVar_0x8006=4;PrepareHelixExpeditionAction();assert(gSpecialVar_Result==1);
        ExpPlace(1);before=save3;ExpCommit(4,0);assert(!memcmp(&before,&save3,sizeof(save3)));
        ExpPlace(4);targetX=column;ExpAction(4,1);
        gSpecialVar_0x8006=5;PrepareHelixExpeditionAction();assert(gSpecialVar_Result==1);
        targetY++;before=save3;ExpCommit(5,0);assert(!memcmp(&before,&save3,sizeof(save3)));
    }
    ExpBegin(1);ExpPlace(4);const u16 noPlan[]={1};before=save3;
    ExpEvent(EXP_ENTRY_STATION,1,noPlan);assert(!memcmp(&before,&save3,sizeof(save3)));
}
static void ExpGuards(void) {
    ExpBegin(1);ExpAction(4,0);ExpAction(5,0);ExpAction(7,0);ExpAction(8,0);ExpAction(99,0);
    // Full menu task queue refuses without suspending script control.
    for(u16 i=0;i<NUM_TASKS;i++)gTasks[i].isActive=1;
    gSpecialVar_0x8007=1;ShowHelixExpeditionMenu();assert(gSpecialVar_Result==0);
    memset(gTasks,0,sizeof(gTasks));
    // Boxed and fainted companions never grant an action.
    gParties[0][0].hp=0;ExpAction(1,0);gParties[0][0].hp=20;
    storage[0][0]=gParties[0][0].box;memset(&gParties[0][0],0,sizeof(gParties[0][0]));ExpAction(1,0);
    // Old route wrappers preserve all bytes and release their own control.
    for(u16 place=1;place<=3;place++) {
        ExpBegin(1);ExpPlace(place);struct SaveBlock3 before=save3;const u16 old[]={0};
        ExpEvent(place==1?EXP_ENTRY_MIRA:place==2?EXP_ENTRY_SHELTER:EXP_ENTRY_EXPOSURE,1,old);
        assert(oldRoute==place&&!memcmp(&before,&save3,sizeof(save3)));
    }
}
static void ExpRefusedText(u16 page, const char *en, const char *pt) {
    struct SaveBlock3 before=save3;typeof(save1) prior=save1;
    struct Pokemon mons[2][PARTY_SIZE];memcpy(mons,gParties,sizeof(mons));
    typeof(storage) boxes;memcpy(boxes,storage,sizeof(boxes));
    for(u16 language=0;language<=1;language++) {
        gHelixSettingsView.language=language;gSpecialVar_0x8005=15;BufferHelixExpeditionText();
        assert(gHelixExpeditionView.phase==page);
        assert(strstr((char *)gStringVar4,language?pt:en));
    }
    assert(!memcmp(&before,&save3,sizeof(save3))&&!memcmp(&prior,&save1,sizeof(save1)));
    assert(!memcmp(mons,gParties,sizeof(mons))&&!memcmp(boxes,storage,sizeof(boxes)));
}
static void ExpRefusals(void) {
    for(u16 recipe=1;recipe<=2;recipe++) {
        ExpBegin(recipe);ExpPlace(2);ExpAction(9,0);
        ExpRefusedText(29,"not prepared yet","não foi preparada");
        ExpPlace(1);ExpAction(1,1);ExpPlace(2);ExpAction(9,1);
        ExpAction(10,0);ExpRefusedText(17,"another site","outro local");
        ClearHelixExpeditionPreview();const u16 wait[]={4};
        ExpEvent(EXP_ENTRY_SHELTER,1,wait);
        assert(gHelixExpeditionView.phase==17&&portraitCount==0);
        // Health and PC are more immediate than a previously retained cooldown.
        gParties[0][0].hp=0;ExpAction(10,0);
        ExpRefusedText(26,"has fainted","desmaiou");
        storage[0][0]=gParties[0][0].box;memset(&gParties[0][0],0,sizeof(gParties[0][0]));
        ExpAction(10,0);ExpRefusedText(25,"in the PC","no PC");
        memset(storage,0,sizeof(storage));ExpAction(10,0);
        ExpRefusedText(27,"not found","não foi achado");
        ExpBegin(recipe);ExpAction(1,1);ExpPlace(4);ExpAction(4,0);
        ExpRefusedText(1,"Visit both trail signs","Visitem as duas placas");
        // A different refusal must not inherit the previous site's cooldown.
        ExpObserved(recipe);ExpAction(99,0);
        ExpRefusedText(15,"unavailable now","indisponível agora");
        save3.helixExpedition.crc^=1;
        ExpRefusedText(16,"notes are unavailable","notas estão indisponíveis");
    }
    ExpBegin(1);ResetSignal();HelixGenesisNewGame();ExpPlace(2);ExpAction(9,0);
    ExpRefusedText(28,"first companion at the lab","parceiro no laboratório");
}
int main(int argc,char **argv) {
    assert(argc==2);
    if(!strcmp(argv[1],"records"))ExpRecords();
    else if(!strcmp(argv[1],"stale"))ExpStale();
    else if(!strcmp(argv[1],"routes"))ExpRoutes();
    else if(!strcmp(argv[1],"cancel"))ExpCancel();
    else if(!strcmp(argv[1],"guards"))ExpGuards();
    else if(!strcmp(argv[1],"station"))ExpStation();
    else if(!strcmp(argv[1],"refusals"))ExpRefusals();
    else assert(0);
    return 0;
}
'''


class ExpeditionNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('clang')
        if compiler is None: raise AssertionError('clang required for native expedition checks')
        cls.temp = tempfile.TemporaryDirectory(prefix='jev-expedition-native-')
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.binary = root/'expedition'
        path = root/'expedition.c'
        path.write_text(native_source()+"\n"+event_driver()+CASES)
        result = subprocess.run([compiler, '-std=gnu17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-variable', '-Wno-unused-function', '-Wno-unused-parameter',
            '-fsanitize=undefined', '-fno-sanitize-recover=all', '-O1', str(path), '-o', str(cls.binary)],
            text=True, capture_output=True, timeout=30)
        if result.returncode: raise AssertionError(result.stderr)

    def case(self, name):
        result = subprocess.run([str(self.binary), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)

    def test_assisted_warps_land_on_frozen_v19j_walkable_unoccupied_tiles(self):
        from hashlib import sha256
        import json
        import struct
        # Floors are pinned to the v19j source manifest SHA-256
        # 646c23f38dcc51ce61cb2d0882c50b903cd2b00e97be9fdcae44852a45025136.
        # Read the actual checkout, so cold delivery needs no ignored archive.
        # The later map JSONs add authored wrappers and the research-post beacon;
        # check their complete known bytes and their current occupancy as well.
        floors = {
            'HelixShelterTrail': '7fdb7377d2224225bb22b717ef9680f8664f43998dd4384f3bb74e39244c8fa3',
            'HelixResearchPost': '936f5bd779cccf282b8227dfa973bf4ef6c2c86f2b971fff7e297ecad3eef70c',
            'HelixQuietGarden': '74b4e9633684fa09b8e0c7dfab4fb99ed40be89847e27df107e77c7b13a32479',
        }
        maps = {
            'HelixShelterTrail': ('ef86ebe30365665b41435131883512cab420f05af41eb190ca41af5506bcf447',
                                 'a066aa84c75be30451fd593f7bd6893e1d5f4645263b61345af51c2c01bba59a'),
            'HelixResearchPost': ('e7a0597c527176038bb42b3e1c5635410e02a22c7224b9a77ecf071930c50bc5',
                                 'ca8c375f83dbb1d286da3d89eadf5b45035754e2e307c773e17ed355d2c62cea'),
            'HelixQuietGarden': ('56476f7f627462b3091fa26b3bacdb4c58630a9d38818f0f912609f58d069d8a',),
        }
        dims = {'MAP_HELIX_SHELTER_TRAIL': ('HelixShelterTrail', 24, 32),
                'MAP_HELIX_RESEARCH_POST': ('HelixResearchPost', 12, 10),
                'MAP_HELIX_QUIET_GARDEN': ('HelixQuietGarden', 20, 20)}
        text = '\n'.join((ROOT/path).read_text() for path in
                         ('jev/native/helix_expedition.inc', 'jev/native/helix_jev_projects.inc'))
        warps = re.findall(r'warp (MAP_HELIX_[A-Z_]+), (\d+), (\d+)', text)
        self.assertEqual(len(warps), 3)
        for target, x, y in warps:
            name, width, height = dims[target]
            x, y = int(x), int(y)
            path = f'data/layouts/{name}/map.bin'
            raw = (ROOT/'game'/path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), floors[name])
            self.assertEqual(len(raw), 2*width*height)
            tile = struct.unpack_from('<H', raw, 2*(y*width+x))[0]
            self.assertEqual(tile & 0x0c00, 0)
            self.assertIn(tile >> 12, (0, 3, 4))
            path = f'data/maps/{name}/map.json'
            rawmap = (ROOT/'game'/path).read_bytes()
            self.assertIn(sha256(rawmap).hexdigest(), maps[name])
            objects = json.loads(rawmap)['object_events']
            self.assertNotIn((x, y), {(o['x'], o['y']) for o in objects if o['flag'] == '0'})
        trail = (ROOT/'game/data/layouts/HelixShelterTrail/map.bin').read_bytes()
        self.assertEqual(struct.unpack_from('<H', trail, 2*(24*24+5))[0] >> 12, 1)

    def test_zero_corruption_and_rehashed_illegal_state_fail_closed(self): self.case('records')
    def test_every_bound_byte_identity_location_and_faint_refuse_stale_acceptance(self): self.case('stale')
    def test_actual_scripts_both_founders_languages_results_and_assisted_routes(self): self.case('routes')
    def test_every_native_confirmation_and_menu_can_cancel_without_effect(self): self.case('cancel')
    def test_pc_absence_full_task_queue_wrong_action_and_old_routes(self): self.case('guards')
    def test_station_old_analysis_cancel_exact_cells_and_offsite_revalidation(self): self.case('station')
    def test_refusal_text_distinguishes_cooldown_pc_faint_missing_and_prerequisites(self): self.case('refusals')

    def test_actual_font_bilingual_pages_fit(self):
        from game_agents.npc_quest_generator import _native_widths
        widths = _native_widths()
        source = stripped('jev/native/helix_expedition.c')
        pages = re.findall(r'EXP_(?:PAIR|OPTION)\("((?:[^"\\]|\\.)*)"(?:, "((?:[^"\\]|\\.)*)")?\)', source)
        self.assertGreater(len(pages), 20)
        for pair in pages:
            for literal in pair:
                for line in re.split(r'\\[nflp]|\$', literal):
                    if line:
                        self.assertFalse(set(line)-widths.keys(), line)
                        self.assertLessEqual(8+sum(widths[c] for c in line), 208, line)


if __name__ == '__main__': unittest.main()
