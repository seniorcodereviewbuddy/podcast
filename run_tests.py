import argparse
import os
import sys
import typing
import unittest

import static_ffmpeg

import encoding_helper

static_ffmpeg.add_paths()

DEFAULT_TEST_PATTERN = "*_test.py"
ROOT_FOLDER = os.path.dirname(__file__)


def discover_and_run_tests(start_dir: str, pattern: str, failfast: bool) -> int:
    tests = unittest.defaultTestLoader.discover(start_dir, pattern=pattern)

    runner = unittest.TextTestRunner(failfast=failfast)
    result = runner.run(tests)
    return 0 if result.wasSuccessful() else 1


def main(args: typing.Optional[list[str]]) -> int:
    # Ensure stdout uses UTF-8 encoding to handle Unicode filenames in test output
    encoding_helper.enforce_desired_stdout_encoding()

    parser = argparse.ArgumentParser(
        description="Helper script to run unit tests",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--failfast",
        action="store_true",
        help="Run in failfast mode",
    )
    parser.add_argument(
        "--pattern",
        type=str,
        default=DEFAULT_TEST_PATTERN,
        help="Pattern to use to match test files",
    )
    parsed_args = parser.parse_args(args)

    return discover_and_run_tests(
        ROOT_FOLDER, parsed_args.pattern, parsed_args.failfast
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
