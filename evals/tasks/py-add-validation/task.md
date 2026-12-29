`User` in `models.py` accepts any values. Make it raise `ValueError` when `name` is empty or only spaces,
or when `age` is not an integer from 0 to 150. Valid users must keep working as before.
