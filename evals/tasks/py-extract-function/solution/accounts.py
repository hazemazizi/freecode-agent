USERS = {}


def normalize_email(email):
    email = email.strip().lower()
    if email.endswith("@googlemail.com"):
        email = email[: -len("@googlemail.com")] + "@gmail.com"
    return email


def register(email, password):
    email = normalize_email(email)
    if email in USERS:
        raise ValueError("already registered")
    USERS[email] = password
    return email


def login(email, password):
    return USERS.get(normalize_email(email)) == password
