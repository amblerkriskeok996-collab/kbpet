# AI Companion Pet

A Windows desktop Kirby companion built with `tkinter`, a lightweight state machine, and an OpenAI-compatible chat backend.

## What It Does

- Transparent always-on-top desktop pet
- Kirby GIF animation states for idle, walk, fall, hold, eat, and sleep
- Random ambient chatter
- Chat interaction with short-term memory
- Drag, lift, and feed interactions
- Window-aware reactions based on your active app
- Hunger, intimacy, energy, and boredom state tracking

## Controls

- `Double left click`: open chat
- `Middle click`: feed
- `Drag`: pick up and throw Kirby
- `Right click`: open quick menu

## Project Structure

- `main.py`: application entry point
- `companion/config.py`: environment loading
- `companion/sensing.py`: active window, idle time, and system sensing
- `companion/state.py`: pet state model
- `companion/memory.py`: JSON memory persistence
- `companion/brain.py`: LLM orchestration, retries, and memory context
- `companion/ui.py`: tkinter UI, animation, bubble rendering, and interactions
- `assets/`: Kirby GIF assets
- `prompt_reference.txt`: Kirby persona and style reference

## Setup

1. Install dependencies:

```powershell
pip install -r requirements.txt
```

2. Copy `.env.example` to `.env.txt`.

3. Start the app:

```powershell
python main.py
```

## Environment Variables

The project supports these keys:

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`
- `MODEL_NAME`

Example values are in `.env.example`.

## Notes

- Runtime memory is stored in `pet_memory.json`.
- You can override the env file path with `AI_COMPANION_PET_ENV`.
- The app is optimized for Windows and uses Win32 APIs for sensing idle time and active window title.
