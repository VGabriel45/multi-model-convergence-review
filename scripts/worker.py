"""One pure function call in a disposable macOS process, with no host bindings."""
import ctypes
import json
import math
import os
import resource
import sys
import quickjs
from tree_sitter import Language, Parser
import tree_sitter_javascript


COMMENTS = {'comment', 'html_comment'}


def declared(source, name):
    """Allow plain scripts with directives and synchronous function declarations."""
    tree = Parser(Language(tree_sitter_javascript.language())).parse(source.encode())
    if tree.root_node.has_error:
        return False
    matches = 0
    directives = True
    for node in tree.root_node.named_children:
        if node.type in COMMENTS:
            continue
        if directives and node.type == 'expression_statement':
            parts = [n for n in node.named_children if n.type not in COMMENTS]
            if len(parts) == 1 and parts[0].type == 'string':
                continue
        directives = False
        if node.type == 'empty_statement':
            continue
        if node.type != 'function_declaration' or any(n.type == 'async' for n in node.children):
            return False
        matches += node.child_by_field_name('name').text == name.encode()
    return matches == 1


def main():
    if sys.platform != 'darwin' or sys.argv[1:] != ['--isolated']:
        return 2
    data = sys.stdin.buffer.read(70000)
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    lib = ctypes.CDLL('/usr/lib/libsandbox.dylib')
    lib.sandbox_init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.c_void_p]
    if lib.sandbox_init(b'(version 1)(deny default)', 0, None) != 0:
        return 3
    ctx = quickjs.Context()
    ctx.set_memory_limit(16 * 1024 * 1024)
    ctx.set_max_stack_size(256 * 1024)
    ctx.set_time_limit(0.25)
    source, name, args = json.loads(data)
    if not declared(source, name):
        return 5
    call = name + '(...' + json.dumps(args, allow_nan=False) + ')'
    result = ctx.eval(source + '\n;' + call)
    if type(result) not in (int, float, bool) or not math.isfinite(result) or abs(result) > 2**53-1:
        return 4
    os.write(1, json.dumps(result).encode())
    return 0


if __name__ == '__main__':
    try:
        status = main()
    except BaseException:
        status = 2
    os._exit(status)
