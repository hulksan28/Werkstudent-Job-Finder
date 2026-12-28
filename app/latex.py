"""Finds pdfLaTeX (MiKTeX / TeX Live) and compiles documents, robust against a broken PATH."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MiKTeX" / "miktex" / "bin" / "x64" / "pdflatex.exe",
    Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "MiKTeX" / "miktex" / "bin" / "x64" / "pdflatex.exe",
    Path("C:/texlive/2025/bin/windows/pdflatex.exe"),
    Path("C:/texlive/2024/bin/windows/pdflatex.exe"),
]


def find_pdflatex() -> str | None:
    clean = shutil.which("pdflatex", path=clean_path())
    if clean:
        return clean
    for c in _CANDIDATES:
        if c.exists():
            return str(c)
    return None


def clean_path() -> str:
    """PATH without entries that are files or missing folders.

    A PATH entry such as 'C:\\Program Files\\7-Zip\\7z.exe' (a file listed as a folder) makes MiKTeX abort
    with 'The directory name is invalid', so the compiler gets a sanitised copy; the system PATH is not touched.
    """
    keep = []
    for p in os.environ.get("PATH", "").split(os.pathsep):
        p = p.strip().strip('"')
        if p and Path(p).is_dir():
            keep.append(p)
    return os.pathsep.join(keep)


_PAGES = re.compile(r"Output written on .*?\((\d+) pages?", re.I)


def compile_tex(tex: Path, timeout: int = 240) -> tuple[bool, int, str]:
    """Compile `tex` in its own folder. Returns (ok, pages, message). Removes build clutter on success."""
    exe = find_pdflatex()
    if not exe:
        return False, 0, "pdflatex not found (install MiKTeX: winget install MiKTeX.MiKTeX)"
    env = dict(os.environ, PATH=clean_path())
    cmd = [exe, "-interaction=nonstopmode", "-halt-on-error"]
    if "miktex" in exe.lower():
        cmd.append("--enable-installer")  # fetch missing LaTeX packages on demand, without a prompt
    cmd.append(tex.name)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(cmd, cwd=tex.parent, env=env, capture_output=True, text=True, timeout=timeout,
                              creationflags=flags, errors="replace")
    except subprocess.TimeoutExpired:
        return False, 0, "pdflatex timed out"
    out = (proc.stdout or "") + (proc.stderr or "")
    pdf = tex.with_suffix(".pdf")
    if proc.returncode != 0 or not pdf.exists():
        lines = [l for l in out.splitlines() if l.startswith("!") or "Error" in l]
        return False, 0, "; ".join(lines[:3]) or out[-300:]
    pages = 0
    m = _PAGES.search(out)
    if m:
        pages = int(m.group(1))
    for ext in (".aux", ".log", ".out"):
        try:
            tex.with_suffix(ext).unlink()
        except OSError:
            pass
    return True, pages, "ok"
