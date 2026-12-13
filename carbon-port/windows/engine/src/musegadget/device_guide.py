# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""``device.guide``: the device's usage guide, in Markdown."""

from __future__ import annotations

import functools
import re
from importlib import resources

from musegadget import _platform

COMMAND = "device.guide"
MAX_BYTES = 4096
SPEC = {
    "description": "This device's usage guide (Markdown): what it is, its controls and limits.",
    "required": {},
    "optional": {},
}
_LEADING_COMMENT = re.compile(r"\A<!--.*?-->\n*", re.S)


@functools.lru_cache(maxsize=1)
def default_guide() -> str:
    """The Linux client's own guide, from ``data/guide.md`` without its license header."""
    if _platform.IS_WINDOWS:
        return check(_WINDOWS_GUIDE)
    text = resources.files("musegadget").joinpath("data/guide.md").read_text(encoding="utf-8")
    return check(_LEADING_COMMENT.sub("", text, count=1))


# The bundled guide.md describes the Linux client (bash, sudo, apt); serving
# it from Windows would mislead Muse about every command. Same facts, true here.
_WINDOWS_GUIDE = """# Windows gadget

This device is a Windows computer running a Windows port of the Muse Gadget
SDK client, `musegadget`. It pairs with the Muse app over Bluetooth and keeps
an encrypted Link session with Muse over the computer's own network
connection. Muse uses it only through the commands it lists; each command's
description says what it does and returns.

## Using it

- Commands run in Windows PowerShell (no profile, non-interactive), as the
  Windows account signed in on this computer, with no terminal. There is no
  bash, sudo or apt; use PowerShell syntax and Windows paths.
- Nothing can answer a prompt: use non-interactive flags, and start long work
  in the background with its output in a file to read later.
- The account has only its own permissions; there is no elevation.
- Installing or removing software, editing system files and rebooting change
  the owner's computer and are hard to undo.

## Limits

- Up to four commands run at once.
- Commands work only while the service is running and connected. Restarting
  the service ends any command still running.
- Bluetooth setup is open only while pairing runs on the device. Windows
  controls the advertised Bluetooth name.
- Terminal chat, wake word and bundled voice/video are not available in this
  build.
"""


def check(guide: str) -> str:
    """``guide``, or ``ValueError`` if it is empty or over ``MAX_BYTES`` of UTF-8."""
    size = len(guide.encode("utf-8")) if isinstance(guide, str) else 0
    if not 0 < size <= MAX_BYTES:
        raise ValueError(f"device guide is {size} bytes; it must be 1 to {MAX_BYTES}")
    return guide


def payload(guide: str) -> dict:
    return {"format": "markdown", "guide": guide}
