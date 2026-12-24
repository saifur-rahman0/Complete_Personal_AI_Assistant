---
name: whatsapp_message
description: "Send or read a WhatsApp, Messenger or Telegram message in the browser or app."
license: MIT
metadata:
  category: computer_use
---

1. `desktop_action` `open_url` with the site (WhatsApp: https://web.whatsapp.com). It switches to the tab when one is open already.
2. `computer_use_action` `wait_for` "Chats" (up to 20 seconds). If a login or QR page appears, tell the user and stop.
3. Look with `inspect_screen`. If the right chat is not open, `click` the person's name in the list. If it is not there, `type_text` the name into "Search" and click the result.
4. Check that the name at the top of the chat is the person the user means. If two people have this name, ask.
5. To read: `read_page`. For older messages use `scroll_to` with dy 5 (up) and a word you look for, then read again.
6. To send: one `type_text` with `target_query` "Type a message", the text and `submit: true`. Do not also click Send.
7. When it asks for a yes, ask the user once and wait. The message is sent only when a tool says so.
