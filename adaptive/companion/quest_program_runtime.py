"""Durable controller renewal jobs; fresh native requests are dispatch boundaries.

Native history only queues work. A later explicit HDY1/HNS1 request supplies a
coherent current capture and capacity; no timer, event callback or model can
replace an accepted package or mutate native state.
"""
from contextlib import contextmanager
from pathlib import Path
from functools import lru_cache
import sqlite3

from game_agents.quest_program import canonical, digest, require, structure_signature
from companion.project_preferences import PreferenceJournal


def method_signatures(program, registry):
    """Mechanical methods, invariant to labels, menu order and checkpoint padding."""
    capabilities = {c.id: c for c in registry.capabilities}
    @lru_cache(maxsize=33)
    def walk(index):
        if index == 255: return None
        node = program.nodes[index]
        if node.op == "checkpoint": return walk(node.next)
        if node.op == "choice": return digest(["choice", sorted(walk(c.next) for c in node.choices)])
        definition = capabilities.get(node.capability)
        contract = None if definition is None else [v.model_dump(mode="json") for v in definition.variants if v.arguments == node.arguments]
        return digest([node.op, node.capability, node.arguments, node.condition, contract, node.outcome,
                       walk(node.next), walk(node.alternate)])
    def roots(index):
        node = program.nodes[index]
        if node.op == "choice":
            values = [root for choice in node.choices for root in roots(choice.next)]
            require(len(values) <= 32, "renewal_method_budget")
            return values
        if node.op == "checkpoint": return roots(node.next)
        return [index]
    return tuple(walk(index) for index in roots(program.entry))


class ControllerOfferRuntime:
    def __init__(self, path, *, build_sha256):
        self.path, self.build = Path(path), build_sha256
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.preferences = PreferenceJournal(self.path, build_sha256=build_sha256)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runtime_config(build TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS renewal_jobs(
                  id TEXT PRIMARY KEY,scope TEXT NOT NULL,kind TEXT NOT NULL,state TEXT NOT NULL,request TEXT,pin TEXT);
                CREATE TABLE IF NOT EXISTS method_corrections(
                  id TEXT PRIMARY KEY,scope TEXT NOT NULL,goal INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS program_novelty(
                  scope TEXT NOT NULL,pin TEXT NOT NULL,signature TEXT NOT NULL,methods TEXT NOT NULL,
                  PRIMARY KEY(scope,pin));
                CREATE TABLE IF NOT EXISTS renewal_inputs(request TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS method_presentations(scope TEXT NOT NULL,signature TEXT NOT NULL,count INTEGER NOT NULL,
                  PRIMARY KEY(scope,signature));
                CREATE TABLE IF NOT EXISTS method_publications(request TEXT PRIMARY KEY,scope TEXT NOT NULL,pin TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS renewal_selections(request TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS renewal_preferences(request TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS authored_method_inputs(request TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS authored_context_inputs(request TEXT PRIMARY KEY,scope TEXT NOT NULL,body TEXT NOT NULL,sha TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS authored_method_contexts(scope TEXT,signature TEXT,observation TEXT,PRIMARY KEY(scope,signature));
                CREATE TABLE IF NOT EXISTS authored_publications(request TEXT PRIMARY KEY,scope TEXT,observation TEXT,novel INTEGER,reason TEXT);
            """)
            old = db.execute("SELECT build FROM runtime_config").fetchone()
            require(old is None or old[0] == self.build, "runtime_build_changed")
            db.execute("INSERT OR IGNORE INTO runtime_config VALUES(?)", (self.build,))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        self.path.chmod(0o600)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _scope(self, *, branch, store, session, epoch):
        return digest([self.build, branch, store, session, epoch])

    def scope(self, context):
        p = context.provenance
        require(p.build_sha256 == self.build, "runtime_context_build")
        return self._scope(branch=p.branch_id, store=p.save_history_id.removeprefix("native-"),
                           session=p.session_id, epoch=p.native_epoch)

    def history_scope(self, context):
        return digest([self.build, context.provenance.history_scope])

    def observe_history(self, storage, ring, branch, *, session_id):
        require(storage.store_id == ring.store_id and isinstance(session_id, str) and bool(session_id),
                "runtime_history_binding")
        scope = self._scope(branch=branch, store=storage.store_id, session=session_id, epoch=ring.epoch)
        with self.connect() as db:
            for event in ring.events:
                if event.kind not in {3, 4, 7, 8, 10, 11} or event.kind == 3 and event.result != 1:
                    continue
                identity = digest([scope, event.sequence, event.observation_sha256])
                db.execute("INSERT OR IGNORE INTO renewal_jobs VALUES(?,?,?,'queued',NULL,NULL)",
                           (identity, scope, "event"))
            # Native bursts never produce an unbounded pending prompt or job.
            db.execute("UPDATE renewal_jobs SET state='superseded' WHERE scope=? AND state='queued' "
                       "AND id NOT IN (SELECT id FROM renewal_jobs WHERE scope=? AND state='queued' ORDER BY rowid DESC LIMIT 16)",
                       (scope, scope))

    def correct(self, context, *, goal, control_id):
        """Only the trusted HNS1 backend calls this after checking native control."""
        require(type(goal) is int and goal in {0, 1, 2, 3}, "runtime_preference_goal")
        scope = self.history_scope(context)
        identity = digest([scope, control_id])
        with self.connect() as db:
            old = db.execute("SELECT scope,goal FROM method_corrections WHERE id=?", (identity,)).fetchone()
            require(old is None or old == (scope, goal), "runtime_preference_conflict")
            db.execute("INSERT OR IGNORE INTO method_corrections VALUES(?,?,?)", (identity, scope, goal))
        self.preference_snapshot(context)
        self.preferences.apply(context, event_id=identity, source="native_hns_control", patch={"method": goal})
        return identity

    def bind_preference_journal(self, journal):
        require(isinstance(journal, PreferenceJournal) and journal.build == self.build, "runtime_preference_journal")
        self.preferences = journal

    def preference_snapshot(self, context):
        with self.connect() as db:
            row = db.execute("SELECT id,goal FROM method_corrections WHERE scope=? ORDER BY rowid DESC LIMIT 1",
                             (self.history_scope(context),)).fetchone()
        self.preferences.seed_legacy(context, source="method", patch={} if row is None else {"method": row[1]},
                                     event_id=digest(["legacy-method", row]))
        return self.preferences.snapshot(context)

    def preference(self, context):
        return self.preference_snapshot(context)["explicit"]["method"]

    def begin(self, context, *, request):
        """Coalesce one UTC-day job and queued events into a bounded fresh request."""
        scope = self.scope(context)
        # Daily guidance belongs to the save history, while event claims remain
        # fenced to their actual loaded incarnation. A reconnect is not a day.
        day = digest([self.history_scope(context), context.provenance.observed_at // 86400, "daily-v2"])
        explicit = digest([scope, request, "requested"])
        visible_events = {digest([scope, event.native_sequence, event.observation_sha256])
                          for event in context.recent_events if event.source == "native_handler"}
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO renewal_jobs VALUES(?,?,'daily','queued',NULL,NULL)", (day, scope))
            db.execute("INSERT OR IGNORE INTO renewal_jobs VALUES(?,?,'requested','queued',NULL,NULL)", (explicit, scope))
            jobs = db.execute("SELECT id,kind FROM renewal_jobs WHERE scope=? AND state='queued' ORDER BY rowid DESC LIMIT 18",
                              (scope,)).fetchall()
            jobs = [(identifier, kind) for identifier, kind in jobs if kind != "event" or identifier in visible_events]
            for identifier, _ in jobs:
                db.execute("UPDATE renewal_jobs SET state='dispatched',request=? WHERE id=?", (request, identifier))
        return tuple(jobs)

    def finish(self, context, *, request, program=None, registry=None):
        with self.connect() as db:
            pin = None if program is None else digest(program)
            db.execute("UPDATE renewal_jobs SET state=?,pin=? WHERE scope=? AND request=? AND state='dispatched'",
                       ("unavailable" if program is None else "published", pin, self.scope(context), request))
            if program is not None:
                old = db.execute("SELECT scope,pin FROM method_publications WHERE request=?", (request,)).fetchone()
                require(old is None or old == (self.history_scope(context), pin), "renewal_publication_rebinding")
                db.execute("INSERT OR IGNORE INTO program_novelty VALUES(?,?,?,?)", (self.history_scope(context), pin,
                    structure_signature(program), canonical([n.capability for n in program.nodes if n.capability])))
                published = db.execute("INSERT OR IGNORE INTO method_publications VALUES(?,?,?)", (request, self.history_scope(context), pin))
                # Count proposed presentations per immutable request, including
                # recurring programs. This is not evidence of a native view or choice.
                if registry is not None and published.rowcount:
                    for signature in method_signatures(program, registry):
                        db.execute("INSERT INTO method_presentations VALUES(?,?,1) ON CONFLICT(scope,signature) DO UPDATE SET count=count+1",
                                   (self.history_scope(context), signature))

    def choose_methods(self, context, offers, registry, *, request, novelty_weight=0):
        """Keep distinct feasible methods and reserve room for an unseen option."""
        scope = self.history_scope(context)
        unique = {}
        for offer in offers:
            signature = digest(method_signatures(offer[1], registry))
            unique.setdefault(signature, offer)
        with self.connect() as db:
            old = db.execute("SELECT scope,body,sha FROM renewal_selections WHERE request=?", (request,)).fetchone()
            if old:
                import json
                body = json.loads(old[1])
                require(old[0] == scope and digest(body) == old[2], "renewal_selection_corrupt")
                require(all(key in unique for key in body["selected"]), "renewal_selection_infeasible")
            else:
                counts = dict(db.execute("SELECT signature,count FROM method_presentations WHERE scope=? ORDER BY rowid DESC LIMIT 64", (scope,)))
                seen = set(counts)
                if novelty_weight > 0:
                    unique = dict(sorted(unique.items(), key=lambda row:
                        sum(counts.get(s, 0) for s in method_signatures(row[1][1], registry))))
                selected = list(unique)[:3]
                unseen = [key for key, offer in unique.items() if any(s not in seen for s in method_signatures(offer[1], registry))]
                if unseen and not set(unseen) & set(selected): selected[-1] = unseen[0]
                body = {"selected": selected, "seen": sorted(seen), "require_unseen": bool(unseen)}
                db.execute("INSERT INTO renewal_selections VALUES(?,?,?,?)", (request, scope, canonical(body), digest(body)))
        return tuple(unique[key] for key in body["selected"])

    def validate_novelty(self, context, program, registry, *, request):
        import json
        signatures = method_signatures(program, registry)
        require(len(signatures) == len(set(signatures)), "duplicate_renewal_method")
        with self.connect() as db:
            row = db.execute("SELECT scope,body,sha FROM renewal_selections WHERE request=?", (request,)).fetchone()
        if row is not None:
            body = json.loads(row[1])
            require(row[0] == self.history_scope(context) and digest(body) == row[2], "renewal_selection_corrupt")
            require(not body["require_unseen"] or any(s not in body["seen"] for s in signatures), "renewal_requires_unseen_method")

    def authored_method_history(self, context, *, request):
        """Freeze mechanical history without selecting recipes for the author."""
        import json
        scope = self.history_scope(context)
        with self.connect() as db:
            old = db.execute('SELECT scope,body,sha FROM authored_method_inputs WHERE request=?', (request,)).fetchone()
            if old is not None:
                body = json.loads(old[1])
                require(old[0] == scope and digest(body) == old[2], 'authored_history_binding')
                return tuple(body)
            body = sorted(row[0] for row in db.execute(
                'SELECT signature FROM method_presentations WHERE scope=? ORDER BY rowid DESC LIMIT 64', (scope,)))
            db.execute('INSERT INTO authored_method_inputs VALUES(?,?,?,?)', (request,scope,canonical(body),digest(body)))
        return tuple(body)

    def authored_context_history(self, context, *, request, observation):
        """Freeze actual needs so renewed resources are not called new methods."""
        import json
        scope=self.history_scope(context)
        with self.connect() as db:
            old=db.execute('SELECT scope,body,sha FROM authored_context_inputs WHERE request=?',(request,)).fetchone()
            if old is not None:
                body=json.loads(old[1])
                require(old[0]==scope and digest(body)==old[2] and body['observation']==observation,
                        'authored_context_binding')
                return dict(body['previous'])
            previous=list(db.execute('SELECT signature,observation FROM authored_method_contexts WHERE scope=? '
                                     'ORDER BY rowid DESC LIMIT 64',(scope,)))
            body={'observation':observation,'previous':previous}
            db.execute('INSERT INTO authored_context_inputs VALUES(?,?,?,?)',(request,scope,canonical(body),digest(body)))
        return dict(previous)

    def record_authored_context(self,context,*,request,observation,signatures,novel):
        scope=self.history_scope(context)
        row=(request,scope,observation,int(novel),'new_method' if novel else 'renewed_native_need')
        with self.connect() as db:
            inserted=db.execute('INSERT OR IGNORE INTO authored_publications VALUES(?,?,?,?,?)',row).rowcount
            require(db.execute('SELECT * FROM authored_publications WHERE request=?',(request,)).fetchone()==row,
                    'authored_publication_rebinding')
            # Rehydrating an older exact request cannot rewind the most recent
            # native need and make unchanged work look renewable again.
            if not inserted:return
            for signature in signatures:
                db.execute('INSERT INTO authored_method_contexts VALUES(?,?,?) ON CONFLICT(scope,signature) '
                           'DO UPDATE SET observation=excluded.observation',(scope,signature,observation))

    def recent(self, context):
        import json
        with self.connect() as db:
            rows = db.execute("SELECT signature,methods FROM program_novelty WHERE scope=? ORDER BY rowid DESC LIMIT 64",
                              (self.history_scope(context),)).fetchall()
        return tuple(dict.fromkeys(r[0] for r in rows)), tuple(tuple(json.loads(r[1])) for r in rows[:16])

    def planning_inputs(self, context, *, request):
        """Freeze ranking/novelty inputs so exact proposal retries remain exact."""
        import json
        scope = self.scope(context)
        with self.connect() as db:
            old = db.execute("SELECT scope,body FROM renewal_inputs WHERE request=?", (request,)).fetchone()
            if old:
                require(old[0] == scope, "runtime_request_rebinding")
                goal, signatures, methods = json.loads(old[1])
                return goal, tuple(signatures), tuple(tuple(m) for m in methods)
            signatures, methods = self.recent(context)
            goal = self.preference(context)
            db.execute("INSERT INTO renewal_inputs VALUES(?,?,?)", (request, scope, canonical([goal, signatures, methods])))
            return goal, signatures, methods

    def planning_preferences(self, context, *, request):
        import json
        scope = self.history_scope(context)
        current = self.preference_snapshot(context)
        with self.connect() as db:
            old = db.execute("SELECT scope,body,sha FROM renewal_preferences WHERE request=?", (request,)).fetchone()
            if old:
                result = json.loads(old[1])
                require(old[0] == scope and digest(result) == old[2], "renewal_preferences_corrupt")
                return result
            db.execute("INSERT INTO renewal_preferences VALUES(?,?,?,?)", (request, scope, canonical(current), digest(current)))
            return current

    def jobs(self, context):
        with self.connect() as db:
            return tuple(db.execute("SELECT kind,state,pin FROM renewal_jobs WHERE scope=? ORDER BY rowid",
                                    (self.scope(context),)).fetchall())
