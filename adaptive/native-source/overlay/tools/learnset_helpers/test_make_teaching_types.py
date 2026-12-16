"""Handwritten arrays own their moves; unknown generated species still fail.

Run: python3 -B tools/learnset_helpers/test_make_teaching_types.py
"""
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def records(values):
    return [value for value in values if isinstance(value, dict)]


@contextmanager
def source_tree(main, family=""):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "src/data/pokemon/species_info").mkdir(parents=True)
        (root / "src/data/pokemon/species_info.h").write_text(main)
        (root / "src/data/pokemon/species_info/custom_families.h").write_text(family)
        (root / "include/config").mkdir(parents=True)
        (root / "include/config/pokemon.h").write_text("#define P_TM_LITERACY GEN_6 ")
        before = Path.cwd()
        os.chdir(root)
        try:
            yield root
        finally:
            os.chdir(before)


class HandwrittenLearnsetTests(unittest.TestCase):
    def setUp(self):
        self.scanner = load("make_teaching_types")

    def test_existing_inline_array_is_not_generated_and_known_species_remains(self):
        main = """static const u16 sLumifinTeachableLearnset[] = {
    MOVE_PROTECT, MOVE_REST, MOVE_UNAVAILABLE,
};
    .teachableLearnset = sLumifinTeachableLearnset,
    .teachableLearnset = sBulbasaurTeachableLearnset,
    .teachableLearnset = sLumifinTeachableLearnset,
"""
        with source_tree(main) as root:
            before = (root / "src/data/pokemon/species_info.h").read_bytes()
            self.assertEqual(records(self.scanner.extract_repo_species_data()),
                [{"name":"Bulbasaur", "teaching_type":"DEFAULT_LEARNING"}])
            self.assertEqual((root / "src/data/pokemon/species_info.h").read_bytes(), before)

    def test_ownership_spans_scanned_files_and_does_not_leak_teaching_type(self):
        main = """static const
u16 sHandwrittenTeachableLearnset[2]
    = { MOVE_PROTECT, MOVE_UNAVAILABLE };
"""
        family = """    .teachingType = ALL_TEACHABLES,
    .teachableLearnset = sHandwrittenTeachableLearnset,
    .teachableLearnset = sBulbasaurTeachableLearnset,
"""
        with source_tree(main, family):
            self.assertEqual(records(self.scanner.extract_repo_species_data()),
                [{"name":"Bulbasaur", "teaching_type":"DEFAULT_LEARNING"}])

    def test_comment_or_declaration_alone_does_not_claim_ownership(self):
        main = """/* A stale example must not suppress generation.
static const u16 sUnknownTeachableLearnset[] = { MOVE_UNAVAILABLE };
*/
// static const u16 sOtherTeachableLearnset[] = { MOVE_UNAVAILABLE };
extern const u16 sMissingTeachableLearnset[];
static const u16 sUninitializedTeachableLearnset[];
    .teachableLearnset = sUnknownTeachableLearnset,
    .teachableLearnset = sOtherTeachableLearnset,
    .teachableLearnset = sMissingTeachableLearnset,
    .teachableLearnset = sUninitializedTeachableLearnset,
"""
        with source_tree(main):
            self.assertEqual([v["name"] for v in records(self.scanner.extract_repo_species_data())],
                             ["Unknown", "Other", "Missing", "Uninitialized"])

    def test_undeclared_unknown_still_fails_generator_no_empty_or_universal_fallback(self):
        generator = load("make_teachables")
        main = """static const u16 sOwnedTeachableLearnset[] = { MOVE_PROTECT, MOVE_UNAVAILABLE };
    .teachableLearnset = sOwnedTeachableLearnset,
    .teachableLearnset = sNeverDefinedTeachableLearnset,
"""
        with source_tree(main):
            data = self.scanner.extract_repo_species_data()
            self.assertEqual([v["name"] for v in records(data)], ["NeverDefined"])
            with self.assertRaisesRegex(KeyError, "NEVER_DEFINED"):
                generator.prepare_output({}, ["MOVE_PROTECT"], [],
                    {"universalMoves":["MOVE_PROTECT"],"signatureTeachables":[]}, data, "")

    def test_preprocessor_boundaries_survive_owned_entry_exclusion(self):
        main = """static const u16 sOwnedTeachableLearnset[] = { MOVE_UNAVAILABLE };
#if P_FAMILY_BULBASAUR
    .teachableLearnset = sBulbasaurTeachableLearnset,
#endif
#if P_FAMILY_CUSTOM
    .teachableLearnset = sOwnedTeachableLearnset,
#endif
"""
        with source_tree(main):
            data = self.scanner.extract_repo_species_data()
            self.assertEqual(records(data), [{"name":"Bulbasaur", "teaching_type":"DEFAULT_LEARNING"}])
            self.assertEqual([v for v in data if isinstance(v,str) and v.startswith("#")],
                ["#if P_FAMILY_BULBASAUR\n", "#endif\n"])


if __name__ == "__main__":
    unittest.main()
