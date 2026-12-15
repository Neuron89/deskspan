"""Entry point: the app, or one of the windowless command-line actions.

    DeskSpan                 open the app
    DeskSpan --rotate        apply the next set in the library (used by the rotation task)
    DeskSpan --apply NAME    apply a named set
    DeskSpan --detect        print the detected monitors
"""
import sys


def _say(text):
    if sys.stdout is not None:
        try:
            print(text)
        except OSError:
            pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("--rotate", "--apply", "--detect"):
        from .core import detect, library
        detect.set_dpi_aware()
        try:
            if argv[0] == "--detect":
                _say(detect.describe(detect.detect_monitors()))
                return 0
            if argv[0] == "--apply":
                if len(argv) < 2:
                    raise ValueError("--apply needs a set name")
                name, report = argv[1], library.apply_set(argv[1])
            else:
                name, report = library.rotate()
            library.log_run("OK set=%s\n%s" % (name, "\n".join(report)))
            _say("\n".join(report))
            return 0
        except Exception as e:  # report and exit non-zero; never show a dialog from the task
            library.log_run("ERROR %s" % e)
            _say("error: %s" % e)
            return 1
    from .ui.app import run
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
