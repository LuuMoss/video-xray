#!/usr/bin/env python3
"""Deterministic assembly of the video-xray runtime packs (catalog rule 17).

Used by ``.github/workflows/build-runtime.yml``; every subcommand is also
runnable by hand so a reviewer can reproduce the packs locally:

  embeddable  unpack an official python.org embeddable zip into the pack
              layout the shipped runtimes use (extensions + third-party
              DLLs under ``DLLs/``, stdlib unpacked into ``Lib/``, no
              ``._pth`` so ``site`` stays enabled and ``Lib/site-packages``
              is picked up automatically).
  wheels      download every pinned wheel from PyPI (SHA-256 verified
              against ``runtime/upstream-pins.json``) and unpack it into
              ``Lib/site-packages``.
  zero-pe     zero the PE TimeDateStamp of every binary in the tree —
              without it the timestamp alone makes two identical builds
              hash differently.
  zip         deterministic zip: entries sorted by name, fixed
              date/time, directory entries stored (0o755), file entries
              deflated (0o644).  Same shell the plugin zip uses.
  sha256      print the SHA-256 of a file.

Nothing here fetches anything except the pinned PyPI wheels and the
pinned python.org / NVIDIA artifacts the workflow hands it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile

# Fixed timestamp for the deterministic zip (1980-01-01 is the zip floor;
# any constant works — the point is that it never changes).
ZIP_DATE_TIME = (1980, 1, 1, 0, 0, 0)
ZIP_COMPRESS_LEVEL = 6  # zipfile default; pinned so bytes never drift


# --------------------------------------------------------------- embeddable ---
def cmd_embeddable(args) -> int:
    zip_path, dest = args.zip, os.path.abspath(args.dest)
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        zf.extractall(dest)
    # figure out which python this embeddable is (3.12, 3.14, ...)
    pyvers = sorted({n.split(".")[0].removeprefix("python")
                     for n in names if n.startswith("python3") and n[6:7].isdigit()})
    if not pyvers:
        print(f"embeddable: no python3XY.* found in {zip_path}", file=sys.stderr)
        return 1
    pytag = pyvers[-1]                      # e.g. "312"
    dlls_dir = os.path.join(dest, "DLLs")
    lib_dir = os.path.join(dest, "Lib")
    os.makedirs(dlls_dir, exist_ok=True)
    os.makedirs(lib_dir, exist_ok=True)
    # 1) every extension module + third-party DLL moves under DLLs/
    for n in list(os.listdir(dest)):
        p = os.path.join(dest, n)
        if os.path.isfile(p) and (
            n.endswith(".pyd")
            or n.startswith(("libcrypto", "libffi", "libssl", "sqlite3"))
            or n == f"python.cat"
        ):
            shutil.move(p, os.path.join(dlls_dir, n))
    # 2) stdlib: unpack python3XY.zip into Lib/
    stdlib_zip = os.path.join(dest, f"python{pytag}.zip")
    if os.path.isfile(stdlib_zip):
        with zipfile.ZipFile(stdlib_zip) as zf:
            zf.extractall(lib_dir)
        os.remove(stdlib_zip)
    # 3) drop the ._pth (its presence would disable site and hide
    #    Lib/site-packages from sys.path)
    pth = os.path.join(dest, f"python{pytag}._pth")
    if os.path.isfile(pth):
        os.remove(pth)
    print(f"embeddable: python{pytag[0]}.{pytag[1:3]} reorganized into {dest}")
    return 0


# -------------------------------------------------------------------- wheels ---
def _sha256_file(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def cmd_wheels(args) -> int:
    with open(args.pins, encoding="utf-8") as f:
        pins = json.load(f)
    wheels = pins.get(args.section) or []
    if not wheels:
        print(f"wheels: section {args.section!r} empty in {args.pins}", file=sys.stderr)
        return 1
    dest = os.path.abspath(args.dest)
    os.makedirs(dest, exist_ok=True)
    # wheel ``<pkg>-<ver>.data/data/*`` installs to the interpreter prefix
    # root (e.g. sympy's share/man), ``.data/scripts/*`` to Scripts/ —
    # exactly what pip does; everything else lands in site-packages.
    prefix = os.path.abspath(args.prefix) if args.prefix else os.path.dirname(dest)
    # wheels live OUTSIDE the pack tree (a cache dir, else the system
    # temp dir) — they are build inputs, not pack contents.
    cache = (os.path.abspath(args.cache) if args.cache
             else os.path.join(tempfile.gettempdir(), "vx-wheel-cache"))
    os.makedirs(cache, exist_ok=True)
    for w in wheels:
        fn, url, sha = w["wheel"], w["url"], w["sha256"]
        local = os.path.join(cache, fn)
        if not (os.path.isfile(local) and _sha256_file(local) == sha):
            print(f"wheels: fetching {fn}")
            req = urllib.request.Request(url, headers={"User-Agent": "video-xray-ci"})
            with urllib.request.urlopen(req, timeout=120) as r, open(local + ".part", "wb") as out:
                shutil.copyfileobj(r, out, 1 << 20)
            got = _sha256_file(local + ".part")
            if got != sha:
                print(f"wheels: SHA-256 mismatch for {fn}: want {sha} got {got}",
                      file=sys.stderr)
                return 1
            os.replace(local + ".part", local)
        else:
            print(f"wheels: {fn} cached, sha256 ok")
        with zipfile.ZipFile(local) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                arc = info.filename
                if ".data/data/" in arc:
                    target = os.path.join(prefix, arc.split(".data/data/", 1)[1])
                elif ".data/scripts/" in arc:
                    target = os.path.join(prefix, "Scripts",
                                          arc.split(".data/scripts/", 1)[1])
                else:
                    target = os.path.join(dest, arc)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
        print(f"wheels: unpacked {fn}")
    return 0


# ----------------------------------------------------------------- PE stamp ---
def _zero_pe(path: str) -> bool:
    """Zero a PE TimeDateStamp.  Returns True when the file was a PE.

    Layout: [PE\\0\\0 sig @ e_lfanew][COFF header @ e_lfanew+4:
    Machine(2) NumberOfSections(2) TimeDateStamp(4) ...].  The stamp
    lives at e_lfanew+8 — zeroing e_lfanew+4 instead would wipe the
    machine type and section count and the loader would reject the
    file ("Exec format error").
    """
    with open(path, "rb+") as f:
        head = f.read(64)
        if len(head) < 64 or head[:2] != b"MZ":
            return False
        e_lfanew = int.from_bytes(head[0x3C:0x40], "little")
        f.seek(e_lfanew)
        if f.read(4) != b"PE\0\0":
            return False
        f.seek(e_lfanew + 8)          # COFF header: Machine+NumSecs, then stamp
        f.write((0).to_bytes(4, "little"))
    return True


def cmd_zero_pe(args) -> int:
    exts = {".dll", ".pyd", ".exe"}
    targets: list[str] = []
    for root in args.paths:
        if os.path.isfile(root) and os.path.splitext(root)[1].lower() in exts:
            targets.append(root)
        else:
            for dirpath, _dirs, files in os.walk(root):
                for n in files:
                    if os.path.splitext(n)[1].lower() in exts:
                        targets.append(os.path.join(dirpath, n))
    n = sum(1 for t in targets if _zero_pe(t))
    print(f"zero-pe: {n}/{len(targets)} PE files stamped to zero")
    return 0


# ----------------------------------------------------------------------- zip ---
def cmd_zip(args) -> int:
    src = os.path.abspath(args.src)
    out = os.path.abspath(args.out)
    entries: list[tuple[str, str]] = []   # (arcname, disk path)
    dirs: list[str] = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames.sort()
        rel = os.path.relpath(dirpath, src)
        if rel != ".":
            dirs.append(rel.replace(os.sep, "/") + "/")
        if args.exclude_pycache and "__pycache__" in dirpath:
            dirnames[:] = []
            continue
        for n in sorted(filenames):
            # No per-file .pyc filter here: the official embeddable stdlib
            # ships as pure .pyc (python3XY.zip holds ~589 .pyc and zero
            # .py), so a blanket ".pyc" exclusion silently dropped the ENTIRE
            # stdlib from the pack — the shipped interpreter then could not
            # even reach init_fs_encoding (2026-12-23 incident).  The
            # __pycache__ directory pruning above is all the cache-exclusion
            # this flag needs.
            p = os.path.join(dirpath, n)
            arc = n if rel == "." else rel.replace(os.sep, "/") + "/" + n
            entries.append((arc, p))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        # directory entries first, stored, 0o755 — same shell as the
        # plugin zip (rule: one named top-level directory is the caller's
        # business; this packs whatever tree it is given)
        for d in dirs:
            zi = zipfile.ZipInfo(d, date_time=ZIP_DATE_TIME)
            zi.external_attr = (stat.S_IFDIR | 0o755) << 16
            zi.compress_type = zipfile.ZIP_STORED
            zf.writestr(zi, b"")
        for arc, p in entries:
            zi = zipfile.ZipInfo(arc, date_time=ZIP_DATE_TIME)
            zi.external_attr = (stat.S_IFREG | 0o644) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            with open(p, "rb") as f:
                zf.writestr(zi, f.read(), compresslevel=ZIP_COMPRESS_LEVEL)
    print(f"zip: {len(dirs)} dirs + {len(entries)} files -> {out} "
          f"({os.path.getsize(out)} bytes)")
    return 0


# -------------------------------------------------------------------- sha256 ---
def cmd_sha256(args) -> int:
    print(_sha256_file(args.path))
    return 0


# ----------------------------------------------------------------- manifest ---
def cmd_manifest(args) -> int:
    """Write the provenance manifest a pack carries (ASR-*.json), same
    schema the 2026-11 packs used: source commits, interpreter version,
    device, and a per-file size+sha256 table of the whole tree."""
    src = os.path.abspath(args.src)
    files = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames.sort()
        for n in sorted(filenames):
            p = os.path.join(dirpath, n)
            rel = os.path.relpath(p, src).replace(os.sep, "/")
            if rel == args.out_name:
                continue  # the manifest does not list itself
            files.append({"path": rel, "size": os.path.getsize(p),
                          "sha256": _sha256_file(p)})
    manifest = {
        "source_commit": args.source_commit or os.environ.get("GITHUB_SHA", ""),
        "llama_commit": args.llama_commit or "",
        "python": args.python,
        "device": args.device,
        "cuda_architectures": (args.cuda_architectures or "").split(";")
                              if args.cuda_architectures else [],
        "files": files,
    }
    out = os.path.join(src, args.out_name)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"manifest: {len(files)} files -> {out}")
    return 0


# ----------------------------------------------------------------------- CLI ---
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("embeddable", help="reorganize a python.org embeddable zip")
    p.add_argument("--zip", required=True)
    p.add_argument("--dest", required=True)
    p.set_defaults(fn=cmd_embeddable)

    p = sub.add_parser("wheels", help="fetch pinned PyPI wheels into site-packages")
    p.add_argument("--pins", required=True)
    p.add_argument("--section", required=True,
                   choices=["cpu_runtime_wheels", "whisper_runtime_wheels"])
    p.add_argument("--dest", required=True)
    p.add_argument("--prefix", help="interpreter prefix root for wheel "
                   ".data/data files (default: parent of --dest)")
    p.add_argument("--cache")
    p.set_defaults(fn=cmd_wheels)

    p = sub.add_parser("zero-pe", help="zero PE TimeDateStamp of a tree")
    p.add_argument("paths", nargs="+")
    p.set_defaults(fn=cmd_zero_pe)

    p = sub.add_parser("zip", help="deterministic zip of a tree")
    p.add_argument("--src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--exclude-pycache", action="store_true")
    p.set_defaults(fn=cmd_zip)

    p = sub.add_parser("sha256", help="print sha256 of a file")
    p.add_argument("path")
    p.set_defaults(fn=cmd_sha256)

    p = sub.add_parser("manifest", help="write the pack's ASR-*.json provenance manifest")
    p.add_argument("--src", required=True)
    p.add_argument("--out-name", default="ASR-RUNTIME.json")
    p.add_argument("--source-commit")
    p.add_argument("--llama-commit")
    p.add_argument("--python", required=True)
    p.add_argument("--device", required=True)
    p.add_argument("--cuda-architectures")
    p.set_defaults(fn=cmd_manifest)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())