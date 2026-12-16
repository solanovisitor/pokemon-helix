"""Read-only, conservative XP limits for the retained native DNA experiment.

This is a plausibility ceiling, not a reconstruction of which optional bonuses
actually applied. The native adapter accepts only the audited v16b ROM: Gen 9
scaled/full-participant XP, no level cap, no extra external XP multiplier.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
import struct
import subprocess

ROM_SHA256 = "fcb9df4c711745ed056185132d95f723594180aefa0543bc8b321bfbbd7d3b61"
ELF_SHA256 = "e3e278ed3c7ade33611ad4441b70d6aea66d59dc74991af2d9da7563726091f7"
PROFILE = "helix-v16b-gen9-scaled-xp-ceiling-v1"


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid XP audit " + label)
    return value


def expected_moves_from_learnset(learnset, before_level, after_level, prior_moves):
    """Only automatic empty-slot learning; decisions/replacements need new proof."""
    before_level = _integer(before_level, 1, 100, "previous learning level")
    after_level = _integer(after_level, before_level, 100, "new learning level")
    if not isinstance(prior_moves, (list, tuple)) or len(prior_moves) != 4:
        raise ValueError("Learning requires four previous move slots")
    moves = [_integer(move, 0, 2047, "previous move") for move in prior_moves]
    entries = tuple(learnset)
    if len(entries) > 128:
        raise ValueError("Unbounded native learnset")
    for level, move in entries:
        _integer(level, 0, 100, "learning level")
        _integer(move, 1, 2047, "learned move")
        if before_level < level <= after_level and move not in moves:
            if 0 not in moves:
                raise ValueError("Move replacement/decline requires explicit native choice evidence")
            moves[moves.index(0)] = move
    return moves


class ExperienceBounds:
    """Pure table-based ceiling plus cumulative accounting per observed opponent.

    Call observe for every positive gain of ONE tracked receiver. Its first
    receiver level freezes the ceiling: native delivery can span level-ups.
    PID/OT here correlate a battle observation; they are not individual IDs.
    Reused opponent tuples remain charged to the same ledger (fail closed).
    """

    def __init__(self, exp_yields, scaling_factors):
        self.exp_yields = tuple(exp_yields)
        self.scaling_factors = tuple(scaling_factors)
        if not 2 <= len(self.exp_yields) <= 2048 or len(self.scaling_factors) != 211:
            raise ValueError("Unsupported XP table dimensions")
        for value in self.exp_yields:
            _integer(value, 0, 65535, "yield")
        for value in self.scaling_factors:
            _integer(value, 0, 0x7fffffff, "scaling factor")
        if (any(a > b for a, b in zip(self.scaling_factors, self.scaling_factors[1:]))
                or self.scaling_factors[11] == 0):
            raise ValueError("Invalid native XP scaling factors")
        self._battles = {}

    def _key(self, enemy):
        if not isinstance(enemy, dict):
            raise ValueError("Missing observed XP opponent")
        return (_integer(enemy.get("personality"), 0, 0xffffffff, "opponent PID"),
                _integer(enemy.get("ot_id"), 0, 0xffffffff, "opponent OT"),
                _integer(enemy.get("species"), 1, len(self.exp_yields) - 1, "opponent species"),
                _integer(enemy.get("level"), 1, 100, "opponent level"))

    def bound(self, enemy, receiver_level):
        _, _, species, level = self._key(enemy)
        receiver_level = _integer(receiver_level, 1, 100, "receiver level")
        if receiver_level == 100:
            return 0  # Cmd_getexp skips a receiver already at the native cap.
        value = self.exp_yields[species] * level // 5
        # Apply ALL optional multipliers, in native order with native floors:
        # traded, Lucky Egg, past evolution level, affection, Exp. Charm.
        # Any actual subset is <= this conservative maximum.
        for numerator, denominator in ((150, 100), (150, 100), (4915, 4096),
                                       (4915, 4096), (150, 100)):
            value = value * numerator // denominator
        return value * self.scaling_factors[2 * level + 10] // self.scaling_factors[level + receiver_level + 10] + 1

    def observe(self, enemy, receiver_level, delta):
        key = self._key(enemy)
        receiver_level = _integer(receiver_level, 1, 100, "receiver level")
        delta = _integer(delta, 1, 1_000_000, "positive XP delta")
        previous = self._battles.get(key)
        maximum = self.bound(enemy, receiver_level) if previous is None else previous["maximum_xp"]
        cumulative = delta + (0 if previous is None else previous["cumulative_xp"])
        if previous is not None and receiver_level < previous["last_receiver_level"]:
            raise ValueError("Receiver level regressed during native XP delivery")
        if cumulative > maximum:
            raise ValueError("Native XP gain exceeds the cumulative opponent ceiling")
        result = {"maximum_xp": maximum, "cumulative_xp": cumulative,
                  "initial_receiver_level": receiver_level if previous is None else previous["initial_receiver_level"],
                  "last_receiver_level": receiver_level,
                  "opponent": {key: enemy[key] for key in ("personality", "ot_id", "species", "level")},
                  "exact_xp_formula_recomputed": False}
        # A refused observation must never spend or reset the previous budget.
        self._battles[key] = result
        return {**result, "opponent": dict(result["opponent"])}


class NativeExperienceBounds(ExperienceBounds):
    """Load exact yield/scaling data using a checksum-bound NativeSave reader.

    GDB reads DWARF geometry only; it neither attaches to nor runs an emulator.
    Future ROMs need an explicit audit/profile before this adapter admits them.
    """

    def __init__(self, native):
        if (native.build.get("rom_sha256") != ROM_SHA256 or native.build.get("elf_sha256") != ELF_SHA256
                or sha256(native.rom).hexdigest() != ROM_SHA256
                or sha256(Path(native.elf_path).read_bytes()).hexdigest() != ELF_SHA256):
            raise ValueError("Native XP configuration is not the audited v16b ROM/ELF")
        expressions = {"species_stride": "sizeof(struct SpeciesInfo)",
                       "yield_offset": "&((struct SpeciesInfo*)0)->expYield",
                       "learnset_pointer_offset": "&((struct SpeciesInfo*)0)->levelUpLearnset",
                       "learnset_stride": "sizeof(struct LevelUpMove)",
                       "move_offset": "&((struct LevelUpMove*)0)->move",
                       "level_offset": "&((struct LevelUpMove*)0)->level"}
        command = [str(native.evidence.NATIVE.TOOLCHAIN / "bin/arm-none-eabi-gdb"), "-batch", "-ex", "file " + str(native.elf_path)]
        for name, expression in expressions.items():
            command.extend(["-ex", f'printf "{name}=%u\\n", (unsigned int)({expression})'])
        result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=30)
        layout = {name: int(value) for name, value in re.findall(r"^(\w+)=(\d+)$", result.stdout, re.M)}
        if layout != {"species_stride": 264, "yield_offset": 10, "learnset_pointer_offset": 148,
                      "learnset_stride": 4, "move_offset": 0, "level_offset": 2}:
            raise ValueError("Native XP species ABI differs from audited ELF")
        species_symbol = native.elf.symbols["gSpeciesInfo"]
        scale_symbol = native.elf.symbols["sExperienceScalingFactors"]
        if species_symbol["size"] != 264 * 1584 or scale_symbol["size"] != 211 * 4:
            raise ValueError("Native XP table size differs from audited ELF")
        # NativeSave.read checks the manifest symbol address against ELF too.
        species_raw = native.read("gSpeciesInfo", species_symbol["size"])
        scale_raw = native.read("sExperienceScalingFactors", scale_symbol["size"])
        yields = tuple(struct.unpack_from("<H", species_raw, index * 264 + 10)[0] for index in range(1584))
        super().__init__(yields, struct.unpack("<211i", scale_raw))
        self._native = native
        self._species_raw = species_raw
        self._learnsets = {}
        self.metadata = {"profile": PROFILE, "rom_sha256": ROM_SHA256, "elf_sha256": ELF_SHA256,
                         "species_yields_sha256": sha256(struct.pack("<1584H", *yields)).hexdigest(),
                         "scaling_table_sha256": sha256(scale_raw).hexdigest(),
                         "species_stride": 264, "yield_offset": 10, "species_count": 1584,
                         "all_optional_bonuses_for_ceiling": True, "exact_xp_formula_recomputed": False,
                         "learnset_pointer_offset": 148, "learnset_stride": 4, "learnsets": {}}

    def learnset(self, species):
        species = _integer(species, 1, len(self.exp_yields) - 1, "learnset species")
        if species in self._learnsets:
            return self._learnsets[species]
        pointer = struct.unpack_from("<I", self._species_raw, species * 264 + 148)[0]
        raw, entries = bytearray(), []
        if not 0x08000000 <= pointer < 0x0A000000 or pointer % 2:
            raise ValueError("Unsupported native learnset pointer")
        for index in range(129):
            entry = self._native.evidence.NATIVE.read_rom(self._native.rom, pointer + index * 4, 4)
            raw.extend(entry)
            move, level = struct.unpack("<HH", entry)
            if move == 65535:
                if level != 0:
                    raise ValueError("Invalid native learnset terminator")
                result = tuple(entries)
                self._learnsets[species] = result
                self.metadata["learnsets"][str(species)] = {"pointer": pointer, "sha256": sha256(raw).hexdigest(),
                                                          "entries": [list(value) for value in result]}
                return result
            _integer(move, 1, 2047, "compiled learned move")
            _integer(level, 0, 100, "compiled learning level")
            entries.append((level, move))
        raise ValueError("Missing bounded native learnset terminator")

    def expected_moves(self, species, before_level, after_level, prior_moves):
        return expected_moves_from_learnset(self.learnset(species), before_level, after_level, prior_moves)
