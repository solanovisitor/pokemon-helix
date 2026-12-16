int main(void)
{
    u8 art[2080];
    u8 reserved[104] = {0};
    struct AuroraIndividualRecord record = {0};
    u32 i;
    assert(sizeof(record) == 76);
    assert(sizeof(struct AuroraIndividualMailbox) == 2164);
    assert(AuroraIndividualCrc32((const u8 *)"123456789", 9) == 0xcbf43926);
    assert(AuroraIndividualValidatePayload(sAuroraIndividualArt, 2080, INDIVIDUAL_ART_CRC));
    for (i = 0; i <= 65535; i++)
        if (i != 2080)
            assert(!AuroraIndividualValidatePayload(sAuroraIndividualArt, i, INDIVIDUAL_ART_CRC));
    for (i = 0; i < sizeof(art); i++)
    {
        memcpy(art, sAuroraIndividualArt, sizeof(art));
        art[i] ^= 0x80;
        assert(!AuroraIndividualValidatePayload(art, sizeof(art), INDIVIDUAL_ART_CRC));
        assert(!AuroraIndividualValidatePayload(art, sizeof(art), AuroraIndividualCrc32(art, sizeof(art))));
    }
    assert(!AuroraIndividualValidatePayload(sAuroraIndividualArt, 2080, INDIVIDUAL_ART_CRC ^ 1));
    assert(AuroraIndividualReadState(reserved, 104) == AURORA_INDIVIDUAL_EMPTY);
    assert(AuroraIndividualReadState(reserved, 103) == AURORA_INDIVIDUAL_UNSUPPORTED);
    assert(AuroraIndividualReadState(reserved, 105) == AURORA_INDIVIDUAL_UNSUPPORTED);
    for (i = 0; i < 104; i++)
    {
        reserved[i] = 1;
        assert(AuroraIndividualReadState(reserved, 104) == AURORA_INDIVIDUAL_UNSUPPORTED);
        reserved[i] = 0;
    }
    record.magic = AURORA_INDIVIDUAL_MAGIC;
    record.version = AURORA_INDIVIDUAL_VERSION;
    record.flags = AURORA_INDIVIDUAL_PRESENT;
    memcpy(record.individualId, sIndividualId, 12);
    memcpy(record.genome, sIndividualGenome, 16);
    memcpy(record.artHash, sIndividualArtHash, 32);
    record.payloadCrc = INDIVIDUAL_ART_CRC;
    record.recordCrc = AuroraIndividualCrc32((const u8 *)&record, 72);
    assert(AuroraIndividualValidateRecord(&record));
    // Valid specimen-only saves migrate by setting the issued bit, without
    // changing the immutable identity/art or accepting arbitrary future flags.
    record.flags = AURORA_INDIVIDUAL_ISSUED;
    record.recordCrc = AuroraIndividualCrc32((const u8 *)&record, 72);
    assert(AuroraIndividualValidateRecord(&record));
    record.flags = AURORA_INDIVIDUAL_PRESENT;
    record.recordCrc = AuroraIndividualCrc32((const u8 *)&record, 72);
    memcpy(reserved, &record, sizeof(record));
    assert(AuroraIndividualReadState(reserved, 104) == AURORA_INDIVIDUAL_PRESENT);
    for (i = 0; i < 104; i++)
    {
        reserved[i] ^= 1;
        assert(AuroraIndividualReadState(reserved, 104) == AURORA_INDIVIDUAL_UNSUPPORTED);
        reserved[i] ^= 1;
    }
    for (i = 0; i < 72; i++)
    {
        struct AuroraIndividualRecord changed = record;
        ((u8 *)&changed)[i] ^= 1;
        changed.recordCrc = AuroraIndividualCrc32((const u8 *)&changed, 72);
        assert(!AuroraIndividualValidateRecord(&changed));
    }
    puts("specimen corruption, lengths, identity and reserved bytes passed");
    return 0;
}
