const items = [
  { name: "bolt", qty: 120, price: 0.1 },
  { name: "nut", qty: 80, price: 0.05 },
  { name: "gear", qty: 3, price: 12.5 },
];

function lowStock(list, limit) {
  const result = [];
  for (let i = 0; i < list.length; i++) {
    if (list[i].qty < limit) {
      result.push(list[i].name);
    }
  }
  return result;
}

function value(list) {
  let total = 0;
  for (let i = 0; i < list.length; i++) {
    total += list[i].qty * list[i].price;
  }
  return total;
}

const limit = 10;
console.log("low:", lowStock(items, limit).join(","));
console.log("value:", value(items).toFixed(2));
