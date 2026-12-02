import re
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

import constants
from parser import (
    checkIfValidHelm,
    checkIfWeirdYAML,
    count_initial_comment_line,
    find_json_path_keys,
    getKeyRecursively,
    getSingleDict4MultiDocs,
    getValsFromKey,
    getValuesRecursively,
    key_jsonpath_mapping,
    keyMiner,
    readYAMLAsStr,
)


SEED = 42
CASES = 500
EVIDENCE_LOG = Path(__file__).resolve().parents[1] / "evidence" / "4a-fuzz.log"
SCALARS = [None, False, 0, -1, 3.5, "", "café", "plain text"]
_LOG_LINES = []
_DOT_KEY = re.compile(r"([^\s.]+[.][\S]+)")
_NON_ALNUM = re.compile(r"[^A-Za-z0-9]+")
_LEADING_INDEX = re.compile(r"^/?(\[)([0-9])+(\])")


def _scalar(rng):
    return rng.choice(SCALARS)

def _dict_tree(rng, depth):
    node = {}
    for key in dict.fromkeys(f"k{rng.randrange(6)}" for _ in range(rng.randrange(1, 5))):
        roll = rng.randrange(5)
        if depth <= 0 or roll == 0:
            node[key] = _scalar(rng)
        elif roll == 1:
            node[key] = [_scalar(rng) for _ in range(rng.randrange(3))]
        elif roll == 2:
            node[key] = [_dict_tree(rng, depth - 1) for _ in range(rng.randrange(1, 3))]
        else:
            node[key] = _dict_tree(rng, depth - 1)
    return node

def _sorted_keys(node):
    return sorted(node, key=lambda key: key if isinstance(key, str) else str(key))

def _expected_keys(node, depth=0):
    if not isinstance(node, dict):
        return []
    found = []
    for key in _sorted_keys(node):
        value = node[key]
        found.append((key, depth))
        if isinstance(value, dict):
            found.extend(_expected_keys(value, depth + 1))
        elif isinstance(value, list):
            for item in value:
                found.extend(_expected_keys(item, depth + 1))
    return found

def _expected_values_for_key(node, target):
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == target:
                found.append(value)
            found.extend(_expected_values_for_key(value, target))
    elif isinstance(node, list):
        for item in node:
            found.extend(_expected_values_for_key(item, target))
    return found

def _expected_merged_docs(documents):
    merged = {}
    seen = []
    counter = 0
    suffix = constants.DOT_SYMBOL + constants.YAML_DOC_KW
    for document in documents:
        if isinstance(document, list):
            document = document[0] if document else None
        if document is None or not isinstance(document, dict):
            continue
        for key, value in document.items():
            if key in seen:
                base = f"{key}{suffix}{counter}"
                destination = base
                extra = 2
                while destination in merged:
                    destination = f"{base}.{extra}"
                    extra += 1
                merged[destination] = value
            else:
                seen.append(key)
                merged[key] = value
        counter += 1
    return merged

def _json_value(rng, depth):
    pool = ["name", "spec", "metadata", "labels", "app.kubernetes.io/name", "helm.sh/chart"]
    roll = rng.randrange(5)
    if depth <= 0 or roll == 0:
        return _scalar(rng)
    if roll == 1:
        return [_json_value(rng, depth - 1) for _ in range(rng.randrange(3))]
    node = {}
    for key in dict.fromkeys(rng.choice(pool) for _ in range(rng.randrange(1, 4))):
        node[key] = _json_value(rng, depth - 1)
    return node

def _expected_json_paths(node):
    """JSON paths, with every occurrence of a key kept in one list."""
    paths = []
    mapping = {}

    def add(key, path):
        paths.append(path)
        bucket = mapping.setdefault(key, [])
        if path not in bucket:
            bucket.append(path)

    def walk(value, parent):
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(key, int):
                    continue
                if _DOT_KEY.match(key):
                    raw = f"{parent}.{_NON_ALNUM.sub('*', key)}"
                else:
                    raw = f"{parent}.{key}"
                path = _LEADING_INDEX.sub("", raw)
                add(key, path)
                walk(child, path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                path = _LEADING_INDEX.sub("", f"{parent}[{index}]")
                paths.append(path)
                walk(child, path)

    walk(node, "")
    return paths, mapping

def _emit(message):
    text = str(message)
    print(text)
    _LOG_LINES.append(text)

def _export_log():
    EVIDENCE_LOG.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_LOG.write_text("\n".join(_LOG_LINES) + "\n", encoding="utf-8")

def _finish(method, failures, first):
    if failures:
        case, expected, actual = first
        raise AssertionError(
            f"{method} failed {len(failures)} of {CASES} cases (seed {SEED}). "
            f"First failure at case {case}: expected {expected!r}, got {actual!r}"
        )
    _emit(f"{method} passed {CASES} cases (seed {SEED}).")

def fuzz_traversal():
    rng = Random(SEED)
    scalars = [None, False, 0, -1, 3.5, "", "café", "plain text"]
    reported = {}

    for case in range(CASES):
        target = f"target-{case}"
        tree = target
        expected_path = [target]
        expected_values = [target]

        for depth in range(rng.randrange(9)):
            before = rng.choices(scalars, k=rng.randrange(4))
            after = rng.choices(scalars, k=rng.randrange(4))
            if rng.choice([True, False]):
                tree = before + [tree] + after
                expected_path.insert(0, str(len(before)))
            else:
                key = f"level-{depth}"
                tree = {"before": before, key: tree, "after": after}
                expected_path.insert(0, key)
            expected_values = before + expected_values + after

        actual_path = keyMiner(tree, target)
        if actual_path != expected_path or keyMiner(tree, "absent") is not None:
            if "keyMiner" not in reported:
                reported["keyMiner"] = AssertionError(
                    f"keyMiner failed with seed {SEED}, case {case}"
                )

        actual_values = list(getValuesRecursively(tree))
        if [(type(value), value) for value in actual_values] != [
            (type(value), value) for value in expected_values
        ]:
            if "getValuesRecursively" not in reported:
                reported["getValuesRecursively"] = AssertionError(
                    f"getValuesRecursively failed with seed {SEED}, case {case}"
                )

    if reported:
        return [reported[name] for name in ("keyMiner", "getValuesRecursively") if name in reported]
    _emit(f"keyMiner and getValuesRecursively passed {CASES} cases each (seed {SEED}).")
    return []

def fuzz_paths_and_file_contents():
    rng = Random(SEED)
    reported = {}
    with TemporaryDirectory() as directory:
        fixture = Path(directory, "sample.yaml")
        for case in range(CASES):
            label = "".join(rng.choices("abcdef0123456789_-", k=rng.randrange(1, 30)))
            filtered = rng.choice([True, False])
            prefix = rng.choice([".github/", "github/workflows/", ".travis.yml/"]) if filtered else "manifests/"
            has_helm_marker = rng.choice([True, False])
            has_values = rng.choice([True, False])
            helm_dir = rng.choice(["helm", "charts", "services", "k8s-ingress"]) if has_helm_marker else "manifests"
            filename = "values" if has_values else "sample"

            comments = rng.randrange(12)
            preamble = rng.choice(["", "\n", "---\n", "\n---\n"])
            header = "".join(f"# {label}-{index}\n" for index in range(comments))
            body = f"name: {label}" + rng.choice(["", "\n", "\n# trailing\n"])
            content = preamble + header + body
            line_ending = rng.choice(["\n", "\r\n"])
            fixture.write_bytes(content.replace("\n", line_ending).encode("ascii"))
            expected_count = comments + preamble.count("\n") if comments else 0

            checks = (
                ("checkIfWeirdYAML", checkIfWeirdYAML(f"{prefix}{label}.yaml"), filtered),
                ("checkIfValidHelm", checkIfValidHelm(f"{helm_dir}/{label}/{filename}.yaml"), has_helm_marker and has_values),
                ("readYAMLAsStr", readYAMLAsStr(fixture), content),
                ("count_initial_comment_line", count_initial_comment_line(fixture), expected_count),
            )
            for method, actual, expected in checks:
                if actual != expected and method not in reported:
                    reported[method] = AssertionError(
                        f"{method} failed with seed {SEED}, case {case}: "
                        f"expected {expected!r}, got {actual!r}"
                    )

    order = (
        "checkIfWeirdYAML",
        "checkIfValidHelm",
        "readYAMLAsStr",
        "count_initial_comment_line",
    )
    if reported:
        return [reported[name] for name in order if name in reported]
    _emit(f"Four path and file helpers passed {CASES} cases each (seed {SEED}).")
    return []

def fuzz_key_depths():
    rng = Random(SEED)
    failures = []
    first = None
    for case in range(CASES):
        tree = _dict_tree(rng, rng.randrange(4))
        expected = _expected_keys(tree)
        actual = []
        getKeyRecursively(tree, actual)
        if actual != expected:
            failures.append(case)
            if first is None:
                first = (case, expected, actual)
    _finish("getKeyRecursively", failures, first)

def fuzz_values_for_key():
    rng = Random(SEED)
    failures = []
    first = None
    for case in range(CASES):
        tree = _dict_tree(rng, rng.randrange(1, 5))
        target = f"k{rng.randrange(6)}"
        expected = _expected_values_for_key(tree, target)
        actual = []
        getValsFromKey(tree, target, actual)
        if actual != expected:
            failures.append(case)
            if first is None:
                first = (case, expected, actual)
    _finish("getValsFromKey", failures, first)

def fuzz_multi_document_merge():
    rng = Random(SEED)
    suffix = constants.DOT_SYMBOL + constants.YAML_DOC_KW
    failures = []
    first = None
    for case in range(CASES):
        documents = []
        for index in range(rng.randrange(1, 5)):
            roll = rng.randrange(6)
            if roll == 0:
                documents.append(None)
            elif roll == 1:
                documents.append([])
            elif roll == 2:
                documents.append([{"name": _scalar(rng), "play": _scalar(rng)}])
            elif roll == 3:
                documents.append(_scalar(rng))
            else:
                document = {}
                keys = (rng.choice(["name", "spec", "metadata", "app"]) for _ in range(rng.randrange(1, 4)))
                for key in dict.fromkeys(keys):
                    document[key] = _scalar(rng)
                if rng.randrange(2) == 0:
                    document[f"name{suffix}{rng.randrange(4)}"] = f"kept-{index}"
                documents.append(document)
        expected = _expected_merged_docs(documents)
        try:
            actual = getSingleDict4MultiDocs(documents)
        except Exception as err:
            actual = err
        if actual != expected:
            failures.append(case)
            if first is None:
                first = (case, expected, actual)
    _finish("getSingleDict4MultiDocs", failures, first)

def fuzz_json_paths():
    rng = Random(SEED)
    failures = []
    first = None
    for case in range(CASES):
        node = _json_value(rng, rng.randrange(1, 5))
        expected_paths, expected_mapping = _expected_json_paths(node)
        key_jsonpath_mapping.clear()
        actual_paths = find_json_path_keys(node)
        actual_mapping = {
            key: (value[:] if isinstance(value, list) else value)
            for key, value in key_jsonpath_mapping.items()
        }
        expected = (expected_paths, expected_mapping)
        actual = (actual_paths, actual_mapping)
        if actual != expected:
            failures.append(case)
            if first is None:
                first = (case, expected, actual)
    key_jsonpath_mapping.clear()
    _finish("find_json_path_keys", failures, first)

def _record(failures, target):
    try:
        found = target()
    except AssertionError as err:
        failures.append(err)
        _emit(err)
        return
    for err in found or []:
        failures.append(err)
        _emit(err)

def main():
    try:
        failures = []
        for target in (
            fuzz_traversal,
            fuzz_paths_and_file_contents,
            fuzz_key_depths,
            fuzz_values_for_key,
            fuzz_multi_document_merge,
            fuzz_json_paths,
        ):
            _record(failures, target)
        if failures:
            message = f"{len(failures)} of 10 functions reported failure."
            _LOG_LINES.append(message)
            raise SystemExit(message)
    finally:
        _export_log()

if __name__ == "__main__":
    main()
