from dataclasses import dataclass


@dataclass
class User:
    name: str
    age: int

    def greeting(self):
        return f"Hi {self.name}!"
