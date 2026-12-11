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

def show_message(title, message):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(title, message)
        root.destroy()
    except Exception:
        pass

def schedule_cleanup(path):
    # Windows no permite borrar el ejecutable helper mientras sigue en uso.
    # Un cmd independiente espera a que termine y elimina solo su carpeta temporal.
    subprocess.Popen(
        ["cmd.exe", "/c", "timeout", "/t", "4", "/nobreak", ">", "nul", "&", "rmdir", "/s", "/q", str(path)],
        close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )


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
    parser.add_argument("--pid", type=int)
    parser.add_argument("--target")
    parser.add_argument("--stage")
    parser.add_argument("--preserve", default="resultados;backups;config_subtitulos.json;modelos;cuda-libs")
    args = parser.parse_args()
    if not args.pid or not args.target or not args.stage:
        show_message("Actualizador de ShortsAI",
                     "Este archivo es un componente interno. Para actualizar, abre ShortsAI y pulsa «Actualizar ShortsAI».")
        return 0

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
    # Mantener únicamente la copia de seguridad más reciente.
    for old_backup in target.parent.glob(target.name + ".backup-*"):
        if old_backup != backup:
            shutil.rmtree(old_backup, ignore_errors=True)
    schedule_cleanup(stage.parent)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        show_message("Error al actualizar ShortsAI", str(exc))
        raise
