/* Host SDK-produced bytes through production consent/prefix/storage validators. */
#include "helix_quest_successor.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void Read(void *out,u32 size,const char *path)
{
    FILE *file=fopen(path,"rb");
    assert(file && fread(out,size,1,file)==1 && fgetc(file)==EOF);
    fclose(file);
}

int main(int argc,char **argv)
{
    struct HelixContentStorage store,before;
    struct HqpProgram resident,proposal,old;
    struct HqsBinding binding;
    u32 goal;
    assert(argc==5);goal=(u32)atoi(argv[4]);
    Read(&store,sizeof(store),argv[1]);Read(&resident,sizeof(resident),argv[2]);Read(&proposal,sizeof(proposal),argv[3]);
    before=store;old=resident;
    assert(HqsBind(&store,0,&resident,&binding)==HQS_OK);
    assert(HqsCheck(&store,&resident,&proposal,&binding)==HQS_OK);
    assert(HqsCheckGoal(&resident,&proposal,binding.checkpoint,goal)==HQS_OK);
    assert(HqsApply(&store,&resident,&proposal,&binding,0)==HQS_NO_CONSENT);
    assert(!memcmp(&store,&before,sizeof(store)) && !memcmp(&resident,&old,sizeof(old)));
    assert(HqsApply(&store,&resident,&proposal,&binding,1)==HQS_OK);
    assert(store.slots[0].segmentOrdinal==before.slots[0].segmentOrdinal);
    assert(store.slots[0].checkpoint==before.slots[0].checkpoint);
    assert(store.slots[0].committedEffects[0]==before.slots[0].committedEffects[0]);
    assert(store.archiveCount==before.archiveCount && !memcmp(store.archiveHead,before.archiveHead,16));
    assert(HqsApply(&store,&resident,&proposal,&binding,1)==HQS_ALREADY);
    assert(HelixContentStorage_BindSave(&store,store.savedGeneration+1)==HELIX_STORAGE_OK);
    assert(HelixContentStorage_Validate(&store)==HELIX_STORAGE_OK);
    assert(!memcmp(store.slots[0].contentHash,proposal.package,32));
    return 0;
}
