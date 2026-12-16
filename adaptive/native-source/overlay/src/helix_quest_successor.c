#include "helix_quest_successor.h"
#include "helix_dynamic_history.h"
#include <string.h>

static u32 Matches(const struct HelixContentCheckpoint *slot,const struct HqpProgram *program)
{
    return slot->segmentOrdinal==HqpSegment(program) && slot->serial==program->serial && slot->programRevision==program->revision
        && !memcmp(slot->instanceId,program->instance,16) && !memcmp(slot->contentHash,program->package,32);
}
static u32 Safe(const struct HqpProgram *program,u32 checkpoint)
{
    return checkpoint<program->nodeCount && (program->nodes[checkpoint].op==HQP_CHOICE
        || program->nodes[checkpoint].op==HQP_CHECKPOINT);
}
static u32 Bind(const struct HelixContentStorage *store,u32 slot,const struct HqpProgram *resident,struct HqsBinding *out,u32 terminal)
{
    const struct HelixContentCheckpoint *s;
    if(!out || slot>=2 || HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK
        || !HqpValidate(resident,HQS_CAPABILITIES)) return HQS_INVALID;
    s=&store->slots[slot];
    if(s->status!=HELIX_CONTENT_SLOT_ACTIVE || !Matches(s,resident)) return HQS_STALE;
    if(s->pendingEffect!=HELIX_CONTENT_STORAGE_NO_EFFECT || (terminal
        ?(s->checkpoint>=resident->nodeCount || resident->nodes[s->checkpoint].op!=HQP_NEXT_SEGMENT)
        :!Safe(resident,s->checkpoint))) return HQS_UNSAFE;
    memset(out,0,sizeof(*out));out->slot=slot;out->mutation=store->mutationRevision;
    out->receipt=s->receiptRevision;out->generation=store->savedGeneration;
    out->revision=s->programRevision;out->checkpoint=s->checkpoint;
    out->segment=s->segmentOrdinal;out->archiveCount=store->archiveCount;out->epoch=gHelixDynamicEventRing.epoch;
    memcpy(out->archiveHead,store->archiveHead,16);
    memcpy(out->storeId,store->storeId,16);memcpy(out->oldPackage,s->contentHash,32);memcpy(out->instance,s->instanceId,16);
    return HQS_OK;
}
u32 HqsBind(const struct HelixContentStorage *store,u32 slot,const struct HqpProgram *p,struct HqsBinding *out)
{ return Bind(store,slot,p,out,0); }
static u32 TextSame(const struct HqpProgram *a,u32 offsetA,u32 lengthA,
    const struct HqpProgram *b,u32 offsetB,u32 lengthB)
{
    return lengthA==lengthB && !memcmp(a->text+offsetA,b->text+offsetB,lengthA);
}
static u32 PrefixSame(const struct HqpProgram *a,const struct HqpProgram *b,u32 boundary)
{
    u32 i,j;
    for(i=0;i<boundary;i++) {
        const struct HqpNode *x=&a->nodes[i],*y=&b->nodes[i];
        if(x->op!=y->op || x->capability!=y->capability || x->next!=y->next || x->alternate!=y->alternate
            || x->argument!=y->argument || x->condition!=y->condition || x->choiceCount!=y->choiceCount
            || !TextSame(a,x->textOffset,x->textLength,b,y->textOffset,y->textLength)) return 0;
        for(j=0;j<x->choiceCount;j++) {
            const struct HqpChoice *ca=&a->choices[x->choiceStart+j],*cb=&b->choices[y->choiceStart+j];
            if(ca->target!=cb->target || !TextSame(a,ca->labelOffset,ca->labelLength,b,cb->labelOffset,cb->labelLength)) return 0;
        }
    }
    return 1;
}
u32 HqsCheck(const struct HelixContentStorage *store,const struct HqpProgram *resident,
    const struct HqpProgram *proposal,const struct HqsBinding *binding)
{
    const struct HelixContentCheckpoint *slot;
    u32 i;
    if(!binding || binding->slot>=2 || HelixContentStorage_Validate(store)!=HELIX_STORAGE_OK
        || !HqpValidate(resident,HQS_CAPABILITIES) || !HqpValidate(proposal,HQS_CAPABILITIES)) return HQS_INVALID;
    slot=&store->slots[binding->slot];
    if(memcmp(store->storeId,binding->storeId,16) || memcmp(slot->instanceId,binding->instance,16)
        || proposal->serial!=resident->serial || memcmp(proposal->instance,resident->instance,16)
        || proposal->locale!=resident->locale || HqpSegment(proposal)!=HqpSegment(resident)
        || binding->segment!=HqpSegment(resident) || proposal->version<resident->version) return HQS_STALE;
    if(Matches(slot,proposal) && !memcmp(resident,proposal,sizeof(*resident))
        && binding->revision!=0xffffffffu && proposal->revision==binding->revision+1)
        return HQS_ALREADY;
    if(slot->status!=HELIX_CONTENT_SLOT_ACTIVE || !Matches(slot,resident)
        || slot->checkpoint!=binding->checkpoint || slot->receiptRevision!=binding->receipt
        || store->mutationRevision!=binding->mutation || store->savedGeneration!=binding->generation
        || resident->revision!=binding->revision || memcmp(resident->package,binding->oldPackage,32)) return HQS_STALE;
    if(binding->revision==0xffffffffu || store->mutationRevision==0xffffffffu) return HQS_EXHAUSTED;
    if(proposal->revision!=resident->revision+1 || !memcmp(proposal->package,resident->package,32)) return HQS_INVALID;
    if(slot->pendingEffect!=HELIX_CONTENT_STORAGE_NO_EFFECT || !Safe(resident,binding->checkpoint)
        || !Safe(proposal,binding->checkpoint)) return HQS_UNSAFE;
    for(i=0;i<32;i++) if(slot->committedEffects[0]&(1u<<i))
        if(i>=binding->checkpoint || resident->nodes[i].op!=HQP_ACTION) return HQS_UNSAFE;
    if(!PrefixSame(resident,proposal,binding->checkpoint)) return HQS_PREFIX_CHANGED;
    return HQS_OK;
}
u32 HqsApply(struct HelixContentStorage *store,struct HqpProgram *resident,const struct HqpProgram *proposal,
    const struct HqsBinding *binding,u32 consent)
{
    u32 result;
    struct HelixContentCheckpoint *slot;
    if(consent!=1) return HQS_NO_CONSENT;
    result=HqsCheck(store,resident,proposal,binding);
    if(result!=HQS_OK) return result;
    slot=&store->slots[binding->slot];
    /* No callbacks, yields or save writes in this atomic publication. */
    memcpy(slot->contentHash,proposal->package,32);slot->programRevision=proposal->revision;
    ++store->mutationRevision;slot->receiptRevision=store->mutationRevision;
    store->crc=HelixContentStorage_Crc(store);
    memcpy(resident,proposal,sizeof(*resident));
    return HQS_OK;
}
u32 HqsFutureInfo(const struct HqpProgram *program,u32 checkpoint,u32 *capabilities,u32 *sampleCost)
{
    u8 reached[32]={0},cost[32]={0};u32 i,j,mask=0;
    if(!capabilities || !sampleCost || !HqpValidate(program,HQS_CAPABILITIES) || checkpoint>=program->nodeCount) return HQS_INVALID;
    reached[checkpoint]=1;
    for(i=checkpoint;i<program->nodeCount;i++) if(reached[i]) {
        const struct HqpNode *n=&program->nodes[i];
        if(n->op==HQP_ACTION) mask|=1u<<n->capability;
        if(n->op==HQP_CHOICE) for(j=0;j<n->choiceCount;j++) reached[program->choices[n->choiceStart+j].target]=1;
        else {
            if(n->next!=HQP_EXIT) reached[n->next]=1;
            if(n->alternate!=HQP_EXIT) reached[n->alternate]=1;
        }
    }
    for(i=program->nodeCount;i>checkpoint;i--) {
        const struct HqpNode *n=&program->nodes[i-1];u32 maximum=0;
        if(n->op==HQP_CHOICE) for(j=0;j<n->choiceCount;j++) {
            u32 branch=cost[program->choices[n->choiceStart+j].target];if(branch>maximum) maximum=branch;
        } else {
            if(n->next!=HQP_EXIT) maximum=cost[n->next];
            if(n->alternate!=HQP_EXIT && cost[n->alternate]>maximum) maximum=cost[n->alternate];
        }
        cost[i-1]=maximum+(n->op==HQP_ACTION && n->capability==4);
    }
    *capabilities=mask;*sampleCost=cost[checkpoint];return HQS_OK;
}

u32 HqsPreparationMethod(const struct HqpProgram *program,u32 checkpoint)
{
    u8 states[32]={0};u32 i,j,terminal=0,methods=0;
    if(!HqpValidate(program,HQS_CAPABILITIES) || program->version!=2 || checkpoint>=program->nodeCount) return 0;
    states[checkpoint]=1; /* This path has not prepared a method yet. */
    for(i=checkpoint;i<program->nodeCount;i++) if(states[i]) {
        const struct HqpNode *node=&program->nodes[i];u32 state=states[i];
        if(node->op==HQP_END) return 0;
        if(node->op==HQP_NEXT_SEGMENT) {terminal|=state;continue;}
        if(node->op==HQP_ACTION && node->capability==4) {
            if(node->argument!=1 && node->argument!=2) return 0;
            state=1u<<node->argument;methods|=state;
        }
        if(node->op==HQP_CHOICE) for(j=0;j<node->choiceCount;j++)
            states[program->choices[node->choiceStart+j].target]|=state;
        else {
            if(node->next!=HQP_EXIT) states[node->next]|=state;
            /* An unsuccessful action does not establish its proposed method. */
            if(node->alternate!=HQP_EXIT) states[node->alternate]|=states[i];
        }
    }
    if(terminal==2 && methods==2) return 1;
    if(terminal==4 && methods==4) return 2;
    return 0;
}

u32 HqsCheckGoal(const struct HqpProgram *resident,const struct HqpProgram *proposal,u32 checkpoint,u32 goal)
{
    u32 mask,cost,i,j,different=0,preparation;
    u8 reached[2][32]={{0}};
    const struct HqpProgram *programs[2]={resident,proposal};
    if(goal>3 || !HqpValidate(resident,HQS_CAPABILITIES)
        || HqsFutureInfo(proposal,checkpoint,&mask,&cost)!=HQS_OK) return HQS_INVALID;
    preparation=HqsPreparationMethod(proposal,checkpoint);
    if(goal==1 && ((!(mask&(1u<<5)) && preparation!=1) || (mask&(1u<<6)) || preparation==2)) return HQS_INVALID;
    if(goal==2 && ((!(mask&(1u<<6)) && preparation!=2) || (mask&(1u<<5)) || preparation==1)) return HQS_INVALID;
    if(goal==3 && cost) return HQS_INVALID;
    if(checkpoint>=resident->nodeCount) return HQS_INVALID;
    for(j=0;j<2;j++) {
        const struct HqpProgram *p=programs[j];reached[j][checkpoint]=1;
        for(i=checkpoint;i<p->nodeCount;i++) if(reached[j][i]) {
            const struct HqpNode *n=&p->nodes[i];u32 k;
            if(n->op==HQP_CHOICE) for(k=0;k<n->choiceCount;k++) reached[j][p->choices[n->choiceStart+k].target]=1;
            else {if(n->next!=HQP_EXIT) reached[j][n->next]=1;if(n->alternate!=HQP_EXIT) reached[j][n->alternate]=1;}
        }
    }
    for(i=checkpoint;!different && i<32;i++) {
        if(reached[0][i]!=reached[1][i]) {different=1;break;}
        if(!reached[0][i]) continue;
        const struct HqpNode *a=&resident->nodes[i],*b=&proposal->nodes[i];
        if(a->op!=b->op || a->capability!=b->capability || a->argument!=b->argument
            || a->condition!=b->condition || a->next!=b->next || a->alternate!=b->alternate
            || a->choiceCount!=b->choiceCount) different=1;
        for(j=0;!different && j<a->choiceCount;j++)
            if(resident->choices[a->choiceStart+j].target!=proposal->choices[b->choiceStart+j].target) different=1;
    }
    return different?HQS_OK:HQS_INVALID;
}

u32 HqtBind(const struct HelixContentStorage *store,u32 slot,const struct HqpProgram *p,struct HqsBinding *out)
{
    u32 i,result=Bind(store,slot,p,out,1);
    if(result!=HQS_OK) return result;
    if(!HelixHistoryFullySaved(store,store->savedGeneration) || HelixHistoryBusy()) return HQS_UNSAFE;
    if(out->revision==0xffffffffu || out->segment==0xffffffffu || out->mutation==0xffffffffu
        || store->archiveCount==0xffffffffu) return HQS_EXHAUSTED;
    for(i=0;i<32;i++) if(store->slots[slot].committedEffects[0]&(1u<<i))
        if(i>=out->checkpoint || p->nodes[i].op!=HQP_ACTION) return HQS_UNSAFE;
    return HQS_OK;
}
u32 HqtCheck(const struct HelixContentStorage *store,const struct HqpProgram *resident,
    const struct HqpProgram *proposal,const struct HqsBinding *binding)
{
    struct HqsBinding current;u32 result;
    if(!binding || !HqpValidate(proposal,HQS_CAPABILITIES) || proposal->version!=HQP_SEGMENT_VERSION) return HQS_INVALID;
    result=HqtBind(store,binding->slot,resident,&current);if(result!=HQS_OK) return result;
    if(memcmp(&current,binding,sizeof(current)) || proposal->serial!=resident->serial
        || memcmp(proposal->instance,resident->instance,16) || proposal->locale!=resident->locale) return HQS_STALE;
    if(proposal->revision!=resident->revision+1 || HqpSegment(proposal)!=HqpSegment(resident)+1
        || !memcmp(proposal->package,resident->package,32)) return HQS_INVALID;
    return HQS_OK;
}
u32 HqtApply(struct HelixContentStorage *store,struct HqpProgram *resident,const struct HqpProgram *proposal,
    const struct HqsBinding *binding,u32 archiveAck,u32 consent)
{
    struct HelixContentCheckpoint old;u32 result;
    if(consent!=1 || archiveAck!=1) return HQS_NO_CONSENT;
    result=HqtCheck(store,resident,proposal,binding);if(result!=HQS_OK) return result;
    old=store->slots[binding->slot];
    result=HelixContentStorage_AdvanceSegment(store,binding->slot,&old,proposal->package,proposal->revision,HqpSegment(proposal),archiveAck);
    if(result!=HELIX_STORAGE_OK) return result==HELIX_STORAGE_EXHAUSTED?HQS_EXHAUSTED:HQS_STALE;
    memcpy(resident,proposal,sizeof(*resident));return HQS_OK;
}
