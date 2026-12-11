# -*- coding: utf-8 -*-
"""Helper externo para sustituir ShortsAI cuando la aplicación ya se ha cerrado."""
import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def wait_for_process_exit(pid):
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        finally:
            kernel32.CloseHandle(handle)
    else:
        while True:
            try:
                os.kill(int(pid), 0)
                time.sleep(0.5)
            except OSError:
                return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--target", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--preserve", default="resultados;backups;config_subtitulos.json;modelos;cuda-libs")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    stage = Path(args.stage).resolve()
    if not (stage / "ShortsAI.exe").is_file() or not (stage / "_internal").is_dir():
        raise RuntimeError("El paquete descargado no contiene ShortsAI.exe y _internal.")
    wait_for_process_exit(args.pid)

    backup = target.with_name(target.name + ".backup-" + time.strftime("%Y%m%d-%H%M%S"))
    preserved = [name for name in args.preserve.split(";") if name]
    moved = False
    try:
        os.replace(target, backup)
        moved = True
        target.mkdir(parents=True)
        for name in preserved:
            old = backup / name
            if old.exists():
                destination = target / name
                if old.is_dir():
                    shutil.copytree(old, destination, dirs_exist_ok=True)
                else:
                    shutil.copy2(old, destination)
        shutil.copytree(stage, target, dirs_exist_ok=True)
        if not (target / "ShortsAI.exe").is_file():
            raise RuntimeError("No se encontró ShortsAI.exe después de instalar.")
    except Exception:
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        if moved and backup.exists():
            os.replace(backup, target)
        raise

    subprocess.Popen([str(target / "ShortsAI.exe")], cwd=str(target), close_fds=True)
    # Conservamos la copia anterior por si el usuario necesita recuperar datos.
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("Actualización de ShortsAI", str(exc))
            root.destroy()
        except Exception:
            pass
        raise
