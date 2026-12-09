"""Allowed server hosts — port of upstream server_hosts.py.
Pairing names the servers; the client accepts ONLY these, exactly."""
from __future__ import annotations
import os
API_URLS = ("https://api.muse.ai", "https://hatch-api.meta.ai")
NOISE_HOST = "hatch.metaaivm.com"
NOISE_HOSTS = (NOISE_HOST,)
def _custom(): return os.environ.get("MUSEGADGET_CUSTOM_SERVER_HOSTS") == "1"
def _listed(value, allowed):
    if not value: return True
    if not isinstance(value, str): return False
    return _custom() or value in allowed
def api_allowed(url): return _listed(url, API_URLS)
def noise_allowed(host): return _listed(host, NOISE_HOSTS)
def noise_host(saved):
    return saved if noise_allowed(saved) and isinstance(saved, str) and saved else NOISE_HOST
