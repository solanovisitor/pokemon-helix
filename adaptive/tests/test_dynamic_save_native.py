"""Execute patched native save dispatch/writers against an isolated flash stub.

This exercises the real save.c checksum, rotation, full writer and slot scanner,
plus production content storage. It does not establish hardware/link timing.
"""
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    match = re.search(r"^[^\n;{}]*\b" + re.escape(name) + r"\([^;]*?\)\s*\{", source, re.M)
    if not match:
        raise AssertionError("Native function missing: " + name)
    start = source.index("{", match.start())
    depth = 1
    end = start + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end] + "\n"


SCAFFOLD = r'''
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include "helix_content_storage.h"
typedef uint8_t bool8;typedef uint32_t bool32;typedef int32_t s32;
#define TRUE 1
#define FALSE 0
#define ENABLE 0
#define DISABLE 1
#define CHECK 2
#define NUM_SECTORS_PER_SLOT 14
#define NUM_SAVE_SLOTS 2
#define SECTOR_DATA_SIZE 3968
#define SAVE_BLOCK_3_CHUNK_SIZE 116
#define SECTOR_SIZE 4096
#define SECTORS_COUNT 32
#define SECTOR_SIGNATURE 0x08012025u
#define SECTOR_ID_SAVEBLOCK2 0
#define SECTOR_ID_SAVEBLOCK1_START 1
#define SECTOR_ID_SAVEBLOCK1_END 4
#define SECTOR_ID_PKMN_STORAGE_START 5
#define SECTOR_ID_PKMN_STORAGE_END 13
#define SECTOR_ID_HOF_1 28
#define SECTOR_ID_HOF_2 29
#define FULL_SAVE_SLOT 65535
#define SAVE_STATUS_EMPTY 0
#define SAVE_STATUS_OK 1
#define SAVE_STATUS_CORRUPT 2
#define SAVE_STATUS_ERROR 255
#define GAME_STAT_ENTERED_HOF 0
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
enum {SAVE_NORMAL,SAVE_LINK,SAVE_EREADER,SAVE_HALL_OF_FAME,SAVE_OVERWRITE_DIFFERENT_FILE,SAVE_HALL_OF_FAME_ERASE_BEFORE};
struct SaveBlock1 {u8 old[15568];u32 helixContentStorage[64];};
struct SaveBlock2 {u8 bytes[3884];};
struct PokemonStorage {u8 bytes[34144];};
struct SaveBlock3 {u32 bytes[406];};
struct SaveSector {u8 data[3968];u8 saveBlock3Chunk[116];u16 id,checksum;u32 signature,counter;};
struct SaveSectorLocation {void *data;u16 size;};
static struct SaveBlock1 save1;
static struct SaveBlock2 save2;
static struct PokemonStorage pokemonStorage;
static struct SaveBlock3 gSaveblock3;
static struct SaveBlock1 *gSaveBlock1Ptr=&save1;
static struct SaveSector gSaveDataBuffer,flash[32];
static struct SaveSector *gReadWriteSector=&gSaveDataBuffer;
static struct SaveSectorLocation gRamSaveSectorLocations[14];
static u32 gSaveCounter,gLastSaveCounter,gDamagedSaveSectors;
static u16 gLastWrittenSector,gLastKnownGoodSector,gIncrementalSectorId,gSaveAttemptStatus;
static bool32 gFlashMemoryPresent=TRUE;
static u32 *gTrainerHillVBlankCounter;
static u8 *gHoFSaveBuffer;
static bool8 sDynamicPartialFullSaved;
static u32 writes,legacyPartialWrites,failScreens,erases;
static int failedLogicalId=-1;
static u8 TryWriteSector(u8,u8 *);
static bool32 SetDamagedSectorBits(u8,u8);
static u16 CalculateChecksum(void *,u16);
static void CopyFromSaveBlock3(u32,struct SaveSector *);
static u8 HandleWriteSector(u16,const struct SaveSectorLocation *);
u8 TrySavingData(u8);
static void UpdateSaveAddresses(void)
{
    u32 i,begin,size;
    gRamSaveSectorLocations[0]=(struct SaveSectorLocation){&save2,3884};
    for(i=1;i<=4;i++) {begin=(i-1)*3968;size=15824-begin;gRamSaveSectorLocations[i]=(struct SaveSectorLocation){(u8 *)&save1+begin,min(size,3968)};}
    for(i=5;i<14;i++) {begin=(i-5)*3968;size=34144-begin;gRamSaveSectorLocations[i]=(struct SaveSectorLocation){(u8 *)&pokemonStorage+begin,min(size,3968)};}
}
static u32 ProgramFlashSectorAndVerify(u8 sector,u8 *data)
{
    struct SaveSector *value=(struct SaveSector *)data;
    ++writes;
    if(value->id==failedLogicalId) return 1;
    memcpy(&flash[sector],data,4096);return 0;
}
static void ReadFlashSector(u16 sector,struct SaveSector *out) {*out=flash[sector];}
static u32 historySaves;
static void HelixDynamicAfterSave(void) {++historySaves;}
static void CopyPartyAndObjectsToSave(void) {}
static void DoSaveFailedScreen(u8 kind) {(void)kind;++failScreens;}
static u32 GetGameStat(u32 stat) {(void)stat;return 0;}
static void IncrementGameStat(u32 stat) {(void)stat;}
static void EraseFlashSector(u16 sector) {(void)sector;++erases;}
static u8 HandleWriteSectorNBytes(u8 id,u8 *data,u16 size) {(void)id;(void)data;(void)size;return 1;}
static u8 HandleReplaceSector(u16 id,const struct SaveSectorLocation *where) {(void)id;(void)where;++legacyPartialWrites;return 1;}
static u8 WriteSectorSignatureByte_NoOffset(u16 id,const struct SaveSectorLocation *where) {(void)id;(void)where;return 1;}
static u8 HandleReplaceSectorAndVerify(u16 id,const struct SaveSectorLocation *where) {(void)id;(void)where;++legacyPartialWrites;return 1;}
static u8 WriteSectorSignatureByte(u16 id,const struct SaveSectorLocation *where) {(void)id;(void)where;return 1;}
'''

CASES = r'''
static void Init(void)
{
    struct HelixContentLegacyGeometry geometry={15568,3884,1624,34144,{0}};
    const u8 branch[16]={3};
    memset(&save1,0,sizeof(save1));memset(&save2,0,sizeof(save2));memset(&gSaveblock3,0,sizeof(gSaveblock3));
    memset(&pokemonStorage,0,sizeof(pokemonStorage));memset(flash,0xff,sizeof(flash));
    memcpy(geometry.layoutHash,gHelixContentLegacyLayoutHash,32);
    assert(HelixContentStorage_Migrate(Store(),(u8 *)save1.helixContentStorage,256,&geometry,branch,0)==HELIX_STORAGE_OK);
    gSaveCounter=gLastSaveCounter=gLastWrittenSector=gLastKnownGoodSector=gDamagedSaveSectors=0;
    historySaves=0;
    sDynamicPartialFullSaved=FALSE;writes=legacyPartialWrites=failScreens=erases=0;failedLogicalId=-1;gFlashMemoryPresent=TRUE;
    UpdateSaveAddresses();
    assert(TrySavingData(SAVE_NORMAL)==SAVE_STATUS_OK);
    assert(gSaveCounter==1 && writes==14 && historySaves==1);
    writes=0;
}
static u32 Effect(void *unused)
{
    (void)unused;
    ((u8 *)&gSaveblock3)[1487]=8; /* Actual expedition flag byte, logical tail12. */
    return 1;
}
static void Mutate(void)
{
    const u8 id[16]={1},pin[32]={2};u32 slot;
    assert(HelixContentStorage_AdmitAt(Store(),0,1,id,pin,1,&slot)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_StageEffect(Store(),slot,1,0,11,12)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_CommitEffect(Store(),slot,1,0,11,12,Effect,NULL)==HELIX_STORAGE_OK);
}
static void Verify(u32 generation,u32 effect)
{
    struct HelixContentStorage saved;
    u8 sb3[1624];u32 i,seen=0;
    memset(&saved,0,sizeof(saved));memset(sb3,0,sizeof(sb3));
    for(i=0;i<14;i++) {
        const struct SaveSector *sector=&flash[(generation%2)*14+i];
        assert(sector->id<14 && !(seen&(1u<<sector->id)));seen|=1u<<sector->id;
        assert(sector->counter==generation && sector->signature==SECTOR_SIGNATURE);
        assert(sector->checksum==CalculateChecksum((void *)sector->data,gRamSaveSectorLocations[sector->id].size));
        memcpy(sb3+sector->id*116,sector->saveBlock3Chunk,116);
        if(sector->id==4) memcpy(&saved,sector->data+3664,256);
    }
    assert(seen==0x3fff && HelixContentStorage_Validate(&saved)==HELIX_STORAGE_OK);
    assert(saved.savedGeneration==generation && saved.savedMutationRevision==saved.mutationRevision);
    assert(sb3[1487]==(effect?8:0));
    assert(saved.slots[0].committedEffects[0]==effect);
}
static void Link(void)
{
    Init();Mutate();assert(TrySavingData(SAVE_LINK)==SAVE_STATUS_OK);
    assert(writes==14 && !legacyPartialWrites && gSaveCounter==2);Verify(2,1);
    assert(GetSaveValidStatus(gRamSaveSectorLocations)==SAVE_STATUS_OK && gSaveCounter==2);
}
static void EreaderAndHof(void)
{
    Init();Mutate();assert(TrySavingData(SAVE_EREADER)==SAVE_STATUS_OK);Verify(2,1);
    assert(writes==14 && !legacyPartialWrites);
    writes=0;assert(TrySavingData(SAVE_HALL_OF_FAME)==SAVE_STATUS_OK);Verify(3,1);assert(writes==14);
    writes=0;assert(TrySavingData(SAVE_HALL_OF_FAME_ERASE_BEFORE)==SAVE_STATUS_OK);Verify(4,1);
    assert(writes==14 && erases==4);
}
static void TwoStage(void)
{
    Init();Mutate();assert(WriteSaveBlock2()==TRUE);assert(writes==14 && gSaveCounter==2);
    assert(WriteSaveBlock1Sector()==TRUE);assert(writes==14 && !legacyPartialWrites);Verify(2,1);
    assert(WriteSaveBlock1Sector()==TRUE);assert(writes==28);Verify(3,1); /* Unmatched caller cannot skip a save. */
}
static void ChangedBetweenCalls(void)
{
    Init();assert(WriteSaveBlock2()==TRUE);assert(writes==14);
    Mutate();assert(WriteSaveBlock1Sector()==TRUE);assert(writes==28);Verify(3,1);
}
static void Interrupted(void)
{
    Init();Mutate();failedLogicalId=12;
    assert(TrySavingData(SAVE_LINK)==SAVE_STATUS_ERROR);assert(failScreens==1 && gSaveCounter==1 && historySaves==1);
    assert(GetSaveValidStatus(gRamSaveSectorLocations)==SAVE_STATUS_ERROR && gSaveCounter==1);
    Verify(1,0); /* Whole older receipt/effect pair survives the failed write. */
    assert(WriteSaveBlock2()==TRUE);assert(!sDynamicPartialFullSaved);
    assert(WriteSaveBlock1Sector()==FALSE);assert(!legacyPartialWrites && historySaves==1);
    failedLogicalId=-1;assert(WriteSaveBlock1Sector()==TRUE);Verify(2,1);assert(historySaves==2);
}
static void Legacy(void)
{
    Init();memset(save1.helixContentStorage,0,256);
    assert(!HelixDynamicRequiresFullSave());assert(TrySavingData(SAVE_LINK)==SAVE_STATUS_OK);
    assert(!writes && legacyPartialWrites==5);
    assert(WriteSaveBlock2()==FALSE);assert(legacyPartialWrites==6);
}
static void V2Save(void)
{
    Init();Store()->version=2;Store()->crc=HelixContentStorage_Crc(Store());
    assert(HelixDynamicRequiresFullSave());
    assert(HelixDynamicSectorValid((const u8 *)Store(),1));
    assert(TrySavingData(SAVE_LINK)==SAVE_STATUS_OK && writes==14);
    assert(Store()->version==2 && Store()->savedGeneration==2 && !HelixContentStorage_ValidateReadable(Store()));
    assert(GetSaveValidStatus(gRamSaveSectorLocations)==SAVE_STATUS_OK && gSaveCounter==2);
    assert(!HelixContentStorage_UpgradeV2(Store()));
    assert(TrySavingData(SAVE_LINK)==SAVE_STATUS_OK && writes==28);Verify(3,0);
    assert(GetSaveValidStatus(gRamSaveSectorLocations)==SAVE_STATUS_OK && gSaveCounter==3);
}
int main(int argc,char **argv)
{
    static void (*cases[])(void)={Link,EreaderAndHof,TwoStage,ChangedBetweenCalls,Interrupted,Legacy,V2Save};
    assert(argc==2);cases[atoi(argv[1])]();puts("native save case passed");return 0;
}
'''


class NativeDynamicSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("C compiler unavailable")
        cls.directory = tempfile.TemporaryDirectory(prefix="helix-dynamic-save-")
        folder = Path(cls.directory.name)
        game = folder / "game"
        inputs = ("include/global.h", "include/helix_opening_locale.h", "include/constants/ai_bridge.h",
                  "src/helix_opening_locale.c", "src/overworld.c", "src/save.c", "src/data/script_menu.h", "src/ai_bridge.c",
                  "data/maps/HelixLaboratory/scripts.inc", "data/maps/LittlerootTown/scripts.inc",
                  "data/specials.inc", "data/event_scripts.s",
                  "data/scripts/helix_interview.inc")
        for name in inputs:
            source = ROOT / "game" / name
            if not source.exists():
                raise unittest.SkipTest("Native game source checkout unavailable")
            target = game / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        (game / "data/scripts").mkdir(parents=True, exist_ok=True)
        for name, source in (
            ("helix_content_expansion.inc", ROOT / "expansion/native/helix_content_expansion.inc"),
            ("helix_expedition.inc", ROOT / "jev/native/helix_expedition.inc"),
        ):
            shutil.copyfile(source, game / "data/scripts" / name)
        spec = importlib.util.spec_from_file_location("plan004_save_build", ROOT / "scripts/build-personalized-gameplay.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        # The developer checkout may hold the preserved predecessor, while a
        # source-only delivery pins the already integrated native revision.
        # Execute the latter verbatim: applying an overlay twice is not a build
        # route and would duplicate fields/hooks before its anchors refuse.
        save_path = game / "src/save.c"
        if "static bool8 DynamicSectorValid(" not in save_path.read_text():
            builder.integrate(game)
        else:
            header = (game / "include/global.h").read_text()
            assert header.count("u32 helixContentStorage[64];") == 1
            saved_source = save_path.read_text()
            for hook in ("HelixDynamicBeforeSave", "HelixDynamicAfterSave",
                         "HelixDynamicAfterLoad", "HelixDynamicRequiresFullSave",
                         "HelixDynamicSavedStateIsCurrent"):
                assert hook + "(" in saved_source, "Incomplete delivered save integration: " + hook
        save = (game / "src/save.c").read_text()
        dynamic = (ROOT / "gameplay/native/helix_dynamic.c").read_text()
        dynamic_helpers = "\n".join(function(dynamic, name) for name in (
            "Store", "AllZero", "HelixDynamicSectorValid", "HelixDynamicBeforeSave",
            "HelixDynamicRequiresFullSave", "HelixDynamicSavedStateIsCurrent"))
        native = "\n".join(function(save, name) for name in (
            "DynamicSectorValid", "SetDamagedSectorBits", "SaveBlock3Size", "CopyFromSaveBlock3",
            "CalculateChecksum", "TryWriteSector", "HandleWriteSector", "WriteSaveSectorOrSlot",
            "RestoreSaveBackupVars", "HandleSavingData", "TrySavingData",
            "WriteSaveBlock2", "WriteSaveBlock1Sector", "GetSaveValidStatus"))
        source = folder / "save.c"
        source.write_text(SCAFFOLD + dynamic_helpers + native + CASES)
        cls.binary = folder / "save"
        result = subprocess.run(
            [compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
             "-Wno-sign-compare", "-fsanitize=undefined", "-fno-sanitize-recover=all",
             "-DHELIX_CONTENT_STORAGE_HOST", "-I", str(ROOT / "gameplay/native"), str(source),
             str(ROOT / "gameplay/native/helix_content_storage.c"), "-o", str(cls.binary)],
            capture_output=True, text=True,
        )
        if result.returncode:
            raise AssertionError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, number):
        result = subprocess.run([str(self.binary), str(number)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_link_save_contains_receipt_and_late_sb3_effect_same_generation(self): self.run_case(0)
    def test_ereader_and_hall_of_fame_keep_full_save_and_extra_sectors(self): self.run_case(1)
    def test_two_stage_partial_callers_use_one_coordinated_full_save(self): self.run_case(2)
    def test_changes_between_partial_calls_force_new_full_save(self): self.run_case(3)
    def test_flash_failure_retains_previous_complete_receipt_effect_pair(self): self.run_case(4)
    def test_zero_legacy_storage_keeps_original_partial_behavior(self): self.run_case(5)
    def test_v2_readable_save_upgrades_only_explicitly_and_stays_full_generation(self): self.run_case(6)


if __name__ == "__main__":
    unittest.main()
