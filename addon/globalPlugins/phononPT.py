# -*- coding: utf-8 -*-
# Phonon PT - menu no NVDA (Ferramentas > Phonon PT):
# baixar modelo e vozes, importar voz própria, remover voz, abrir pasta.

import os
import re
import shutil
import subprocess
import threading

import tempfile
import traceback

import api
import globalPluginHandler
import globalVars
import gui
import synthDriverHandler
import ui
import wx
from logHandler import log

ADDON_NAME = "phononPT"


def dataDir():
	return os.path.join(globalVars.appArgs.configPath, ADDON_NAME)


def modelDir():
	return os.path.join(dataDir(), "model")


def voicesDir():
	# Vozes importadas pelo usuário (fora do add-on).
	return os.path.join(dataDir(), "voices")


def bundledModelPresent():
	from synthDrivers.phononPT import bundledModelDir
	return os.path.isfile(os.path.join(bundledModelDir(), "config.json"))


def migrateOldImports():
	"""Versões 0.1.x salvavam as vozes importadas em model/voices."""
	old = os.path.join(modelDir(), "voices")
	for name in importedVoices():
		src = os.path.join(old, name + ".safetensors")
		dst = os.path.join(voicesDir(), name + ".safetensors")
		if os.path.isfile(src) and not os.path.exists(dst):
			try:
				os.makedirs(voicesDir(), exist_ok=True)
				shutil.move(src, dst)
			except OSError:
				log.warning("Phonon PT: não foi possível mover %s" % src, exc_info=True)


def importedListPath():
	return os.path.join(dataDir(), "imported.txt")


def importedVoices():
	try:
		with open(importedListPath(), encoding="utf-8") as f:
			return [line.strip() for line in f if line.strip()]
	except OSError:
		return []


def saveImported(names):
	os.makedirs(dataDir(), exist_ok=True)
	with open(importedListPath(), "w", encoding="utf-8") as f:
		f.write("\n".join(names))


def hostCommand():
	from synthDrivers.phononPT import hostCommand as hc
	return hc()


def reloadIfActive():
	synth = synthDriverHandler.getSynth()
	if synth and synth.name == ADDON_NAME:
		synthDriverHandler.setSynth(ADDON_NAME)


def safeName(name):
	name = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")
	return name or "voz"


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		if globalVars.appArgs.secure:
			return
		try:
			migrateOldImports()
		except Exception:
			log.warning("Phonon PT: falha na migração de vozes", exc_info=True)
		menu = wx.Menu()
		items = (
			("&Importar voz (.safetensors)...", self.onImport),
			("&Remover voz importada...", self.onRemove),
			("Abrir &pasta das vozes", self.onOpenFolder),
			("&Diagnóstico (copia um relatório)...", self.onDiagnostics),
		)
		for label, handler in items:
			item = menu.Append(wx.ID_ANY, label)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, handler, item)
		self._menu = menu
		self._menuItem = gui.mainFrame.sysTrayIcon.toolsMenu.AppendSubMenu(menu, "&Phonon PT")

	def terminate(self):
		try:
			gui.mainFrame.sysTrayIcon.toolsMenu.Remove(self._menuItem)
		except Exception:
			pass

	# -- importar --------------------------------------------------------

	def onImport(self, evt):
		with wx.FileDialog(
			gui.mainFrame, "Escolha o arquivo de voz exportado do Gradium Studio",
			wildcard="Voz do Phonon (*.safetensors)|*.safetensors",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		) as fd:
			if fd.ShowModal() != wx.ID_OK:
				return
			src = fd.GetPath()
		default = os.path.splitext(os.path.basename(src))[0]
		with wx.TextEntryDialog(gui.mainFrame, "Nome da voz:", "Phonon PT - importar voz", default) as dlg:
			if dlg.ShowModal() != wx.ID_OK:
				return
			name = safeName(dlg.GetValue().strip() or default)
		os.makedirs(voicesDir(), exist_ok=True)
		dst = os.path.join(voicesDir(), name + ".safetensors")
		if os.path.exists(dst):
			if gui.messageBox("Já existe uma voz chamada %s. Substituir?" % name,
					"Phonon PT", wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
				return
		try:
			shutil.copyfile(src, dst)
		except OSError as e:
			gui.messageBox("Não foi possível copiar a voz: %s" % e, "Phonon PT", wx.OK | wx.ICON_ERROR)
			return
		names = importedVoices()
		if name not in names:
			names.append(name)
			saveImported(names)
		reloadIfActive()
		ui.message("Voz %s importada." % name)

	# -- remover ---------------------------------------------------------

	def onRemove(self, evt):
		names = importedVoices()
		if not names:
			gui.messageBox("Nenhuma voz importada.", "Phonon PT", wx.OK | wx.ICON_INFORMATION)
			return
		with wx.SingleChoiceDialog(gui.mainFrame, "Escolha a voz para remover:", "Phonon PT", names) as dlg:
			if dlg.ShowModal() != wx.ID_OK:
				return
			name = dlg.GetStringSelection()
		synth = synthDriverHandler.getSynth()
		if synth and synth.name == ADDON_NAME and synth.voice == name:
			gui.messageBox("Essa voz está em uso. Troque de voz antes de removê-la.",
				"Phonon PT", wx.OK | wx.ICON_WARNING)
			return
		try:
			os.remove(os.path.join(voicesDir(), name + ".safetensors"))
		except OSError:
			pass
		names.remove(name)
		saveImported(names)
		reloadIfActive()
		ui.message("Voz %s removida." % name)

	# -- pasta -----------------------------------------------------------

	# -- diagnóstico -----------------------------------------------------

	def onDiagnostics(self, evt):
		ui.message("Gerando diagnóstico do Phonon PT, aguarde.")
		threading.Thread(target=self._diagnostics, daemon=True).start()

	def _diagnostics(self):
		try:
			report = buildReport()
		except Exception:
			report = "Falha ao gerar o diagnóstico:\n" + traceback.format_exc()
		wx.CallAfter(self._showReport, report)

	def _showReport(self, report):
		try:
			api.copyToClip(report)
			copied = True
		except Exception:
			copied = False
		msg = ("O relatório foi copiado para a área de transferência. "
			"Cole (Ctrl+V) na conversa para enviar.\n\n" if copied else "") + report
		gui.messageBox(msg[:6000], "Phonon PT - diagnóstico", wx.OK | wx.ICON_INFORMATION)

	def onOpenFolder(self, evt):
		os.makedirs(voicesDir(), exist_ok=True)
		os.startfile(voicesDir())


# ---------------------------------------------------------------------------
# Relatório de diagnóstico (não depende do driver carregar)
# ---------------------------------------------------------------------------

def _synthDir():
	addonRoot = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
	return os.path.join(addonRoot, "synthDrivers", ADDON_NAME)


def _tail(path, n):
	try:
		with open(path, encoding="utf-8", errors="replace") as f:
			return f.readlines()[-n:]
	except OSError as e:
		return ["(não foi possível ler: %s)\n" % e]


def _nvdaLogExcerpt(maxLines=120):
	path = getattr(globalVars.appArgs, "logFileName", None)
	if not path or not os.path.isfile(path):
		return ["(log do NVDA não encontrado)\n"]
	lines = _tail(path, 3000)
	out, left = [], 0
	for line in lines:
		low = line.lower()
		if "phonon" in low:
			left = 30  # inclui o traceback que costuma vir logo depois
		if left > 0:
			out.append(line)
			left -= 1
	return out[-maxLines:] or ["(nenhuma linha sobre o Phonon no log)\n"]


def buildReport():
	import platform
	import struct as _struct
	import buildVersion
	r = []
	add = r.append
	add("== Phonon PT - diagnóstico ==")
	try:
		import addonHandler
		for a in addonHandler.getAvailableAddons():
			if a.name == ADDON_NAME:
				add("Add-on: %s %s (ativo: %s)" % (a.name, a.version, not a.isDisabled))
	except Exception:
		pass
	add("NVDA: %s (%d bits)" % (buildVersion.version, _struct.calcsize("P") * 8))
	add("Windows: %s | núcleos: %s" % (platform.platform(), os.cpu_count()))

	sd = _synthDir()
	exe = os.path.join(sd, "host", "phonon_host", "phonon_host.exe")
	bundled = os.path.join(sd, "model")
	downloaded = modelDir()
	add("")
	add("Programa de voz: %s -> %s" % (exe, "OK" if os.path.isfile(exe) else "NÃO ENCONTRADO"))
	model = None
	for label, d in (("embutido", bundled), ("baixado", downloaded)):
		ok = os.path.isfile(os.path.join(d, "config.json"))
		add("Modelo %s: %s -> %s" % (label, d, "OK" if ok else "não encontrado"))
		if ok and model is None:
			model = d
	if model:
		try:
			files = sorted(os.listdir(model))
			add("Arquivos do modelo: " + ", ".join(files))
			vdir = os.path.join(model, "voices")
			if os.path.isdir(vdir):
				add("Vozes do modelo: %d arquivos" % len(os.listdir(vdir)))
		except OSError as e:
			add("Erro ao listar o modelo: %s" % e)
	if os.path.isdir(voicesDir()):
		add("Vozes importadas: " + (", ".join(os.listdir(voicesDir())) or "(nenhuma)"))

	add("")
	add("== Importando o driver ==")
	try:
		import synthDrivers.phononPT as drv
		add("OK. check() = %s" % drv.SynthDriver.check())
	except Exception:
		add(traceback.format_exc())

	if os.path.isfile(exe) and model:
		add("")
		add("== Teste do programa de voz ==")
		out = os.path.join(tempfile.gettempdir(), "phononpt_teste.wav")
		try:
			res = subprocess.run(
				[exe, "--model", model, "--lang", "pt", "--quant", "q8",
					"--extra-voices", voicesDir(), "--say", "Teste do Phonon.", "-o", out],
				capture_output=True, timeout=120,
				creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
			)
			add("Código de saída: %s" % res.returncode)
			text = (res.stdout + b"\n" + res.stderr).decode("utf-8", "replace").strip()
			add("\n".join(text.splitlines()[-40:]))
		except Exception:
			add(traceback.format_exc())

	add("")
	add("== host.log (fim) ==")
	r.extend(l.rstrip("\n") for l in _tail(os.path.join(dataDir(), "host.log"), 40))
	add("")
	add("== Log do NVDA (linhas sobre o Phonon) ==")
	r.extend(l.rstrip("\n") for l in _nvdaLogExcerpt())
	return "\n".join(r)
