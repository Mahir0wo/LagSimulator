#!/usr/bin/env python3
"""
Lag Simulator - Cible uniquement les jeux, pas Discord/browser/etc.

Prérequis:
    pip install pydivert psutil
    Lancer en tant qu'Administrateur
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import random
import ctypes
import sys

try:
    import pydivert
    PYDIVERT_AVAILABLE = True
except ImportError:
    PYDIVERT_AVAILABLE = False

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join(sys.argv), None, 1)
    sys.exit()


# Filtres WinDivert pour les jeux populaires
GAME_PRESETS: dict[str, str | None] = {
    "— Choisir un jeu —":  None,
    # Discord voix/vidéo : UDP 443 (QUIC) + ports médias 50000-65535
    "Discord (Voix/Vidéo)": (
        "udp and ("
        "udp.DstPort == 443 or udp.SrcPort == 443 or "
        "(udp.DstPort >= 50000 and udp.DstPort <= 65535) or "
        "(udp.SrcPort >= 50000 and udp.SrcPort <= 65535)"
        ")"
    ),
    "Fortnite":             "udp and (udp.DstPort >= 9000 and udp.DstPort <= 9100)",
    "Valorant":             "udp and (udp.DstPort >= 7000 and udp.DstPort <= 8999)",
    "CS2 / CS:GO":          "udp and (udp.DstPort >= 27015 and udp.DstPort <= 27030)",
    "Warzone / MW3":        "udp and (udp.DstPort == 3074 or (udp.DstPort >= 27014 and udp.DstPort <= 27050))",
    "Apex Legends":         "udp and (udp.DstPort >= 37000 and udp.DstPort <= 37016)",
    "Overwatch 2":          "udp and (udp.DstPort == 5060 or udp.DstPort == 5062 or udp.DstPort == 3724)",
    "R6 Siege":             "udp and (udp.DstPort >= 10000 and udp.DstPort <= 10099)",
    "Rocket League":        "udp and udp.DstPort == 7777",
    "Minecraft (Bedrock)":  "udp and udp.DstPort == 19132",
    "GTA Online":           "udp and udp.DstPort == 6672",
}


class ProcessPortTracker:
    """Raffraîchit en boucle les ports UDP actifs d'un processus cible."""

    def __init__(self):
        self._pid: int | None = None
        self._ports: set[int] = set()
        self._lock = threading.Lock()
        self._active = False

    def start(self, pid: int):
        self._pid = pid
        self._active = True
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self._active = False
        self._pid = None
        with self._lock:
            self._ports.clear()

    def _loop(self):
        while self._active:
            self._refresh()
            time.sleep(2)

    def _refresh(self):
        if not self._pid:
            return
        ports: set[int] = set()
        try:
            proc = psutil.Process(self._pid)
            for conn in proc.net_connections(kind="udp"):
                if conn.laddr and conn.laddr.port:
                    ports.add(conn.laddr.port)
        except Exception:
            pass
        with self._lock:
            self._ports = ports

    def should_delay(self, src_port: int, dst_port: int) -> bool:
        with self._lock:
            return src_port in self._ports or dst_port in self._ports

    @property
    def tracked_ports(self) -> set[int]:
        with self._lock:
            return set(self._ports)


class ProcessPickerDialog(tk.Toplevel):
    """Fenêtre de sélection de processus."""

    def __init__(self, parent: tk.Tk):
        super().__init__(parent)
        self.title("Choisir un processus")
        self.geometry("380x440")
        self.grab_set()
        self.result: tuple[int, str] | None = None  # (pid, name)
        self._all_procs: list[tuple[str, int]] = []
        self._build()
        self._load()

    def _build(self):
        ttk.Label(self, text="Processus actifs :", padding=(8, 8, 8, 2)).pack(anchor=tk.W)

        search_frame = ttk.Frame(self)
        search_frame.pack(fill=tk.X, padx=8, pady=(0, 4))
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._filter())
        ttk.Entry(search_frame, textvariable=self._search_var).pack(fill=tk.X)

        list_frame = ttk.Frame(self)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=8)
        sb = ttk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._listbox = tk.Listbox(list_frame, yscrollcommand=sb.set, font=("Consolas", 9))
        self._listbox.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self._listbox.yview)

        btn_row = ttk.Frame(self)
        btn_row.pack(fill=tk.X, padx=8, pady=8)
        ttk.Button(btn_row, text="Rafraîchir", command=self._load).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Sélectionner", command=self._confirm).pack(side=tk.RIGHT)

    def _load(self):
        procs: list[tuple[str, int]] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                name = proc.info["name"] or ""
                pid = proc.info["pid"]
                if name:
                    procs.append((name, pid))
            except Exception:
                pass
        self._all_procs = sorted(procs, key=lambda x: x[0].lower())
        self._filter()

    def _filter(self):
        q = self._search_var.get().lower()
        self._listbox.delete(0, tk.END)
        for name, pid in self._all_procs:
            if q in name.lower():
                self._listbox.insert(tk.END, f"{pid:>6}  {name}")

    def _confirm(self):
        sel = self._listbox.curselection()
        if not sel:
            return
        text = self._listbox.get(sel[0])
        pid = int(text.split()[0])
        name = text.split(maxsplit=1)[1].strip()
        self.result = (pid, name)
        self.destroy()


class LagSimulator:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Lag Simulator")
        self.root.resizable(False, False)

        self.running = False
        self.packet_queue: list = []
        self.lock = threading.Lock()
        self.divert_handle: "pydivert.WinDivert | None" = None
        self.port_tracker = ProcessPortTracker()
        self._selected_pid: int | None = None

        self.delayed_count = 0
        self.dropped_count = 0

        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=16)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="Lag Simulator", font=("Segoe UI", 13, "bold")).pack(pady=(0, 10))

        # --- Latence ---
        lat_f = ttk.LabelFrame(main, text="Latence ajoutée", padding=8)
        lat_f.pack(fill=tk.X, pady=4)
        self.latency_var = tk.IntVar(value=50)
        lat_lbl = ttk.Label(lat_f, text="50 ms", width=8, anchor=tk.E)
        lat_lbl.pack(side=tk.RIGHT)
        ttk.Scale(lat_f, from_=0, to=500, variable=self.latency_var, orient=tk.HORIZONTAL,
                  command=lambda v: lat_lbl.config(text=f"{int(float(v))} ms")
                  ).pack(fill=tk.X, side=tk.LEFT, expand=True)

        # --- Perte de paquets ---
        loss_f = ttk.LabelFrame(main, text="Perte de paquets", padding=8)
        loss_f.pack(fill=tk.X, pady=4)
        self.loss_var = tk.IntVar(value=0)
        loss_lbl = ttk.Label(loss_f, text="0 %", width=8, anchor=tk.E)
        loss_lbl.pack(side=tk.RIGHT)
        ttk.Scale(loss_f, from_=0, to=30, variable=self.loss_var, orient=tk.HORIZONTAL,
                  command=lambda v: loss_lbl.config(text=f"{int(float(v))} %")
                  ).pack(fill=tk.X, side=tk.LEFT, expand=True)

        # --- Ciblage ---
        tgt_f = ttk.LabelFrame(main, text="Ciblage  (Discord / browser non affectés)", padding=8)
        tgt_f.pack(fill=tk.X, pady=4)
        self.mode_var = tk.StringVar(value="preset")

        # Preset jeu
        row1 = ttk.Frame(tgt_f)
        row1.pack(fill=tk.X, pady=2)
        ttk.Radiobutton(row1, text="Jeu preset :", variable=self.mode_var, value="preset").pack(side=tk.LEFT)
        self.preset_var = tk.StringVar(value="— Choisir un jeu —")
        ttk.Combobox(row1, textvariable=self.preset_var, values=list(GAME_PRESETS.keys()),
                     state="readonly", width=24).pack(side=tk.LEFT, padx=6)

        # Par processus
        row2 = ttk.Frame(tgt_f)
        row2.pack(fill=tk.X, pady=2)
        ttk.Radiobutton(row2, text="Processus :", variable=self.mode_var, value="process").pack(side=tk.LEFT)
        self.proc_name_var = tk.StringVar(value="aucun sélectionné")
        self._proc_lbl = ttk.Label(row2, textvariable=self.proc_name_var, foreground="#888", width=22)
        self._proc_lbl.pack(side=tk.LEFT, padx=6)
        ttk.Button(row2, text="Choisir...", command=self._pick_process, width=10).pack(side=tk.LEFT)

        # Ports custom
        row3 = ttk.Frame(tgt_f)
        row3.pack(fill=tk.X, pady=2)
        ttk.Radiobutton(row3, text="Ports :", variable=self.mode_var, value="ports").pack(side=tk.LEFT)
        self.ports_var = tk.StringVar(value="27015, 27016")
        ttk.Entry(row3, textvariable=self.ports_var, width=28).pack(side=tk.LEFT, padx=6)
        ttk.Label(row3, text="(ex: 9000, 9001-9100)", foreground="#888").pack(side=tk.LEFT)

        # Tout UDP
        ttk.Radiobutton(tgt_f, text="Tout UDP  (non recommandé, affecte tout)", variable=self.mode_var, value="udp").pack(anchor=tk.W, pady=2)

        # --- Stats ---
        stats_f = ttk.LabelFrame(main, text="Stats", padding=6)
        stats_f.pack(fill=tk.X, pady=4)
        self.stats_var = tk.StringVar(value="Retardés: 0   |   Perdus: 0   |   En attente: 0")
        ttk.Label(stats_f, textvariable=self.stats_var, font=("Consolas", 9)).pack()
        self.ports_info_var = tk.StringVar(value="")
        self._ports_info_lbl = ttk.Label(stats_f, textvariable=self.ports_info_var,
                                          font=("Consolas", 8), foreground="#888")
        self._ports_info_lbl.pack()

        # --- Status + bouton ---
        self.status_var = tk.StringVar(value="Arrêté")
        self.status_label = ttk.Label(main, textvariable=self.status_var, foreground="#888")
        self.status_label.pack(pady=(8, 2))

        self.btn = ttk.Button(main, text="▶  Démarrer", command=self.toggle, width=22)
        self.btn.pack(pady=6)

        missing = []
        if not PYDIVERT_AVAILABLE:
            missing.append("pydivert")
        if not PSUTIL_AVAILABLE:
            missing.append("psutil")
        if missing:
            ttk.Label(main, text=f"⚠  pip install {' '.join(missing)}", foreground="orange").pack()

        self._tick()

    def _tick(self):
        with self.lock:
            pending = len(self.packet_queue)
        self.stats_var.set(f"Retardés: {self.delayed_count}   |   Perdus: {self.dropped_count}   |   En attente: {pending}")

        # Affiche les ports surveillés (mode processus)
        if self.running and self.mode_var.get() == "process":
            ports = self.port_tracker.tracked_ports
            if ports:
                p_str = ", ".join(str(p) for p in sorted(ports)[:8])
                if len(ports) > 8:
                    p_str += f"... (+{len(ports) - 8})"
                self.ports_info_var.set(f"Ports détectés: {p_str}")
            else:
                self.ports_info_var.set("En attente de ports UDP du jeu...")
        else:
            self.ports_info_var.set("")

        self.root.after(400, self._tick)

    # ------------------------------------------------------------------
    # Process picker
    # ------------------------------------------------------------------

    def _pick_process(self):
        if not PSUTIL_AVAILABLE:
            messagebox.showerror("Erreur", "psutil non installé.\npip install psutil")
            return
        dlg = ProcessPickerDialog(self.root)
        self.root.wait_window(dlg)
        if dlg.result:
            pid, name = dlg.result
            self._selected_pid = pid
            self.proc_name_var.set(name)
            self._proc_lbl.config(foreground="#fff")
            self.mode_var.set("process")

    # ------------------------------------------------------------------
    # Contrôle
    # ------------------------------------------------------------------

    def toggle(self):
        if self.running:
            self._stop()
        else:
            self._start()

    def _build_filter(self) -> str:
        mode = self.mode_var.get()
        if mode == "preset":
            filt = GAME_PRESETS.get(self.preset_var.get())
            return filt if filt else "udp"
        elif mode == "ports":
            parts: list[str] = []
            for token in self.ports_var.get().replace(" ", "").split(","):
                if "-" in token:
                    lo, hi = token.split("-", 1)
                    if lo.isdigit() and hi.isdigit():
                        parts.append(f"(udp.DstPort >= {lo} and udp.DstPort <= {hi})")
                elif token.isdigit():
                    parts.append(f"udp.DstPort == {token}")
            return ("udp and (" + " or ".join(parts) + ")") if parts else "udp"
        else:
            # "process" et "udp" : on capture tout UDP et on filtre en Python
            return "udp"

    def _start(self):
        if not PYDIVERT_AVAILABLE:
            messagebox.showerror("Dépendance manquante", "pip install pydivert")
            return
        if not is_admin():
            if messagebox.askyesno("Droits insuffisants", "WinDivert nécessite les droits Admin.\nRelancer ?"):
                relaunch_as_admin()
            return

        mode = self.mode_var.get()
        if mode == "preset" and GAME_PRESETS.get(self.preset_var.get()) is None:
            messagebox.showwarning("Ciblage", "Sélectionne un jeu dans la liste.")
            return
        if mode == "process":
            if not PSUTIL_AVAILABLE:
                messagebox.showerror("Erreur", "pip install psutil")
                return
            if not self._selected_pid:
                messagebox.showwarning("Ciblage", "Sélectionne un processus d'abord.")
                return
            self.port_tracker.start(self._selected_pid)

        self.running = True
        self.delayed_count = 0
        self.dropped_count = 0
        self.btn.config(text="⏹  Arrêter")
        self._set_status("En cours...", "#4CAF50")

        threading.Thread(target=self._capture_loop, daemon=True).start()
        threading.Thread(target=self._send_loop, daemon=True).start()

    def _stop(self):
        self.running = False
        self.port_tracker.stop()
        if self.divert_handle is not None:
            try:
                self.divert_handle.close()
            except Exception:
                pass
            self.divert_handle = None
        self.btn.config(text="▶  Démarrer")
        self._set_status("Arrêté", "#888")

    def _set_status(self, msg: str, color: str = "#888"):
        self.status_var.set(msg)
        self.status_label.config(foreground=color)

    # ------------------------------------------------------------------
    # Threads réseau
    # ------------------------------------------------------------------

    def _capture_loop(self):
        filt = self._build_filter()
        mode = self.mode_var.get()
        try:
            with pydivert.WinDivert(filt) as w:
                self.divert_handle = w
                for packet in w:
                    if not self.running:
                        break

                    # Mode processus : passe sans délai les paquets hors-jeu
                    if mode == "process":
                        src = getattr(packet, "src_port", 0) or 0
                        dst = getattr(packet, "dst_port", 0) or 0
                        if not self.port_tracker.should_delay(src, dst):
                            w.send(packet)
                            continue

                    # Perte de paquets
                    if self.loss_var.get() > 0 and random.random() * 100 < self.loss_var.get():
                        self.dropped_count += 1
                        continue

                    # Délai
                    delay_s = self.latency_var.get() / 1000.0
                    if delay_s <= 0:
                        w.send(packet)
                    else:
                        self.delayed_count += 1
                        with self.lock:
                            self.packet_queue.append((time.monotonic() + delay_s, packet, w))

        except Exception as exc:
            if self.running:
                self.running = False
                self.root.after(0, lambda e=exc: self._set_status(f"Erreur: {e}", "red"))
                self.root.after(0, lambda: self.btn.config(text="▶  Démarrer"))

    def _send_loop(self):
        while self.running:
            now = time.monotonic()
            with self.lock:
                ready = [(t, p, w) for t, p, w in self.packet_queue if t <= now]
                self.packet_queue = [(t, p, w) for t, p, w in self.packet_queue if t > now]
            for _, packet, w in ready:
                try:
                    w.send(packet)
                except Exception:
                    pass
            time.sleep(0.0005)


# ------------------------------------------------------------------

if __name__ == "__main__":
    root = tk.Tk()
    ttk.Style().theme_use("clam")
    LagSimulator(root)
    root.mainloop()
