"""Measures the coupling and cohesion of `src/factory` and prints a Markdown report.

It reads two sources:

- the import graph, parsed from every module with `ast`, lazy and `TYPE_CHECKING` imports included,
  with the `cli` package counted as one module as `tests/test_layers.py` does;
- the git history of `src/factory`, for how many modules one commit touches and which modules change together.

For each module it prints Ca (modules that import it), Ce (modules it imports), the names that cross each way,
the instability I = Ce / (Ca + Ce), and the cohesion of its top-level definitions as the count of connected
components of the graph in which two definitions are joined when one names the other.
A module with many components is a bag of unrelated definitions, and a module with one is one unit.

With `--json` it prints the same numbers as JSON, which `tools/measure/snapshot.py` reads.

Usage: `python tools/measure/coupling.py [--commits N] [--json]`, from the repository root.
"""

import argparse
import ast
import itertools
import json
import statistics
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "factory"


def module_name(path: Path) -> str | None:
    """Names a module by its file name, wherever in the packages it sits, and the `cli` package by `cli`.

    An `__init__`, which only says what its package holds, is no module of the graph, as in `tests/test_layers.py`.
    """
    parts = path.relative_to(SRC).with_suffix("").parts
    if parts[0] == "cli":
        return "cli"
    return None if parts[-1] == "__init__" else parts[-1]


def dotted_name(path: Path) -> str:
    """Returns the dotted path that imports the file at `path`."""
    return ".".join(("factory", *path.relative_to(SRC).with_suffix("").parts)).removesuffix(".__init__")


def read_modules() -> tuple[dict[str, list[ast.Module]], dict[str, str]]:
    """Returns the parsed files of each module, and the name of each module by each dotted path that imports it."""
    modules: dict[str, list[ast.Module]] = defaultdict(list)
    dotted: dict[str, str] = {}
    for path in sorted(SRC.rglob("*.py")):
        if (name := module_name(path)) is not None:
            modules[name].append(ast.parse(path.read_text()))
            dotted[dotted_name(path)] = name
    return modules, dotted


def import_edges(modules: dict[str, list[ast.Module]], dotted: dict[str, str]) -> dict[str, dict[str, set[str]]]:
    """Returns, for each module, the modules it imports and the names it takes from each."""
    edges: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for mod, trees in modules.items():
        for tree in trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    if (target := dotted.get(node.module)) and target != mod:
                        edges[mod][target].update(alias.name for alias in node.names)
                    for alias in node.names:
                        if (target := dotted.get(f"{node.module}.{alias.name}")) and target != mod:
                            edges[mod][target].add("<module>")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if (target := dotted.get(alias.name)) and target != mod:
                            edges[mod][target].add("<module>")
    return edges


def cohesion(tree: ast.Module) -> tuple[int, int, int]:
    """Returns the top-level definitions of a module, their connected components and the singletons among them."""
    defs: dict[str, ast.stmt] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
        elif isinstance(node, ast.Assign):
            defs.update({t.id: node for t in node.targets if isinstance(t, ast.Name)})
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            defs[node.target.id] = node
    adjacent: dict[str, set[str]] = {name: set() for name in defs}
    for name, node in defs.items():
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in defs and sub.id != name:
                adjacent[name].add(sub.id)
                adjacent[sub.id].add(name)
    seen: set[str] = set()
    sizes: list[int] = []
    for name in defs:
        if name in seen:
            continue
        stack, size = [name], 0
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            size += 1
            stack.extend(adjacent[current] - seen)
        sizes.append(size)
    return len(defs), len(sizes), sizes.count(1)


def graph(modules: dict[str, list[ast.Module]], dotted: dict[str, str]) -> dict[str, Any]:
    """Returns the numbers of the import graph: its totals, a row per module, the widest imports and the packages."""
    edges = import_edges(modules, dotted)
    importers: dict[str, set[str]] = defaultdict(set)
    for source, targets in edges.items():
        for target in targets:
            importers[target].add(source)
    rows: list[dict[str, Any]] = []
    for mod, trees in modules.items():
        ca, ce = len(importers[mod]), len(edges[mod])
        defs, components, singletons = cohesion(trees[0]) if mod != "cli" else (0, 0, 0)
        row: dict[str, Any] = {
            "module": mod,
            "ca": ca,
            "ce": ce,
            "names_in": sum(len(edges[x][mod]) for x in importers[mod]),
            "names_out": sum(len(names) for names in edges[mod].values()),
            "instability": round(ce / (ca + ce), 2) if ca + ce else None,
            "defs": defs,
            "components": components,
            "singletons": singletons,
            "loc": sum(len(ast.unparse(tree).splitlines()) for tree in trees),
        }
        rows.append(row)
    rows.sort(key=lambda row: (row["ca"] + row["ce"], row["module"]), reverse=True)
    count = len(modules)
    edge_count = sum(len(targets) for targets in edges.values())
    widest = sorted(((len(names), a, b, names) for a, t in edges.items() for b, names in t.items()), reverse=True)
    return {
        "modules": count,
        "edges": edge_count,
        "density": round(edge_count / (count * (count - 1)), 3),
        "mean_ce": round(edge_count / count, 2),
        "modules_ce_10": sum(1 for row in rows if row["ce"] >= 10),
        "rows": rows,
        "widest": [{"from": a, "to": b, "names": sorted(names)} for _, a, b, names in widest[:20]],
        "packages": packages(edges, dotted, count),
    }


def packages(edges: dict[str, dict[str, set[str]]], dotted: dict[str, str], count: int) -> list[dict[str, Any]]:
    """Returns, for each package of `src/factory` but `cli`, its modules, their share of the modules of the graph,
    and the modules outside it that they import.

    The last count is the Ce of the package, which `PACKAGE_CE` of `tests/test_layers.py` caps.
    """
    package: dict[str, str] = {}
    for path, mod in dotted.items():
        parts = path.split(".")
        if len(parts) > 2 and mod != "cli":
            package[mod] = parts[1]
    members: dict[str, set[str]] = defaultdict(set)
    for mod, name in package.items():
        members[name].add(mod)
    rows: list[dict[str, Any]] = []
    for name, mods in sorted(members.items()):
        outside = {target for mod in mods for target in edges[mod] if package.get(target) != name}
        rows.append({"package": name, "modules": len(mods), "share": round(len(mods) / count, 2), "ce": len(outside)})
    return rows


def history(commits: int) -> dict[str, Any]:
    """Returns how many modules each of the last `commits` commits that touch `src/factory` touched,
    the modules they touched most and the pairs of modules they touched together most.

    A history with no such commit, as in a shallow clone, has no sizes, and its median, mean, p90 and max are `None`.
    """
    log = subprocess.run(
        ["git", "log", "--no-merges", "--name-only", "--pretty=format:@@%h", "-n", str(commits), "--", "src/factory"],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=True,
    ).stdout
    touched: list[set[str]] = []
    for line in log.splitlines():
        if line.startswith("@@"):
            touched.append(set())
        elif line.startswith("src/factory/") and line.endswith(".py") and (name := module_name(REPO / line)):
            touched[-1].add(name)
    touched = [files for files in touched if files]
    sizes = sorted(len(files) for files in touched)
    counts: Counter[str] = Counter()
    pairs: Counter[tuple[str, str]] = Counter()
    for files in touched:
        counts.update(sorted(files))
        pairs.update(itertools.combinations(sorted(files), 2))
    return {
        "commits": len(touched),
        "median": statistics.median(sizes) if sizes else None,
        "mean": round(statistics.mean(sizes), 1) if sizes else None,
        "p90": sizes[int(len(sizes) * 0.9)] if sizes else None,
        "max": sizes[-1] if sizes else None,
        "most_changed": [{"module": name, "commits": count} for name, count in counts.most_common(15)],
        "pairs": [
            {"pair": [a, b], "together": count, "jaccard": round(count / (counts[a] + counts[b] - count), 2)}
            for (a, b), count in pairs.most_common(20)
        ],
    }


def cell(value: object) -> str:
    return "-" if value is None else f"{value:.2f}" if isinstance(value, float) else str(value)


def markdown(report: dict[str, Any]) -> None:
    """Prints the report of `graph` and `history` as Markdown."""
    g, h = report["graph"], report["history"]
    print("## Import graph\n")
    print(
        f"modules: {g['modules']}, edges: {g['edges']}, density: {g['density']:.3f}, mean Ce: {g['mean_ce']:.2f}, "
        f"modules with Ce ≥ 10: {g['modules_ce_10']}\n"
    )
    print("| module | Ca | Ce | names in | names out | I | defs | components | singletons | loc |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for row in g["rows"]:
        print("| " + " | ".join(cell(value) for value in row.values()) + " |")
    print("\n## Widest imports\n")
    for wide in g["widest"]:
        print(f"- `{wide['from']}` takes {len(wide['names'])} names from `{wide['to']}`: {', '.join(wide['names'])}")
    print("\n## Packages\n")
    print("| package | modules | share | Ce |")
    print("|---|---|---|---|")
    for row in g["packages"]:
        print(f"| {row['package']} | {row['modules']} | {row['share']:.0%} | {row['ce']} |")
    print(f"\n## Co-change over the last {h['commits']} commits that touch `src/factory`\n")
    mean = "-" if h["mean"] is None else f"{h['mean']:.1f}"
    print(f"modules per commit: median {cell(h['median'])}, mean {mean}, p90 {cell(h['p90'])}, max {cell(h['max'])}\n")
    print("| module | commits |")
    print("|---|---|")
    for row in h["most_changed"]:
        print(f"| {row['module']} | {row['commits']} |")
    print("\n| pair | together | Jaccard |")
    print("|---|---|---|")
    for row in h["pairs"]:
        print(f"| {' + '.join(row['pair'])} | {row['together']} | {row['jaccard']:.2f} |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commits", type=int, default=400, help="how many commits of history to read")
    parser.add_argument("--json", action="store_true", help="print the same numbers as JSON instead of Markdown")
    args = parser.parse_args()
    report = {"graph": graph(*read_modules()), "history": history(args.commits)}
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        markdown(report)


if __name__ == "__main__":
    main()
