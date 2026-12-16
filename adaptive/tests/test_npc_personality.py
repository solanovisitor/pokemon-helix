"""No provider or native effect: retained intrinsic character definitions."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from game_agents import npc_personality as personality
from game_agents.public_lore import validate_public_value


class PersonalityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "catalog.json"

    def create(self, seed=19, world_id="synthetic-world"):
        return personality.PersonalityCatalog.create(self.path, world_id=world_id, seed=seed)

    def test_six_distinct_public_characters_share_one_schema(self):
        catalog = self.create()
        self.assertEqual({p.npc_id for p in catalog.profiles}, set(personality.NPC_IDS))
        self.assertEqual(len({p.profile_sha256 for p in catalog.profiles}), 6)
        traits = [p.model_dump(include={"traits", "humor", "speech_style", "safe_quirk"}) for p in catalog.profiles]
        self.assertEqual(len({personality._hash(p) for p in traits}), 6)
        for profile in catalog.profiles:
            self.assertEqual(type(profile), personality.PersonalityDefinition)
            self.assertEqual(set(profile.traits.model_dump()), {"warmth", "curiosity", "patience", "caution", "sociability"})
            self.assertTrue(all(1 <= value <= 5 for value in profile.traits.model_dump().values()))
            validate_public_value(personality.personality_context(profile))

    def test_same_world_character_is_shared_across_players_and_roles(self):
        catalog = self.create()
        first = catalog.select("mira")
        # Role/player/save inputs do not exist in this definition API.
        for ignored_role in ("researcher", "guide", "observer"):
            for ignored_player in ("alice", "bob"):
                self.assertIs(catalog.select("mira"), first)
        for forbidden in ("role", "player_id", "save_id", "request_id", "world_role", "author_context"):
            changed = {**first.model_dump(), forbidden: "untrusted_author_payload"}
            with self.subTest(field=forbidden), self.assertRaises(ValueError):
                personality.PersonalityDefinition.model_validate(changed)
        self.assertEqual(first.profile_sha256, catalog.select("mira").profile_sha256)

    def test_reopen_and_separate_process_preserve_exact_pins_and_bytes(self):
        catalog = self.create()
        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        for _ in range(2):
            self.assertEqual(personality.PersonalityCatalog.load(self.path), catalog)
            self.assertEqual(self.create(), catalog)
        code = ("from game_agents.npc_personality import PersonalityCatalog; import json,sys; "
                "c=PersonalityCatalog.load(sys.argv[1]); "
                "print(json.dumps([c.catalog_sha256,[p.profile_sha256 for p in c.profiles]]))")
        raw = subprocess.check_output([sys.executable, "-c", code, str(self.path)], text=True)
        self.assertEqual(json.loads(raw), [catalog.catalog_sha256, [p.profile_sha256 for p in catalog.profiles]])
        self.assertEqual((self.path.read_bytes(), self.path.stat().st_mtime_ns), before)

    def test_new_seed_or_world_requires_new_path_and_retains_old_profile(self):
        first = self.create()
        before = self.path.read_bytes()
        for world, seed in (("synthetic-world", 20), ("other-world", 19)):
            with self.subTest(world=world), self.assertRaises(personality.PersonalityError):
                personality.PersonalityCatalog.create(self.path, world_id=world, seed=seed)
        new = personality.PersonalityCatalog.create(self.path.with_name("new.json"), world_id="synthetic-world", seed=20)
        other = personality.PersonalityCatalog.create(self.path.with_name("other.json"), world_id="other-world", seed=19)
        self.assertNotEqual(first.select("ivo").profile_sha256, new.select("ivo").profile_sha256)
        self.assertNotEqual(first.select("ivo").profile_sha256, other.select("ivo").profile_sha256)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(personality.PersonalityCatalog.load(self.path).select("ivo"), first.select("ivo"))

    def test_models_and_safe_quirk_catalog_are_immutable(self):
        profile = self.create().select("ada")
        with self.assertRaises(ValueError): profile.humor = "lighthearted"
        with self.assertRaises(ValueError): profile.traits.warmth = 1
        with self.assertRaises(TypeError): personality.QUIRKS["new"] = ("new", "novo")
        value = personality.personality_context(profile)
        value["intrinsic_traits"]["warmth"] = 99
        self.assertNotEqual(profile.traits.warmth, 99)

    def test_corruption_and_missing_file_never_regenerate(self):
        catalog = self.create()
        original = self.path.read_bytes()
        for corrupt in (b"{}", b"not-json", original[:-10], original + b" ", b"x" * 32769):
            self.path.write_bytes(corrupt)
            with patch.object(personality, "publish", side_effect=AssertionError("new publication forbidden")) as publish:
                with self.assertRaises(personality.PersonalityError): personality.PersonalityCatalog.load(self.path)
                with self.assertRaises(personality.PersonalityError): self.create()
                publish.assert_not_called()
            self.assertEqual(self.path.read_bytes(), corrupt)
        self.path.unlink()
        with self.assertRaises(personality.PersonalityError): personality.PersonalityCatalog.load(self.path)
        self.assertFalse(self.path.exists())

    def test_unknown_versions_and_changed_intrinsics_fail_even_after_rehash(self):
        self.create()
        original = json.loads(self.path.read_bytes())
        for target in ("catalog_version", "profile_version", "trait", "name", "extra"):
            value = deepcopy(original)
            first = value["catalog"]["profiles"][0]
            if target == "catalog_version": value["catalog"]["schema_version"] = "future"
            elif target == "profile_version": first["schema_version"] = "future"
            elif target == "trait": first["traits"]["warmth"] = first["traits"]["warmth"] % 5 + 1
            elif target == "name": first["public_name"] = "New Name"
            else: first["role"] = "researcher"
            value["catalog_sha256"] = personality._hash(value["catalog"])
            value["profile_sha256"] = {p["npc_id"]: personality._hash(p) for p in value["catalog"]["profiles"]}
            raw = personality._canonical(value) + b"\n"
            self.path.write_bytes(raw)
            with self.subTest(target=target), self.assertRaises(personality.PersonalityError):
                personality.PersonalityCatalog.load(self.path)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_caller_pin_rejects_other_valid_catalog(self):
        first = self.create()
        second = personality.PersonalityCatalog.create(self.path.with_name("other.json"), world_id="other", seed=20)
        with self.assertRaises(personality.PersonalityError):
            personality.PersonalityCatalog.load(self.path, expected_sha256=second.catalog_sha256)
        self.assertEqual(personality.PersonalityCatalog.load(self.path, expected_sha256=first.catalog_sha256), first)

    def test_collision_uses_bounded_alternate_draw_without_role_stereotypes(self):
        real_draw = personality._draw
        def collision(world, npc, seed, draw):
            return real_draw(world, "ada", seed, 0) if npc == "geneticist" and draw == 0 else real_draw(world, npc, seed, draw)
        with patch.object(personality, "_draw", side_effect=collision):
            catalog = self.create()
            self.assertEqual(catalog.select("ada").draw_index, 0)
            self.assertEqual(catalog.select("geneticist").draw_index, 1)
        self.assertEqual(real_draw("synthetic-world", "geneticist", 19, 1),
                         catalog.select("geneticist").model_dump(include={"traits", "humor", "speech_style", "safe_quirk"}))

    def test_exhausted_collision_budget_creates_no_catalog(self):
        same = personality._draw("synthetic-world", "ada", 19, 0)
        with patch.object(personality, "_draw", return_value=same) as draw:
            with self.assertRaises(personality.PersonalityError): self.create()
        self.assertLessEqual(draw.call_count, personality.MAX_DRAWS + 2)
        self.assertFalse(self.path.exists())

    def test_projection_exposes_no_generation_or_personal_inputs(self):
        profile = self.create().select("ivo")
        public = personality.personality_context(profile)
        self.assertEqual(public["profile_sha256"], profile.profile_sha256)
        self.assertEqual(public["authority"], "expression_only")
        self.assertEqual(set(public), {"schema_version", "npc_id", "name", "profile_sha256", "intrinsic_traits",
                                      "humor", "speech_style", "safe_quirk", "authority", "boundary"})
        for secret in ("world_id", "definition_seed", "draw_index", "player_id", "save_id", "author_context", "known_facts", "role"):
            self.assertNotIn(secret, public)
        with patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden")):
            self.assertEqual(personality.personality_context(profile), public)

    def test_constructed_unvalidated_profile_is_rejected_before_projection(self):
        profile = self.create().select("mira")
        forged = profile.model_copy(update={"public_name": "untrusted_author_payload"})
        with self.assertRaisesRegex(personality.PersonalityError, "^Personality definition unavailable.$"):
            personality.personality_context(forged)

    def test_invalid_seed_or_identity_cannot_create_file(self):
        for seed in (-1, 2**64, True, "19"):
            with self.subTest(seed=seed), self.assertRaises(personality.PersonalityError): self.create(seed)
            self.assertFalse(self.path.exists())
        with self.assertRaises(personality.PersonalityError): self.create(world_id="invalid world")
        self.assertFalse(self.path.exists())
        catalog = self.create()
        with self.assertRaisesRegex(personality.PersonalityError, "^Unknown personality identifier.$"):
            catalog.select("untrusted_author_payload")

    def test_symlink_does_not_replace_or_read_a_catalog(self):
        target = self.path.with_name("target.json")
        target.write_bytes(b"unchanged")
        self.path.symlink_to(target)
        with self.assertRaises(personality.PersonalityError): self.create()
        self.assertEqual(target.read_bytes(), b"unchanged")


if __name__ == "__main__":
    unittest.main()
