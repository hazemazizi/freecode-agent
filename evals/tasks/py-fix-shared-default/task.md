In `tags.py`, calling `add_tag("a")` and then `add_tag("b")` returns `["a", "b"]` the second time, but it should
return `["b"]`: each call without a list should start from an empty list. Fix it.
