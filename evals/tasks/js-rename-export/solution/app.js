const { greet } = require("./lib/greet");
const users = require("./lib/users");

console.log(greet(1));
console.log(greet(3));
console.log(users.findUser(2));
