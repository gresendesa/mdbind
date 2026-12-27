"""
CLI for mdbind — main entrypoint.

Commands:
  get <URI>     Extract a section with documentary fidelity (raw lines)
  tree <URI>    Display visual hierarchy of dependencies
  compose <URI> Materialize unified document (B-007)
"""
from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Optional

import typer
import typer.core

from mdbind.parser import ParseError, parse_file, section_lines

app = typer.Typer(
    name="mdb",
    help="MdBind — Structured memory in plain Markdown.",
    add_completion=False,
)
metadata_app = typer.Typer(help="Read and edit structured YAML metadata blocks.")
app.add_typer(metadata_app, name="metadata")
session_hook_app = typer.Typer(help="Manage agent session hooks.")
app.add_typer(session_hook_app, name="session-hook")
client_app = typer.Typer(
    help="Connect mdb to a Memory Server. (To publish a server memory to a Git repository: mdb serve remote.)"
)
app.add_typer(client_app, name="remote")


def version_callback(value: bool):
    if value:
        from mdbind import __version__
        typer.echo(f"mdb version {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Optional[bool] = typer.Option(
        None,
        "--version",
        help="Show the version and exit.",
        callback=version_callback,
        is_eager=True,
    ),
):
    """
    MdBind — Structured memory in plain Markdown.
    """
    pass

def _split_uri(uri: str) -> tuple[str, str]:
    """Divide 'arquivo.md#id' em ('arquivo.md', 'id'). Erro se sem fragmento."""
    if "#" not in uri:
        typer.echo(f"Erro: URI deve conter fragmento '#id'. Recebido: '{uri}'", err=True)
        raise typer.Exit(code=1)
    path_part, fragment = uri.split("#", 1)
    if not path_part:
        typer.echo(f"Erro: URI sem caminho de arquivo: '{uri}'", err=True)
        raise typer.Exit(code=1)
    if not fragment:
        typer.echo(f"Erro: URI sem id de secao: '{uri}'", err=True)
        raise typer.Exit(code=1)
    return path_part, fragment


def _json_dumps(payload: object, **kwargs) -> str:
    import json as json_mod

    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("default", str)
    return json_mod.dumps(payload, **kwargs)


def _resolve_section_file(uri: str) -> tuple[Path, str, str]:
    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()
    abs_uri = str(file_path) + "#" + section_id
    return file_path, section_id, abs_uri


# ---------------------------------------------------------------------------
# client mode (B-067): reads from the Memory Server of .mdb/remote.yaml
# ---------------------------------------------------------------------------

_LOCAL_HELP = "Read local files, even when .mdb/remote.yaml names a Memory Server."


@contextlib.contextmanager
def _server_errors():
    """Print the problems of the server as short messages, never as a stack trace."""

    from mdbind.metadata import MetadataError
    from mdbind.remote_client import RemoteError

    try:
        yield
    except (RemoteError, MetadataError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        typer.echo("Error: the server sent an answer that mdb does not understand.", err=True)
        raise typer.Exit(code=1)


def _server_memory(root: Optional[Path]):
    """The configured Memory Server, or ``None`` to read local files. ``--root`` is always local."""

    if root is not None:
        return None
    from mdbind.remote_client import open_memory

    with _server_errors():
        return open_memory()


def _only_local(root: Optional[Path], command: str) -> None:
    """Refuse a command that cannot read from the server yet, instead of reading local files silently."""

    if root is not None:
        return
    from mdbind.remote_client import find_config

    config = find_config()
    if config is not None:
        typer.echo(
            f"Error: 'mdb {command}' cannot read from the Memory Server yet ({config}). "
            "To read local files, add --root DIR.",
            err=True,
        )
        raise typer.Exit(code=1)


class _LocalRootCommand(typer.core.TyperCommand):
    """Command with a required ``--root`` that explains why it is needed when a server is configured."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except typer.BadParameter as exc:
            if type(exc) is _missing_parameter() and getattr(exc.param, "name", None) == "root":
                _only_local(None, ctx.info_name)
            raise


def _missing_parameter() -> type:
    # typer has its own copy of click in recent versions: take the class next to the one it exports.
    return sys.modules[typer.BadParameter.__module__].MissingParameter


def _reachable_files(graph, constitution_path: Path, extra_roots: Iterable[Path] = ()) -> set[Path]:
    """Files reachable from the constitution (or ``extra_roots``) through refs and includes."""

    links: dict[Path, list[str]] = {}
    resolved: dict[str, Path] = {}  # many sections and links share few paths

    def resolve(path: str) -> Path:
        if path not in resolved:
            resolved[path] = Path(path).resolve()
        return resolved[path]

    for section in graph.index.sections.values():
        links.setdefault(resolve(section.file_path), []).extend(
            directive.target_uri.split("#", 1)[0]
            for directive in section.directives
            if directive.type in ("ref", "include")
        )

    reachable = {constitution_path.resolve(), *(root.resolve() for root in extra_roots)}
    pending = list(reachable)
    while pending:
        for target in links.get(pending.pop(), ()):
            if target:
                file = resolve(target)
                if file not in reachable and file.exists():
                    reachable.add(file)
                    pending.append(file)
    return reachable


def _validation_report(
    graph,
    *,
    isolated_file: Path | None = None,
    repo_root: Path | None = None,
    commit_ref: str | None = None,
    no_cache: bool = False,
    extra_roots: Iterable[Path] = (),
) -> tuple[list[dict], list[dict], dict]:
    """Errors, warnings, and summary of ``graph``.

    ``extra_roots``: files that need no link from the constitution. Only the
    Memory Server uses it, for artifacts (B-081).
    """
    from mdbind.schema_validation import validate_section_schemas, validate_workflows

    errors: list[dict] = []
    warnings: list[dict] = []

    all_uris = set(graph.index.sections.keys())
    total_edges = sum(len(targets) for targets in graph.outgoing_edges.values())

    # 1. Broken refs and includes
    for src_uri, section in graph.index.sections.items():
        for directive in section.directives:
            if directive.type in ("ref", "include"):
                if directive.target_uri not in all_uris:
                    if isolated_file is not None and _is_external_target(
                        directive.target_uri,
                        isolated_file,
                    ):
                        continue
                    error_type = "broken_ref" if directive.type == "ref" else "broken_include"
                    errors.append({
                        "type": error_type,
                        "uri": src_uri,
                        "detail": f"target '{directive.target_uri}' not found in index",
                    })

    # 2. Include cycles (DFS execution-path tracking)
    def _dfs_cycle(uri: str, path: frozenset[str], visited_global: set[str]) -> None:
        if uri in path:
            errors.append({
                "type": "cycle",
                "uri": uri,
                "detail": f"include cycle detected involving '{uri}'",
            })
            return
        if uri in visited_global:
            return
        visited_global.add(uri)
        section = graph.index.sections.get(uri)
        if section is None:
            return
        new_path = path | {uri}
        for directive in section.directives:
            if directive.type == "include" and directive.target_uri in all_uris:
                _dfs_cycle(directive.target_uri, new_path, visited_global)

    visited_global: set[str] = set()
    for uri in graph.index.sections:  # stable order: a cycle is always reported at the same section
        _dfs_cycle(uri, frozenset(), visited_global)

    # 3. Per-section local schema validation.
    errors.extend(validate_section_schemas(graph, repo_root=repo_root, no_cache=no_cache))

    # 4. Workflow status and transition validation.
    if repo_root:
        errors.extend(validate_workflows(graph, repo_root, commit_ref=commit_ref))

    # 5. Minimum template conformity checks (B-048)
    if isolated_file is None and repo_root is not None:
        import os
        # Find memory_root from config if present
        memory_root = None
        config_path = repo_root / ".mdb" / "config.yaml"
        if config_path.exists():
            try:
                import yaml
                config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
                memory_root = config.get("memory_root")
            except Exception:
                pass

        # Resolve CONSTITUTION.md path
        constitution_path = None
        if memory_root:
            candidate = repo_root / memory_root / "CONSTITUTION.md"
            if candidate.exists():
                constitution_path = candidate
        
        if not constitution_path:
            candidate = repo_root / "CONSTITUTION.md"
            if candidate.exists():
                constitution_path = candidate

        if not constitution_path:
            # Check other possible subfolders
            for sub in ("scrum", "docs", "memory", "kanban", "product", "engineering", "minimal"):
                candidate = repo_root / sub / "CONSTITUTION.md"
                if candidate.exists():
                    constitution_path = candidate
                    break

        if not constitution_path:
            errors.append({
                "type": "missing_constitution",
                "uri": "",
                "detail": "CONSTITUTION.md not found in the workspace root or memory root",
            })
        else:
            # Determine the search directory for all expected .md files
            search_dir = repo_root / memory_root if (memory_root and (repo_root / memory_root).is_dir()) else repo_root
            
            # Find all target markdown files in the workspace (excluding ignored directories)
            expected_files = set()
            for path in search_dir.rglob("*.md"):
                # Ignore paths containing hidden directories or other ignored names
                try:
                    rel_parts = path.relative_to(repo_root).parts
                except ValueError:
                    continue
                if any(p.startswith(".") or p in ("node_modules", "__pycache__", "venv", "tests") for p in rel_parts):
                    continue
                expected_files.add(path.resolve())

            reachable_files = _reachable_files(graph, constitution_path, extra_roots)

            # Any expected file not in reachable_files is an error
            for f in sorted(expected_files):
                if f not in reachable_files:  # already resolved
                    # Relativize for cleaner reporting
                    rel_uri = os.path.relpath(f, repo_root) if repo_root else str(f)
                    errors.append({
                        "type": "unreachable_file",
                        "uri": rel_uri,
                        "detail": f"File '{rel_uri}' is not reachable from CONSTITUTION.md",
                    })

    summary = {
        "total_sections": len(all_uris),
        "total_edges": total_edges,
        "errors": len(errors),
        "warnings": len(warnings),
    }
    return errors, warnings, summary


def _is_external_target(uri: str, isolated_file: Path) -> bool:
    path_part = uri.split("#", 1)[0]
    if not path_part:
        return False
    return Path(path_part).resolve() != isolated_file.resolve()


# ---------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------

@metadata_app.command("get")
def metadata_get(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    path: Optional[str] = typer.Argument(None, help="Optional dotted metadata path."),
    root: Optional[Path] = typer.Option(None, "--root", "-r", help=_LOCAL_HELP),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Reads the structured YAML metadata block for a section.
    """
    from mdbind.metadata import MetadataError, get_metadata_value, read_metadata

    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            section = server.section(uri)
            abs_uri, value = section["uri"], get_metadata_value(section["metadata"], path)
    else:
        file_path, section_id, abs_uri = _resolve_section_file(uri)
        if not file_path.exists():
            typer.echo(f"Error: file not found: '{file_path}'", err=True)
            raise typer.Exit(code=1)

        try:
            metadata = read_metadata(file_path, section_id)
            value = get_metadata_value(metadata, path)
        except (MetadataError, ParseError) as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

    if json_output:
        typer.echo(_json_dumps(
            {"uri": abs_uri, "path": path, "value": value},
            ensure_ascii=False,
            indent=2,
        ))
    else:
        import yaml

        typer.echo(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), nl=False)


@metadata_app.command("update")
def metadata_update(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    path: str = typer.Argument(..., help="Dotted metadata path to update."),
    value: str = typer.Argument(..., help="JSON value to write."),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Updates a value inside a section structured YAML metadata block.
    """
    from mdbind.metadata import MetadataError, update_metadata_file

    file_path, section_id, abs_uri = _resolve_section_file(uri)
    if not file_path.exists():
        typer.echo(f"Error: file not found: '{file_path}'", err=True)
        raise typer.Exit(code=1)

    try:
        metadata = update_metadata_file(file_path, section_id, path, value)
    except (MetadataError, ParseError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    if json_output:
        typer.echo(_json_dumps(
            {"uri": abs_uri, "path": path, "metadata": metadata},
            ensure_ascii=False,
            indent=2,
        ))
    else:
        typer.echo(f"Updated metadata path '{path}' in '{abs_uri}'.")


@metadata_app.command("unset")
def metadata_unset(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    path: str = typer.Argument(..., help="Dotted metadata path to remove."),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Removes a value from a section structured YAML metadata block.
    """
    from mdbind.metadata import MetadataError, unset_metadata_file

    file_path, section_id, abs_uri = _resolve_section_file(uri)
    if not file_path.exists():
        typer.echo(f"Error: file not found: '{file_path}'", err=True)
        raise typer.Exit(code=1)

    try:
        metadata = unset_metadata_file(file_path, section_id, path)
    except (MetadataError, ParseError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    if json_output:
        typer.echo(_json_dumps(
            {"uri": abs_uri, "path": path, "metadata": metadata},
            ensure_ascii=False,
            indent=2,
        ))
    else:
        typer.echo(f"Removed metadata path '{path}' from '{abs_uri}'.")


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------

@app.command()
def get(
    uri: str = typer.Argument(..., help="URI of the section in the format file.md#id"),
    root: Optional[Path] = typer.Option(None, "--root", "-r", help=_LOCAL_HELP),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Extract a section with 100%% documentary fidelity (raw lines from the source file).
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            section = server.section(uri)
            output = section["content"]
            fields = {
                "uri": section["uri"],
                "file_path": section["path"],
                "source_start_line": section["source_start_line"],
                "source_end_line": section["source_end_line"],
                "content": output,
            }
        typer.echo(_json_dumps(fields) if json_output else output, nl=json_output)
        return

    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()

    if not file_path.exists():
        typer.echo(f"Error: file not found: '{file_path}'", err=True)
        raise typer.Exit(code=1)

    try:
        sections = parse_file(file_path)
    except ParseError as exc:
        typer.echo(f"Parse error: {exc}", err=True)
        raise typer.Exit(code=1)

    matched = next(
        (s for s in sections if str(s.metadata.get("id", "")) == section_id),
        None,
    )

    if matched is None:
        typer.echo(
            f"Error: section '{section_id}' not found in '{file_path}'",
            err=True,
        )
        raise typer.Exit(code=1)

    # Documentary slicing: preserves the exact text from the source file
    output = section_lines(file_path.read_text(encoding="utf-8"), matched)

    if json_output:
        typer.echo(_json_dumps({
            "uri": uri,
            "file_path": str(file_path),
            "source_start_line": matched.raw.source_start_line,
            "source_end_line": matched.raw.source_end_line,
            "content": output,
        }, ensure_ascii=False))
    else:
        typer.echo(output, nl=False)


# ---------------------------------------------------------------------------
# tree
# ---------------------------------------------------------------------------

@app.command()
def tree(
    uri: str = typer.Argument(..., help="URI of the section in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Root directory of the repository (default: directory of the file).",
    ),
    refs: bool = typer.Option(
        False, "--refs",
        help="Display backlinks (who depends on this section).",
    ),
    depth: Optional[int] = typer.Option(
        None, "--depth", "-d",
        help="Maximum depth of the tree (default: unlimited).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Display the visual hierarchy of dependencies of a section.
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            limits = {} if depth is None else {"depth": max(depth, 0)}
            if json_output:
                payload = server.read("memory.tree", uri=uri, refs=refs, **limits)
                output = _json_dumps({"uri": payload["uri"], "tree": payload["tree"]})
            else:
                payload = server.read("memory.tree", uri=uri, refs=refs, titles=True, **limits)
                output = "\n".join(_tree_lines(payload["uri"], payload["tree"], payload["titles"]))
        typer.echo(output)
        return

    from mdbind.index import index_repository

    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()

    repo_root = root.resolve() if root else file_path.parent

    try:
        graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Parse error: {exc}", err=True)
        raise typer.Exit(code=1)

    # Build absolute URI for lookup
    abs_uri = str(file_path) + "#" + section_id

    if abs_uri not in graph.index.sections:
        typer.echo(f"Error: URI '{abs_uri}' not found in the index.", err=True)
        raise typer.Exit(code=1)

    if json_output:
        from mdbind.graph_queries import tree_payload

        typer.echo(_json_dumps(tree_payload(graph, abs_uri, refs=refs, depth=depth), ensure_ascii=False))
    elif refs:
        _print_tree_incoming(abs_uri, graph, prefix="", visited=set(), depth=depth)
    else:
        _print_tree_outgoing(abs_uri, graph, prefix="", visited=set(), depth=depth)


def _tree_lines(uri: str, children: list, titles: dict, prefix: str = "", above: tuple = ()) -> list[str]:
    """Lines of ``mdb tree`` from the JSON of the server; equal to the ones of ``_print_tree_*``."""

    label = f"{titles[uri]}  [{uri}]" if uri in titles else uri
    if uri in above:
        return [f"{prefix}{label} (cycle)"]
    lines = [f"{prefix}{label}".rstrip()]
    for i, child in enumerate(children):
        connector = "└── " if i == len(children) - 1 else "├── "
        lines += _tree_lines(child["uri"], child["children"], titles, prefix + connector, (*above, uri))
    return lines


def _label(uri: str, graph) -> str:
    section = graph.index.sections.get(uri)
    if section:
        title = section.metadata.get("title", section.metadata.get("id", uri))
        return f"{title}  [{uri}]"
    return uri


def _print_tree_outgoing(uri: str, graph, prefix: str, visited: set, depth: Optional[int] = None) -> None:
    marker = "(cycle)" if uri in visited else ""
    typer.echo(f"{prefix}{_label(uri, graph)} {marker}".rstrip())
    if uri in visited:
        return
    if depth is not None and depth <= 0:
        return
    visited = visited | {uri}
    children = sorted(graph.outgoing_edges.get(uri, set()))
    next_depth = None if depth is None else depth - 1
    for i, child in enumerate(children):
        connector = "└── " if i == len(children) - 1 else "├── "
        _print_tree_outgoing(child, graph, prefix + connector, visited, next_depth)


def _print_tree_incoming(uri: str, graph, prefix: str, visited: set, depth: Optional[int] = None) -> None:
    marker = "(cycle)" if uri in visited else ""
    typer.echo(f"{prefix}{_label(uri, graph)} {marker}".rstrip())
    if uri in visited:
        return
    if depth is not None and depth <= 0:
        return
    visited = visited | {uri}
    parents = sorted(graph.incoming_edges.get(uri, set()))
    next_depth = None if depth is None else depth - 1
    for i, parent in enumerate(parents):
        connector = "└── " if i == len(parents) - 1 else "├── "
        _print_tree_incoming(parent, graph, prefix + connector, visited, next_depth)


# ---------------------------------------------------------------------------
# compose
# ---------------------------------------------------------------------------

@app.command()
def compose(
    uri: str = typer.Argument(..., help="URI of the root section in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Root directory of the repository (default: directory of the file).",
    ),
    strict: bool = typer.Option(False, "--strict", help="Abort on unresolved URI."),
    deduplicate: bool = typer.Option(False, "--deduplicate", help="Deduplicate repeated nodes."),
    json_output: bool = typer.Option(False, "--json", help="Export as structured JSON."),
    depth: Optional[int] = typer.Option(
        None, "--depth", "-d",
        help="Maximum depth of @include expansion (default: unlimited).",
    ),
) -> None:
    """
    Materializes a unified Markdown document by recursively expanding @include.
    """
    _only_local(root, "compose")
    from mdbind.composer import compose as do_compose
    from mdbind.index import index_repository

    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()

    if not file_path.exists():
        typer.echo(f"Error: file not found: '{file_path}'", err=True)
        raise typer.Exit(code=1)

    repo_root = root.resolve() if root else file_path.parent

    try:
        graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Parse error: {exc}", err=True)
        raise typer.Exit(code=1)

    abs_uri = str(file_path) + "#" + section_id

    if abs_uri not in graph.index.sections:
        typer.echo(f"Error: URI '{abs_uri}' not found in the index.", err=True)
        raise typer.Exit(code=1)

    collected_warnings: list[str] = []
    try:
        result = do_compose(
            abs_uri,
            graph,
            strict=strict,
            deduplicate=deduplicate,
            warnings=collected_warnings,
            depth=depth,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    for w in collected_warnings:
        typer.echo(f"Warning: {w}", err=True)

    if json_output:
        typer.echo(_json_dumps({"uri": abs_uri, "content": result}, ensure_ascii=False))
    else:
        typer.echo(result, nl=False)


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

@app.command()
def validate(
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Root directory of the repository (default: current directory).",
    ),
    file: Optional[Path] = typer.Option(
        None, "--file",
        help="Validate a single Markdown file in isolation.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Export result as JSON."),
    since: Optional[str] = typer.Option(
        None, "--since",
        help="Git commit reference to compare status transitions against (e.g., 'HEAD~1', 'main').",
    ),
    no_cache: bool = typer.Option(
        False, "--no-cache",
        help="Bypass schema caching and force remote fetch.",
    ),
) -> None:
    """
    Verifies the structural integrity of the Markdown graph repository.

    Checks: broken refs/includes, duplicate section IDs, include cycles,
    sections without required payload.

    Exit code 0 = clean, 1 = errors found.
    """
    from mdbind.index import index_repository
    from mdbind.models import SectionGraph, SectionIndex

    repo_root = (root.resolve() if root else Path.cwd())

    if root is not None and file is not None:
        detail = "--root and --file cannot be used together"
        if json_output:
            errors = [{"type": "invalid_options", "uri": "", "detail": detail}]
            summary = {"total_sections": 0, "total_edges": 0, "errors": 1, "warnings": 0}
            typer.echo(_json_dumps({"errors": errors, "warnings": [], "summary": summary}, ensure_ascii=False))
        else:
            typer.echo(f"Error: {detail}", err=True)
        raise typer.Exit(code=1)

    try:
        if file is not None:
            file_path = file.resolve()
            if not file_path.exists():
                raise ParseError(f"file not found: {file_path}")
            if not file_path.is_file():
                raise ParseError(f"not a file: {file_path}")

            sections = parse_file(file_path)
            index = SectionIndex()
            graph = SectionGraph(index=index)
            for section in sections:
                try:
                    index.add(section)
                except ValueError as exc:
                    raise ParseError(str(exc)) from exc
                for directive in section.directives:
                    if directive.type in ("ref", "include"):
                        graph.add_edge(section.uri, directive.target_uri)
        else:
            graph = index_repository(repo_root)
    except ParseError as exc:
        errors = [{"type": "parse_error", "uri": "", "detail": str(exc)}]
        summary = {"total_sections": 0, "total_edges": 0, "errors": 1, "warnings": 0}
        if json_output:
            typer.echo(_json_dumps({"errors": errors, "warnings": [], "summary": summary}, ensure_ascii=False))
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    errors, warnings, summary = _validation_report(
        graph,
        isolated_file=file_path if file is not None else None,
        repo_root=repo_root,
        commit_ref=since,
        no_cache=no_cache,
    )

    if json_output:
        typer.echo(_json_dumps(
            {"errors": errors, "warnings": warnings, "summary": summary},
            ensure_ascii=False,
            indent=2,
        ))
    else:
        if errors:
            for e in errors:
                typer.echo(f"ERROR [{e['type']}] {e['uri']}: {e['detail']}")
        if warnings:
            for w in warnings:
                typer.echo(f"WARNING [{w['type']}] {w['uri']}: {w['detail']}")
        if not errors and not warnings:
            typer.echo(f"OK — {summary['total_sections']} sections, {summary['total_edges']} edges, no issues found.")
        else:
            typer.echo(
                f"\nSummary: {summary['total_sections']} sections, "
                f"{summary['errors']} errors, {summary['warnings']} warnings.",
                err=True,
            )

    if errors:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# context (B-016)
# ---------------------------------------------------------------------------

@app.command()
def context(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (default: file directory).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Returns structured context of a section: metadata, outgoing edges, incoming edges.
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            payload = server.context(uri)
            payload.pop("commit", None)
            abs_uri = payload["uri"]
    else:
        from mdbind.index import index_repository

        file_path_str, section_id = _split_uri(uri)
        file_path = Path(file_path_str).resolve()
        repo_root = root.resolve() if root else file_path.parent

        try:
            graph = index_repository(repo_root)
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

        abs_uri = str(file_path) + "#" + section_id

        if abs_uri not in graph.index.sections:
            typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
            raise typer.Exit(code=1)

        from mdbind.graph_queries import context_payload

        payload = context_payload(graph, abs_uri)
    outgoing, incoming = payload["outgoing"], payload["incoming"]

    if json_output:
        typer.echo(_json_dumps(payload, ensure_ascii=False, indent=2))
    else:
        typer.echo(f"URI: {abs_uri}")
        typer.echo(f"Metadata: {payload['metadata']}")
        if outgoing:
            typer.echo("Outgoing:")
            for e in outgoing:
                typer.echo(f"  [{e['type']}] {e['uri']}")
        if incoming:
            typer.echo("Incoming:")
            for e in incoming:
                typer.echo(f"  [ref] {e['uri']}")


def _edge_type(src_uri: str, target_uri: str, section) -> str:
    from mdbind.graph_queries import edge_type

    return edge_type(src_uri, target_uri, section)


# ---------------------------------------------------------------------------
# backlinks (B-017)
# ---------------------------------------------------------------------------

@app.command()
def backlinks(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (default: file directory).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Lists all sections that reference this URI (incoming edges).
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            payload = server.read("memory.backlinks", uri=uri)
            payload.pop("commit", None)
            abs_uri = payload["uri"]
    else:
        from mdbind.index import index_repository

        file_path_str, section_id = _split_uri(uri)
        file_path = Path(file_path_str).resolve()
        repo_root = root.resolve() if root else file_path.parent

        try:
            graph = index_repository(repo_root)
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

        abs_uri = str(file_path) + "#" + section_id

        if abs_uri not in graph.index.sections:
            typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
            raise typer.Exit(code=1)

        from mdbind.graph_queries import backlinks_payload

        payload = backlinks_payload(graph, abs_uri)
    result = payload["backlinks"]

    if json_output:
        typer.echo(_json_dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not result:
            typer.echo(f"No backlinks found for '{abs_uri}'.")
        else:
            typer.echo(f"Backlinks for '{abs_uri}':")
            for e in result:
                typer.echo(f"  [{e['type']}] {e['uri']}")


# ---------------------------------------------------------------------------
# search (B-018)
# ---------------------------------------------------------------------------

@app.command(cls=_LocalRootCommand)
def search(
    predicate: str = typer.Argument(..., help="Predicate: key=value, key~=value, or tag:value"),
    root: Path = typer.Option(
        ..., "--root", "-r",
        help="Repository root directory.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Searches sections by metadata predicate. Supports key=value, key~=value, tag:value.
    """
    import re
    from mdbind.index import index_repository

    try:
        graph = index_repository(root.resolve())
    except ParseError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    # Parse predicate
    tag_match = re.match(r"^tag:(.+)$", predicate)
    exact_match = re.match(r"^([^~=]+)=(.+)$", predicate)
    substring_match = re.match(r"^([^~=]+)~=(.+)$", predicate)

    def _matches(metadata: dict) -> bool:
        if tag_match:
            tag_val = tag_match.group(1)
            tags = metadata.get("tags", [])
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",")]
            return tag_val in tags
        if substring_match:
            key, val = substring_match.group(1), substring_match.group(2)
            return val.lower() in str(metadata.get(key, "")).lower()
        if exact_match:
            key, val = exact_match.group(1), exact_match.group(2)
            return str(metadata.get(key, "")) == val
        return False

    results = [
        {"uri": uri, "metadata": section.metadata}
        for uri, section in graph.index.sections.items()
        if _matches(section.metadata)
    ]
    results.sort(key=lambda r: r["uri"])

    if json_output:
        typer.echo(_json_dumps({"predicate": predicate, "results": results}, ensure_ascii=False, indent=2))
    else:
        if not results:
            typer.echo(f"No sections found matching '{predicate}'.")
        else:
            typer.echo(f"Found {len(results)} section(s) matching '{predicate}':")
            for r in results:
                typer.echo(f"  {r['uri']}")


# ---------------------------------------------------------------------------
# impact (B-019)
# ---------------------------------------------------------------------------

@app.command()
def impact(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (default: file directory).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Returns all sections that depend (directly or indirectly) on this URI via reverse BFS.
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            payload = server.read("memory.impact", uri=uri)
            payload.pop("commit", None)
            abs_uri = payload["uri"]
    else:
        from mdbind.index import index_repository

        file_path_str, section_id = _split_uri(uri)
        file_path = Path(file_path_str).resolve()
        repo_root = root.resolve() if root else file_path.parent

        try:
            graph = index_repository(repo_root)
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

        abs_uri = str(file_path) + "#" + section_id

        if abs_uri not in graph.index.sections:
            typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
            raise typer.Exit(code=1)

        from mdbind.graph_queries import impact_payload

        payload = impact_payload(graph, abs_uri)
    direct_out, indirect_out = payload["direct"], payload["indirect"]
    direct, indirect = direct_out, indirect_out

    if json_output:
        typer.echo(_json_dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not direct and not indirect:
            typer.echo(f"No sections depend on '{abs_uri}'.")
        else:
            if direct:
                typer.echo(f"Direct dependents of '{abs_uri}':")
                for e in direct_out:
                    typer.echo(f"  {e['uri']}")
            if indirect:
                typer.echo(f"Indirect dependents:")
                for e in indirect_out:
                    typer.echo(f"  {e['uri']}")


# ---------------------------------------------------------------------------
# neighbors (B-020)
# ---------------------------------------------------------------------------

@app.command()
def neighbors(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (default: file directory).",
    ),
    depth: int = typer.Option(1, "--depth", "-d", help="Max hops in either direction."),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Returns all nodes reachable from URI within --depth hops (bidirectional).
    """
    _only_local(root, "neighbors")
    from collections import deque
    from mdbind.index import index_repository

    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()
    repo_root = root.resolve() if root else file_path.parent

    try:
        graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    abs_uri = str(file_path) + "#" + section_id

    if abs_uri not in graph.index.sections:
        typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
        raise typer.Exit(code=1)

    # BFS bidirectional
    visited: dict[str, tuple[int, str]] = {}  # uri -> (distance, direction)
    queue: deque[tuple[str, int]] = deque([(abs_uri, 0)])
    visited[abs_uri] = (0, "self")

    while queue:
        current, dist = queue.popleft()
        if dist >= depth:
            continue
        for nbr in graph.outgoing_edges.get(current, set()):
            if nbr not in visited:
                visited[nbr] = (dist + 1, "outgoing")
                queue.append((nbr, dist + 1))
        for nbr in graph.incoming_edges.get(current, set()):
            if nbr not in visited:
                visited[nbr] = (dist + 1, "incoming")
                queue.append((nbr, dist + 1))

    result = sorted(
        [{"uri": u, "distance": d, "direction": dir_}
         for u, (d, dir_) in visited.items() if u != abs_uri],
        key=lambda x: (x["distance"], x["uri"]),
    )

    if json_output:
        typer.echo(_json_dumps(
            {"uri": abs_uri, "depth": depth, "neighbors": result},
            ensure_ascii=False, indent=2,
        ))
    else:
        if not result:
            typer.echo(f"No neighbors found within depth {depth}.")
        else:
            for n in result:
                typer.echo(f"  [d={n['distance']} {n['direction']}] {n['uri']}")


# ---------------------------------------------------------------------------
# explain (B-021)
# ---------------------------------------------------------------------------

@app.command()
def explain(
    uri_a: str = typer.Argument(..., help="Source URI file.md#id"),
    uri_b: str = typer.Argument(..., help="Target URI file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Finds all simple directed paths from URI_A to URI_B.
    """
    _only_local(root, "explain")
    from mdbind.index import index_repository

    def _resolve(uri: str, default_parent: Path) -> str:
        file_str, frag = _split_uri(uri)
        return str(Path(file_str).resolve()) + "#" + frag

    file_path_a = Path(_split_uri(uri_a)[0]).resolve()
    repo_root = root.resolve() if root else file_path_a.parent

    try:
        graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    abs_a = _resolve(uri_a, file_path_a.parent)
    abs_b = _resolve(uri_b, file_path_a.parent)

    for u, label in [(abs_a, "source"), (abs_b, "target")]:
        if u not in graph.index.sections:
            typer.echo(f"Error: {label} URI '{u}' not found in index.", err=True)
            raise typer.Exit(code=1)

    # DFS all simple paths (following outgoing edges only)
    all_paths: list[list[str]] = []

    def _dfs(current: str, target: str, path: list[str], visited: set[str]) -> None:
        if current == target:
            all_paths.append(list(path))
            return
        for nxt in graph.outgoing_edges.get(current, set()):
            if nxt not in visited:
                path.append(nxt)
                visited.add(nxt)
                _dfs(nxt, target, path, visited)
                path.pop()
                visited.discard(nxt)

    _dfs(abs_a, abs_b, [abs_a], {abs_a})

    paths_out = [
        [{"uri": step, "edge_type": _edge_type(path[i], step, graph.index.sections.get(path[i]))}
         for i, step in enumerate(path[1:], 1)]
        for path in all_paths
    ]
    # Prepend source node to each path for full representation
    paths_full = [
        [{"uri": path[0], "edge_type": None}] + edge_list
        for path, edge_list in zip(all_paths, paths_out)
    ]

    if json_output:
        typer.echo(_json_dumps(
            {"from": abs_a, "to": abs_b, "paths": paths_full},
            ensure_ascii=False, indent=2,
        ))
    else:
        if not all_paths:
            typer.echo(f"No paths found from '{abs_a}' to '{abs_b}'.")
        else:
            typer.echo(f"Found {len(all_paths)} path(s):")
            for i, path in enumerate(all_paths, 1):
                typer.echo(f"  Path {i}: " + " → ".join(path))


# ---------------------------------------------------------------------------
# diff (B-022)
# ---------------------------------------------------------------------------

@app.command(cls=_LocalRootCommand)
def diff(
    root: Path = typer.Option(
        ..., "--root", "-r",
        help="Repository root directory.",
    ),
    since: str = typer.Option(
        "HEAD~1", "--since",
        help="Git ref to compare against (default: HEAD~1).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Computes structural diff of the graph against a historical git ref.
    """
    import subprocess
    import tempfile
    import shutil
    from mdbind.index import index_repository
    from mdbind.parser import parse_text
    from mdbind.models import SectionGraph, SectionIndex

    repo_root = root.resolve()

    # Build current graph
    try:
        current_graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Error (current): {exc}", err=True)
        raise typer.Exit(code=1)

    # Find git root
    try:
        git_root = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        typer.echo("Error: not a git repository or git not available.", err=True)
        raise typer.Exit(code=1)

    # List .md files tracked by git at the given ref
    try:
        tracked = subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", since],
            cwd=git_root,
            stderr=subprocess.DEVNULL,
        ).decode().splitlines()
    except subprocess.CalledProcessError:
        typer.echo(f"Error: git ref '{since}' not found.", err=True)
        raise typer.Exit(code=1)

    md_files_at_ref = [f for f in tracked if f.endswith(".md")]

    # Build historical graph in memory from git content
    hist_index = SectionIndex()
    hist_graph = SectionGraph(index=hist_index)

    for rel_path in md_files_at_ref:
        try:
            content = subprocess.check_output(
                ["git", "show", f"{since}:{rel_path}"],
                cwd=git_root,
                stderr=subprocess.DEVNULL,
            ).decode(errors="replace")
        except subprocess.CalledProcessError:
            continue

        abs_path = Path(git_root) / rel_path
        try:
            sections = parse_text(content, str(abs_path))
        except ParseError:
            continue

        for section in sections:
            try:
                hist_index.add(section)
            except ValueError:
                continue
            for directive in section.directives:
                if directive.type in ("ref", "include"):
                    hist_graph.add_edge(section.uri, directive.target_uri)

    # Compute diff
    current_uris = set(current_graph.index.sections.keys())
    hist_uris = set(hist_graph.index.sections.keys())

    added_sections = [{"uri": u} for u in sorted(current_uris - hist_uris)]
    removed_sections = [{"uri": u} for u in sorted(hist_uris - current_uris)]

    current_edges: set[tuple[str, str]] = set()
    for src, targets in current_graph.outgoing_edges.items():
        for tgt in targets:
            current_edges.add((src, tgt))

    hist_edges: set[tuple[str, str]] = set()
    for src, targets in hist_graph.outgoing_edges.items():
        for tgt in targets:
            hist_edges.add((src, tgt))

    added_edges = [{"from": s, "to": t, "type": "edge"} for s, t in sorted(current_edges - hist_edges)]
    removed_edges = [{"from": s, "to": t, "type": "edge"} for s, t in sorted(hist_edges - current_edges)]

    result = {
        "since": since,
        "added_sections": added_sections,
        "removed_sections": removed_sections,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
    }

    if json_output:
        typer.echo(_json_dumps(result, ensure_ascii=False, indent=2))
    else:
        typer.echo(f"Diff against '{since}':")
        typer.echo(f"  +{len(added_sections)} sections, -{len(removed_sections)} sections")
        typer.echo(f"  +{len(added_edges)} edges, -{len(removed_edges)} edges")
        for s in added_sections:
            typer.echo(f"  + [section] {s['uri']}")
        for s in removed_sections:
            typer.echo(f"  - [section] {s['uri']}")
        for e in added_edges:
            typer.echo(f"  + [edge] {e['from']} → {e['to']}")
        for e in removed_edges:
            typer.echo(f"  - [edge] {e['from']} → {e['to']}")


# ---------------------------------------------------------------------------
# query (B-023)
# ---------------------------------------------------------------------------

@app.command()
def query(
    ctx: typer.Context,
    expression: str = typer.Argument(..., help="Boolean expression: tag:api AND owner:team NOT status:obsolete"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (required without a Memory Server).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Advanced boolean metadata query. Supports AND, OR, NOT, parentheses, and predicates.

    Predicate formats: key=value, key~=value, tag:value
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            results = server.read("memory.query", expression=expression, dates="text")["results"]
    elif root is None:
        param = next(p for p in ctx.command.params if p.name == "root")
        raise _missing_parameter()(ctx=ctx, param=param)
    else:
        import re
        from mdbind.index import index_repository

        try:
            graph = index_repository(root.resolve())
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

        from mdbind.graph_queries import compile_query, query_results

        try:
            matcher = compile_query(expression)
        except Exception as exc:
            typer.echo(f"Error parsing expression: {exc}", err=True)
            raise typer.Exit(code=1)

        try:
            results = query_results(graph, matcher)
        except re.error as exc:
            typer.echo(f"Error parsing expression: invalid regex: {exc}", err=True)
            raise typer.Exit(code=1)

    if json_output:
        typer.echo(_json_dumps(
            {"expression": expression, "results": results},
            ensure_ascii=False, indent=2,
        ))
    else:
        if not results:
            typer.echo(f"No sections matched '{expression}'.")
        else:
            typer.echo(f"Found {len(results)} section(s):")
            for r in results:
                typer.echo(f"  {r['uri']}")


# ---------------------------------------------------------------------------
# context-compose (B-024)
# ---------------------------------------------------------------------------

@app.command(name="context-compose")
def context_compose(
    uri: str = typer.Argument(..., help="Section URI in the format file.md#id"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (default: file directory).",
    ),
    depth: Optional[int] = typer.Option(
        None, "--depth", "-d",
        help="Max inclusion depth (default: unlimited).",
    ),
    token_limit: Optional[int] = typer.Option(
        None, "--token-limit", "-t",
        help="Approximate token budget (1 token ≈ 4 chars). Truncates when exceeded.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Bounded semantic materialization for LLM consumption.
    Like compose, but respects --depth and --token-limit budgets.
    """
    _only_local(root, "context-compose")
    from mdbind.composer import compose as do_compose
    from mdbind.index import index_repository

    file_path_str, section_id = _split_uri(uri)
    file_path = Path(file_path_str).resolve()
    repo_root = root.resolve() if root else file_path.parent

    if not file_path.exists():
        typer.echo(f"Error: file not found: '{file_path}'", err=True)
        raise typer.Exit(code=1)

    try:
        graph = index_repository(repo_root)
    except ParseError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    abs_uri = str(file_path) + "#" + section_id

    if abs_uri not in graph.index.sections:
        typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
        raise typer.Exit(code=1)

    collected_warnings: list[str] = []
    try:
        content = do_compose(
            abs_uri,
            graph,
            strict=False,
            deduplicate=False,
            warnings=collected_warnings,
            depth=depth,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)

    truncated = False
    if token_limit is not None:
        char_limit = token_limit * 4
        if len(content) > char_limit:
            content = content[:char_limit]
            truncated = True

    token_estimate = len(content) // 4

    if json_output:
        typer.echo(_json_dumps({
            "uri": abs_uri,
            "depth": depth,
            "token_estimate": token_estimate,
            "truncated": truncated,
            "content": content,
        }, ensure_ascii=False))
    else:
        if truncated:
            typer.echo(f"# [truncated at ~{token_limit} tokens]\n", err=True)
        typer.echo(content, nl=False)


# ---------------------------------------------------------------------------
# pack and init (B-039)
# ---------------------------------------------------------------------------

@app.command()
def pack(
    directory: Path = typer.Argument(..., help="Source directory containing the templates and manifest.yaml."),
    output: Path = typer.Option(..., "--output", "-o", help="Target filename of the zipped template bundle."),
    force: bool = typer.Option(False, "--force", help="Force overwriting the output file."),
) -> None:
    """
    Combines a source directory of markdown templates and schema files into a deterministic, signed .zip package.
    """
    from mdbind.template_packages import pack_template_package, TemplatePackagePackError
    try:
        result = pack_template_package(directory, output, force=force)
        typer.echo(f"Successfully packed {len(result.files)} files into '{result.output}'.")
    except TemplatePackagePackError as exc:
        typer.echo(f"Error packing template package: {exc}", err=True)
        raise typer.Exit(code=1)


def locate_templates_dir() -> Path:
    # 1. Check as package resource / installed data / development (src/mdbind/templates)
    pkg_path = Path(__file__).resolve().parent / "templates"
    if pkg_path.exists() and pkg_path.is_dir():
        return pkg_path
    # 2. Check relative to this file in development (repo root / templates - for backward compatibility)
    dev_path = Path(__file__).resolve().parent.parent.parent / "templates"
    if dev_path.exists() and dev_path.is_dir():
        return dev_path
    # 3. Fallback to site-packages level
    fallback_path = Path(__file__).resolve().parent.parent / "templates"
    if fallback_path.exists() and fallback_path.is_dir():
        return fallback_path
    raise FileNotFoundError("Could not find mdbind templates directory.")


def discover_local_templates() -> list[tuple[str, Path, str]]:
    """Discovers subdirectories containing manifest.yaml inside the templates directory.
    Returns a list of tuples: (template_name, path, description).
    """
    try:
        templates_dir = locate_templates_dir()
    except FileNotFoundError:
        return []

    discovered = []
    import yaml
    for item in sorted(templates_dir.iterdir()):
        if item.is_dir():
            manifest_path = item / "manifest.yaml"
            if manifest_path.exists():
                try:
                    with open(manifest_path, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f) or {}
                    desc = data.get("description", "No description provided.")
                    name = data.get("name", item.name)
                    discovered.append((name, item, desc))
                except Exception:
                    discovered.append((item.name, item, "No description provided."))
    return discovered


@app.command()
def init(
    template: Optional[str] = typer.Option(None, "--template", "-t", help="Path or URL to the template package zip file."),
    root: Optional[Path] = typer.Option(None, "--root", "-r", help="Target root directory to initialize."),
    force: bool = typer.Option(False, "--force", help="Force overwriting existing memory files or config."),
    memory_root: Optional[str] = typer.Option(None, "--memory-root", help="Directory name for project memory files."),
    profile: str = typer.Option("standard", "--profile", help="Template profile to initialize."),
    context_file: Optional[Path] = typer.Option(None, "--context", help="JSON or YAML file containing context variables."),
    var: Optional[list[str]] = typer.Option(None, "--var", help="Pass a context variable in key=value format."),
    checksum: Optional[str] = typer.Option(None, "--checksum", help="Expected SHA256 checksum of the template package zip file."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Disable download caching for web-based templates."),
    hook_placement: Optional[str] = typer.Option(None, "--hook-placement", help="Placement of the rules hook inside entrypoint files (top, bottom, or none)."),
    hook_secret: Optional[str] = typer.Option(None, "--hook-secret", help="Override the generated 5-word secret phrase."),
    lang: Optional[str] = typer.Option(None, "--lang", help="Language for the templates ('en' or 'pt_br')."),
) -> None:
    """
    Initializes a new directory using a signed template zip package.
    """
    from typing import Any
    import yaml
    import sys
    from mdbind.template_packages import (
        init_from_template_package,
        inspect_template_package,
        resolve_template_package_path,
        TemplatePackageError,
    )

    target_root = root.resolve() if root else Path.cwd()
    temp_zip = None

    try:
        if not template:
            if not sys.stdin.isatty():
                typer.echo("Error: --template option is required when running in non-interactive mode.", err=True)
                raise typer.Exit(code=1)

            discovered_templates = discover_local_templates()
            if not discovered_templates:
                typer.echo("Error: No local templates found. Please specify a template package with --template.", err=True)
                raise typer.Exit(code=1)

            typer.echo("\nAvailable Workspace Templates:\n")
            for idx, (name, path, desc) in enumerate(discovered_templates, start=1):
                typer.echo(f"  [{idx}] {path.name} (Package name: {name})")
                typer.echo(f"      Description: {desc}\n")

            while True:
                choice = input(f"Select a template by number (1-{len(discovered_templates)}): ").strip()
                if not choice:
                    continue
                try:
                    choice_idx = int(choice) - 1
                    if 0 <= choice_idx < len(discovered_templates):
                        selected_name, selected_path, _ = discovered_templates[choice_idx]
                        break
                except ValueError:
                    pass
                typer.echo(f"Invalid selection. Please enter a number between 1 and {len(discovered_templates)}.", err=True)

            typer.echo(f"Packing template '{selected_path.name}' under the hood...")
            from tempfile import NamedTemporaryFile
            from mdbind.template_packages import pack_template_package

            temp_zip = Path(NamedTemporaryFile(suffix=".zip", delete=False).name)
            try:
                pack_template_package(selected_path, temp_zip, force=True)
                resolved_template = temp_zip
            except Exception as exc:
                typer.echo(f"Error packing template package: {exc}", err=True)
                raise typer.Exit(code=1)
        else:
            try:
                resolved_template = resolve_template_package_path(
                    template,
                    checksum=checksum,
                    no_cache=no_cache,
                    repo_root=target_root,
                )
            except TemplatePackageError as exc:
                typer.echo(f"Error resolving template package: {exc}", err=True)
                raise typer.Exit(code=1)

        try:
            pkg = inspect_template_package(resolved_template, verify_signature=True)
        except TemplatePackageError as exc:
            typer.echo(f"Error inspecting template: {exc}", err=True)
            raise typer.Exit(code=1)

        # 1. Parse variables from context_file if provided
        context: dict[str, Any] = {}
        if context_file:
            if not context_file.exists():
                typer.echo(f"Error: context file '{context_file}' does not exist.", err=True)
                raise typer.Exit(code=1)
            try:
                content = context_file.read_text(encoding="utf-8")
                if context_file.suffix in (".yaml", ".yml"):
                    context = yaml.safe_load(content) or {}
                else:
                    import json
                    context = json.loads(content) or {}
            except Exception as exc:
                typer.echo(f"Error reading context file: {exc}", err=True)
                raise typer.Exit(code=1)

        # 2. Parse variables from command line
        if var:
            for v in var:
                if "=" not in v:
                    typer.echo(f"Error: context variable must be in key=value format (found '{v}').", err=True)
                    raise typer.Exit(code=1)
                k, val = v.split("=", 1)
                context[k.strip()] = val.strip()

        # 3. Memory root resolution
        actual_memory_root = memory_root
        if not actual_memory_root:
            actual_memory_root = pkg.memory_root
        if not actual_memory_root:
            actual_memory_root = "scrum"

        # 3b. Add memory_root and template_profile to context as well before prompting
        context.setdefault("memory_root", actual_memory_root)
        context.setdefault("template_profile", profile)

        # Prompt user for missing required variables if stdin is a TTY
        for variable in pkg.variables:
            if variable.name not in context:
                if sys.stdin.isatty():
                    prompt_str = f"{variable.prompt}"
                    if variable.default is not None:
                        prompt_str += f" [{variable.default}]"
                    prompt_str += ": "
                    user_val = input(prompt_str).strip()
                    if not user_val and variable.default is not None:
                        context[variable.name] = variable.default
                    elif not user_val and variable.required:
                        typer.echo(f"Error: Variable '{variable.name}' is required.", err=True)
                        raise typer.Exit(code=1)
                    else:
                        context[variable.name] = user_val
                else:
                    if variable.default is not None:
                        context[variable.name] = variable.default
                    elif variable.required:
                        typer.echo(f"Error: Variable '{variable.name}' is required but was not provided.", err=True)
                        raise typer.Exit(code=1)

        # 3c. Resolve language choice (B-049)
        resolved_lang = lang
        if resolved_lang:
            resolved_lang = resolved_lang.lower()
            if resolved_lang not in ("en", "pt_br"):
                typer.echo("Error: Invalid language choice. Supported languages are 'en', 'pt_br'.", err=True)
                raise typer.Exit(code=1)
        else:
            if sys.stdin.isatty():
                while True:
                    lang_choice = input("Select documentation language [en / pt_br] (default: en): ").strip().lower()
                    if not lang_choice:
                        resolved_lang = "en"
                        break
                    if lang_choice in ("en", "pt_br"):
                        resolved_lang = lang_choice
                        break
                    typer.echo("Invalid option. Please enter 'en' or 'pt_br'.", err=True)
            else:
                resolved_lang = "en"

        context["lang"] = resolved_lang
        context["language"] = resolved_lang

        # 4. Resolve interactive rules placement if needed
        resolved_placement = hook_placement
        if resolved_placement is None:
            if sys.stdin.isatty():
                while True:
                    placement_choice = input(
                        "Should mdbind inject a session hook into your agent's instructions?\n"
                        "Choose placement: [top / bottom / none] (default: bottom): "
                    ).strip().lower()
                    if not placement_choice:
                        resolved_placement = "bottom"
                        break
                    if placement_choice in ("top", "bottom", "none"):
                        resolved_placement = placement_choice
                        break
                    typer.echo("Opcao invalida. Digite 'top', 'bottom' ou 'none'.", err=True)
            else:
                resolved_placement = "bottom"

        try:
            result = init_from_template_package(
                resolved_template,
                target_root,
                context,
                force=force,
                memory_root=actual_memory_root,
                template_profile=profile,
                hook_placement=resolved_placement,
                secret_phrase=hook_secret,
                lang=resolved_lang,
            )
            typer.echo(f"Successfully initialized workspace template '{result.package['name']}' ({result.package['version']}).")
            if result.hooked_files:
                typer.echo(f"Hooked agent instruction files: {', '.join(result.hooked_files)}")
                typer.echo(f"Generated secret phrase: '{result.secret_phrase}'")
                typer.echo("IMPORTANT: Restart your agent/LLM session to load the new instructions.")
            typer.echo(f"Configuration file written to '{result.config_file}'.")
        except TemplatePackageError as exc:
            typer.echo(f"Error initializing template package: {exc}", err=True)
            raise typer.Exit(code=1)

    finally:
        if temp_zip and temp_zip.exists():
            try:
                temp_zip.unlink()
            except Exception:
                pass


@app.command("next-id")
def next_id_cmd(
    prefix: str = typer.Option(..., "--prefix", "-p", help="Prefix for the generated ID (e.g. 'B')"),
    pattern: str = typer.Option(..., "--pattern", help="Regex pattern matching target ID sequence, with group 1 capturing the number"),
    root: Path = typer.Option(Path("."), "--root", "-r", help="Root directory of the workspace"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Ignore index cache"),
    json_output: bool = typer.Option(False, "--json", help="Output only the result in JSON format"),
) -> None:
    """
    Computes the next sequential ID by scanning the section URIs and metadata values.
    """
    from mdbind.index import index_repository
    from mdbind.template_packages import compute_next_id

    try:
        graph = index_repository(root, no_cache=no_cache)
        next_id_val = compute_next_id(graph.index.sections.values(), prefix, pattern)
        if json_output:
            import json
            print(json.dumps({"next_id": next_id_val}))
        else:
            print(next_id_val)
    except Exception as exc:
        typer.echo(f"Error computing next ID: {exc}", err=True)
        raise typer.Exit(code=1)


@app.command("validate-template")
def validate_template(
    root: Path = typer.Option(
        Path("."), "--root", "-r",
        help="Root directory of the workspace/template to validate.",
    ),
    json_output: bool = typer.Option(
        False, "--json",
        help="Export validation result as JSON.",
    ),
) -> None:
    """
    Validates a template workspace against the four rules of minimum template conformity.

    Checks:
      Rule 1: CONSTITUTION.md exists at root or memory root.
      Rule 2: All Markdown (.md) files are reachable from CONSTITUTION.md.
      Rule 3: instructions/LLM.md exists and is reachable.
      Rule 4: mdb.md exists and is reachable.

    Exit code: 0 if all rules pass, 1 if any rule fails.
    """
    import os
    import json
    import yaml
    from mdbind.index import index_repository

    repo_root = root.resolve()
    memory_root = None
    config_path = repo_root / ".mdb" / "config.yaml"
    if config_path.exists():
        try:
            config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            memory_root = config.get("memory_root")
        except Exception:
            pass

    # Resolve CONSTITUTION.md path
    constitution_path = None
    if memory_root:
        candidate = repo_root / memory_root / "CONSTITUTION.md"
        if candidate.exists():
            constitution_path = candidate

    if not constitution_path:
        candidate = repo_root / "CONSTITUTION.md"
        if candidate.exists():
            constitution_path = candidate

    if not constitution_path:
        # Check other possible subfolders
        for sub in ("scrum", "docs", "memory", "kanban", "product", "engineering", "minimal"):
            candidate = repo_root / sub / "CONSTITUTION.md"
            if candidate.exists():
                constitution_path = candidate
                memory_root = sub
                break

    errors = []

    # Rule 1
    if not constitution_path:
        errors.append("Rule 1 Fail: CONSTITUTION.md not found in the workspace root or memory root")

    search_dir = repo_root / memory_root if (memory_root and (repo_root / memory_root).is_dir()) else repo_root

    reachable_files = set()
    expected_files = set()

    if constitution_path:
        # Find all target markdown files in the workspace (excluding ignored directories)
        for path in search_dir.rglob("*.md"):
            try:
                rel_parts = path.relative_to(repo_root).parts
            except ValueError:
                continue
            if any(p.startswith(".") or p in ("node_modules", "__pycache__", "venv", "tests") for p in rel_parts):
                continue
            expected_files.add(path.resolve())

        try:
            graph = index_repository(repo_root)
        except Exception as exc:
            errors.append(f"Failed to index repository: {exc}")
            graph = None

        if graph:
            reachable_files = _reachable_files(graph, constitution_path)

            # Rule 2
            unreachable = []
            for f in sorted(expected_files):
                if f.resolve() not in reachable_files:
                    rel_uri = os.path.relpath(f, repo_root) if repo_root else str(f)
                    unreachable.append(rel_uri)
            if unreachable:
                errors.append(f"Rule 2 Fail: Unreachable Markdown files from CONSTITUTION.md: {', '.join(unreachable)}")

    # Rule 3
    llm_path = (search_dir / "instructions" / "LLM.md").resolve()
    if not llm_path.exists():
        errors.append("Rule 3 Fail: instructions/LLM.md does not exist")
    elif llm_path not in reachable_files:
        errors.append("Rule 3 Fail: instructions/LLM.md exists but is not reachable from CONSTITUTION.md")

    # Rule 4
    mdb_path = (search_dir / "mdb.md").resolve()
    if not mdb_path.exists():
        errors.append("Rule 4 Fail: mdb.md does not exist")
    elif mdb_path not in reachable_files:
        errors.append("Rule 4 Fail: mdb.md exists but is not reachable from CONSTITUTION.md")

    compliant = len(errors) == 0

    if json_output:
        typer.echo(json.dumps({"compliant": compliant, "errors": errors}, indent=2, ensure_ascii=False))
    else:
        if compliant:
            typer.echo("Template is 100% compliant with the four rules.")
        else:
            typer.echo("Template conformity check FAILED:", err=True)
            for err in errors:
                typer.echo(f"  - {err}", err=True)

    if not compliant:
        raise typer.Exit(code=1)


@app.command("check-session-hook")
def check_session_hook(
    root: Path = typer.Option(Path("."), "--root", "-r", help="Root directory of the workspace"),
) -> None:
    """
    Verifies that the agent instruction files contain the required MdBind hooks and displays the secret verification phrase.
    """
    import yaml

    target_root = root.resolve()
    config_path = target_root / ".mdb" / "config.yaml"
    if not config_path.exists():
        typer.echo("Error: Workspace not initialized. No .mdb/config.yaml found.", err=True)
        raise typer.Exit(code=1)

    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        typer.echo(f"Error reading configuration file: {exc}", err=True)
        raise typer.Exit(code=1)

    hijack_config = config.get("context_anchoring")
    if hijack_config is None:
        hijack_config = config.get("session_hijack")
    if not hijack_config or not isinstance(hijack_config, dict):
        typer.echo("Error: No context anchoring configuration found in .mdb/config.yaml.", err=True)
        raise typer.Exit(code=1)

    secret_phrase = hijack_config.get("secret_phrase")
    hooked_files = hijack_config.get("hooked_files", [])

    if not secret_phrase:
        typer.echo("Error: No secret phrase configured in .mdb/config.yaml.", err=True)
        raise typer.Exit(code=1)

    if not hooked_files:
        typer.echo("Warning: No hooked files recorded in .mdb/config.yaml.")

    all_ok = True
    for file_rel in hooked_files:
        file_path = target_root / file_rel
        if not file_path.exists():
            typer.echo(f"FAIL: Hooked file '{file_rel}' does not exist.", err=True)
            all_ok = False
            continue

        content = file_path.read_text(encoding="utf-8")
        if "<!-- mdbind-session-hook-start -->" not in content or "<!-- mdbind-session-hook-end -->" not in content:
            typer.echo(f"FAIL: Hooked file '{file_rel}' exists but is missing the mdbind session hook boundary markers.", err=True)
            all_ok = False
            continue

        if "@include" not in content or "CONSTITUTION.md" not in content:
            typer.echo(f"FAIL: Hooked file '{file_rel}' exists but is missing the @include pointing to CONSTITUTION.md.", err=True)
            all_ok = False
            continue

        typer.echo(f"OK: Hook in '{file_rel}' is active and valid.")

    typer.echo("\n--- Session Hook Details ---")
    typer.echo(f"Secret Verification Phrase: '{secret_phrase}'")
    typer.echo("To verify agent awareness, type the secret phrase into your active AI agent session.")
    typer.echo("The agent is expected to respond confirming alignment with the referenced Constitution.")

    if not all_ok:
        raise typer.Exit(code=1)


@session_hook_app.command("inject")
def session_hook_inject(
    root: Path = typer.Option(Path("."), "--root", "-r", help="Root directory of the workspace"),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Custom path to the file to hook (e.g. .cursorrules)."),
    placement: Optional[str] = typer.Option(None, "--placement", "-p", help="Placement of the rules hook inside entrypoint files (top or bottom)."),
    secret: Optional[str] = typer.Option(None, "--secret", "-s", help="Override the generated 5-word secret phrase."),
) -> None:
    """
    Injects or updates the MdBind session rules hook in development entrypoints.
    """
    import yaml
    import sys
    from mdbind.template_packages import (
        inject_session_hooks,
        generate_secret_phrase,
    )

    target_root = root.resolve()
    config_path = target_root / ".mdb" / "config.yaml"
    if not config_path.exists():
        typer.echo("Error: Workspace not initialized. No .mdb/config.yaml found.", err=True)
        raise typer.Exit(code=1)

    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        typer.echo(f"Error reading configuration file: {exc}", err=True)
        raise typer.Exit(code=1)

    hijack_config = config.get("context_anchoring")
    if hijack_config is None:
        hijack_config = config.get("session_hijack")
    if not isinstance(hijack_config, dict):
        hijack_config = {}
    config["context_anchoring"] = hijack_config
    config.pop("session_hijack", None)

    secret_phrase = secret or hijack_config.get("secret_phrase")
    if not secret_phrase:
        secret_phrase = generate_secret_phrase()
    else:
        if len(secret_phrase.strip().split()) != 5:
            typer.echo("Error: The secret phrase must consist of exactly 5 words.", err=True)
            raise typer.Exit(code=1)

    resolved_placement = placement
    if resolved_placement is None:
        if sys.stdin.isatty():
            while True:
                choice = input("Where do you want to place the hook in the agent instructions? (top/bottom) [bottom]: ").strip().lower()
                if not choice:
                    resolved_placement = "bottom"
                    break
                if choice in ("top", "bottom"):
                    resolved_placement = choice
                    break
                typer.echo("Invalid option. Please enter 'top' or 'bottom'.", err=True)
        else:
            resolved_placement = "bottom"

    if resolved_placement not in ("top", "bottom"):
        typer.echo("Error: Placement must be 'top' or 'bottom'.", err=True)
        raise typer.Exit(code=1)

    custom_files = [target_root / file] if file else None
    memory_root = config.get("memory_root", "scrum")

    try:
        hooked_files = inject_session_hooks(
            target_root=target_root,
            placement=resolved_placement,
            secret_phrase=secret_phrase,
            memory_root=memory_root,
            custom_files=custom_files,
        )
    except Exception as exc:
        typer.echo(f"Error injecting session hooks: {exc}", err=True)
        raise typer.Exit(code=1)

    hijack_config["secret_phrase"] = secret_phrase
    
    current_hooked = list(hijack_config.get("hooked_files", []))
    for hf in hooked_files:
        if hf not in current_hooked:
            current_hooked.append(hf)
    hijack_config["hooked_files"] = current_hooked

    try:
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    except Exception as exc:
        typer.echo(f"Error saving configuration: {exc}", err=True)
        raise typer.Exit(code=1)

    typer.echo("Success: Session hooks injected/updated successfully.")
    for hf in hooked_files:
        typer.echo(f"  - Injected: {hf}")
    typer.echo(f"Secret phrase: '{secret_phrase}'")
    typer.echo("Please restart your AI agent/IDE session to load the updated instructions.")


@session_hook_app.command("remove")
def session_hook_remove(
    root: Path = typer.Option(Path("."), "--root", "-r", help="Root directory of the workspace"),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Custom path to the file to remove the hook from."),
) -> None:
    """
    Removes the MdBind session rules hook from development entrypoints.
    """
    import yaml
    from mdbind.template_packages import remove_session_hooks

    target_root = root.resolve()
    config_path = target_root / ".mdb" / "config.yaml"
    if not config_path.exists():
        typer.echo("Error: Workspace not initialized. No .mdb/config.yaml found.", err=True)
        raise typer.Exit(code=1)

    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        typer.echo(f"Error reading configuration file: {exc}", err=True)
        raise typer.Exit(code=1)

    hijack_config = config.get("context_anchoring")
    if hijack_config is None:
        hijack_config = config.get("session_hijack")
    if not isinstance(hijack_config, dict):
        hijack_config = {}
    config["context_anchoring"] = hijack_config
    config.pop("session_hijack", None)

    if file:
        files_to_remove = [target_root / file]
    else:
        configured_files = hijack_config.get("hooked_files", [])
        if not configured_files:
            targets = [
                target_root / "AGENTS.md",
                target_root / ".github" / "copilot-instructions.md"
            ]
            files_to_remove = [t for t in targets if t.exists()]
        else:
            files_to_remove = [target_root / Path(f) for f in configured_files]

    if not files_to_remove:
        typer.echo("No potential hooked files found or configured to clean.")
        return

    try:
        removed_files = remove_session_hooks(target_root, files_to_remove)
    except Exception as exc:
        typer.echo(f"Error removing session hooks: {exc}", err=True)
        raise typer.Exit(code=1)

    if "hooked_files" in hijack_config:
        current_hooked = list(hijack_config["hooked_files"])
        for rf in removed_files:
            if rf in current_hooked:
                current_hooked.remove(rf)
        hijack_config["hooked_files"] = current_hooked

    try:
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    except Exception as exc:
        typer.echo(f"Error saving configuration: {exc}", err=True)
        raise typer.Exit(code=1)

    if removed_files:
        typer.echo("Success: Session hooks removed successfully.")
        for rf in removed_files:
            typer.echo(f"  - Cleaned: {rf}")
    else:
        typer.echo("No active MdBind session hooks were found to remove in the targeted files.")


# ---------------------------------------------------------------------------
# mdb remote (B-067): the Memory Server that the read commands use
# ---------------------------------------------------------------------------

@client_app.command("add")
def client_add(
    url: str = typer.Argument(..., help="Address of the server, such as https://memory.example.com"),
    project: str = typer.Option(..., "--project", help="Project ID on the server."),
    new_token: bool = typer.Option(False, "--new-token", help="Ask for the token even when one is stored."),
):
    """Read from a Memory Server in this repository: writes .mdb/remote.yaml after checking the server.

    A token, when the server needs one, is asked at a prompt or read from standard input.
    """

    from mdbind import remote_client as rc

    with _server_errors():
        remote = rc.Remote.create(url, project)
        client = rc.Client(remote.address)
        asked = False
        if client.health()["mode"] == "team":
            if not remote.address.protects_tokens:
                raise rc.RemoteError("this server needs a token, which is not sent over plain HTTP; use https://")
            client.token = None if new_token else rc.load_token(remote.address)
            if client.token is None:
                client.token, asked = _ask_token(remote.address.url), True
        try:
            projects = client.projects()
        except rc.RemoteError as exc:
            if asked or exc.kind not in ("unauthorized", "forbidden"):
                raise
            typer.echo("The server refused the stored token.", err=True)
            client.token, asked = _ask_token(remote.address.url), True
            projects = client.projects()
        if project not in projects:
            raise rc.RemoteError(f"the server has no project '{project}'. Nothing was saved")
        if asked:
            typer.echo(f"Token stored in {rc.save_token(remote.address, client.token)}")
        path = rc.config_to_write()
        try:
            rc.save_config(path, remote)
        except OSError as exc:
            raise rc.RemoteError(f"cannot write {path}: {exc.strerror}") from None
    typer.echo(f"Connected to project '{project}' of {remote.address.url}")
    typer.echo(f"Written: {path} (no secret in it: commit it)")


def _ask_token(url: str) -> str:
    from mdbind.remote_client import check_token

    if sys.stdin.isatty():
        return check_token(typer.prompt(f"Token for {url}", hide_input=True, err=True).strip())
    return check_token(sys.stdin.readline().strip())


@client_app.command("show")
def client_show(json_output: bool = typer.Option(False, "--json", help="Output as JSON.")):
    """Show the Memory Server of this repository and check that it can be read."""

    from mdbind import remote_client as rc

    with _server_errors():
        path = rc.find_config()
        if path is None:
            raise rc.RemoteError("no Memory Server configured here; mdb reads local files (see 'mdb remote add')")
        remote = rc.load_config(path)
        status = {
            "url": remote.address.url, "project": remote.project, "config": str(path),
            "token_stored": False, "mode": None, "schema_version": None, "error": None,
        }
        try:
            client = rc.Client(remote.address, rc.load_token(remote.address))
            status["token_stored"] = client.token is not None
            health = client.health()
            status["mode"], status["schema_version"] = health["mode"], health["schema_version"]
            if remote.project not in client.projects():
                raise rc.RemoteError(f"the server has no project '{remote.project}'")
        except rc.RemoteError as exc:
            status["error"] = str(exc)
    if json_output:
        typer.echo(_json_dumps(status, indent=2))
    else:
        typer.echo(f"server:  {status['url']}" + (f" ({status['mode']} mode)" if status["mode"] else ""))
        typer.echo(f"project: {status['project']}")
        typer.echo(f"config:  {status['config']}")
        typer.echo(f"token:   {'stored' if status['token_stored'] else 'none'}")
        typer.echo(f"state:   {'error: ' + status['error'] if status['error'] else 'ok'}")
    if status["error"]:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Memory Server (B-065): mdb serve, mdb serve token, mdb index
# Server modules are imported lazily so the 1.x CLI never loads Starlette.
# ---------------------------------------------------------------------------

serve_app = typer.Typer(
    help="Run the Memory Server (needs the 'mdbind\\[server]' extra) and manage its tokens.",
    invoke_without_command=True,
)
app.add_typer(serve_app, name="serve")
token_app = typer.Typer(help="Manage team-mode API tokens (stored hashed in DATA/tokens.yaml).")
serve_app.add_typer(token_app, name="token")
remote_app = typer.Typer(
    help="Publish project memories to remote Git repositories. (To connect mdb to a server: mdb remote.)"
)
serve_app.add_typer(remote_app, name="remote")
index_app = typer.Typer(help="Inspect and rebuild the disposable SQLite projection of a project.")
app.add_typer(index_app, name="index")

_DATA_OPTION = typer.Option(..., "--data", help="Server data directory (projects, tokens, projections).")


@serve_app.callback()
def serve(
    ctx: typer.Context,
    data: Optional[Path] = typer.Option(None, "--data", help="Server data directory."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address."),
    port: int = typer.Option(8765, "--port", help="Bind port."),
    team: bool = typer.Option(False, "--team", help="Team mode: require a bearer token on every request."),
    identity: Optional[str] = typer.Option(
        None, "--identity", help="Local-mode default author 'Name <email>'."
    ),
    max_body: int = typer.Option(1024 * 1024, "--max-body", help="Maximum JSON body size in bytes."),
    public_url: Optional[str] = typer.Option(
        None, "--public-url", help="External address of the server behind a proxy, used in download links."
    ),
):
    """Start the Memory Server: HTTP/JSON API under /v1."""

    if ctx.invoked_subcommand is not None:
        return
    if data is None:
        typer.echo("Error: --data DIR is required", err=True)
        raise typer.Exit(code=2)
    try:
        from mdbind.platform.server import (
            DEFAULT_MAX_BODY,
            MemoryServer,
            ServerConfig,
            ServerConfigError,
            check_config,
            parse_identity,
        )
    except ImportError as exc:
        typer.echo(f"Error: the server needs extra dependencies: pip install 'mdbind[server]' ({exc})", err=True)
        raise typer.Exit(code=1)
    import uvicorn

    kwargs = {}
    if identity:
        try:
            kwargs["identity"] = parse_identity(identity)
        except ValueError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=2)
    config = ServerConfig(
        data_dir=data.resolve(), host=host, port=port, team=team,
        max_body=max_body or DEFAULT_MAX_BODY, public_url=public_url, **kwargs,
    )
    config.data_dir.mkdir(parents=True, exist_ok=True)
    server = MemoryServer(config)
    try:
        check_config(config, server.tokens)
    except ServerConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(
        f"mdb serve: {config.mode} mode on http://{host}:{port} (data: {config.data_dir})", err=True
    )
    uvicorn.run(
        server.app, host=host, port=port, log_level="info",
        timeout_graceful_shutdown=10, server_header=False,
    )


@token_app.command("create")
def token_create(
    data: Path = _DATA_OPTION,
    name: str = typer.Option(..., "--name", help="Token owner name (commit author)."),
    email: str = typer.Option(..., "--email", help="Token owner email (commit author)."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Create a token. The raw token is printed only once."""

    from mdbind.platform.tokens import TokenStore

    try:
        record, raw = TokenStore(data).create(name, email)
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2)
    if json_output:
        typer.echo(_json_dumps({**record.public_dict(), "token": raw}, indent=2))
        return
    typer.echo(f"Token {record.id} for {record.name} <{record.email}>")
    typer.echo(raw)
    typer.echo("Store it now: it cannot be shown again.", err=True)


@token_app.command("list")
def token_list(
    data: Path = _DATA_OPTION,
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """List tokens (never shows token values or hashes)."""

    from mdbind.platform.tokens import TokenStore

    records = [r.public_dict() for r in TokenStore(data).list()]
    if json_output:
        typer.echo(_json_dumps({"tokens": records}, indent=2))
        return
    if not records:
        typer.echo("No tokens.")
    for r in records:
        state = "revoked" if r["revoked"] else "active"
        typer.echo(f"{r['id']}  {state:<7}  {r['name']} <{r['email']}>  {r['created']}")


@token_app.command("revoke")
def token_revoke(
    token_id: str = typer.Argument(..., help="Token ID (tok-xxxxxxxx)."),
    data: Path = _DATA_OPTION,
):
    """Revoke a token. A running server stops accepting it immediately."""

    from mdbind.platform.tokens import TokenStore

    try:
        record = TokenStore(data).revoke(token_id)
    except KeyError as exc:
        typer.echo(f"Error: {exc.args[0]}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Revoked {record.id} ({record.name} <{record.email}>)")


_REMOTE_PROJECT = typer.Option(..., "--project", help="Project ID.")
_REMOTE_URL = typer.Option(..., "--url", help="https://host/repo.git, ssh://git@host/repo.git or git@host:repo.git.")
_REMOTE_BRANCH = typer.Option("main", "--branch", help="Remote branch.")
_REMOTE_KEY = typer.Option(None, "--ssh-key", help="Private SSH key file.")
_REMOTE_HOSTS = typer.Option(None, "--known-hosts", help="SSH known_hosts file (default: the one of the user).")
_REMOTE_TOKEN_FILE = typer.Option(None, "--token-file", help="File with the HTTPS token (mode 600).")
_REMOTE_TOKEN_ENV = typer.Option(None, "--token-env", help="Environment variable of the server with the HTTPS token.")
_REMOTE_USER = typer.Option(None, "--username", help="HTTPS user name, when the provider needs a specific one.")


def _remote_config(url, branch, ssh_key, known_hosts, token_file, token_env, username):
    from mdbind.platform.remote import RemoteConfig

    def absolute(path):
        return str(path.expanduser().absolute()) if path else None

    config = RemoteConfig(url, branch, absolute(ssh_key), absolute(known_hosts), absolute(token_file), token_env, username)
    config.validate()
    return config


def _echo_sync_status(status: dict) -> None:
    typer.echo(f"state:   {status['state']}")
    if not status["configured"]:
        return
    typer.echo(f"remote:  {status['url']} ({status['branch']})")
    typer.echo(f"head:    {status['head']}")
    typer.echo(f"remote commit: {status['remote_commit'] or '-'}")
    if status["pending_commits"]:
        typer.echo(f"pending: {status['pending_commits']} commit(s)")
    if status["checked_at"]:
        typer.echo(f"checked: {status['checked_at']}")
    if status["error"]:
        typer.echo(f"error:   {status['error']}")


@remote_app.command("set")
def remote_set(
    data: Path = _DATA_OPTION, project: str = _REMOTE_PROJECT, url: str = _REMOTE_URL,
    branch: str = _REMOTE_BRANCH, ssh_key: Optional[Path] = _REMOTE_KEY,
    known_hosts: Optional[Path] = _REMOTE_HOSTS, token_file: Optional[Path] = _REMOTE_TOKEN_FILE,
    token_env: Optional[str] = _REMOTE_TOKEN_ENV, username: Optional[str] = _REMOTE_USER,
    check: bool = typer.Option(True, "--check/--no-check", help="Contact the remote before saving."),
):
    """Publish a project memory to a dedicated Git repository. A running server applies it in seconds."""

    from mdbind.platform.git import NotFoundError
    from mdbind.platform.remote import Remote, RemoteError, RemoteStore
    from mdbind.platform.store import MAIN_REF, MemoryStore

    try:
        config = _remote_config(url, branch, ssh_key, known_hosts, token_file, token_env, username)
        repo = MemoryStore(data.resolve()).open_project(project)
        if check:
            found = Remote(config).head()
            if found and not repo.is_ancestor(found, repo.resolve_commit(MAIN_REF)):
                raise ValueError(
                    f"the remote branch already has other content (commit {found}); use an empty repository, "
                    "or 'mdb serve remote clone' to create a project from it"
                )
        RemoteStore(data.resolve()).set(project, config)
    except (NotFoundError, RemoteError, ValueError) as exc:
        typer.echo(f"Error: {exc}. Nothing was saved.", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Remote of '{project}' set to {url} ({branch}). The running server pushes in the background.")


@remote_app.command("status")
def remote_status(
    data: Path = _DATA_OPTION, project: str = _REMOTE_PROJECT,
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Show the synchronization state (last known; does not contact the remote)."""

    from mdbind.platform.git import NotFoundError
    from mdbind.platform.remote import sync_status
    from mdbind.platform.store import MemoryStore

    try:
        status = sync_status(MemoryStore(data.resolve()), project)
    except (NotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    if json_output:
        typer.echo(_json_dumps(status, indent=2))
    else:
        _echo_sync_status(status)


@remote_app.command("remove")
def remote_remove(data: Path = _DATA_OPTION, project: str = _REMOTE_PROJECT):
    """Stop publishing a project. The memory and the remote repository are kept."""

    from mdbind.platform.remote import RemoteStore

    try:
        found = RemoteStore(data.resolve()).remove(project)
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Remote of '{project}' removed." if found else f"'{project}' has no remote.")


@remote_app.command("clone")
def remote_clone(
    data: Path = _DATA_OPTION, project: str = typer.Option(..., "--project", help="New project ID."),
    url: str = _REMOTE_URL, branch: str = _REMOTE_BRANCH, ssh_key: Optional[Path] = _REMOTE_KEY,
    known_hosts: Optional[Path] = _REMOTE_HOSTS, token_file: Optional[Path] = _REMOTE_TOKEN_FILE,
    token_env: Optional[str] = _REMOTE_TOKEN_ENV, username: Optional[str] = _REMOTE_USER,
):
    """Create a project from the remote repository of an existing memory."""

    from mdbind.platform.migration import MigrationError, clone_memory
    from mdbind.platform.remote import RemoteError

    try:
        config = _remote_config(url, branch, ssh_key, known_hosts, token_file, token_env, username)
        report = clone_memory(data.resolve(), project, config)
    except (MigrationError, RemoteError, ValueError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Created project '{project}' with {report['commits']} commit(s), head {report['head']}")


def _projection_for(data: Path, project: str):
    from mdbind.platform.git import NotFoundError
    from mdbind.platform.projection_sqlite import ProjectionRegistry
    from mdbind.platform.store import MemoryStore

    try:
        repo = MemoryStore(data).open_project(project)
    except (NotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    return ProjectionRegistry(data / "projections").for_project(project, repo)


def _echo_projection_status(status: dict, json_output: bool) -> None:
    if json_output:
        typer.echo(_json_dumps(status, indent=2))
        return
    typer.echo(f"project:   {status['project']}")
    typer.echo(f"file:      {status['path']}")
    typer.echo(f"available: {status['available']}  up to date: {status['up_to_date']}")
    typer.echo(f"commit:    {status['commit']}")
    typer.echo(f"head:      {status['head']}")
    typer.echo(f"artifacts: {status['artifacts']}  sections: {status['sections']}")
    for line in status["diagnostics"]:
        typer.echo(f"- {line}")


@index_app.command("rebuild")
def index_rebuild(
    data: Path = _DATA_OPTION,
    project: str = typer.Option(..., "--project", help="Project ID."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Rebuild the projection of a project from Git (head of main)."""

    projection = _projection_for(data, project)
    projection.rebuild()
    _echo_projection_status(projection.status_dict(), json_output)


@index_app.command("status")
def index_status(
    data: Path = _DATA_OPTION,
    project: str = typer.Option(..., "--project", help="Project ID."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Show which commit the projection was built from, compared with head."""

    _echo_projection_status(_projection_for(data, project).status_dict(), json_output)


# ---------------------------------------------------------------------------
# Memory Server migration (B-069): mdb import, mdb export
# Admin commands on the data directory, like `mdb index`. The remote client
# (`mdb import` over HTTP) arrives with B-067.
# ---------------------------------------------------------------------------


@app.command("import")
def import_cmd(
    data: Path = _DATA_OPTION,
    project: str = typer.Option(..., "--project", help="New project ID."),
    source: Path = typer.Option(..., "--source", help="Source Git repository (working tree or bare)."),
    path: str = typer.Option(..., "--path", help="Directory of the source repository holding the memory, e.g. scrum."),
    layout: Optional[Path] = typer.Option(None, "--layout", help="YAML layout file (.mdb/memory.yaml) for the project."),
    ref: str = typer.Option("HEAD", "--ref", help="Source ref whose first-parent history is replayed."),
    repo_name: Optional[str] = typer.Option(None, "--repo-name", help="Repository name used in Code-Ref trailers (default: source directory name)."),
    identity: str = typer.Option("MdBind Import <mdb@localhost>", "--identity", help="Author 'Name <email>' of the final layout commit."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON (includes the commit mapping)."),
):
    """Import a directory of a Git repository, with its history, as a new project memory."""

    import yaml

    from mdbind.platform.auth import parse_identity
    from mdbind.platform.migration import MigrationError, import_memory

    try:
        importer = parse_identity(identity)
        layout_data = None
        if layout is not None:
            layout_data = yaml.safe_load(layout.read_text(encoding="utf-8")) or {}
            if not isinstance(layout_data.get("artifact_types"), dict):
                raise ValueError("--layout must define 'artifact_types'")
        report = import_memory(
            data.resolve(), project, source, path, importer,
            layout=layout_data, ref=ref, repo_name=repo_name,
        )
    except (MigrationError, ValueError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    for warning in report.warnings:
        typer.echo(f"Warning: {warning}", err=True)
    if json_output:
        typer.echo(_json_dumps(report.to_dict(), indent=2))
        return
    typer.echo(f"Imported {len(report.commits)} commit(s) of {report.repo_name}:{report.path} into project '{project}'")
    typer.echo(f"head: {report.head}")
    if report.layout_commit:
        typer.echo(f"layout commit: {report.layout_commit}")


@app.command("export")
def export_cmd(
    data: Path = _DATA_OPTION,
    project: str = typer.Option(..., "--project", help="Project ID."),
    out: Path = typer.Option(..., "--out", help="Output directory (must be empty or absent)."),
    at: Optional[str] = typer.Option(None, "--at", help="Memory commit or ref (default: head of main)."),
    include_meta: bool = typer.Option(False, "--include-meta", help="Also write the .mdb/ layout and counters."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Write the memory files of a project (head or --at) back to a directory."""

    from mdbind.platform.migration import MigrationError, export_memory

    try:
        report = export_memory(data.resolve(), project, out, at=at, include_meta=include_meta)
    except (MigrationError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    if json_output:
        typer.echo(_json_dumps(report.to_dict(), indent=2))
        return
    typer.echo(f"Exported {len(report.files)} file(s) of '{project}' at {report.commit} to {report.out}")
