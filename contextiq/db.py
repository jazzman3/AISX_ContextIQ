import sqlite3, time, uuid,json,hashlib
from contextlib import contextmanager
def now():return time.time()
def uid():return uuid.uuid4().hex
def dump(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
def load(x):return json.loads(x)
def digest(x):return hashlib.sha256(dump(x).encode()).hexdigest()
SCHEMA="""
CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,source TEXT NOT NULL,version INTEGER NOT NULL,
  content TEXT NOT NULL,hash TEXT NOT NULL,classification TEXT NOT NULL,created REAL NOT NULL,actor TEXT NOT NULL,UNIQUE(tenant,source,version));
CREATE INDEX IF NOT EXISTS snapshots_scope ON snapshots(tenant,source,version);
CREATE TABLE IF NOT EXISTS changes(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,source TEXT NOT NULL,snapshot_id TEXT NOT NULL,summary TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,requester TEXT NOT NULL,kind TEXT NOT NULL,state TEXT NOT NULL,
  payload TEXT NOT NULL,steps TEXT NOT NULL,pins TEXT NOT NULL,cursor INTEGER NOT NULL DEFAULT 0,outputs TEXT NOT NULL DEFAULT '[]',attempts INTEGER NOT NULL DEFAULT 0,
  calls_used INTEGER NOT NULL DEFAULT 0,tokens_used INTEGER NOT NULL DEFAULT 0,cost_used INTEGER NOT NULL DEFAULT 0,
  max_calls INTEGER NOT NULL,max_tokens INTEGER NOT NULL,max_cost INTEGER NOT NULL,deadline REAL NOT NULL,
  available REAL NOT NULL,claim TEXT,lease REAL,error TEXT,created REAL NOT NULL,finished REAL,idem TEXT NOT NULL,request_hash TEXT NOT NULL,UNIQUE(tenant,idem));
CREATE INDEX IF NOT EXISTS runs_claim ON runs(state,available);
CREATE INDEX IF NOT EXISTS runs_scope ON runs(tenant,created);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,run_id TEXT NOT NULL,step INTEGER NOT NULL,requester TEXT NOT NULL,state TEXT NOT NULL,reviewer TEXT,note TEXT,created REAL NOT NULL,decided REAL,UNIQUE(run_id,step));
CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,run_id TEXT NOT NULL,step INTEGER NOT NULL,attempt INTEGER NOT NULL,skill TEXT NOT NULL,status TEXT NOT NULL,elapsed_ms INTEGER NOT NULL,tokens INTEGER NOT NULL,cost INTEGER NOT NULL,detail TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS schedules(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,actor TEXT NOT NULL,connector TEXT NOT NULL,interval_seconds INTEGER NOT NULL,next_run REAL NOT NULL,enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS feedback(tenant TEXT NOT NULL,run_id TEXT NOT NULL,actor TEXT NOT NULL,rating INTEGER NOT NULL,note TEXT NOT NULL,created REAL NOT NULL,PRIMARY KEY(tenant,run_id,actor));
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT,tenant TEXT NOT NULL,actor TEXT NOT NULL,event TEXT NOT NULL,target TEXT NOT NULL,detail TEXT NOT NULL,created REAL NOT NULL,prev TEXT NOT NULL,hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS audit_scope ON audit(tenant,seq);
CREATE TABLE IF NOT EXISTS worker_status(id INTEGER PRIMARY KEY CHECK(id=1),heartbeat REAL NOT NULL);
PRAGMA user_version=1;
"""
class DB:
    def __init__(self,path):self.path=path
    def connect(self):
        c=sqlite3.connect(self.path,timeout=15,isolation_level=None)
        c.row_factory=sqlite3.Row;c.execute("PRAGMA busy_timeout=15000");return c
    def init(self):
        c=self.connect()
        try:c.execute("PRAGMA journal_mode=WAL");c.executescript(SCHEMA)
        finally:c.close()
    @contextmanager
    def tx(self,write=False):
        c=self.connect()
        try:c.execute("BEGIN IMMEDIATE" if write else "BEGIN");yield c;c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
def rows(c,sql,args=()):return [dict(r) for r in c.execute(sql,args)]
def audit(c,t,actor,event,target,detail):
    p=c.execute("SELECT hash FROM audit WHERE tenant=? ORDER BY seq DESC LIMIT 1",(t,)).fetchone()
    prev=p["hash"] if p else "GENESIS";ts=now();d=dump(detail);h=digest([t,actor,event,target,d,ts,prev])
    c.execute("INSERT INTO audit(tenant,actor,event,target,detail,created,prev,hash) VALUES(?,?,?,?,?,?,?,?)",(t,actor,event,target,d,ts,prev,h))
def chain_valid(c,t):
    prev="GENESIS"
    for r in c.execute("SELECT * FROM audit WHERE tenant=? ORDER BY seq",(t,)):
        h=digest([t,r["actor"],r["event"],r["target"],r["detail"],r["created"],prev])
        if r["prev"]!=prev or r["hash"]!=h:return False
        prev=h
    return True
