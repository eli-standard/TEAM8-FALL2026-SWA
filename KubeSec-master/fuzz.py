"""Seeded randomized checks for parser helpers."""

from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from parser import (
    checkIfValidHelm,
    checkIfWeirdYAML,
    count_initial_comment_line,
    getValuesRecursively,
    keyMiner,
    readYAMLAsStr,
)


SEED = 42
CASES = 500


def fuzz_traversal():
    rng = Random(SEED)
    scalars = [None, False, 0, -1, 3.5, "", "café", "plain text"]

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
            raise AssertionError(f"keyMiner failed with seed {SEED}, case {case}")

        actual_values = list(getValuesRecursively(tree))
        if [(type(value), value) for value in actual_values] != [
            (type(value), value) for value in expected_values
        ]:
            raise AssertionError(
                f"getValuesRecursively failed with seed {SEED}, case {case}"
            )

    print(f"keyMiner and getValuesRecursively passed {CASES} cases each (seed {SEED}).")


def fuzz_paths_and_file_contents():
    rng = Random(SEED)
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
                if actual != expected:
                    raise AssertionError(
                        f"{method} failed with seed {SEED}, case {case}: "
                        f"expected {expected!r}, got {actual!r}"
                    )

    print(f"Four path and file helpers passed {CASES} cases each (seed {SEED}).")


def main():
    fuzz_traversal()
    fuzz_paths_and_file_contents()


if __name__ == "__main__":
    main()
