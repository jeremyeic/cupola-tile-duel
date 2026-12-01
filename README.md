# Cupola Tile Duel

A two-player tile-drafting duel inspired by dome-tiling board games. Draft tiles from sun and moon factories, collect dome plates, and fill your 6×6 ceiling over five rounds.

**Play:** https://jeremyeic.github.io/cupola-tile-duel/

## Ways to play
- **Against the computer** or **pass and play** on one phone.
- **Two phones online:** one phone taps *Host online* and gets a 5-character game code; the other taps *Join online* and enters it. Moves pass through [ntfy.sh](https://ntfy.sh), a free public relay (no accounts; only the moves are sent).
- **Two phones by sound:** no internet, Wi-Fi or Bluetooth. One phone taps *Host by sound*, the other *Join by sound*. Each move travels as a short chirp from one phone's speaker to the other's microphone.

During a game, the menu lets you switch between internet and sound (or use both), play both sides on one phone (the other phone watches live over the internet and catches up when you switch back), or move a computer or pass-and-play game onto two phones.

Chirps can be **Audible** or **Ultrasonic** (nearly silent, about 15–20 kHz). Pick on the home screen, in the game bar or from the menu, and switch any time. Each phone hears both kinds, so the two phones don't have to match.

Tips for sound play: turn off Silent mode and turn the volume up. Audible chirps work with the phones 30–100 cm apart; ultrasonic needs 10–30 cm, speaker pointed at the other phone's bottom edge, and won't pass through Bluetooth speakers or headphones. If a move isn't heard, tap **Resend my moves**, or switch to Audible.

For offline play, open the link once with internet, then on iPhone use Share → Add to Home Screen.

## How the two-phone link works
Both phones build the same shuffled game from a 5-character game code, then replay the same moves. Each move is one message of at most 16 characters: `M` + game code + move number + the move + a checksum of the resulting game state. The same messages travel over the internet relay, as sound, or both. A missed or garbled chirp is never applied; the waiting phone says which move it missed and the other phone resends.

Sound uses [ggwave](https://github.com/ggerganov/ggwave) data-over-sound (MIT licence, by Georgi Gerganov), loaded from jsDelivr with an integrity hash and cached by the service worker. Games are saved on the phone after every move.
