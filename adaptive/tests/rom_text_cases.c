// Appended to the current ROM validator by test_rom_text.py, never a copied
// implementation. This exercises the ROM's untrusted text boundary on the host.
static void TestGlyphAllowlist(void)
{
    static const u8 portuguese[] = {0x01,0x02,0x03,0x04,0x06,0x07,0x0A,0x0E,
        0x0F,0x12,0x16,0x17,0x18,0x19,0x1B,0x1C,0x1F,0x23,0x24,0x27,0x2F,0x5A,0x68,0x6F};
    u8 text[AI_BRIDGE_RESPONSE_CAPACITY];
    for (unsigned i = 0; i < 256; i++)
    {
        text[0] = i;
        bool expected = i == 0 || (i >= 0xA1 && i <= 0xAE)
            || i == 0xB4 || i == 0xB8 || i == 0xBA || i == 0xF0
            || (i >= 0xBB && i <= 0xEE);
        for (unsigned p = 0; p < sizeof portuguese; p++)
            if (i == portuguese[p])
                expected = true;
        assert(ValidateResponse(text, 1) == expected);
        if (expected)
        {
            assert(text[1] == EOS);
            assert(widths[HelixLatinBaseGlyph(i)] <= 6);
        }
    }
}

static void TestBoundsAndPages(void)
{
    u8 text[AI_BRIDGE_RESPONSE_CAPACITY] = {0xBB};
    const u8 good[] = {0xC3, 0xD0, 0xC9, 0xF0, 0, 0xBB, 0xFE,
                      0xBC, 0xFB, 0xBD, 0xFE, 0xBE};
    const u8 tooManyLines[] = {0xBB, 0xFE, 0xBB, 0xFE, 0xBB};
    const u8 tooManyPages[] = {0xBB, 0xFB, 0xBB, 0xFB, 0xBB};
    const u8 emptyLine[] = {0xBB, 0xFE};
    const u8 embeddedEnd[] = {0xBB, EOS, 0xBB};

    assert(!ValidateResponse(text, 0));
    assert(!ValidateResponse(text, AI_BRIDGE_RESPONSE_CAPACITY));
    assert(!ValidateResponse(text, UINT16_MAX));
    memcpy(text, good, sizeof good);
    assert(ValidateResponse(text, sizeof good));
    assert(text[sizeof good] == EOS);
    memcpy(text, tooManyLines, sizeof tooManyLines);
    assert(!ValidateResponse(text, sizeof tooManyLines));
    memcpy(text, tooManyPages, sizeof tooManyPages);
    assert(!ValidateResponse(text, sizeof tooManyPages));
    memcpy(text, emptyLine, sizeof emptyLine);
    assert(!ValidateResponse(text, sizeof emptyLine));
    memcpy(text, embeddedEnd, sizeof embeddedEnd);
    assert(!ValidateResponse(text, sizeof embeddedEnd));
    memset(text, 0xBB, 31);
    assert(!ValidateResponse(text, 31));
    memset(text, 0xBB, 30);
    assert(ValidateResponse(text, 30));
}

int main(void)
{
    u8 text[AI_BRIDGE_RESPONSE_CAPACITY];
    TestGlyphAllowlist();
    TestBoundsAndPages();
    // Cover every possible byte at every in-bounds payload length. Canary
    // bytes ensure rejected payloads never acquire an out-of-bounds EOS.
    for (unsigned byte = 0; byte < 256; byte++)
        for (unsigned length = 1; length < AI_BRIDGE_RESPONSE_CAPACITY; length++)
        {
            memset(text, byte, sizeof text);
            bool accepted = ValidateResponse(text, length);
            if (accepted)
                assert(text[length] == EOS);
            for (unsigned i = length + 1; i < sizeof text; i++)
                assert(text[i] == byte);
        }
    puts("ROM validator: glyphs, controls, bounds, pages and 61,184 byte/length cases passed");
    return 0;
}
