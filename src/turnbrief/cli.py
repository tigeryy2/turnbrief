from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tomllib
import zipfile
from importlib.metadata import distribution
from pathlib import Path

from turnbrief import __version__
from turnbrief.config import Paths, Profile, load_config, save_config
from turnbrief.hook import recent_hook_errors, run_hook
from turnbrief.installer import (
    default_hook_path,
    has_turnbrief_hooks,
    install_hooks,
    uninstall_hooks,
)
from turnbrief.project import canonical_project
from turnbrief.publication import delete_reports, open_candidate
from turnbrief.store import Store
from turnbrief.worker import dispatch, run_job


def _runtime() -> tuple[Paths, Store]:
    paths = Paths()
    paths.ensure()
    store = Store(paths.database)
    store.initialize()
    return paths, store


def _detected_codex_model() -> str:
    config = Path.home() / ".codex" / "config.toml"
    try:
        value = tomllib.loads(config.read_text()).get("model")
    except (OSError, tomllib.TOMLDecodeError):
        value = None
    return str(value) if value else "gpt-5.4"


def _backend_auth(name: str) -> tuple[bool, str]:
    executable = shutil.which(name)
    if not executable:
        return False, "not installed"
    command = (
        [executable, "auth", "status", "--json"]
        if name == "claude"
        else [executable, "login", "status"]
    )
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    detail = (result.stdout or result.stderr).strip().replace("\n", " ")
    if name == "claude" and result.returncode == 0:
        try:
            authenticated = bool(json.loads(result.stdout).get("loggedIn"))
        except json.JSONDecodeError:
            authenticated = False
        return authenticated, detail
    return result.returncode == 0, detail


def _choose_reviewer(requested: str | None) -> str:
    if requested:
        authenticated, detail = _backend_auth(requested)
        if not authenticated:
            raise ValueError(f"{requested} is not authenticated: {detail}")
        return requested
    available = [name for name in ("claude", "codex") if _backend_auth(name)[0]]
    if not available:
        raise ValueError("Neither claude nor codex is installed and authenticated")
    if len(available) == 1 or not sys.stdin.isatty():
        return available[0]
    print("Reviewer backend: 1) claude (recommended)  2) codex")
    return "codex" if input("Choose [1]: ").strip() == "2" else "claude"


def command_init(args: argparse.Namespace) -> int:
    paths, _ = _runtime()
    reviewer = _choose_reviewer(args.reviewer)
    model = args.model or ("opus" if reviewer == "claude" else _detected_codex_model())
    config = load_config(paths)
    profile = Profile(reviewer=reviewer, model=model)
    config.profiles[args.profile] = profile
    config.default_profile = args.profile
    save_config(paths, config)
    print(f"Configured profile {args.profile}: {reviewer} / {model}")
    print(f"Next: turnbrief install all && turnbrief enable {Path.cwd()}")
    return 0


def command_install(args: argparse.Namespace) -> int:
    executable = shutil.which("turnbrief") or str(Path(sys.argv[0]).resolve())
    sources = ("codex", "claude") if args.source == "all" else (args.source,)
    for source in sources:
        if not shutil.which(source):
            raise ValueError(f"Cannot install {source} hooks: {source} is not installed")
        path = default_hook_path(source)
        install_hooks(source, path, executable)
        print(f"Installed {source} hooks in {path}")
    if "codex" in sources:
        print("Codex: review and trust the new hook with /hooks, then start a new session.")
    return 0


def command_uninstall(args: argparse.Namespace) -> int:
    sources = ("codex", "claude") if args.source == "all" else (args.source,)
    for source in sources:
        path = default_hook_path(source)
        uninstall_hooks(source, path)
        print(f"Removed Turnbrief-owned {source} hooks from {path}")
    return 0


def command_enable(args: argparse.Namespace) -> int:
    paths, store = _runtime()
    config = load_config(paths)
    profile = args.profile or config.default_profile
    config.profile(profile)
    root, identity = canonical_project(args.path)
    project_id = store.enable_project(str(root), identity, profile)
    print(f"Enabled {root} (project {project_id}, profile {profile})")
    return 0


def command_disable(args: argparse.Namespace) -> int:
    _, store = _runtime()
    root, identity = canonical_project(args.path)
    if not store.disable_project(identity):
        print(f"Not enabled: {root}", file=sys.stderr)
        return 1
    print(f"Disabled {root}")
    return 0


def command_projects(_: argparse.Namespace) -> int:
    _, store = _runtime()
    for project in store.projects():
        state = "enabled" if project["enabled"] else "disabled"
        print(f"{project['id']}\t{state}\t{project['profile']}\t{project['root']}")
    return 0


def command_status(args: argparse.Namespace) -> int:
    runtime_paths, store = _runtime()
    dispatch(runtime_paths)
    value = {
        "projects": store.projects(),
        "jobs": store.job_statuses(),
        "hook_errors": recent_hook_errors(runtime_paths),
    }
    if args.json:
        print(json.dumps(value, indent=2))
    else:
        counts: dict[str, int] = {}
        for job in value["jobs"]:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
        print(f"Projects: {sum(project['enabled'] for project in value['projects'])} enabled")
        print(
            "Jobs: " + (", ".join(f"{count} {state}" for state, count in counts.items()) or "none")
        )
        for job in value["jobs"][:10]:
            print(f"  {job['id']}: {job['status']} {job['source']} turn {job['sequence']}")
        if value["hook_errors"]:
            print(f"Hook errors: {len(value['hook_errors'])} recent")
    return 0


def _latest_for_current(store: Store) -> Path:
    _, identity = canonical_project(Path.cwd())
    project = store.find_project(identity)
    if not project or not project["latest_path"]:
        raise ValueError("No published Turnbrief report for the current project")
    return Path(project["latest_path"])


def command_open(args: argparse.Namespace) -> int:
    _, store = _runtime()
    if args.selector == "turn":
        if not args.identifier:
            raise ValueError("turnbrief open turn requires a job id")
        job = next(
            (item for item in store.job_statuses() if str(item["id"]) == args.identifier), None
        )
        if not job or not job["report_path"]:
            raise ValueError(f"No report for job {args.identifier}")
        path = Path(job["report_path"])
    else:
        path = _latest_for_current(store)
        if args.selector == "session":
            path = path.parent / "index.html"
    subprocess.run(["open", str(path)], check=False)
    print(path)
    return 0


def command_retry(args: argparse.Namespace) -> int:
    _, store = _runtime()
    if not store.force_retry(args.job):
        raise ValueError(f"Job {args.job} is not failed or waiting to retry")
    dispatch()
    print(f"Queued job {args.job}")
    return 0


def command_export(args: argparse.Namespace) -> int:
    _, store = _runtime()
    _, identity = canonical_project(Path.cwd())
    project = store.find_project(identity)
    if not project:
        raise ValueError("The current project is not enabled")
    reports = store.session_report_paths(args.session, int(project["id"]))
    if not reports:
        raise ValueError(f"No reports found for session {args.session}")
    destination = Path(args.output or f"turnbrief-{args.session}.zip").resolve()
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for report in reports:
            path = Path(report)
            archive.write(path, arcname=f"{path.parent.name}/{path.name}")
        for directory in {Path(report).parent for report in reports}:
            index = directory / "index.html"
            if index.exists():
                archive.write(index, arcname=f"{directory.name}/index.html")
    print(destination)
    return 0


def command_delete(args: argparse.Namespace) -> int:
    runtime_paths, store = _runtime()
    project_id = None
    if args.kind != "project":
        _, identity = canonical_project(Path.cwd())
        project = store.find_project(identity)
        if not project:
            raise ValueError("The current project is not enabled")
        project_id = int(project["id"])
    if not args.yes:
        answer = input(f"Delete Turnbrief {args.kind} {args.identifier}? [y/N] ")
        if answer.lower() != "y":
            print("Cancelled")
            return 1
    deleted = delete_reports(store, runtime_paths, args.kind, args.identifier, project_id)
    print(f"Deleted {args.kind} metadata and {deleted} report(s)")
    return 0


def command_doctor(_: argparse.Namespace) -> int:
    paths, store = _runtime()
    dispatch(paths)
    config = load_config(paths)
    issues = 0
    print(f"Turnbrief {__version__} on {platform.platform()}")
    if platform.system() != "Darwin":
        print("WARN: v1 supports macOS only")
        issues += 1
    for backend in ("claude", "codex"):
        executable = shutil.which(backend)
        authenticated, detail = _backend_auth(backend)
        state = "authenticated" if authenticated else detail or "not authenticated"
        print(f"{backend}: {executable or 'not installed'} ({state})")
    for source in ("codex", "claude"):
        hook_path = default_hook_path(source)
        marker = has_turnbrief_hooks(hook_path)
        print(f"{source} hooks: {'installed' if marker else 'not installed'} ({hook_path})")
    print(f"database: {paths.database} ({len(store.job_statuses())} jobs)")
    print(f"profiles: {', '.join(config.profiles)}")
    errors = recent_hook_errors(paths)
    if errors:
        print(f"recent hook errors: {len(errors)}")
        for error in errors[-3:]:
            print(f"  {error.get('source', 'unknown')}: {error.get('error', 'unknown error')}")
    return 1 if issues else 0


def command_paths(_: argparse.Namespace) -> int:
    paths = Paths()
    print(f"config\t{paths.config_file}")
    print(f"database\t{paths.database}")
    print(f"reports\t{paths.reports}")
    return 0


def _installed_source() -> str:
    raw = distribution("turnbrief").read_text("direct_url.json")
    if not raw:
        return "configured package index"
    try:
        return str(json.loads(raw).get("url") or "configured package source")
    except json.JSONDecodeError:
        return "configured package source"


def command_update(_: argparse.Namespace) -> int:
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("uv is required to update Turnbrief")
    directory = subprocess.run(
        [uv, "tool", "dir"], capture_output=True, text=True, timeout=10, check=False
    )
    if directory.returncode:
        raise ValueError(
            f"Cannot locate uv tools: {(directory.stderr or directory.stdout).strip()}"
        )
    tool_prefix = Path(directory.stdout.strip()) / "turnbrief"
    if Path(sys.prefix).resolve() != tool_prefix.resolve():
        raise ValueError(
            "turnbrief update must run from the installed uv tool; "
            "use `uv tool upgrade --reinstall turnbrief` to bootstrap it"
        )

    print(f"Updating Turnbrief from {_installed_source()}", flush=True)
    updated = subprocess.run([uv, "tool", "upgrade", "--reinstall", "turnbrief"], check=False)
    if updated.returncode:
        return int(updated.returncode)

    executable = tool_prefix / "bin" / "turnbrief"
    checked = subprocess.run(
        [str(executable), "--version"], capture_output=True, text=True, timeout=10, check=False
    )
    if checked.returncode:
        raise ValueError("Turnbrief updated, but the installed executable failed its version check")
    print(f"Updated Turnbrief to {checked.stdout.strip()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="turnbrief")
    parser.add_argument("--version", action="version", version=__version__)
    public = "{init,install,uninstall,enable,disable,projects,status,open,retry,export,delete,doctor,paths,update}"
    subparsers = parser.add_subparsers(dest="command", required=True, metavar=public)

    init = subparsers.add_parser("init", help="Configure a reviewer profile")
    init.add_argument("--reviewer", choices=("claude", "codex"))
    init.add_argument("--model")
    init.add_argument("--profile", default="default")
    init.set_defaults(handler=command_init)

    for name, handler in (("install", command_install), ("uninstall", command_uninstall)):
        command = subparsers.add_parser(name)
        command.add_argument("source", choices=("codex", "claude", "all"))
        command.set_defaults(handler=handler)

    enable = subparsers.add_parser("enable")
    enable.add_argument("path", nargs="?", default=".")
    enable.add_argument("--profile")
    enable.set_defaults(handler=command_enable)
    disable = subparsers.add_parser("disable")
    disable.add_argument("path", nargs="?", default=".")
    disable.set_defaults(handler=command_disable)
    subparsers.add_parser("projects").set_defaults(handler=command_projects)

    status = subparsers.add_parser("status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(handler=command_status)
    opener = subparsers.add_parser("open")
    opener.add_argument(
        "selector", nargs="?", choices=("latest", "session", "turn"), default="latest"
    )
    opener.add_argument("identifier", nargs="?")
    opener.set_defaults(handler=command_open)
    retry = subparsers.add_parser("retry")
    retry.add_argument("job", type=int)
    retry.set_defaults(handler=command_retry)
    export = subparsers.add_parser("export")
    export.add_argument("session")
    export.add_argument("--output")
    export.set_defaults(handler=command_export)
    delete = subparsers.add_parser("delete")
    delete.add_argument("kind", choices=("turn", "session", "project"))
    delete.add_argument("identifier")
    delete.add_argument("--yes", action="store_true")
    delete.set_defaults(handler=command_delete)
    subparsers.add_parser("doctor").set_defaults(handler=command_doctor)
    subparsers.add_parser("paths").set_defaults(handler=command_paths)
    subparsers.add_parser("update").set_defaults(handler=command_update)

    hook = subparsers.add_parser("hook", help=argparse.SUPPRESS)
    hook.add_argument("source", choices=("codex", "claude"))
    hook.set_defaults(handler=lambda args: run_hook(args.source))
    dispatcher = subparsers.add_parser("_dispatch", help=argparse.SUPPRESS)
    dispatcher.add_argument("--delay", type=float, default=0)
    dispatcher.set_defaults(handler=lambda args: (dispatch(delay=args.delay), 0)[1])
    worker = subparsers.add_parser("_worker", help=argparse.SUPPRESS)
    worker.add_argument("job", type=int)
    worker.add_argument("token")
    worker.set_defaults(handler=lambda args: (run_job(args.job, token=args.token), 0)[1])
    candidate = subparsers.add_parser("_open_candidate", help=argparse.SUPPRESS)
    candidate.add_argument("path", type=Path)
    candidate.add_argument("token")
    candidate.set_defaults(handler=lambda args: (open_candidate(args.path, args.token), 0)[1])
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        return int(args.handler(args))
    except (OSError, ValueError) as exc:
        print(f"turnbrief: {exc}", file=sys.stderr)
        return 2
