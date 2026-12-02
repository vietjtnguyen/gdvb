# ---------------------------------------------------------------------------
# bundled entry point  (appended by `just bundle`)
# ---------------------------------------------------------------------------
# This is the glue tail of a generated single-file bundle:
#   gdvb-render (viewer)  +  <generator>  +  this.
# The two sources are catted in with their `if __name__` trailers stripped, so
# everything is in scope here. The viewer lives entirely under `class Viewer`
# (its only top-level name), and the generator is catted last so the sole
# top-level `main` is the generator's. We run that `main()`, capture the model
# JSON it writes to stdout, and render it to one self-contained HTML file — i.e.
# the generator + the viewer fused into one runnable script.
#
# This works for ANY generator that follows the conventions (see README,
# "Generator conventions"): a top-level `main()` that dumps the model as JSON to
# stdout and returns on success; no bundle-owned flags (-o/--out, --lint,
# --strict, --verbose); and no top-level name `Viewer`.
import io
import contextlib


def _bundle_main():
    # Consume only bundle-owned options; forward the rest to the generator.
    import argparse

    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-o", "--out", metavar="NAME", help="write HTML to NAME.html")
    parser.add_argument("--lint", action="store_true", help="validate without rendering")
    parser.add_argument("--strict", action="store_true", help="reject errors and warnings")
    parser.add_argument("--verbose", action="store_true", help="include info with --lint")
    argv = sys.argv[1:]
    # Preserve the generator's -- delimiter and all arguments following it.
    end = argv.index("--") if "--" in argv else len(argv)
    options, rest = parser.parse_known_args(argv[:end])
    help_requested = any(flag in rest for flag in ("-h", "--help"))
    argv = rest + argv[end:]
    out_arg = options.out

    # Run the generator's main(), capturing the model JSON it writes to stdout.
    # Its one-line summary still goes to stderr (informative; stdout stays the
    # HTML stream when piped).
    buf = io.StringIO()
    saved = sys.argv
    sys.argv = [sys.argv[0]] + argv
    exit_code = None
    try:
        with contextlib.redirect_stdout(buf):
            try:
                main()
            except SystemExit as e:
                # --help prints to stdout then exits; argparse/runtime errors
                # raise SystemExit (message to stderr, which isn't redirected).
                # Either way, pass the captured stdout through and propagate the
                # code instead of trying to render it as a model.
                exit_code = 0 if e.code is None else e.code
    finally:
        sys.argv = saved

    if exit_code is not None:
        sys.stdout.write(buf.getvalue())
        if exit_code == 0 and help_requested:
            print("\nBundle options:")
            parser.print_help()
        sys.exit(exit_code)

    try:
        model = json.loads(buf.getvalue())
    except json.JSONDecodeError as e:
        parser.error("generator did not emit valid JSON: %s" % e)
    if not Viewer.check_model(
        model,
        "<generator>",
        lint=options.lint,
        strict=options.strict,
        verbose=options.verbose,
    ):
        return
    html = Viewer.emit_html(model)
    if out_arg is None:
        sys.stdout.write(html)
    else:
        base, to_stdout = Viewer.resolve_out(out_arg)
        path = Viewer.emit_output(html, base, ".html", to_stdout)
        if path:
            print("wrote: %s" % os.path.abspath(path), file=sys.stderr)


if __name__ == "__main__":
    _bundle_main()
