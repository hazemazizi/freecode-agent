import hashlib

seed = "freecode-eval"
for i in range(5):
    seed = hashlib.sha256(seed.encode()).hexdigest()
    print(i, seed[:16])
