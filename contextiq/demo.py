import argparse,json,secrets
from pathlib import Path
from .config import Settings
from .db import DB
from .graph import ingest,latest
from .engine import enqueue
from .models import Run
def main():
    a=argparse.ArgumentParser();a.add_argument("action",choices=["credentials","seed"]);args=a.parse_args()
    if args.action=="credentials":
        path=Path(".env")
        if path.exists():raise SystemExit(".env already exists")
        tokens={secrets.token_urlsafe(32):{"tenant_id":"demo","sub":role,"role":role} for role in ["admin","operator","reviewer","viewer"]}
        path.touch(mode=0o600,exist_ok=False)
        path.write_text("AUTH_MODE=demo\nCONTEXTIQ_DB=data/contextiq.db\nDEMO_TOKENS_JSON='"+json.dumps(tokens,separators=(",",":"))+"'\n")
        print("Private local credentials (do not commit):")
        for token,p in tokens.items():print(p["role"]+": "+token)
        return
    s=Settings.from_env()
    if s.auth_mode!="demo":raise SystemExit("Only demo mode can seed")
    db=DB(s.db);db.init()
    with db.tx(True) as c:
        if latest(c,"demo"):print("Already seeded");return
        ingest(c,"demo","seed",json.loads(Path("examples/enterprise_snapshot.json").read_text()))
        for p in [Run(kind="discover",query="customer account"),Run(kind="impact",target="enterprise:crm"),Run(kind="document",query="billing")]:
            enqueue(c,s,"demo","admin",p,"demo:"+p.kind)
    print("Demo seeded. Start API and worker.")
if __name__=="__main__":main()
