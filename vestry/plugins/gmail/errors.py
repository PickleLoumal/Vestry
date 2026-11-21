"""Stable Gmail domain failures safe to expose at API and tool boundaries."""


class GmailError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)
