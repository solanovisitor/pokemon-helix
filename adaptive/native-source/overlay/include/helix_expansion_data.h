#ifndef GUARD_HELIX_EXPANSION_DATA_H
#define GUARD_HELIX_EXPANSION_DATA_H
#define HELIX_EXPANSION_FIELD_ENABLED 1
struct ExpansionProfile {u16 species;u32 personality,otId;u8 stats[6],types[2];u16 moves[4];u8 name[11];u8 style;};
static const struct ExpansionProfile sExpansionProfiles[2] = {
{1579,1213740036u,1213741121u,{46,50,40,35,40,38},{1,5},{33,98,189,106},_("TALO"),2},
{1580,1213740037u,1213741122u,{42,36,38,65,50,40},{12,1},{55,98,189,129},_("BRISA"),3},
};
const u8 gHelixExpansionContentDigest[32] = {134,87,228,17,16,157,5,116,165,46,143,163,248,242,171,45,10,111,133,81,79,100,237,219,191,7,145,81,126,160,181,14};
#endif
