import tempfile,unittest,json,time
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from fastapi.testclient import TestClient
from contextiq.app import create_app
from contextiq.config import Settings
from contextiq.engine import Engine
from contextiq.graph import graph,impact
from contextiq.db import load
from contextiq.connectors import salesforce,servicenow,ConnectorFailure
class TestSystem(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.tokens={x:x+"x"*32 for x in ["admin","reviewer","operator","viewer","other"]}
        tokens={token:{"tenant_id":"B" if role=="other" else "A","sub":role,"role":"admin" if role=="other" else role} for role,token in self.tokens.items()}
        self.s=Settings(db=str(Path(self.tmp.name)/"test.db"),auth_mode="demo",tokens_json=json.dumps(tokens),integration_tenant="A",sf_url="https://sf.example",sf_token="test",sf_objects="Account,Contact",sn_url="https://sn.example",sn_token="test",sn_tables="incident",mcp_url="https://mcp.example",mcp_token="test",llm_url="https://llm.example/chat",llm_key="test",llm_model="test",input_micro_per_token=1,output_micro_per_token=2)
        self.app=create_app(self.s);self.client=TestClient(self.app);self.db=self.app.state.db;self.engine=Engine(self.db,self.s)
        self.fixture=json.loads(Path("examples/enterprise_snapshot.json").read_text())
    def tearDown(self):self.client.close();self.tmp.cleanup()
    def req(self,m,p,body=None,role="admin",key="test-key-0001"):
        return self.client.request(m,"/api/"+p,json=body,headers={"Authorization":"Bearer "+self.tokens[role],"Idempotency-Key":key})
    def ingest(self,d=None,role="admin"):
        r=self.req("POST","snapshots",d or self.fixture,role);self.assertEqual(r.status_code,201,r.text);return r.json()
    def launch(self,body,role="admin",key="test-key-0001"):
        r=self.req("POST","runs",body,role,key);self.assertEqual(r.status_code,202,r.text);return r.json()["id"]
    def detail(self,i):return self.req("GET","runs/"+i).json()
    def drain(self):
        for _ in range(50):
            if not self.engine.tick():return
        self.fail("Failed to drain")
    def approve(self,yes=True,role="reviewer"):
        a=self.req("GET","approvals").json()[0]["id"]
        return self.req("POST","approvals/"+a,{"approve":yes,"note":"verified synthetic scope"},role)
    def test_auth(self):self.assertEqual(self.client.get("/api/me").status_code,401)
    def test_viewer_can_read_not_import(self):
        self.assertEqual(self.req("GET","graph",role="viewer").status_code,200)
        self.assertEqual(self.req("POST","snapshots",self.fixture,"viewer").status_code,403)
    def test_snapshot_idempotent_and_diff(self):
        a=self.ingest();b=self.ingest();self.assertEqual(a["id"],b["id"]);self.assertFalse(b["changed"])
        self.fixture["assets"][0]["description"]="Revised";c=self.ingest();self.assertEqual(c["version"],2);self.assertEqual(c["diff"]["modified"],["crm"])
    def test_diff_removal(self):
        self.ingest();self.fixture["assets"]=[a for a in self.fixture["assets"] if a["key"]!="legacy"];self.fixture["edges"]=[e for e in self.fixture["edges"] if e["consumer"]!="enterprise:legacy"]
        x=self.ingest();self.assertEqual(x["diff"]["removed"],["legacy"]);self.assertEqual(len(x["diff"]["edges_removed"]),2)
    def test_duplicate_consumer_validation(self):
        self.fixture["edges"][0]["consumer"]="other:foo";self.assertEqual(self.req("POST","snapshots",self.fixture).status_code,422)
    def test_tenant_isolation(self):
        a=self.ingest();self.assertEqual(self.req("GET","snapshots/"+a["id"],role="other").status_code,404)
        self.assertEqual(self.req("GET","graph",role="other").json()["nodes"],[])
        rid=self.launch({"kind":"discover"});self.assertEqual(self.req("GET","runs/"+rid,role="other").status_code,404)
    def test_impact_traversal(self):
        self.ingest();r=self.launch({"kind":"impact","target":"enterprise:crm"});self.drain()
        d=self.detail(r);self.assertEqual(d["state"],"completed")
        result=d["outputs"][0]["result"];self.assertEqual(result["affected_count"],6)
        self.assertEqual(next(x for x in result["affected"] if x["asset_id"]=="enterprise:reporting")["hops"],3)
    def test_pinned_snapshot(self):
        a=self.ingest();r=self.launch({"kind":"document","query":"customer"});self.fixture["assets"][0]["description"]="New description";self.ingest();self.drain()
        d=self.detail(r);self.assertEqual(d["pins"],[a["id"]]);self.assertTrue(all(x["snapshot_id"]==a["id"] for x in d["outputs"][0]["result"]["sources"]))
    def test_no_evidence_abstains(self):
        self.ingest();r=self.launch({"kind":"document","query":"nonexistentzz"});self.drain();self.assertEqual(self.detail(r)["state"],"needs_review")
    def test_empty_inventory(self):
        r=self.launch({"kind":"discover"});self.drain();self.assertEqual(self.detail(r)["state"],"needs_review")
    def test_idempotent_run(self):
        a=self.launch({"kind":"discover"});b=self.launch({"kind":"discover"});self.assertEqual(a,b)
        self.assertEqual(self.req("POST","runs",{"kind":"document"}).status_code,409)
    def test_connector_roles_scope(self):
        self.assertEqual(self.req("POST","runs",{"kind":"sync_salesforce"},"operator").status_code,403)
        self.assertEqual(self.req("POST","runs",{"kind":"sync_salesforce"},"other").status_code,409)
    def test_approval_and_sync(self):
        r=self.launch({"kind":"sync_salesforce","max_calls":2});self.drain();self.assertEqual(self.detail(r)["state"],"awaiting_approval")
        self.assertEqual(self.approve(role="admin").status_code,409);self.assertEqual(self.approve(role="other").status_code,404)
        self.assertEqual(self.approve().status_code,200)
        def sf(url,token,params=None):
            name=url.rstrip("/").split("/")[-2]
            return {"name":name,"label":name,"fields":[{"name":"Id","type":"id","nillable":False}]}
        with patch("contextiq.connectors.get_json",side_effect=sf):self.drain()
        self.assertEqual(self.detail(r)["state"],"completed");self.assertEqual(self.detail(r)["calls_used"],2)
        self.assertEqual(len(self.req("GET","graph").json()["nodes"]),2)
    def test_no_partial_snapshot_budget(self):
        r=self.launch({"kind":"sync_salesforce","max_calls":1});self.drain();self.approve()
        with patch("contextiq.connectors.get_json",return_value={"name":"Account","fields":[{"name":"Id","type":"id"}]}):self.drain()
        self.assertEqual(self.detail(r)["state"],"budget_stopped")
        self.assertEqual(self.req("GET","snapshots").json(),[])
    def test_approved_scope_change_stops_execution(self):
        r=self.launch({"kind":"sync_salesforce"});self.drain();self.approve()
        self.engine=Engine(self.db,replace(self.s,sf_objects="Account"))
        self.drain();self.assertEqual(self.detail(r)["state"],"failed")
    def test_reject(self):
        r=self.launch({"kind":"sync_servicenow"});self.drain();self.approve(False);self.drain()
        self.assertEqual(self.detail(r)["state"],"rejected")
    def test_servicenow_metadata(self):
        r=self.launch({"kind":"sync_servicenow"});self.drain();self.approve()
        with patch("contextiq.connectors.get_json",return_value={"result":[{"name":"incident","element":"caller","internal_type":"reference","reference":"sys_user","mandatory":"true"}]}):self.drain()
        self.assertEqual(self.detail(r)["state"],"completed")
        self.assertEqual(self.req("GET","graph").json()["edges"][0]["dependency"],"servicenow:sys_user")
    def test_empty_servicenow_no_snapshot(self):
        r=self.launch({"kind":"sync_servicenow","max_calls":5});self.drain();self.approve()
        with patch("contextiq.connectors.get_json",return_value={"result":[]}):
            for _ in range(3):
                self.engine.tick()
                with self.db.tx(True) as c:c.execute("UPDATE runs SET available=0 WHERE id=?",(r,))
        self.assertEqual(self.detail(r)["state"],"failed");self.assertEqual(self.req("GET","snapshots").json(),[])
    def test_deadline(self):
        r=self.launch({"kind":"discover"});with_db=self.db
        with with_db.tx(True) as c:c.execute("UPDATE runs SET deadline=0 WHERE id=?",(r,))
        self.drain();self.assertEqual(self.detail(r)["state"],"budget_stopped")
    def test_recovery(self):
        self.ingest();r=self.launch({"kind":"discover"})
        with self.db.tx(True) as c:c.execute("UPDATE runs SET state='running',claim='crash',lease=0,attempts=1 WHERE id=?",(r,))
        self.drain();self.assertEqual(self.detail(r)["state"],"completed")
    def test_cancel(self):
        r=self.launch({"kind":"sync_salesforce"});self.drain()
        self.assertEqual(self.req("POST","runs/"+r+"/cancel").status_code,200)
        self.assertEqual(self.detail(r)["state"],"cancelled")
        self.assertEqual(self.req("GET","approvals").json()[0]["state"],"cancelled")
    def test_scheduler(self):
        x=self.req("POST","schedules",{"connector":"salesforce","interval_seconds":300});self.assertEqual(x.status_code,201)
        with self.db.tx(True) as c:c.execute("UPDATE schedules SET next_run=0")
        self.drain();self.assertEqual(self.req("GET","runs").json()[0]["state"],"awaiting_approval")
    def test_audit_tamper(self):
        self.ingest();self.assertTrue(self.req("GET","audit").json()["valid"])
        with self.db.tx(True) as c:c.execute("UPDATE audit SET detail='broken'")
        self.assertFalse(self.req("GET","audit").json()["valid"])
    def test_feedback(self):
        self.ingest();r=self.launch({"kind":"discover"});self.drain();self.req("POST","runs/"+r+"/feedback",{"rating":4,"note":"OK"})
        self.assertEqual(self.req("GET","dashboard").json()["feedback"]["average"],4)
    def test_mask_on_import(self):
        self.fixture["assets"][0]["description"]="email test@example.com"
        a=self.ingest();self.assertNotIn("test@example.com",self.req("GET","snapshots/"+a["id"]).text)
    def test_reserved_source(self):
        self.fixture["source"]="salesforce";self.fixture["edges"]=[]
        self.assertEqual(self.req("POST","snapshots",self.fixture).status_code,409)
    def test_mcp_classification_and_redaction(self):
        self.assertEqual(self.req("POST","runs",{"kind":"mcp_lookup","query":"test"}).status_code,422)
        self.assertEqual(self.req("POST","runs",{"kind":"mcp_lookup","query":"test@example.com","external_query_classification":"synthetic"}).status_code,409)
    def test_model_internal_block(self):
        self.fixture["classification"]="internal";self.ingest()
        self.assertEqual(self.req("POST","runs",{"kind":"document","use_model":True}).status_code,409)
    def test_mcp_mocked(self):
        r=self.launch({"kind":"mcp_lookup","query":"fictional service","external_query_classification":"synthetic"});self.drain();self.approve()
        async def result(s,q):return "fixture"
        with patch("contextiq.connectors.lookup",side_effect=result):self.drain()
        self.assertEqual(self.detail(r)["state"],"needs_review");self.assertEqual(self.detail(r)["calls_used"],1)
    def test_security_headers_and_limit(self):
        self.assertIn("default-src 'self'",self.client.get("/").headers["Content-Security-Policy"])
        self.assertEqual(self.client.post("/api/snapshots",content=b"x"*2000001).status_code,413)
if __name__=="__main__":unittest.main()
