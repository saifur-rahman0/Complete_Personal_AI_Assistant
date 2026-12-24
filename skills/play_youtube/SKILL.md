---
name: play_youtube
description: "Play a song, video or channel on YouTube, or control what is playing."
license: MIT
metadata:
  category: computer_use
---

1. `desktop_action` `play_video` with `query`: the song, singer or mood. It finds the video, starts it and says whether it plays.
2. Only when it says "is playing" tell the user that it plays. Else `inspect_screen`, `click` "Play", then `wait_for` "Pause".
3. An advertisement may come first. If "Skip" appears, click it.
4. To choose from a list: `open_url` https://www.youtube.com/results?search_query= and the words joined with +, `inspect_screen`, `click` a title, `wait_for` "Pause".
5. Pause, next and volume: `desktop_action` `media_control`. Full screen: `press_keys` ["f"].
