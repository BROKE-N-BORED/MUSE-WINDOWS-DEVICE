"""Muse Gadget for Windows — GUI (double-click entry point, no terminal).

Run: double-click "Muse Gadget for Windows.bat" (installed) or this .pyw.
Everything is clickable: paste Fauve's SDK token, click Pair, then pair
from HER Muse app (Settings > Devices > Developer mode / Allow community
devices > + Add Device) while the 10-minute window is open.
"""
import os, sys, threading, tkinter as tk
from tkinter import messagebox, ttk

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from muse_gadget_win import __version__, config, identity
from muse_gadget_win.ble_bridge import BleHelperTransport
from muse_gadget_win import pair_flow

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Muse Gadget for Windows  v{__version__}")
        self.geometry("560x520"); self.minsize(480, 440)
        ttk.Label(self, wraplength=520, justify="left", text=(
            "WHOSE MUSE: This laptop pairs ONLY to the Muse account that created "
            "the SDK token pasted below. Use a token from THIS laptop owner's own "
            "gadgets.muse.ai account (Fauve's) — never someone else's token, or this "
            "laptop will pair to their Muse instead. Downloading this program from "
            "GitHub does not link this laptop to anyone's Muse or GitHub account; "
            "the token you paste is the only thing that decides whose Muse it pairs to.\n\n"
            "WARNING: pairing this laptop gives Muse the SAME access as the Windows "
            "account signed in here — it can run commands and read/write files as that "
            "account. If this account is an administrator, Muse gets administrator "
            "access too. Only pair it with a Muse account you trust, on a network "
            "you trust. Community pairing cannot stop an active man-in-the-middle; "
            "pair at home, not on public Wi-Fi.")).pack(fill="x", padx=12, pady=(12, 6))
        ident = identity.load_or_create()
        self.info = ttk.Label(self, text=f"Device name:  {ident.ble_name}\nNode ID:  {ident.node_id}\n"
                                         f"Paired:  {'yes' if config.load_json(config.PAIRING_FILE) else 'no'}")
        self.info.pack(fill="x", padx=12, pady=6)
        ttk.Label(self, wraplength=520, justify="left", text="SDK token — from the laptop owner's OWN Muse account at gadgets.muse.ai > Account > SDK tokens. This pairs to the Muse account that created the SDK token you paste. Paste here; it stays on this laptop:").pack(fill="x", padx=12)
        self.token = ttk.Entry(self, show="•", width=60)
        self.token.pack(fill="x", padx=12, pady=4)
        ttk.Button(self, text="Save token on this laptop", command=self.save_token).pack(padx=12, anchor="w")
        self.pair_btn = ttk.Button(self, text="Pair — open the 10-minute pairing window", command=self.start_pair)
        self.pair_btn.pack(fill="x", padx=12, pady=10)
        ttk.Label(self, wraplength=520, justify="left", text=(
            "Then, on the phone with the Muse app: turn on Settings > Devices > "
            "Developer mode (Allow community devices), tap + Add Device, and choose "
            "the device name above.")).pack(fill="x", padx=12)
        self.log = tk.Text(self, height=12, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=12, pady=10)
        self.say("Ready. Note: BLE pairing is being tested on this laptop for the first time — the log here will say plainly whether it worked.")
        self.say("After pairing, the always-on Muse link (Noise) is not ported yet — see README. The app will show this honestly, not pretend.")

    def say(self, text):
        self.log.configure(state="normal"); self.log.insert("end", text + "\n")
        self.log.see("end"); self.log.configure(state="disabled")

    def save_token(self):
        try:
            config.save_sdk_token(self.token.get().strip())
            self.say("Token saved on this laptop (it is never shown again).")
        except ValueError as exc:
            messagebox.showerror("Token problem", str(exc))

    def start_pair(self):
        if self.token.get().strip():
            self.save_token()
        self.pair_btn.configure(state="disabled")
        def factory(name, on_write, on_disconnect):
            t = BleHelperTransport(name, on_write, on_disconnect,
                                   on_event=lambda e: self.after(0, self.say, f"Bluetooth: {e}"))
            return t
        def work():
            try:
                result = pair_flow.pair(transport_factory=factory,
                    on_open=lambda w: self.after(0, self.say,
                        f"Pairing is OPEN for {w.timeout_s // 60} minutes — find {w.ble_name} in the Muse app now."))
                self.after(0, self.say, f"Pairing finished: {result.outcome.value}"
                           + (f" ({result.sdk_token_problem})" if result.sdk_token_problem else ""))
            except Exception as exc:
                self.after(0, self.say, f"Pairing could not start: {type(exc).__name__}: {exc}")
            finally:
                self.after(0, lambda: self.pair_btn.configure(state="normal"))
        threading.Thread(target=work, daemon=True).start()

if __name__ == "__main__":
    App().mainloop()
