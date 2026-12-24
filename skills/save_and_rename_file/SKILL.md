---
name: save_and_rename_file
description: "Save the open document or download, or deal with a Save As or Open window."
license: MIT
metadata:
  category: computer_use
---

1. Ask where to save unless the user said it. The usual place is the Downloads or Documents folder.
2. `press_keys` ["ctrl", "s"], or ["ctrl", "shift", "s"] for Save As. In a browser, ["ctrl", "s"] saves the page.
3. When `screen_after` shows a dialog, `type_text` the FULL path with the file ending into "File name" with `submit: true`.
4. If it asks whether to replace a file, ask the user; do not replace by yourself.
5. It is saved only when the dialog is gone. Tell the user the full path.
