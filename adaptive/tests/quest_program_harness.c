#include "helix_quest_program.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int allowed=1, observed=1, executable=1, executions=0, observations=0;
static int Available(uint8_t capability, uint16_t argument, uint16_t condition, void *context)
{ (void)capability; (void)argument; (void)condition; (void)context; return allowed; }
static int Observe(uint8_t capability, uint16_t argument, uint16_t condition, void *context)
{ (void)capability; (void)argument; (void)condition; (void)context; ++observations; return observed; }
static int Execute(uint8_t node, uint8_t capability, uint16_t argument, void *context)
{ (void)node; (void)capability; (void)argument; (void)context; ++executions; return executable; }
static const struct HqpHandlers handlers={1u<<1, Available, Observe, Execute, NULL};

static void Seal(struct HqpProgram *p) { p->crc=HqpChecksum(p); }
static void Node(struct HqpNode *n, unsigned op, unsigned next)
{
    memset(n,0,sizeof(*n));
    n->op=op; n->next=next; n->alternate=HQP_EXIT; n->textLength=2;
    if (op==HQP_ACTION || op==HQP_OBSERVE) n->capability=1;
}
static void Basic(struct HqpProgram *p)
{
    memset(p,0,sizeof(*p));
    p->magic=HQP_MAGIC; p->version=HQP_VERSION; p->size=sizeof(*p);
    p->serial=p->revision=1; p->instance[0]=1; p->package[0]=2;
    p->nodeCount=2; p->textSize=2; p->text[0]=0xBB; p->text[1]=0xFF;
    Node(&p->nodes[0],HQP_ACTION,1); Node(&p->nodes[1],HQP_END,HQP_EXIT);
    Seal(p); assert(HqpValidate(p,handlers.capabilities));
}
static void Invalid(struct HqpProgram *p)
{ Seal(p); assert(!HqpValidate(p,handlers.capabilities)); }

static void Wire(void)
{
    struct HqpProgram base,p;
    unsigned byte,bit;
    Basic(&base);
    for (byte=0; byte<sizeof(p); ++byte) for(bit=0; bit<8; ++bit) {
        p=base; ((uint8_t *)&p)[byte]^=1u<<bit;
        assert(!HqpValidate(&p,handlers.capabilities));
    }
    p=base; p.magic^=1; Invalid(&p);
    p=base; p.version=3; Invalid(&p);
    p=base; --p.size; Invalid(&p);
    p=base; p.nodeCount=33; Invalid(&p);
    p=base; p.choiceCount=33; Invalid(&p);
    p=base; p.entry=1; Invalid(&p);
    p=base; p.locale=2; Invalid(&p);
    p=base; p.reserved=1; Invalid(&p);
    p=base; p.reserved2=1; Invalid(&p);
    p=base; p.textSize=1537; Invalid(&p);
    p=base; p.serial=0; Invalid(&p);
    p=base; p.revision=0; Invalid(&p);
    p=base; memset(p.instance,0,16); Invalid(&p);
    p=base; memset(p.package,0,32); Invalid(&p);
}

static void Padding(void)
{
    struct HqpProgram base,p;
    Basic(&base);
    p=base; p.nodes[2].op=HQP_END; Invalid(&p);
    p=base; p.choices[0].target=1; Invalid(&p);
    p=base; p.text[2]=0xBB; Invalid(&p);
    p=base; p.textSize=4; p.text[2]=0xBB; p.text[3]=0xFF; Invalid(&p);
    p=base; p.nodes[0].reserved=1; Invalid(&p);
    p=base; p.nodes[0].choiceCount=1; Invalid(&p);
    p=base; p.nodes[0].choiceStart=1; Invalid(&p);
    p=base; p.nodes[1].argument=1; Invalid(&p);
    p=base; p.nodes[1].condition=1; Invalid(&p);
    p=base; p.nodes[1].capability=1; Invalid(&p);
    p=base; p.nodes[0].capability=0; Invalid(&p);
    p=base; p.nodes[0].capability=2; Invalid(&p);
    p=base; p.nodes[0].capability=11; Invalid(&p);
    assert(!HqpValidate(&base,0));
}

static void Text(void)
{
    struct HqpProgram base,p;
    unsigned i;
    Basic(&base);
    for(i=0xF1; i<=0xFF; ++i) { p=base; p.text[0]=i; Invalid(&p); }
    p=base; p.nodes[0].textOffset=1536; Invalid(&p);
    p=base; p.nodes[0].textLength=65535; Invalid(&p);
    p=base; p.text[1]=0xBB; Invalid(&p);
    p=base; p.nodes[0].textLength=1; Invalid(&p);
    p=base; memset(p.text,0xBB,31); p.text[31]=0xFF; p.textSize=32;
    p.nodes[0].textLength=p.nodes[1].textLength=32; Invalid(&p);
    p=base; memset(p.text,0xBB,30); p.text[30]=0xFF; p.textSize=31;
    p.nodes[0].textLength=p.nodes[1].textLength=31; Seal(&p);
    assert(HqpValidate(&p,handlers.capabilities));
    p.text[15]=0xFE; Seal(&p); assert(HqpValidate(&p,handlers.capabilities));
    p.text[20]=0xFE; Invalid(&p);
}

static void Graph(void)
{
    struct HqpProgram base,p;
    Basic(&base);
    p=base; p.nodes[0].next=0; Invalid(&p);
    p=base; p.nodes[0].next=2; Invalid(&p);
    p=base; p.nodes[0].next=HQP_EXIT; Invalid(&p);
    p=base; p.nodes[0].alternate=0; Invalid(&p);
    p=base; p.nodes[1].next=1; Invalid(&p);
    p=base; p.nodes[1].alternate=1; Invalid(&p);
    p=base; p.nodeCount=3; Node(&p.nodes[2],HQP_END,HQP_EXIT); Invalid(&p);
    p=base; p.nodes[0].op=HQP_CHECKPOINT; p.nodes[0].capability=0; p.nodes[0].alternate=1; Invalid(&p);
}

static void Input(void)
{
    struct HqpProgram p;
    struct HqpCursor c, before;
    Basic(&p); executions=0;
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_WAITING);
    assert(HqpStep(&p,&c,HQP_CANCEL,&handlers)==HQP_PAUSED);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_WAITING);
    assert(executions==0 && c.node==0);
    before=c;
    assert(HqpStep(&p,&c,1,&handlers)==HQP_INVALID);
    assert(HqpStep(&p,&c,-3,&handlers)==HQP_INVALID);
    assert(HqpStep(&p,&c,4,&handlers)==HQP_INVALID);
    assert(!memcmp(&c,&before,sizeof(c)) && executions==0);
    assert(HqpStep(&p,&c,0,&handlers)==HQP_ADVANCED);
    assert(executions==1 && c.node==1);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_COMPLETE);
    assert(HqpStep(&p,&c,0,&handlers)==HQP_COMPLETE && executions==1);
}

static void Unavailable(void)
{
    struct HqpProgram p;
    struct HqpCursor c;
    Basic(&p); executions=observations=0; allowed=0;
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    assert(HqpStep(&p,&c,0,&handlers)==HQP_PAUSED && c.node==0 && executions==0);
    allowed=1; executable=0;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_PAUSED && c.node==0 && executions==1);
    p.nodes[0].alternate=1; Seal(&p);
    assert(HqpStep(&p,&c,0,&handlers)==HQP_ADVANCED && c.node==1);
    Basic(&p); p.nodes[0].op=HQP_OBSERVE; Seal(&p);
    observed=0; assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_PAUSED && observations==1 && executions==2);
    observed=1; assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_ADVANCED && observations==2);
}

static void Branching(void)
{
    struct HqpProgram p,original;
    struct HqpCursor c;
    unsigned i;
    Basic(&p); p.nodeCount=4; p.choiceCount=2;
    Node(&p.nodes[0],HQP_CHOICE,HQP_EXIT); p.nodes[0].choiceCount=2;
    Node(&p.nodes[1],HQP_ACTION,3); Node(&p.nodes[2],HQP_OBSERVE,3);
    Node(&p.nodes[3],HQP_END,HQP_EXIT);
    for(i=0; i<2; ++i) { p.choices[i].target=i+1; p.choices[i].labelLength=2; }
    Seal(&p); assert(HqpValidate(&p,handlers.capabilities)); original=p;
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_WAITING);
    assert(HqpStep(&p,&c,2,&handlers)==HQP_INVALID);
    assert(HqpStep(&p,&c,1,&handlers)==HQP_ADVANCED && c.node==2);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_ADVANCED && c.node==3);
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_COMPLETE);
    p=original; p.choices[0].reserved=1; Invalid(&p);
    p=original; p.choices[0].reserved2=1; Invalid(&p);
    p=original; p.choices[0].target=0; Invalid(&p);
    p=original; p.choices[0].target=4; Invalid(&p);
    p=original; p.nodes[0].choiceCount=5; Invalid(&p);
    p=original; p.nodes[0].choiceStart=1; Invalid(&p);
    p=original; p.nodes[0].next=1; Invalid(&p);
    p=original; p.choices[0].labelOffset=2; Invalid(&p);
}

static void Longest(void)
{
    struct HqpProgram p;
    struct HqpCursor c;
    unsigned i;
    Basic(&p); p.nodeCount=32;
    for(i=0; i<31; ++i) Node(&p.nodes[i],HQP_CHECKPOINT,i+1);
    Node(&p.nodes[31],HQP_END,HQP_EXIT); Seal(&p);
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    for(i=0; i<31; ++i) {
        assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_ADVANCED);
        assert(c.node==i+1 && c.transitions==i+1);
    }
    assert(HqpStep(&p,&c,HQP_POLL,&handlers)==HQP_COMPLETE);
}

static void CorruptCursor(void)
{
    struct HqpProgram p;
    struct HqpCursor c, before;
    Basic(&p); executions=0;
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_WAITING);
    c.status=HQP_COMPLETE;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_INVALID);
    c.status=HQP_WAITING; c.transitions=1;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_INVALID);
    c.transitions=32;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_INVALID);
    c.transitions=0; c.node=2;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_INVALID);
    assert(executions==0);
    c.node=0; p.nodes[0].argument^=1;
    assert(HqpStep(&p,&c,0,&handlers)==HQP_INVALID && executions==0);
    before=c;
    assert(HqpStart(&p,&c,handlers.capabilities)==HQP_INVALID);
    assert(!memcmp(&c,&before,sizeof(c)));
}

int main(int argc, char **argv)
{
    static void (*cases[])(void)={Wire,Padding,Text,Graph,Input,Unavailable,Branching,Longest,CorruptCursor};
    assert(argc==2); cases[atoi(argv[1])](); puts("quest program case passed"); return 0;
}
