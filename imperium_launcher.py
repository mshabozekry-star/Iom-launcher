"""Imperium Launcher (unofficial fan launcher, Minecraft Java)
Setup:  pip install PySide6 "minecraft-launcher-lib>=8" requests
Run:    set IMPERIUM_CLIENT_ID=<your Azure app id>  then  python imperium_launcher.py
"""
import hashlib, json, os, subprocess, sys
from pathlib import Path
import requests
import minecraft_launcher_lib as mll
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import *

APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
ID_FILE = APP_DIR / "client_id.txt"
CLIENT_ID = ID_FILE.read_text(encoding="utf-8-sig").strip() if ID_FILE.exists() else os.getenv("IMPERIUM_CLIENT_ID", "")
REDIRECT = "http://localhost:8080/callback"
ROOT = Path.home() / ".imperium_launcher"
UA = {"User-Agent": "ImperiumLauncher/1.0"}
SKINS = "https://api.minecraftservices.com/minecraft/profile/"

MODULES = {  # tab -> (label, Modrinth slug)
    "Performance": [("Sodium (FPS boost)", "sodium"), ("Lithium", "lithium"),
        ("Entity Culling", "entityculling"), ("FerriteCore (less RAM)", "ferrite-core"),
        ("ImmediatelyFast", "immediatelyfast"), ("Dynamic FPS", "dynamic-fps")],
    "Modules": [("Zoom", "zoomify"), ("Mod Menu", "modmenu"), ("AppleSkin (food info)", "appleskin"),
        ("BetterF3", "betterf3"), ("Jade (block info)", "jade"),
        ("Shulker preview", "shulkerboxtooltip"), ("Xaero's Minimap", "xaeros-minimap")],
    "Cosmetics": [("Shaders (Iris)", "iris"), ("3D skin layers", "3dskinlayers"),
        ("Wavy capes", "wavey-capes"), ("Extra cape sources", "capes"),
        ("Dynamic lights", "lambdynamiclights"), ("Connected textures", "continuity")],
}

STYLE = """
QWidget { background:#14121a; color:#e8dfc8; font-family:Georgia; font-size:14px; }
QLabel#title { font-size:30px; color:#d4af37; letter-spacing:3px; }
QTabWidget::pane { border:1px solid #6b5720; }
QTabBar::tab { padding:8px 18px; } QTabBar::tab:selected { background:#7a1220; color:#ffe9a8; }
QPushButton { background:#24202e; border:1px solid #d4af37; padding:9px; }
QPushButton:hover, QPushButton:focus { background:#7a1220; }
QPushButton#play { background:#7a1220; font-size:22px; padding:14px; }
QComboBox, QSpinBox { background:#24202e; border:1px solid #6b5720; padding:5px; }
QProgressBar { border:1px solid #6b5720; text-align:center; } QProgressBar::chunk { background:#d4af37; }
"""

class Job(QThread):
    status = Signal(str); progress = Signal(int); done = Signal(object); failed = Signal(str)
    def __init__(self, fn):
        super().__init__(); self.fn = fn
    def run(self):
        try: self.done.emit(self.fn(self))
        except Exception as e: self.failed.emit(str(e))

def install_mods(job, slugs, mc, folder):
    folder.mkdir(parents=True, exist_ok=True)
    record = folder / "imperium.json"   # only files we added get removed
    if record.exists():
        for name in json.loads(record.read_text()):
            (folder / name).unlink(missing_ok=True)
    queue, seen, files, skipped = list(slugs), set(), [], []
    while queue:
        project = queue.pop(0)
        if project in seen: continue
        seen.add(project)
        r = requests.get(f"https://api.modrinth.com/v2/project/{project}/version", headers=UA, timeout=30,
                         params={"loaders": '["fabric"]', "game_versions": json.dumps([mc])})
        if not r.ok or not r.json():
            skipped.append(project); continue
        version = r.json()[0]
        seen.add(version["project_id"])
        f = next((x for x in version["files"] if x["primary"]), version["files"][0])
        job.status.emit("Downloading " + f["filename"])
        data = requests.get(f["url"], headers=UA, timeout=120).content
        if hashlib.sha1(data).hexdigest() != f["hashes"]["sha1"]:
            raise RuntimeError("Bad download: " + f["filename"])
        name = Path(f["filename"]).name
        (folder / name).write_bytes(data); files.append(name)
        record.write_text(json.dumps(files))
        queue += [d["project_id"] for d in version["dependencies"]
                  if d["dependency_type"] == "required" and d["project_id"]]
    record.write_text(json.dumps(files))
    return skipped

class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.account = None; self.boxes = {}
        self.setWindowTitle("Imperium Launcher"); self.resize(620, 620)
        lay = QVBoxLayout(self)
        title = QLabel("⚔ THE IMPERIUM OF MAN ⚔"); title.setObjectName("title")
        title.setAlignment(Qt.AlignCenter); lay.addWidget(title)
        self.login_btn = self.button("Sign in with Microsoft", self.login, lay)

        tabs = QTabWidget(); lay.addWidget(tabs)
        for tab, mods in MODULES.items():
            page = QWidget(); col = QVBoxLayout(page)
            for label, slug in mods:
                box = QCheckBox(label); self.boxes[slug] = box; col.addWidget(box)
            if tab == "Cosmetics":
                self.button("Upload skin (PNG)", self.upload_skin, col)
                self.button("Choose your cape", self.choose_cape, col)
            col.addStretch(); tabs.addTab(page, tab)

        row = QHBoxLayout(); lay.addLayout(row)
        self.version = QComboBox()
        self.ram = QSpinBox(); self.ram.setRange(2, 16); self.ram.setValue(4); self.ram.setSuffix(" GB RAM")
        row.addWidget(self.version, 1); row.addWidget(self.ram)
        self.bar = QProgressBar(); lay.addWidget(self.bar)
        self.info = QLabel("Sign in to begin."); self.info.setWordWrap(True); lay.addWidget(self.info)
        self.play_btn = self.button("Play", self.play, lay); self.play_btn.setObjectName("play")

        try:
            self.version.addItems([v["id"] for v in mll.utils.get_version_list() if v["type"] == "release"])
            saved = json.loads((ROOT / "settings.json").read_text())
            self.version.setCurrentText(saved["version"]); self.ram.setValue(saved["ram"])
            for slug in saved["mods"]:
                if slug in self.boxes: self.boxes[slug].setChecked(True)
        except FileNotFoundError: pass
        except Exception as e: self.info.setText(f"Could not load: {e}")

    def button(self, text, fn, layout):
        b = QPushButton(text); b.clicked.connect(lambda: fn()); layout.addWidget(b); return b

    def error(self, msg):
        self.play_btn.setEnabled(True); self.info.setText("Failed: " + msg)

    def login(self):
        if not CLIENT_ID:
            return self.error("put your client ID in client_id.txt next to the launcher, then reopen it.")
        url, state, verifier = mll.microsoft_account.get_secure_login_data(CLIENT_ID, REDIRECT)
        import webbrowser; webbrowser.open(url)
        back, ok = QInputDialog.getText(self, "Sign in",
            "After signing in, paste the address your browser ends on:")
        if not ok: return
        try:
            code = mll.microsoft_account.parse_auth_code_url(back, state)
            self.account = mll.microsoft_account.complete_login(CLIENT_ID, None, REDIRECT, code, verifier)
            self.login_btn.setText("Signed in as " + self.account["name"])
            self.info.setText("Ready.")
        except Exception as e: self.error(str(e))

    def auth(self):
        return {"Authorization": "Bearer " + self.account["access_token"]}

    def upload_skin(self):
        if not self.account: return self.error("sign in first.")
        path, _ = QFileDialog.getOpenFileName(self, "Skin", "", "PNG (*.png)")
        if not path: return
        slim = QMessageBox.question(self, "Model", "Use slim arms?") == QMessageBox.Yes
        with open(path, "rb") as f:
            r = requests.post(SKINS + "skins", headers=self.auth(), timeout=30,
                data={"variant": "slim" if slim else "classic"}, files={"file": ("skin.png", f, "image/png")})
        self.info.setText("Skin changed." if r.ok else f"Skin upload failed ({r.status_code}).")

    def choose_cape(self):
        if not self.account: return self.error("sign in first.")
        capes = {c.get("alias", c["id"]): c["id"] for c in self.account.get("capes", [])}
        if not capes: return self.info.setText("Your account owns no capes.")
        name, ok = QInputDialog.getItem(self, "Capes", "Cape:", list(capes), editable=False)
        if ok:
            r = requests.put(SKINS + "capes/active", headers=self.auth(), json={"capeId": capes[name]}, timeout=30)
            self.info.setText("Cape equipped." if r.ok else f"Cape change failed ({r.status_code}).")

    def play(self):
        if not self.account: return self.error("sign in first.")
        mc, ram, acc = self.version.currentText(), self.ram.value(), self.account
        slugs = [s for s, b in self.boxes.items() if b.isChecked()]
        ROOT.mkdir(exist_ok=True)
        (ROOT / "settings.json").write_text(json.dumps({"version": mc, "ram": ram, "mods": slugs}))

        def work(job):
            total = [1]
            cb = {"setStatus": job.status.emit, "setMax": lambda m: total.__setitem__(0, m or 1),
                  "setProgress": lambda v: job.progress.emit(int(v * 100 / total[0]))}
            game = ROOT / "instances" / mc
            mll.install.install_minecraft_version(mc, str(ROOT), callback=cb)
            launch_id = mc
            if slugs:
                fabric = mll.mod_loader.get_mod_loader("fabric")
                launch_id = fabric.install(mc, str(ROOT), callback=cb)
            skipped = install_mods(job, slugs + (["fabric-api"] if slugs else []), mc, game / "mods")
            cmd = mll.command.get_minecraft_command(launch_id, str(ROOT), {
                "username": acc["name"], "uuid": acc["id"], "token": acc["access_token"],
                "jvmArguments": [f"-Xmx{ram}G"], "gameDirectory": str(game)})
            subprocess.Popen(cmd, cwd=game if game.exists() else ROOT)
            return skipped

        self.play_btn.setEnabled(False)
        self.job = Job(work)
        self.job.status.connect(self.info.setText); self.job.progress.connect(self.bar.setValue)
        self.job.failed.connect(self.error); self.job.done.connect(self.finished)
        self.job.start()

    def finished(self, skipped):
        self.play_btn.setEnabled(True)
        self.info.setText("Game started." + (f" Not available for this version: {', '.join(skipped)}" if skipped else ""))

if __name__ == "__main__":
    app = QApplication(sys.argv); app.setStyleSheet(STYLE)
    w = Launcher(); w.show(); sys.exit(app.exec())
