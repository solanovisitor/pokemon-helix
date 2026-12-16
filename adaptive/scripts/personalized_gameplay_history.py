"""Supplemental native history hooks for an isolated candidate checkout."""
from pathlib import Path


def replace(path: Path, old: str, new: str):
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError('History source anchor differs: ' + str(path))
    path.write_text(text.replace(old, new))


def wire_history(game: Path):
    save = game/'src/save.c'
    replace(save, '        gSaveAttemptStatus = SAVE_STATUS_OK;\n        return SAVE_STATUS_OK;',
        '        gSaveAttemptStatus = SAVE_STATUS_OK;\n'
        '        HelixDynamicAfterSave();\n        return SAVE_STATUS_OK;')
    # LinkFullSave publishes its final signature separately. Mark success only
    # after that last operation, while failed flash writes remain unverified.
    replace(save, '    CopySectorSignatureByte(NUM_SECTORS_PER_SLOT, gRamSaveSectorLocations);\n    if (gDamagedSaveSectors)\n        DoSaveFailedScreen(SAVE_NORMAL);',
        '    CopySectorSignatureByte(NUM_SECTORS_PER_SLOT, gRamSaveSectorLocations);\n    if (gDamagedSaveSectors)\n        DoSaveFailedScreen(SAVE_NORMAL);\n    else\n        HelixDynamicAfterSave();')
    overworld = game/'src/overworld.c'
    replace(overworld, '#include "global.h"', '#include "global.h"\n#include "helix_dynamic.h"')
    replace(overworld, 'void CB2_Overworld(void)\n{\n    bool32 fading = (gPaletteFade.active != 0);',
        'void CB2_Overworld(void)\n{\n    bool32 fading = (gPaletteFade.active != 0);\n'
        '    HelixDynamicPollHistory();')
    locale = game/'src/helix_opening_locale.c'
    replace(locale, 'const u8 gHelixOpeningMenu_Exit[] = _("Exit");',
        'const u8 gHelixOpeningMenu_Projects[] = _("Projects");\n'
        'static const u8 sOpeningMenuPt_Projects[] = _("Projetos");\n'
        'const u8 gHelixOpeningMenu_Exit[] = _("Exit");')
    replace(locale, '    {gHelixOpeningMenu_Exit, sOpeningMenuPt_Exit},',
        '    {gHelixOpeningMenu_Projects, sOpeningMenuPt_Projects},\n'
        '    {gHelixOpeningMenu_Exit, sOpeningMenuPt_Exit},')
    replace(game/'include/helix_opening_locale.h', 'extern const u8 gHelixOpeningMenu_Exit[];',
        'extern const u8 gHelixOpeningMenu_Projects[];\nextern const u8 gHelixOpeningMenu_Exit[];')
    replace(game/'src/data/script_menu.h', '{COMPOUND_STRING("Projects")}', '{gHelixOpeningMenu_Projects}')
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('BufferHelixDynamicUnavailable', 'RecordHelixDynamicCancel'):
            stream.write('\n\tdef_special ' + name + '\n')
