"""
CLI for mdbind — main entrypoint.

Commands:
  get <URI>     Extract a section with documentary fidelity (raw lines)
  tree <URI>    Display visual hierarchy of dependencies
  compose <URI> Materialize unified document (B-007)
"""
from __future__ import annotations

import contextlib
import logging
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Callable, Optional

import typer

from mdbind.parser import ParseError, parse_file, section_lines

app = typer.Typer(
    name="mdb",
    help="MdBind — Shared project memory for people and AI agents, in plain Markdown and Git.",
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
file_app = typer.Typer(help="Read and change the files of the memory on the Memory Server.")
app.add_typer(file_app, name="file")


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
    MdBind — Shared project memory for people and AI agents, in plain Markdown and Git.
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


def _reading(server):
    """Context of a command that reads from the server or from local files (``server`` is ``None``)."""

    return _server_errors() if server is not None else contextlib.nullcontext()


def _local_graph(uri: str, root: Optional[Path]):
    """Graph of the local files and absolute URI of an existing section."""

    from mdbind.index import index_repository

    file_path, _, abs_uri = _resolve_section_file(uri)
    try:
        graph = index_repository(root.resolve() if root else file_path.parent)
    except ParseError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    if abs_uri not in graph.index.sections:
        typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
        raise typer.Exit(code=1)
    return graph, abs_uri


def _require_root(ctx: typer.Context, root: Optional[Path]) -> None:
    """Error of a missing ``--root``, which is optional only when a Memory Server is configured."""

    if root is None:
        param = next(p for p in ctx.command.params if p.name == "root")
        raise _missing_parameter()(ctx=ctx, param=param)


def _missing_parameter() -> type:
    # typer has its own copy of click in recent versions: take the class next to the one it exports.
    return sys.modules[typer.BadParameter.__module__].MissingParameter


def _declared_artifacts(memory: Path) -> list[Path]:
    """Artifact files of the types that the template declares in ``.mdb/memory.yaml`` (B-070)."""

    import yaml

    from mdbind.platform.identity import artifact_file_pattern

    try:
        types = yaml.safe_load((memory / ".mdb" / "memory.yaml").read_text(encoding="utf-8"))["artifact_types"]
        rules = [(memory / cfg["directory"].strip("/"), artifact_file_pattern(name)) for name, cfg in types.items()]
        return [p for folder, pattern in rules if folder.is_dir() for p in folder.iterdir() if pattern.fullmatch(p.name)]
    except Exception:  # noqa: BLE001 - no layout, or one that declares nothing usable
        return []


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
    check_schemas: Callable[..., list[dict]] | None = None,
) -> tuple[list[dict], list[dict], dict]:
    """Errors, warnings, and summary of ``graph``.

    ``extra_roots``: files that need no link from the constitution. The Memory
    Server uses it for artifacts (B-081). Those that the layout of the memory
    declares, in ``.mdb/memory.yaml``, never need one.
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
    if check_schemas is not None:
        errors.extend(check_schemas(graph.index.sections.values()))
    else:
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

            reachable_files = _reachable_files(
                graph, constitution_path, [*extra_roots, *_declared_artifacts(search_dir)]
            )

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
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            payload = server.compose(uri, depth, strict=strict, deduplicate=deduplicate)
        abs_uri, result, collected_warnings = payload["uri"], payload["content"], payload["warnings"]
    else:
        from mdbind.composer import compose as do_compose
        from mdbind.index import index_repository

        file_path, _, abs_uri = _resolve_section_file(uri)

        if not file_path.exists():
            typer.echo(f"Error: file not found: '{file_path}'", err=True)
            raise typer.Exit(code=1)

        repo_root = root.resolve() if root else file_path.parent

        try:
            graph = index_repository(repo_root)
        except ParseError as exc:
            typer.echo(f"Parse error: {exc}", err=True)
            raise typer.Exit(code=1)

        if abs_uri not in graph.index.sections:
            typer.echo(f"Error: URI '{abs_uri}' not found in the index.", err=True)
            raise typer.Exit(code=1)

        collected_warnings = []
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

@app.command()
def search(
    ctx: typer.Context,
    predicate: str = typer.Argument(..., help="Predicate: key=value, key~=value, or tag:value"),
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (required without a Memory Server).",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Searches sections by metadata predicate. Supports key=value, key~=value, tag:value.
    """
    server = _server_memory(root)
    if server is not None:
        with _server_errors():
            results = server.read(
                "memory.query", expression=predicate, single_predicate=True, dates="text")["results"]
    else:
        _require_root(ctx, root)
        from mdbind.graph_queries import query_results, search_matcher
        from mdbind.index import index_repository

        try:
            graph = index_repository(root.resolve())
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)
        results = query_results(graph, search_matcher(predicate))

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
    server = _server_memory(root)
    with _reading(server):
        if server is not None:
            payload = server.neighbors(uri, depth)
        else:
            from mdbind.graph_queries import neighbors_payload

            graph, abs_uri = _local_graph(uri, root)
            payload = neighbors_payload(graph, abs_uri, depth=depth)

        if json_output:
            output = _json_dumps(payload, indent=2)
        elif not payload["neighbors"]:
            output = f"No neighbors found within depth {depth}."
        else:
            output = "\n".join(f"  [d={n['distance']} {n['direction']}] {n['uri']}" for n in payload["neighbors"])
    typer.echo(output)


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
    server = _server_memory(root)
    with _reading(server):
        if server is not None:
            payload = server.explain(uri_a, uri_b)
        else:
            from mdbind.graph_queries import explain_payload
            from mdbind.index import index_repository

            file_path_a, _, abs_a = _resolve_section_file(uri_a)
            try:
                graph = index_repository(root.resolve() if root else file_path_a.parent)
            except ParseError as exc:
                typer.echo(f"Error: {exc}", err=True)
                raise typer.Exit(code=1)

            _, _, abs_b = _resolve_section_file(uri_b)
            for u, label in [(abs_a, "source"), (abs_b, "target")]:
                if u not in graph.index.sections:
                    typer.echo(f"Error: {label} URI '{u}' not found in index.", err=True)
                    raise typer.Exit(code=1)
            payload = explain_payload(graph, abs_a, abs_b)

        paths = payload["paths"]
        if json_output:
            output = _json_dumps(payload, indent=2)
        elif not paths:
            output = f"No paths found from '{payload['from']}' to '{payload['to']}'."
        else:
            output = "\n".join([f"Found {len(paths)} path(s):", *(
                f"  Path {i}: " + " → ".join(step["uri"] for step in path) for i, path in enumerate(paths, 1)
            )])
    typer.echo(output)


# ---------------------------------------------------------------------------
# diff (B-022)
# ---------------------------------------------------------------------------

@app.command()
def diff(
    ctx: typer.Context,
    root: Optional[Path] = typer.Option(
        None, "--root", "-r",
        help="Repository root directory (required without a Memory Server).",
    ),
    since: str = typer.Option(
        "HEAD~1", "--since",
        help="Git ref to compare against (default: HEAD~1). On a Memory Server: a commit of the memory, not of the code.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    """
    Computes structural diff of the graph against a historical git ref.
    """
    server = _server_memory(root)
    with _reading(server):
        if server is not None:
            result = server.diff(since)
        else:
            _require_root(ctx, root)
            result = _local_diff(root.resolve(), since)

        if json_output:
            output = _json_dumps(result, indent=2)
        else:
            added, removed = result["added_sections"], result["removed_sections"]
            new_edges, old_edges = result["added_edges"], result["removed_edges"]
            output = "\n".join([
                f"Diff against '{since}':",
                f"  +{len(added)} sections, -{len(removed)} sections",
                f"  +{len(new_edges)} edges, -{len(old_edges)} edges",
                *(f"  + [section] {s['uri']}" for s in added),
                *(f"  - [section] {s['uri']}" for s in removed),
                *(f"  + [edge] {e['from']} → {e['to']}" for e in new_edges),
                *(f"  - [edge] {e['from']} → {e['to']}" for e in old_edges),
            ])
    typer.echo(output)


def _local_diff(repo_root: Path, since: str) -> dict:
    import subprocess
    from mdbind.graph_queries import diff_payload, old_sections
    from mdbind.index import index_repository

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

    before = []
    for rel_path in md_files_at_ref:
        try:
            content = subprocess.check_output(
                ["git", "show", f"{since}:{rel_path}"],
                cwd=git_root,
                stderr=subprocess.DEVNULL,
            ).decode(errors="replace")
        except subprocess.CalledProcessError:
            continue
        before += old_sections(content, str(Path(git_root) / rel_path))

    return diff_payload(current_graph, before, since)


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
    else:
        _require_root(ctx, root)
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
    server = _server_memory(root)
    if server is not None:
        # a negative budget cuts from the end, as in Python: it needs the whole text
        cut = {"max_chars": min(token_limit * 4, 10**9)} if token_limit is not None and token_limit >= 0 else {}
        with _server_errors():
            payload = server.compose(uri, depth, **cut)
        abs_uri, content = payload["uri"], payload["content"]
        truncated = payload["truncated"]
    else:
        from mdbind.composer import compose as do_compose
        from mdbind.index import index_repository

        file_path, _, abs_uri = _resolve_section_file(uri)
        repo_root = root.resolve() if root else file_path.parent

        if not file_path.exists():
            typer.echo(f"Error: file not found: '{file_path}'", err=True)
            raise typer.Exit(code=1)

        try:
            graph = index_repository(repo_root)
        except ParseError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)

        if abs_uri not in graph.index.sections:
            typer.echo(f"Error: URI '{abs_uri}' not found in index.", err=True)
            raise typer.Exit(code=1)

        try:
            content = do_compose(abs_uri, graph, depth=depth)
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


def _ask_constitution(contract, lang: str) -> dict:
    """Ask in the terminal for each definition of the constitution. An empty answer leaves it for later."""

    from mdbind import constitution as law

    said = {
        "en": ("Constitution of the project. Leave an answer empty to define it later.", "{n} of {all} definitions left",
               "Number", "Which project does it come from?", "One article in each line; an empty line ends.", "optional",
               "Which articles never change? Numbers separated by commas", "Which articles change easily? Numbers separated by commas",
               "Nothing can be corrected later, not even a typing error. Type 'immutable' to confirm"),
        "pt_br": ("Constituição do projeto. Deixe a resposta vazia para definir depois.", "faltam {n} de {all} definições",
                  "Número", "De qual projeto ela vem?", "Um artigo em cada linha; uma linha vazia termina.", "opcional",
                  "Quais artigos nunca mudam? Números separados por vírgula", "Quais artigos mudam facilmente? Números separados por vírgula",
                  "Nada poderá ser corrigido depois, nem um erro de digitação. Digite 'imutável' para confirmar"),
    }[lang]
    values: dict = {"choices": {}, "articles": {}}
    typer.echo(f"\n{said[0]}")

    def progress() -> None:
        typer.echo(f"\n({said[1].format(n=len(law.missing(contract, values)), all=law.total(contract))})")

    def choose(name: str) -> None:
        progress()
        choice = law.CHOICES[name]
        typer.echo(choice["ask"][lang])
        options = list(choice["options"])
        for number, key in enumerate(options, 1):
            word, meaning = choice["options"][key][lang]
            typer.echo(f"  [{number}] {word}: {meaning}")
        while answer := input(f"{said[2]}: ").strip():
            if answer.isdecimal() and 1 <= int(answer) <= len(options):
                values["choices"][name] = options[int(answer) - 1]
                return

    def write(placeholder) -> None:
        progress()
        typer.echo(placeholder.description[lang] + ("" if placeholder.required else f" ({said[5]})"))
        typer.echo(said[4])
        rows: list = []
        while line := input("> ").strip():
            if problem := law.text_problem(line):
                typer.echo(problem, err=True)
            else:
                rows.append({"text": line})
        if rows:
            values["articles"][placeholder.id] = rows

    def mark(question: str, change: str) -> None:
        rows = [a for p in contract.placeholders for a in values["articles"].get(p.id, [])]
        for number, article in enumerate(rows, 1):
            typer.echo(f"  [{number}] {article['text']}")
        while answer := input(f"{question}: ").strip():
            numbers = [n.strip() for n in answer.split(",")]
            if all(n.isdecimal() and 1 <= int(n) <= len(rows) for n in numbers):
                for n in numbers:
                    rows[int(n) - 1]["change"] = change
                return

    choose("origin")
    if values["choices"].get("origin") == "historical":
        source = input(f"{said[3]} ").strip()
        if source:
            values["based_on"] = source
    for placeholder in contract.placeholders:
        if placeholder.id != law.CHANGES:
            write(placeholder)
    choose("purpose")
    choose("extension")
    choose("stability")
    write(contract.get(law.CHANGES))
    stability = values["choices"].get("stability")
    if stability in ("semi_rigid", "super_rigid") and values["articles"]:
        mark(said[7] if stability == "semi_rigid" else said[6], "free" if stability == "semi_rigid" else "never")
    if stability == "immutable":
        if input(f"{said[8]}: ").strip().lower() == law.CHOICES["stability"]["options"]["immutable"][lang][0]:
            values["immutable_confirmed"] = True
        else:
            del values["choices"]["stability"]  # not confirmed: it stays to be defined
    if problems := law.check_values(contract, values, draft=True):
        typer.echo("; ".join(problems), err=True)  # the answers are kept, without the stability
        values["choices"].pop("stability", None)
        for rows in values["articles"].values():
            for article in rows:
                article.pop("change", None)
    if contract.laws:
        _ask_laws(contract, values, lang)
    return values


def _ask_laws(contract, values: dict, lang: str) -> None:
    """Show the laws of the template, one line for each, and let the person read and change them."""

    from mdbind import constitution as law

    said = {
        "en": ("This project comes with {n} laws, the rules of its method. They enter as they are, unless you change them.",
               "Number of a law to read or change it; empty to go on", "Number of an article to write it again, {new} to add one; empty to go back",
               "New text, in one line; '-' removes the article; empty changes nothing", "a law needs at least one article", "changed"),
        "pt_br": ("Este projeto já vem com {n} leis, as regras do seu método. Elas entram como estão, se você não mudar.",
                  "Número de uma lei para ler ou mudar; vazio para seguir", "Número de um artigo para escrever de novo, {new} para acrescentar; vazio para voltar",
                  "Texto novo, em uma linha; '-' retira o artigo; vazio não muda nada", "uma lei precisa de pelo menos um artigo", "mudada"),
    }[lang]
    changed: dict = {}

    def pick(question: str, last: int) -> int | None:
        while answer := input(f"{question}: ").strip():
            if answer.isdecimal() and 1 <= int(answer) <= last:
                return int(answer)
        return None

    while True:
        typer.echo(f"\n{said[0].format(n=len(contract.laws))}")
        for number, one in enumerate(contract.laws, 1):
            typer.echo(f"  [{number}] {one.title[lang]}: {one.about[lang]}" + (f" ({said[5]})" if one.id in changed else ""))
        chosen = pick(said[1], len(contract.laws))
        if chosen is None:
            break
        one = contract.laws[chosen - 1]
        rows = list(changed.get(one.id) or one.articles[lang])
        while True:
            typer.echo(f"\n{one.title[lang]}")
            for number, article in enumerate(rows, 1):
                typer.echo(f"  [{number}] " + "\n      ".join(law.article_lines(article, lang)))
            place = pick(said[2].format(new=len(rows) + 1), len(rows) + 1)
            if place is None:
                break
            line = input(f"{said[3]}: ").strip()
            if line == "-" and place <= len(rows):
                if len(rows) == 1:
                    typer.echo(said[4], err=True)
                    continue
                del rows[place - 1]
            elif not line or line == "-":
                continue
            elif problem := law.text_problem(line):
                typer.echo(problem, err=True)
                continue
            else:
                rows[place - 1:place] = [{"text": line}]
            changed[one.id] = list(rows)
    if changed:
        values[law.LAWS] = changed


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
    lang: Optional[str] = typer.Option(None, "--lang", help="Official language of the memory ('en' or 'pt_br')."),
    constitution_file: Optional[Path] = typer.Option(None, "--constitution", help="YAML or JSON file with the choices and the articles of the constitution, and the laws that change."),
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

        # 3c. The official language, before the other questions (B-049, B-099). '--var language' of before still works
        resolved_lang = str(lang or context.get("language") or context.get("lang") or "").strip().lower().replace("-", "_")
        if resolved_lang and resolved_lang not in ("en", "pt_br"):
            typer.echo("Error: Invalid language choice. Supported languages are 'en', 'pt_br'.", err=True)
            raise typer.Exit(code=1)
        if not resolved_lang and sys.stdin.isatty():
            typer.echo("Official language of the memory / Idioma oficial da memória\n  [1] English (en)\n  [2] Português do Brasil (pt_br)")
            while not resolved_lang:
                answer = input("All records are written in it / Todos os registros são escritos nele: ").strip().lower().replace("-", "_")
                resolved_lang = {"1": "en", "en": "en", "2": "pt_br", "pt_br": "pt_br"}.get(answer, "")
        elif not resolved_lang:
            resolved_lang = "en"
            typer.echo("Official language of the memory: en. Use --lang to choose another one.")
        context["lang"] = context["language"] = resolved_lang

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

        # 5. The constitution: from a file, from questions in a terminal, or left to be defined
        law_values: Any = None
        if constitution_file:
            try:
                law_values = yaml.safe_load(constitution_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
                typer.echo(f"Error reading the constitution file: {exc}", err=True)
                raise typer.Exit(code=1)
            if not isinstance(law_values, dict):
                typer.echo("Error reading the constitution file: it must be a mapping.", err=True)
                raise typer.Exit(code=1)
        elif pkg.constitution is not None and sys.stdin.isatty():
            law_values = _ask_constitution(pkg.constitution, resolved_lang)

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
                constitution=law_values,
            )
            typer.echo(f"Successfully initialized workspace template '{result.package['name']}' ({result.package['version']}).")
            if result.hooked_files:
                typer.echo(f"Hooked agent instruction files: {', '.join(result.hooked_files)}")
                typer.echo(f"Generated secret phrase: '{result.secret_phrase}'")
                typer.echo("IMPORTANT: Restart your agent/LLM session to load the new instructions.")
            typer.echo(f"Configuration file written to '{result.config_file}'.")
            if result.undefined:
                typer.echo(
                    f"WARNING: the constitution is a draft. Still to be defined: {', '.join(result.undefined)}.", err=True
                )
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
# mdb file (B-086, DEC-027): the files of the memory on the server
# ---------------------------------------------------------------------------

_FILE_PATH = typer.Argument(..., metavar="PATH", help="Path inside the memory, such as docs/plan.md.")
_FILE_BASE = typer.Option(None, "--base", help="Commit in which you read the file ('mdb file get --json' shows it). Needed to replace or delete.")
_FILE_FOLDER = typer.Option(False, "--folder", help="PATH is a folder: apply to everything in it.")
_FILE_MESSAGE = typer.Option(None, "--message", "-m", help="What changed and why, for the history.")
_FILE_APPROVED = typer.Option(None, "--approved-by", help="Who approved this change of a law, or of the constitution when its process asks for it.")
_FILE_JSON = typer.Option(False, "--json", help="Output as JSON.")


def _file_server():
    """The configured server. Local files need no command: any editor changes them."""

    server = _server_memory(None)
    if server is None:
        typer.echo("Error: no Memory Server configured here (see 'mdb remote add'); change local files with any editor.", err=True)
        raise typer.Exit(code=1)
    return server


def _change_files(changes: list, base: Optional[str], message: Optional[str], approved_by: Optional[str], json_output: bool) -> None:
    given = {"base_commit": base, "message": message, "approved_by": approved_by}
    server = _file_server()
    with _server_errors():
        answer = server.client.send(server.remote.project, "file.change", {"changes": changes, **{k: v for k, v in given.items() if v}})
        result = {
            "commit": answer["new_commit"], "files": [str(f) for f in answer["affected_files"]],
            "warnings": [str(w) for w in answer["validation"]["warnings"]],
        }
    if json_output:
        typer.echo(_json_dumps(result, indent=2))
        return
    typer.echo(f"Changed {len(result['files'])} file(s) in commit {result['commit']}")
    for name in result["files"]:
        typer.echo(f"  - {name}")
    for warning in result["warnings"]:
        typer.echo(f"Warning: {warning}", err=True)


def _read_input(source: Path) -> bytes:
    try:
        return sys.stdin.buffer.read() if str(source) == "-" else source.read_bytes()
    except OSError as exc:
        typer.echo(f"Error: cannot read {source}: {exc.strerror}", err=True)
        raise typer.Exit(code=1)


@file_app.command("list")
def file_list(
    folder: Optional[str] = typer.Argument(None, help="Folder to list; default: the root of the memory."),
    recursive: bool = typer.Option(False, "--recursive", help="Every file below, instead of one level."),
    at: Optional[str] = typer.Option(None, "--at", help="Memory commit; default: the current one."),
    json_output: bool = _FILE_JSON,
):
    """List the files and folders of the memory on the server."""

    server, entries, after = _file_server(), [], None
    with _server_errors():
        while True:
            page = server.read("file.list", recursive=recursive, limit=1000, **{
                k: v for k, v in (("folder", folder), ("at", at), ("after", after)) if v})
            at = page["commit"]  # the other pages come from the same version
            entries += [{"path": str(e["path"]), "type": str(e["type"])} for e in page["entries"]]
            after = page["next"]
            if not after:
                break
    if json_output:
        typer.echo(_json_dumps({"commit": at, "entries": entries}, indent=2))
        return
    for entry in entries:
        typer.echo(entry["path"] + ("/" if entry["type"] == "folder" else ""))


@file_app.command("get")
def file_get(
    path: str = _FILE_PATH,
    at: Optional[str] = typer.Option(None, "--at", help="Memory commit; default: the current one."),
    out: Optional[Path] = typer.Option(None, "--out", help="Write to this local file instead of the screen."),
    json_output: bool = _FILE_JSON,
):
    """Read a file of the memory on the server, exactly as it is."""

    import base64

    server, content, line = _file_server(), b"", 1
    with _server_errors():
        while True:
            part = server.read("file.get", path=path, first_line=line, **({"at": at} if at else {}))
            at = part["commit"]
            if part["encoding"] == "base64":
                content = base64.b64decode(part["content"], validate=True)
                break
            content += part["content"].encode()
            if part["last_line"] >= part["lines"]:
                break
            line = int(part["last_line"]) + 1
    if out is not None:
        try:
            out.write_bytes(content)
        except OSError as exc:
            typer.echo(f"Error: cannot write {out}: {exc.strerror}", err=True)
            raise typer.Exit(code=1)
    if json_output:
        text = {} if out is not None else {"encoding": part["encoding"], "content": part["content"] if part["encoding"] == "base64" else content.decode()}
        typer.echo(_json_dumps({"path": path, "commit": at, "size": len(content), **text}, indent=2))
    elif out is not None:
        typer.echo(f"Written: {out} (commit {at})")
    else:
        sys.stdout.flush()
        typer.get_binary_stream("stdout").write(content)


@file_app.command("put")
def file_put(
    path: str = _FILE_PATH,
    source: Path = typer.Option(..., "--from", help="Local file with the complete content; - for standard input."),
    base: Optional[str] = _FILE_BASE,
    message: Optional[str] = _FILE_MESSAGE,
    approved_by: Optional[str] = _FILE_APPROVED,
    json_output: bool = _FILE_JSON,
):
    """Create a file in the memory on the server, or replace it (with --base)."""

    import base64

    content = _read_input(source)
    try:
        change = {"content": content.decode("utf-8")}
    except UnicodeDecodeError:
        change = {"content": base64.b64encode(content).decode(), "encoding": "base64"}
    _change_files([{"action": "write", "path": path, **change}], base, message, approved_by, json_output)


@file_app.command("edit")
def file_edit(
    path: str = _FILE_PATH,
    old: str = typer.Option(..., "--old", help="Exact text of the file, which must be there only once."),
    new: str = typer.Option(..., "--new", help="What takes its place; empty to remove it."),
    replace_all: bool = typer.Option(False, "--all", help="Change every occurrence."),
    message: Optional[str] = _FILE_MESSAGE,
    approved_by: Optional[str] = _FILE_APPROVED,
    json_output: bool = _FILE_JSON,
):
    """Replace a piece of text in a file of the memory on the server."""

    change = {"action": "edit", "path": path, "old_text": old, "new_text": new, **({"replace_all": True} if replace_all else {})}
    _change_files([change], None, message, approved_by, json_output)


@file_app.command("move")
def file_move(
    path: str = _FILE_PATH,
    to: str = typer.Argument(..., help="New path."),
    folder: bool = _FILE_FOLDER,
    message: Optional[str] = _FILE_MESSAGE,
    json_output: bool = _FILE_JSON,
):
    """Move or rename a file or a folder of the memory on the server."""

    _change_files([{"action": "move", "path": path, "to": to, **({"folder": True} if folder else {})}], None, message, None, json_output)


@file_app.command("delete")
def file_delete(
    path: str = _FILE_PATH,
    base: str = typer.Option(..., "--base", help="Commit in which you read it ('mdb file list --json' or 'get --json' shows it)."),
    folder: bool = _FILE_FOLDER,
    message: Optional[str] = _FILE_MESSAGE,
    json_output: bool = _FILE_JSON,
):
    """Delete a file or a folder of the memory on the server. The history keeps it."""

    _change_files([{"action": "delete", "path": path, **({"folder": True} if folder else {})}], base, message, None, json_output)


@file_app.command("mkdir")
def file_mkdir(path: str = _FILE_PATH, message: Optional[str] = _FILE_MESSAGE, json_output: bool = _FILE_JSON):
    """Create a folder in the memory on the server."""

    _change_files([{"action": "create_folder", "path": path}], None, message, None, json_output)


@file_app.command("apply")
def file_apply(
    source: Path = typer.Argument(..., help="JSON or YAML list of changes, as in 'file.change'; - for standard input."),
    base: Optional[str] = _FILE_BASE,
    message: Optional[str] = _FILE_MESSAGE,
    approved_by: Optional[str] = _FILE_APPROVED,
    json_output: bool = _FILE_JSON,
):
    """Apply several changes to files of the memory on the server, all in one commit or none."""

    import yaml

    try:
        changes = yaml.safe_load(_read_input(source))
    except (yaml.YAMLError, ValueError) as exc:
        typer.echo(f"Error: {source} is not valid JSON or YAML: {exc}", err=True)
        raise typer.Exit(code=1)
    if not isinstance(changes, list) or not changes:
        typer.echo(f"Error: {source} must have a list of changes", err=True)
        raise typer.Exit(code=1)
    _change_files(changes, base, message, approved_by, json_output)


def _local_laws(root: Path, template: Optional[str], answers: dict, code: Optional[str], approved_by: Optional[str]) -> dict:
    """The laws for a memory in a local folder; with ``code``, they are written."""

    from datetime import date

    import yaml

    from mdbind.platform.laws import BUILT_IN, built_in_named, origin_name, propose
    from mdbind.platform.schema import InvalidRequest, validate_parameters
    from mdbind.template_packages import TemplatePackageError, open_template

    root = root.resolve()
    if not (root / "CONSTITUTION.md").is_file():
        raise InvalidRequest(f"{root} has no CONSTITUTION.md: give the folder of the memory in --root")
    names = ["CONSTITUTION.md", ".mdb/memory.yaml", ".mdb/dashboard/adapter.yaml"]
    names += [p.relative_to(root).as_posix() for p in sorted((root / "laws").rglob("*")) if p.is_file()]
    files = {name: (root / name).read_bytes() for name in names if (root / name).is_file()}
    given = {"project": "local", **answers}
    validate_parameters("laws.preview", given)
    if template is None:
        template = built_in_named(origin_name(files))
        for folder in (root, root.parent):  # 'mdb init' writes the name of the package beside the memory, or in it
            try:
                config = yaml.safe_load((folder / ".mdb" / "config.yaml").read_text(encoding="utf-8"))
                template = template or built_in_named(str(config["templates"]["package"]))
            except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
                continue
    if template is None:
        raise InvalidRequest("the memory does not say which template it came from: give --template")
    source = BUILT_IN / template if (BUILT_IN / template / "manifest.yaml").is_file() else Path(template)
    if not source.exists():
        raise InvalidRequest(f"unknown template: {template}")
    try:
        with open_template(source) as (_folder, package):
            proposal = propose(files, package, template=template, today=date.today().isoformat(), **answers)
    except (TemplatePackageError, OSError) as exc:
        raise InvalidRequest(f"the template {template} cannot be used: {exc}") from exc
    if code is None:
        return proposal.data
    if proposal.data["problems"]:
        raise InvalidRequest("; ".join(proposal.data["problems"]))
    if proposal.data["code"] != code:
        raise InvalidRequest("these are not the laws that were shown, or the constitution or the day changed: run it without --code, and show the text again")
    for name, content in sorted(proposal.files.items(), key=lambda f: f[0] == "CONSTITUTION.md"):  # the list last, when its links exist
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_bytes(content)
    return {"files": sorted(proposal.files), "listed": proposal.data["listed"], "approved_by": approved_by}


@app.command("laws")
def adopt_laws(
    ctx: typer.Context,
    language: str = typer.Option(..., "--language", help="Official language of the memory ('en' or 'pt_br'), chosen by the person."),
    root: Optional[Path] = typer.Option(None, "--root", help="Folder of a local memory; default: the configured Memory Server."),
    template: Optional[str] = typer.Option(None, "--template", "-t", help="Template that brings the laws; default: the one that the memory came from."),
    source: Optional[Path] = typer.Option(None, "--from", help="YAML or JSON file with the laws that change: law -> all its articles; - for standard input."),
    without: Optional[list[str]] = typer.Option(None, "--without", help="A law that the person does not want. Can be repeated."),
    code: Optional[str] = typer.Option(None, "--code", help="Write the laws: the code of the text that the person approved."),
    approved_by: Optional[str] = typer.Option(None, "--approved-by", help="Who read the text and said yes. Needed with --code."),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON, with every article and the guide for agents."),
):
    """Show the laws that a memory without laws can receive; with --code, write them."""

    import yaml

    from mdbind.platform.schema import InvalidRequest

    if (code is None) != (approved_by is None) or (approved_by is not None and not approved_by.strip()):
        typer.echo("Error: --code and --approved-by go together: the code of the text, and who approved it.", err=True)
        raise typer.Exit(code=1)
    answers: dict = {"language": language}
    if source is not None:
        try:
            answers["laws"] = yaml.safe_load(_read_input(source))
        except (yaml.YAMLError, ValueError) as exc:
            typer.echo(f"Error: {source} is not valid JSON or YAML: {exc}", err=True)
            raise typer.Exit(code=1)
    if without:
        answers["without"] = list(without)
    server = _server_memory(root)
    if server is None:
        _require_root(ctx, root)
        try:
            data = _local_laws(root, template, answers, code, approved_by)
        except (InvalidRequest, OSError) as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1)
    else:
        answers |= {"template": template} if template else {}
        with _server_errors():
            if code is None:
                data = server.read("laws.preview", **answers)
            else:
                answer = server.client.send(server.remote.project, "laws.adopt", {**answers, "code": code, "approved_by": approved_by})
                data = {"commit": answer["new_commit"], "files": [str(f) for f in answer["affected_files"]],
                        "listed": bool(answer["data"]["listed"]), "approved_by": approved_by}
    if json_output:
        typer.echo(_json_dumps(data, indent=2))
        return
    with _server_errors():
        if code is not None:
            typer.echo(f"The laws entered: {len(data['files'])} file(s)" + (f" in commit {data['commit']}" if "commit" in data else ""))
            for name in data["files"]:
                typer.echo(f"  - {name}")
            if not data["listed"]:
                typer.echo("Warning: the constitution cannot change, so it does not list them.", err=True)
            return
        if data["text"]:
            typer.echo(f"{data['text']}\n---\n")
        typer.echo(f"Laws of the template {data['template']} (--json has every article):")
        for one in data["laws"]:
            typer.echo(f"  - {one['id']}: {one['title']}. {one['about']}" + (" (changed)" if one["changed"] else ""))
        if data["already"]:
            typer.echo(f"The constitution already has rules about: {', '.join(data['already'])}. They stay, and prevail.")
        for problem in data["problems"]:
            typer.echo(f"Problem: {problem}", err=True)
        if data["code"]:
            typer.echo(f"Nothing was written. After the person says yes: the same command with --code {data['code']} --approved-by NAME")
    if data["problems"]:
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
member_app = typer.Typer(help="Manage who may sign in with OAuth (DATA/members.yaml).")
serve_app.add_typer(member_app, name="member")
creator_app = typer.Typer(help="Who created each project on the server, and may write to it because of that.")
serve_app.add_typer(creator_app, name="creator")
remote_app = typer.Typer(
    help="Publish project memories to remote Git repositories. (To connect mdb to a server: mdb remote.)"
)
serve_app.add_typer(remote_app, name="remote")
backup_app = typer.Typer(help="Copy everything a server needs to start again on another machine.")
serve_app.add_typer(backup_app, name="backup")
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
    oauth_issuer: Optional[str] = typer.Option(
        None, "--oauth-issuer",
        help="Let members sign in at /mcp through this OAuth provider (needs --team and --public-url).",
    ),
    dashboard: bool = typer.Option(
        True, "--dashboard/--no-dashboard", help="Pages for people at /, read-only. With --team, they ask for a sign-in."
    ),
    dashboard_client_id: Optional[str] = typer.Option(
        None, "--dashboard-client-id",
        help="Client of the OAuth provider that lets members enter the dashboard with their account (needs --oauth-issuer).",
    ),
    member_projects: Optional[int] = typer.Option(
        None, "--member-projects", min=0, help="Limit of projects that each member who signs in with OAuth may create (default: no limit)."
    ),
    backup_warning: int = typer.Option(
        6, "--backup-warning", min=0, help="Hours without a backup until the dashboard warns (0: never warn)."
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
        max_body=max_body or DEFAULT_MAX_BODY, public_url=public_url, oauth_issuer=oauth_issuer,
        dashboard=dashboard, dashboard_client_id=dashboard_client_id, member_projects=member_projects, backup_warning=backup_warning, **kwargs,
    )
    config.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        server = MemoryServer(config)
        check_config(config, server.tokens, server.members)
    except ServerConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    try:
        from mdbind.platform.backup import STATUS_DIR, record_options

        record_options(config, server.version)
        (config.data_dir / STATUS_DIR).mkdir(mode=0o700, exist_ok=True)  # for the program that makes the copies
    except OSError as exc:  # the server works without it; only a backup needs it
        typer.echo(f"Warning: the options of the server were not recorded for its backup: {exc}", err=True)
    typer.echo(
        f"mdb serve: {config.mode} mode on http://{host}:{port} (data: {config.data_dir})", err=True
    )
    if dashboard:
        typer.echo(f"Dashboard: {(public_url or f'http://{host}:{port}').rstrip('/')}/", err=True)
    if oauth_issuer:
        typer.echo(f"OAuth sign-in at {public_url.rstrip('/')}/mcp through {oauth_issuer}", err=True)
    if dashboard_client_id:
        from mdbind.platform.dashboard_session import HideCodes

        logging.getLogger("uvicorn.access").addFilter(HideCodes())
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


@member_app.command("add")
def member_add(
    data: Path = _DATA_OPTION,
    name: str = typer.Option(..., "--name", help="Member name (commit author)."),
    email: str = typer.Option(..., "--email", help="Email of the member at the sign-in provider (commit author)."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Let a person sign in with OAuth. The person can read every project."""

    from mdbind.platform.members import MemberStore

    try:
        record = MemberStore(data).add(name, email)
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2)
    if json_output:
        typer.echo(_json_dumps(record.to_dict(), indent=2))
        return
    typer.echo(f"Member {record.id}: {record.name} <{record.email}>")
    typer.echo("Reads every project; to write, give the role mdbind:write:PROJECT at the provider, and to create projects, mdbind:create-project.", err=True)


@member_app.command("list")
def member_list(
    data: Path = _DATA_OPTION,
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """List the members, and whether each one has signed in."""

    from mdbind.platform.members import MemberStore

    records = MemberStore(data).list()
    if json_output:
        typer.echo(_json_dumps({"members": [r.to_dict() for r in records]}, indent=2))
        return
    if not records:
        typer.echo("No members.")
    for r in records:
        signed = "signed in" if r.sub else "never signed in"
        typer.echo(f"{r.id}  {r.status:<7}  {r.name} <{r.email}>  {r.created}  {signed}")


@member_app.command("remove")
def member_remove(
    member_id: str = typer.Argument(..., help="Member ID (mem-xxxxxxxx)."),
    data: Path = _DATA_OPTION,
):
    """Remove a member. A running server refuses the next request."""

    from mdbind.platform.members import MemberStore

    try:
        record = MemberStore(data).remove(member_id)
    except KeyError as exc:
        typer.echo(f"Error: {exc.args[0]}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Removed {record.id} ({record.name} <{record.email}>)")


@creator_app.command("list")
def creator_list(
    data: Path = _DATA_OPTION,
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """List the projects and who created each one, when the server knows it."""

    from mdbind.platform.store import MemoryStore

    store = MemoryStore(data)
    found = [{"project": p, "creator": store.creator(p)} for p in store.list_projects()]
    if json_output:
        typer.echo(_json_dumps({"projects": found}, indent=2))
        return
    if not found:
        typer.echo("No projects.")
    for item in found:
        who = item["creator"]
        typer.echo(f"{item['project']}  " + (f"{who['id']}  {who.get('name', '')}  {who.get('created', '')}" if who else "-"))


@creator_app.command("remove")
def creator_remove(
    project: str = typer.Argument(..., help="Project ID."),
    data: Path = _DATA_OPTION,
):
    """Stop giving the creator the permission to write. The project and its history do not change."""

    from mdbind.platform.store import MemoryStore

    store = MemoryStore(data)
    if project not in store.list_projects():
        typer.echo(f"Error: unknown project: {project}", err=True)
        raise typer.Exit(code=1)
    if not store.forget_creator(project):
        typer.echo(f"The server keeps no creator of {project}.")
        return
    typer.echo(f"Removed the creator of {project}. A role mdbind:write:{project} at the provider still lets a member write.")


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


@backup_app.command("create")
def backup_create(
    data: Path = _DATA_OPTION,
    out: Path = typer.Option(..., "--out", help="Folder of the copy (must be empty or absent)."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Copy the projects, people, and configuration of a server, also while it is in use.

    The copy has no credential, but has names, emails, and every memory: keep it private.
    """

    from mdbind.platform.backup import BackupError, create_backup

    try:
        report = create_backup(data, out)
    except BackupError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    for warning in report.manifest["warnings"]:
        typer.echo(f"Warning: {warning}", err=True)
    if json_output:
        typer.echo(_json_dumps(report.to_dict(), indent=2))
        return
    typer.echo(f"Copied {len(report.manifest['projects'])} project(s) to {report.path}")
    for project, found in report.manifest["projects"].items():
        typer.echo(f"{project}  {found['commits']} commit(s)  head {found['head']}")


@backup_app.command("check")
def backup_check(
    copy: Path = typer.Argument(..., help="Folder of the copy."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Read a whole copy and say whether it can be restored. Changes nothing."""

    from mdbind.platform.backup import BackupError, check_backup

    try:
        report = check_backup(copy)
    except BackupError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    if json_output:
        typer.echo(_json_dumps(report.to_dict(), indent=2))
        return
    typer.echo(f"Good copy of {len(report.manifest['projects'])} project(s), made on {report.manifest['created']} "
               f"by mdb {report.manifest['mdbind_version']}")


@backup_app.command("status")
def backup_status_cmd(
    data: Path = _DATA_OPTION,
    hours: int = typer.Option(6, "--hours", min=1, help="Age from which the last copy is old."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """When the last copy was made. Ends with 1 when it is old or there is none."""

    from mdbind.platform.backup import backup_status

    status = backup_status(data, hours)
    if json_output:
        typer.echo(_json_dumps(status, indent=2))
    else:
        typer.echo(f"state:        {status['state']}")
        typer.echo(f"last copy:    {status['last_success'] or '-'}")
        typer.echo(f"last failure: {status['last_failure'] or '-'}")
    if status["state"] != "ok":
        raise typer.Exit(code=1)


@backup_app.command("restore")
def backup_restore(
    copy: Path = typer.Argument(..., help="Folder of the copy."),
    data: Path = typer.Option(..., "--data", help="Data directory of the new server (must be empty or absent)."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    """Write a copy to the data directory of a new server, and check it."""

    from mdbind.platform.backup import BackupError, restore_backup

    try:
        report = restore_backup(copy, data)
    except BackupError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    for name in report.missing:
        typer.echo(f"Warning: credential not on this machine: {name}", err=True)
    if json_output:
        typer.echo(_json_dumps(report.to_dict(), indent=2))
        return
    typer.echo(f"Restored {len(report.manifest['projects'])} project(s) to {report.data_dir}, as they were on {report.manifest['created']}")
    if report.command:
        typer.echo(f"The server was started with:\n  {report.command}")
    else:
        typer.echo("The copy does not say how the server was started.")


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


def _template_dashboard(template: str):
    """Adapter and layout of a template of MdBind, by the name of its folder, or of a package."""

    from mdbind.template_packages import TemplatePackageError, read_template_dashboard

    if template.endswith(".zip"):
        return read_template_dashboard(Path(template))
    known = {path.name: path for _name, path, _description in discover_local_templates()}
    if template not in known:
        raise TemplatePackageError(f"unknown template '{template}' (known: {', '.join(sorted(known))}, or a .zip file)")
    return read_template_dashboard(known[template])


@app.command("import")
def import_cmd(
    data: Path = _DATA_OPTION,
    project: str = typer.Option(..., "--project", help="New project ID."),
    source: Path = typer.Option(..., "--source", help="Source Git repository (working tree or bare)."),
    path: str = typer.Option(..., "--path", help="Directory of the source repository holding the memory, e.g. scrum."),
    layout: Optional[Path] = typer.Option(None, "--layout", help="YAML layout file (.mdb/memory.yaml) for the project."),
    template: Optional[str] = typer.Option(None, "--template", help="Template that gives the dashboard adapter, and the layout if --layout is not given: a template of MdBind (its folder name) or a package (.zip)."),
    constitution: Optional[str] = typer.Option(None, "--constitution", help="Constitution kept outside --path, as a path in the source repository, e.g. CONSTITUTION.md."),
    ref: str = typer.Option("HEAD", "--ref", help="Source ref whose first-parent history is replayed."),
    repo_name: Optional[str] = typer.Option(None, "--repo-name", help="Repository name used in Code-Ref trailers (default: source directory name)."),
    identity: str = typer.Option("MdBind Import <mdb@localhost>", "--identity", help="Author 'Name <email>' of the final layout commit."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON (includes the commit mapping)."),
):
    """Import a directory of a Git repository, with its history, as a new project memory."""

    import yaml

    from mdbind.platform.auth import parse_identity
    from mdbind.platform.migration import MigrationError, import_memory
    from mdbind.template_packages import TemplatePackageError

    try:
        importer = parse_identity(identity)
        layout_data = None
        if layout is not None:
            layout_data = yaml.safe_load(layout.read_text(encoding="utf-8")) or {}
            if not isinstance(layout_data.get("artifact_types"), dict):
                raise ValueError("--layout must define 'artifact_types'")
        adapter = None
        if template is not None:
            dashboard = _template_dashboard(template)
            adapter = dashboard.adapter
            if layout_data is None:
                layout_data = yaml.safe_load(dashboard.layout)
        report = import_memory(
            data.resolve(), project, source, path, importer,
            layout=layout_data, ref=ref, repo_name=repo_name, adapter=adapter, constitution=constitution,
        )
    except (MigrationError, TemplatePackageError, ValueError, OSError) as exc:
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
    for note in report.notes:
        typer.echo(f"Note: {note}.")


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
