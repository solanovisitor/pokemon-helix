#ifndef HELIX_QUEST_PROGRAM_H
#define HELIX_QUEST_PROGRAM_H

#include <stdint.h>
#include <stddef.h>

/* Data only. No pointers or event-script addresses cross this ABI. */
#define HQP_MAGIC 0x31475051u
#define HQP_VERSION 1
#define HQP_SEGMENT_VERSION 2
#define HQP_NODES 32
#define HQP_CHOICES 32
#define HQP_TEXT 1536
#define HQP_EXIT 255
#define HQP_CANCEL (-2)
#define HQP_POLL (-1)
enum HqpOp { HQP_CHOICE=1, HQP_OBSERVE, HQP_ACTION, HQP_CHECKPOINT, HQP_END, HQP_NEXT_SEGMENT };
enum HqpResult { HQP_INVALID=0, HQP_ADVANCED, HQP_WAITING, HQP_PAUSED, HQP_COMPLETE, HQP_SEGMENT_WAIT };

struct HqpNode {
    uint8_t op, capability, next, alternate;
    uint16_t textOffset, textLength, argument, condition, choiceStart;
    uint8_t choiceCount, reserved;
};
struct HqpChoice {
    uint8_t target, reserved;
    uint16_t labelOffset, labelLength, reserved2;
};
struct HqpProgram {
    uint32_t magic;
    uint16_t version, size;
    uint8_t nodeCount, choiceCount, entry, locale;
    uint16_t textSize, reserved;
    uint32_t serial, revision;
    uint8_t instance[16], package[32];
    uint32_t crc, reserved2; /* QPG1: zero. QPG2: segmentOrdinal. */
    struct HqpNode nodes[HQP_NODES];
    struct HqpChoice choices[HQP_CHOICES];
    uint8_t text[HQP_TEXT];
};
struct HqpCursor { uint8_t node, status; uint16_t transitions; };
/* available must be read-only; execute is a trusted atomic native handler.
 * execute returns false only if it made no mutation. It is called exclusively
 * for an actual confirmation input, never a poll, timeout or model response. */
struct HqpHandlers {
    uint16_t capabilities;
    int (*available)(uint8_t capability, uint16_t argument, uint16_t condition, void *context);
    int (*observe)(uint8_t capability, uint16_t argument, uint16_t condition, void *context);
    int (*execute)(uint8_t node, uint8_t capability, uint16_t argument, void *context);
    void *context;
};

uint32_t HqpSegment(const struct HqpProgram *program);
uint32_t HqpChecksum(const struct HqpProgram *program);
int HqpValidate(const struct HqpProgram *program, uint16_t capabilities);
int HqpStart(const struct HqpProgram *program, struct HqpCursor *cursor, uint16_t capabilities);
int HqpStep(const struct HqpProgram *program, struct HqpCursor *cursor,
            int input, const struct HqpHandlers *handlers);

#endif
