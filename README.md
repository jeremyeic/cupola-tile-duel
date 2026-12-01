# Cupola Tile Duel

A two-player tile-drafting duel inspired by dome-tiling board games. Draft tiles from sun and moon factories, collect dome plates, and fill your 6×6 ceiling over five rounds.

**Play:** https://jeremyeic.github.io/cupola-tile-duel/

## Ways to play
- **Against the computer** or **pass and play** on one phone.
- **Two phones by sound:** no internet, Wi-Fi or Bluetooth. One phone taps *Host a game*, the other *Join a game*. Each move travels as a short chirp from one phone's speaker to the other's microphone.

Tips for sound play: turn off Silent mode, turn the volume up and keep the phones 30–100 cm apart. If a move isn't heard, tap **Resend my move**. Both phones must use the same chirp type (Sound settings).

For offline play, open the link once with internet, then on iPhone use Share → Add to Home Screen.

## How the sound link works
Both phones build the same shuffled game from a 3-character game id, then replay the same moves. Each move is one message of at most 14 characters: `M` + game id + move number + the move + a checksum of the resulting game state. A missed or garbled chirp is never applied; the waiting phone says which move it missed and the other phone resends.

Sound uses [ggwave](https://github.com/ggerganov/ggwave) data-over-sound (MIT licence, by Georgi Gerganov), loaded from jsDelivr with an integrity hash and cached by the service worker. Games are saved on the phone after every move.
