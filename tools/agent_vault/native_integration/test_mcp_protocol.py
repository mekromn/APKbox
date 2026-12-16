import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from test_native_bridge import make_revisions
from apkbox_native import export_native_backup


@pytest.mark.asyncio
async def test_real_mcp_client_can_search_and_inspect_apk(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    backup=tmp_path/"native.zip"
    export_native_backup(vault,backup)
    app=Path(__file__).with_name("mcp_app.py")
    params=StdioServerParameters(
        command=sys.executable,
        args=[str(app),"--transport","stdio"],
        env={**os.environ,
             "APKV_BACKUP_PATH":str(backup),
             "APKV_EXPORT_DIR":str(tmp_path/"exports"),
             "APKV_BIND_HOST":"127.0.0.1"}
    )
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            catalog=await session.list_tools()
            names={tool.name for tool in catalog.tools}
            assert {"search","fetch","list_builds","inspect_apk","read_apk_range",
                    "read_apk_entry","verify_apk","reconstruct_apk","vault_stats",
                    "apkbox_cleanup_review"} <= names
            results=await session.call_tool("search",{"query":"source41-backup"})
            assert not results.isError
            assert h1 in str(results.content)
            inspected=await session.call_tool("inspect_apk",{"sha256":h2})
            assert not inspected.isError
            assert "AndroidManifest.xml" in str(inspected.content)
            review=await session.call_tool("apkbox_cleanup_review",{"candidate":{
                "id":"source41","revision":0,"sha256":h1,"sizeBytes":a.stat().st_size,
                "name":a.name,"originalNames":[a.name],"originalIds":["source41"],
                "aliases":[],"originalLinks":[]}})
            assert not review.isError
            assert 'KEEP' in str(review.content)
            assert 'MISSING_ASSESSMENT' in str(review.content)
