# Generated test audio

These tiny 440 Hz tones are synthetic (no third-party audio or licenses).
Generated with FFmpeg 8, one file per supported compressed container:

```sh
for ext in mp3 ogg flac m4a; do
  ffmpeg -y -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=0.05' \
    -metadata_header_padding 0 "tone.$ext"
done
```

WAV test bytes are generated with Python's `wave` module in `test_audio.py`.
Tests use these static files; FFmpeg is **not** a test dependency.
