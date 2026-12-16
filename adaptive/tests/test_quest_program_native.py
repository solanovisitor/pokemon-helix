"""Execute the production bounded quest interpreter under UBSan."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class NativeQuestProgramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("C compiler unavailable")
        cls.directory = tempfile.TemporaryDirectory(dir=ROOT,prefix="helix-quest-program-")
        cls.binary = Path(cls.directory.name) / "quest-program"
        subprocess.run(
            [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
             "-fno-sanitize-recover=all", "-I", str(ROOT / "gameplay/native"),
             str(ROOT / "gameplay/native/helix_quest_program.c"),
             str(ROOT / "tests/quest_program_harness.c"), "-o", str(cls.binary)],
            check=True, capture_output=True, text=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, number):
        subprocess.run([str(self.binary), str(number)], check=True, capture_output=True, text=True)

    def test_corrupt_wire_unknown_schema_and_counts(self): self.run_case(0)
    def test_padding_reserved_fields_and_capabilities(self): self.run_case(1)
    def test_control_bytes_overflow_and_two_line_text(self): self.run_case(2)
    def test_cycles_unreachable_nodes_and_invalid_exits(self): self.run_case(3)
    def test_poll_cancel_and_invalid_input_never_execute(self): self.run_case(4)
    def test_unavailable_observation_and_handler_pause_or_branch(self): self.run_case(5)
    def test_real_choice_branch_and_malformed_choices(self): self.run_case(6)
    def test_full_32_node_program_terminates(self): self.run_case(7)
    def test_corrupt_cursor_and_changed_program_cannot_execute(self): self.run_case(8)


if __name__ == "__main__":
    unittest.main()
