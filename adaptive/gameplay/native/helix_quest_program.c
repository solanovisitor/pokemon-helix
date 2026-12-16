#include "helix_quest_program.h"
#include <string.h>

_Static_assert(sizeof(struct HqpNode) == 16, "node ABI");
_Static_assert(sizeof(struct HqpChoice) == 8, "choice ABI");
_Static_assert(offsetof(struct HqpProgram, nodes) == 80, "header ABI");
_Static_assert(offsetof(struct HqpProgram, crc) == 72, "checksum ABI");
_Static_assert(sizeof(struct HqpProgram) == 2384, "program ABI");

static int Zero(const void *data, size_t size)
{
    const uint8_t *bytes = data;
    size_t i;
    for (i=0; i<size; i++) if (bytes[i]) return 0;
    return 1;
}

uint32_t HqpSegment(const struct HqpProgram *p)
{ return p && p->version==HQP_SEGMENT_VERSION?p->reserved2:0; }

uint32_t HqpChecksum(const struct HqpProgram *program)
{
    const uint8_t *bytes = (const uint8_t *)program;
    uint32_t crc = 0xFFFFFFFFu;
    size_t i;
    unsigned bit;
    if (!program) return 0;
    for (i=0; i<sizeof(*program); i++) {
        crc ^= i>=72 && i<76 ? 0 : bytes[i];
        for (bit=0; bit<8; bit++) crc = (crc >> 1) ^ (0xEDB88320u & (0u-(crc&1)));
    }
    return ~crc;
}

static int Glyph(uint8_t b)
{
    static const uint8_t accents[] = {1,2,3,4,6,7,10,14,15,18,22,23,24,25,27,28,31,35,36,39,47,90,104,111};
    unsigned i;
    if (b==0 || (b>=0xA1 && b<=0xAE) || b==0xB4 || b==0xB8 || b==0xBA
        || (b>=0xBB && b<=0xEE) || b==0xF0) return 1;
    for (i=0; i<sizeof(accents); i++) if (accents[i]==b) return 1;
    return 0;
}

static int Text(const struct HqpProgram *p, unsigned start, unsigned count, int label)
{
    unsigned i, column=0, lines=1;
    if (count<2 || start+count>p->textSize || p->text[start+count-1]!=0xFF) return 0;
    for (i=0; i<count-1; i++) {
        uint8_t b=p->text[start+i];
        if (b==0xFE) {
            if (label || !column || ++lines>2) return 0;
            column=0;
        } else if (!Glyph(b) || ++column>(label?20u:30u)) return 0;
    }
    return column!=0;
}

static int Forward(unsigned from, unsigned to, unsigned count)
{ return to>from && to<count; }

static void MarkText(uint8_t *used, unsigned start, unsigned count)
{
    unsigned i;
    for (i=start; i<start+count; ++i) used[i/8] |= 1u<<(i%8);
}

int HqpValidate(const struct HqpProgram *p, uint16_t capabilities)
{
    uint8_t usedText[HQP_TEXT/8]={0};
    uint32_t reached=1;
    unsigned i,j,usedChoices=0;
    if (!p || p->magic!=HQP_MAGIC || (p->version!=HQP_VERSION && p->version!=HQP_SEGMENT_VERSION) || p->size!=sizeof(*p)
        || !p->nodeCount || p->nodeCount>HQP_NODES || p->choiceCount>HQP_CHOICES
        || p->entry!=0 || p->locale>1 || !p->textSize || p->textSize>HQP_TEXT
        || p->reserved || (p->version==1 && p->reserved2) || !p->serial || !p->revision || HqpSegment(p)>=p->revision
        || Zero(p->instance,16) || Zero(p->package,32) || p->crc!=HqpChecksum(p)
        || !Zero(p->nodes+p->nodeCount, (HQP_NODES-p->nodeCount)*sizeof(p->nodes[0]))
        || !Zero(p->choices+p->choiceCount, (HQP_CHOICES-p->choiceCount)*sizeof(p->choices[0]))
        || !Zero(p->text+p->textSize, HQP_TEXT-p->textSize)) return 0;
    for (i=0; i<p->nodeCount; i++) {
        const struct HqpNode *n=&p->nodes[i];
        if (!(reached & (1u<<i)) || n->reserved || n->op<HQP_CHOICE || n->op>(p->version==1?HQP_END:HQP_NEXT_SEGMENT)
            || !Text(p,n->textOffset,n->textLength,0)) return 0;
        MarkText(usedText,n->textOffset,n->textLength);
        if (n->op==HQP_ACTION || n->op==HQP_OBSERVE) {
            if (!n->capability || n->capability>12 || !(capabilities & (1u<<n->capability))) return 0;
        } else if (n->capability || n->argument || n->condition) return 0;
        if (n->op==HQP_CHOICE) {
            if (!n->choiceCount || n->choiceCount>(p->version==1?4u:32u) || n->choiceStart!=usedChoices
                || usedChoices+n->choiceCount>p->choiceCount || n->next!=HQP_EXIT || n->alternate!=HQP_EXIT) return 0;
            for (j=0; j<n->choiceCount; j++) {
                const struct HqpChoice *c=&p->choices[usedChoices++];
                if (c->reserved || c->reserved2 || !Forward(i,c->target,p->nodeCount)
                    || !Text(p,c->labelOffset,c->labelLength,1)) return 0;
                MarkText(usedText,c->labelOffset,c->labelLength);
                reached |= 1u<<c->target;
            }
        } else {
            if (n->choiceCount || n->choiceStart) return 0;
            if (n->op==HQP_END || n->op==HQP_NEXT_SEGMENT) {
                if (n->next!=HQP_EXIT || n->alternate!=HQP_EXIT) return 0;
            } else {
                if (!Forward(i,n->next,p->nodeCount)) return 0;
                reached |= 1u<<n->next;
                if (n->alternate!=HQP_EXIT) {
                    if ((n->op!=HQP_ACTION && n->op!=HQP_OBSERVE) || !Forward(i,n->alternate,p->nodeCount)) return 0;
                    reached |= 1u<<n->alternate;
                }
            }
        }
    }
    for (i=0; i<p->textSize; ++i) if (!(usedText[i/8] & (1u<<(i%8)))) return 0;
    return usedChoices==p->choiceCount;
}

int HqpStart(const struct HqpProgram *p, struct HqpCursor *cursor, uint16_t capabilities)
{
    if (!cursor || !HqpValidate(p,capabilities)) return HQP_INVALID;
    cursor->node=p->entry; cursor->status=HQP_WAITING; cursor->transitions=0;
    return HQP_WAITING;
}

int HqpStep(const struct HqpProgram *p, struct HqpCursor *c, int input, const struct HqpHandlers *h)
{
    const struct HqpNode *n;
    unsigned target;
    if (!c || !h || !h->available || !h->observe || !h->execute
        || !HqpValidate(p,h->capabilities) || c->node>=p->nodeCount || c->transitions>=HQP_NODES
        || c->transitions>c->node
        || c->status<HQP_ADVANCED || c->status>HQP_SEGMENT_WAIT || input<HQP_CANCEL || input>(p->version==1?3:31)) return HQP_INVALID;
    if (c->status==HQP_COMPLETE)
        return p->nodes[c->node].op==HQP_END ? HQP_COMPLETE : HQP_INVALID;
    if (c->status==HQP_SEGMENT_WAIT && p->nodes[c->node].op!=HQP_NEXT_SEGMENT) return HQP_INVALID;
    if (input==HQP_CANCEL) { c->status=HQP_PAUSED; return HQP_PAUSED; }
    n=&p->nodes[c->node];
    if (n->op==HQP_END) { c->status=HQP_COMPLETE; return HQP_COMPLETE; }
    if (n->op==HQP_NEXT_SEGMENT) { c->status=HQP_SEGMENT_WAIT; return HQP_SEGMENT_WAIT; }
    target=n->next;
    if (n->op==HQP_CHOICE) {
        if (input==HQP_POLL) { c->status=HQP_WAITING; return HQP_WAITING; }
        if (input>=n->choiceCount) return HQP_INVALID;
        target=p->choices[n->choiceStart+input].target;
    } else if (n->op==HQP_OBSERVE || n->op==HQP_ACTION) {
        if (n->op==HQP_ACTION && input==HQP_POLL) { c->status=HQP_WAITING; return HQP_WAITING; }
        if (n->op==HQP_ACTION && input!=0) return HQP_INVALID;
        if (!h->available(n->capability,n->argument,n->condition,h->context)
            || (n->op==HQP_OBSERVE ? !h->observe(n->capability,n->argument,n->condition,h->context)
                : !h->execute(c->node,n->capability,n->argument,h->context))) {
            if (n->alternate==HQP_EXIT) { c->status=HQP_PAUSED; return HQP_PAUSED; }
            target=n->alternate;
        }
    }
    c->node=target; c->transitions++; c->status=HQP_ADVANCED;
    return HQP_ADVANCED;
}
