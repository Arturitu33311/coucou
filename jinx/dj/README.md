# Jinx DJ

`server.py` picks the next block of songs (Gemini, with Groq behind it; `DJ_CHAIN` changes it) and voices its intro (ElevenLabs, Jinx's voice, at most
6,000 characters a day). Contract and limits: `docs/superpowers/plans/2026-12-05-jinx-dj.md`.

- Tests: `cd jinx/dj && python3 -m unittest test_server`
- Deploy: `bash jinx/dj/deploy.sh` (user unit `jinx-dj`, 127.0.0.1:8940, keys from VaultKnox)
- Publish on the tailnet (the owner's call): `tailscale serve --bg --https=8940 http://127.0.0.1:8940`
- Logs: `journalctl --user -u jinx-dj`
