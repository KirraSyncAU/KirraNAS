"""KirraNAS Agent for Windows (sample) — multi-NAS tabs, sync schedule, tray.

Run:  python kirranas_agent.py            (GUI)
      python kirranas_agent.py --once --dry-run   (headless check)
Config: %ProgramData%\\KirraNASAgent\\config.json on Windows,
        ~/.config/kirranas-agent/config.json elsewhere.
Passwords are never stored in config — Windows Credential Manager / DPAPI
is the planned store; sample uses the signed-in user's SMB access.
Concept, idea and project management — Rasel Mahmud. MIT (c) Rasel Mahmud.
"""
from __future__ import annotations
import argparse, json, os, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from sync_engine import Nas, Pair, run

VERSION = "0.1.1-sample"
THEMES = {  # Kirra standard themes
    "Purple":   {"bg": "#1e1433", "fg": "#f3efff", "accent": "#7c3aed"},
    "White":    {"bg": "#ffffff", "fg": "#1c1c22", "accent": "#7c3aed"},
    "Kirra":    {"bg": "#f6f4fb", "fg": "#241b3a", "accent": "#7c3aed"},
    "Midnight": {"bg": "#0b1020", "fg": "#e6ebff", "accent": "#4f7cff"},
    "Ocean":    {"bg": "#062a33", "fg": "#e2f6fb", "accent": "#0ea5b7"},
}

def config_path() -> Path:
    base = os.environ.get("ProgramData") or str(Path.home() / ".config")
    p = Path(base) / ("KirraNASAgent" if os.environ.get("ProgramData") else "kirranas-agent")
    p.mkdir(parents=True, exist_ok=True)
    return p / "config.json"

def load_config():
    p = config_path()
    if p.exists():
        data = json.loads(p.read_text())
        return data.get("theme", "Purple"), [
            Nas(pairs=[Pair(**x) for x in n.pop("pairs", [])], **n)
            for n in data.get("nas", [])]
    return "Purple", [Nas(name="My KirraNAS", address="kirranas.local",
                          schedule_minutes=60,
                          pairs=[Pair(source=str(Path.home() / "Documents"),
                                      dest=r"\\kirranas\home\Documents")])]

def save_config(theme, nas_list):
    data = {"theme": theme, "nas": [
        {**{k: v for k, v in vars(n).items() if k != "pairs"},
         "pairs": [vars(x) for x in n.pairs]} for n in nas_list]}
    config_path().write_text(json.dumps(data, indent=2))

def headless(dry_run=True):
    _theme, nas_list = load_config()
    for nas in nas_list:
        print(f"[{nas.name}] schedule every {nas.schedule_minutes} min"
              f"{' (paused)' if nas.paused else ''}")
        for pair in nas.pairs:
            print(" ", run(pair, dry_run=dry_run,
                           log=lambda a, b: print("  •", a)))
    return 0

def gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    theme_name, nas_list = load_config()
    root = tk.Tk(); root.title(f"KirraNAS Agent {VERSION}")
    root.geometry("980x640")
    style = ttk.Style()
    log_lines = []

    header = ttk.Frame(root); header.pack(fill="x", padx=10, pady=8)
    ttk.Label(header, text="🟣 KirraNAS Agent — sync this PC to your NAS",
              font=("Segoe UI", 14, "bold")).pack(side="left")
    theme_var = tk.StringVar(value=theme_name)
    ttk.Label(header, text="Theme").pack(side="right")
    theme_box = ttk.Combobox(header, textvariable=theme_var, width=11,
                             values=list(THEMES), state="readonly")
    theme_box.pack(side="right", padx=6)

    tabs = ttk.Notebook(root); tabs.pack(fill="both", expand=True, padx=10)
    progress = ttk.Progressbar(root, mode="determinate"); progress.pack(fill="x", padx=10, pady=4)
    status = ttk.Label(root, text="Ready"); status.pack(anchor="w", padx=10)
    log_box = tk.Listbox(root, height=7); log_box.pack(fill="both", padx=10, pady=6)

    def log(plain, detail=""):
        log_lines.append((plain, detail))
        root.after(0, lambda: (log_box.insert("end", plain), log_box.see("end")))

    def apply_theme(*_):
        t = THEMES[theme_var.get()]
        root.configure(bg=t["bg"]); log_box.configure(bg=t["bg"], fg=t["fg"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        save_config(theme_var.get(), nas_list)
    theme_box.bind("<<ComboboxSelected>>", apply_theme)

    def build_tab(nas):
        frame = ttk.Frame(tabs); tabs.add(frame, text=f"🗄 {nas.name}")
        fields = {}
        rows = [("NAS name", nas.name), ("Address", nas.address),
                ("Share (\\\\NAS\\share)", nas.share), ("Username", nas.username),
                ("Sync every (minutes, 0=manual)", str(nas.schedule_minutes))]
        for i, (label, val) in enumerate(rows):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky="w", padx=8, pady=3)
            e = ttk.Entry(frame, width=52); e.insert(0, val)
            e.grid(row=i, column=1, sticky="w"); fields[label] = e
            if label.startswith("Share"):
                def browse_share(entry=e):
                    chosen = filedialog.askdirectory(
                        title="Choose NAS share folder",
                        initialdir=entry.get() or None)
                    if chosen:
                        entry.delete(0, "end"); entry.insert(0, chosen)
                ttk.Button(frame, text="📁 Browse…", command=browse_share).grid(
                    row=i, column=2, sticky="w", padx=4)
        ttk.Label(frame, text="Folder pairs (PC → NAS)").grid(
            row=len(rows), column=0, sticky="w", padx=8, pady=6)
        pair_box = tk.Listbox(frame, width=88, height=6)
        pair_box.grid(row=len(rows) + 1, column=0, columnspan=3, padx=8)
        for p in nas.pairs:
            pair_box.insert("end", f"{p.source}  →  {p.dest}")

        def read_fields():
            nas.name = fields["NAS name"].get().strip() or nas.name
            nas.address = fields["Address"].get().strip()
            nas.share = fields[r"Share (\\NAS\share)"].get().strip()
            nas.username = fields["Username"].get().strip()
            nas.schedule_minutes = int(fields["Sync every (minutes, 0=manual)"].get() or 0)
            save_config(theme_var.get(), nas_list)

        # Pair editor: type or Browse (folder or file) on both sides
        editor = ttk.Frame(frame)
        editor.grid(row=len(rows) + 2, column=0, columnspan=3, sticky="w", padx=8)
        pair_entries = {}
        for r, (key, label) in enumerate(
                [("source", "PC folder/file"), ("dest", "NAS folder")]):
            ttk.Label(editor, text=label).grid(row=r, column=0, sticky="w", pady=2)
            e = ttk.Entry(editor, width=52); e.grid(row=r, column=1, sticky="w")
            pair_entries[key] = e
            def browse_folder(entry=e, title=label):
                chosen = filedialog.askdirectory(
                    title=f"Choose {title}", initialdir=entry.get() or None)
                if chosen:
                    entry.delete(0, "end"); entry.insert(0, chosen)
            def browse_file(entry=e, title=label):
                chosen = filedialog.askopenfilename(title=f"Choose {title} file")
                if chosen:
                    entry.delete(0, "end"); entry.insert(0, chosen)
            ttk.Button(editor, text="📁 Browse folder…",
                       command=browse_folder).grid(row=r, column=2, padx=4)
            ttk.Button(editor, text="📄 Browse file…",
                       command=browse_file).grid(row=r, column=3, padx=4)

        def refresh_pairs():
            pair_box.delete(0, "end")
            for pr in nas.pairs:
                pair_box.insert("end", f"{pr.source}  →  {pr.dest}")

        def add_pair():
            src = pair_entries["source"].get().strip()
            dst = pair_entries["dest"].get().strip()
            if not src or not dst:
                messagebox.showinfo("KirraNAS Agent",
                    "Pick a PC folder/file and a NAS folder first — use Browse…")
                return
            nas.pairs.append(Pair(source=src, dest=dst))
            refresh_pairs(); read_fields()
            log(f"Folder pair added on {nas.name}", f"{src} -> {dst}")

        def edit_pair():
            sel = pair_box.curselection()
            if not sel: return
            pr = nas.pairs[sel[0]]
            for key, val in (("source", pr.source), ("dest", pr.dest)):
                pair_entries[key].delete(0, "end"); pair_entries[key].insert(0, val)

        def remove_pair():
            sel = pair_box.curselection()
            if not sel: return
            removed = nas.pairs.pop(sel[0]); refresh_pairs(); read_fields()
            log(f"Folder pair removed on {nas.name}",
                f"{removed.source} -> {removed.dest}")
        pair_box.bind("<Double-Button-1>", lambda _e: edit_pair())

        def sync_now(dry):
            read_fields()
            def work():
                for pair in nas.pairs:
                    run(pair, dry_run=dry, log=log, progress=lambda d, t, n:
                        root.after(0, lambda: (progress.configure(maximum=t, value=d),
                                               status.configure(text=f"{n} ({d}/{t})"))))
                root.after(0, lambda: status.configure(
                    text="Done — see Agent Actions log below"))
            threading.Thread(target=work, daemon=True).start()

        btns = ttk.Frame(frame); btns.grid(row=len(rows) + 3, column=0, columnspan=3, pady=8)
        ttk.Button(btns, text="＋ Add folder pair", command=add_pair).pack(side="left", padx=4)
        ttk.Button(btns, text="✏ Edit selected", command=edit_pair).pack(side="left", padx=4)
        ttk.Button(btns, text="🗑 Remove selected", command=remove_pair).pack(side="left", padx=4)
        ttk.Button(btns, text="🔍 Dry-run (preview)", command=lambda: sync_now(True)).pack(side="left", padx=4)
        ttk.Button(btns, text="▶ Sync now", command=lambda: sync_now(False)).pack(side="left", padx=4)
        pause_var = tk.BooleanVar(value=nas.paused)
        ttk.Checkbutton(btns, text="⏸ Pause schedule", variable=pause_var,
                        command=lambda: (setattr(nas, "paused", pause_var.get()), read_fields())
                        ).pack(side="left", padx=4)
        ttk.Label(frame, text="Safe: never deletes on NAS · conflicts kept as copies · "
                              "SHA-256 verified · password never stored in config"
                  ).grid(row=len(rows) + 4, column=0, columnspan=3, sticky="w", padx=8)

    for nas in nas_list:
        build_tab(nas)
    def add_nas():
        nas = Nas(name=f"KirraNAS {len(nas_list) + 1}")
        nas_list.append(nas); build_tab(nas); save_config(theme_var.get(), nas_list)
        log(f"NAS tab added: {nas.name}")
    ttk.Button(header, text="＋ Add NAS", command=add_nas).pack(side="right", padx=6)

    # Scheduler: per-NAS interval, checked each minute
    last = {id(n): 0.0 for n in nas_list}
    def scheduler():
        while True:
            time.sleep(60)
            for nas in nas_list:
                if nas.paused or not nas.schedule_minutes: continue
                if time.time() - last.get(id(nas), 0) >= nas.schedule_minutes * 60:
                    last[id(nas)] = time.time()
                    log(f"Scheduled sync started: {nas.name}")
                    for pair in nas.pairs:
                        run(pair, dry_run=False, log=log)
    threading.Thread(target=scheduler, daemon=True).start()

    # Tray (optional pystray; app works without it)
    try:
        import pystray
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (64, 64), THEMES[theme_var.get()]["accent"])
        ImageDraw.Draw(img).text((22, 22), "K", fill="white")
        icon = pystray.Icon("KirraNAS Agent", img, "KirraNAS Agent",
                            menu=pystray.Menu(
                                pystray.MenuItem("Open", lambda: root.after(0, root.deiconify)),
                                pystray.MenuItem("Sync all now", lambda: log("Tray: sync all requested")),
                                pystray.MenuItem("Exit", lambda: (icon.stop(), root.after(0, root.destroy)))))
        threading.Thread(target=icon.run, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", root.withdraw)  # close = minimise to tray
    except Exception:
        pass
    apply_theme()
    log("KirraNAS Agent ready (sample)", f"version {VERSION}")
    root.mainloop()
    return 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    raise SystemExit(headless(dry_run=True) if a.once else gui())
