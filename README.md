# Lumas Mark

**Lumas Mark** (`Lumas Mark2`, released **22 December 2026**) is a local-first Windows AI voice assistant with a glowing floating orb bubble, plain solid-black scrollable caption box, Shazam music recognition, silent backend data APIs, multi-provider AI setup UI, and full PC control — built by **Furqaan**.

## Download Installer (Built via GitHub Actions)

Go to **[Releases](https://github.com/d0x-dev/Lumas-Mark/releases)** or the **Actions** tab to download:
- `LumasMark-Setup-2.7.1.exe` — Windows x64 Setup Wizard (Start Menu + Desktop shortcut + optional silent Windows startup via Registry & Startup folder)
- `LumasMark-Portable-2.7.1-win64.zip` — Portable build

## Features

- **Apple-Styled Monochrome UI** (White, Black & Silver only — animated pill toggle switches, escaped labels, scrollable sidebar rail):
  - Asks your name on first run (developer/creator stays **Furqaan**)
  - Open **Lumas Mark** anytime to manage every setting from the grouped dark sidebar
- **Multi-Provider AI & Click-to-Select Model Lists**:
  - Presets for NVIDIA Integrate, OpenAI, OpenRouter, Groq, Google Gemini, DeepSeek, Together AI, Mistral AI, Ollama (local), LM Studio (local), plus **Custom OpenAI-compatible Base URL & Headers**
  - Auto-loading **inline searchable model lists** across Onboarding, Provider Editor & Models page — click any model without typing
- **Custom Voice Models (6 Methods) + 20 Built-In Neural Voices**:
  - Built-in 20 Edge Neural female voices including native Pakistani Urdu (**`Uzma` — `ur-PK-UzmaNeural`**) & Indian Urdu (**`Gul`**) — Urdu text/language lock never uses an Egyptian Arabic voice
  - Add, preview, switch, edit, or remove **Custom Voice Models** directly inside **Settings → Voice & Preview** using 6 methods:
    1. **Edge Neural Voice ID** — live searchable catalog of 300+ Microsoft Edge voices
    2. **OpenAI-Compatible TTS API** — OpenAI (`/v1/audio/speech`), Kokoro Local (`localhost:8880/v1`), Groq PlayAI, AllTalk/XTTS, or any compatible endpoint
    3. **ElevenLabs Voice / Clone** — live `/v1/voices` account fetcher, model selector, stability & similarity sliders
    4. **Google Gemini TTS** — `gemini-2.5-flash-preview-tts` / `pro` (`Kore`, `Aoede`, `Puck`, `Zephyr`, etc.) with custom style prompt & native 24kHz PCM decoding
    5. **Custom HTTP / REST Webhook** — GET/POST/PUT with safe `{{text}}` / `{{voice}}` JSON templates & custom headers
    6. **Local CLI / ONNX Model File** — Piper (`.onnx`), Kokoro CLI, or PowerShell SAPI via safe `shell=False` execution
  - Single warm background asyncio loop + sequence cancellation + `allow_fallback=False` exact previews + skips paid API prewarming on startup
- **Visible Run on Windows Startup**:
  - One-click **Run on Windows Startup** toggle right on **Overview**, **General & Bubble**, and **Permissions** (with **Open Startup Apps** shortcut)
  - Writes both `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\LumasMark` (appears in **Task Manager → Startup apps**) and the Windows Startup folder shortcut
- **Hands-Free Listening, Live Transcription & Barge-In**:
  - 85+ built-in activation phrases (`"Hi Lumas"`, `"Lumas"`, `"Anyone here"`, `"Are you listening"`, `"What up Lumas"`, `"How are you doing Lumas"`, `"Wake up"`, time greetings) + custom wake words
  - Saying a wake phrase while already active sends it as a prompt instead of hiding/re-activating
  - Real-time partial transcription (`en-IN` + `en-US` fallback, 90 Hz noise filter, 2.2s pause tolerance)
  - Sensitive English/Hindi barge-in (`"stop"`, `"listen"`, `"ruko"`, `"suno"`)
  - `Alt+L` global show/hide toggle + **`Alt+C` instant kill/exit** + configurable inactivity auto-close (default 30s)
- **Shazam Song Recognition**:
  - Stereo Mix + microphone dual capture (`shazamio`) with device picker and adjustable capture window
- **Pre-Added Silent Backend Data Sources & APIs** (no browser popups unless requested):
  - Wikipedia MediaWiki API, GitHub REST API (+ optional PAT & README reader), Bing RSS Search, DuckDuckGo Instant Answer, Open-Meteo Weather, IP Geolocation, plus **Custom API Endpoints**
- **Permissions Center & Memory Controls**:
  - Live microphone level meter, Windows Mic/Sound privacy deep-links, per-tool permission toggles (PC control, OCR, PowerShell, File Tools, Power Control, Web Tools), conversation memory toggle, and custom system instructions
- **Saved Voice Chats & Stronger Control**:
  - Every fresh wake starts a new chat; old chats are saved in `chats.json` and survive restarts, with a `chat_history` search tool and recent-chat summary
  - Per-chat action log (`ACTIONS ALREADY DONE IN THIS CHAT`) keeps the assistant aware of verified actions, and `click_text` uses Windows UI Automation control names before OCR fallback
  - Multi-tab browser planner builds real search URLs (e.g. Amazon search for sunglasses) and verifies the requested site appears in the browser title; click_text never clicks browser toolbar controls

## Model History

- **Lumas Mark2** *(Current — 22 December 2026)*: Multi-provider setup UI, Salma/Noor voice module, 16 voices with live preview, English lock, Shazam music recognition, GitHub REST API & README tool, filtered web lookup, live transcription, sensitive barge-in, 85+ wake phrases, plain solid-black auto-fit bubble card.
- **Lumas Mark1** *(Previous — 21 December 2026)*: Animated floating bubble, `Hi Lumas` wake word, neural female voice, initial chat, Win32 app control, and basic live tools.

## Run From Source (Dev)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python main.py
```

Pass `--background` to start silently in standby without opening the settings dashboard.

## Security

Your API keys and user settings are stored locally (`%APPDATA%\LumasMark\settings.json` for installed builds, or local `.env` / `settings.json` in dev mode) and are gitignored. Never commit `.env` or API keys.
