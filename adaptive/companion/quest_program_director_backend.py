"""Controller-ready offline SDK offer bundles and explicitly reviewed successors."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import json
import sqlite3
import threading

from companion.quest_program_service import Eligibility, QualificationCandidate, fixture_qualification_backend
from companion.quest_program_sdk_backend import OfflineQualificationModel
from companion.quest_program_runtime import ControllerOfferRuntime, method_signatures
from companion.archive_chain import project_instance_id
from game_agents.npc_personality import PersonalityCatalog
from game_agents.quest_program import (
    CAPABILITIES, CapabilityDefinition, CapabilityRegistry, CapabilityVariant, LocalizedText, Node,
    QuestProgram, _compile, admit, canonical, digest, parse, require,
)
from game_agents.quest_program_composition import AcceptedPrefix, attach_future, pack_offers, future_program
from game_agents.quest_program_producer import DeepAgentQuestProducer, PlannerIntent, ProjectionRules, trainer_admission_context
from game_agents.trainer_context import TrainerGameContext
from game_agents.jev_offer_grounding import ground_replay_offers, excluded_replay_actions


class ProgramArchive:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS programs(pin TEXT PRIMARY KEY,body TEXT NOT NULL,registry TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS bindings(instance TEXT NOT NULL,pin TEXT NOT NULL,PRIMARY KEY(instance,pin));
                CREATE TABLE IF NOT EXISTS observed_bindings(instance TEXT PRIMARY KEY,pin TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS installations(branch TEXT NOT NULL,store_id TEXT NOT NULL,instance TEXT NOT NULL,
                  pin TEXT NOT NULL,node INTEGER NOT NULL,receipt TEXT PRIMARY KEY);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        self.path.chmod(0o600)
        try:
            with db:
                yield db
        finally:
            db.close()

    def remember(self, program, registry):
        pin, body, catalog = digest(program), canonical(program), canonical(registry)
        with self.connect() as db:
            old = db.execute("SELECT body,registry FROM programs WHERE pin=?", (pin,)).fetchone()
            require(old is None or old == (body, catalog), "director_program_conflict")
            db.execute("INSERT OR IGNORE INTO programs VALUES(?,?,?)", (pin, body, catalog))

    def lookup(self, pin):
        with self.connect() as db:
            row = db.execute("SELECT body,registry FROM programs WHERE pin=?", (pin,)).fetchone()
        require(row is not None, "director_parent_missing")
        program, registry = parse(QuestProgram, row[0]), parse(CapabilityRegistry, row[1])
        require(digest(program) == pin and program.capability_pack_sha256 == registry.sha256, "director_parent_corrupt")
        return program, registry

    def bind(self, instance, pin):
        self.lookup(pin)
        instance = instance if instance.startswith("instance:") else "instance:" + instance
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO bindings VALUES(?,?)", (instance, pin))

    def observe(self, snapshot):
        self.observe_storage(snapshot.storage)

    def observe_storage(self, storage):
        for slot in storage.slots:
            if slot.status:
                with self.connect() as db:
                    known = db.execute("SELECT 1 FROM programs WHERE pin=?", (slot.package_sha256,)).fetchone()
                    if known:
                        db.execute("INSERT INTO observed_bindings VALUES(?,?) ON CONFLICT(instance) DO UPDATE SET pin=excluded.pin",
                                   (project_instance_id(slot), slot.package_sha256))

    def record_history(self, storage, ring, branch):
        self.observe_storage(storage)
        for event in ring.events:
            if event.kind != 3 or event.result != 1 or event.source != 1 or event.node >= 32 or event.effect_index != event.node:
                continue
            selected = next((s for s in storage.slots if s.status and s.instance_id == event.instance_id and s.serial == event.serial), None)
            if selected is None or not selected.committed_effects & (1 << event.node):
                continue
            with self.connect() as db:
                row = db.execute("SELECT pin FROM observed_bindings WHERE instance=?", (project_instance_id(event),)).fetchone()
            if row is None:
                continue
            program, _ = self.lookup(row[0])
            if event.node >= len(program.nodes):
                continue
            node = program.nodes[event.node]
            if node.op == "action" and node.capability in {5, 6}:
                with self.connect() as db:
                    db.execute("INSERT OR IGNORE INTO installations VALUES(?,?,?,?,?,?)", (branch, storage.store_id,
                        project_instance_id(event), row[0], event.node, event.observation_sha256))

    def installation(self, context):
        """A native handler event plus pinned program identifies the real effect."""
        for event in reversed(context.recent_events):
            if (event.source != "native_handler" or event.kind != "action" or event.phase != "completed"
                    or event.node_index is None or event.quest_instance_id is None):
                continue
            with self.connect() as db:
                rows = db.execute("SELECT pin FROM observed_bindings WHERE instance=?", (event.quest_instance_id,)).fetchall()
            for row in rows:
                program, _ = self.lookup(row[0])
                if event.node_index < len(program.nodes):
                    node = program.nodes[event.node_index]
                    if node.op == "action" and node.capability in {5, 6}:
                        return node.capability, row[0]
        with self.connect() as db:
            rows = db.execute("SELECT pin,node,instance FROM installations WHERE branch=? AND store_id=? ORDER BY rowid DESC",
                (context.provenance.branch_id, context.provenance.save_history_id.removeprefix("native-"))).fetchall()
        visible = set() if context.progress is None else set(context.progress.active_quests + context.progress.completed_quests)
        for pin, node, instance in rows:
            if instance not in visible:
                continue
            program, _ = self.lookup(pin)
            return program.nodes[node].capability, pin
        return None


def copy(en, pt):
    return LocalizedText(en=en, pt=pt)


def director_qualification_backend(*, build_sha256, state_dir, world_id, seed=20260922, capability_mask=0x01FE,
                                   chat_model=None, model_id=None, external_gate=None, max_external_attempts=0):
    require(type(capability_mask) is int and capability_mask in {0x01FE, 0x03FE, 0x1BFE}, "candidate_capability_mask")
    state_dir = Path(state_dir)
    catalog = PersonalityCatalog.create(state_dir / "personalities.json", world_id=world_id, seed=seed)
    external = chat_model is not None
    require(external or model_id is None and external_gate is None and max_external_attempts == 0,
            "external_director_configuration")
    model = chat_model if external else OfflineQualificationModel(model_name=f"fixture/native-director-sdk-v1:{capability_mask}")
    producer = DeepAgentQuestProducer(state_dir / "planner.sqlite3", chat_model=model,
        model_id=model_id if external else model.model_name, personality_catalog=catalog,
        mode="external" if external else "fixture", external_gate=external_gate,
        max_external_attempts=max_external_attempts)
    archive = ProgramArchive(state_dir / "programs.sqlite3")
    runtime = ControllerOfferRuntime(state_dir / "runtime.sqlite3", build_sha256=build_sha256)
    fixture = fixture_qualification_backend(build_sha256=build_sha256)
    rules = ProjectionRules(sample_resources={"prepared_sample": "expedition.prepared_sample", "field_culture": "field_research.culture"},
        companion_pp_resources={"founder_first_move_pp": 0}, map_facts={"at_lab": (2, 5)})
    lock, paired = threading.Lock(), {}

    def context_for(context, registry):
        context = TrainerGameContext.model_validate(context)
        values = {name: getattr(context, name) for name in type(context).model_fields}
        values["provenance"] = context.provenance.model_copy(update={"capability_manifest_sha256": registry.sha256})
        return TrainerGameContext.model_validate(values)

    def author(snapshot, *, slot, language, trainer_context, prefix=None, goal=0, project_request=None):
        """Real model authors the graph from capabilities, never fixture recipes."""
        from companion.native_capability_catalog import available_capabilities, eligibility_for_program
        require(snapshot.language == language and snapshot.sequence == trainer_context.provenance.revision,
                'sdk_snapshot_context_mismatch')
        archive.observe(snapshot)
        if prefix is not None:
            runtime.correct(trainer_context, goal=goal,
                control_id=digest([snapshot.snapshot_sha256,prefix.observed_package_sha256,goal]))
        request = 'director:' + digest({'scope':trainer_context.provenance.history_scope,
            'session':trainer_context.provenance.session_id,'epoch':trainer_context.provenance.native_epoch,
            'snapshot':snapshot.snapshot_sha256,'slot':slot,'language':language,
            'parent':None if prefix is None else prefix.observed_package_sha256,'goal':goal,
            **({'npc_project':project_request.job_id} if project_request is not None else {})})
        _, recent, methods = runtime.planning_inputs(trainer_context, request=request)
        declared = runtime.planning_preferences(trainer_context, request=request)['explicit']
        registry, author_rules, eligibility = available_capabilities(snapshot, trainer_context,
            build_sha256=build_sha256, capability_mask=capability_mask)
        context = context_for(trainer_context,registry)
        capabilities = {c.id for c in registry.capabilities if c.op == 'action'}
        npc_id = 'nursery' if capabilities and capabilities <= {7,8} else 'geneticist'
        needs = []
        if snapshot.field_culture: needs.append('carried field culture')
        founder = next((p for p in snapshot.party if p.slot == snapshot.founder_slot),None)
        if founder is not None and founder.hp < founder.max_hp: needs.append('the companion needs HP care')
        if founder is not None and any(pp < maximum for _,pp,maximum in founder.moves):
            needs.append('the companion has spent move PP')
        goal_text = 'Author a distinct adventure from the player intent, observed history, companions and currently supported capabilities.'
        if needs: goal_text = 'Author a distinct useful adventure considering ' + ', '.join(needs) + '.'
        if prefix is not None:
            goal_text = ('Rework the remaining adventure with a mechanically different approach.',
                'Rework the remaining adventure toward a stable guide.',
                'Rework the remaining adventure toward a change sensor.',
                'Rework the remaining adventure without spending the prepared sample.')[goal]
        limits = {} if declared['sample_limit'] is None else {'prepared_sample':declared['sample_limit']}
        if prefix is not None and goal == 3: limits['prepared_sample'] = 0
        styles = tuple(k for k,v in sorted(declared['style_weights'].items(),key=lambda row:(-row[1],row[0])) if v > 0)
        intent = PlannerIntent(goal=goal_text, task='negotiate' if prefix is not None else 'opportunity',
            resource_limits=limits, preferred_styles=styles,
            forbidden_actions=((9,(0,)),) if declared['avoid_combat'] else (),
            avoid_structure_sha256s=recent, recent_methods=methods,
            retained_program_sha256=None if prefix is None else prefix.observed_package_sha256,
            retained_node_hashes=() if prefix is None else tuple(digest(n) for n in prefix.parent.nodes[:prefix.checkpoint]))
        if project_request is not None:
            from companion.npc_project_jobs import ProjectRequest
            require(isinstance(project_request,ProjectRequest) and project_request.language == language,
                    'project_request_language')
            npc_id = project_request.npc_id
            intent = project_request.planner_intent(intent)
        if declared['method']:
            preferred = ('',' Player prefers a stable guide when feasible.',
                         ' Player prefers a change sensor when feasible.',
                         ' Player prefers preserving the prepared sample.')[declared['method']]
            intent = intent.model_copy(update={'goal':intent.goal + preferred})
        seen = runtime.authored_method_history(context,request=request)
        # Sequence numbers, time and changed prose do not make a repeated task
        # useful. Resource needs, research receipts and completed native effects
        # can justify honest renewal without claiming a novel method.
        observation=digest({'party':[(p.personality,p.species_id,p.hp,p.max_hp,p.status,p.moves) for p in snapshot.party],
            'inventory':sorted((pocket,item,count) for pocket,_,item,count in snapshot.inventory if item),
            'research':(snapshot.expedition_flags,snapshot.condition,snapshot.sample_available,snapshot.field_culture,
                        snapshot.field_collections,snapshot.field_processed),
            'effects':tuple(e.observation_sha256 for e in context.recent_events if e.source=='native_handler'
                and e.kind=='action' and e.phase=='completed')[-16:]})
        previous = runtime.authored_context_history(context,request=request,observation=observation)
        runtime.begin(context,request=request)
        try:
            proposal = producer.produce(request,context,registry,author_rules,npc_id=npc_id,intent=intent,
                accepted_prefix=prefix,successor_goal=goal)
            program = proposal.program
            require(prefix is not None or program.revision == 1,'initial_program_revision')
            eligibility = eligibility_for_program(snapshot,
                program if prefix is None else future_program(program,prefix.checkpoint),
                trainer_context,capability_mask=capability_mask)
            signatures = method_signatures(program if prefix is None else future_program(program,prefix.checkpoint),registry)
            require(len(signatures) == len(set(signatures)), 'duplicate_renewal_method')
            novel=any(s not in seen for s in signatures)
            if prefix is None:
                renewed=any(s in previous and previous[s]!=observation for s in signatures)
                require(novel or renewed,'authored_requires_new_method_or_changed_need')
            else:
                require(sorted(signatures) != sorted(method_signatures(future_program(prefix.parent,prefix.checkpoint),registry)),
                        'successor_requires_different_method')
            archive.remember(program,registry)
            runtime.record_authored_context(context,request=request,observation=observation,signatures=signatures,novel=novel)
            runtime.finish(context,request=request,program=program,registry=registry)
        except BaseException:
            runtime.finish(context,request=request)
            raise
        return QualificationCandidate(_compile(program,language),build_sha256,program.revision,eligibility)

    def plans(snapshot, context, goal=0):
        if capability_mask == 0x1BFE:
            from companion.field_research import offers as research_offers
            research = research_offers(snapshot, build_sha256=build_sha256, goal=goal)
            if research is not None:
                offers, registry, eligibility = research
                context = context_for(context, registry)
                return offers, registry, context, trainer_admission_context(context, registry, rules), eligibility, None
        training = (bool(capability_mask & (1 << 9)) and goal in {0, 3} and context.progress is not None
                    and "training_available" in context.progress.equipment
                    and (snapshot.map_group, snapshot.map_number) == (2, 5)
                    and len(snapshot.party) == 1 and snapshot.founder_slot == 0 and snapshot.founder_status == 1)
        training_definition = CapabilityDefinition(id=9, name=CAPABILITIES[9], op="action", kind="training",
            proof="synthetic_fixture", variants=(CapabilityVariant(arguments=(0,),
                requires=("companion_ready", "at_lab", "training_available"), outcome="training"),))
        try:
            base, registry, _, eligibility = fixture.plan(snapshot)
        except ValueError:
            require(training, "no_feasible_candidate")
            base = None
            registry = CapabilityRegistry(build_sha256=build_sha256, release_id="qualification-training-v1",
                                          capabilities=(training_definition,))
            eligibility = Eligibility(map_id=(2, 5), needs_training=True)
        definitions = list(registry.capabilities)
        if training and 9 not in {c.id for c in definitions}:
            definitions.append(training_definition)
            eligibility = replace(eligibility, needs_training=True)
        def observe_definition(capability, requires):
            if capability not in {c.id for c in definitions}:
                definitions.append(CapabilityDefinition(id=capability, name=CAPABILITIES[capability], op="observe",
                    kind="field" if capability in {1, 2} else "installation", proof="synthetic_fixture",
                    variants=(CapabilityVariant(arguments=(0,), requires=requires),)))
        def sequence(rows, identifier):
            nodes = tuple(Node(id=i, **row, **({"next": i+1} if row["op"] not in {"choice", "end"} else {}))
                          for i, row in enumerate(rows))
            return QuestProgram(program_id=identifier, origin="synthetic_fixture", build_sha256=build_sha256,
                                capability_pack_sha256=registry.sha256, nodes=nodes)
        def step(capability, text, argument=0, op="action"):
            return {"op": op, "capability": capability, "arguments": (argument,), "text": text}
        checkpoint = {"op": "checkpoint", "text": copy("Keep this verified progress.", "Mantenha o progresso do teste.")}
        def ending(outcome):
            return {"op": "end", "outcome": outcome, "text": copy("Your project is complete.", "Seu projeto foi concluído.")}
        followup = archive.installation(context)
        if followup is not None and (snapshot.expedition_flags is None or not snapshot.expedition_flags & 16
                                     or snapshot.condition != followup[0]-4):
            followup = None
        if base is None:
            offers = ()
        elif base.nodes[-1].outcome == "care":
            require(goal in {0, 3}, "goal_unavailable_here")
            action = next(n for n in base.nodes if n.op == "action")
            rows = []
            if followup is not None and snapshot.expedition_flags is not None and snapshot.expedition_flags & 16:
                installed, _ = followup
                require(snapshot.condition == installed-4, "followup_outcome_mismatch")
                observe_definition(installed, ("device.installed", "controlled_stable" if installed == 5 else "controlled_sensitive"))
                rows.append(step(installed, copy("Review the installed result.", "Confira o resultado instalado."), op="observe"))
            registry = parse(CapabilityRegistry, {**registry.model_dump(mode="json"), "capabilities": [c.model_dump(mode="json") for c in definitions]})
            rows.extend([step(action.capability, action.text), checkpoint, ending("care")])
            offers = ((copy("Care after fieldwork", "Cuidado após campo") if rows[0]["op"] == "observe" else
                       copy("Restore HP", "Recuperar HP") if action.capability == 7 else copy("Restore PP", "Recuperar PP"),
                       sequence(rows, "director:care")),)
        else:
            observe_definition(1, ("field_observations",))
            observe_definition(2, ("field_observations",))
            registry = parse(CapabilityRegistry, {**registry.model_dump(mode="json"), "capabilities": [c.model_dump(mode="json") for c in definitions]})
            controlled = bool(snapshot.expedition_flags & 8)
            require(goal != 3 or controlled or training, "sample_constraint_unavailable")
            methods = (snapshot.condition,) if controlled else (1, 2)
            if goal == 3 and not controlled:
                methods = ()
            if goal in {1, 2}:
                methods = tuple(m for m in methods if m == goal)
            require(bool(methods) or training, "goal_conflicts_with_completed_test")
            offers = []
            for method in methods:
                label = copy("Stable guide", "Guia estável") if method == 1 else copy("Change sensor", "Sensor de mudança")
                rows = [step(method, copy("Review the water evidence.", "Confira a evidência da água.") if method == 1 else
                             copy("Review the signal evidence.", "Confira a evidência do sinal."), op="observe")]
                if not controlled:
                    rows.append(step(3, base.nodes[0].text, op=base.nodes[0].op))
                    if method == 1:
                        rows.append(checkpoint)
                    rows.append(step(4, copy("Test this application.", "Teste esta aplicação."), argument=method))
                rows.append(step(method+4, label))
                if method == 2 or controlled:
                    rows.append(checkpoint)
                rows.append(ending("installation"))
                offers.append((label, sequence(rows, "director:stable" if method == 1 else "director:sensor")))
            offers = tuple(offers)
        if training:
            training_rows = []
            if followup is not None and base is None:
                installed, _ = followup
                observe_definition(installed, ("device.installed", "controlled_stable" if installed == 5 else "controlled_sensitive"))
                training_rows.append(step(installed, copy("Review the installed result.", "Confira o resultado instalado."), op="observe"))
            registry = parse(CapabilityRegistry, {**registry.model_dump(mode="json"), "capabilities": [c.model_dump(mode="json") for c in definitions]})
            training_rows += [step(9, copy("Try the practice challenge.", "Tente o desafio de treino.")), checkpoint, ending("training")]
            offers += ((copy("Practice challenge", "Desafio de treino"), sequence(training_rows, "director:training")),)
        context = context_for(context, registry)
        admitted = trainer_admission_context(context, registry, rules)
        return offers, registry, context, admitted, eligibility, followup

    def generate(snapshot, *, slot, language, trainer_context, prefix=None, goal=0, project_request=None):
        require(snapshot.language == language and snapshot.sequence == trainer_context.provenance.revision,
                "sdk_snapshot_context_mismatch")
        archive.observe(snapshot)
        if prefix is not None:
            runtime.correct(trainer_context, goal=goal,
                            control_id=digest([snapshot.snapshot_sha256, prefix.observed_package_sha256, goal]))
        request = "director:" + digest({"scope": trainer_context.provenance.history_scope, "session": trainer_context.provenance.session_id,
            "epoch": trainer_context.provenance.native_epoch, "snapshot": snapshot.snapshot_sha256, "slot": slot, "language": language,
            "parent": None if prefix is None else prefix.observed_package_sha256, "goal": goal,
            **({"npc_project": project_request.job_id} if project_request is not None else {})})
        preference, recent, methods = runtime.planning_inputs(trainer_context, request=request)
        declared = runtime.planning_preferences(trainer_context, request=request)["explicit"]
        preference = declared["method"]
        offers, registry, context, admitted, eligibility, followup = plans(snapshot, trainer_context, goal)
        npc_id = "nursery" if offers and offers[0][1].nodes[-1].outcome == "care" else "geneticist"
        constraints = PlannerIntent(resource_limits={} if declared["sample_limit"] is None else
            {"prepared_sample": declared["sample_limit"]}, forbidden_actions=((9, (0,)),) if declared["avoid_combat"] else ())
        if prefix is not None and goal == 3:
            constraints = constraints.model_copy(update={"resource_limits": {"prepared_sample": 0}})
        if project_request is not None:
            from companion.npc_project_jobs import ProjectRequest
            require(isinstance(project_request, ProjectRequest) and project_request.language == language,
                    "project_request_language")
            npc_id = project_request.npc_id
            constraints = project_request.planner_intent(constraints)
        admitted = trainer_admission_context(context, registry, rules, intent=constraints, npc_id=npc_id)
        feasible = []
        for label, offered in offers:
            if any(n.op == "action" and (n.capability, n.arguments) in constraints.forbidden_actions for n in offered.nodes):
                continue
            try:
                admit(offered, registry, admitted, mode="synthetic_fixture")
            except ValueError:
                continue
            feasible.append((label, offered))
        require(bool(feasible), "project_constraints_unavailable")
        def preference_rank(offer):
            catalog = {c.id: c.kind for c in registry.capabilities}
            kinds = {catalog[n.capability] for n in offer[1].nodes if n.capability}
            styles = set().union(*({"combat", "challenge"} if k == "training" else
                {"exploration", "research"} if k == "field" else {"care"} if k == "care" else {"research"} for k in kinds))
            weights = dict(declared["style_weights"])
            if project_request is not None:
                weights.update(project_request.style_weights)
            score = sum(weights.get(style, 0) for style in styles)
            suggested = min((constraints.preferred_styles.index(s) for s in styles if s in constraints.preferred_styles), default=10)
            actions = {n.capability for n in offer[1].nodes if n.op == "action"}
            method = int((4 + preference) not in actions) if preference in {1, 2} else int(4 in actions) if preference == 3 else 0
            return -score, method if prefix is None else 0, suggested
        offers = tuple(sorted(feasible, key=preference_rank))
        replay_evidence=None
        if prefix is None:
            weights=dict(declared["style_weights"])
            if project_request is not None:weights.update(project_request.style_weights)
            selected,replay_evidence,_=ground_replay_offers(context,offers,
                explicit_preference=bool(preference or any(weights.values()) or constraints.preferred_styles))
            forbidden=excluded_replay_actions(offers,selected)
            constraints=constraints.model_copy(update={"forbidden_actions":tuple(dict.fromkeys(
                constraints.forbidden_actions+forbidden))})
            admitted=trainer_admission_context(context,registry,rules,intent=constraints,npc_id=npc_id)
            offers=selected
        if prefix is not None and goal == 0:
            # A default negotiation narrows the accepted menu to a mechanically
            # different feasible method; it never fabricates a cosmetic revision.
            old_caps = {n.capability for n in prefix.parent.nodes[prefix.checkpoint:]}
            preferred = [offer for offer in offers if (6 if 5 in old_caps and 6 not in old_caps else 5)
                         in {n.capability for n in offer[1].nodes}]
            offers = tuple(preferred or offers[:1])
        if prefix is None:
            novelty_weight = declared["style_weights"]["novelty"]
            if project_request is not None:
                novelty_weight = project_request.style_weights.get("novelty", novelty_weight)
            offers = runtime.choose_methods(context, offers, registry, request=request, novelty_weight=novelty_weight)
        eligibility = replace(eligibility, needs_training=any(n.capability == 9 for _, offered in offers for n in offered.nodes))
        program = pack_offers(offers, registry=registry, context=admitted, program_id="director:local-offers")
        preference_goal = ("Offer distinct useful methods.", "Prefer a stable guide among feasible methods.",
                           "Prefer a change sensor among feasible methods.", "Prefer methods that preserve the sample.")[preference]
        intent = PlannerIntent(goal=preference_goal, task="followup" if followup else "opportunity",
            observed_outcomes=("installation",) if followup else (), avoid_structure_sha256s=recent, recent_methods=methods)
        if replay_evidence is not None:
            intent=intent.model_copy(update={"task":"followup",
                "observed_outcomes":intent.observed_outcomes+(replay_evidence.outcome_fact,)})
        if prefix is not None:
            program = attach_future(prefix, program, registry=registry)
            intent = PlannerIntent(task="negotiate", goal=("Find another useful method.", "Build a stable guide.",
                "Build a change sensor.", "Keep the prepared sample.")[goal],
                resource_limits={"prepared_sample": 0} if goal == 3 else {},
                retained_program_sha256=prefix.observed_package_sha256,
                retained_node_hashes=tuple(digest(n) for n in prefix.parent.nodes[:prefix.checkpoint]))
        if project_request is not None:
            intent = project_request.planner_intent(intent)
        intent = intent.model_copy(update={"resource_limits": constraints.resource_limits,
                                          "forbidden_actions": constraints.forbidden_actions})
        runtime.begin(context, request=request)
        if not external:
            model._candidate = program
        try:
            proposal = producer.produce(request, context, registry, rules, npc_id=npc_id,
                intent=intent, accepted_prefix=prefix, successor_goal=goal)
            require(prefix is not None or proposal.program.revision == 1, "initial_program_revision")
            if prefix is None:
                runtime.validate_novelty(context, proposal.program, registry, request=request)
            else:
                require(sorted(method_signatures(future_program(proposal.program, prefix.checkpoint), registry))
                        != sorted(method_signatures(future_program(prefix.parent, prefix.checkpoint), registry)),
                        "successor_requires_different_method")
        except BaseException:
            runtime.finish(context, request=request)
            raise
        finally:
            if not external:
                model._candidate = None
        archive.remember(proposal.program, registry)
        candidates = tuple(QualificationCandidate(_compile(proposal.program, locale), build_sha256,
                            proposal.program.revision, eligibility) for locale in ("en", "pt-BR"))
        paired.clear()
        paired[digest(proposal.program)] = candidates
        runtime.finish(context, request=request, program=proposal.program, registry=registry)
        return next(c for c in candidates if c.records.language == language)

    def select(snapshot, **arguments):
        with lock:
            return (author if external else generate)(snapshot, **arguments)

    def successor(snapshot, *, slot, language, trainer_context, package_sha256, checkpoint, committed_effect_mask, goal, project_request=None):
        with lock:
            parent, _ = archive.lookup(package_sha256)
            prefix = AcceptedPrefix(parent=parent, observed_package_sha256=package_sha256,
                                    checkpoint=checkpoint, committed_effect_mask=committed_effect_mask)
            return (author if external else generate)(snapshot, slot=slot, language=language, trainer_context=trainer_context, prefix=prefix, goal=goal,
                            project_request=project_request)

    select.accepts_trainer_context = select.requires_worker_thread = True
    select.accepts_project_requests = True
    def localizations(snapshot,candidate):
        program,_ = archive.lookup(candidate.records.program_sha256)
        return tuple(QualificationCandidate(_compile(program,locale),candidate.build_sha256,
            candidate.revision,candidate.eligibility) for locale in ('en','pt-BR'))
    select.localizations = localizations
    select.successor = successor
    select.published = archive.bind
    def record_history(storage, ring, branch, *, session_id=None):
        archive.record_history(storage, ring, branch)
        if session_id is not None:
            runtime.observe_history(storage, ring, branch, session_id=session_id)
    select.record_history = record_history
    select.bind_preference_journal = runtime.bind_preference_journal
    select.archive, select.producer, select.offline_model, select.runtime = archive, producer, None if external else model, runtime
    select.close = producer.close
    return select


def base_outcome(program):
    return program.nodes[-1].outcome
