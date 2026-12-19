"""Stdio fixture only; not an internet-facing service."""
from mcp.server.fastmcp import FastMCP
mcp=FastMCP("contextiq-synthetic")
@mcp.tool()
def lookup_system_metadata(query:str)->dict:
    """Return fictional asset metadata without changing systems."""
    return {"asset_id":"fixture:service","description":"Synthetic order service","query_length":len(query)}
if __name__=="__main__":mcp.run(transport="stdio")
