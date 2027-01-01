"""Create small TuneLab Q projects from the saved local Miku template."""
from __future__ import annotations

import struct
import statistics
import time
from pathlib import Path

ROOT = Path(__import__("os").environ.get("V4_AUTOTTS_HOME", r"C:\V4_autoTTS"))
TEMPLATE = ROOT / "TuneLab_template.tlpx"
JAPANESE_TEMPLATE = ROOT / "TuneLab_template_jp.tlpx"
CURVE_TEMPLATE = ROOT / "TuneLab_style_curves.tlpx"
REQUEST_DIR = ROOT / "live_projects"
EXPECTED_VOICE_ID = "BMLTD846MLYP2MEK"  # installed MIKU_V4_English bank
JAPANESE_VOICE_ID = "BEKDC85ZLWXHZECF"


class _CborReader:
    def __init__(self, data: bytes): self.data, self.pos = data, 0
    def _arg(self, ai):
        if ai < 24: return ai
        if ai == 31: return None
        n = {24: 1, 25: 2, 26: 4, 27: 8}.get(ai)
        if n is None: raise ValueError(f"Unsupported CBOR argument at byte {self.pos}")
        value = int.from_bytes(self.data[self.pos:self.pos+n], "big"); self.pos += n
        return value
    def item(self):
        head = self.data[self.pos]; self.pos += 1
        major, ai = head >> 5, head & 31
        if major == 0: return self._arg(ai)
        if major == 1: return -1 - self._arg(ai)
        if major in (2, 3):
            length = self._arg(ai)
            if length is None:
                parts = []
                while self.data[self.pos] != 255: parts.append(self.item())
                self.pos += 1
                return b"".join(parts) if major == 2 else "".join(parts)
            chunk = self.data[self.pos:self.pos+length]; self.pos += length
            return chunk if major == 2 else chunk.decode("utf-8")
        if major == 4:
            length = self._arg(ai); result = []
            if length is None:
                while self.data[self.pos] != 255: result.append(self.item())
                self.pos += 1; return result
            return [self.item() for _ in range(length)]
        if major == 5:
            length = self._arg(ai); result = {}
            count = 0
            while length is None and self.data[self.pos] != 255 or length is not None and count < length:
                key = self.item(); result[key] = self.item(); count += 1
            if length is None: self.pos += 1
            return result
        if major == 6:
            self._arg(ai); return self.item()
        if major == 7:
            if ai == 20: return False
            if ai == 21: return True
            if ai in (22, 23): return None
            if ai == 25:
                x = self.data[self.pos:self.pos+2]; self.pos += 2; return struct.unpack(">e", x)[0]
            if ai == 26:
                x = self.data[self.pos:self.pos+4]; self.pos += 4; return struct.unpack(">f", x)[0]
            if ai == 27:
                x = self.data[self.pos:self.pos+8]; self.pos += 8; return struct.unpack(">d", x)[0]
        raise ValueError(f"Unsupported CBOR item at byte {self.pos}")


def _head(major: int, value: int) -> bytes:
    if value < 24: return bytes([(major << 5) | value])
    if value <= 255: return bytes([(major << 5) | 24, value])
    if value <= 65535: return bytes([(major << 5) | 25]) + value.to_bytes(2, "big")
    if value <= 0xFFFFFFFF: return bytes([(major << 5) | 26]) + value.to_bytes(4, "big")
    return bytes([(major << 5) | 27]) + value.to_bytes(8, "big")


def _encode(value) -> bytes:
    if value is None: return b"\xf6"
    if value is False: return b"\xf4"
    if value is True: return b"\xf5"
    if isinstance(value, int): return _head(0, value) if value >= 0 else _head(1, -1-value)
    if isinstance(value, float): return b"\xfb" + struct.pack(">d", value)
    if isinstance(value, str):
        data = value.encode("utf-8"); return _head(3, len(data)) + data
    if isinstance(value, bytes): return _head(2, len(value)) + value
    if isinstance(value, list): return _head(4, len(value)) + b"".join(_encode(x) for x in value)
    if isinstance(value, dict):
        return _head(5, len(value)) + b"".join(_encode(k) + _encode(v) for k, v in value.items())
    raise TypeError(f"Cannot encode TuneLab value: {type(value).__name__}")


def _scaled_curve(values: list, target_duration: float, y_center: float | None = None,
                  y_target: float | None = None, y_scale: float = 1.0) -> list:
    """Transfer an example curve's shape to a new phrase duration."""
    if not isinstance(values, list) or len(values) < 4:
        return []
    pairs = [(float(values[i]), float(values[i + 1])) for i in range(0, len(values) - 1, 2)]
    xs = [pair[0] for pair in pairs]
    low, high = min(xs), max(xs)
    if high <= low:
        return []
    center = y_center if y_center is not None else statistics.median(y for _, y in pairs)
    target = y_target if y_target is not None else center
    result = []
    for x, y in pairs:
        result.extend((round((x - low) / (high - low) * target_duration, 3),
                       round(target + (y - center) * y_scale, 6)))
    return result


def create_project(rows: list[tuple[str, int, int, str]], shouting: bool = False,
                   scream_word_indexes: list[int] | None = None, language: str = "en") -> Path:
    japanese = language in {"es", "ro"}
    template = JAPANESE_TEMPLATE if japanese else TEMPLATE
    expected_voice = JAPANESE_VOICE_ID if japanese else EXPECTED_VOICE_ID
    if not template.is_file():
        raise FileNotFoundError(f"TuneLab voice template not found: {template}")
    project = _CborReader(template.read_bytes()).item()
    tracks = project.get("tracks", [])
    if not tracks or not tracks[0].get("parts"):
        raise ValueError("TuneLab template has no voice track/part")
    part = tracks[0]["parts"][0]
    if part.get("voice", {}).get("id") != expected_voice:
        raise ValueError(f"TuneLab template has the wrong singer for language mode {language!r}")
    notes, pos = [], 0
    scream_word_indexes = set(scream_word_indexes or [])
    growl_points = [(0.0, 0.0)]
    for index, (word, duration_ms, midi_note, phoneme_override) in enumerate(rows):
        ticks = max(1, round(duration_ms * 480 / 500))
        # V5Bridge4TuneLab consumes its note Phoneme property. The lyric remains
        # readable text while the space-separated X-SAMPA sequence bypasses its
        # unreliable lyric-to-phoneme conversion path.
        notes.append({
            "pos": float(pos), "dur": float(ticks), "pitch": int(midi_note),
            "lyric": word,
            "properties": {"Phoneme": phoneme_override},
        })
        if index in scream_word_indexes or shouting:
            # Short ramps keep Growl centered on the marked word rather than
            # making the entire sentence rough.
            attack_end = pos + max(1.0, ticks * 0.12)
            release_start = pos + ticks * 0.88
            growl_points.extend(((float(pos), 0.0), (float(attack_end), 0.62),
                                 (float(release_start), 0.62), (float(pos + ticks), 0.0)))
        pos += ticks
    part["name"] = "Live utterance"
    part["pos"] = 0.0
    part["dur"] = float(max(pos, 480))
    part["notes"] = notes
    part["pitch"] = []
    part["vibratos"] = []
    part["automations"] = {}
    if CURVE_TEMPLATE.is_file():
        try:
            example = _CborReader(CURVE_TEMPLATE.read_bytes()).item()
            source_part = example["tracks"][0]["parts"][0]
            target_center = sum(int(row[2]) for row in rows) / max(1, len(rows))
            source_pitch = source_part.get("pitch", [])
            if source_pitch and source_pitch[0]:
                flattened = source_pitch[0]
                source_y = [float(flattened[i + 1]) for i in range(0, len(flattened) - 1, 2)]
                center = statistics.median(source_y)
                part["pitch"] = [_scaled_curve(flattened, float(pos), center, target_center, 0.42)]
            gender = source_part.get("automations", {}).get("Gender")
            if isinstance(gender, dict):
                scaled = _scaled_curve(gender.get("values", []), float(pos))
                if scaled:
                    part["automations"]["Gender"] = {"default": gender.get("default", 0.0), "values": scaled}
        except Exception:
            # A damaged or incompatible reference project must not block speech.
            part["pitch"], part["automations"] = [], {}
    if scream_word_indexes or shouting:
        part.setdefault("automations", {})["Growl"] = {"default": 0.0, "values": [v for pair in growl_points for v in pair]}
    part["voice"] = {"type": "VOCALOID5", "id": expected_voice}
    tracks[0]["name"] = "MIKU_V3_Japanese" if japanese else "MIKU_V4_English"
    project["editorInfo"] = {"playheadPos": 0.0}
    path = REQUEST_DIR / f"live_{time.time_ns()}.tlpx"
    REQUEST_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_encode(project))
    return path
