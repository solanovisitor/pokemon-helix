// Engine boundary doubles exercise actual production task and cleanup paths.
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int16_t s16;
typedef bool bool32;
#define TRUE true
#define FALSE false
#define ALIGNED(n) __attribute__((aligned(n)))
#define NUM_TASKS 16
#define TASK_NONE 255
#define MAX_SPRITES 64
#define TAG_NONE 65535
#define WINDOW_NONE 255
#define A_BUTTON 1
#define B_BUTTON 2
#define JOY_NEW(keys) (sKeys & (keys))
#define INDIVIDUAL_SPRITE_TAG 0xA701
#include "aurora_individual.h"
#include "constants/ai_bridge.h"
#include "data/aurora_individual_art.h"
typedef void (*TaskFunc)(u8);
struct Task {bool isActive; TaskFunc func; s16 data[16];};
struct Task gTasks[NUM_TASKS];
struct SpriteSheet {const void *data; u16 size, tag;};
struct SpritePalette {const u16 *data; u16 tag;};
struct WindowTemplate {int unused;};
static int gSprites[MAX_SPRITES];
static int sIndividualSpriteTemplate;
static u8 sReceivedArt[2080];
static bool sReceivedArtValid;
u16 gAuroraIndividualLastResult, gAuroraIndividualViewerOpen;
u16 gSpecialVar_Result;
static unsigned sKeys, sFreesTiles, sFreesPalette, sDestroyedSprites, sDestroyedTasks, sRemovedWindows, sEnabled, sCreatedTasks;
static u16 sTileStart;
static u8 sPaletteId, sSpriteId, sWindowId;
static struct WindowTemplate CreateWindowTemplate(u8 bg, u8 left, u8 top, u8 width, u8 height, u8 palette, u16 base)
{
    assert(bg == 0 && left == 11 && top == 1 && width == 8 && height == 8 && palette == 15 && base == 100);
    return (struct WindowTemplate){0};
}
static u16 ReadIndividualState(void) {return AURORA_INDIVIDUAL_PRESENT;}
static void LoadSpriteSheet(const struct SpriteSheet *sheet) {assert(sheet->size == 2048);}
static u16 GetSpriteTileStartByTag(u16 tag) {assert(tag == INDIVIDUAL_SPRITE_TAG); return sTileStart;}
static u32 LoadSpritePalette(const struct SpritePalette *palette) {assert(palette->tag == INDIVIDUAL_SPRITE_TAG); return sPaletteId;}
static void FreeSpriteTilesByTag(u16 tag) {assert(tag == INDIVIDUAL_SPRITE_TAG); sFreesTiles++;}
static void FreeSpritePaletteByTag(u16 tag) {assert(tag == INDIVIDUAL_SPRITE_TAG); sFreesPalette++;}
static u8 CreateSprite(const void *template, int x, int y, int priority) {assert(template && x == 120 && y == 40 && priority == 0); return sSpriteId;}
static u8 AddWindow(const struct WindowTemplate *window) {assert(window); return sWindowId;}
static void PutWindowTilemap(u8 id) {assert(id != WINDOW_NONE);}
static void SetStandardWindowBorderStyle(u8 id, bool copy) {assert(id != WINDOW_NONE && copy);}
static void ScheduleBgCopyTilemapToVram(u8 bg) {assert(bg == 0);}
static void DestroySprite(int *sprite) {assert(sprite == &gSprites[sSpriteId]); sDestroyedSprites++;}
static void ClearToTransparentAndRemoveWindow(u8 id) {assert(id == sWindowId && id != WINDOW_NONE); sRemovedWindows++;}
static void DestroyTask(u8 id) {assert(id < NUM_TASKS); gTasks[id].isActive = false; sDestroyedTasks++;}
static void ScriptContext_Enable(void) {sEnabled++;}
static u8 CreateTask(TaskFunc func, u8 priority)
{
    unsigned i;
    assert(priority == 8);
    sCreatedTasks++;
    for (i = 0; i < NUM_TASKS; i++)
        if (!gTasks[i].isActive) {gTasks[i].isActive = true; gTasks[i].func = func; return i;}
    assert(false); // Production guard must prevent upstream ambiguous failure.
    return 0;
}

/* PRODUCTION_TASKS */

static void Reset(void)
{
    memset(gTasks, 0, sizeof(gTasks));
    gTasks[1].isActive = true;
    sTileStart = 7; sPaletteId = 3; sSpriteId = 4; sWindowId = 2;
    sKeys = sFreesTiles = sFreesPalette = sDestroyedSprites = sDestroyedTasks = sRemovedWindows = sEnabled = sCreatedTasks = 0;
    gAuroraIndividualLastResult = gAuroraIndividualViewerOpen = gSpecialVar_Result = 0;
}
int main(void)
{
    unsigned i;
    Reset();
    Task_ShowIndividual(1);
    assert(gAuroraIndividualViewerOpen);
    // More than three signed-16 wraps: a long-open portrait stays closable.
    for (i = 0; i < 100000; i++) Task_ShowIndividual(1);
    sKeys = B_BUTTON;
    Task_ShowIndividual(1);
    assert(!gAuroraIndividualViewerOpen && !gTasks[1].isActive);
    assert(sFreesTiles == 1 && sFreesPalette == 1 && sDestroyedSprites == 1 && sRemovedWindows == 1 && sDestroyedTasks == 1 && sEnabled == 1);
    Reset(); sWindowId = WINDOW_NONE; Task_ShowIndividual(1);
    assert(!gAuroraIndividualViewerOpen && !gTasks[1].isActive);
    assert(sFreesTiles == 1 && sFreesPalette == 1 && sDestroyedSprites == 1 && sRemovedWindows == 0 && sEnabled == 1);
    Reset(); sSpriteId = MAX_SPRITES; Task_ShowIndividual(1);
    assert(!gAuroraIndividualViewerOpen && !gTasks[1].isActive && sDestroyedSprites == 0 && sFreesTiles == 1 && sFreesPalette == 1 && sEnabled == 1);
    Reset(); sPaletteId = 255; Task_ShowIndividual(1);
    assert(!gAuroraIndividualViewerOpen && !gTasks[1].isActive && sDestroyedSprites == 0 && sFreesTiles == 1 && sFreesPalette == 1 && sEnabled == 1);
    Reset(); sTileStart = TAG_NONE; Task_ShowIndividual(1);
    assert(!gAuroraIndividualViewerOpen && !gTasks[1].isActive && sFreesTiles == 1 && sFreesPalette == 1 && sEnabled == 1);
    Reset();
    for (i = 0; i < NUM_TASKS; i++) gTasks[i].isActive = true;
    assert(CreateIndividualTask(Task_ShowIndividual) == TASK_NONE);
    assert(gSpecialVar_Result == AI_BRIDGE_RESULT_INVALID && sCreatedTasks == 0);
    for (i = 0; i < NUM_TASKS; i++) assert(gTasks[i].isActive);
    gTasks[9].isActive = false;
    assert(CreateIndividualTask(Task_ShowIndividual) == 9 && sCreatedTasks == 1 && gSpecialVar_Result == AI_BRIDGE_RESULT_NONE);
    puts("long viewer lifetime and allocation failure cleanup passed");
    return 0;
}
