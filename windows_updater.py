# -*- coding: utf-8 -*-
"""Helper externo para sustituir ShortsAI cuando la aplicación ya se ha cerrado."""
import argparse
import ctypes
import errno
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
    command = f'timeout /t 4 /nobreak >nul & rmdir /s /q "{path}"'
    subprocess.Popen(
        ["cmd.exe", "/c", command],
        close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )


def wait_for_process_exit(pid):
    if os.name == "nt":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:  # ERROR_INVALID_PARAMETER: el proceso ya terminó
                return
            raise ctypes.WinError(error)
        try:
            result = kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
            if result == 0xFFFFFFFF:  # WAIT_FAILED
                raise ctypes.WinError(ctypes.get_last_error())
            if result != 0:  # WAIT_OBJECT_0
                raise RuntimeError(f"Windows devolvió un estado inesperado al esperar al proceso {pid}: {result}")
        finally:
            kernel32.CloseHandle(handle)
    else:
        while True:
            try:
                os.kill(int(pid), 0)
                time.sleep(0.5)
            except OSError as exc:
                if exc.errno == errno.ESRCH:
                    return
                raise


def rename_with_retry(source, destination, attempts=7, delay=0.5):
    """Reintenta renombrar si Windows mantiene un bloqueo breve sobre la carpeta."""
    source, destination = Path(source), Path(destination)
    for attempt in range(attempts):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            retryable = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)
            if not retryable or attempt + 1 >= attempts:
                raise
            time.sleep(min(delay * (attempt + 1), 2.0))


def install_staged_update(target, stage, preserved):
    """Sustituye la instalación de forma transaccional y nunca borra el original si no pudo moverlo."""
    target, stage = Path(target).resolve(), Path(stage).resolve()
    if not target.is_dir():
        raise RuntimeError(f"No se encuentra la carpeta instalada de ShortsAI: {target}")
    if not (stage / "ShortsAI.exe").is_file() or not (stage / "_internal").is_dir():
        raise RuntimeError("El paquete descargado no contiene ShortsAI.exe y _internal.")
    for name in preserved:
        if Path(name).name != name or name in ("", ".", ".."):
            raise ValueError(f"Nombre no permitido en la lista de datos conservados: {name!r}")

    suffix = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000_000:09d}"
    backup = target.with_name(target.name + ".backup-" + suffix)
    try:
        rename_with_retry(target, backup)
    except PermissionError as exc:
        raise RuntimeError(
            "Windows sigue denegando el cambio de nombre de la carpeta de ShortsAI "
            f"después de varios intentos: {target}. La instalación original se ha dejado intacta. "
            "Cierra ShortsAI y vuelve a intentarlo; si continúa, comprueba los permisos de escritura "
            "de la unidad y que ningún antivirus esté bloqueando la carpeta."
        ) from exc

    try:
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
    except Exception as install_error:
        try:
            if target.exists():
                shutil.rmtree(target)
            rename_with_retry(backup, target)
        except Exception as rollback_error:
            raise RuntimeError(
                f"Falló la instalación ({install_error}) y no se pudo restaurar automáticamente. "
                f"La copia anterior sigue en {backup}; no la borres."
            ) from rollback_error
        raise
    return backup


def cleanup_update_backups(target):
    """Elimina los respaldos de versiones instaladas junto a esta carpeta."""
    target = Path(target).resolve()
    removed = []
    for backup in target.parent.glob(target.name + ".backup-*"):
        if not backup.is_dir():
            continue
        try:
            shutil.rmtree(backup)
            removed.append(backup)
        except FileNotFoundError:
            pass
    return removed


def finalize_successful_update(target, backup, process, startup_delay=5):
    """Retira las copias anteriores solo cuando la nueva aplicación sigue abierta."""
    target, backup = Path(target).resolve(), Path(backup).resolve()
    time.sleep(max(0, startup_delay))
    if process.poll() is not None:
        if target.exists():
            shutil.rmtree(target)
        rename_with_retry(backup, target)
        return False

    for old_backup in target.parent.glob(target.name + ".backup-*"):
        try:
            shutil.rmtree(old_backup)
        except FileNotFoundError:
            pass
    return True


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
    wait_for_process_exit(args.pid)

    preserved = [name for name in args.preserve.split(";") if name]
    backup = install_staged_update(target, stage, preserved)

    try:
        new_process = subprocess.Popen([str(target / "ShortsAI.exe")], cwd=str(target), close_fds=True)
    except Exception:
        if target.exists():
            shutil.rmtree(target)
        rename_with_retry(backup, target)
        raise
    if not finalize_successful_update(target, backup, new_process):
        subprocess.Popen([str(target / "ShortsAI.exe")], cwd=str(target), close_fds=True)
        show_message(
            "Actualización revertida",
            "La nueva versión no llegó a abrirse correctamente. Se restauró la instalación anterior."
        )
        schedule_cleanup(stage.parent)
        return 1
    schedule_cleanup(stage.parent)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        show_message("Error al actualizar ShortsAI", str(exc))
        raise
