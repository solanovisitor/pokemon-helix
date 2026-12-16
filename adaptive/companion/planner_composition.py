"""One external attempt envelope and provider owner across program schemas."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading

from game_agents.quest_program import canonical, require
from game_agents.quest_program_producer import _OwnedAsyncLoop


class SharedPlannerRuntime:
    def __init__(self, path, *, build, model, max_attempts, gate, prior_producers=()):
        require(callable(gate) and type(max_attempts) is int and 1 <= max_attempts <= 1024,
                'shared_planner_configuration')
        self.path, self.limit, self.gate = Path(path), max_attempts, gate
        self.lock = threading.RLock()
        self.owners, self.closed = (), False
        self.path.parent.mkdir(parents=True,exist_ok=True)
        config = canonical({'build':build,'model':model,'max_attempts':max_attempts})
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS shared_planner_config(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT,legacy INTEGER);
                CREATE TABLE IF NOT EXISTS shared_planner_attempts(request TEXT PRIMARY KEY);
            ''')
            old = db.execute('SELECT body FROM shared_planner_config WHERE id=1').fetchone()
            if old is None:
                spent = 0
                for path in prior_producers:
                    if not Path(path).is_file(): continue
                    prior = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
                    try:
                        row = prior.execute("SELECT value FROM planner_settings WHERE key='external_started'").fetchone()
                        require(row is not None and row[0].isdigit(),'shared_planner_legacy_budget')
                        spent += int(row[0])
                    finally: prior.close()
                db.execute('INSERT INTO shared_planner_config VALUES(1,?,?)',(config,spent))
            else:
                require(old[0] == config,'shared_planner_configuration_changed')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path,timeout=5)
        try:
            self.path.chmod(0o600)
            with db: yield db
        finally: db.close()

    def __call__(self, phase, metadata):
        require(not self.closed,'shared_planner_closed')
        if phase == 'dispatch':
            # Commit before forwarding: a failed/uncertain gate never refunds an
            # attempt, and switching QPG schema never creates a new allowance.
            with self.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                used = db.execute('SELECT legacy FROM shared_planner_config WHERE id=1').fetchone()[0]
                used += db.execute('SELECT count(*) FROM shared_planner_attempts').fetchone()[0]
                require(used < self.limit,'external_planner_budget_exhausted')
                request = metadata['request_sha256']
                require(db.execute('SELECT 1 FROM shared_planner_attempts WHERE request=?',(request,)).fetchone() is None,
                        'shared_planner_attempt_not_repeatable')
                db.execute('INSERT INTO shared_planner_attempts VALUES(?)',(request,))
        return self.gate(phase,metadata)

    def own(self, *producers):
        require(not self.owners and producers and all(p.mode == 'external' for p in producers)
                and all(p.chat_model is producers[0].chat_model for p in producers), 'shared_planner_provider_owner')
        self.owners = producers

    def call(self, function, *args, **kwargs):
        with self.lock:
            require(not self.closed and self.owners,'shared_planner_closed')
            if self.owners[0]._owned_loop is None:
                loop = _OwnedAsyncLoop()
                for owner in self.owners: owner._owned_loop = loop
            return function(*args,**kwargs)

    def close(self):
        with self.lock:
            if self.closed: return
            self.closed = True
            if not self.owners: return
            # The primary releases the one model/client pool on its one loop.
            # Secondary schema adapters borrow both, so closing them is a no-op.
            for owner in self.owners[1:]:
                with owner.lock: owner._closed = True
            self.owners[0].close()
