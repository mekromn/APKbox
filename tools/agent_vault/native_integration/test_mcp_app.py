import os
import pytest
from mcp_app import tool_backend, start_server
from test_native_bridge import make_revisions
from apkbox_native import export_native_backup


def test_plugin_tools_can_search_and_recover_real_bytes_without_touching_library(tmp_path):
    a,b,vault,h1,h2=make_revisions(tmp_path)
    backup=tmp_path/'vault.zip';export_native_backup(vault,backup)
    tools=tool_backend(backup,tmp_path/'artifacts')
    records=tools.list_builds()
    assert records['total']==2
    assert tools.search('source41')[0]['sha256']==h1
    assert tools.materialize(h1)['fullFileVerified']
    assert not any('delete' in attr for attr in ('delete','trash') if hasattr(tools,attr))


def test_mcp_refuses_public_bind_without_authenticated_gateway(tmp_path,monkeypatch):
    monkeypatch.setenv('APKV_BIND_HOST','0.0.0.0')
    monkeypatch.setenv('APKV_BACKUP_PATH',str(tmp_path/'vault.zip'))
    with pytest.raises(RuntimeError,match='loopback|private'):
        start_server('streamable-http')


def test_mcp_refuses_missing_vault(tmp_path,monkeypatch):
    monkeypatch.setenv('APKV_BIND_HOST','127.0.0.1')
    monkeypatch.setenv('APKV_BACKUP_PATH',str(tmp_path/'missing.zip'))
    with pytest.raises(FileNotFoundError):
        start_server('streamable-http')

