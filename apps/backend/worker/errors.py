class StageError(Exception):
    """A problem with a clear name. Only temporary ones are tried again."""

    def __init__(self, code: str, detail: str, *, temporary: bool = False):
        super().__init__(detail)
        self.code, self.detail, self.temporary = code, detail, temporary
