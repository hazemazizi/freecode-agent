`node cart.js` crashes with `toFixed is not a function`: the prices come in as strings, so `total()` in
`cart.js` joins them instead of adding them. Fix `total()` so it adds them as numbers
(`node cart.js` should print `total: 15.05`).
