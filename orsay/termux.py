#!/usr/bin/env python3
"""Instalador privado na LAN. Software de reprodução IPTV para fontes autorizadas."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://raw.githubusercontent.com/tsvalencio-IA/IPTV-/"
RECOVERY = "0d0ca8e32eb0151fef200eac17fcdbdfda089da0"
EXPECTED = {
  "0.115": {
    "widget/widget.info": "d6c21d1e7752a9eb934d9dae2de1d0059b224150ce25bedfc2205c2a644249f8",
    "widget/config.xml": "6b0a68d885097c168594fa16f2609d4ed60fa32b3898908dc8b9b86b8e46f5ba",
    "installer.py": "837ee8e3b818237f51ee33bcc3dec0469b69d648087094433219e939c1fa6ef3",
    "widget/style.css": "fc753b1333db7738b0b0f08429d3ad385c3035cc93a1fc1bba5c4699d811d835",
    "widget/index.html": "73b61550a33cf64a6d8f3dcd855c80dc2050ced6dc5b1afe40be0154bf17fc9f",
    "widget/app.js": "b2349374d7a59957e79027e9e22b1044df17b46e50e03a5537133e32f440711e"
  },
  "0.125": {
    "widget/index.html": "71767c782b2f1965d10be4c1df524c7ff29e4e6249eae5758e51b8018ed227d2",
    "widget/config.xml": "a1ae0d535276c5851bd45256f838830dbeaa07f1a728e957f67e1cd2953213f2",
    "widget/widget.info": "d6c21d1e7752a9eb934d9dae2de1d0059b224150ce25bedfc2205c2a644249f8",
    "widget/style.css": "c67dc4a872b6837ff03b13f9811ff41e79a4110305a1f5349926d1cab8b25369",
    "installer.py": "9472577b8f53c1b69d25ef85f324907b5d72f6db8e86b69f90ce7c670032da8c",
    "widget/app.js": "e7c1b7bb3b9affe198f73789e779f31903f47d5c4cd25abc48e08f0053b60a88"
  }
}

def matches(path, digest):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest

def get_file(path, name, sha, expected):
    url = BASE + sha + "/orsay/" + name
    with urllib.request.urlopen(url, timeout=25) as response:
        if response.geturl() != url:
            raise RuntimeError("Redirecionamento inesperado para " + name)
        data = response.read(512 * 1024 + 1)
    if len(data) > 512 * 1024 or hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError("SHA-256 incorreto: " + name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        staging.write(data)
    os.replace(staging.name, path)

def prepare(version, sha):
    root = Path.home() / ".cache" / "thiaguinho-orsay" / (version + "-" + sha)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        waiting = [pool.submit(get_file, root / name, name, sha, expected)
                   for name, expected in EXPECTED[version].items()
                   if not matches(root / name, expected)]
        for job in waiting:
            job.result()
    if not all(matches(root / name, h) for name, h in EXPECTED[version].items()):
        raise RuntimeError("Arquivos não conferem: " + version)
    installer = root / "installer.py"
    subprocess.run([sys.executable, "-B", str(installer), "--self-test"], check=True)
    print("Versão " + version + " verificada (" + sha[:12] + ").", flush=True)
    return installer

def main():
    args = argparse.ArgumentParser()
    args.add_argument("version", choices=("0.125", "0.115"))
    args.add_argument("candidate_commit", help="Commit GitHub imutável da 0.125")
    args.add_argument("--check", action="store_true", help="Verifica sem abrir servidor")
    options = args.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", options.candidate_commit):
        args.error("O commit deve ser completo, com 40 caracteres hexadecimais.")
    os.umask(0o077)
    recovery = prepare("0.115", RECOVERY)
    if options.check or options.version == "0.125":
        candidate = prepare("0.125", options.candidate_commit)
    if options.check:
        print("Nenhuma porta aberta e nada instalado na TV.")
        return
    selected = candidate if options.version == "0.125" else recovery
    print("Siga a tela do instalador. No Smart Hub, a sincronização é separada e pode substituir a versão atual.", flush=True)
    print("Em caso de falha, pare. Não redefina o Smart Hub.", flush=True)
    os.execv(sys.executable, [sys.executable, "-u", "-B", str(selected)])

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print("Instalador não iniciado: " + str(error), file=sys.stderr)
        sys.exit(1)
