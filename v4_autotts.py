"""V4-autoTTS: sentence-at-a-time VOCALOID4 desktop bridge.

Install: pip install g2p-en keyboard pygetwindow pyautogui pywin32
Requires a configured VOCALOID4 Editor and an English voicebank.
"""
from __future__ import annotations

import json
import ast
import concurrent.futures
import ctypes
import logging
import os
import queue
import re
import subprocess
import threading
import time
import tkinter as tk
import urllib.request
from collections import OrderedDict
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(os.environ.get("V4_AUTOTTS_HOME", r"C:\V4_autoTTS"))
BUFFER = ROOT / "v4_live_buffer.txt"
TUNELAB_EXE = Path(os.environ.get("TUNELAB_EXE", ""))
LOG = logging.getLogger("v4_autotts")
VOWELS = set("AA AE AH AO AW AY EH ER EY IH IY OW OY UH UW".split())
XSAMPA_VOWELS = {"@", "V", "e", "I", "i:", "{", "O:", "Q", "U", "u:", "@r", "eI", "aI", "OI", "@U", "aU", "I@", "e@", "U@", "O@", "Q@", "a", "i", "u", "o", "M"}
_G2P_MODEL = None
_CLOUD_CACHE: OrderedDict[str, str] = OrderedDict()
_CLOUD_CACHE_LIMIT = 512
_CLOUD_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="cloud-g2p")
_EMOTION_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="cloud-emotion")
_EMOTION_CACHE: OrderedDict[str, tuple[str, float]] = OrderedDict()
# English ARPAbet to VOCALOID English X-SAMPA phonetic symbols.
XSAMPA = {
    "AA":"Q", "AE":"{", "AH":"V", "AO":"O:", "AW":"aU", "AY":"aI", "EH":"e", "ER":"@r", "EY":"eI", "IH":"I", "IY":"i:", "OW":"@U", "OY":"OI", "UH":"U", "UW":"u:",
    "B":"b", "CH":"tS", "D":"d", "DH":"D", "F":"f", "G":"g", "HH":"h", "JH":"dZ", "K":"k", "L":"l", "M":"m", "N":"n", "NG":"N", "P":"p", "R":"r", "S":"s", "SH":"S", "T":"t", "TH":"T", "V":"v", "W":"w", "Y":"j", "Z":"z", "ZH":"Z",
}
MISAKI_TO_XSAMPA = {
    "b":"b", "d":"d", "f":"f", "h":"h", "j":"j", "k":"k", "l":"l", "m":"m", "n":"n", "p":"p", "s":"s", "t":"t", "v":"v", "w":"w", "z":"z",
    "ɡ":"g", "ŋ":"N", "ɹ":"r", "ʃ":"S", "ʒ":"Z", "ð":"D", "θ":"T", "ʤ":"dZ", "ʧ":"tS",
    "ə":"@", "i":"i:", "u":"u:", "ɑ":"Q", "ɔ":"O:", "ɛ":"e", "ɜ":"@r", "ɪ":"I", "ʊ":"U", "ʌ":"V",
    "A":"eI", "I":"aI", "W":"aU", "Y":"OI", "æ":"{", "O":"@U", "ᵊ":"@", "ɾ":"4",
}
JAPANESE_NAME_PHONEMES = {
    "hatsune": "h V t s u: n e",
    "miku": "m i: kh u:",
}
MISAKI_SPACE = "https://hexgrad-misaki-g2p.hf.space/gradio_api/call/predict"
APP_NAME = "V4-autoTTS"
ABBREVIATIONS = {
    "lol": "laughing out loud", "lmao": "laughing my ass off",
    "wtf": "what the fuck", "omg": "oh my god", "brb": "be right back",
    "ttyl": "talk to you later", "idk": "I do not know", "imo": "in my opinion",
    "btw": "by the way", "rofl": "rolling on the floor laughing", "etc": "et cetera",
}

def expand_abbreviations(text: str) -> str:
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, ABBREVIATIONS)) + r")\b", re.I)
    return pattern.sub(lambda match: ABBREVIATIONS[match.group(0).casefold()], text)

def parse_language_segments(text: str) -> list[tuple[str, str]]:
    """Split inline /en, /es, /ro, /ja markers; English is the default."""
    marker = re.compile(r"/(en|es|ro|ja)\b", re.I)
    matches = list(marker.finditer(text))
    if not matches:
        return [("en", text.strip())]
    result = []
    if text[:matches[0].start()].strip():
        result.append(("en", text[:matches[0].start()].strip()))
    for i, match in enumerate(matches):
        end = matches[i+1].start() if i+1 < len(matches) else len(text)
        chunk = text[match.end():end].strip()
        if chunk:
            lang = match.group(1).casefold()
            result.append(("ro" if lang == "ja" else lang, chunk))
    return result or [("en", text.strip())]

def spanish_phones(word: str) -> str:
    """Simple Latin-American Spanish G2P using VOCALOID Japanese symbols."""
    w = (word.casefold().replace("á","a").replace("é","e").replace("í","i")
         .replace("ó","o").replace("ú","u").replace("ü", "u"))
    out, i = [], 0
    while i < len(w):
        pair = w[i:i+2]
        if pair == "ch": out.append("tS"); i += 2; continue
        if pair == "ll": out.append("j"); i += 2; continue
        if pair == "rr": out.append("4"); i += 2; continue
        if pair == "qu" and i+2 < len(w) and w[i+2] in "ei": out.append("k"); i += 2; continue
        c = w[i]
        if c == "h": pass
        elif c in "aeiou": out.append("M" if c == "u" else c)
        elif c == "b": out.append("b")
        elif c == "c": out.append("s" if i+1 < len(w) and w[i+1] in "ei" else "k")
        elif c == "g": out.append("h" if i+1 < len(w) and w[i+1] in "ei" else "g")
        elif c == "j": out.append("h")
        elif c == "ñ": out.append("J")
        elif c == "r": out.append("4")
        elif c == "l": out.append("4")
        elif c == "v": out.append("b")
        elif c == "z": out.append("s")
        elif c == "x": out.extend(("k","s"))
        elif c in "dfkmnñpstwy": out.append({"y":"j"}.get(c,c))
        i += 1
    return " ".join(out)

def romaji_phones(word: str) -> str:
    """Convert common Hepburn romaji to VOCALOID Japanese phoneme symbols."""
    w = word.casefold().replace("ā","aa").replace("ī","ii").replace("ū","uu").replace("ē","ee").replace("ō","ou")
    out, i = [], 0
    vowels = {"a":"a", "i":"i", "u":"M", "e":"e", "o":"o"}
    while i < len(w):
        if i+1 < len(w) and w[i] == w[i+1] and w[i] not in "aeiou":
            out.append("N" if w[i] == "n" else w[i]); i += 1; continue
        pair = w[i:i+2]
        tri = w[i:i+3]
        if tri in {"shi","chi","tsu"}:
            out.extend({"shi":["S","i"],"chi":["tS","i"],"tsu":["ts","M"]}[tri]); i += 3; continue
        if pair in {"ja","ju","jo"}:
            out.extend({"ja":["dZ","a"],"ju":["dZ","M"],"jo":["dZ","o"]}[pair]); i += 2; continue
        if pair == "ny": out.append("J"); i += 2; continue
        if pair == "ry": out.append("4"); i += 2; continue
        if pair in {"ky","sh","ch","ts","ny","ry","gy","by","py","my","hy"}:
            out.append({"sh":"S","ch":"tS","ts":"ts","ny":"J","ry":"r","ky":"k","gy":"g","by":"b","py":"p","my":"m","hy":"h"}[pair]); i += 2; continue
        c = w[i]
        if c in vowels: out.append(vowels[c])
        elif c == "n":
            if i+1 < len(w) and w[i+1] == "i": out.append("J")
            elif i+1 < len(w) and w[i+1] in "aeou": out.append("n")
            else: out.append("N")
        elif c in "kgztdbpmsrfhyw": out.append({"y":"j","r":"4"}.get(c,c))
        i += 1
    return " ".join(out)

JAPANESE_NAME_PHONEMES_JP = {"hatsune": "h a ts M n e", "miku": "m i k M"}

def ensure_files() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    if not BUFFER.exists():
        BUFFER.write_text("", encoding="utf-8", newline="\n")

def g2p(text: str) -> list[str]:
    global _G2P_MODEL
    try:
        if _G2P_MODEL is None:
            from g2p_en import G2p
            _G2P_MODEL = G2p()
    except ImportError as exc:
        raise RuntimeError("Install the g2p-en package (pip install g2p-en) and restart.") from exc
    result = []
    for raw in _G2P_MODEL(text):
        p = re.sub(r"[012]$", "", raw) if raw else ""
        if p in XSAMPA:
            result.append(p)
    return result

def make_rows(text: str, word_notes: list[tuple[str, int, int, str]] | None = None) -> list[tuple[str, int, int]]:
    """Build phoneme rows for the TuneLab bridge buffer."""
    word_notes = word_notes or make_word_notes(text)
    rows = []
    for _word, _duration_ms, midi_note, override in word_notes:
        for phone in override.split():
            dur = 110 if phone in XSAMPA_VOWELS else 45
            rows.append((phone, dur, midi_note))
    if not rows:
        raise ValueError("No pronounceable phonemes found.")
    return rows

def _misaki_symbols(raw: str) -> str | None:
    """Convert the public Misaki Space's English symbols to VOCALOID X-SAMPA."""
    result = []
    for symbol in raw:
        if symbol in {"ˈ", "ˌ", "ː"} or symbol.isspace() or symbol in ".,!?;:'\"()-":
            continue
        mapped = MISAKI_TO_XSAMPA.get(symbol)
        if mapped is None:
            return None
        result.append(mapped)
    return " ".join(result) if result else None

def _trace_word_map(trace_text: str) -> dict[str, str]:
    """Extract per-word phonemes from Misaki's public demo trace."""
    try:
        root = ast.literal_eval(trace_text)
    except (ValueError, SyntaxError):
        return {}
    found = {}
    def visit(node):
        if isinstance(node, dict):
            # Misaki debug_all records tokens as nested dictionaries. The exact
            # field names vary slightly between Space revisions.
            word = node.get("text") or node.get("word") or node.get("token")
            phones = node.get("phonemes") or node.get("phoneme") or node.get("ps")
            if isinstance(word, str) and isinstance(phones, str):
                mapped = _misaki_symbols(phones)
                if mapped:
                    found[word.casefold()] = mapped
            for value in node.values():
                visit(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value)
    visit(root)
    return found

def cloud_g2p(text: str) -> dict[str, str]:
    """Call public no-key Misaki; short timeout and cache keep repeats fast."""
    words = re.findall(r"[\w]+(?:['’][\w]+)*", text, flags=re.UNICODE)
    missing = [word for word in words if word.casefold() not in _CLOUD_CACHE]
    if not missing:
        return {word.casefold(): _CLOUD_CACHE[word.casefold()] for word in words}
    payload = json.dumps({"data": [text, True, False]}).encode("utf-8")
    request = urllib.request.Request(MISAKI_SPACE, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=1.8) as response:
        event_id = json.loads(response.read().decode("utf-8")).get("event_id")
    if not event_id:
        raise RuntimeError("Cloud phonemizer did not return a job ID.")
    result_url = MISAKI_SPACE + "/" + event_id
    with urllib.request.urlopen(result_url, timeout=2.5) as response:
        stream = response.read().decode("utf-8", "replace")
    for line in stream.splitlines():
        if not line.startswith("data:"):
            continue
        data = json.loads(line[5:].strip())
        if isinstance(data, dict):
            data = data.get("data", [])
        if isinstance(data, list) and len(data) >= 3:
            mapped = _trace_word_map(str(data[2]))
            if mapped:
                _cache_cloud(mapped)
                return mapped
            # The demo emits one phoneme chunk per whitespace-delimited word.
            words = re.findall(r"[\w]+(?:['’][\w]+)*", text, flags=re.UNICODE)
            chunks = str(data[0]).split()
            if len(words) == len(chunks):
                mapped = {word.casefold(): value for word, chunk in zip(words, chunks) if (value := _misaki_symbols(chunk))}
                _cache_cloud(mapped)
                return mapped
    raise RuntimeError("Cloud phonemizer returned no usable word-aligned phonemes.")

def _cache_cloud(values: dict[str, str]) -> None:
    for word, phones in values.items():
        _CLOUD_CACHE[word] = phones
        _CLOUD_CACHE.move_to_end(word)
    while len(_CLOUD_CACHE) > _CLOUD_CACHE_LIMIT:
        _CLOUD_CACHE.popitem(last=False)

def cloud_emotion(text: str) -> tuple[str, float]:
    """Classify phrase emotion through HF Inference Providers (HF_TOKEN)."""
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        raise RuntimeError("HF_TOKEN is not configured")
    url = "https://router.huggingface.co/hf-inference/models/j-hartmann/emotion-english-distilroberta-base"
    body = json.dumps({"inputs": text[:512], "parameters": {"top_k": 6}}).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data and isinstance(data[0], list):
        data = data[0]
    if not isinstance(data, list) or not data:
        raise RuntimeError("Emotion service returned no labels")
    best = max(data, key=lambda item: float(item.get("score", 0)))
    return str(best.get("label", "neutral")).casefold(), float(best.get("score", 0))

def make_word_notes(text: str, cloud_map: dict[str, str] | None = None,
                    emotion: tuple[str, float] | None = None,
                    shouting: bool = False, language: str = "en") -> list[tuple[str, int, int, str]]:
    """Build text notes with bank-native phoneme overrides and local durations."""
    cloud_map = cloud_map or {}
    tokens = re.findall(r"[\w]+(?:['’][\w]+)*|[.,!?;:]", text, flags=re.UNICODE)
    words = []
    for token in tokens:
        if not re.search(r"\w", token):
            continue
        normalized = token.replace("’", "'")
        phoneme_override = (JAPANESE_NAME_PHONEMES_JP.get(normalized.casefold()) if language in {"es", "ro"} else None)
        phoneme_override = phoneme_override or (spanish_phones(normalized) if language == "es" else
                            romaji_phones(normalized) if language == "ro" else
                            JAPANESE_NAME_PHONEMES.get(normalized.casefold()) or cloud_map.get(normalized.casefold()))
        if not phoneme_override:
            phones = g2p(token)
            if not phones:
                continue
            phoneme_override = " ".join(XSAMPA[phone] for phone in phones)
        phone_tokens = phoneme_override.split()
        if not phone_tokens:
            continue
        duration_ms = sum(110 if phone in XSAMPA_VOWELS else 45 for phone in phone_tokens)
        words.append([normalized, duration_ms, 60, phoneme_override])
    if not words:
        raise ValueError("No pronounceable English words found.")
    # Expressive spoken contour: use broad style traits from the user's
    # reference (wide phrase range, little sustained vibrato), not its notes.
    count = len(words)
    question = text.rstrip().endswith("?")
    exclamation = text.rstrip().endswith("!")
    emotion_name, emotion_score = emotion or ("neutral", 0.0)
    emotion_shift = {"joy": 2, "surprise": 2, "anger": 1, "fear": 1,
                     "sadness": -2, "disgust": -1, "neutral": 0}.get(emotion_name, 0)
    if emotion_score < 0.42:
        emotion_shift = 0
    for i, item in enumerate(words):
        word = item[0].casefold().strip("'’")
        progress = i / max(1, count - 1)
        # A mild conversational arc, roughly within A3–E4.
        contour = round(4.0 * progress - 2.0)
        if i == 0:
            contour -= 2
        if word in {"a", "an", "the", "to", "of", "and", "or", "is", "are", "was", "were", "i", "you", "it"}:
            contour -= 2
        else:
            contour += 2
        if i == count - 1:
            contour += 4 if question else (-2 if not exclamation else 3)
        if emotion_name in {"joy", "surprise"}:
            contour = round(contour * 1.25)
        elif emotion_name in {"sadness", "fear"}:
            contour = round(contour * 0.8)
        # Keep speech in a comfortable Miku V4 English range; the source
        # reference is used only for broad movement, never its note sequence.
        word_shout = bool(re.fullmatch(r"[A-Z]{2,}(?:['’][A-Z]+)?", item[0]))
        item[2] = max(60, min(76, 64 + contour + emotion_shift + (5 if shouting or word_shout else 0)))
    # Keep the last vowel/consonant release inside the part boundary. Some
    # TuneLab/V5Bridge builds otherwise stop exactly on the final note-off.
    last = words[-1]
    words[-1] = [last[0], last[1] + 150, last[2], last[3]]
    return [(word, duration_ms, pitch, phoneme_override) for word, duration_ms, pitch, phoneme_override in words]

class App:
    def __init__(self):
        ensure_files()
        self.events = queue.Queue()
        self.root = tk.Tk()
        self.root.title("V4-autoTTS")
        self.root.geometry("520x150")
        self.root.resizable(False, False)
        self.root.configure(bg="#151820")
        tk.Label(self.root, text="V4-autoTTS is running. Type a phrase and press Enter or Send.\nAlt+T opens the compact overlay; F10 requests stop.", bg="#151820", fg="white", justify="left", font=("Segoe UI", 10)).pack(anchor="w", padx=14, pady=(14, 8))
        row = tk.Frame(self.root, bg="#151820")
        row.pack(fill="x", padx=14)
        self.main_entry = tk.Entry(row, font=("Segoe UI", 12))
        self.main_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.main_entry.bind("<Return>", lambda _e: self.events.put(("submit", self.main_entry.get())))
        tk.Button(row, text="Send", command=lambda: self.events.put(("submit", self.main_entry.get()))).pack(side="left", padx=(8, 0), ipady=2)
        self.status_var = tk.StringVar(value="Ready")
        tk.Label(self.root, textvariable=self.status_var, bg="#151820", fg="#aeb8c9", anchor="w", font=("Segoe UI", 9)).pack(fill="x", padx=14, pady=(5, 0))
        self.overlay = None
        self.entry = None
        self.previous_hwnd = None
        self.stop_flag = threading.Event()
        self.playback_thread = None
        self.hotkey_stop = threading.Event()
        self.hotkey_thread = threading.Thread(target=self._watch_hotkeys, daemon=True)
        self.hotkey_thread.start()
        self.root.after(30, self._poll)
        self.root.mainloop()

    def _watch_hotkeys(self):
        """Poll Windows key state; unlike low-level hooks this needs no hook driver."""
        try:
            user32 = ctypes.windll.user32
        except Exception as exc:
            self.events.put(("error", f"Windows hotkey polling is unavailable: {exc}"))
            return
        vk_alt, vk_t, vk_f10 = 0x12, 0x54, 0x79
        was_open, was_stop = False, False
        while not self.hotkey_stop.is_set():
            alt = bool(user32.GetAsyncKeyState(vk_alt) & 0x8000)
            t_down = bool(user32.GetAsyncKeyState(vk_t) & 0x8000)
            f10_down = bool(user32.GetAsyncKeyState(vk_f10) & 0x8000)
            open_now = alt and t_down
            if open_now and not was_open:
                self.events.put(("open", None))
            if f10_down and not was_stop:
                self.events.put(("stop", None))
            was_open, was_stop = open_now, f10_down
            time.sleep(0.025)

    def _poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "open": self.show_overlay()
                elif kind == "submit": self.submit(value)
                elif kind == "cancel": self.hide_overlay()
                elif kind == "stop": self.quick_stop()
                elif kind == "status": self.status_var.set(value)
                elif kind == "error": messagebox.showerror(APP_NAME, value)
        except queue.Empty: pass
        self.root.after(30, self._poll)

    def show_overlay(self):
        if self.overlay: return
        try:
            import win32gui
            self.previous_hwnd = win32gui.GetForegroundWindow()
        except Exception: self.previous_hwnd = None
        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True); self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg="#151820")
        w, h = min(900, self.overlay.winfo_screenwidth()-40), 104
        x, y = (self.overlay.winfo_screenwidth()-w)//2, self.overlay.winfo_screenheight()-h-30
        self.overlay.geometry(f"{w}x{h}+{x}+{y}")
        controls = tk.Frame(self.overlay, bg="#151820")
        controls.pack(fill="x", padx=10, pady=(7, 0))
        tk.Label(controls, text="Language", bg="#151820", fg="#aeb8c9").pack(side="left", padx=(0, 6))
        self.language_var = tk.StringVar(value="English")
        self.language_box = ttk.Combobox(controls, textvariable=self.language_var,
                                         values=("English", "Spanish (/es)", "Romaji (/ro)"),
                                         state="readonly", width=18)
        self.language_box.pack(side="left")
        self.language_box.bind("<<ComboboxSelected>>", self._set_overlay_language)
        tk.Button(controls, text="Record voice", command=self._record_voice).pack(side="right")
        self.entry = tk.Entry(self.overlay, font=("Segoe UI", 20), bg="#202632", fg="white", insertbackground="white", relief="flat")
        self.entry.pack(fill="both", expand=True, padx=10, pady=(5, 8))
        self.entry.bind("<Return>", lambda _e: self.events.put(("submit", self.entry.get())))
        self.entry.bind("<Escape>", lambda _e: self.events.put(("cancel", None)))
        self.entry.focus_force()

    def _set_overlay_language(self, _event=None):
        prefixes = {"English": "", "Spanish (/es)": "/es ", "Romaji (/ro)": "/ro "}
        body = re.sub(r"^\s*/(?:es|ro)\b\s*", "", self.entry.get(), flags=re.I)
        prefix = prefixes.get(self.language_var.get(), "")
        self.entry.delete(0, "end")
        self.entry.insert(0, prefix + body)
        self.entry.icursor("end")
        self.entry.focus_force()

    def _record_voice(self):
        """Use Windows voice typing to dictate into the overlay entry."""
        if not self.entry:
            return
        self.entry.focus_force()
        try:
            import pyautogui
            pyautogui.hotkey("win", "h")
        except Exception as exc:
            self.status_var.set(f"Windows voice typing unavailable: {exc}")

    def hide_overlay(self):
        if self.overlay:
            self.overlay.destroy(); self.overlay = self.entry = None
        if self.previous_hwnd:
            try:
                import win32gui
                win32gui.SetForegroundWindow(self.previous_hwnd)
            except Exception: pass

    def submit(self, text):
        if hasattr(self, "main_entry"):
            self.main_entry.delete(0, "end")
        self.hide_overlay()
        text = text.strip()
        if not text: return
        self.stop_flag.clear()
        self.events.put(("status", "Getting cloud phonemes..."))
        self.playback_thread = threading.Thread(target=self._prepare_and_launch, args=(text,), daemon=True)
        self.playback_thread.start()

    def _prepare_and_launch(self, text):
        try:
            language = "en"
            command = re.match(r"^\s*/(es|ro)\b\s*", text, re.I)
            if command:
                language = command.group(1).casefold()
                text = text[command.end():]
            spoken_text = expand_abbreviations(text)
            letters = [c for c in text if c.isalpha()]
            shouting = bool(re.search(r"\b(?:scream|screaming|shout|shouting|yell|yelling)\b", text, re.I) or "!!!" in text)
            # Local G2P builds the phrase immediately. The public cloud call
            # runs alongside it and is used when already cached or quick; a
            # cold/slow public Space must not stall a live stream.
            cached = {w.casefold(): _CLOUD_CACHE[w.casefold()]
                      for w in re.findall(r"[\w]+(?:['’][\w]+)*", spoken_text, flags=re.UNICODE)
                      if language == "en" and w.casefold() in _CLOUD_CACHE}
            cloud_future = _CLOUD_POOL.submit(cloud_g2p, spoken_text) if language == "en" else None
            if cloud_future:
                cloud_future.add_done_callback(
                    lambda future: LOG.info("Cloud G2P cache updated") if future.exception() is None
                    else LOG.info("Cloud G2P request failed: %s", future.exception())
                )
            word_notes = make_word_notes(spoken_text, cached, shouting=shouting, language=language)
            scream_word_indexes = [i for i, (word, _dur, _pitch, _phones) in enumerate(word_notes)
                                   if re.fullmatch(r"[A-Z]{2,}(?:['’][A-Z]+)?", word)]
            if shouting:
                scream_word_indexes = list(range(len(word_notes)))
            emotion_key = spoken_text.casefold().strip()
            emotion = _EMOTION_CACHE.get(emotion_key) if language == "en" else None
            if emotion:
                word_notes = make_word_notes(spoken_text, cached, emotion, shouting, language)
            elif language == "en" and os.environ.get("HF_TOKEN", "").strip():
                emotion_future = _EMOTION_POOL.submit(cloud_emotion, spoken_text)
                def remember_emotion(future, key=emotion_key):
                    try:
                        _EMOTION_CACHE[key] = future.result()
                        while len(_EMOTION_CACHE) > 256:
                            _EMOTION_CACHE.popitem(last=False)
                    except Exception as exc:
                        LOG.info("Hugging Face emotion tuning unavailable: %s", exc)
                emotion_future.add_done_callback(remember_emotion)
                if emotion_future.done():
                    try:
                        emotion = emotion_future.result()
                        _EMOTION_CACHE[emotion_key] = emotion
                        word_notes = make_word_notes(spoken_text, cached, emotion, shouting, language)
                    except Exception as exc:
                        LOG.info("Hugging Face emotion tuning unavailable: %s", exc)
            cloud_map = cached
            source = "Cloud phonemes (cached)" if cached else "Fast local phonemes; cloud updating cache"
            if cloud_future and cloud_future.done():
                try:
                    cloud_map = cloud_future.result()
                    word_notes = make_word_notes(spoken_text, cloud_map, shouting=shouting, language=language)
                    scream_word_indexes = [i for i, (word, _dur, _pitch, _phones) in enumerate(word_notes)
                                           if re.fullmatch(r"[A-Z]{2,}(?:['’][A-Z]+)?", word)]
                    if shouting:
                        scream_word_indexes = list(range(len(word_notes)))
                    source = "Cloud phonemes ready"
                except Exception as exc:
                    LOG.info("Free cloud G2P unavailable; using local result: %s", exc)
            rows = make_rows(spoken_text, word_notes)
            BUFFER.write_text("".join(f"{p}|{d}|{n}\n" for p,d,n in rows), encoding="ascii", newline="\n")
            from tunelab_bridge import create_project
            project_path = create_project(word_notes, shouting=shouting,
                                          scream_word_indexes=scream_word_indexes, language=language)
            self.events.put(("status", source))
            self._launch_tunelab(project_path)
        except Exception as exc:
            LOG.exception("Utterance preparation failed")
            self.events.put(("error", str(exc)))

    @staticmethod
    def _tunelab_windows(gw):
        return [w for w in gw.getAllWindows() if "tunelab q" in w.title.casefold()]

    def _launch_tunelab(self, project_path):
        try:
            import pygetwindow as gw, pyautogui
            if not TUNELAB_EXE.is_file():
                raise RuntimeError("Set TUNELAB_EXE to the full path of TuneLab Q.exe in Run_V4_autoTTS.bat.")
            render_log = Path(os.environ.get("APPDATA", "")) / "TuneLabQ" / "TLQ_phonemes.log"
            before = render_log.read_text(encoding="utf-8", errors="replace") if render_log.is_file() else ""
            previous_render = next((line for line in reversed(before.splitlines()) if "render finished" in line.casefold()), "")
            # Some bridge builds fail to create render work files when TEMP
            # inherits a packaged-app/sandbox path. Give TuneLab a normal,
            # writable per-user Windows temp directory.
            temp_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Temp"
            temp_dir.mkdir(parents=True, exist_ok=True)
            child_env = os.environ.copy()
            child_env["TEMP"] = str(temp_dir)
            child_env["TMP"] = str(temp_dir)
            subprocess.Popen([str(TUNELAB_EXE), str(project_path)], cwd=str(TUNELAB_EXE.parent), env=child_env)
            win = None
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and not self.stop_flag.is_set():
                wins = self._tunelab_windows(gw)
                win = next((w for w in wins if project_path.stem.casefold() in w.title.casefold()), None)
                if not win and wins:
                    # TuneLab may keep a generic/old title while opening the
                    # new project; reuse its visible window instead of failing
                    # solely because its caption did not refresh.
                    win = wins[-1]
                if win: break
                time.sleep(0.2)
            if not win:
                LOG.warning("No TuneLab Q window became available for %s", project_path.name)
                self.events.put(("status", "TuneLab Q window not found; open TuneLab once and try again"))
                return
            try:
                win.activate()
            except Exception as activate_exc:
                # pygetwindow can report a spurious Windows error 0 even when
                # TuneLab is alive. Use the window handle directly and keep
                # the render/playback path moving.
                LOG.info("pygetwindow activation fallback: %s", activate_exc)
                try:
                    import win32gui
                    hwnd = getattr(win, "_hWnd", None)
                    if hwnd:
                        win32gui.ShowWindow(hwnd, 9)
                        win32gui.SetForegroundWindow(hwnd)
                except Exception as native_exc:
                    LOG.warning("TuneLab native activation fallback failed: %s", native_exc)
            # The bridge renders asynchronously after a project opens. Starting
            # playback before this completes can truncate the final word.
            ready_deadline = time.monotonic() + 8.0
            rendered = False
            while time.monotonic() < ready_deadline and not self.stop_flag.is_set():
                try:
                    if render_log.is_file():
                        fresh = render_log.read_text(encoding="utf-8", errors="replace")
                        render_lines = [line for line in fresh.splitlines()
                                        if re.search(r"render finished.*voice=VOCALOID5", line, re.I)]
                        rendered = bool(render_lines and render_lines[-1] != previous_render)
                        if rendered: break
                except OSError:
                    pass
                time.sleep(0.08)
            if self.stop_flag.is_set():
                return
            if not rendered:
                LOG.warning("TuneLab render-ready log was not observed after 8 seconds; starting playback to avoid a stuck live line")
                time.sleep(0.25)
            pyautogui.press("home"); time.sleep(0.06); pyautogui.press("space")
        except Exception as exc:
            LOG.exception("TuneLab Q launch failed")
            self.events.put(("status", f"TuneLab launch issue: {exc}"))

    def quick_stop(self):
        self.stop_flag.set()
        try:
            import pygetwindow as gw, pyautogui
            wins = self._tunelab_windows(gw)
            if wins:
                wins[0].activate(); time.sleep(0.04); pyautogui.press("space")
        except Exception as exc: LOG.warning("Stop shortcut failed: %s", exc)

def main():
    try:
        ensure_files()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", filename=str(ROOT / "v4_autotts.log"))
        App()
    except Exception as exc:
        logging.exception("Startup failed")
        try: messagebox.showerror(APP_NAME, str(exc))
        except Exception: print(exc)

if __name__ == "__main__": main()
