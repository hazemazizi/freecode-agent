const { findUser } = require("./users");

function greet(id) {
  const name = findUser(id);
  return name ? `Hello, ${name}!` : "Hello, stranger!";
}

module.exports = { greet };
