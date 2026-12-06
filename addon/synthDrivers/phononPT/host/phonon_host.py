# -*- coding: utf-8 -*-
"""
Phonon PT - processo de síntese (64 bits).

Roda fora do NVDA, carrega o modelo uma única vez e fica "quente".
O NVDA conversa com ele por stdin (JSON, uma linha por comando) e
recebe o áudio por stdout em quadros binários:

    cabeçalho: struct "<cII"  ->  tipo (1 byte), id (uint32), tamanho (uint32)
    tipos:     b"A" áudio PCM 16 bits mono
               b"D" fim de um trecho (id do pedido)
               b"J" mensagem JSON (pronto, erro, etc.)

Comandos aceitos no stdin:
    {"cmd":"speak","id":N,"text":"...","voice":"...","delta":0.0,"volume":1.0}
    {"cmd":"cancel","upto":N}      cancela todos os pedidos com id <= N
    {"cmd":"quit"}

Modos auxiliares (linha de comando):
    --download          baixa o modelo phonon-40m-pt e as vozes em português
    --say "texto" -o x.wav   teste rápido fora do NVDA
"""

import argparse
import json
import os
import queue
import re
import shutil
import struct
import sys
import threading
import time
import traceback

MODEL_REPO = "gradium/phonon-40m-pt"
VOICES_REPO = "gradium/phonon-voices"

AUDIO = b"A"
DONE = b"D"
JSONMSG = b"J"

_out = sys.stdout.buffer
_outLock = threading.Lock()


def log(msg):
	try:
		print(msg, file=sys.stderr, flush=True)
	except Exception:
		pass


def send(kind, ident, payload=b""):
	with _outLock:
		_out.write(struct.pack("<cII", kind, ident, len(payload)))
		if payload:
			_out.write(payload)
		_out.flush()


def sendJson(obj, ident=0):
	send(JSONMSG, ident, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def safeName(name):
	name = re.sub(r"[^\w\-]+", "_", str(name), flags=re.UNICODE).strip("_")
	return name or "voz"


# ---------------------------------------------------------------------------
# Download do modelo e das vozes em português
# ---------------------------------------------------------------------------

def _isPortuguese(rec):
	for key in ("language", "lang", "locale"):
		val = str(rec.get(key) or "").lower()
		if val.startswith("pt") or "portug" in val:
			return True
	return False


def download(modelDir, token):
	from huggingface_hub import hf_hub_download, snapshot_download

	def progress(msg):
		# Em modo download o stdout é texto simples, lido pelo plugin do NVDA.
		print(msg, flush=True)

	progress("Baixando o modelo Phonon 40m português...")
	snapshot_download(MODEL_REPO, local_dir=modelDir, token=token)

	voicesDir = os.path.join(modelDir, "voices")
	os.makedirs(voicesDir, exist_ok=True)
	progress("Baixando a lista de vozes...")
	listPath = hf_hub_download(VOICES_REPO, "voices.jsonl", token=token)
	count = 0
	with open(listPath, encoding="utf-8") as f:
		for line in f:
			line = line.strip()
			if not line:
				continue
			rec = json.loads(line)
			if not _isPortuguese(rec):
				continue
			fname = rec.get("filename") or rec.get("file") or rec.get("path")
			if not fname:
				continue
			name = rec.get("name") or os.path.splitext(os.path.basename(fname))[0]
			src = hf_hub_download(VOICES_REPO, fname, token=token)
			shutil.copyfile(src, os.path.join(voicesDir, safeName(name) + ".safetensors"))
			count += 1
			progress("Voz baixada: %s" % name)
	slim(modelDir, progress)
	progress("Concluído: %d vozes em português." % count)
	return 0


def slim(modelDir, progress=print):
	"""Remove só o cache do download. Todos os pesos ficam: o model.safetensors
	permite os modos "Máxima qualidade" e, se o ptts souber, montar q4k na hora."""
	cache = os.path.join(modelDir, ".cache")
	if os.path.isdir(cache):
		shutil.rmtree(cache, ignore_errors=True)


# ---------------------------------------------------------------------------
# Síntese
# ---------------------------------------------------------------------------

class Engine:
	def __init__(self, modelDir, lang, quant, extraVoicesDir=None, threads=None):
		import numpy as np
		import ptts
		self.np = np
		self.threadsApplied = None
		self.quantApplied = None
		self.tts = None
		tried = []
		for q in [quant, "q8", "f32"]:
			if q in tried:
				continue
			tried.append(q)
			try:
				self.tts = self._create(ptts, modelDir, lang, q, threads)
				self.quantApplied = q
				break
			except Exception:
				log("Modo %s indisponível, tentando o próximo:\n%s" % (q, traceback.format_exc()))
		if self.tts is None:
			raise RuntimeError("não foi possível carregar o modelo em nenhum modo (%s)" % ", ".join(tried))
		self.sampleRate = int(self.tts.sample_rate)
		self.voices = [str(v) for v in self.tts.voices]
		# Vozes importadas pelo usuário ficam fora do add-on (sobrevivem a atualizações).
		if extraVoicesDir and os.path.isdir(extraVoicesDir):
			for fname in sorted(os.listdir(extraVoicesDir)):
				if not fname.lower().endswith(".safetensors"):
					continue
				name = os.path.splitext(fname)[0]
				try:
					self.tts.add_voice(name, os.path.join(extraVoicesDir, fname))
					if name not in self.voices:
						self.voices.append(name)
				except Exception:
					log("Falha ao carregar a voz importada %s:\n%s" % (fname, traceback.format_exc()))
		self._conditionsOk = True

	def _create(self, ptts, modelDir, lang, quant, threads):
		kwargs = {"lang": lang}
		if quant and quant != "f32":
			kwargs["quant"] = quant
		if threads:
			# A documentação do ptts cita --threads na linha de comando, mas não
			# confirma o nome no Python; tentamos os nomes prováveis.
			for key in ("threads", "num_threads", "n_threads"):
				try:
					tts = ptts.TTS(modelDir, **dict(kwargs, **{key: int(threads)}))
					self.threadsApplied = key
					return tts
				except TypeError:
					continue
			log("Aviso: esta versão do ptts não aceita escolher threads no Python.")
		return ptts.TTS(modelDir, **kwargs)

	def warmup(self):
		# Primeira síntese aloca buffers; fazemos aqui para a 1ª fala do NVDA sair rápida.
		try:
			kw = {"voice": self.voices[0]} if self.voices else {}
			self.tts.synth("Olá.", **kw)
		except Exception:
			log(traceback.format_exc())

	def stream(self, text, voice, delta):
		kw = {}
		if voice:
			kw["voice"] = voice
		if self._conditionsOk and abs(delta) > 1e-3:
			kw["conditions"] = {"duration_delta": float(delta)}
		try:
			return self.tts.stream(text, **kw)
		except TypeError:
			# Versão do ptts sem "conditions": segue sem controle de velocidade.
			self._conditionsOk = False
			kw.pop("conditions", None)
			log("Aviso: esta versão do ptts não aceita conditions=; velocidade ignorada.")
			return self.tts.stream(text, **kw)

	def toPcm16(self, chunk, volume):
		np = self.np
		pcm = np.asarray(chunk, dtype=np.float32).reshape(-1)
		if volume != 1.0:
			pcm = pcm * volume
		np.clip(pcm, -1.0, 1.0, out=pcm)
		return (pcm * 32767.0).astype("<i2").tobytes()


SENTENCE_RE = re.compile(r"(?<=[.!?…;:])\s+(?=\S)")
SPLIT_MIN = 220  # só divide textos maiores que isto


def splitSentences(text):
	"""Divide textos longos em frases, juntando pedaços curtos.
	A primeira frase começa a tocar sem esperar o texto inteiro ser processado."""
	if len(text) < SPLIT_MIN:
		return [text]
	parts, cur = [], ""
	for piece in SENTENCE_RE.split(text):
		cur = (cur + " " + piece).strip() if cur else piece
		if len(cur) >= 40:
			parts.append(cur)
			cur = ""
	if cur:
		if parts and len(cur) < 15:
			parts[-1] += " " + cur
		else:
			parts.append(cur)
	return parts or [text]


class Stretcher:
	"""Acelera o áudio sem mudar o tom (WSOLA), em streaming.

	Usado pelo "Aumento especial de velocidade": o Phonon sozinho só acelera
	até certo ponto; isto permite falar 2x, 3x mais rápido mantendo a voz natural."""

	def __init__(self, np, sr, speed):
		self.np = np
		self.speed = float(speed)
		self.N = int(sr * 0.030)          # janela de 30 ms
		self.Hs = self.N // 2             # passo de saída
		self.Ha = self.Hs * self.speed    # passo de entrada
		self.tol = int(sr * 0.006)        # busca de ±6 ms
		self.win = np.hanning(self.N + 1)[:-1].astype(np.float32)
		self.pos = float(self.tol)        # início da próxima janela de análise
		self.prev = None                  # início da janela anterior escolhida
		self.out = np.zeros(self.N, np.float32)
		self.inbuf = np.zeros(self.tol, np.float32)

	def process(self, pcm):
		np = self.np
		self.inbuf = np.concatenate((self.inbuf, np.asarray(pcm, np.float32).reshape(-1)))
		N, Hs, tol = self.N, self.Hs, self.tol
		pieces = []
		while int(self.pos) + tol + N <= len(self.inbuf):
			base = int(self.pos)
			if self.prev is None:
				start = base
			else:
				natural = self.inbuf[self.prev + Hs:self.prev + Hs + N]
				region = self.inbuf[base - tol:base + tol + N]
				if len(natural) == N and len(region) >= N:
					corr = np.correlate(region, natural, "valid")
					start = base - tol + int(np.argmax(corr))
				else:
					start = base
			self.out += self.inbuf[start:start + N] * self.win
			pieces.append(self.out[:Hs].copy())
			self.out = np.concatenate((self.out[Hs:], np.zeros(Hs, np.float32)))
			self.prev = start
			self.pos += self.Ha
			# descarta o começo do buffer que não será mais usado
			drop = min(self.prev, int(self.pos) - tol)
			if drop > 4 * N:
				self.inbuf = self.inbuf[drop:]
				self.prev -= drop
				self.pos -= drop
		return np.concatenate(pieces) if pieces else np.zeros(0, np.float32)

	def flush(self):
		return self.out[:self.Hs].copy()


class Resampler:
	"""Reamostragem em streaming (interpolação linear). Fator > 1 deixa a voz
	mais aguda e mais curta; usado junto com o Stretcher para mudar só o tom."""

	def __init__(self, np, factor):
		self.np = np
		self.factor = float(factor)
		self.buf = np.zeros(0, np.float32)
		self.t = 0.0

	def process(self, pcm):
		np = self.np
		self.buf = np.concatenate((self.buf, np.asarray(pcm, np.float32).reshape(-1)))
		last = len(self.buf) - 1
		if last <= self.t:
			return np.zeros(0, np.float32)
		k = int((last - self.t) / self.factor) + 1
		pos = self.t + self.factor * np.arange(k)
		pos = pos[pos < last]
		if pos.size == 0:
			return np.zeros(0, np.float32)
		i = pos.astype(np.int64)
		f = (pos - i).astype(np.float32)
		out = self.buf[i] * (1.0 - f) + self.buf[i + 1] * f
		self.t = float(pos[-1] + self.factor)
		drop = int(self.t)
		if drop > 0:
			drop = min(drop, len(self.buf) - 1)
			self.buf = self.buf[drop:]
			self.t -= drop
		return out.astype(np.float32)


class AudioChain:
	"""Velocidade (sem mudar o tom) + tom (sem mudar a velocidade).

	Tom p: o áudio é esticado no tempo por p (WSOLA) e depois reamostrado por p,
	o que devolve a duração original com a altura multiplicada por p."""

	def __init__(self, np, sr, stretch, pitch):
		self.np = np
		speed = stretch / pitch
		self.stretcher = Stretcher(np, sr, speed) if abs(speed - 1.0) > 0.01 else None
		self.resampler = Resampler(np, pitch) if abs(pitch - 1.0) > 0.01 else None

	@property
	def active(self):
		return self.stretcher is not None or self.resampler is not None

	def process(self, pcm):
		if self.stretcher:
			pcm = self.stretcher.process(pcm)
		if self.resampler and len(pcm):
			pcm = self.resampler.process(pcm)
		return pcm

	def flush(self):
		pcm = self.stretcher.flush() if self.stretcher else self.np.zeros(0, self.np.float32)
		if self.resampler and len(pcm):
			pcm = self.resampler.process(pcm)
		return pcm


SILENCE = 0.012      # amplitude considerada silêncio
KEEP_MS = 8          # mantém um pouquinho antes da fala, para não cortar o ataque


class Server:
	def __init__(self, engine):
		self.engine = engine
		self.cancelUpto = 0
		self.queue = queue.Queue()
		self.speed = None  # média de quantas vezes o tempo real este PC gera

	def cancelled(self, ident):
		return ident <= self.cancelUpto

	def worker(self):
		while True:
			req = self.queue.get()
			if req is None:
				return
			ident = int(req["id"])
			try:
				text = req.get("text") or ""
				pieces = splitSentences(text) if req.get("split", True) else [text]
				trim = bool(req.get("trim", True))
				vol = float(req.get("volume", 1.0))
				first = True
				for piece in pieces:
					if not piece.strip() or self.cancelled(ident):
						continue
					self.speakPiece(ident, piece, req, vol, trim and first)
					first = False
			except Exception:
				log(traceback.format_exc())
			send(DONE, ident)

	def _prebufferBytes(self, text, req):
		"""Quanto áudio (em bytes) juntar antes de começar a tocar.

		"auto": se o PC gera mais devagar que o tempo real, segura o suficiente
		para a frase inteira tocar sem buracos; se gera rápido, só ~120 ms."""
		sr = self.engine.sampleRate
		mode = req.get("prebuffer", "auto")
		if mode == "whole":
			return None  # junta a frase inteira
		if mode != "auto":
			return int(sr * int(mode) / 1000) * 2
		ms = 120
		speed = self.speed
		if speed is None:
			ms = 250  # primeira fala: ainda não sabemos a velocidade deste PC
		elif speed < 1.15:
			# duração estimada da frase (~14 caracteres por segundo em português)
			dur = len(text) / 14.0 * (1.0 + float(req.get("delta", 0.0))) / float(req.get("stretch", 1.0))
			ms = max(ms, int(dur * (1.0 - min(speed, 1.0) + 0.15) * 1000))
		return int(sr * ms / 1000) * 2

	def speakPiece(self, ident, text, req, vol, trim):
		np = self.engine.np
		sr = self.engine.sampleRate
		keep = int(sr * KEEP_MS / 1000)
		started = not trim
		preBytes = self._prebufferBytes(text, req)
		chain = AudioChain(np, sr, float(req.get("stretch", 1.0)), float(req.get("pitch", 1.0)))
		stretcher = chain if chain.active else None
		buf, bufLen, flowing = [], 0, False
		total = 0
		t0 = time.perf_counter()
		genTime = 0.0
		with self.engine.stream(text, req.get("voice"), float(req.get("delta", 0.0))) as audio:
			for chunk in audio:
				if self.cancelled(ident):
					break  # sair do "with" interrompe a geração
				if not started:
					pcm = np.asarray(chunk, dtype=np.float32).reshape(-1)
					loud = np.flatnonzero(np.abs(pcm) > SILENCE)
					if loud.size == 0:
						continue  # bloco inteiro de silêncio: descarta
					chunk = pcm[max(0, int(loud[0]) - keep):]
					started = True
				if stretcher:
					chunk = stretcher.process(chunk)
					if chunk.size == 0:
						continue
				data = self.engine.toPcm16(chunk, vol)
				total += len(data)
				genTime = time.perf_counter() - t0
				if flowing:
					send(AUDIO, ident, data)
					continue
				buf.append(data)
				bufLen += len(data)
				if preBytes is not None and bufLen >= preBytes:
					send(AUDIO, ident, b"".join(buf))
					buf, bufLen, flowing = [], 0, True
		if stretcher and not self.cancelled(ident):
			tail = self.engine.toPcm16(stretcher.flush(), vol)
			buf.append(tail)
			total += len(tail)
		if buf and not self.cancelled(ident):
			send(AUDIO, ident, b"".join(buf))
		audioSec = total / 2.0 / sr
		if audioSec >= 0.4 and genTime > 0:
			speed = audioSec / genTime
			self.speed = speed if self.speed is None else 0.7 * self.speed + 0.3 * speed
			log("velocidade: %.2fs de audio em %.2fs = %.2fx tempo real (media %.2fx)%s" % (
				audioSec, genTime, speed, self.speed,
				"  <- abaixo de 1x: vai engasgar sem buffer" if speed < 1.0 else ""))

	def run(self):
		t = threading.Thread(target=self.worker, daemon=True)
		t.start()
		stdin = sys.stdin.buffer
		for raw in stdin:
			try:
				msg = json.loads(raw.decode("utf-8"))
			except Exception:
				continue
			cmd = msg.get("cmd")
			if cmd == "speak":
				self.queue.put(msg)
			elif cmd == "cancel":
				self.cancelUpto = max(self.cancelUpto, int(msg.get("upto", 0)))
			elif cmd == "quit":
				break
		self.queue.put(None)


def main():
	p = argparse.ArgumentParser()
	p.add_argument("--model", required=True)
	p.add_argument("--lang", default="pt")
	p.add_argument("--quant", default="q8")
	p.add_argument("--download", action="store_true")
	p.add_argument("--extra-voices", help="pasta com vozes importadas (.safetensors)")
	p.add_argument("--slim", action="store_true", help="apaga pesos não usados em q8 e sai")
	p.add_argument("--threads", type=int, default=0, help="núcleos de CPU (0 = automático)")
	p.add_argument("--say")
	p.add_argument("--voice")
	p.add_argument("-o", "--output", default="teste.wav")
	args = p.parse_args()

	if args.slim:
		slim(args.model)
		return 0

	if args.download:
		token = os.environ.get("HF_TOKEN") or None
		try:
			return download(args.model, token)
		except Exception as e:
			print("ERRO: %s" % e, flush=True)
			log(traceback.format_exc())
			return 1

	if args.say:
		engine = Engine(args.model, args.lang, args.quant, args.extra_voices, args.threads or None)
		print("Vozes:", ", ".join(engine.voices))
		kw = {"voice": args.voice} if args.voice else {}
		engine.tts.save(args.output, args.say, **kw)
		print("Salvo em", args.output)
		return 0

	try:
		engine = Engine(args.model, args.lang, args.quant, args.extra_voices, args.threads or None)
		engine.warmup()
	except Exception as e:
		log(traceback.format_exc())
		sendJson({"error": str(e)})
		return 1
	sendJson({"ready": True, "voices": engine.voices, "sample_rate": engine.sampleRate,
		"threads_applied": engine.threadsApplied, "quant_applied": engine.quantApplied})
	Server(engine).run()
	return 0


if __name__ == "__main__":
	sys.exit(main())
