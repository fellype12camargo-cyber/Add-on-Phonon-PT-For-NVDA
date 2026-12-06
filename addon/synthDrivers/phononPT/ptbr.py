# -*- coding: utf-8 -*-
"""Normalização de texto em português do Brasil antes de enviar ao Phonon.

O normalizador interno do Phonon erra em alguns casos que o NVDA fala o tempo
todo: letras soltas ("R" virava "cerre") e hora seguida de data
("23:15, 27/11/2026" virava "...27 segundos/11/2026"). Aqui esses casos são
escritos por extenso, sem ambiguidade."""

import re

# ---------------------------------------------------------------------------
# Números por extenso
# ---------------------------------------------------------------------------

_UNITS_M = ["zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove",
	"dez", "onze", "doze", "treze", "catorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"]
_TENS = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"]
_HUNDREDS_M = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos",
	"seiscentos", "setecentos", "oitocentos", "novecentos"]


def _unit(n, fem):
	if fem and n == 1:
		return "uma"
	if fem and n == 2:
		return "duas"
	return _UNITS_M[n]


def _below1000(n, fem):
	if n < 20:
		return _unit(n, fem)
	if n < 100:
		t, u = divmod(n, 10)
		return _TENS[t] + ("" if u == 0 else " e " + _unit(u, fem))
	if n == 100:
		return "cem"
	h, rest = divmod(n, 100)
	word = _HUNDREDS_M[h]
	if fem and h >= 2:
		word = word[:-2] + "as"  # duzentas, trezentas...
	return word + ("" if rest == 0 else " e " + _below1000(rest, fem))


_SCALES = [  # (valor, singular, plural)
	(10 ** 12, "trilhão", "trilhões"),
	(10 ** 9, "bilhão", "bilhões"),
	(10 ** 6, "milhão", "milhões"),
	(10 ** 3, "mil", "mil"),
]


def numberToWords(n, fem=False):
	"""Inteiro por extenso (até 999 trilhões). fem=True para 'uma', 'duas', 'duzentas'."""
	n = int(n)
	if n < 0:
		return "menos " + numberToWords(-n, fem)
	if n < 1000:
		return _below1000(n, fem)
	if n >= 10 ** 15:
		return digitsToWords(str(n))
	groups = []  # (valor do grupo, texto)
	rest = n
	for value, sing, plur in _SCALES:
		g, rest = divmod(rest, value)
		if not g:
			continue
		if value == 1000:
			# "mil", "dois mil", "duzentas mil" (feminino só nos números do grupo)
			txt = "mil" if g == 1 else _below1000(g, fem) + " mil"
		else:
			# milhão/bilhão/trilhão são masculinos: "dois milhões", "duzentos milhões"
			txt = "um " + sing if g == 1 else _below1000(g, False) + " " + plur
		groups.append((g, txt))
	if rest:
		groups.append((rest, _below1000(rest, fem)))
	if len(groups) == 1:
		return groups[0][1]
	# "e" antes do último grupo quando ele é < 100 ou centena redonda:
	# "mil e cem", "dois mil e vinte e seis", "um milhão e cem mil"; mas "mil duzentos e trinta"
	lastVal, lastTxt = groups[-1]
	joiner = " e " if (lastVal < 100 or lastVal % 100 == 0) else " "
	return " ".join(t for _, t in groups[:-1]) + joiner + lastTxt


_DIGITS = ["zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"]


def digitsToWords(digits):
	"""Algarismo por algarismo: '007' -> 'zero zero sete' (códigos, CEP, telefone)."""
	return " ".join(_DIGITS[int(c)] for c in digits if c.isdigit())


# Ordinais: 1º primeiro, 2ª segunda, 21º vigésimo primeiro...
_ORD_UNITS = ["", "primeiro", "segundo", "terceiro", "quarto", "quinto", "sexto", "sétimo", "oitavo", "nono"]
_ORD_TENS = ["", "décimo", "vigésimo", "trigésimo", "quadragésimo", "quinquagésimo",
	"sexagésimo", "septuagésimo", "octogésimo", "nonagésimo"]
_ORD_HUNDREDS = ["", "centésimo", "ducentésimo", "trecentésimo", "quadringentésimo", "quingentésimo",
	"sexcentésimo", "septingentésimo", "octingentésimo", "noningentésimo"]


def ordinalToWords(n, fem=False):
	n = int(n)
	if n <= 0 or n >= 10000:
		return numberToWords(n, fem)
	parts = []  # (texto, é palavra ordinal que flexiona?)
	th, n = divmod(n, 1000)
	if th:
		if th > 1:
			parts.append((numberToWords(th), False))  # "dois milésimos": "dois" não flexiona
		parts.append(("milésimo", True))
	h, n = divmod(n, 100)
	t, u = divmod(n, 10)
	if h:
		parts.append((_ORD_HUNDREDS[h], True))
	if t:
		parts.append((_ORD_TENS[t], True))
	if u:
		parts.append((_ORD_UNITS[u], True))
	if fem:
		parts = [(w[:-1] + "a" if flex else w, flex) for w, flex in parts]
	return " ".join(w for w, _ in parts)


# ---------------------------------------------------------------------------
# Letras e caracteres
# ---------------------------------------------------------------------------

LETTERS = {
	"a": "á", "b": "bê", "c": "cê", "d": "dê", "e": "é", "f": "éfe", "g": "gê",
	"h": "agá", "i": "í", "j": "jóta", "k": "cá", "l": "éle", "m": "ême",
	"n": "êne", "o": "ó", "p": "pê", "q": "quê", "r": "érre", "s": "ésse",
	"t": "tê", "u": "ú", "v": "vê", "w": "dáblio", "x": "xís", "y": "ípsilon",
	"z": "zê",
	"á": "á agudo", "é": "é agudo", "í": "í agudo", "ó": "ó agudo", "ú": "ú agudo",
	"â": "á circunflexo", "ê": "ê circunflexo", "ô": "ô circunflexo",
	"ã": "á til", "õ": "ó til", "à": "á crase", "ü": "ú trema", "ç": "cê cedilha",
	"ñ": "êne til",
}


def charName(ch):
	"""Nome falado de um caractere (para soletrar)."""
	low = ch.lower()
	if low in LETTERS:
		return LETTERS[low]
	if ch.isdigit():
		return numberToWords(int(ch))
	if ch.isspace():
		return "espaço"
	return ch  # pontuação já chega descrita pelo NVDA


def spell(text):
	"""Texto em modo de caractere: cada caractere vira seu nome."""
	names = [charName(c) for c in text if not (c.isspace() and len(text) > 1)]
	return ", ".join(n for n in names if n)


# ---------------------------------------------------------------------------
# Hora e data
# ---------------------------------------------------------------------------

MONTHS = ["", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
	"agosto", "setembro", "outubro", "novembro", "dezembro"]

_DATE_RE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![\d/])")
_TIME_RE = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?![\d:])")


def _dateRepl(m):
	day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
	if not (1 <= day <= 31 and 1 <= month <= 12):
		return m.group(0)
	y = int(year)
	if len(year) == 2:
		y += 2000 if y < 70 else 1900
	dayWords = "primeiro" if day == 1 else numberToWords(day)
	return "%s de %s de %s" % (dayWords, MONTHS[month], numberToWords(y))


def _timeRepl(m):
	h, mi = int(m.group(1)), int(m.group(2))
	s = m.group(3)
	out = numberToWords(h, fem=True) + (" hora" if h == 1 else " horas")
	if mi:
		out += " e " + numberToWords(mi) + (" minuto" if mi == 1 else " minutos")
	if s is not None and int(s):
		sec = int(s)
		out += " e " + numberToWords(sec) + (" segundo" if sec == 1 else " segundos")
	return out


# ---------------------------------------------------------------------------
# Números em geral (o normalizador do Phonon lia 105 como "cem cinco")
# ---------------------------------------------------------------------------

def _decimalWords(intPart, decPart, fem=False):
	"""'3', '14' -> 'três vírgula catorze'; '3', '05' -> 'três vírgula zero cinco'."""
	words = _intWords(intPart, fem)
	if decPart.startswith("0") or len(decPart) > 3:
		dec = digitsToWords(decPart)
	else:
		dec = numberToWords(int(decPart))
	return words + " vírgula " + dec


def _intWords(digits, fem=False):
	digits = digits.replace(".", "")
	if len(digits) > 1 and digits.startswith("0"):
		return digitsToWords(digits)  # código com zero à esquerda
	if len(digits) > 15:
		return digitsToWords(digits)
	return numberToWords(int(digits), fem)


def _numberText(raw, fem=False):
	"""Número escrito ('1.234,56', '1500', '3,14', '2.5') por extenso."""
	if "," in raw:
		intPart, decPart = raw.split(",", 1)
		return _decimalWords(intPart, decPart, fem)
	if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
		return _intWords(raw, fem)  # separador de milhar
	if "." in raw:
		intPart, decPart = raw.split(".", 1)
		return _intWords(intPart, fem) + " ponto " + (
			digitsToWords(decPart) if decPart.startswith("0") or len(decPart) > 3 else numberToWords(int(decPart)))
	return _intWords(raw, fem)


_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
_CURRENCY_RE = re.compile(r"(R\$|US\$|\$|€)\s?(" + _NUM + r")(?!\d)")
_PERCENT_RE = re.compile(r"(?<![\d.,])(" + _NUM + r")\s?%")
_ORDINAL_RE = re.compile(r"(?<![\d.,])(\d{1,4})\s?([ºª°]|\.º|\.ª)(?!\w)")
_NEG_RE = re.compile(r"(?:(?<=^)|(?<=[\s(\[=:]))[-−–](?=\d)")
_NUMBER_RE = re.compile(r"(?<![\d.,])(" + _NUM + r")(?![\d])")
_CURRENCY_NAMES = {"R$": ("real", "reais"), "US$": ("dólar", "dólares"), "$": ("dólar", "dólares"), "€": ("euro", "euros")}


def _currencyRepl(m):
	sing, plur = _CURRENCY_NAMES[m.group(1)]
	raw = m.group(2)
	if "," in raw:
		intPart, cents = raw.split(",", 1)
	elif re.fullmatch(r"\d+\.\d{2}", raw):
		intPart, cents = raw.split(".")  # US$ 10.50
	else:
		intPart, cents = raw, ""
	value = int(intPart.replace(".", "") or "0")
	parts = []
	if value or not cents:
		parts.append("%s %s" % (numberToWords(value), sing if value == 1 else plur))
	if cents and len(cents) <= 2:
		c = int(cents.ljust(2, "0"))
		if c:
			parts.append("%s %s" % (numberToWords(c), "centavo" if c == 1 else "centavos"))
	elif cents:
		return _numberText(raw) + " " + plur
	return " e ".join(parts)


def _ordinalRepl(m):
	return ordinalToWords(m.group(1), fem="ª" in m.group(2))


_HOURS_RE = re.compile(r"(?<![\d.,])(\d{1,2})h(?:([0-5]\d)(?:min)?)?(?![a-zA-Z])")
_VERSION_RE = re.compile(r"(?<![\d.,])\d+(?:\.\d+){2,}(?![\d])")
_RANGE_RE = re.compile(r"(?<![\d.,\-])(\d+)-(\d+)(?![\d\-])")
_SPACES_RE = re.compile(r"[ \t]{2,}")


def _hoursRepl(m):
	h = int(m.group(1))
	out = numberToWords(h, fem=True) + (" hora" if h == 1 else " horas")
	if m.group(2) and int(m.group(2)):
		mi = int(m.group(2))
		out += " e " + numberToWords(mi) + (" minuto" if mi == 1 else " minutos")
	return out


def _versionRepl(m):
	raw = m.group(0)
	if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
		return raw  # é milhar ("1.234.567"); fica para a regra geral
	return " ponto ".join(_intWords(p) for p in raw.split("."))


def _rangeRepl(m):
	a, b = m.group(1), m.group(2)
	if len(a) >= 5 or len(b) >= 5 or a.startswith("0") or b.startswith("0"):
		# telefone, CEP, código: algarismo por algarismo, com pausa no hífen
		return digitsToWords(a) + ", " + digitsToWords(b)
	return _intWords(a) + " a " + _intWords(b)  # intervalo: "10-20" -> "dez a vinte"


def _spaced(repl):
	"""Põe espaço quando o número estava grudado em letras ("MP3", "4K")."""
	def wrapper(m):
		words = repl(m)
		src = m.string
		before = src[m.start() - 1] if m.start() > 0 else ""
		after = src[m.end()] if m.end() < len(src) else ""
		if before.isalpha():
			words = " " + words
		if after.isalpha():
			words = words + " "
		return words
	return wrapper


def normalizeNumbers(text):
	text = _CURRENCY_RE.sub(_currencyRepl, text)
	text = _PERCENT_RE.sub(lambda m: _numberText(m.group(1)) + " por cento", text)
	text = _ORDINAL_RE.sub(_ordinalRepl, text)
	text = _HOURS_RE.sub(_hoursRepl, text)
	text = _VERSION_RE.sub(_spaced(_versionRepl), text)
	text = _RANGE_RE.sub(_spaced(_rangeRepl), text)
	text = _NEG_RE.sub("menos ", text)
	text = _NUMBER_RE.sub(_spaced(lambda m: _numberText(m.group(1))), text)
	return _SPACES_RE.sub(" ", text)


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------

def normalize(text):
	stripped = text.strip()
	if not stripped:
		return text
	# Letra sozinha (ex.: eco de digitação sem modo de caractere)
	if len(stripped) == 1 and stripped.lower() in LETTERS:
		return LETTERS[stripped.lower()]
	text = _DATE_RE.sub(_dateRepl, text)
	text = _TIME_RE.sub(_timeRepl, text)
	text = normalizeNumbers(text)
	return text
