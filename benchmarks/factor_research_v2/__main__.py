"""Single entry point for the factor research benchmark."""

import argparse
import sys

COMMANDS = {
    'plan': 'Show the frozen task and method selection without running research.',
    'ready': 'Validate the local research data and native RD-Agent checkout.',
    'run': 'Run a new research batch with OpenAI or DeepSeek credentials.',
    'evaluate': 'Replay and evaluate a finished batch without model calls.',
    'verify': 'Verify registered inputs and optionally check archived results.',
    'report': 'Export a completed formal study and its task-paired statistics.',
    'selection': 'Prepare or score the fixed candidate pool.',
    'scaling': 'Compare results from already evaluated budget runs.',
    'test': 'Run the independent offline suite without model calls.',
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__, epilog='\n'.join(
        f'{key:12} {help_text}' for key, help_text in COMMANDS.items()),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=COMMANDS)
    command = parser.parse_args(argv[:1]).command
    rest = argv[1:]
    if command in ('plan', 'run'):
        from .runner import main as run

        return run(rest, execute=command == 'run')
    if command == 'ready':
        from .runner import preflight

        if rest:
            parser.error('ready takes no arguments.')
        print(preflight())
        return 0
    if command == 'evaluate':
        from .evaluation import main as evaluate

        return evaluate(rest)
    if command == 'selection':
        from .selection import main as selection

        return selection(rest)
    if command == 'report':
        from .formal_report import main as export_report

        return export_report(rest)
    if command == 'test':
        import subprocess
        from tempfile import TemporaryDirectory

        from .common import DIRECTORY, ROOT
        from .runner import clean_environment

        if rest:
            parser.error('test takes no arguments.')
        scratch = ROOT / '.runtime'
        scratch.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=scratch, prefix='benchmark-tests-') as folder:
            return subprocess.run(
                [sys.executable, '-B', '-m', 'pytest', '-q', '--basetemp', f'{folder}/pytest', 'tests'],
                cwd=DIRECTORY, env=clean_environment(), check=False,
            ).returncode
    from .reporting import main as report

    return report(command, rest)


if __name__ == '__main__':
    raise SystemExit(main())
