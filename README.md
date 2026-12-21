# Cupola Tile Duel

A two-player tile-drafting duel inspired by dome-tiling board games. Draft tiles from sun and moon factories, collect dome plates, and fill your 6×6 ceiling over five rounds. At the end of each round you place your own tiles on the dome and decide whether to spend bonus chips, as in the board game.

**Play:** https://jeremyeic.github.io/cupola-tile-duel/

## Ways to play
- **Against the computer** or **pass and play** on one phone.
- **Two phones online:** one phone taps *Host online* and gets a 5-character game code; the other taps *Join online* and enters it. Moves travel through the game relay, a small Cloudflare Worker (`relay/` in the Games folder). No accounts; only the moves are sent.
- **Two phones by sound:** no internet, Wi-Fi or Bluetooth. One phone taps *Host by sound*, the other *Join by sound*. Each move travels as a short chirp from one phone's speaker to the other's microphone.

During a game, the menu lets you switch between internet and sound (or use both), play both sides on one phone (the other phone watches live over the internet and catches up when you switch back), move a computer or pass-and-play game onto two phones, or take back your last move. Entering the code of a game under way on another device asks which player it is for, so a game can move to a new phone.

Every game is kept under **Your games** on the home screen; games from the old version of Cupola show up there too.

**Learning the game:** a coach under your board says what each step needs and can suggest a move, the board glows where a tap will do something, and at the end of each round a walkthrough shows each tile going up to the dome and what it scored. *How to play* has the full rules.

Chirps are ultrasonic (nearly silent) by default; the sound settings in the menu have audible ones for noisy rooms. Each phone hears both kinds.

**Turn alerts:** under *Options* turn on *Turn alerts* and subscribe in the free [ntfy](https://ntfy.sh) app. In internet games, the other phone then sends you a notification (through the game relay) whenever it's your turn, even with Cupola closed.

Tips for sound play: turn off Silent mode and turn the volume up. If a move isn't heard, tap **Resend**.

For offline play, open the link once with internet, then on iPhone use Share → Add to Home Screen.

## How the two-phone link works
Both phones build the same shuffled game from a 5-character game code, then replay the same moves. Each move is one message of at most 16 characters: `M` + game code + move number + the move + a checksum of the resulting game state. The same messages travel over the internet relay, as sound, or both. A missed or garbled chirp is never applied; the waiting phone says which move it missed and the other phone resends.

Sound uses [ggwave](https://github.com/ggerganov/ggwave) data-over-sound (MIT licence, by Georgi Gerganov), loaded from jsDelivr with an integrity hash and cached by the service worker. Games are saved on the phone after every move.

## Development
The page is built from `src/cupola.src.html` by `python3 build.py` (writes index.html, sw.js and the manifest). The source has the same layout as the other games (Saltmarket, Facet Duel…): ENGINE (rules, no screen code), PROTO (move codes and messages), NET (relay, turn alerts, the shared sound block SND), ART (the home picture) and UI.
`src/icon_art.py` draws the home-screen icons (`python3 src/icon_art.py`, needs Pillow).

Tests (Playwright with Chrome for the browser ones):
- `python3 tests/run_engine.py`: the rules engine, headless in macOS `jsc` (no Node). Bot games, random play, illegal moves, old saves.
- `tests/e2e.py`: two or three simulated phones against `tests/mock_relay.py` (a local stand-in for the relay): online play, take-backs, reloads, alert links, turn alerts, rematch, taking over a seat, one-phone mode, moving a game to two phones, a whole game against the computer, importing old saves, and sound play with real chirps fed to a fake microphone. `tests/e2e.py online seat` runs some.
- `tests/taps.py`: whole games played only by tapping random controls on screen, in Chrome and WebKit (Safari's engine), against the computer and pass and play. Catches dead ends. Slow (several minutes a game).
- `tests/upgrade.py`: a phone with the old version installed (its offline cache and saves) gets this build: new page on the first reload, offline files cached, opens offline, old games open.
- `tests/live_net.py`: two simulated phones through the real relay.
