from dataclasses import dataclass


@dataclass
class User:
    name: str
    age: int

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must not be empty")
        if isinstance(self.age, bool) or not isinstance(self.age, int) or not 0 <= self.age <= 150:
            raise ValueError("age must be an integer from 0 to 150")

    def greeting(self):
        return f"Hi {self.name}!"
