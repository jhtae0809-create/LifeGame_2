"""Text -> English speech file with macOS `say` (free, offline, nothing to install).

shortcut: built-in macOS voice, sounds robotic next to paid TTS; swap speak() for a TTS API if that matters.
"""
import subprocess
import tempfile
from pathlib import Path

MAX_CHARS = 4000   # about 4-5 minutes of speech


def speak(text: str, out: Path, voice: str = "Samantha", rate: int = 160) -> Path:
    """Write `text` as an AAC .m4a to `out`. Raises if `say` or `afconvert` fails."""
    text = " ".join(text.split())[:MAX_CHARS]
    with tempfile.TemporaryDirectory() as tmp:
        src, aiff = Path(tmp) / "in.txt", Path(tmp) / "out.aiff"
        src.write_text(text, encoding="utf-8")   # -f file: the text never touches the command line
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-f", str(src), "-o", str(aiff)],
                       check=True, timeout=120)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(aiff), str(out)], check=True, timeout=120)
    return out


if __name__ == "__main__":  # self-test: python -m processor.voice
    p = speak("LifeGame voice check.", Path(tempfile.gettempdir()) / "lg_voice_test.m4a")
    assert p.stat().st_size > 1000, p.stat().st_size
    print("voice self-test OK", p.stat().st_size, "bytes")
