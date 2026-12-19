"""A small project without test files. Edit this as data in the console walkthrough."""


def nightly_rate(rate, nights):
    return rate * nights


def invoice(rate, nights, discount=0):
    return max(0, nightly_rate(rate, nights) - discount)
