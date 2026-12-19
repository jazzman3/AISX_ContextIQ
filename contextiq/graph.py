from collections import defaultdict,deque,Counter
import re,math
from .db import *
from .security import safe_text
from .models import Snapshot
class Conflict(Exception):pass
class Missing(Exception):pass

def normalize(s):
    s=s.model_dump() if hasattr(s,"model_dump") else Snapshot.model_validate(s).model_dump()
    for a in s["assets"]:
        for k in ["name","owner","description"]:a[k]=safe_text(a[k])
        a["rules"]=sorted(safe_text(x) for x in a["rules"])
        for f in a["fields"]:
            f["type"]=safe_text(f["type"])
            f["references"]=sorted(set(f["references"]))
        a["fields"].sort(key=lambda x:x["name"])
    s["assets"].sort(key=lambda x:x["key"])
    for e in s["edges"]:e["evidence"]=safe_text(e["evidence"])
    s["edges"].sort(key=lambda e:(e["consumer"],e["dependency"],e["relation"]))
    return s
def diff(old,new):
    a={x["key"]:x for x in old.get("assets",[])};b={x["key"]:x for x in new["assets"]}
    ed=lambda x:{(i["consumer"],i["dependency"],i["relation"]):i for i in x.get("edges",[])}
    e,f=ed(old),ed(new)
    return {"added":sorted(b.keys()-a.keys()),"removed":sorted(a.keys()-b.keys()),"modified":sorted(k for k in a.keys()&b.keys() if a[k]!=b[k]),
            "edges_added":[list(k) for k in sorted(f.keys()-e.keys())],"edges_removed":[list(k) for k in sorted(e.keys()-f.keys())],
            "edges_modified":[list(k) for k in sorted(e.keys()&f.keys()) if e[k]!=f[k]],"classification_changed":old.get("classification")!=new["classification"]}
def latest(c,t):
    return rows(c,"""SELECT s.id,s.tenant,s.source,s.version,s.hash,s.classification,s.created FROM snapshots s
      JOIN (SELECT source,max(version) v FROM snapshots WHERE tenant=? GROUP BY source) l
      ON l.source=s.source AND l.v=s.version WHERE s.tenant=? ORDER BY s.source""",(t,t))
def ingest(c,t,actor,snapshot):
    s=normalize(snapshot);h=digest(s)
    prior=c.execute("SELECT * FROM snapshots WHERE tenant=? AND source=? ORDER BY version DESC LIMIT 1",(t,s["source"])).fetchone()
    if prior and prior["hash"]==h:return {"id":prior["id"],"version":prior["version"],"changed":False}
    if not prior and len(latest(c,t))>=12:raise Conflict("Source limit reached (12)")
    version=prior["version"]+1 if prior else 1;i=uid()
    changes=diff(load(prior["content"]) if prior else {},s)
    c.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?)",(i,t,s["source"],version,dump(s),h,s["classification"],now(),actor))
    c.execute("INSERT INTO changes VALUES(?,?,?,?,?,?)",(uid(),t,s["source"],i,dump(changes),now()))
    audit(c,t,actor,"snapshot.imported",i,{"source":s["source"],"version":version,"assets":len(s["assets"]),"edges":len(s["edges"])})
    return {"id":i,"version":version,"changed":True,"diff":changes}
def graph(c,t,pins=None):
    chosen=latest(c,t) if pins is None else [{"id":i} for i in pins]
    nodes={};edges=[];classes=set()
    for ref in chosen:
        r=c.execute("SELECT * FROM snapshots WHERE tenant=? AND id=?",(t,ref["id"])).fetchone()
        if not r:raise Missing("Snapshot unavailable")
        s=load(r["content"]);classes.add(s["classification"])
        for a in s["assets"]:
            key=s["source"]+":"+a["key"]
            nodes[key]={**a,"id":key,"source":s["source"],"snapshot_id":r["id"],"version":r["version"],"classification":s["classification"]}
        for e in s["edges"]:edges.append({**e,"snapshot_id":r["id"],"version":r["version"]})
    for e in edges:e["resolved"]=e["dependency"] in nodes
    return {"nodes":nodes,"edges":edges,"classifications":sorted(classes),"pins":[x["id"] for x in chosen]}
def impact(g,target):
    if target not in g["nodes"]:raise Missing("Target asset not found in pinned graph")
    rev=defaultdict(list)
    for e in g["edges"]:
        if e["resolved"]:rev[e["dependency"]].append(e)
    seen={target};q=deque([(target,[])]);results=[]
    while q:
        n,path=q.popleft()
        for e in sorted(rev[n],key=lambda x:x["consumer"]):
            a=e["consumer"]
            if a in seen:continue
            seen.add(a);p=[e]+path
            results.append({"asset_id":a,"name":g["nodes"][a]["name"],"criticality":g["nodes"][a]["criticality"],"hops":len(p),"path":p})
            q.append((a,p))
    # Bound output; compute entire reachable count; report truncation.
    return {"target":target,"affected_count":len(results),"high_critical_count":sum(x["criticality"] in {"high","critical"} for x in results),
            "affected":results[:100],"truncated":len(results)>100,"unresolved_edges":sum(not x["resolved"] for x in g["edges"]),
            "caveat":"Known reverse dependencies only; missing metadata and dynamic/runtime calls can hide impacts."}
def retrieve(g,query,limit=10):
    q=set(re.findall(r"[a-z0-9_]{2,}",query.lower()))
    if not q:return []
    tok=[]
    for id,a in g["nodes"].items():
        text=" ".join([id,a["name"],a["description"],a["owner"]," ".join(a["rules"])," ".join(f["name"]+" "+f["type"] for f in a["fields"])])
        tok.append((a,Counter(re.findall(r"[a-z0-9_]{2,}",text.lower()))))
    df={w:sum(w in c for _,c in tok) for w in q};n=len(tok)
    scored=[]
    for a,c in tok:
        score=sum(math.log(1+(n-df[w]+.5)/(df[w]+.5))*c[w]/(1+c[w]) for w in q if c[w])
        if score:scored.append({"asset_id":a["id"],"snapshot_id":a["snapshot_id"],"version":a["version"],"name":a["name"],"excerpt":(a["description"]+" "+" ".join(a["rules"]))[:500],"score":round(score,4)})
    return sorted(scored,key=lambda a:(-a["score"],a["asset_id"]))[:limit]
def cycles(g):
    # Kahn's algorithm; residual nodes may include nodes downstream of actual cycles.
    d=Counter({k:0 for k in g["nodes"]});adj=defaultdict(list)
    for e in g["edges"]:
        if e["resolved"]:d[e["dependency"]]+=1;adj[e["consumer"]].append(e["dependency"])
    q=deque(k for k,v in d.items() if v==0)
    while q:
        for v in adj[q.popleft()]:
            d[v]-=1
            if d[v]==0:q.append(v)
    return sorted(k for k,v in d.items() if v>0)
