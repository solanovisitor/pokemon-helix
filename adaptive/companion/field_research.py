"""HFR1 research cargo: exact native observations and finite earned supplies.

The original expedition sample and installed result remain immutable. This
separate cycle never grants an item or spends PP on the host.
"""
from game_agents.quest_program import (
    CAPABILITIES, CapabilityDefinition, CapabilityRegistry, CapabilityVariant,
    LocalizedText, Node, QuestProgram, require,
)

MAGIC = 0x31524648
CAPABILITY_MASK = 0x1BFE
ORAN_BERRY = 520
DESCRIPTOR = (MAGIC, 1, 2, 11, 12, 2, 1, ORAN_BERRY, 64, 52, 0, 255)
COLLECT_FLAGS = 1 | 2 | 4 | 8 | 32
PROCESS_FLAGS = 1 | 2 | 4 | 16 | 64


def validate_capture(header, party):
    cargo, collected, processed, flags, move, pp = header[26:32]
    require(cargo in (0, 1) and 0 <= processed <= collected <= 65535
            and collected == processed + cargo and 0 <= flags <= 255,
            "invalid_field_research_capture")
    if not flags & 1:
        require(not any(header[26:32]), "unknown_field_research_has_values")
        return
    require(header[15] != 0xffffffff and bool(flags & 4) == bool(header[15] & 16)
            and (not collected or flags & 4)
            and (not flags & 32 or flags & 4), "field_research_expedition_mismatch")
    if flags & 2:
        founder = next((p for p in party if p.slot + 1 == header[22]), None)
        require(header[14] == 1 and founder is not None and founder.hp > 0
                and not founder.is_egg and not founder.bad_egg
                and (move, pp) == founder.moves[0][:2], "field_research_companion_mismatch")
    else:
        require(move == pp == 0 and not flags & 8, "unavailable_field_research_companion")
    require(bool(flags & 8) == bool(move and pp >= 2), "field_research_pp_mismatch")


def offers(snapshot, *, build_sha256, goal=0):
    """Return a research method only at an actual eligible native apparatus."""
    from companion.quest_program_service import Eligibility
    flags = snapshot.field_research_flags
    if flags is None or flags & 128 or goal not in (0, 3):
        return None
    collecting = snapshot.field_culture == 0 and flags & COLLECT_FLAGS == COLLECT_FLAGS
    processing = snapshot.field_culture == 1 and flags & PROCESS_FLAGS == PROCESS_FLAGS
    if not collecting and not processing:
        return None
    require(snapshot.condition in (1, 2), "field_research_result_required")
    if collecting and snapshot.field_collections == 65535:
        return None
    text = lambda en, pt: LocalizedText(en=en, pt=pt)
    site, installed = snapshot.condition, snapshot.condition + 4
    capability = 11 if collecting else 12
    requirements = ("companion_ready", "device.installed",
                    "field_research.collect_ready" if collecting else "field_research.process_ready")
    registry = CapabilityRegistry(build_sha256=build_sha256, release_id="field-research-hfr1",
        capabilities=(
            CapabilityDefinition(id=site, name=CAPABILITIES[site], op="observe", kind="field",
                proof="synthetic_fixture", variants=(CapabilityVariant(arguments=(0,), requires=("field_observations",)),)),
            CapabilityDefinition(id=installed, name=CAPABILITIES[installed], op="observe", kind="installation",
                proof="synthetic_fixture", variants=(CapabilityVariant(arguments=(0,), requires=("device.installed",
                    "controlled_stable" if site == 1 else "controlled_sensitive")),)),
            CapabilityDefinition(id=capability, name=CAPABILITIES[capability], op="action", kind="resource",
                proof="synthetic_fixture", variants=(CapabilityVariant(arguments=(0,), requires=requirements,
                    costs={"founder_first_move_pp": 2} if collecting else {"field_culture": 1}, outcome="resource"),)),
        ))
    label = text("Gather a culture", "Coletar cultura") if collecting else text("Prepare trail food", "Preparar alimento")
    rows = [
        dict(op="observe", capability=site, arguments=(0,), text=text("Read the sheltered water.", "Observe a água protegida.") if site == 1
             else text("Read the exposed signal.", "Observe o sinal exposto.")),
        dict(op="observe", capability=installed, arguments=(0,), text=text("Follow the marker's result.", "Siga o resultado do marcador.") if site == 1
             else text("Follow the sensor's result.", "Siga o resultado do sensor.")),
        dict(op="action", capability=capability, arguments=(0,), text=label),
        dict(op="checkpoint", text=text("Carry it to the lab bench.", "Leve à bancada do laboratório.") if collecting
             else text("Use the berry from your Bag.", "Use a fruta pela Bolsa.")),
        dict(op="end", outcome="resource", text=text("Your culture is ready to use.", "Sua cultura está pronta.") if collecting
             else text("Food for your next adventure.", "Alimento para sua aventura.")),
    ]
    nodes = tuple(Node(id=i, **row, **({"next": i + 1} if row["op"] != "end" else {})) for i, row in enumerate(rows))
    program = QuestProgram(program_id="research:collect" if collecting else "research:process", origin="synthetic_fixture",
        build_sha256=build_sha256, capability_pack_sha256=registry.sha256, nodes=nodes)
    eligibility = Eligibility(flags_all=16, condition=snapshot.condition, map_id=(snapshot.map_group, snapshot.map_number),
        field_research_required=COLLECT_FLAGS if collecting else PROCESS_FLAGS, field_culture=0 if collecting else 1)
    return ((label, program),), registry, eligibility
