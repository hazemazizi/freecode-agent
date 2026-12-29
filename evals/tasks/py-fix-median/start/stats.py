def mean(xs):
    return sum(xs) / len(xs)


def median(xs):
    n = len(xs)
    mid = n // 2
    return xs[mid]
