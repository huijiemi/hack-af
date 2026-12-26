"""Validate an Open Expert Fold rule catalog without importing submission code."""
from __future__ import annotations

import argparse
import ast
from graphlib import TopologicalSorter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _unique(pairs):
    result = dict(pairs)
    _check(len(result) == len(pairs), "Duplicate JSON key")
    return result


def _text(value):
    return isinstance(value, str) and value.isprintable() and value.strip()


def _names(values):
    return (isinstance(values, list) and all(_text(v) for v in values)
            and len(set(values)) == len(values))


def _source(folder, name, suffix):
    _check(_text(name) and name.endswith(suffix), f"Expected a {suffix} path")
    path = folder
    for part in name.split("/"):
        _check(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", part), "Unsafe source path")
        path = path / part
        _check(not path.is_symlink(), "Links are forbidden")
    _check(path.is_file() and path.stat().st_size <= 1 << 20, f"Missing or too large: {name}")
    return path.read_bytes()


def _symbols(raw):
    """Index top-level functions, classes and assignments by syntax, not line numbers."""
    module = ast.parse(raw.decode("utf-8-sig"), feature_version=(3, 11))
    result = {}
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [v.id for t in targets for v in ast.walk(t)
                     if isinstance(v, ast.Name) and isinstance(v.ctx, ast.Store)]
        else:
            continue
        fingerprint = hashlib.sha256(ast.dump(node).encode()).hexdigest()
        for name in names:
            result.setdefault(name, []).append(fingerprint)
    return result


def _inspect(root):
    folder = root / "submission"
    rules = root / "rules"
    for path in (root, folder, rules):
        _check(path.is_dir() and not path.is_symlink(), "Expected unlinked catalog and submission directories")
    raw = _source(rules, "catalog.json", ".json")
    _check(len(raw) <= 256 << 10, "Catalog exceeds 256 KiB")
    catalog = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    _check(isinstance(catalog, dict) and catalog.keys() == {"version", "rules"}
           and type(catalog["version"]) is int and catalog["version"] == 1,
           "Expected a version 1 rule catalog")
    _check(isinstance(catalog["rules"], list) and catalog["rules"], "Expected at least one rule")
    indexed, modules, tables = {}, {}, {}
    for rule in catalog["rules"]:
        fields = {"id", "name", "when", "basis", "limits", "code", "depends_on"}
        _check(isinstance(rule, dict) and fields <= rule.keys() <= fields | {"tables"},
               "Invalid rule fields")
        rid = rule["id"]
        _check(_text(rid) and re.fullmatch(r"R[0-9]{3,6}", rid), "Invalid rule ID")
        _check(rid not in indexed, f"Duplicate ID {rid}")
        _check(all(_text(rule[key]) for key in ("name", "when", "basis", "limits")),
               f"{rid}: expected name, condition, basis and limitations")
        _check(_names(rule["depends_on"]), f"{rid}: invalid or duplicate dependencies")
        _check(isinstance(rule["code"], dict) and rule["code"], f"{rid}: missing code")
        fingerprints = {}
        for file, names in rule["code"].items():
            if file not in modules:
                modules[file] = _symbols(_source(folder, file, ".py"))
            _check(_names(names) and names, f"{rid}: expected distinct symbols")
            for name in names:
                _check(name in modules[file], f"{rid}: missing symbol {file}:{name}")
                fingerprints[f"{file}:{name}"] = modules[file][name]
        rule["code_sha256"] = hashlib.sha256(json.dumps(fingerprints, sort_keys=True).encode()).hexdigest()
        _check(isinstance(rule.get("tables", []), list), f"{rid}: invalid tables")
        for table in rule.get("tables", []):
            _check(isinstance(table, dict) and table.keys() == {"path", "sha256", "source", "method"}
                   and all(_text(v) for v in table.values()), f"{rid}: missing table provenance")
            file = table["path"]
            _check(file not in tables, f"{rid}: duplicate table owner for {file}")
            content = _source(folder, file, ".json")
            _check(hashlib.sha256(content).hexdigest() == table["sha256"],
                   f"{rid}: SHA-256 mismatch for {file}")
            json.loads(content.decode("utf-8"), object_pairs_hook=_unique)
            tables[file] = rid
        indexed[rid] = rule
    _check("predict.py" in modules, "Missing predict.py anchor")
    for path in folder.rglob("*.json"):
        _check(path.relative_to(folder).as_posix() in tables, "Undocumented JSON file in submission")
    graph = TopologicalSorter()
    for rid, rule in indexed.items():
        _check(set(rule["depends_on"]) <= indexed.keys(), f"{rid}: missing dependency")
        graph.add(rid, *rule["depends_on"])
    graph.prepare()  # Raises CycleError (a ValueError) for cycles, including self-references.
    return indexed


def validate(root: Path) -> dict:
    """Return records by rule ID, augmented with a digest of each rule's code."""
    # Bound AST parsing on potentially malformed PR files. Run only this trusted tool.
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", __file__, "--inspect", str(root.absolute())],
            capture_output=True, timeout=10)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Rule validation timed out") from exc
    if result.returncode:
        raise ValueError(result.stdout.decode(errors="replace").strip() or "Rule validation failed")
    return json.loads(result.stdout)


def changes(old: dict, new: dict) -> dict:
    """Compare two catalogs augmented with their code fingerprints."""
    return {
        "added": sorted(new.keys() - old.keys()),
        "modified": sorted(k for k in old.keys() & new.keys() if old[k] != new[k]),
        "removed": sorted(old.keys() - new.keys()),
    }


def diff(base: Path, candidate: Path) -> dict:
    """Compare validated snapshots, including changes to directly named symbols."""
    return changes(validate(base), validate(candidate))


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--inspect":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        try:
            print(json.dumps(_inspect(Path(sys.argv[2]))))
        except (ValueError, OSError, SyntaxError, RecursionError, MemoryError) as error:
            print(f"Invalid rule catalog: {str(error)[:200]}")
            return 1
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--base", type=Path, help="Compare against a second checkout")
    args = parser.parse_args()
    try:
        report = diff(args.base, args.root) if args.base else {"validated": sorted(validate(args.root))}
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
