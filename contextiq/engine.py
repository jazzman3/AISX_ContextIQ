import logging, threading
from .db import *
from .graph import graph,latest,ingest,Conflict,Missing
from .agents import PLANS,GATED,execute
from .connectors import BudgetStop
from .models import Run
from .config import names
from .security import safe_text
log=logging.getLogger("contextiq.worker")
def configured(s,k):
    return {"sync_salesforce":bool(s.sf_url),"sync_servicenow":bool(s.sn_url),"mcp_lookup":bool(s.mcp_url),"model_document":bool(s.llm_url)}.get(k,True)
def scope(s,step):
    # Approval binds to the configured origin, allowlist and model/pricing, never the secret.
    if step=="sync_salesforce":return {"endpoint":s.sf_url,"version":s.sf_version,"objects":names(s.sf_objects)}
    if step=="sync_servicenow":return {"endpoint":s.sn_url,"tables":names(s.sn_tables)}
    if step=="mcp_lookup":return {"endpoint":s.mcp_url,"tool":"lookup_system_metadata"}
    if step=="model_document":return {"endpoint":s.llm_url,"model":s.llm_model,"input_micro_per_token":s.input_micro_per_token,"output_micro_per_token":s.output_micro_per_token}
    return {}
def enqueue(c,s,t,actor,body,idem):
    p=body.model_dump() if hasattr(body,"model_dump") else Run.model_validate(body).model_dump()
    cleaned=safe_text(p["query"])
    if p["kind"]=="mcp_lookup" and cleaned!=p["query"]:raise Conflict("Sensitive query blocked from MCP")
    p["query"]=cleaned
    steps=list(PLANS[p["kind"]])
    if p["use_model"]:steps.insert(-1,"model_document")
    for sk in steps:
        if sk in GATED and (t!=s.integration_tenant or not configured(s,sk)):raise Conflict("Connector not configured for this tenant")
    p["approved_scope"]={sk:scope(s,sk) for sk in steps if sk in GATED}
    h=digest(p);existing=c.execute("SELECT * FROM runs WHERE tenant=? AND idem=?",(t,idem)).fetchone()
    if existing:
        if existing["request_hash"]!=h or existing["requester"]!=actor:raise Conflict("Idempotency key conflict")
        return existing["id"]
    pins=[x["id"] for x in latest(c,t)]
    if p["kind"]=="impact" and p["target"] not in graph(c,t,pins)["nodes"]:raise Missing("Impact target not found")
    if p["use_model"] and graph(c,t,pins)["classifications"]!=["synthetic"]:raise Conflict("Only synthetic context may use model")
    rid=uid();ts=now()
    c.execute("""INSERT INTO runs(id,tenant,requester,kind,state,payload,steps,pins,max_calls,max_tokens,max_cost,deadline,available,created,idem,request_hash)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(rid,t,actor,p["kind"],"queued",dump(p),dump(steps),dump(pins),p["max_calls"],p["max_tokens"],p["max_cost_micro"],ts+p["deadline_seconds"],ts,ts,idem,h))
    audit(c,t,actor,"run.queued",rid,{"kind":p["kind"],"pins":pins})
    return rid
def review(c,p,i,body):
    a=c.execute("SELECT * FROM approvals WHERE id=? AND tenant=?",(i,p.tenant)).fetchone()
    if not a:raise Missing("Approval not found")
    if a["state"]!="pending":raise Conflict("Approval already decided")
    if a["requester"]==p.sub:raise Conflict("Requester cannot review own run")
    r=c.execute("SELECT * FROM runs WHERE id=? AND tenant=?",(a["run_id"],p.tenant)).fetchone()
    if r["state"]!="awaiting_approval" or r["cursor"]!=a["step"] or r["deadline"]<=now():raise Conflict("Run no longer awaiting approval")
    state="approved" if body.approve else "rejected"
    c.execute("UPDATE approvals SET state=?,reviewer=?,note=?,decided=? WHERE id=?",(state,p.sub,safe_text(body.note),now(),i))
    c.execute("UPDATE runs SET state=?,available=?,finished=? WHERE id=?",("queued" if body.approve else "rejected",now(),None if body.approve else now(),r["id"]))
    audit(c,p.tenant,p.sub,"approval."+state,r["id"],{"step":a["step"]})
def stop(c,r,state,reason):
    c.execute("UPDATE runs SET state=?,error=?,finished=?,claim=NULL,lease=NULL WHERE id=?",(state,reason,now(),r["id"]))
    c.execute("UPDATE approvals SET state='cancelled',decided=? WHERE run_id=? AND state='pending'",(now(),r["id"]))
    audit(c,r["tenant"],"worker","run."+state,r["id"],{"reason":reason})
class Engine:
    def __init__(self,db,s):self.db=db;self.s=s
    def tick(self):
        ts=now()
        with self.db.tx(True) as c:
            c.execute("INSERT INTO worker_status VALUES(1,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat",(ts,))
            for r in rows(c,"SELECT * FROM runs WHERE state IN ('queued','running','awaiting_approval') AND deadline<=? LIMIT 30",(ts,)):stop(c,r,"budget_stopped","Deadline exceeded")
            for sch in rows(c,"SELECT * FROM schedules WHERE enabled=1 AND next_run<=? LIMIT 10",(ts,)):
                try:enqueue(c,self.s,sch["tenant"],sch["actor"],Run(kind="sync_"+sch["connector"],max_calls=15,deadline_seconds=86400),"schedule:"+sch["id"]+":"+str(sch["next_run"]))
                except (Conflict,Missing):
                    c.execute("UPDATE schedules SET enabled=0 WHERE id=?",(sch["id"],));audit(c,sch["tenant"],"scheduler","schedule.disabled",sch["id"],{})
                    continue
                c.execute("UPDATE schedules SET next_run=? WHERE id=?",(ts+sch["interval_seconds"],sch["id"]))
            ts=now()
            r=c.execute("SELECT * FROM runs WHERE (state='queued' AND available<=?) OR (state='running' AND lease<=?) ORDER BY created LIMIT 1",(ts,ts)).fetchone()
            if not r:return False
            r=dict(r);idx=r["cursor"];skill=load(r["steps"])[idx]
            if r["attempts"]>=3:stop(c,r,"failed","Retry limit");return True
            if skill in GATED:
                if r["tenant"]!=self.s.integration_tenant or not configured(self.s,skill) or load(r["payload"]).get("approved_scope",{}).get(skill)!=scope(self.s,skill):
                    stop(c,r,"failed","Connector unavailable");return True
                a=c.execute("SELECT * FROM approvals WHERE run_id=? AND step=?",(r["id"],idx)).fetchone()
                if not a:
                    c.execute("INSERT INTO approvals(id,tenant,run_id,step,requester,state,created) VALUES(?,?,?,?,?,'pending',?)",(uid(),r["tenant"],r["id"],idx,r["requester"],ts))
                    c.execute("UPDATE runs SET state='awaiting_approval',claim=NULL,lease=NULL WHERE id=?",(r["id"],))
                    audit(c,r["tenant"],"worker","approval.requested",r["id"],{"step":idx,"skill":skill});return True
                if a["state"]!="approved":stop(c,r,"rejected","Approval absent");return True
            claim=uid()
            c.execute("UPDATE runs SET state='running',claim=?,lease=?,attempts=attempts+1 WHERE id=?",(claim,ts+120,r["id"]))
            g=graph(c,r["tenant"],load(r["pins"]));p=load(r["payload"]);out=load(r["outputs"])
        def reserve(calls,tokens,cost):
            with self.db.tx(True) as c:
                a=c.execute("SELECT * FROM runs WHERE id=? AND claim=? AND state='running'",(r["id"],claim)).fetchone()
                if not a or a["deadline"]<=now() or a["lease"]<=now():raise BudgetStop("Claim/deadline expired")
                if a["calls_used"]+calls>a["max_calls"] or a["tokens_used"]+tokens>a["max_tokens"] or a["cost_used"]+cost>a["max_cost"]:raise BudgetStop("Execution budget exhausted")
                c.execute("UPDATE runs SET calls_used=calls_used+?,tokens_used=tokens_used+?,cost_used=cost_used+? WHERE id=?",(calls,tokens,cost,r["id"]))
                audit(c,r["tenant"],"worker","budget.reserved",r["id"],{"calls":calls,"tokens":tokens,"cost_micro":cost})
        start=now();failure=None
        try:result=execute(skill,g,p,out,self.s,reserve)
        except BudgetStop:failure="budget"
        except Missing:failure="terminal"
        except Exception:failure="retry"
        with self.db.tx(True) as c:
            a=c.execute("SELECT * FROM runs WHERE id=? AND claim=? AND state='running'",(r["id"],claim)).fetchone()
            if not a:return True
            elapsed=int((now()-start)*1000)
            c.execute("INSERT INTO traces VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(uid(),r["tenant"],r["id"],idx,a["attempts"],skill,failure or "ok",elapsed,a["tokens_used"]-r["tokens_used"],a["cost_used"]-r["cost_used"],dump({"reserved_calls":a["calls_used"]-r["calls_used"]}),now()))
            if a["deadline"]<=now():stop(c,r,"budget_stopped","Deadline exceeded");return True
            if failure=="budget":stop(c,r,"budget_stopped","Budget or provider usage limit");return True
            if failure=="terminal" or (failure and a["attempts"]>=3):stop(c,r,"failed","Step failed within bounded execution");return True
            if failure:
                c.execute("UPDATE runs SET state='queued',available=?,claim=NULL,lease=NULL,error='Retry scheduled' WHERE id=?",(now()+2**a["attempts"],r["id"]))
                audit(c,r["tenant"],"worker","step.retry",r["id"],{"skill":skill,"attempt":a["attempts"]});return True
            if "snapshot" in result:
                # Snapshot publication and cursor commit share a transaction.
                try:result={"skill":skill,"result":ingest(c,r["tenant"],"connector",result["snapshot"])}
                except (Conflict,ValueError):stop(c,r,"failed","Snapshot validation failed");return True
            out.append(result);done=idx+1==len(load(r["steps"]))
            needs=(skill=="evaluate" and not result["result"]["pass"]) or skill=="mcp_lookup"
            state=("needs_review" if needs else "completed") if done else "queued"
            c.execute("UPDATE runs SET state=?,cursor=?,outputs=?,attempts=0,available=?,finished=?,claim=NULL,lease=NULL,error=NULL WHERE id=?",(state,idx+1,dump(out),now(),now() if done else None,r["id"]))
            audit(c,r["tenant"],"worker","step.completed",r["id"],{"skill":skill,"state":state})
        return True
    def serve(self,stop_event):
        while not stop_event.is_set():
            try:worked=self.tick()
            except Exception:log.exception("Worker tick failed");worked=False
            if not worked:stop_event.wait(1)
