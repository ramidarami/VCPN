"""Booking interface used by the structural walkthrough."""
from pricing import invoice


class Reservation:
    def __init__(self, rate, nights):
        self.rate = rate
        self.nights = nights

    def total(self):
        return invoice(self.rate, self.nights)
