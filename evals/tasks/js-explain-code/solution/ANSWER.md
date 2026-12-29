`wrap(fn, ms)` debounces `fn`: every call restarts a timer, so `fn` only runs once the calls stop for `ms`
milliseconds, with the last arguments. Use it for search-as-you-type or window resize handlers.
