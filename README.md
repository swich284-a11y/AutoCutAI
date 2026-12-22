# AutoCut AI v0.6.0

Desktop video editor (Python + PySide6 + FFmpeg) with an AI director.

## What is new in 0.6.0

- Multi-video comedy reel: every file in the media library is analyzed,
  candidates are collected in chunks, then a second AI pass picks and
  orders the best moments into one video.
- Multi-source rendering: a single output MP4 can contain clips from many
  source files, each cut from its own file.
- Transcripts and event maps are cached per source and reused across runs.
- Whisper model is no longer reloaded for every file.
- Anti-loop overlap checks are now per source, so identical timestamps in
  different files no longer cancel each other.
- New prompt `prompts/multireel.txt` focused on honest comedy selection,
  callback ideas, short scenes and strict duration limits.

## How to update on Windows

1. Put `update_v060.py` into `C:\AutoCutAI` (next to `start.bat`).
2. Open CMD and run:

   ```cmd
   cd /d C:\AutoCutAI
   .venv\Scripts\python.exe update_v060.py
   ```

3. Start the app with `start.bat`.

The updater downloads the current source from GitHub, checks Python syntax,
backs up `app` and `prompts` into `backups\before_v060_<date>_<time>`, and
rolls back automatically if writing fails.

## Multi-reel mode

1. Add all videos to the media library (Вкладка «Медиатека»).
2. Open «Режиссёр» and keep «Мульти-ролик: все видео медиатеки» checked.
3. Choose the style, duration and write what you want in your own words.
4. Press «Создать план монтажа». The app will transcribe and scan events
   for every file, then make two API passes.
5. Press «Монтаж» -> «От режиссёра» and start rendering.

## Honest limitations

- The AI works with transcripts and numeric event maps, not actual
  video frames in multi-reel mode. It cannot verify visual gags or
  laughter by sound alone.
- Humor quality depends on the source material, the model, and the
  prompt. The app removes obvious weak candidates and avoids invented
  jokes, but it cannot guarantee that every moment is funny to every
  viewer.
- Everything is saved only after the plan is approved; originals are
  never modified.
- The full workflow was tested locally with unit checks, a mocked API
  run, and a real multi-source FFmpeg render. A Windows run with the
  user's real footage is still required.
