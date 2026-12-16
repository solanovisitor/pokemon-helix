"""Bounded multi-offer menus and immutable-prefix successor admission."""
from pydantic import Field, model_validator

from game_agents.quest_program import (
    Admission, Choice, Digest, EXIT, LocalizedText, Node, QuestProgram, Strict,
    admit, canonical, digest, parse, require, structure_signature,
)


def pack_offers(offers, *, registry, context, program_id, revision=1):
    """Pack independently admitted plans into a forward-only paged menu."""
    require(type(offers) is tuple and 1 <= len(offers) <= 8, "offer_bundle_count")
    programs = [parse(QuestProgram, p) for _, p in offers]
    labels = [parse(LocalizedText, label) for label, _ in offers]
    require(len({structure_signature(p) for p in programs}) == len(programs), "duplicate_bundle_method")
    for program in programs:
        admit(program, registry, context)
    # Three offers plus More on nonfinal pages; final page can hold four.
    pages = []
    start = 0
    while len(programs)-start > 4:
        pages.append(tuple(range(start, start+3)))
        start += 3
    pages.append(tuple(range(start, len(programs))))
    offsets, offset = [], len(pages)
    for program in programs:
        offsets.append(offset)
        offset += len(program.nodes)
    require(offset <= 32, "offer_bundle_node_budget")
    nodes = []
    for page, members in enumerate(pages):
        choices = [Choice(id=i, label=labels[index], next=offsets[index]) for i, index in enumerate(members)]
        if page+1 < len(pages):
            choices.append(Choice(id=len(choices), label=LocalizedText(en="More projects", pt="Mais projetos"), next=page+1))
        nodes.append(Node(id=page, op="choice", text=LocalizedText(en="Choose your next project.", pt="Escolha seu próximo projeto."),
                          choices=tuple(choices)))
    for program, offset in zip(programs, offsets):
        for node in program.nodes:
            row = node.model_dump(mode="json")
            row["id"] += offset
            for edge in ("next", "alternate"):
                if row[edge] != EXIT:
                    row[edge] += offset
            for choice in row["choices"]:
                choice["next"] += offset
            nodes.append(parse(Node, row))
    result = QuestProgram(program_id=program_id, revision=revision, origin=programs[0].origin,
        build_sha256=registry.build_sha256, capability_pack_sha256=registry.sha256, nodes=tuple(nodes))
    admit(result, registry, context)
    return result


class AcceptedPrefix(Strict):
    parent: QuestProgram
    observed_package_sha256: Digest
    checkpoint: int = Field(ge=0, le=31)
    committed_effect_mask: int = Field(ge=0, le=0xffffffff)

    @model_validator(mode="after")
    def bound(self):
        require(digest(self.parent) == self.observed_package_sha256, "successor_parent_pin")
        require(self.checkpoint < len(self.parent.nodes) and self.parent.nodes[self.checkpoint].op in {"choice", "checkpoint"},
                "successor_boundary_required")
        require(self.committed_effect_mask >> self.checkpoint == 0, "successor_effect_outside_prefix")
        return self


def future_program(program, checkpoint):
    """A closed reachable suffix; completed prefix costs are never charged twice."""
    program = parse(QuestProgram, program)
    reachable, pending = set(), [checkpoint]
    while pending:
        node_id = pending.pop()
        if node_id == EXIT or node_id in reachable:
            continue
        require(checkpoint <= node_id < len(program.nodes), "successor_back_edge")
        reachable.add(node_id)
        node = program.nodes[node_id]
        pending.extend(c.next for c in node.choices)
        pending.extend((node.next, node.alternate))
    mapping = {old: new for new, old in enumerate(sorted(reachable))}
    rows = []
    for old in sorted(reachable):
        row = program.nodes[old].model_dump(mode="json")
        row["id"] = mapping[old]
        for edge in ("next", "alternate"):
            if row[edge] != EXIT:
                row[edge] = mapping[row[edge]]
        for choice in row["choices"]:
            choice["next"] = mapping[choice["next"]]
        rows.append(row)
    return parse(QuestProgram, {**program.model_dump(mode="json"), "nodes": rows, "entry": 0})


def admit_successor(program, registry, context, *, accepted_prefix, goal=0, mode="synthetic_fixture"):
    """Only immutable accepted nodes may precede freshly admitted future work."""
    program, prefix = parse(QuestProgram, program), parse(AcceptedPrefix, accepted_prefix)
    parent, checkpoint = prefix.parent, prefix.checkpoint
    require(program.program_id == parent.program_id and program.revision == parent.revision+1
            and program.build_sha256 == parent.build_sha256 and digest(program) != digest(parent), "successor_revision_binding")
    require(len(program.nodes) > checkpoint and program.nodes[:checkpoint] == parent.nodes[:checkpoint]
            and program.nodes[checkpoint].op in {"choice", "checkpoint"}, "successor_prefix_changed")
    future, old_future = future_program(program, checkpoint), future_program(parent, checkpoint)
    require(structure_signature(future) != structure_signature(old_future), "successor_requires_mechanical_change")
    capabilities = {n.capability for n in future.nodes if n.op == "action"}
    require(goal in {0, 1, 2, 3}, "successor_goal")
    require(goal != 1 or 5 in capabilities and 6 not in capabilities, "stable_goal_not_met")
    require(goal != 2 or 6 in capabilities and 5 not in capabilities, "sensor_goal_not_met")
    require(goal != 3 or not any(n.op == "action" and n.capability == 4 for n in future.nodes), "sample_goal_not_met")
    # Any already committed installation must remain only in the frozen prefix.
    completed = {(n.capability, n.arguments) for n in parent.nodes
                 if prefix.committed_effect_mask & (1 << n.id) and n.capability in {5, 6}}
    require(not any((n.capability, n.arguments) in completed for n in future.nodes if n.op == "action"), "retained_effect_repeated")
    admitted = admit(future, registry, context, mode=mode)
    return parse(Admission, {**admitted.model_dump(mode="json"), "program_sha256": digest(program)})


def attach_future(prefix, future, *, registry):
    """Attach to a linear prefix; ambiguous cross-branch prefix edges refuse."""
    prefix, future = parse(AcceptedPrefix, prefix), parse(QuestProgram, future)
    checkpoint = prefix.checkpoint
    for node in prefix.parent.nodes[:checkpoint]:
        edges = [node.next, node.alternate, *(c.next for c in node.choices)]
        require(all(edge == EXIT or edge <= checkpoint for edge in edges), "prefix_has_future_branch_targets")
    nodes = list(prefix.parent.nodes[:checkpoint])
    for node in future.nodes:
        row = node.model_dump(mode="json")
        row["id"] += checkpoint
        for edge in ("next", "alternate"):
            if row[edge] != EXIT:
                row[edge] += checkpoint
        for choice in row["choices"]:
            choice["next"] += checkpoint
        nodes.append(parse(Node, row))
    return QuestProgram(program_id=prefix.parent.program_id, revision=prefix.parent.revision+1,
        origin=future.origin, build_sha256=registry.build_sha256, capability_pack_sha256=registry.sha256, nodes=tuple(nodes))
