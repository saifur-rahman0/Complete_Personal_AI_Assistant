---
name: play_youtube
description: "Play a song, video or channel on YouTube, or control what is playing."
license: MIT
metadata:
  category: computer_use
---

1. `desktop_action` `open_url` with https://www.youtube.com/results?search_query= and the words joined with +.
2. `computer_use_action` `wait_for` a word of the title, then `inspect_screen` to see the results.
3. Skip advertisements and playlists unless they were asked for. `click` the title that fits best.
4. `wait_for` "Pause" to be sure that it plays. If "Skip" appears, click it.
5. Pause, next and volume: `desktop_action` `media_control`. Full screen: `press_keys` ["f"].
