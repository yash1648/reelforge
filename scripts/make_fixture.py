"""Original synthetic fixture; local Piper voice, no external source media."""

import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
out = root / "evidence"
out.mkdir(exist_ok=True)
text = (
    "Here is a simple way to make your videos easier to understand. "
    "Start with one clear idea, and explain why it matters to your audience. "
    "For example, a short tutorial should solve one problem from beginning to end. "
    "Keep the important details, remove distractions, and let every sentence support the main point. "
    "Why do captions help so much? People often watch without sound, so readable captions make the message accessible. "
    "Place the words away from the edges, and give viewers enough time to read them. "
    "Finally, check the whole clip before you publish it. A good edit preserves the meaning of the original speaker."
)
(out / "fixture.txt").write_text(text)
subprocess.run(
    [
        "piper",
        "--model",
        str(out / "models/piper/en/en_US/ljspeech/high/en_US-ljspeech-high.onnx"),
        "--output-file",
        str(out / "fixture.wav"),
    ],
    input=text,
    text=True,
    check=True,
)
subprocess.run(
    [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=1280x720:rate=30",
        "-i",
        str(out / "fixture.wav"),
        "-shortest",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
        "-threads",
        "4",
        "-c:a",
        "aac",
        str(out / "fixture.mp4"),
    ],
    check=True,
)
