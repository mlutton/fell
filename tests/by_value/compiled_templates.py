"""Compiled page templates shared by the apps the tests build. Not a test file: the tests import it."""

from jinja2 import BytecodeCache


class CompiledTemplates(BytecodeCache):
    """Compiled templates kept in memory, so each new app need not compile them again."""

    def __init__(self):
        self.code = {}

    def load_bytecode(self, bucket):
        if bucket.key in self.code:
            bucket.bytecode_from_string(self.code[bucket.key])

    def dump_bytecode(self, bucket):
        self.code[bucket.key] = bucket.bytecode_to_string()


COMPILED = CompiledTemplates()


def sharing(flask_app):
    """`flask_app`, using the shared compiled templates; call it before the app's first request."""
    flask_app.jinja_env.bytecode_cache = COMPILED
    return flask_app
