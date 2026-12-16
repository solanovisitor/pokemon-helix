"""Additional read-only context hook for a fresh isolated candidate only."""
from pathlib import Path


def wire_trainer_extras(game:Path):
    path=game/'src/helix_dynamic.c'
    source=path.read_text()
    include='#include "helix_preferences.h"'
    anchor='    memcpy(out->storage,Store(),256);\n    return TRUE;'
    if source.count(include)!=1 or source.count(anchor)!=1:
        raise ValueError('Native trainer capture anchor differs')
    source=source.replace(include,include+'\n#include "helix_trainer_extras.h"\n#include "helix_replay.h"')
    source=source.replace(anchor,'    memcpy(out->storage,Store(),256);\n'
        '    HelixTrainerExtrasCapture(sequence,out->header[5],out->header[4],Store()->storeId);\n    return TRUE;')
    load='    HelixHistoryAfterLoad(Store(),gSaveCounter,gMain.vblankCounter1);'
    if source.count(load)!=1:raise ValueError('Native history load anchor differs')
    source=source.replace(load,load+'\n    HelixReplayReset(); /* Volatile replay cannot cross ordinary-load ancestry. */')
    path.write_text(source)
