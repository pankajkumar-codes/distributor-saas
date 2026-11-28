"""Trims a full checkout of github.com/aws/aws-emulator to the services Kartaa uses, so it builds on a laptop.

The full emulator is one Rust crate per AWS service (about 450) and wants ~100 GB of disk to build. We need about 20
services; with the crates they depend on that is ~120 crates. This script, run on the emulator checkout:
  1. follows the service dependencies in each needed crate's Cargo.toml until nothing new is found;
  2. rewrites the workspace members, the router's dependencies and the router's service registrations to that set.
The other crates stay on disk; Cargo ignores a crate that is not a workspace member. Smithy model files that a kept
crate embeds from another service's folder (Lambda's in-function AWS SDK does) are therefore still there.

    python3 trim.py <emulator checkout>

Used by demo/emulator/Dockerfile (./demo.sh emulator). Never edits our repository; the emulator checkout is throwaway.
Add a service to SERVICES when infra/ starts using one, and add its endpoint to infra/envs/emulator/main.tf.
"""

import os
import re
import sys

# The services infra/ and our adapters call (infra/envs/emulator/main.tf lists the same endpoints).
SERVICES = [
    "apigatewayv2-apigatewayv2",
    "budgets-awsbudgetservicegateway",
    "cloudwatch-graniteserviceversion20100801",
    "cloudwatchevents-awsevents",
    "cloudwatchlogs-logs-20140328",
    "cognitoidentityprovider-awscognitoidentityproviderservice",
    "ec2-amazonec2",
    "eventbridge-awsevents",
    "iam-awsidentitymanagementv20100508",
    "kms-trentservice",
    "lambda-awsgirapiservice",
    "s3-amazons3",
    "secretsmanager-secretsmanager",
    "sesv2-simpleemailservice-v2",
    "sns-amazonsimplenotificationservice",
    "sqs-amazonsqs",
    "ssm-amazonssm",
    "sts-awssecuritytokenservicev20110615",
]
CRATE = re.compile(r"service-com-amazonaws-[a-z0-9-]+")
DEP = re.compile(r"^(service-com-amazonaws-[a-z0-9-]+)(?:\.workspace)?\s*=", re.M)


def closure() -> set[str]:
    seen: set[str] = set()
    todo = [f"service-com-amazonaws-{s}" for s in SERVICES]
    while todo:
        crate = todo.pop()
        if crate in seen:
            continue
        seen.add(crate)
        manifest = f"services/{crate}/Cargo.toml"
        with open(manifest, encoding="utf-8") as f:
            todo.extend(d for d in DEP.findall(f.read()) if d not in seen)
    return seen


def keep_line(line: str, keep: set[str]) -> bool:
    m = CRATE.search(line)
    return m is None or m.group(0) in keep


def rewrite(path: str, keep: set[str], drop: tuple[str, ...] = ()) -> None:
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    out = [line for line in lines if keep_line(line, keep) and not any(d in line for d in drop)]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def rewrite_router(path: str, keep: set[str]) -> None:
    keep_mods = {k.replace("-", "_") for k in keep}
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    out = []
    for line in lines:
        m = re.search(r"register_service\((service_com_amazonaws_[a-z0-9_]+)::", line)
        if m and m.group(1) not in keep_mods:
            continue
        out.append(line)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main() -> int:
    os.chdir(sys.argv[1])
    keep = closure()
    rewrite("Cargo.toml", keep, drop=('"core/embedded"',))
    rewrite("core/router/Cargo.toml", keep)
    rewrite_router("core/router/src/lib.rs", keep)
    print(f"kept {len(keep)} service crates for {len(SERVICES)} services")
    return 0


if __name__ == "__main__":
    sys.exit(main())
