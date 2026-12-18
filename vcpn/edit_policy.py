"""Local repair search space. Extra verifier checks never debit model calls."""

POLICY = {
  "version": 1,
  "operations": {
    "<": [
      "<=",
      ">"
    ],
    "<=": [
      "<",
      ">="
    ],
    ">": [
      ">=",
      "<"
    ],
    ">=": [
      ">",
      "<="
    ],
    "==": [
      "!="
    ],
    "!=": [
      "=="
    ],
    "+": [
      "-"
    ],
    "-": [
      "+"
    ],
    "*": [
      "//"
    ],
    "//": [
      "*",
      "%"
    ],
    "%": [
      "//"
    ],
    "and": [
      "or"
    ],
    "or": [
      "and"
    ],
    "min": [
      "max"
    ],
    "max": [
      "min"
    ]
  },
  "max_trials": 8
}
