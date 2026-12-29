`register()` and `login()` in `accounts.py` both clean up the email address with the same code. Move that
code into one new function `normalize_email(email)` and use it in both places. Behaviour must not change.
