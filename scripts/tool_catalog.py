"""Generate the Spanish tool index without importing the server or its plugins."""

import argparse
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp_server.py"
CATALOG = ROOT / "docs" / "tools.md"


def is_tool(node):
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "mcp"
        and node.attr == "tool"
    )


def tool_name(call, function):
    if not isinstance(call, ast.Call) or call.args:
        raise ValueError(f"Unsupported @mcp.tool registration at line {call.lineno}")
    name = function.name
    for option in call.keywords:
        if option.arg is None:
            raise ValueError("Dynamic decorator arguments cannot be indexed")
        if option.arg == "name":
            if not isinstance(option.value, ast.Constant):
                raise ValueError("Dynamic tool name cannot be indexed")
            name = option.value.value
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9._-]+", name):
        raise ValueError(f"Invalid tool name at line {call.lineno}")
    return name


def discover(source):
    tree = ast.parse(source, filename="mcp_server.py")
    tools = {}
    seen = set()
    for function in tree.body:
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in function.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if not is_tool(target):
                continue
            seen.add(target)
            name = tool_name(decorator, function)
            if name in tools:
                raise ValueError(f"Duplicate tool name {name}")
            args = function.args
            if args.posonlyargs or args.vararg or args.kwarg:
                raise ValueError(f"Unsupported signature for {name}")
            required = len(args.args) - len(args.defaults)
            params = [f"`{a.arg}`" for a in args.args[:required]]
            params.extend(
                f"`{a.arg}`" for a, default in zip(args.kwonlyargs, args.kw_defaults)
                if default is None
            )
            optional = [f"`{a.arg}`" for a in args.args[required:]]
            optional.extend(
                f"`{a.arg}`" for a, default in zip(args.kwonlyargs, args.kw_defaults)
                if default is not None
            )
            tools[name] = (function.lineno, ", ".join(params) or "—", ", ".join(optional) or "—")
    for node in ast.walk(tree):
        if is_tool(node) and node not in seen:
            raise ValueError(f"Unsupported nested or dynamic registration at line {node.lineno}")
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "mcp"
            and node.attr == "add_tool"
        ):
            raise ValueError("Explicit registration requires a catalog update")
    if not tools:
        raise ValueError("No tool declarations found")
    return tools


def render(source):
    tools = discover(source)
    lines = [
        "# Herramientas de FL Studio MCP",
        "",
        f"Se encontraron **{len(tools)} declaraciones** en [mcp_server.py](../mcp_server.py).",
        "Este índice estático documenta los parámetros de las funciones de nivel superior",
        "decoradas con `@mcp.tool()`. La disponibilidad depende del entorno y del cliente MCP.",
        "Cada nombre enlaza con la definición y sus valores por defecto.",
        "",
        "Para regenerar el índice, ejecuta `python3 scripts/tool_catalog.py` desde la raíz.",
        "",
        "| Herramienta | Parámetros obligatorios | Parámetros opcionales |",
        "| --- | --- | --- |",
    ]
    for name, (line, required, optional) in sorted(tools.items()):
        lines.append(f"| [`{name}`](../mcp_server.py#L{line}) | {required} | {optional} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the index is stale")
    args = parser.parse_args()
    expected = render(SERVER.read_text(encoding="utf-8")).encode("utf-8")
    if args.check:
        if not CATALOG.is_file() or CATALOG.read_bytes() != expected:
            raise SystemExit("Run python3 scripts/tool_catalog.py and commit docs/tools.md")
    else:
        CATALOG.parent.mkdir(exist_ok=True)
        CATALOG.write_bytes(expected)


if __name__ == "__main__":
    main()
