#include "helix_quest_successor.h"
#include "helix_dynamic_history.h"
#include <assert.h>
#include <stdio.h>
static void Read(void *out,u32 bytes,const char *path)
{FILE *f=fopen(path,"rb");assert(f && fread(out,bytes,1,f)==1 && fgetc(f)==EOF);fclose(f);}
int main(int argc,char **argv)
{
 struct HelixContentStorage store;struct HqpProgram old,next,last;struct HqsBinding binding;u32 i;
 assert(argc==5);Read(&store,256,argv[1]);Read(&old,2384,argv[2]);Read(&next,2384,argv[3]);Read(&last,2384,argv[4]);
 assert(!HelixContentStorage_Validate(&store));assert(HqpValidate(&old,1022) && HqpValidate(&next,1022) && HqpValidate(&last,1022));
 assert(old.nodes[store.slots[0].checkpoint].op==HQP_NEXT_SEGMENT && last.nodes[last.nodeCount-1].op==HQP_END);
 HelixHistoryAfterLoad(&store,store.savedGeneration,100);assert(!HqtBind(&store,0,&old,&binding));
 assert(!HqtCheck(&store,&old,&next,&binding));assert(!HqtApply(&store,&old,&next,&binding,1,1));
 for(i=0;i<16;i++)printf("%02x",store.archiveHead[i]);puts("");
 assert(store.slots[0].segmentOrdinal==1 && !store.slots[0].committedEffects[0] && store.slots[0].status==1);
 return 0;
}
