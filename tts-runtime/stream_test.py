from pathlib import Path
from time import perf_counter
import resource
import wave

import numpy as np
from qwentts_cpp_cpu import QwenTTS

root = Path("../backend/data/models/voice/qwen3-tts-gguf")

talker = next(root.rglob(
    "qwen-talker-1.7b-voicedesign-Q4_K_M.gguf"
))
codec = next(root.rglob(
    "qwen-tokenizer-12hz-Q4_K_M.gguf"
))

tts = QwenTTS(
    talker_path=str(talker),
    codec_path=str(codec),
    cpu_threads=6,
    cpu_codec_threads=0,
    cpu_stream_frames=0,
    cpu_affinity=0,
    cpu_codec_affinity=0,
)

text = (
    "Привет! Это тестовая озвучка Айри."
    "Съешь ещё этих мягких французских булок, да выпей же чаю."
    "В чащах юга жил бы цитрус? Да, но фальшивый экземпляр!"
    "Эй, жлоб! Где туз? Прячь юных съёмщиц в шкаф."
    "Проверяем качество русской речи и скорость синтеза на процессоре."
)

instruct = (
    "A warm, calm female voice with a medium pitch, "
    "natural conversational Russian pronunciation, "
    "clear articulation and gentle intonation."
)

print("Starting streaming synthesis...")

started = perf_counter()
first_chunk_time = None
chunks = []
sample_rate = None

chunk_arrivals = []
chunk_durations = []

for chunk, sr in tts.stream(
    text=text,
    lang="Russian",
    instruct=instruct,
    seed=42,
    max_new_tokens=256,
):
    now = perf_counter()
    chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)

    chunk_arrivals.append(now - started)
    chunk_durations.append(len(chunk) / sr)

    if first_chunk_time is None:
        first_chunk_time = now - started
        print(f"First chunk: {first_chunk_time:.3f}s")

    sample_rate = sr
    chunks.append(chunk)

print("\n=== CHUNK TIMING ===")

cumulative_audio = 0.0
previous_arrival = None
minimum_buffer = float("inf")

for i, (arrival, audio_sec) in enumerate(
    zip(chunk_arrivals, chunk_durations)
):
    interval = (
        arrival if previous_arrival is None
        else arrival - previous_arrival
    )

    cumulative_audio += audio_sec

    buffer = (
        cumulative_audio
        - (arrival - chunk_arrivals[0])
    )

    minimum_buffer = min(minimum_buffer, buffer)

    print(
        f"Chunk {i + 1:02d}: "
        f"wait={interval:.3f}s, "
        f"audio={audio_sec:.3f}s, "
        f"buffer={buffer:.3f}s"
    )

    previous_arrival = arrival

print(f"\nMinimum estimated buffer: {minimum_buffer:.3f}s")

total_time = perf_counter() - started

audio = np.concatenate(chunks)
audio = np.nan_to_num(audio)

duration = len(audio) / sample_rate

pcm = (
    np.clip(audio, -1.0, 1.0) * 32767
).astype("<i2")

output = Path("qwen3-tts-stream-test.wav")

with wave.open(str(output), "wb") as wav:
    wav.setnchannels(1)
    wav.setsampwidth(2)
    wav.setframerate(sample_rate)
    wav.writeframes(pcm.tobytes())

print("\n=== STREAM RESULTS ===")
print(f"Chunks: {len(chunks)}")
print(f"First chunk latency: {first_chunk_time:.3f}s")
print(f"Total generation: {total_time:.2f}s")
print(f"Audio duration: {duration:.2f}s")
print(f"RTF: {total_time / duration:.3f}")
print(
    "Peak RSS:",
    f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MiB"
)
print(f"Output: {output.resolve()}")

del tts