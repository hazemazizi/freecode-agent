`f(n)` returns all prime numbers up to n. It is the Sieve of Eratosthenes: it starts with every number marked,
then for each i with i*i <= n that is still marked it crosses out the multiples of i from i*i on.
