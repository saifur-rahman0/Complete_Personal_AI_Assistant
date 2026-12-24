---
name: browse_social_feed
description: "Go through Facebook, Instagram, LinkedIn or X and tell the user what is new."
license: MIT
metadata:
  category: computer_use
---

1. `desktop_action` `open_url` with the site, then `wait_for` a word such as "Home". If a login page appears, tell the user and stop.
2. `inspect_screen`, then `computer_use_action` `scroll` with dy -8, and look again. At most five times.
3. Remember for each post: who, about what, and whether it asks something of the user.
4. Tell the three to five most relevant ones in short sentences. Leave out advertisements.
5. Never like, comment, share, follow or post unless the user asks for exactly that. Posting needs their yes.
