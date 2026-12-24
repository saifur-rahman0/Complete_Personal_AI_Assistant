---
name: work_in_unknown_app
description: "Do something in a program or on a page that no other skill describes."
license: MIT
metadata:
  category: computer_use
---

1. Open it with `desktop_action` or bring it to the front with `focus_window`, then `wait_for` a word that belongs to it.
2. `inspect_screen` and read the names of buttons, menus and fields. Decide the next single step.
3. Prefer names (`target_query`) to x/y. Use a menu or a keyboard shortcut when a button has no name.
4. After every step read `screen_after`. If a dialog is open, deal with it first. If nothing changed, look again and try another way, never the same click three times.
5. Several files or rows are picked with `click` and `keys` ["ctrl"], a range with ["shift"].
6. To move something, use `drag` from its place to the target, then check that it arrived.
7. When it worked and will be needed again, save the steps with `manage_skill` `add`.
8. If you cannot get further after a few tries, say what you see and ask.
