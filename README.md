# ERD TV playout

Software playout for a local TV channel: it plays videos according to a weekly calendar and sends them as a constant-bitrate MPEG-2 transport stream over UDP multicast. It replaces a hardware encoder.

- Drag-and-drop web scheduler with automatic gap filling
- Frame-accurate switching into one permanent encoder, so the stream never breaks
- Standby picture, countdown screens and an as-run log

## Requirements

Linux (tested on Mint 22.3), Python 3.11+, FFmpeg, [TSDuck](https://tsduck.io/) and the DejaVu fonts.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
cp config.local.example.toml config.local.toml
```

Set a username, password and output address in `config.local.toml`.

## Run

Each command in its own terminal:

```bash
.venv/bin/python -m erdtv.playout.engine
```

```bash
.venv/bin/python -m erdtv.web
```

```bash
.venv/bin/python -m erdtv.library --watch
```

Put videos into `media/` and open `http://<host>:8080`.

## Layout

| Path | Content |
| :--- | :--- |
| `erdtv/` | playout engine, web UI, library scanner, CLI |
| `stream/` | standalone streaming and packet analysis tools |
| `tests/` | run with `.venv/bin/python -m unittest` |
| `config.toml` | settings, overridden by `config.local.toml` |
| `docs/` | [detailed documentation](docs/DOKUMENTACIO.md) (Hungarian) |
