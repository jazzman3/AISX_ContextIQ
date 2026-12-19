import asyncio,sys,time,unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import jwt,httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from contextiq.config import Settings
from contextiq.security import Auth
from contextiq.connectors import model_draft,BudgetStop
class Integrations(unittest.TestCase):
    def test_oidc_signature_and_claims(self):
        s=Settings(db=tempfile.mktemp(),auth_mode="oidc",issuer="https://id.example",audience="contextiq",jwks_url="https://id.example/jwks")
        auth=Auth(s);key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        c={"iss":s.issuer,"aud":s.audience,"sub":"operator","tenant_id":"A","role":"operator","iat":int(time.time()),"exp":int(time.time())+30}
        with patch.object(auth.keys,"get_signing_key_from_jwt",return_value=SimpleNamespace(key=key.public_key())):
            self.assertEqual(auth.verify(jwt.encode(c,key,algorithm="RS256")).tenant,"A")
            for invalid in [{"aud":"other"},{"iss":"https://other.example"},{"exp":0},{"role":"superadmin"}]:
                with self.assertRaises(HTTPException):auth.verify(jwt.encode({**c,**invalid},key,algorithm="RS256"))
    def test_mcp_stdio(self):
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        async def run():
            params=StdioServerParameters(command=sys.executable,args=[str(Path("examples/mcp_demo_server.py").resolve())])
            async with stdio_client(params) as (r,w):
                async with ClientSession(r,w) as session:
                    await session.initialize()
                    self.assertEqual([x.name for x in (await session.list_tools()).tools],["lookup_system_metadata"])
                    x=await session.call_tool("lookup_system_metadata",{"query":"order"});self.assertFalse(x.isError)
                    self.assertIn("fixture:service",str(x.content))
        asyncio.run(asyncio.wait_for(run(),15))
    def test_model_reserves_and_reports(self):
        s=SimpleNamespace(llm_url="https://provider.example/chat",llm_key="fixture",llm_model="fixture",input_micro_per_token=2,output_micro_per_token=3)
        data={"choices":[{"message":{"content":"Draft referencing fixture:service"}}],"usage":{"prompt_tokens":25,"completion_tokens":10}}
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json=data))
        real=httpx.Client;calls=[]
        with patch("contextiq.connectors.httpx.Client",side_effect=lambda **kw:real(transport=transport,**kw)):
            r=model_draft(s,[{"asset_id":"fixture:service"}],lambda *x:calls.append(x))
        self.assertEqual(r["reported_tokens"],35);self.assertEqual(r["estimated_cost_micro"],80);self.assertEqual(calls[0][0],1)
    def test_model_budget_prevents_call(self):
        s=SimpleNamespace(llm_url="https://provider.example/chat",llm_key="fixture",llm_model="fixture",input_micro_per_token=2,output_micro_per_token=3)
        def reject(*_):raise BudgetStop("budget")
        with patch("contextiq.connectors.httpx.Client") as client:
            with self.assertRaises(BudgetStop):model_draft(s,[],reject)
            client.assert_not_called()
