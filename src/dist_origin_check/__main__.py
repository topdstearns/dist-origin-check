import argparse
import json

from .audit import AuditError, audit


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check wheel and conda artifacts for recorded local file origins.")
    parser.add_argument("artifacts", nargs="+", metavar="ARTIFACT")
    args = parser.parse_args(argv)
    reports = []
    code = 0
    for index, artifact in enumerate(args.artifacts, start=1):
        try:
            report = audit(artifact)
        except AuditError as error:
            report = {"result": "error", "reason": str(error)}
            code = 2
        else:
            if report["result"] == "local-file-origin":
                code = max(code, 1)
        reports.append({"input": index, **report})
    print(json.dumps({"schema": "dist-origin-check/v1", "artifacts": reports}, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
