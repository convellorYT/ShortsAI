# -*- coding: utf-8 -*-
"""Actualizador seguro de ShortsAI. Solo reemplaza archivos incluidos en latest.json."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import quote
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

OWNER = "convellorYT"
REPO = "ShortsAI"
BRANCH = "main"
RAW = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}"
APP_DIR = Path(__file__).resolve().parent
MANIFEST_URL = f"{RAW}/latest.json"
PROTECTED = {".venv", "cuda-libs", "resultados", "clips", "clips_subtitulados", "modelos", "__pycache__"}
MAX_FILE_BYTES = 20 * 1024 * 1024


def http_get(url, timeout=30):
    request = urllib.request.Request(url, headers={"User-Agent": "ShortsAI-Updater/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def load_manifest():
    data = json.loads(http_get(MANIFEST_URL).decode("utf-8"))
    if data.get("app") != "ShortsAI" or not isinstance(data.get("files"), list):
        raise ValueError("El manifiesto remoto no es válido.")
    version = data.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("El manifiesto no contiene versión.")
    safe = []
    for name in data["files"]:
        if not isinstance(name, str) or Path(name).name != name or name in ("", ".", ".."):
            raise ValueError(f"Ruta no permitida en el manifiesto: {name!r}")
        if name in PROTECTED or name.lower().endswith((".exe", ".dll", ".bat")) and name != "Iniciar ShortsAI.bat":
            raise ValueError(f"Archivo bloqueado en el manifiesto: {name}")
        safe.append(name)
    return data, safe


def local_version():
    path = APP_DIR / "version.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("version", "0.1.0")
    except Exception:
        return "0.1.0"


def version_tuple(value):
    try:
        return tuple(int(part) for part in value.split("."))
    except Exception:
        return (0,)


def download_update(files):
    stage = Path(tempfile.mkdtemp(prefix="shortsai_update_"))
    try:
        for name in files:
            payload = http_get(f"{RAW}/{quote(name, safe='')}")
            if len(payload) > MAX_FILE_BYTES:
                raise ValueError(f"{name} supera el tamaño máximo permitido.")
            target = stage / name
            target.write_bytes(payload)
        return stage
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def apply_update(manifest, files, stage):
    backup = APP_DIR / "backups" / datetime.now().strftime("%Y%m%d_%H%M%S")
    backup.mkdir(parents=True, exist_ok=True)
    replaced = []
    try:
        for name in files:
            source = stage / name
            destination = APP_DIR / name
            if destination.exists():
                shutil.copy2(destination, backup / name)
            temporary = destination.with_suffix(destination.suffix + ".new")
            shutil.copy2(source, temporary)
            os.replace(temporary, destination)
            replaced.append(name)
        version_path = APP_DIR / "version.json"
        if version_path.exists():
            shutil.copy2(version_path, backup / "version.json")
        temp_version = version_path.with_suffix(".json.new")
        temp_version.write_text(json.dumps({
            "app": "ShortsAI",
            "version": manifest["version"],
            "updated_at": datetime.now().isoformat(timespec="seconds")
        }, indent=2), encoding="utf-8")
        os.replace(temp_version, version_path)
    except Exception:
        for name in reversed(replaced):
            old = backup / name
            current = APP_DIR / name
            if old.exists():
                shutil.copy2(old, current)
            elif current.exists():
                current.unlink()
        raise
    return backup


def check_and_update(log=print):
    manifest, files = load_manifest()
    current = local_version()
    remote = manifest["version"]
    log(f"Versión instalada: {current}")
    log(f"Versión publicada: {remote}")
    if version_tuple(remote) <= version_tuple(current):
        return False, current, None
    log("Descargando archivos...")
    stage = download_update(files)
    try:
        backup = apply_update(manifest, files, stage)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return True, remote, backup


def main():
    root = tk.Tk()
    root.title("ShortsAI Updater")
    root.geometry("520x300")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="ShortsAI Updater", font=("Segoe UI", 18, "bold")).pack(anchor="w")
    status = tk.StringVar(value="Listo para buscar actualizaciones.")
    ttk.Label(frame, textvariable=status, wraplength=470).pack(anchor="w", pady=12)
    output = tk.Text(frame, height=8, state="disabled", wrap="word")
    output.pack(fill="both", expand=True)

    def log(message):
        output.configure(state="normal")
        output.insert("end", str(message) + "\n")
        output.see("end")
        output.configure(state="disabled")
        root.update_idletasks()

    def run():
        button.configure(state="disabled")
        status.set("Comprobando GitHub...")
        try:
            changed, version, backup = check_and_update(log)
            if changed:
                status.set(f"Actualizado a {version}. Copia de seguridad: {backup.name}")
                messagebox.showinfo("ShortsAI", f"Actualización completada a {version}.\nCopia de seguridad: {backup}")
            else:
                status.set(f"Ya tienes la última versión ({version}).")
                messagebox.showinfo("ShortsAI", f"Ya tienes la última versión ({version}).")
        except Exception as exc:
            status.set("No se pudo completar la actualización.")
            log(f"ERROR: {type(exc).__name__}: {exc}")
            messagebox.showerror("Actualizador", str(exc))
        finally:
            button.configure(state="normal")

    button = ttk.Button(frame, text="BUSCAR ACTUALIZACIONES", command=run)
    button.pack(fill="x", pady=(12, 0))
    root.mainloop()


if __name__ == "__main__":
    main()
