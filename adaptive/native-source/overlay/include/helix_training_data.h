#ifndef GUARD_HELIX_TRAINING_DATA_H
#define GUARD_HELIX_TRAINING_DATA_H
struct HelixTrainingProfile {u16 species;u32 personality,otId;u8 stats[6],types[2];u16 moves[4];u8 name[11];};
static const struct HelixTrainingProfile sHelixTrainingProfile = {1580,1213740038u,1213741123u,{42,36,38,65,50,40},{12,1},{55,98,189,182},_("BRISA")};
#endif
