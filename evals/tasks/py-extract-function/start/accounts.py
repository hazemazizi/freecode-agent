USERS = {}


def register(email, password):
    email = email.strip().lower()
    if email.endswith("@googlemail.com"):
        email = email[: -len("@googlemail.com")] + "@gmail.com"
    if email in USERS:
        raise ValueError("already registered")
    USERS[email] = password
    return email


def login(email, password):
    email = email.strip().lower()
    if email.endswith("@googlemail.com"):
        email = email[: -len("@googlemail.com")] + "@gmail.com"
    return USERS.get(email) == password
