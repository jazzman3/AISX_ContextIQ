import os,re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
def https(url):
    p=urlparse(url)
    return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password and not p.fragment and not p.query
@dataclass(frozen=True)
class Settings:
    db:str="data/contextiq.db"
    auth_mode:str="oidc"
    tokens_json:str=""
    issuer:str=""
    audience:str=""
    jwks_url:str=""
    integration_tenant:str=""
    sf_url:str=""
    sf_token:str=""
    sf_version:str="v61.0"
    sf_objects:str=""
    sn_url:str=""
    sn_token:str=""
    sn_tables:str=""
    mcp_url:str=""
    mcp_token:str=""
    llm_url:str=""
    llm_key:str=""
    llm_model:str=""
    input_micro_per_token:int=0
    output_micro_per_token:int=0
    @classmethod
    def from_env(cls):
        e=os.getenv
        s=cls(e("CONTEXTIQ_DB","data/contextiq.db"),e("AUTH_MODE","oidc"),e("DEMO_TOKENS_JSON",""),e("OIDC_ISSUER",""),e("OIDC_AUDIENCE",""),e("OIDC_JWKS_URL",""),
          e("INTEGRATION_TENANT",""),e("SF_URL",""),e("SF_TOKEN",""),e("SF_VERSION","v61.0"),e("SF_OBJECTS",""),e("SN_URL",""),e("SN_TOKEN",""),e("SN_TABLES",""),e("MCP_URL",""),e("MCP_TOKEN",""),e("LLM_URL",""),e("LLM_API_KEY",""),e("LLM_MODEL",""),int(e("LLM_INPUT_MICRO_PER_TOKEN","0")),int(e("LLM_OUTPUT_MICRO_PER_TOKEN","0")))
        s.validate();return s
    def validate(self):
        if self.auth_mode not in {"demo","oidc"}:raise ValueError("Invalid auth mode")
        if self.auth_mode=="demo" and not self.tokens_json:raise ValueError("Explicit demo credentials required")
        if self.auth_mode=="oidc" and not (https(self.issuer) and https(self.jwks_url) and self.audience):raise ValueError("HTTPS OIDC configuration required")
        if self.sf_url or self.sn_url or self.mcp_url or self.llm_url:
            if not self.integration_tenant:raise ValueError("Integration tenant must be specified")
        for url,token in [(self.sf_url,self.sf_token),(self.sn_url,self.sn_token),(self.mcp_url,self.mcp_token),(self.llm_url,self.llm_key)]:
            if url and (not https(url) or not token):raise ValueError("HTTPS endpoint and token required")
        for url in [self.sf_url,self.sn_url]:
            if url and (urlparse(url).path not in {"","/"} or urlparse(url).query):raise ValueError("Connector URL must be an origin")
        if not re.fullmatch(r"v\d{2,3}\.0",self.sf_version):raise ValueError("Invalid Salesforce API version")
        for cfg,url in [(self.sf_objects,self.sf_url),(self.sn_tables,self.sn_url)]:
            if url and not (1<=len(names(cfg))<=10):raise ValueError("Configure 1-10 allowlisted objects/tables")
        if self.llm_url and (not self.llm_model or min(self.input_micro_per_token,self.output_micro_per_token)<=0):raise ValueError("LLM model and positive configured per-token prices required")
        Path(self.db).parent.mkdir(parents=True,exist_ok=True)
def names(cfg):
    vals=sorted(set(x.strip() for x in cfg.split(",") if x.strip()))
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}",x) for x in vals):raise ValueError("Invalid object/table allowlist")
    return vals
