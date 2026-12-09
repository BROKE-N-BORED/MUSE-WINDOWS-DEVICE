"""Noise XX session to the Muse VM — INTERFACE + HONEST STUB (v0.1).

Known from upstream AGENTS.md (see SPEC.md §5):
  wss://<noise_host>/v1/noise?vm_id=<vm_id>, header Authorization: Bearer
  <per-VM token from fetch_vms>. 401/403 on upgrade = fetch fresh VM
  credentials, do not retry the same bearer.
NOT yet ported: the exact Noise protocol name / prologue, the static-key
derivation from the device identity, and the service-envelope framing
inside the Noise transport live in upstream linux/src/musegadget/noise/,
which was summarised (module table) but not read line-by-line in this
session — GAP-1 in SPEC.md. Implementing a guessed Noise variant would
fail against the real VM and, worse, look like it might work. So v0.1
raises NotImplementedError here and the GUI reports 'paired, Noise link
not yet ported' instead of pretending to connect.
"""
from __future__ import annotations
from . import server_hosts

class NoiseNotPortedError(NotImplementedError):
    pass

def noise_url(noise_host_saved, vm_id):
    host = server_hosts.noise_host(noise_host_saved)
    return f"wss://{host}/v1/noise?vm_id={vm_id}"

class NoiseSession:
    def __init__(self, *, noise_host, vm_id, vm_auth_token, device, run_command):
        self.url = noise_url(noise_host, vm_id)
        self._vm_auth_token = vm_auth_token  # never logged
    async def run(self, stop):
        raise NoiseNotPortedError(
            "Noise transport not ported yet (SPEC.md GAP-1): pairing works, "
            "the post-pairing VM link does not connect in v0.1.")
