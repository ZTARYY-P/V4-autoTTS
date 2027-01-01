# V4-autoTTS

A small Windows desktop bridge that turns typed text into phoneme-based TuneLab Q projects.

## Included

- `v4_autotts.py` — desktop input, phoneme conversion, and playback automation.
- `tunelab_bridge.py` — creates temporary TuneLab Q utterance projects from local templates.
- `VSQX_tuning_profile_colab.ipynb` — notebook for exploring pitch contours from a user-provided VSQX.
- `Run_V4_autoTTS.bat` — launcher; edit the TuneLab path before use.

## Setup

1. Install Python 3.10+ and the packages in `requirements.txt`.
2. Install TuneLab Q, the required voicebanks, and the V5Bridge plugin separately. This package is for TuneLab Q; it does not use VOCALOID4 Editor plugins.
3. Edit `TUNELAB_EXE` in `Run_V4_autoTTS.bat` to your `TuneLab Q.exe` location.
4. Put your own local TuneLab template files in `C:\V4_autoTTS`:
   - `TuneLab_template.tlpx` (English voice)
   - `TuneLab_template_jp.tlpx` (Japanese voice, optional unless using `/es` or `/ro`)
   - `TuneLab_style_curves.tlpx` (optional example curves)
5. Run the BAT file. The app creates its runtime folder and buffer automatically.

The template projects and voicebanks are not included. They may contain copyrighted voicebank/project data; provide your own locally. The app uses `C:\V4_autoTTS` by default. To use another data folder, set `V4_AUTOTTS_HOME` before launch.

## Local cache and private files

- Cloud phoneme and emotion results are cached **in memory only** (up to 512 phoneme words / 256 emotion entries) and disappear when the app exits. There is no on-disk AI cache.
- The phoneme buffer and app log are `C:\V4_autoTTS\v4_live_buffer.txt` and `C:\V4_autoTTS\v4_autotts.log`.
- Generated TuneLab utterance projects go in `C:\V4_autoTTS\live_projects`.
- `g2p-en` may use NLTK's local CMU dictionary data, commonly under `%APPDATA%\nltk_data` on Windows. This is a dependency-managed download cache, not project data.
- Hugging Face emotion classification uses the `HF_TOKEN` environment variable; do not put tokens in source files or commit them.

Keep local tokens, generated `.tlpx` projects, logs and buffers out of GitHub. The provided `.gitignore` excludes them.

## Caveats

This code automates third-party desktop applications by window focus and keyboard shortcuts, so timing and behavior depend on your installed TuneLab Q, voicebanks, audio device, configuration. It is not a sub-300 ms end-to-end speech synthesis guarantee. The free cloud phoneme endpoint may be unavailable; the app falls back to local phonemes.


