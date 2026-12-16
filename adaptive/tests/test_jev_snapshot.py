from copy import deepcopy
import struct
import unittest

from companion.jev_snapshot import (
    DESCRIPTOR, MAGIC, WIRE_SIZE, _fnv, decode_snapshot, legal_candidates,
    public_projection, public_state_hash, verify_descriptor,
)


def wire(status=1):
    raw = bytearray(WIRE_SIZE)
    struct.pack_into("<IIHH5I", raw, 0, 2, MAGIC, 1, WIRE_SIZE, 1, 1, 42, 0, 0)
    struct.pack_into("<H", raw, 32, 1)
    raw[48:56] = bytes((status, 2, 15, 15, 1, 0, 2, 1))
    for side, start in enumerate((64, 128)):
        struct.pack_into("<8H4H", raw, start, 1600 + side, 20, 20, 12, 11, 13, 12, 13,
                         33, 55, 93 if side == 0 else 129, 45 if side == 0 else 106)
        raw[start+24:start+28] = bytes((35, 25, 25, 40))
        raw[start+28:start+36] = bytes([6] * 8)
        raw[start+36:start+40] = bytes((12, 15 if side == 0 else 12, 9, 5))
        struct.pack_into("<H", raw, start+42, 35)
        raw[start+49] = 1 if side == 0 else 3
        raw[start+50] = 15
    struct.pack_into("<I", raw, 192, 2)
    rehash(raw)
    return raw


def rehash(raw):
    struct.pack_into("<I", raw, 24, _fnv(raw[28:192]))


class SnapshotTests(unittest.TestCase):
    def test_wire_descriptor_and_native_move_projection(self):
        verify_descriptor(struct.pack("<16I", *DESCRIPTOR))
        state = decode_snapshot(wire())
        self.assertEqual(state["battle_epoch"], 1)
        candidates = legal_candidates(state)
        self.assertEqual([x["id"] for x in candidates], ["move:0", "move:1", "move:2", "move:3"])
        self.assertEqual(candidates[2]["effect"], "damage_possible_confusion")
        self.assertEqual(candidates[3]["category"], "status")

    def test_torn_bad_hash_bad_size_or_wrong_descriptor_refused(self):
        for offset, value in ((0, 3), (192, 4), (100, 2)):
            raw = wire()
            struct.pack_into("<I", raw, offset, value)
            with self.assertRaises(ValueError):
                decode_snapshot(raw)
        with self.assertRaises(ValueError):
            decode_snapshot(wire()[:-1])
        with self.assertRaises(ValueError):
            verify_descriptor(bytes(64))

    def test_future_information_never_projected(self):
        state = decode_snapshot(wire())
        state["gRngValue"] = 999
        state["chosen_enemy_move"] = 1
        state["battlers"][1]["remaining_confusion_turns"] = 4
        public = public_projection(state)
        self.assertNotIn("gRngValue", public)
        self.assertNotIn("chosen_enemy_move", public)
        self.assertNotIn("remaining_confusion_turns", public["opponent"])
        self.assertEqual(public["opponent_next_action"], "unknown")
        self.assertEqual(len(public_state_hash(state)), 64)

    def test_hidden_duration_rejected_even_if_hash_matches(self):
        raw = wire()
        raw[128+48] = 4
        rehash(raw)
        with self.assertRaisesRegex(ValueError, "Private duration"):
            decode_snapshot(raw)

    def test_unsupported_never_publishes_candidates(self):
        raw = wire()
        raw[48] = 2
        raw[50] = raw[51] = raw[114] = raw[178] = 0
        struct.pack_into("<I", raw, 28, 4)
        rehash(raw)
        state = decode_snapshot(raw)
        self.assertEqual(legal_candidates(state), [])
        with self.assertRaises(ValueError):
            public_projection(state)

    def test_zero_pp_unknown_move_and_inconsistent_masks_fail_closed(self):
        for offset, value in ((64+24, 0), (64+16, 99), (50, 3), (64+42, 36)):
            raw = wire()
            raw[offset] = value
            rehash(raw)
            with self.assertRaises(ValueError):
                decode_snapshot(raw)

    def test_frames_do_not_change_public_state_identity(self):
        before = decode_snapshot(wire())
        raw = wire()
        struct.pack_into("<I", raw, 20, 12345)
        after = decode_snapshot(raw)
        self.assertEqual(public_state_hash(before), public_state_hash(after))


if __name__ == "__main__":
    unittest.main()
