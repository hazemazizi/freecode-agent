const { getUser } = require("./users");

function greet(id) {
  const name = getUser(id);
  return name ? `Hello, ${name}!` : "Hello, stranger!";
}

module.exports = { greet };
