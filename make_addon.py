# -*- coding: utf-8 -*-
"""Empacota a pasta addon/ em phononPT-<versão>.nvda-addon."""

import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "addon")
SKIP_DIRS = {"__pycache__", ".cache"}


def version():
	with open(os.path.join(SRC, "manifest.ini"), encoding="utf-8") as f:
		m = re.search(r"^version\s*=\s*(\S+)", f.read(), re.M)
	return m.group(1) if m else "0.0.0"


def main():
	exe = os.path.join(SRC, "synthDrivers", "phononPT", "host", "phonon_host", "phonon_host.exe")
	if not os.path.isfile(exe):
		print("AVISO: host compilado não encontrado; rode build.bat no Windows antes.")
	if not os.path.isfile(os.path.join(SRC, "synthDrivers", "phononPT", "model", "config.json")):
		print("AVISO: modelo não embutido; o usuário terá de baixar pelo menu.")
	out = os.path.join(ROOT, "phononPT-%s.nvda-addon" % version())
	with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
		for base, dirs, files in os.walk(SRC):
			dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
			for name in files:
				if name.endswith(".pyc"):
					continue
				full = os.path.join(base, name)
				z.write(full, os.path.relpath(full, SRC))
	print("Gerado:", out)
	return 0


if __name__ == "__main__":
	sys.exit(main())
