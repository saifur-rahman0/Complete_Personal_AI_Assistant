---
name: fill_web_form
description: "Fill in a form, application or registration on a web page."
license: MIT
metadata:
  category: computer_use
---

1. Bring the page to the front, then `read_form`. It lists every field, also those out of sight.
2. Take values only from the user's words and `recall_memory`. Never invent a name, number, date or address.
3. Ask for all missing required values in one question.
4. `fill_form` once with everything. Passwords, codes, card, account, NID and passport numbers are typed by the user.
5. Read the result: say what is filled and what is not. Try a field that failed once more with the exact option text.
6. If the form has more pages, click "Next", `wait_for` the next heading and begin again at step 1.
7. Before submitting, read the main values back. Click the submit button only when the user asked for it; it asks for a yes.
