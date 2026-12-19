from .graph import impact,retrieve,cycles
from .security import safe_text
from .connectors import salesforce,servicenow,mcp,model_draft
CATALOG={
 "inventory":"Summarize pinned system inventory and metadata",
 "retrieve":"Retrieve contextual evidence with snapshot references",
 "logic":"Identify declared rules and workflow indicators, not infer unsupported business logic",
 "impact":"Analyze reverse dependencies and evidence paths",
 "document":"Generate source-grounded technical documentation",
 "evaluate":"Validate output shape, evidence and task completeness",
 "sync_salesforce":"Read allowlisted Salesforce object descriptions",
 "sync_servicenow":"Read allowlisted ServiceNow dictionary fields",
 "mcp_lookup":"Call fixed read-only MCP metadata tool",
 "model_document":"Optional synthetic-only LLM documentation draft",
}
PLANS={"discover":["inventory","retrieve","logic","evaluate"],"impact":["impact","retrieve","document","evaluate"],"document":["retrieve","logic","document","evaluate"],"sync_salesforce":["sync_salesforce"],"sync_servicenow":["sync_servicenow"],"mcp_lookup":["mcp_lookup"]}
GATED={"sync_salesforce","sync_servicenow","mcp_lookup","model_document"}
def execute(skill,g,p,outputs,s,reserve):
    q=p.get("query") or p.get("target") or ""
    if skill=="inventory":
        count={}
        for a in g["nodes"].values():count[a["kind"]]=count.get(a["kind"],0)+1
        return {"skill":skill,"result":{"assets":len(g["nodes"]),"relationships":len(g["edges"]),"by_kind":count,"unresolved_edges":sum(not e["resolved"] for e in g["edges"]),"cyclic_residual":cycles(g)[:100]}}
    if skill=="retrieve":
        ev=retrieve(g,q) if q else [{"asset_id":a["id"],"snapshot_id":a["snapshot_id"],"version":a["version"],"name":a["name"],"excerpt":a["description"]} for a in list(g["nodes"].values())[:10]]
        return {"skill":skill,"result":{"sources":ev,"status":"evidence_found" if ev else "abstain"}}
    if skill=="logic":
        found=[]
        for a in g["nodes"].values():
            if a["rules"] or a["kind"] in {"rule","workflow"}:
                found.append({"asset_id":a["id"],"snapshot_id":a["snapshot_id"],"rules":a["rules"],"declared_description":a["description"],"status":"declared_metadata_only"})
        return {"skill":skill,"result":{"rules":found[:100],"truncated":len(found)>100,"note":"Rules are declarations, not verified runtime behavior."}}
    if skill=="impact":return {"skill":skill,"result":impact(g,p["target"])}
    if skill=="document":
        refs=[x for o in outputs if o["skill"]=="retrieve" for x in o["result"]["sources"]]
        affected=[o["result"] for o in outputs if o["skill"]=="impact"]
        ids=list(dict.fromkeys(([p["target"]] if p.get("target") in g["nodes"] else [])+[x["asset_id"] for x in refs]+[x["asset_id"] for z in affected for x in z["affected"]]))[:20]
        systems=[]
        for i in ids:
            a=g["nodes"][i]
            systems.append({"asset_id":i,"snapshot_id":a["snapshot_id"],"version":a["version"],"summary":a["description"],"field_count":len(a["fields"]),"declared_rules":a["rules"][:10],"dependencies":[e for e in g["edges"] if e["consumer"]==i][:20]})
        return {"skill":skill,"result":{"title":"Technical system brief","systems":systems,"impact_summary":[{"target":z["target"],"affected_count":z["affected_count"]} for z in affected],"unknowns":["Runtime behavior and ACLs require validation","Unresolved edges may hide impact"],"draft_only":True}}
    if skill=="evaluate":
        sources=[x for o in outputs if o["skill"]=="retrieve" for x in o["result"]["sources"]]
        docs=[a for o in outputs if o["skill"]=="document" for a in o["result"]["systems"]]
        matches=lambda x:x["asset_id"] in g["nodes"] and x["snapshot_id"]==g["nodes"][x["asset_id"]]["snapshot_id"]
        checks={"inventory_available":bool(g["nodes"]),"evidence_present":bool(sources) or (p["kind"]=="impact" and bool(docs)),
                "citation_ids_match":all(matches(x) for x in sources+docs),
                "task_outputs_present":all(bool(o.get("result")) for o in outputs),
                "documentation_present":p["kind"] not in {"document","impact"} or bool(docs)}
        if p["kind"]=="impact":checks["impact_target_valid"]=p["target"] in g["nodes"]
        if p.get("use_model"):checks["model_draft_requires_review"]=False # never auto-pass generated prose
        return {"skill":skill,"result":{"checks":checks,"pass":all(checks.values()),"note":"Structural checks only; semantic correctness requires expert review."}}
    if skill=="sync_salesforce":return {"skill":skill,"snapshot":salesforce(s,reserve)}
    if skill=="sync_servicenow":return {"skill":skill,"snapshot":servicenow(s,reserve)}
    if skill=="mcp_lookup":return {"skill":skill,"result":{"unverified_external_metadata":mcp(s,q,reserve),"note":"Not imported into approved graph; human verification required."}}
    if skill=="model_document":
        if g["classifications"]!=["synthetic"]:raise ValueError("Only fully synthetic context may be sent to LLM")
        docs=[o["result"] for o in outputs if o["skill"]=="document"]
        return {"skill":skill,"result":model_draft(s,docs,reserve)}
    raise ValueError("Unsupported skill")
