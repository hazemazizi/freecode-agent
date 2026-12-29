def f(n):
    marks = [True] * (n + 1)
    marks[0:2] = [False, False]
    i = 2
    while i * i <= n:
        if marks[i]:
            for j in range(i * i, n + 1, i):
                marks[j] = False
        i += 1
    return [k for k, m in enumerate(marks) if m]
