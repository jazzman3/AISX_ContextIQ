import re
from pathlib import Path
from fastapi import FastAPI,Depends,Header,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from .config import Settings
from .security import Auth,require,safe_text
from .db import *
from .graph import graph,latest,ingest,Conflict,Missing,impact,retrieve
from .models import *
from .engine import enqueue,review,configured
from .agents import CATALOG,GATED
class Limit:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"] not in {"POST","PUT","PATCH"}:return await self.app(scope,receive,send)
        items=[];n=0
        while True:
            m=await receive()
            if m["type"]=="http.disconnect":return
            n+=len(m.get("body",b""))
            if n>2_000_000:return await JSONResponse({"detail":"Body limit exceeded"},413)(scope,receive,send)
            items.append(m)
            if not m.get("more_body",False):break
        async def replay():return items.pop(0) if items else await receive()
        return await self.app(scope,replay,send)
def unpack(row,*fields):
    r=dict(row)
    for f in fields:r[f]=load(r[f])
    return r
def create_app(settings=None):
    s=settings or Settings.from_env();s.validate();db=DB(s.db);db.init();auth=Auth(s)
    app=FastAPI(title="AISX ContextIQ",version="1.0.0",docs_url=None,redoc_url=None,openapi_url=None);app.state.db=db
    app.add_middleware(Limit)
    @app.middleware("http")
    async def headers(req,call_next):
        r=await call_next(req);r.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"});return r
    @app.exception_handler(RequestValidationError)
    async def invalid(req,e):return JSONResponse({"detail":"Invalid request","fields":[{"location":x["loc"],"type":x["type"]} for x in e.errors()]},422)
    @app.exception_handler(Conflict)
    async def conflict(req,e):return JSONResponse({"detail":str(e)},409)
    @app.exception_handler(Missing)
    async def missing(req,e):return JSONResponse({"detail":str(e)},404)
    @app.get("/health/live")
    def live():return {"status":"ok"}
    @app.get("/health/ready")
    def ready():
        with db.tx() as c:c.execute("SELECT 1")
        return {"status":"ok"}
    @app.get("/api/me")
    def me(p=Depends(auth)):
        return {"tenant":p.tenant,"subject":p.sub,"role":p.role,"mode":s.auth_mode,"connectors":{k:p.tenant==s.integration_tenant and configured(s,k) for k in GATED}}
    @app.get("/api/schema")
    def schema(p=Depends(auth)):return app.openapi()
    @app.get("/api/skills")
    def skills(p=Depends(auth)):return [{"id":k,"description":v,"approval":k in GATED} for k,v in CATALOG.items()]
    @app.post("/api/snapshots",status_code=201)
    def snapshot(body:Snapshot,p=Depends(auth)):
        require(p,"admin")
        if body.source.lower() in {"salesforce","servicenow"}:raise Conflict("Reserved connector source")
        with db.tx(True) as c:return ingest(c,p.tenant,p.sub,body)
    @app.get("/api/snapshots")
    def snapshots(p=Depends(auth)):
        with db.tx() as c:return rows(c,"SELECT id,source,version,hash,classification,created,actor FROM snapshots WHERE tenant=? ORDER BY created DESC LIMIT 200",(p.tenant,))
    @app.get("/api/snapshots/{i}")
    def snapshot_detail(i:str,p=Depends(auth)):
        with db.tx() as c:
            r=c.execute("SELECT * FROM snapshots WHERE tenant=? AND id=?",(p.tenant,i)).fetchone()
            if not r:raise Missing("Snapshot not found")
            return unpack(r,"content")
    @app.get("/api/changes")
    def changes(p=Depends(auth)):
        with db.tx() as c:return [unpack(x,"summary") for x in rows(c,"SELECT * FROM changes WHERE tenant=? ORDER BY created DESC LIMIT 200",(p.tenant,))]
    @app.get("/api/graph")
    def get_graph(p=Depends(auth)):
        with db.tx() as c:
            g=graph(c,p.tenant)
            return {"nodes":[{k:a[k] for k in ["id","name","kind","source","criticality","owner","snapshot_id","version"]} for a in g["nodes"].values()],"edges":g["edges"],"pins":g["pins"]}
    @app.get("/api/assets/{i}")
    def asset(i:str,p=Depends(auth)):
        with db.tx() as c:
            g=graph(c,p.tenant)
            if i not in g["nodes"]:raise Missing("Asset not found")
            return {"asset":g["nodes"][i],"relationships":[e for e in g["edges"] if i in {e["consumer"],e["dependency"]}]}
    @app.get("/api/search")
    def search(q:str="",p=Depends(auth)):
        if len(q)>500:raise HTTPException(422,"Query too long")
        with db.tx() as c:return retrieve(graph(c,p.tenant),safe_text(q))
    @app.post("/api/runs",status_code=202)
    def run(body:Run,p=Depends(auth),idempotency_key:str=Header(...,min_length=8,max_length=128)):
        require(p,"operator","admin")
        if body.kind.startswith("sync_") or body.kind=="mcp_lookup" or body.use_model:require(p,"admin")
        if not re.fullmatch(r"[a-zA-Z0-9:_-]+",idempotency_key):raise HTTPException(422,"Invalid idempotency key")
        with db.tx(True) as c:return {"id":enqueue(c,s,p.tenant,p.sub,body,idempotency_key)}
    @app.get("/api/runs")
    def runs(p=Depends(auth)):
        with db.tx() as c:return rows(c,"SELECT id,kind,state,requester,cursor,calls_used,tokens_used,cost_used,created,finished,error FROM runs WHERE tenant=? ORDER BY created DESC LIMIT 200",(p.tenant,))
    @app.get("/api/runs/{i}")
    def detail(i:str,p=Depends(auth)):
        with db.tx() as c:
            r=c.execute("SELECT * FROM runs WHERE tenant=? AND id=?",(p.tenant,i)).fetchone()
            if not r:raise Missing("Run not found")
            d=unpack(r,"payload","steps","pins","outputs")
            for k in ["claim","idem","request_hash"]:d.pop(k,None)
            d["traces"]=[unpack(x,"detail") for x in rows(c,"SELECT * FROM traces WHERE tenant=? AND run_id=? ORDER BY created",(p.tenant,i))]
            return d
    @app.post("/api/runs/{i}/cancel")
    def cancel(i:str,p=Depends(auth)):
        require(p,"operator","admin")
        with db.tx(True) as c:
            r=c.execute("SELECT * FROM runs WHERE tenant=? AND id=?",(p.tenant,i)).fetchone()
            if not r:raise Missing("Run not found")
            if r["requester"]!=p.sub and p.role!="admin":raise HTTPException(403,"Only requester or admin")
            if r["state"] not in {"queued","running","awaiting_approval"}:raise Conflict("Run is terminal")
            c.execute("UPDATE runs SET state='cancelled',finished=?,claim=NULL,lease=NULL WHERE id=?",(now(),i))
            c.execute("UPDATE approvals SET state='cancelled',decided=? WHERE run_id=? AND state='pending'",(now(),i))
            audit(c,p.tenant,p.sub,"run.cancelled",i,{})
        return {"id":i}
    @app.get("/api/approvals")
    def approvals(p=Depends(auth)):
        with db.tx() as c:return rows(c,"SELECT a.*,r.kind FROM approvals a JOIN runs r ON r.id=a.run_id AND r.tenant=a.tenant WHERE a.tenant=? ORDER BY a.created DESC LIMIT 200",(p.tenant,))
    @app.post("/api/approvals/{i}")
    def approve(i:str,body:Review,p=Depends(auth)):
        require(p,"admin","reviewer")
        with db.tx(True) as c:review(c,p,i,body)
        return {"id":i}
    @app.post("/api/runs/{i}/feedback")
    def feedback(i:str,body:Feedback,p=Depends(auth)):
        require(p,"operator","admin","reviewer")
        with db.tx(True) as c:
            r=c.execute("SELECT * FROM runs WHERE tenant=? AND id=?",(p.tenant,i)).fetchone()
            if not r:raise Missing("Run not found")
            if r["state"] not in {"completed","needs_review"}:raise Conflict("Run not evaluated")
            c.execute("INSERT INTO feedback VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,run_id,actor) DO UPDATE SET rating=excluded.rating,note=excluded.note,created=excluded.created",(p.tenant,i,p.sub,body.rating,safe_text(body.note),now()))
            audit(c,p.tenant,p.sub,"feedback.recorded",i,{"rating":body.rating})
        return {"id":i}
    @app.get("/api/schedules")
    def schedules(p=Depends(auth)):
        with db.tx() as c:return rows(c,"SELECT * FROM schedules WHERE tenant=? ORDER BY next_run LIMIT 100",(p.tenant,))
    @app.post("/api/schedules",status_code=201)
    def schedule(body:Schedule,p=Depends(auth)):
        require(p,"admin")
        if p.tenant!=s.integration_tenant or not configured(s,"sync_"+body.connector):raise Conflict("Connector unavailable")
        i=uid()
        with db.tx(True) as c:
            c.execute("INSERT INTO schedules VALUES(?,?,?,?,?,?,1)",(i,p.tenant,p.sub,body.connector,body.interval_seconds,now()+body.interval_seconds))
            audit(c,p.tenant,p.sub,"schedule.created",i,{})
        return {"id":i}
    @app.post("/api/schedules/{i}/disable")
    def disable(i:str,p=Depends(auth)):
        require(p,"admin")
        with db.tx(True) as c:
            if not c.execute("UPDATE schedules SET enabled=0 WHERE tenant=? AND id=?",(p.tenant,i)).rowcount:raise Missing("Schedule not found")
            audit(c,p.tenant,p.sub,"schedule.disabled",i,{})
        return {"id":i}
    @app.get("/api/audit")
    def audits(p=Depends(auth)):
        require(p,"admin","reviewer")
        with db.tx() as c:
            valid=chain_valid(c,p.tenant);events=rows(c,"SELECT * FROM audit WHERE tenant=? ORDER BY seq DESC LIMIT 200",(p.tenant,))
            for x in events:x["detail"]=load(x["detail"]) if valid else {"warning":"Integrity check failed"}
            return {"valid":valid,"events":events}
    @app.get("/api/dashboard")
    def dashboard(p=Depends(auth)):
        with db.tx() as c:
            t=p.tenant;g=graph(c,t)
            a=dict(c.execute("""SELECT count(*) total,coalesce(sum(state='completed'),0) completed,coalesce(sum(state='needs_review'),0) needs_review,
              coalesce(sum(state='awaiting_approval'),0) approvals,coalesce(sum(state IN ('failed','budget_stopped')),0) failed,
              coalesce(sum(calls_used),0) calls,coalesce(sum(tokens_used),0) reserved_tokens,coalesce(sum(cost_used),0) reserved_cost_micro FROM runs WHERE tenant=?""",(t,)).fetchone())
            a.update({"assets":len(g["nodes"]),"edges":len(g["edges"]),"unresolved":sum(not e["resolved"] for e in g["edges"]),
                      "critical":sum(x["criticality"] in {"critical","high"} for x in g["nodes"].values()),"sources":len(g["pins"])})
            a["changes"]=c.execute("SELECT count(*) FROM changes WHERE tenant=?",(t,)).fetchone()[0]
            b=c.execute("SELECT heartbeat FROM worker_status WHERE id=1").fetchone()
            return {"metrics":a,"worker_healthy":bool(b and now()-b["heartbeat"]<150),"inventory":dict(CounterKind(g)),
                    "recent_runs":rows(c,"SELECT id,kind,state,created,finished FROM runs WHERE tenant=? ORDER BY created DESC LIMIT 8",(t,)),
                    "recent_changes":rows(c,"SELECT source,snapshot_id,created FROM changes WHERE tenant=? ORDER BY created DESC LIMIT 8",(t,)),
                    "feedback":dict(c.execute("SELECT avg(rating) average,count(*) count FROM feedback WHERE tenant=?",(t,)).fetchone()),
                    "latency":dict(c.execute("SELECT avg(elapsed_ms) mean_ms,count(*) attempts FROM traces WHERE tenant=?",(t,)).fetchone())}
    static=Path(__file__).parent/"static";app.mount("/static",StaticFiles(directory=static),name="static")
    @app.get("/")
    def home():return FileResponse(static/"index.html")
    return app
def CounterKind(g):
    from collections import Counter
    return Counter(a["kind"] for a in g["nodes"].values())
