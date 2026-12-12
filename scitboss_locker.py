"""
SCIT-BOSS ULTIMATE FILE & FOLDER LOCKER  —  v4.0
DEVELOP BY: SHAWN CHOWDHURY
WWW.SOFTKEYBAZAR.COM | WWW.SCITBOSS.COM | WWW.CRACKYBAY.COM
WhatsApp: 01811905093

"""
import os, sys, json, hmac, hashlib, secrets, base64, shutil, threading, queue
import time, traceback, zipfile, string, uuid
from datetime import datetime
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, scrolledtext
except Exception as e:
    print("Tkinter required:", e); sys.exit(1)

# ============================================================
# ⚠️ CONFIG — MUST MATCH license_generator.py ⚠️
# ============================================================
LICENSE_SECRET = b"SCITBOSS-LICENSE-SECRET-v4-CHANGE-THIS-KEY-NOW-32B!"
ADMIN_KEY_PLAIN = "SCITBOSS-ADMIN-2024-CHANGE-ME"
WHATSAPP_NUMBER = "01811905093"
BUY_URL         = "https://wa.me/01811905093"
# ============================================================

APP_NAME    = "SCIT-BOSS Ultimate Locker"
APP_VERSION = "4.0.0"
KDF_ITERS   = 600_000
SALT_LEN    = 32
NONCE_LEN   = 32
KEY_LEN     = 32
CHUNK       = 1024 * 1024
MAGIC       = b"SCITBOSS1"
EXT         = ".scitboss"

APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "SCITBOSS_Locker"
APP_DIR.mkdir(parents=True, exist_ok=True)
META_FILE    = APP_DIR / "metadata.json"
LICENSE_FILE = APP_DIR / "license.scitlic"
VAULT_DIR    = APP_DIR / "vault"
VAULT_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE     = APP_DIR / "activity.log"

PROTECTED_SYSTEM = [
    Path(os.environ.get("SystemRoot", "C:\\Windows")),
    Path("C:\\Program Files"), Path("C:\\Program Files (x86)"),
    Path("C:\\ProgramData"),
]

# ============================================================
# THEMES
# ============================================================
THEMES = {
    "dark":  {"bg":"#0b0f1a","bg2":"#141a2e","bg3":"#1e2642","fg":"#e8eefc",
              "muted":"#8fa1c7","accent":"#5b8def","accent2":"#f7b731",
              "ok":"#20c997","warn":"#ff9f43","err":"#ff5c5c","card":"#141a2e",
              "border":"#263252","side1":"#0b0f1a","side2":"#1e2642","side3":"#2a3560",
              "purple":"#9b59b6"},
    "light": {"bg":"#f4f7fc","bg2":"#ffffff","bg3":"#e8eefc","fg":"#101828",
              "muted":"#667085","accent":"#2d7ff9","accent2":"#f59f00",
              "ok":"#12b886","warn":"#f76707","err":"#e03131","card":"#ffffff",
              "border":"#d0d7e2","side1":"#0b0f1a","side2":"#1e2642","side3":"#2a3560",
              "purple":"#9b59b6"},
}
COLORS = THEMES["dark"]

# ============================================================
# LICENSE (machine-bound, 1-line)
# ============================================================
def machine_id() -> str:
    parts = [
        str(uuid.getnode()),
        os.environ.get("COMPUTERNAME", ""),
        os.environ.get("USERNAME", ""),
        os.environ.get("PROCESSOR_IDENTIFIER", ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8","replace")).hexdigest()[:24].upper()

def _sign(payload: bytes) -> bytes:
    return hmac.new(LICENSE_SECRET, payload, hashlib.sha256).digest()

def parse_license(key: str) -> dict:
    """1-line key format: SCIT<b64url(json)>.<b64url(mac)>  (no wraps, no spaces)"""
    k = key.strip().replace("\n","").replace("\r","").replace(" ","")
    if not k.startswith("SCIT"): raise ValueError("Invalid license format")
    body = k[4:]
    if "." not in body: raise ValueError("Missing signature")
    p_b64, m_b64 = body.split(".", 1)
    payload = base64.urlsafe_b64decode(p_b64 + "=" * (-len(p_b64) % 4))
    mac     = base64.urlsafe_b64decode(m_b64 + "=" * (-len(m_b64) % 4))
    if not hmac.compare_digest(_sign(payload), mac):
        raise ValueError("Invalid signature (tampered or wrong secret)")
    return json.loads(payload.decode("utf-8"))

def verify_license(key: str) -> tuple:
    try:
        data = parse_license(key)
    except Exception as e:
        return False, str(e), None
    # Machine binding (mandatory — no ANY)
    if not data.get("machine"):
        return False, "License missing machine binding.", None
    if data["machine"] != machine_id():
        return False, "This license belongs to a different PC.", None
    # Expiry
    try:
        exp = datetime.strptime(data["expires"], "%Y-%m-%d").date()
    except Exception:
        return False, "Invalid expiry.", None
    if datetime.now().date() > exp:
        return False, f"License expired on {data['expires']}.", data
    return True, "License valid", data

def save_license(key: str, data: dict):
    with open(LICENSE_FILE, "w", encoding="utf-8") as f:
        json.dump({"key": key, "data": data,
                   "activated": datetime.utcnow().isoformat()+"Z"}, f, indent=2)

def load_license() -> tuple:
    if not LICENSE_FILE.exists(): return False, "No license", None
    try:
        with open(LICENSE_FILE, "r", encoding="utf-8") as f:
            blob = json.load(f)
        return verify_license(blob["key"])
    except Exception as e:
        return False, f"License error: {e}", None

def admin_key_ok(given: str) -> bool:
    a = hashlib.sha256(given.encode("utf-8")).digest()
    b = hashlib.sha256(ADMIN_KEY_PLAIN.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)

# ============================================================
# CRYPTO
# ============================================================
def _hmac(key, msg): return hmac.new(key, msg, hashlib.sha256).digest()

def _keystream(key, nonce, length):
    out = bytearray(); ctr = 0
    while len(out) < length:
        out += _hmac(key, nonce + ctr.to_bytes(8,"big")); ctr += 1
    return bytes(out[:length])

def derive_keys(password, salt):
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, KDF_ITERS, KEY_LEN*2)
    return dk[:KEY_LEN], dk[KEY_LEN:]

def password_verifier(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, KDF_ITERS, 32)

def ctime_eq(a,b): return hmac.compare_digest(a,b)

def encrypt_file_to(src, dst, password, progress_cb=None):
    size = src.stat().st_size
    salt  = secrets.token_bytes(SALT_LEN); nonce = secrets.token_bytes(NONCE_LEN)
    enc_key, mac_key = derive_keys(password, salt)
    aad = str(src.name).encode("utf-8","replace")
    hctx = hmac.new(mac_key, MAGIC + salt + nonce + aad, hashlib.sha256)
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        with open(src,"rb") as fin, open(tmp,"wb") as fout:
            header = {"magic":MAGIC.decode(),
                      "algo":"HMAC-SHA256-CTR + HMAC-SHA256 (encrypt-then-MAC)",
                      "salt":base64.b64encode(salt).decode(),
                      "nonce":base64.b64encode(nonce).decode(),
                      "aad":base64.b64encode(aad).decode(),
                      "orig_size":size,
                      "created":datetime.utcnow().isoformat()+"Z"}
            fout.write(b"SCITBOSS-HEADER:" + base64.b64encode(json.dumps(header).encode()) + b"\n")
            total=0; ctr=0
            while True:
                chunk = fin.read(CHUNK)
                if not chunk: break
                ks = _keystream(enc_key, nonce + ctr.to_bytes(8,"big"), len(chunk))
                ct = bytes(a ^ b for a,b in zip(chunk, ks))
                hctx.update(ct); fout.write(base64.b64encode(ct) + b"\n")
                ctr += 1; total += len(chunk)
                if progress_cb: progress_cb(total, size)
            fout.write(b"SCITBOSS-MAC:" + base64.b64encode(hctx.digest()) + b"\n")
        with open(tmp,"rb") as f: lines = f.readlines()
        h2 = hmac.new(mac_key, MAGIC + salt + nonce + aad, hashlib.sha256)
        for ln in lines[1:-1]: h2.update(base64.b64decode(ln.strip()))
        got = base64.b64decode(lines[-1].split(b":",1)[1].strip())
        if not hmac.compare_digest(h2.digest(), got): raise IOError("verify failed")
        os.replace(tmp, dst)
        return {"size":size,"enc_size":dst.stat().st_size,"created":header["created"]}
    except Exception:
        try: tmp.unlink()
        except Exception: pass
        raise

def decrypt_file_to(src, dst, password, progress_cb=None):
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        with open(src,"rb") as f: lines = f.readlines()
        if not lines or not lines[0].startswith(b"SCITBOSS-HEADER:"): raise ValueError("bad container")
        hdr = json.loads(base64.b64decode(lines[0].split(b":",1)[1].strip()))
        if hdr.get("magic") != MAGIC.decode(): raise ValueError("bad magic")
        salt = base64.b64decode(hdr["salt"]); nonce = base64.b64decode(hdr["nonce"])
        aad  = base64.b64decode(hdr["aad"])
        enc_key, mac_key = derive_keys(password, salt)
        hctx = hmac.new(mac_key, MAGIC + salt + nonce + aad, hashlib.sha256)
        for ln in lines[1:-1]: hctx.update(base64.b64decode(ln.strip()))
        got = base64.b64decode(lines[-1].split(b":",1)[1].strip())
        if not hmac.compare_digest(hctx.digest(), got):
            raise ValueError("Wrong password or tampered file")
        total = 0; orig = hdr.get("orig_size",0)
        with open(tmp,"wb") as fout:
            ctr=0
            for ln in lines[1:-1]:
                ct = base64.b64decode(ln.strip())
                ks = _keystream(enc_key, nonce + ctr.to_bytes(8,"big"), len(ct))
                fout.write(bytes(a ^ b for a,b in zip(ct, ks)))
                ctr += 1; total += len(ct)
                if progress_cb: progress_cb(total, orig or total)
        os.replace(tmp, dst)
        return True
    except Exception:
        try: tmp.unlink()
        except Exception: pass
        raise

def is_within_system(path: Path):
    try: rp = path.resolve()
    except Exception: return True
    for s in PROTECTED_SYSTEM:
        try: rp.relative_to(s.resolve()); return True
        except Exception: continue
    return False

# ============================================================
# META / LOG / UTIL
# ============================================================
META_LOCK = threading.Lock()

def default_meta():
    return {"salt":None,"verifier":None,
            "recovery_salt":None,"recovery_verifier":None,
            "items":[], "settings":{"theme":"dark","confirm_ops":True}}

def load_meta():
    if not META_FILE.exists(): return default_meta()
    try:
        with open(META_FILE,"r",encoding="utf-8") as f: return json.load(f)
    except Exception: return default_meta()

def save_meta(meta):
    with META_LOCK:
        tmp = META_FILE.with_suffix(".tmp")
        with open(tmp,"w",encoding="utf-8") as f: json.dump(meta,f,indent=2)
        os.replace(tmp, META_FILE)

def log_event(kind, detail=""):
    try:
        with open(LOG_FILE,"a",encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {kind}: {detail}\n")
    except Exception: pass

def strength(pw):
    s = 0
    if len(pw)>=8: s+=1
    if len(pw)>=12: s+=1
    if len(pw)>=16: s+=1
    if any(c.islower() for c in pw): s+=1
    if any(c.isupper() for c in pw): s+=1
    if any(c.isdigit() for c in pw): s+=1
    if any(c in string.punctuation for c in pw): s+=1
    if s<=2: return s,"Weak","#ff5c5c"
    if s<=4: return s,"Medium","#ff9f43"
    if s<=6: return s,"Strong","#20c997"
    return s,"Very Strong","#5b8def"

def human_size(n):
    if not n: return "0 B"
    for u in ["B","KB","MB","GB","TB"]:
        if n<1024: return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} PB"

def _lighten(hex_color, factor=1.25):
    h = hex_color.lstrip("#")
    r,g,b = int(h[0:2],16),int(h[2:4],16),int(h[4:6],16)
    return f"#{min(255,int(r*factor)):02x}{min(255,int(g*factor)):02x}{min(255,int(b*factor)):02x}"

def gradient_canvas(parent, c1, c2, width=230, height=800, horizontal=False):
    cv = tk.Canvas(parent, width=width, height=height, highlightthickness=0, bd=0)
    c1r,c1g,c1b = int(c1[1:3],16),int(c1[3:5],16),int(c1[5:7],16)
    c2r,c2g,c2b = int(c2[1:3],16),int(c2[3:5],16),int(c2[5:7],16)
    steps = height if not horizontal else width
    for i in range(steps):
        t = i/max(steps-1,1)
        r=int(c1r+(c2r-c1r)*t); g=int(c1g+(c2g-c1g)*t); b=int(c1b+(c2b-c1b)*t)
        col = f"#{r:02x}{g:02x}{b:02x}"
        if horizontal: cv.create_line(i,0,i,height,fill=col)
        else: cv.create_line(0,i,width,i,fill=col)
    return cv

# ============================================================
# APP
# ============================================================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  •  v{APP_VERSION}")
        self.geometry("1040x700"); self.minsize(960, 640)
        self._center()
        self.meta = load_meta()
        self.password = None
        self.theme = self.meta.get("settings",{}).get("theme","dark")
        self.C = THEMES[self.theme]
        self.configure(bg=self.C["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        log_event("APP_STARTED", machine_id())
        ok, msg, data = load_license()
        if not ok:
            self._license_screen(msg)
        else:
            self._after_license()

    def _center(self):
        self.update_idletasks()
        w, h = 1040, 700
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, (sw-w)//2); y = max(0, (sh-h)//2 - 20)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _after_license(self):
        # License OK → force master password creation if not yet set
        if not self.meta.get("verifier"):
            self._first_run()
        else:
            self._login()

    def _clear(self):
        for w in self.winfo_children(): w.destroy()

    # ============================================================
    # LICENSE SCREEN
    # ============================================================
    def _license_screen(self, reason=""):
        self._clear(); C = self.C
        wrap = tk.Frame(self, bg=C["bg"]); wrap.pack(fill="both", expand=True, padx=24, pady=16)
        tk.Label(wrap, text="🔑  License Activation", bg=C["bg"], fg=C["fg"],
                 font=("Segoe UI",22,"bold")).pack(anchor="w")
        tk.Label(wrap, text=f"{APP_NAME} requires a machine-bound license.",
                 bg=C["bg"], fg=C["muted"], font=("Segoe UI",10)).pack(anchor="w", pady=(2,10))
        if reason:
            tk.Label(wrap, text=f"⚠️  {reason}", bg=C["bg"], fg=C["err"],
                     font=("Segoe UI",10,"bold")).pack(anchor="w", pady=(0,10))

        # Machine ID
        mb = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        mb.pack(fill="x", pady=(6,10))
        mi = tk.Frame(mb, bg=C["card"], padx=14, pady=10); mi.pack(fill="x")
        tk.Label(mi, text="YOUR MACHINE ID (send this to activate):", bg=C["card"],
                 fg=C["fg"], font=("Segoe UI",10,"bold")).pack(anchor="w")
        mid = machine_id()
        e = tk.Entry(mi, font=("Consolas",13,"bold"), bg=C["bg3"], fg=C["accent2"],
                     relief="flat", justify="center")
        e.insert(0, mid); e.configure(state="readonly"); e.pack(fill="x", pady=(4,6))
        def copy_mid():
            self.clipboard_clear(); self.clipboard_append(mid)
            messagebox.showinfo("Copied","Machine ID copied. Send it to the seller.")
        tk.Button(mi, text="📋 Copy Machine ID", bg=C["accent"], fg="white",
                  relief="flat", padx=14, pady=6, cursor="hand2",
                  command=copy_mid).pack(anchor="w")

        # License input (single-line)
        lb = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        lb.pack(fill="x", pady=(0,10))
        li = tk.Frame(lb, bg=C["card"], padx=14, pady=10); li.pack(fill="x")
        tk.Label(li, text="PASTE YOUR 1-LINE LICENSE KEY:", bg=C["card"],
                 fg=C["fg"], font=("Segoe UI",10,"bold")).pack(anchor="w")
        key_var = tk.StringVar()
        tk.Entry(li, textvariable=key_var, font=("Consolas",10), bg=C["bg3"],
                 fg=C["fg"], relief="flat", insertbackground=C["fg"]).pack(fill="x", pady=(4,4))
        lbl = tk.Label(li, text="", bg=C["card"], fg=C["err"]); lbl.pack(anchor="w")
        def activate():
            k = key_var.get().strip()
            if not k: lbl.configure(text="Paste the license key first."); return
            ok, msg, data = verify_license(k)
            if ok:
                save_license(k, data)
                log_event("LICENSE_ACTIVATED", f"{data.get('customer','?')} exp={data.get('expires')}")
                messagebox.showinfo("Activated",
                    f"License activated successfully!\n"
                    f"Customer: {data.get('customer','—')}\n"
                    f"Expires:  {data.get('expires')}\n\n"
                    "Now set up your master password.")
                # IMMEDIATELY proceed to master password setup (or login)
                if not self.meta.get("verifier"):
                    self._first_run()
                else:
                    self._login()
            else:
                lbl.configure(text=f"❌ {msg}")
                log_event("LICENSE_FAIL", msg)
        tk.Button(li, text="🔓 Activate License", bg=C["ok"], fg="white",
                  relief="flat", pady=8, font=("Segoe UI",11,"bold"),
                  cursor="hand2", command=activate).pack(fill="x", pady=(6,0))

        # Buy / contact
        bb = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        bb.pack(fill="x")
        bi = tk.Frame(bb, bg=C["card"], padx=14, pady=10); bi.pack(fill="x")
        tk.Label(bi, text="🛒  Need a license?", bg=C["card"], fg=C["fg"],
                 font=("Segoe UI",11,"bold")).pack(anchor="w")
        row = tk.Frame(bi, bg=C["card"]); row.pack(fill="x", pady=(6,0))
        def open_url(u):
            try:
                if sys.platform.startswith("win"): os.startfile(u)
                else:
                    import webbrowser; webbrowser.open(u)
            except Exception: pass
        tk.Button(row, text=f"💬 WhatsApp {WHATSAPP_NUMBER}", bg="#25D366", fg="white",
                  relief="flat", padx=12, pady=6, cursor="hand2",
                  command=lambda: open_url(f"https://wa.me/88{WHATSAPP_NUMBER}")).pack(side="left", padx=(0,6))
        tk.Button(row, text="🛒 Buy License", bg=C["accent"], fg="white",
                  relief="flat", padx=12, pady=6, cursor="hand2",
                  command=lambda: open_url(BUY_URL)).pack(side="left")
        tk.Label(bi, text="Send your Machine ID via WhatsApp to receive the license key.",
                 bg=C["card"], fg=C["muted"], font=("Segoe UI",8)).pack(anchor="w", pady=(6,0))

    # ============================================================
    # FIRST RUN — Master Password + Recovery Key
    # ============================================================
    def _first_run(self):
        self._clear(); C = self.C
        wrap = tk.Frame(self, bg=C["bg"]); wrap.pack(fill="both", expand=True, padx=24, pady=16)
        tk.Label(wrap, text="🔐  Create Master Password", bg=C["bg"], fg=C["fg"],
                 font=("Segoe UI",22,"bold")).pack(anchor="w")
        tk.Label(wrap, text="This password protects everything. Recovery key is generated automatically.",
                 bg=C["bg"], fg=C["muted"], font=("Segoe UI",10)).pack(anchor="w", pady=(2,14))
        card = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        card.pack(fill="x")
        inner = tk.Frame(card, bg=C["card"], padx=18, pady=18); inner.pack(fill="x")
        tk.Label(inner, text="Master Password", bg=C["card"], fg=C["fg"],
                 font=("Segoe UI",10,"bold")).grid(row=0,column=0,sticky="w")
        pw1 = tk.StringVar(); e1 = ttk.Entry(inner, textvariable=pw1, show="•", width=44)
        e1.grid(row=1,column=0,pady=(2,10),sticky="we")
        tk.Label(inner, text="Confirm Password", bg=C["card"], fg=C["fg"],
                 font=("Segoe UI",10,"bold")).grid(row=2,column=0,sticky="w")
        pw2 = tk.StringVar(); e2 = ttk.Entry(inner, textvariable=pw2, show="•", width=44)
        e2.grid(row=3,column=0,pady=(2,10),sticky="we")
        bar = ttk.Progressbar(inner, maximum=7, length=280); bar.grid(row=4,column=0,sticky="w")
        lbl = tk.Label(inner, text="Strength: —", bg=C["card"], fg=C["muted"])
        lbl.grid(row=4,column=1,padx=8,sticky="w")
        show = tk.BooleanVar()
        def toggle():
            s = "" if show.get() else "•"
            e1.configure(show=s); e2.configure(show=s)
        tk.Checkbutton(inner, text="Show password", variable=show, command=toggle,
                       bg=C["card"], fg=C["fg"], selectcolor=C["bg3"]).grid(row=5,column=0,sticky="w")
        def upd(*_):
            s,t,_ = strength(pw1.get()); bar["value"]=s; lbl.configure(text=f"Strength: {t}")
        pw1.trace_add("write", upd)
        tk.Label(inner, text=("• Use 12+ chars, mixed case, digits & symbols.\n"
                              "• Save the Recovery Key — it can reset your password.\n"
                              "• Losing password AND recovery key = data unrecoverable."),
                 bg=C["card"], fg=C["muted"], justify="left",
                 font=("Segoe UI",9)).grid(row=6,column=0,columnspan=2,sticky="w",pady=(10,0))
        inner.columnconfigure(0, weight=1)
        def create():
            p1, p2 = pw1.get(), pw2.get()
            if len(p1) < 8: messagebox.showerror("Weak","Minimum 8 characters."); return
            if p1 != p2:    messagebox.showerror("Mismatch","Passwords do not match."); return
            salt = secrets.token_bytes(SALT_LEN)
            self.meta["salt"] = base64.b64encode(salt).decode()
            self.meta["verifier"] = base64.b64encode(password_verifier(p1, salt)).decode()
            rs = secrets.token_bytes(SALT_LEN)
            raw = secrets.token_bytes(32)
            rk = base64.b32encode(raw).decode().rstrip("=")
            rk = "-".join(rk[i:i+5] for i in range(0, len(rk), 5))
            self.meta["recovery_salt"] = base64.b64encode(rs).decode()
            self.meta["recovery_verifier"] = base64.b64encode(password_verifier(rk, rs)).decode()
            save_meta(self.meta)
            log_event("PASSWORD_CREATED")
            self._show_recovery(rk)
        btn = tk.Button(inner, text="Create Password  →", bg=C["accent"], fg="white",
                        font=("Segoe UI",11,"bold"), relief="flat", pady=8,
                        cursor="hand2", command=create)
        btn.grid(row=7,column=0,columnspan=2,sticky="we",pady=(14,0))
        e1.focus_set()

    def _show_recovery(self, rk):
        self._clear(); C = self.C
        wrap = tk.Frame(self, bg=C["bg"]); wrap.pack(fill="both", expand=True, padx=24, pady=16)
        tk.Label(wrap, text="🔑  Your Recovery Key — SAVE THIS", bg=C["bg"], fg=C["accent2"],
                 font=("Segoe UI",22,"bold")).pack(anchor="w")
        tk.Label(wrap, text="Shown once. Store offline. Anyone with this key can reset your password.",
                 bg=C["bg"], fg=C["muted"]).pack(anchor="w", pady=(2,14))
        card = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        card.pack(fill="x")
        txt = tk.Text(card, height=4, font=("Consolas",14,"bold"),
                      bg=C["bg3"], fg=C["accent2"], relief="flat", wrap="word")
        txt.insert("1.0", rk); txt.configure(state="disabled"); txt.pack(fill="x", padx=12, pady=12)
        bar = tk.Frame(card, bg=C["card"]); bar.pack(fill="x", padx=12, pady=(0,12))
        def copy():
            self.clipboard_clear(); self.clipboard_append(rk)
            messagebox.showinfo("Copied","Recovery key copied.")
        def savef():
            p = filedialog.asksaveasfilename(defaultextension=".txt",
                filetypes=[("Text","*.txt")], initialfile="SCITBOSS_RECOVERY_KEY.txt")
            if p:
                Path(p).write_text(f"SCITBOSS RECOVERY KEY\n=====================\n{rk}\n", encoding="utf-8")
                messagebox.showinfo("Saved","Saved.")
        def done():
            if messagebox.askyesno("Confirm","Saved the recovery key somewhere safe?"):
                self._login()
        tk.Button(bar,text="📋 Copy",bg=C["accent"],fg="white",relief="flat",
                  padx=14,pady=6,cursor="hand2",command=copy).pack(side="left")
        tk.Button(bar,text="💾 Save to File",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",command=savef).pack(side="left",padx=8)
        tk.Button(bar,text="I Saved It — Continue →",bg=C["ok"],fg="white",relief="flat",
                  padx=14,pady=6,cursor="hand2",command=done).pack(side="right")

    # ============================================================
    # LOGIN + RECOVERY
    # ============================================================
    def _login(self):
        self._clear(); C = self.C
        wrap = tk.Frame(self, bg=C["bg"]); wrap.pack(fill="both", expand=True, padx=24, pady=16)
        tk.Label(wrap, text="🔐  Unlock Locker", bg=C["bg"], fg=C["fg"],
                 font=("Segoe UI",22,"bold")).pack(anchor="w")
        tk.Label(wrap, text="Enter your master password to open the locker.",
                 bg=C["bg"], fg=C["muted"]).pack(anchor="w", pady=(2,14))
        card = tk.Frame(wrap, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        card.pack(fill="x")
        inner = tk.Frame(card, bg=C["card"], padx=18, pady=18); inner.pack(fill="x")
        pw = tk.StringVar(); e = ttk.Entry(inner, textvariable=pw, show="•", width=44)
        e.pack(fill="x", pady=4); e.focus_set()
        lbl = tk.Label(inner, text="", bg=C["card"], fg=C["err"]); lbl.pack(anchor="w")
        attempts = {"n":0,"last":0.0}
        def try_login():
            now = time.time()
            if attempts["n"]>=5 and now-attempts["last"]<30:
                lbl.configure(text=f"Too many attempts. Wait {int(30-(now-attempts['last']))}s."); return
            salt = base64.b64decode(self.meta["salt"]); ver = base64.b64decode(self.meta["verifier"])
            if ctime_eq(password_verifier(pw.get(), salt), ver):
                log_event("LOGIN_SUCCESS"); self.password = pw.get()
                self._dashboard()
            else:
                attempts["n"]+=1; attempts["last"]=now
                log_event("LOGIN_FAILED"); lbl.configure(text="Incorrect password.")
        e.bind("<Return>", lambda _e: try_login())
        tk.Button(inner,text="Unlock  →",bg=C["accent"],fg="white",relief="flat",
                  pady=8,font=("Segoe UI",11,"bold"),cursor="hand2",
                  command=try_login).pack(fill="x", pady=(10,10))

        rec = tk.Frame(wrap, bg=C["bg3"], highlightthickness=1, highlightbackground=C["border"])
        rec.pack(fill="x", pady=(14,0))
        rin = tk.Frame(rec, bg=C["bg3"], padx=18, pady=14); rin.pack(fill="x")
        tk.Label(rin, text="🛟  Forgot Password? Use Recovery Key",
                 bg=C["bg3"], fg=C["accent2"], font=("Segoe UI",12,"bold")).pack(anchor="w")
        tk.Label(rin, text="Enter your recovery key, then set a new master password.",
                 bg=C["bg3"], fg=C["muted"], font=("Segoe UI",9)).pack(anchor="w", pady=(2,8))
        rk = tk.StringVar(); ttk.Entry(rin, textvariable=rk, width=48).pack(fill="x", pady=2)
        np1 = tk.StringVar(); np2 = tk.StringVar()
        tk.Label(rin, text="New password", bg=C["bg3"], fg=C["fg"],
                 font=("Segoe UI",9)).pack(anchor="w", pady=(6,0))
        ttk.Entry(rin, textvariable=np1, show="•", width=44).pack(fill="x", pady=2)
        tk.Label(rin, text="Confirm new password", bg=C["bg3"], fg=C["fg"],
                 font=("Segoe UI",9)).pack(anchor="w", pady=(6,0))
        ttk.Entry(rin, textvariable=np2, show="•", width=44).pack(fill="x", pady=2)
        rlbl = tk.Label(rin, text="", bg=C["bg3"], fg=C["err"]); rlbl.pack(anchor="w", pady=(4,0))
        def reset_pw():
            rs = base64.b64decode(self.meta["recovery_salt"]); rv = base64.b64decode(self.meta["recovery_verifier"])
            key = rk.get().strip().replace(" ","").upper()
            if not ctime_eq(password_verifier(key, rs), rv):
                rlbl.configure(text="Invalid recovery key."); return
            if len(np1.get())<8: rlbl.configure(text="New password too short."); return
            if np1.get()!=np2.get(): rlbl.configure(text="Passwords do not match."); return
            salt = secrets.token_bytes(SALT_LEN)
            self.meta["salt"] = base64.b64encode(salt).decode()
            self.meta["verifier"] = base64.b64encode(password_verifier(np1.get(), salt)).decode()
            save_meta(self.meta); log_event("PASSWORD_RESET_VIA_RECOVERY")
            messagebox.showinfo("Reset OK","Password reset. Logging in.")
            self.password = np1.get(); self._dashboard()
        tk.Button(rin,text="Reset Password & Login  →",bg=C["ok"],fg="white",
                  relief="flat",pady=6,font=("Segoe UI",10,"bold"),
                  cursor="hand2",command=reset_pw).pack(fill="x", pady=(8,0))

    # ============================================================
    # DASHBOARD
    # ============================================================
    def _dashboard(self):
        self._clear(); C = self.C
        side = tk.Frame(self, bg=C["side1"], width=230)
        side.pack(side="left", fill="y"); side.pack_propagate(False)
        grad = gradient_canvas(side, "#2a3560", "#5b8def", width=230, height=800)
        grad.pack(fill="both", expand=True)
        overlay = tk.Frame(grad, bg="#2a3560")
        grad.create_window(0,0, anchor="nw", window=overlay, width=230, height=800)
        tk.Label(overlay, text="🔐", bg="#2a3560", fg="white",
                 font=("Segoe UI",30)).pack(pady=(18,0))
        tk.Label(overlay, text="SCIT-BOSS", bg="#2a3560", fg="white",
                 font=("Segoe UI",15,"bold")).pack()
        tk.Label(overlay, text="ULTIMATE LOCKER", bg="#2a3560", fg="#c8d4f0",
                 font=("Segoe UI",8)).pack()
        tk.Frame(overlay, bg="#3a4a80", height=1).pack(fill="x", pady=(14,8), padx=14)

        nav_area = tk.Frame(overlay, bg="#2a3560"); nav_area.pack(fill="both", expand=True)
        def nav(text, icon, cmd):
            row = tk.Frame(nav_area, bg="#2a3560", cursor="hand2")
            row.pack(fill="x", padx=8, pady=1)
            lbl = tk.Label(row, text=f"  {icon}   {text}", bg="#2a3560", fg="white",
                           font=("Segoe UI",10), anchor="w", padx=10, pady=10)
            lbl.pack(fill="x")
            def enter(_): row.configure(bg="#3a4a80"); lbl.configure(bg="#3a4a80")
            def leave(_): row.configure(bg="#2a3560"); lbl.configure(bg="#2a3560")
            lbl.bind("<Enter>", enter); lbl.bind("<Leave>", leave)
            lbl.bind("<Button-1>", lambda _e: cmd())
        nav("Dashboard",       "🏠", self._page_home)
        nav("Locked Items",    "🗂️", self._page_items)
        nav("Activity Log",    "📜", self._page_logs)
        nav("Backup / Restore","💾", self._page_backup)
        nav("Change Password", "🔑", self._page_change_pw)
        nav("Settings",        "⚙️", self._page_settings)
        nav("About",           "ℹ️", self._page_about)

        bottom = tk.Frame(overlay, bg="#2a3560"); bottom.pack(fill="x", side="bottom")
        tk.Frame(bottom, bg="#3a4a80", height=1).pack(fill="x", pady=(8,0))
        tk.Label(bottom, text="DEVELOP BY", bg="#2a3560", fg="#8fa1c7",
                 font=("Segoe UI",7)).pack(anchor="w", padx=14, pady=(6,0))
        tk.Label(bottom, text="SHAWN CHOWDHURY", bg="#2a3560", fg=C["accent2"],
                 font=("Segoe UI",9,"bold")).pack(anchor="w", padx=14)
        tk.Label(bottom, text=f"www.scitboss.com\nWhatsApp: {WHATSAPP_NUMBER}",
                 bg="#2a3560", fg="#8fa1c7", font=("Segoe UI",7),
                 justify="left").pack(anchor="w", padx=14, pady=(0,10))

        main = tk.Frame(self, bg=C["bg"]); main.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(main, bg=C["bg"]); self.content.pack(fill="both", expand=True, padx=20, pady=16)
        self._page_home()

    # ---------- HOME ----------
    def _page_home(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        head = tk.Frame(self.content, bg=C["bg"]); head.pack(fill="x")
        tk.Label(head, text="Dashboard", bg=C["bg"], fg=C["fg"],
                 font=("Segoe UI",20,"bold")).pack(side="left")
        tk.Button(head,text="🌓",bg=C["bg"],fg=C["fg"],relief="flat",
                  font=("Segoe UI",12),cursor="hand2",command=self._toggle_theme).pack(side="right")
        tk.Button(head,text="🚪 Logout",bg=C["bg"],fg=C["err"],relief="flat",
                  font=("Segoe UI",9),cursor="hand2",command=self._logout).pack(side="right",padx=8)

        items = self.meta.get("items", [])
        files = [i for i in items if i.get("type")=="file"]
        total_b = sum(i.get("orig_size",0) for i in items)
        stats = tk.Frame(self.content, bg=C["bg"]); stats.pack(fill="x", pady=(12,12))
        def card(title, value, color, icon):
            f = tk.Frame(stats, bg=C["card"], highlightthickness=1,
                         highlightbackground=C["border"], padx=14, pady=10)
            f.pack(side="left", fill="both", expand=True, padx=4)
            tk.Frame(f, bg=color, height=3).pack(fill="x", pady=(0,8))
            tk.Label(f, text=icon, bg=C["card"], fg=color, font=("Segoe UI",20)).pack(anchor="w")
            tk.Label(f, text=title, bg=C["card"], fg=C["muted"], font=("Segoe UI",9)).pack(anchor="w")
            tk.Label(f, text=value, bg=C["card"], fg=C["fg"], font=("Segoe UI",16,"bold")).pack(anchor="w")
        card("Protected Files", str(len(files)), C["accent"], "📄")
        card("Total Encrypted", human_size(total_b), C["ok"], "🔒")
        card("Vault", "APPDATA", C["warn"], "🗄️")
        card("License Expires", (load_license()[2] or {}).get("expires","—"), C["purple"], "🎫")

        actions = tk.Frame(self.content, bg=C["bg"]); actions.pack(fill="x", pady=(4,14))
        def act(text, icon, cmd, color):
            b = tk.Button(actions, text=f"{icon}\n{text}", bg=color, fg="white",
                          font=("Segoe UI",10,"bold"), relief="flat",
                          width=16, height=3, cursor="hand2", command=cmd)
            b.pack(side="left", padx=4)
            b.bind("<Enter>", lambda e: b.configure(bg=_lighten(color)))
            b.bind("<Leave>", lambda e: b.configure(bg=color))
        act("Lock Files",   "🔒", self._lock_files,  "#5b8def")
        act("Lock Folder",  "📁", self._lock_folder, "#f7b731")
        act("Unlock Item",  "🔓", self._page_items,  "#20c997")
        act("Locked Items", "🗂️", self._page_items,  "#9b59b6")

        box = tk.Frame(self.content, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        box.pack(fill="both", expand=True)
        tk.Label(box, text="Recent Activity", bg=C["card"], fg=C["fg"],
                 font=("Segoe UI",12,"bold")).pack(anchor="w", padx=16, pady=(12,4))
        recent = self.meta.get("items", [])[-6:][::-1]
        if not recent:
            tk.Label(box,text="No items protected yet. Use buttons above.",
                     bg=C["card"],fg=C["muted"]).pack(anchor="w",padx=16,pady=8)
        for it in recent:
            row = tk.Frame(box, bg=C["card"]); row.pack(fill="x", padx=16, pady=2)
            tk.Label(row,text="🔒" if it.get("type")=="file" else "📁",
                     bg=C["card"],fg=C["accent"]).pack(side="left")
            tk.Label(row,text=it.get("name",""),bg=C["card"],fg=C["fg"],
                     font=("Segoe UI",9)).pack(side="left",padx=6)
            tk.Label(row,text=human_size(it.get("orig_size",0)),bg=C["card"],
                     fg=C["muted"],font=("Segoe UI",8)).pack(side="right")

    # ---------- LOCKED ITEMS ----------
    def _page_items(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="🗂️  Locked Items",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        bar = tk.Frame(self.content, bg=C["bg"]); bar.pack(fill="x", pady=(0,6))
        tk.Label(bar,text="Search:",bg=C["bg"],fg=C["fg"]).pack(side="left")
        q = tk.StringVar(); ttk.Entry(bar, textvariable=q, width=30).pack(side="left", padx=6)
        ttk.Button(bar,text="Refresh",command=self._page_items).pack(side="left",padx=4)

        cols = ("name","type","size","date","from")
        tree = ttk.Treeview(self.content, columns=cols, show="headings", height=14)
        heads = {"name":"Name","type":"Type","size":"Size","date":"Encrypted","from":"Original Folder"}
        widths = {"name":200,"type":70,"size":90,"date":140,"from":300}
        for col in cols:
            tree.heading(col, text=heads[col]); tree.column(col, width=widths[col], anchor="w")
        tree.pack(fill="both", expand=True)

        def refresh():
            tree.delete(*tree.get_children())
            term = q.get().lower()
            for i, it in enumerate(self.meta.get("items", [])):
                if term and term not in it.get("name","").lower(): continue
                tree.insert("","end", iid=str(i), values=(
                    it.get("name",""),(it.get("type","") or "").title(),
                    human_size(it.get("orig_size",0)),
                    it.get("created","")[:19].replace("T"," "),
                    it.get("orig_path","")))
        refresh()
        q.trace_add("write", lambda *_: refresh())

        menu = tk.Menu(self, tearoff=0, bg=C["card"], fg=C["fg"],
                       activebackground=C["accent"], activeforeground="white")
        menu.add_command(label="🔓  Unlock", command=lambda: self._unlock_selected(tree))
        menu.add_command(label="🔎  Verify Integrity", command=lambda: self._verify_selected(tree))
        menu.add_command(label="📄  Details", command=lambda: self._details_selected(tree))
        menu.add_separator()
        menu.add_command(label="❌  Remove Entry", command=lambda: self._remove_selected(tree))
        def on_rc(event):
            row = tree.identify_row(event.y)
            if row:
                tree.selection_set(row)
                menu.tk_popup(event.x_root, event.y_root)
        tree.bind("<Button-3>", on_rc)

        btns = tk.Frame(self.content, bg=C["bg"]); btns.pack(fill="x", pady=6)
        tk.Button(btns,text="🔓 Unlock Selected",bg=C["ok"],fg="white",relief="flat",
                  padx=14,pady=6,cursor="hand2",font=("Segoe UI",10,"bold"),
                  command=lambda: self._unlock_selected(tree)).pack(side="left", padx=4)
        tk.Button(btns,text="🔎 Verify",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",
                  command=lambda: self._verify_selected(tree)).pack(side="left",padx=4)
        tk.Button(btns,text="❌ Remove Entry",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",
                  command=lambda: self._remove_selected(tree)).pack(side="left",padx=4)

    def _unlock_selected(self, tree):
        sel = tree.selection()
        if not sel: messagebox.showinfo("Select","Select one or more items."); return
        items = self.meta.get("items", [])
        targets = [items[int(i)] for i in sel if 0 <= int(i) < len(items)]
        if not targets: return
        if not messagebox.askyesno("Unlock",
            f"Decrypt and restore {len(targets)} item(s) to their original folder?"): return
        self._run_thread(self._do_unlock, targets, title="Unlocking...")

    def _do_unlock(self, targets, progress_q=None):
        ok = fail = 0; keep = []
        for it in self.meta.get("items", []):
            if it not in targets: keep.append(it); continue
            enc = Path(it["enc_path"]); outdir = Path(it["orig_path"]); out = outdir / it["name"]
            try:
                outdir.mkdir(parents=True, exist_ok=True)
                if out.exists():
                    if not messagebox.askyesno("Exists", f"{out.name} already exists. Overwrite?"):
                        keep.append(it); continue
                decrypt_file_to(enc, out, self.password,
                    lambda d,t: progress_q and progress_q.put(("prog",d,t)))
                try: enc.unlink()
                except Exception: pass
                log_event("FILE_DECRYPTED", it["name"]); ok += 1
            except Exception as e:
                log_event("DECRYPT_FAIL", f"{it['name']}: {e}"); keep.append(it); fail += 1
        self.meta["items"] = keep; save_meta(self.meta)
        if progress_q: progress_q.put(("done", ok, fail))

    def _verify_selected(self, tree):
        sel = tree.selection()
        if not sel: return
        items = self.meta.get("items", [])
        good = bad = 0
        for i in sel:
            it = items[int(i)]
            try:
                with open(it["enc_path"],"rb") as f: lines = f.readlines()
                hdr = json.loads(base64.b64decode(lines[0].split(b":",1)[1].strip()))
                salt = base64.b64decode(hdr["salt"]); nonce = base64.b64decode(hdr["nonce"])
                aad = base64.b64decode(hdr["aad"])
                _, mk = derive_keys(self.password, salt)
                h = hmac.new(mk, MAGIC + salt + nonce + aad, hashlib.sha256)
                for ln in lines[1:-1]: h.update(base64.b64decode(ln.strip()))
                got = base64.b64decode(lines[-1].split(b":",1)[1].strip())
                if hmac.compare_digest(h.digest(), got): good += 1
                else: bad += 1
            except Exception: bad += 1
        log_event("INTEGRITY_VERIFY", f"good={good} bad={bad}")
        messagebox.showinfo("Verify", f"Verified OK: {good}\nFailed/Tampered: {bad}")

    def _details_selected(self, tree):
        sel = tree.selection()
        if not sel: return
        it = self.meta["items"][int(sel[0])]
        messagebox.showinfo("Details", "\n".join(f"{k}: {v}" for k,v in it.items()))

    def _remove_selected(self, tree):
        sel = tree.selection()
        if not sel: return
        idxs = sorted((int(i) for i in sel), reverse=True)
        if not messagebox.askyesno("Remove",
            "Remove locker entry ONLY? Encrypted file stays in vault."): return
        for i in idxs:
            if 0 <= i < len(self.meta["items"]): self.meta["items"].pop(i)
        save_meta(self.meta); self._page_items()

    # ---------- LOCK ----------
    def _lock_files(self):
        paths = filedialog.askopenfilenames(title="Select files to LOCK")
        if not paths: return
        if not messagebox.askyesno("Confirm",
            f"Encrypt {len(paths)} file(s)? They will disappear from original folder and be "
            f"stored encrypted in the vault."): return
        self._run_thread(self._do_lock_files, list(paths), title="Locking files...")

    def _do_lock_files(self, paths, progress_q=None):
        ok = fail = 0
        for p in paths:
            src = Path(p)
            if not src.exists(): fail += 1; continue
            vname = f"{int(time.time())}_{secrets.token_hex(4)}_{src.name}{EXT}"
            dst = VAULT_DIR / vname
            try:
                info = encrypt_file_to(src, dst, self.password,
                    lambda d,t: progress_q and progress_q.put(("prog",d,t)))
                src.unlink()
                self.meta["items"].append({
                    "name":src.name,"type":"file",
                    "orig_path":str(src.parent),"enc_path":str(dst),
                    "orig_size":info["size"],"enc_size":info["enc_size"],
                    "created":info["created"],
                    "algo":"HMAC-SHA256-CTR + HMAC-SHA256","status":"locked"})
                log_event("FILE_ENCRYPTED", src.name); ok += 1
            except Exception as e:
                log_event("ENCRYPT_FAIL", f"{src.name}: {e}"); fail += 1
        save_meta(self.meta)
        if progress_q: progress_q.put(("done", ok, fail))

    def _lock_folder(self):
        p = filedialog.askdirectory(title="Select folder to LOCK")
        if not p: return
        root = Path(p)
        if is_within_system(root):
            messagebox.showerror("Blocked","System dirs cannot be locked."); return
        if not messagebox.askyesno("Confirm",
            f"Encrypt entire folder (all subfolders)?\n\n{root}"): return
        self._run_thread(self._do_lock_folder, root, title="Locking folder...")

    def _do_lock_folder(self, root, progress_q=None):
        files = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath,d))]
            for fn in filenames:
                full = Path(dirpath)/fn
                if full.is_symlink(): continue
                files.append(full)
        ok = fail = 0
        for idx, f in enumerate(files):
            vname = f"{int(time.time())}_{secrets.token_hex(4)}_{f.name}{EXT}"
            dst = VAULT_DIR / vname
            try:
                info = encrypt_file_to(f, dst, self.password)
                f.unlink()
                self.meta["items"].append({
                    "name":f.name,"type":"file","orig_path":str(f.parent),
                    "enc_path":str(dst),"orig_size":info["size"],
                    "enc_size":info["enc_size"],"created":info["created"],
                    "algo":"HMAC-SHA256-CTR + HMAC-SHA256","status":"locked",
                    "folder_root":str(root)})
                ok += 1
                if progress_q: progress_q.put(("prog",idx+1,len(files)))
            except Exception as e:
                log_event("FOLDER_ENC_FAIL", f"{f}: {e}"); fail += 1
        save_meta(self.meta); log_event("FOLDER_PROTECTED", f"{root} ({ok})")
        if progress_q: progress_q.put(("done", ok, fail))

    # ---------- OTHER PAGES ----------
    def _page_logs(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="📜  Activity Log",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        txt = scrolledtext.ScrolledText(self.content, bg=C["bg2"], fg=C["fg"],
                                        font=("Consolas",9), height=18)
        txt.pack(fill="both", expand=True)
        if LOG_FILE.exists():
            txt.insert("1.0", LOG_FILE.read_text(encoding="utf-8", errors="replace"))
        txt.configure(state="disabled")
        bar = tk.Frame(self.content, bg=C["bg"]); bar.pack(fill="x", pady=6)
        tk.Button(bar,text="Export",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",command=self._export_log).pack(side="left", padx=4)
        tk.Button(bar,text="Clear Log",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",command=self._clear_log).pack(side="left", padx=4)

    def _export_log(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text","*.txt")])
        if p:
            if LOG_FILE.exists(): shutil.copy2(LOG_FILE, p)
            else: Path(p).write_text("", encoding="utf-8")
            messagebox.showinfo("Exported","Log exported.")

    def _clear_log(self):
        if messagebox.askyesno("Clear","Clear activity log?"):
            LOG_FILE.write_text("", encoding="utf-8"); self._page_logs()

    def _page_backup(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="💾  Backup & Restore",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        box = tk.Frame(self.content, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        box.pack(fill="x", pady=6)
        tk.Label(box, text=("Backup = metadata.json + license + all encrypted vault files, zipped.\n"
                            "Restore = extract into APPDATA on the SAME PC."),
                 bg=C["card"], fg=C["muted"], justify="left",
                 font=("Segoe UI",9)).pack(anchor="w", padx=14, pady=12)
        bar = tk.Frame(self.content, bg=C["bg"]); bar.pack(fill="x", pady=6)
        tk.Button(bar,text="Create Backup (.zip)",bg=C["accent"],fg="white",relief="flat",
                  padx=14,pady=6,cursor="hand2",command=self._make_backup).pack(side="left",padx=4)
        tk.Button(bar,text="Import Encrypted File",bg=C["bg3"],fg=C["fg"],relief="flat",
                  padx=14,pady=6,cursor="hand2",command=self._import_enc).pack(side="left",padx=4)

    def _make_backup(self):
        out = filedialog.asksaveasfilename(defaultextension=".zip",
            filetypes=[("ZIP","*.zip")], initialfile="SCITBOSS_BACKUP.zip")
        if not out: return
        try:
            with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
                z.writestr("metadata.json", json.dumps(self.meta, indent=2))
                if LICENSE_FILE.exists(): z.write(LICENSE_FILE, arcname="license.scitlic")
                if VAULT_DIR.exists():
                    for ep in VAULT_DIR.glob("*"+EXT):
                        z.write(ep, arcname=f"vault/{ep.name}")
            log_event("BACKUP_CREATED", out)
            messagebox.showinfo("Backup","Backup created.")
        except Exception as e: messagebox.showerror("Backup", str(e))

    def _import_enc(self):
        p = filedialog.askopenfilename(filetypes=[("SCITBOSS","*"+EXT)])
        if not p: return
        src = Path(p); dst = VAULT_DIR / src.name
        try:
            shutil.copy2(src, dst)
            self.meta["items"].append({
                "name":src.name[:-len(EXT)] if src.name.endswith(EXT) else src.name,
                "type":"file","orig_path":str(src.parent),"enc_path":str(dst),
                "orig_size":0,"enc_size":dst.stat().st_size,
                "created":datetime.utcnow().isoformat()+"Z",
                "algo":"HMAC-SHA256-CTR + HMAC-SHA256","status":"locked"})
            save_meta(self.meta)
            messagebox.showinfo("Imported","File imported.")
        except Exception as e: messagebox.showerror("Import", str(e))

    def _page_change_pw(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="🔑  Change Master Password",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        box = tk.Frame(self.content, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        box.pack(fill="x")
        inner = tk.Frame(box, bg=C["card"], padx=14, pady=14); inner.pack(fill="x")
        old = tk.StringVar(); n1 = tk.StringVar(); n2 = tk.StringVar()
        for label, var in [("Current password",old),("New password",n1),("Confirm new password",n2)]:
            tk.Label(inner,text=label,bg=C["card"],fg=C["fg"],
                     font=("Segoe UI",10,"bold")).pack(anchor="w", pady=(6,0))
            ttk.Entry(inner, textvariable=var, show="•", width=44).pack(fill="x", pady=2)
        def do_change():
            salt = base64.b64decode(self.meta["salt"]); ver = base64.b64decode(self.meta["verifier"])
            if not ctime_eq(password_verifier(old.get(), salt), ver):
                messagebox.showerror("Error","Current incorrect."); return
            if len(n1.get())<8: messagebox.showerror("Error","New too short."); return
            if n1.get()!=n2.get(): messagebox.showerror("Error","Mismatch."); return
            if not messagebox.askyesno("Confirm","Re-encrypt all locked items?"): return
            self._run_thread(self._do_change_pw, old.get(), n1.get(), title="Re-encrypting...")
        tk.Button(inner,text="Change Password (re-encrypt all)",bg=C["accent"],fg="white",
                  relief="flat",pady=8,font=("Segoe UI",10,"bold"),cursor="hand2",
                  command=do_change).pack(fill="x", pady=(12,0))

    def _do_change_pw(self, old_pw, new_pw, progress_q=None):
        items = self.meta.get("items", []); ok = 0
        for i, it in enumerate(items):
            ep = Path(it["enc_path"])
            if not ep.exists(): continue
            tp = ep.with_suffix(".tmp_plain")
            try:
                decrypt_file_to(ep, tp, old_pw)
                ne = ep.with_name(ep.name + ".new")
                encrypt_file_to(tp, ne, new_pw)
                tp.unlink(); ep.unlink(); os.replace(ne, ep)
                ok += 1
                if progress_q: progress_q.put(("prog", i+1, len(items)))
            except Exception as e: log_event("REKEY_FAIL", f"{ep.name}: {e}")
        salt = secrets.token_bytes(SALT_LEN)
        self.meta["salt"] = base64.b64encode(salt).decode()
        self.meta["verifier"] = base64.b64encode(password_verifier(new_pw, salt)).decode()
        save_meta(self.meta); log_event("PASSWORD_CHANGED", f"{ok} items")
        self.password = new_pw
        if progress_q: progress_q.put(("done", ok, len(items)))

    def _page_settings(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="⚙️  Settings",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        box = tk.Frame(self.content, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        box.pack(fill="x")
        inner = tk.Frame(box, bg=C["card"], padx=14, pady=14); inner.pack(fill="x")
        s = self.meta.setdefault("settings", {"theme":"dark","confirm_ops":True})
        conf = tk.BooleanVar(value=s.get("confirm_ops", True))
        theme_v = tk.StringVar(value=s.get("theme","dark"))
        tk.Checkbutton(inner, text="Confirm before operations", variable=conf,
                       bg=C["card"], fg=C["fg"], selectcolor=C["bg3"]).pack(anchor="w", pady=6)
        tk.Label(inner, text="Theme", bg=C["card"], fg=C["fg"]).pack(anchor="w")
        ttk.Combobox(inner, textvariable=theme_v, values=["dark","light"],
                     state="readonly", width=12).pack(anchor="w", pady=2)
        tk.Label(inner, text=f"Vault: {VAULT_DIR}", bg=C["card"], fg=C["muted"],
                 font=("Segoe UI",8)).pack(anchor="w", pady=(10,0))
        tk.Label(inner, text=f"Machine ID: {machine_id()}", bg=C["card"], fg=C["muted"],
                 font=("Consolas",8)).pack(anchor="w")
        def save():
            s["confirm_ops"] = conf.get(); s["theme"] = theme_v.get()
            save_meta(self.meta)
            self.theme = theme_v.get(); self.C = THEMES[self.theme]
            self._dashboard()
            messagebox.showinfo("Saved","Settings saved.")
        tk.Button(inner,text="Save Settings",bg=C["accent"],fg="white",relief="flat",
                  pady=6,cursor="hand2",command=save).pack(anchor="w", pady=10)

    def _page_about(self):
        for w in self.content.winfo_children(): w.destroy()
        C = self.C
        tk.Label(self.content,text="ℹ️  About",bg=C["bg"],fg=C["fg"],
                 font=("Segoe UI",18,"bold")).pack(anchor="w", pady=(0,8))
        box = tk.Frame(self.content, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        box.pack(fill="x")
        lic = load_license()[2] or {}
        txt = (f"{APP_NAME}  v{APP_VERSION}\n\n"
               "DEVELOP BY:\n  SHAWN CHOWDHURY\n\n"
               f"WhatsApp: {WHATSAPP_NUMBER}\n"
               "WWW.SOFTKEYBAZAR.COM\nWWW.SCITBOSS.COM\nWWW.CRACKYBAY.COM\n\n"
               f"License Customer: {lic.get('customer','—')}\n"
               f"License Expires:  {lic.get('expires','—')}\n"
               f"Machine ID:       {machine_id()}\n\n"
               "Encryption: "
               f"Vault: {VAULT_DIR}")
        tk.Label(box, text=txt, bg=C["card"], fg=C["fg"], justify="left",
                 font=("Segoe UI",10)).pack(anchor="w", padx=14, pady=12)

    def _toggle_theme(self):
        self.theme = "light" if self.theme=="dark" else "dark"
        self.C = THEMES[self.theme]
        self.meta.setdefault("settings",{})["theme"] = self.theme
        save_meta(self.meta)
        self.configure(bg=self.C["bg"])
        if self.password: self._dashboard()

    def _logout(self):
        self.password = None; log_event("LOGOUT"); self._login()

    def _on_close(self):
        log_event("APP_CLOSED"); self.destroy()

    def _run_thread(self, fn, *args, title="Working..."):
        prog = tk.Toplevel(self); prog.title(title); prog.geometry("400x150")
        prog.transient(self); prog.grab_set()
        C = self.C; prog.configure(bg=C["bg"])
        tk.Label(prog, text=title, bg=C["bg"], fg=C["fg"],
                 font=("Segoe UI",11,"bold")).pack(pady=(14,4))
        pb = ttk.Progressbar(prog, mode="determinate", length=320); pb.pack(pady=4)
        status = tk.Label(prog, text="", bg=C["bg"], fg=C["muted"], font=("Segoe UI",8)); status.pack()
        q = queue.Queue()
        def worker():
            try: fn(*args, progress_q=q)
            except Exception as e: q.put(("error", str(e)))
        def poll():
            try:
                while True:
                    msg = q.get_nowait()
                    if msg[0]=="prog":
                        d,t = msg[1],msg[2]
                        if t: pb["maximum"]=t; pb["value"]=d
                        status.configure(text=f"{human_size(d)} / {human_size(t)}")
                    elif msg[0]=="done":
                        ok, total = msg[1], (msg[2] if len(msg)>2 else msg[1])
                        prog.destroy(); log_event("OP_DONE", f"{fn.__name__} ok={ok}")
                        messagebox.showinfo("Done", f"Operation finished.\nProcessed: {ok}")
                        if self.password: self._dashboard()
                        return
                    elif msg[0]=="error":
                        prog.destroy(); messagebox.showerror("Error", msg[1]); return
            except queue.Empty: pass
            if prog.winfo_exists(): prog.after(120, poll)
        threading.Thread(target=worker, daemon=True).start()
        poll()

if __name__ == "__main__":
    try:
        App().mainloop()
    except Exception:
        traceback.print_exc()
