import unittest

from game_agents.quest_program import (
    Choice, LocalizedText, Node, QuestProgram, admit, digest, fixture_context, fixture_registry,
)
from game_agents.quest_program_composition import AcceptedPrefix, admit_successor, attach_future, pack_offers


def text():
    return LocalizedText(en="Choose a project.", pt="Escolha um projeto.")


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.registry = fixture_registry()
        self.context = fixture_context()

    def program(self, nodes, identifier="composition"):
        return QuestProgram(program_id=identifier, origin="synthetic_fixture", build_sha256=self.registry.build_sha256,
                            capability_pack_sha256=self.registry.sha256, nodes=tuple(nodes))

    def test_five_actual_methods_page_forward_and_keep_independent_paths(self):
        offers = []
        for count in range(5):
            nodes = [Node(id=0, op="action", capability=7, arguments=(0,), text=text(), next=1)]
            nodes.extend(Node(id=i, op="checkpoint", text=text(), next=i+1) for i in range(1, count+1))
            nodes.append(Node(id=count+1, op="end", outcome="care", text=text()))
            offers.append((text(), self.program(nodes, f"offer:{count}")))
        bundle = pack_offers(tuple(offers), registry=self.registry, context=self.context, program_id="bundle")
        self.assertEqual(len(bundle.nodes), 22)
        self.assertEqual(len(bundle.nodes[0].choices), 4)
        self.assertEqual(bundle.nodes[0].choices[-1].next, 1)
        self.assertEqual(len(bundle.nodes[1].choices), 2)
        self.assertEqual(admit(bundle, self.registry, self.context).paths_checked, 5)

    def test_successor_keeps_completed_sample_cost_and_admits_only_future(self):
        parent = self.program((
            Node(id=0, op="observe", capability=1, arguments=(0,), text=text(), next=1),
            Node(id=1, op="action", capability=4, arguments=(1,), text=text(), next=2),
            Node(id=2, op="observe", capability=3, arguments=(1,), text=text(), next=3),
            Node(id=3, op="checkpoint", text=text(), next=4),
            Node(id=4, op="action", capability=5, arguments=(0,), text=text(), next=5),
            Node(id=5, op="end", outcome="installation", text=text()),
        ))
        admit(parent, self.registry, self.context)
        prefix = AcceptedPrefix(parent=parent, observed_package_sha256=digest(parent), checkpoint=3,
                                committed_effect_mask=1 << 1)
        current = fixture_context(medium=0, facts=("water_observed", "stable", "prepared_stable"))
        future = self.program((
            Node(id=0, op="choice", text=text(), choices=(Choice(id=0, label=text(), next=1),)),
            Node(id=1, op="action", capability=5, arguments=(0,), text=text(), next=2),
            Node(id=2, op="end", outcome="installation", text=text()),
        ))
        successor = attach_future(prefix, future, registry=self.registry)
        self.assertEqual(successor.nodes[:3], parent.nodes[:3])
        self.assertEqual(successor.revision, 2)
        self.assertEqual(admit_successor(successor, self.registry, current, accepted_prefix=prefix, goal=3).paths_checked, 1)
        with self.assertRaises(ValueError):
            admit(successor, self.registry, current)  # Would charge the already consumed prefix again.
        changed = successor.model_copy(update={"nodes": (parent.nodes[0].model_copy(update={"capability": 2}), *successor.nodes[1:])})
        with self.assertRaisesRegex(ValueError, "successor_prefix_changed"):
            admit_successor(changed, self.registry, current, accepted_prefix=prefix)


if __name__ == "__main__":
    unittest.main()
