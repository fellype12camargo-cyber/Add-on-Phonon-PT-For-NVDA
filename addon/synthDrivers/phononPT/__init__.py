# -*- coding: utf-8 -*-
# Phonon PT - driver de voz para o NVDA
# Vozes neurais Phonon (Gradium) em português, rodando offline em um processo separado.

import ctypes
import json
import os
import struct
import subprocess
import threading
from collections import OrderedDict

import config
import globalVars
import nvwave
from autoSettingsUtils.driverSetting import BooleanDriverSetting, DriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from logHandler import log
from speech.commands import CharacterModeCommand, IndexCommand, PitchCommand

from . import ptbr
from synthDriverHandler import SynthDriver as BaseSynthDriver
from synthDriverHandler import VoiceInfo, synthDoneSpeaking, synthIndexReached

ADDON_NAME = "phononPT"
HEADER = struct.Struct("<cII")
AUDIO, DONE, JSONMSG = b"A", b"D", b"J"
STARTUP_TIMEOUT = 60.0

# Prioridade do processo de síntese no Windows
PRIORITIES = OrderedDict((
	("normal", ("Normal", 0x00000020)),
	("abovenormal", ("Acima do normal", 0x00008000)),
	("high", ("Alta", 0x00000080)),
))
DEFAULT_PRIORITY = "abovenormal"

# Modo do modelo -> (arquivo próprio, nome mostrado)
# Com o model.safetensors presente, o ptts também consegue montar q8/q4k na hora.
QUALITIES = OrderedDict((
	("q4k", ("model.q4k.gguf", "Ultrarrápido (q4k, menor uso de CPU)")),
	("q8", ("model.q8.gguf", "Equilibrado (q8, recomendado)")),
	("f32", ("model.safetensors", "Máxima qualidade (f32, usa mais CPU)")),
))
DEFAULT_QUALITY = "q8"

# Perfis prontos: (nome, modo do modelo, núcleos, prioridade, buffer)
# "half" = metade dos núcleos; o modo cai para q8 se o arquivo não existir.
PROFILES = OrderedDict((
	("max", ("Máximo desempenho (menor atraso)", "q4k", "auto", "high", "auto")),
	("fast", ("Rápido", "q4k", "auto", "abovenormal", "auto")),
	("balanced", ("Equilibrado", "q8", "auto", "abovenormal", "auto")),
	("quality", ("Qualidade máxima", "f32", "auto", "abovenormal", "200")),
	("eco", ("Economia de energia (notebook na bateria)", "q4k", "half", "normal", "auto")),
	("custom", ("Personalizado", None, None, None, None)),
))
DEFAULT_PROFILE = "balanced"

# Modos que o ptts não conseguiu carregar nesta sessão (somem da lista)
FAILED_QUALITIES = set()

# Buffer antes de começar a tocar (evita engasgos em PCs mais lentos)
PREBUFFERS = OrderedDict((
	("auto", "Automático (ajusta à velocidade do PC)"),
	("0", "Nenhum (menor atraso, pode engasgar)"),
	("100", "100 ms"),
	("200", "200 ms"),
	("400", "400 ms"),
	("800", "800 ms"),
	("whole", "Frase inteira (sem engasgos, mais atraso)"),
))
DEFAULT_PREBUFFER = "auto"


def dataDir():
	return os.path.join(globalVars.appArgs.configPath, ADDON_NAME)


def bundledModelDir():
	return os.path.join(os.path.dirname(os.path.abspath(__file__)), "model")


def downloadedModelDir():
	return os.path.join(dataDir(), "model")


def modelDir():
	"""Modelo embutido no add-on tem prioridade; senão, o baixado pelo menu."""
	bundled = bundledModelDir()
	if os.path.isfile(os.path.join(bundled, "config.json")):
		return bundled
	return downloadedModelDir()


def userVoicesDir():
	"""Vozes importadas: fora do add-on, para sobreviver a atualizações."""
	return os.path.join(dataDir(), "voices")


def hostExe():
	here = os.path.dirname(os.path.abspath(__file__))
	return os.path.join(here, "host", "phonon_host", "phonon_host.exe")


def hostCommand():
	exe = hostExe()
	return [exe] if os.path.isfile(exe) else None


def hostDiagnostics():
	exe = hostExe()
	return "Programa de voz: %s (%s)" % (exe, "encontrado" if os.path.isfile(exe) else "NÃO encontrado")


def modelInstalled():
	return os.path.isfile(os.path.join(modelDir(), "config.json"))


def availableQualityIds():
	d = modelDir()
	hasF32 = os.path.isfile(os.path.join(d, "model.safetensors"))
	ids = [q for q, (fname, _) in QUALITIES.items()
		if (hasF32 or os.path.isfile(os.path.join(d, fname))) and q not in FAILED_QUALITIES]
	return ids or [DEFAULT_QUALITY]


def cpuCount():
	return max(1, os.cpu_count() or 1)


def prettyVoiceName(voiceId):
	name = voiceId
	for prefix in ("pt_br_", "pt_pt_", "pt_"):
		if name.lower().startswith(prefix):
			name = name[len(prefix):]
			break
	return name.replace("_", " ")


def savedSetting(key, default):
	"""Lê uma configuração já salva deste sintetizador (antes do NVDA aplicá-las),
	para o processo de síntese já nascer com os valores certos."""
	try:
		val = config.conf["speech"][ADDON_NAME][key]
	except (KeyError, TypeError):
		return default
	return default if val is None else val


def asBool(val, default):
	if isinstance(val, bool):
		return val
	if isinstance(val, str):
		return val.strip().lower() in ("true", "1", "yes", "sim")
	return default


class SynthDriver(BaseSynthDriver):
	name = ADDON_NAME
	description = "Phonon PT (vozes neurais)"
	supportedSettings = (
		BaseSynthDriver.VoiceSetting(),
		BaseSynthDriver.RateSetting(),
		BaseSynthDriver.RateBoostSetting(),
		BaseSynthDriver.PitchSetting(),
		BaseSynthDriver.VolumeSetting(),
		DriverSetting("profile", "Perfil de desempenho", availableInSettingsRing=False),
		DriverSetting("threads", "Processadores lógicos (núcleos usados)", availableInSettingsRing=False),
		DriverSetting("quality", "Desempenho do modelo", availableInSettingsRing=False),
		DriverSetting("priority", "Prioridade do processo de voz", availableInSettingsRing=False),
		DriverSetting("prebuffer", "Buffer antes de falar (anti-engasgo)", availableInSettingsRing=False),
		BooleanDriverSetting("trimsilence", "Cortar silêncio no início da fala", availableInSettingsRing=False, defaultVal=True),
		BooleanDriverSetting("splitsentences", "Dividir textos longos em frases", availableInSettingsRing=False, defaultVal=True),
	)
	supportedCommands = {IndexCommand, CharacterModeCommand, PitchCommand}
	supportedNotifications = {synthIndexReached, synthDoneSpeaking}

	@classmethod
	def check(cls):
		return modelInstalled() and hostCommand() is not None

	def __init__(self):
		super().__init__()
		self._rate = 50
		self._rateBoost = False
		self._pitch = 50
		self._volume = 100
		self._voice = None
		self._voices = []
		self._sampleRate = 24000
		self._nextId = 0
		self._cancelUpto = 0
		self._lock = threading.Lock()
		self._pending = {}
		self._writeLock = threading.Lock()
		self._terminating = False
		self._proc = None
		self._player = None
		self._restartTimer = None

		# Configurações de desempenho: lidas antes de iniciar, para evitar reinícios.
		threads = str(savedSetting("threads", "auto"))
		self._threads = threads if threads in self._threadIds() else "auto"
		quality = str(savedSetting("quality", DEFAULT_QUALITY))
		qids = availableQualityIds()
		self._quality = quality if quality in qids else (DEFAULT_QUALITY if DEFAULT_QUALITY in qids else qids[0])
		prio = str(savedSetting("priority", DEFAULT_PRIORITY))
		self._priority = prio if prio in PRIORITIES else DEFAULT_PRIORITY
		pre = str(savedSetting("prebuffer", DEFAULT_PREBUFFER))
		self._prebuffer = pre if pre in PREBUFFERS else DEFAULT_PREBUFFER
		self._trim = asBool(savedSetting("trimsilence", True), True)
		self._split = asBool(savedSetting("splitsentences", True), True)
		prof = str(savedSetting("profile", DEFAULT_PROFILE))
		self._profile = prof if prof in PROFILES else DEFAULT_PROFILE
		self._applyingProfile = False
		if savedSetting("profile", None) is None:
			# primeira vez: aplica o perfil padrão
			self._applyProfileValues(self._profile)
		self._running = None  # (threads, quality) do processo em execução

		self._startHost()
		if self._voices:
			self._voice = self._voices[0]

	# ------------------------------------------------------------------
	# Processo de síntese
	# ------------------------------------------------------------------

	def _startHost(self):
		cmd = hostCommand()
		if not cmd:
			raise RuntimeError("Processo de síntese do Phonon não encontrado")
		os.makedirs(dataDir(), exist_ok=True)
		state = {"ready": threading.Event(), "error": None}
		self._stderr = open(os.path.join(dataDir(), "host.log"), "w", encoding="utf-8")
		args = cmd + [
			"--model", modelDir(), "--lang", "pt", "--quant", self._quality,
			"--extra-voices", userVoicesDir(),
		]
		env = dict(os.environ)
		if self._threads != "auto":
			args += ["--threads", self._threads]
			# Também limita bibliotecas que leem variáveis de ambiente.
			for var in ("RAYON_NUM_THREADS", "OMP_NUM_THREADS", "XN_NUM_THREADS"):
				env[var] = self._threads
		self._proc = subprocess.Popen(
			args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._stderr,
			bufsize=0, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
		)
		self._applyPriority()
		proc = self._proc
		self._reader = threading.Thread(
			target=self._readLoop, args=(proc, state), name="PhononPTReader", daemon=True)
		self._reader.start()
		if not state["ready"].wait(STARTUP_TIMEOUT) or state["error"]:
			err = state["error"] or "tempo esgotado ao carregar o modelo"
			self._killHost()
			raise RuntimeError("Phonon PT não iniciou: %s" % err)
		if self._player is None:
			self._player = nvwave.WavePlayer(channels=1, samplesPerSec=self._sampleRate, bitsPerSample=16)
		self._running = (self._threads, self._quality)

	def _applyPriority(self):
		try:
			cls = PRIORITIES[self._priority][1]
			ctypes.windll.kernel32.SetPriorityClass(int(self._proc._handle), cls)
		except Exception:
			log.debugWarning("Phonon PT: não foi possível mudar a prioridade", exc_info=True)

	def _killHost(self):
		proc = self._proc
		if proc is None:
			return
		try:
			with self._writeLock:
				proc.stdin.write(b'{"cmd":"quit"}\n')
				proc.stdin.flush()
			proc.wait(2)
		except Exception:
			pass
		try:
			proc.kill()
		except Exception:
			pass
		try:
			self._stderr.close()
		except Exception:
			pass

	def _scheduleRestart(self):
		"""Reinicia o processo (threads/qualidade) com um pequeno atraso,
		para juntar várias mudanças seguidas num reinício só."""
		if self._running is None or self._running == (self._threads, self._quality):
			return
		if self._restartTimer:
			self._restartTimer.cancel()
		self._restartTimer = threading.Timer(0.4, self._restart)
		self._restartTimer.daemon = True
		self._restartTimer.start()

	def _restart(self):
		if self._terminating or self._running == (self._threads, self._quality):
			return
		log.info("Phonon PT: reiniciando com threads=%s, qualidade=%s" % (self._threads, self._quality))
		self.cancel()
		voice = self._voice
		self._killHost()
		try:
			self._startHost()
		except Exception:
			log.error("Phonon PT: falha ao reiniciar", exc_info=True)
			return
		if voice in self._voices:
			self._voice = voice

	def _send(self, obj):
		data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
		with self._writeLock:
			try:
				self._proc.stdin.write(data)
				self._proc.stdin.flush()
			except Exception:
				log.debugWarning("Phonon PT: falha ao enviar comando", exc_info=True)

	@staticmethod
	def _readExact(stream, n):
		buf = b""
		while len(buf) < n:
			chunk = stream.read(n - len(buf))
			if not chunk:
				return None
			buf += chunk
		return buf

	def _readLoop(self, proc, state):
		stream = proc.stdout
		heldChunk = {}
		while True:
			head = self._readExact(stream, HEADER.size)
			if head is None:
				break
			kind, ident, size = HEADER.unpack(head)
			payload = self._readExact(stream, size) if size else b""
			if payload is None:
				break
			if kind == JSONMSG:
				self._handleJson(json.loads(payload.decode("utf-8")), state)
				continue
			cancelled = ident <= self._cancelUpto
			if kind == AUDIO:
				if cancelled:
					continue
				prev = heldChunk.get(ident)
				if prev:
					self._player.feed(prev)
				heldChunk[ident] = payload
			elif kind == DONE:
				last = heldChunk.pop(ident, None)
				with self._lock:
					indexes, isLast = self._pending.pop(ident, ((), False))
				if cancelled:
					continue
				onDone = self._makeOnDone(indexes) if indexes else None
				if last:
					self._player.feed(last, onDone=onDone)
				elif onDone:
					onDone()
				if isLast:
					self._player.idle()
					if ident > self._cancelUpto:
						synthDoneSpeaking.notify(synth=self)
		if not state["ready"].is_set():
			state["error"] = state["error"] or "o processo de síntese encerrou"
			state["ready"].set()
		elif not self._terminating and proc is self._proc:
			log.error("Phonon PT: processo de síntese encerrou inesperadamente; veja host.log")

	def _handleJson(self, msg, state):
		if msg.get("ready"):
			self._voices = list(msg.get("voices") or [])
			self._sampleRate = int(msg.get("sample_rate") or 24000)
			applied = msg.get("quant_applied")
			log.info("Phonon PT pronto: modo pedido=%s, modo em uso=%s, threads pedidos=%s, threads aplicados=%s" % (
				self._quality, applied, self._threads, msg.get("threads_applied")))
			if applied and applied != self._quality:
				FAILED_QUALITIES.add(self._quality)
				log.warning("Phonon PT: modo %s indisponível; usando %s" % (self._quality, applied))
				self._quality = applied
			state["ready"].set()
		elif msg.get("error"):
			state["error"] = msg["error"]
			state["ready"].set()

	def _makeOnDone(self, indexes):
		def onDone():
			for index in indexes:
				synthIndexReached.notify(synth=self, index=index)
		return onDone

	# ------------------------------------------------------------------
	# Fala
	# ------------------------------------------------------------------

	# O modelo distorce ("çerp çerp") quando forçado a acelerar muito; acima do
	# normal ele vai só até este limite e o resto vem da aceleração sem mudar o tom.
	MODEL_FAST_LIMIT = -0.15

	def _speedParams(self):
		"""Velocidade do NVDA (0-100) -> (duration_delta do Phonon, aceleração do áudio).

		Abaixo de 50: o modelo fala mais devagar (+0,5 na velocidade 0).
		Normal, de 50 a 100: até 2,2x mais rápido.
		Aumento especial: de 1x (velocidade 0) até 4x (velocidade 100)."""
		rate = self._rate
		if self._rateBoost:
			delta = max(self.MODEL_FAST_LIMIT, (50 - rate) / 100.0)
			stretch = 1.0 + 3.0 * rate / 100.0
			return delta, stretch
		if rate <= 50:
			return (50 - rate) / 100.0, 1.0
		x = (rate - 50) / 50.0
		return self.MODEL_FAST_LIMIT * x, 1.0 + 1.0 * x

	# Tom: 50 = natural; 0 e 100 = meia oitava abaixo/acima (6 semitons).
	PITCH_SEMITONES = 6.0

	def _pitchFactor(self, pitch):
		return 2.0 ** ((float(pitch) - 50.0) / 50.0 * self.PITCH_SEMITONES / 12.0)

	def speak(self, speechSequence):
		segments = []  # (texto, índices ao fim, tom)
		text = []
		indexes = []
		charMode = False
		pitch = self._pitch

		def flush():
			segments.append((self._joinText(text), list(indexes), pitch))
			text.clear()
			indexes.clear()

		for item in speechSequence:
			if isinstance(item, str):
				if indexes:
					flush()
				if charMode:
					# soletrando: cada caractere vira o nome da letra ("érre", "ésse")
					spelled = ptbr.spell(item)
					if spelled:
						text.append(("spell", spelled))
				else:
					text.append(("text", item))
			elif isinstance(item, IndexCommand):
				indexes.append(item.index)
			elif isinstance(item, CharacterModeCommand):
				charMode = item.state
			elif isinstance(item, PitchCommand):
				# ex.: letras maiúsculas mais agudas ao soletrar
				newPitch = item.newValue
				if newPitch != pitch:
					if text or indexes:
						flush()
					pitch = newPitch
		if text or indexes:
			flush()
		if not segments:
			segments.append(("", [], pitch))
		voice = self._voice
		delta, stretch = self._speedParams()
		volume = self._volume / 100.0
		for i, (segText, segIndexes, segPitch) in enumerate(segments):
			with self._lock:
				self._nextId += 1
				ident = self._nextId
				self._pending[ident] = (tuple(segIndexes), i == len(segments) - 1)
			self._send({
				"cmd": "speak", "id": ident, "text": segText, "voice": voice,
				"delta": delta, "stretch": stretch, "pitch": self._pitchFactor(segPitch),
				"volume": volume, "trim": self._trim, "split": self._split,
				"prebuffer": self._prebuffer,
			})

	@staticmethod
	def _joinText(parts):
		"""Junta os pedaços; letras soletradas ganham pausa entre si e o texto
		normal passa pela normalização (hora, data, letra solta)."""
		out = []
		for kind, value in parts:
			if kind == "spell":
				out.append(value)
			else:
				out.append(ptbr.normalize(value))
		if any(kind == "spell" for kind, _ in parts):
			return ", ".join(o.strip() for o in out if o.strip())
		return "".join(out)

	def cancel(self):
		with self._lock:
			self._cancelUpto = self._nextId
		self._send({"cmd": "cancel", "upto": self._cancelUpto})
		if self._player:
			self._player.stop()

	def pause(self, switch):
		if self._player:
			self._player.pause(switch)

	def terminate(self):
		self._terminating = True
		if self._restartTimer:
			self._restartTimer.cancel()
		try:
			self.cancel()
		except Exception:
			pass
		self._killHost()
		try:
			self._player.close()
		except Exception:
			pass

	# ------------------------------------------------------------------
	# Configurações
	# ------------------------------------------------------------------

	def _get_rate(self):
		return self._rate

	def _set_rate(self, value):
		self._rate = int(value)

	def _get_pitch(self):
		return self._pitch

	def _set_pitch(self, value):
		self._pitch = max(0, min(100, int(value)))

	def _get_rateBoost(self):
		return self._rateBoost

	def _set_rateBoost(self, value):
		self._rateBoost = bool(value)

	def _get_volume(self):
		return self._volume

	def _set_volume(self, value):
		self._volume = int(value)

	def _get_voice(self):
		return self._voice

	def _set_voice(self, value):
		if value in self._voices:
			self._voice = value

	def _getAvailableVoices(self):
		voices = OrderedDict()
		for v in self._voices:
			voices[v] = VoiceInfo(v, prettyVoiceName(v), "pt_BR")
		return voices

	# Perfil de desempenho
	def _get_availableProfiles(self):
		return OrderedDict((k, StringParameterInfo(k, v[0])) for k, v in PROFILES.items())

	def _get_profile(self):
		return self._profile

	def _set_profile(self, value):
		value = str(value)
		if value not in PROFILES or value == self._profile:
			return
		self._profile = value
		if value != "custom":
			self._applyProfileValues(value)
			self._scheduleRestart()
			if self._proc:
				self._applyPriority()

	def _applyProfileValues(self, key):
		_, quality, threads, priority, prebuffer = PROFILES[key]
		qids = availableQualityIds()
		if quality not in qids:
			quality = DEFAULT_QUALITY if DEFAULT_QUALITY in qids else qids[0]
		if threads == "half":
			threads = str(max(1, cpuCount() // 2))
		self._applyingProfile = True
		try:
			self._quality = quality
			self._threads = threads
			self._priority = priority
			self._prebuffer = prebuffer
		finally:
			self._applyingProfile = False

	def _markCustom(self):
		if not self._applyingProfile and self._profile != "custom":
			self._profile = "custom"

	# Processadores lógicos
	@staticmethod
	def _threadIds():
		return ["auto"] + [str(n) for n in range(1, cpuCount() + 1)]

	def _get_availableThreadss(self):
		d = OrderedDict()
		d["auto"] = StringParameterInfo("auto", "Automático (%d disponíveis)" % cpuCount())
		for n in range(1, cpuCount() + 1):
			d[str(n)] = StringParameterInfo(str(n), "%d %s" % (n, "núcleo" if n == 1 else "núcleos"))
		return d

	def _get_threads(self):
		return self._threads

	def _set_threads(self, value):
		value = str(value)
		if value in self._threadIds() and value != self._threads:
			self._threads = value
			self._markCustom()
			self._scheduleRestart()

	# Desempenho do modelo (quantização)
	def _get_availableQualitys(self):
		d = OrderedDict()
		for q in availableQualityIds():
			d[q] = StringParameterInfo(q, QUALITIES[q][1])
		return d

	def _get_quality(self):
		return self._quality

	def _set_quality(self, value):
		value = str(value)
		if value in availableQualityIds() and value != self._quality:
			self._quality = value
			self._markCustom()
			self._scheduleRestart()

	# Prioridade
	def _get_availablePrioritys(self):
		d = OrderedDict()
		for key, (label, _) in PRIORITIES.items():
			d[key] = StringParameterInfo(key, label)
		return d

	def _get_priority(self):
		return self._priority

	def _set_priority(self, value):
		value = str(value)
		if value in PRIORITIES and value != self._priority:
			self._priority = value
			self._markCustom()
			if self._proc:
				self._applyPriority()

	# Buffer anti-engasgo
	def _get_availablePrebuffers(self):
		return OrderedDict((k, StringParameterInfo(k, v)) for k, v in PREBUFFERS.items())

	def _get_prebuffer(self):
		return self._prebuffer

	def _set_prebuffer(self, value):
		value = str(value)
		if value in PREBUFFERS and value != self._prebuffer:
			self._prebuffer = value
			self._markCustom()

	# Opções de fala
	def _get_trimsilence(self):
		return self._trim

	def _set_trimsilence(self, value):
		self._trim = bool(value)

	def _get_splitsentences(self):
		return self._split

	def _set_splitsentences(self, value):
		self._split = bool(value)
