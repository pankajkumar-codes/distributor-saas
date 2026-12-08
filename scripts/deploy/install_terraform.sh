#!/usr/bin/env bash
# Installs the Terraform CLI the CI job validates with, checked against HashiCorp's
# published SHA-256, instead of a third-party setup action (the deploy jobs hold
# id-token: write, so they run no third-party action code).
set -euo pipefail
VERSION=1.17.3
SHA256=c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510 # linux_amd64, from terraform_1.17.3_SHA256SUMS
dir="$(mktemp -d)"
curl -sSfLo "$dir/terraform.zip" "https://releases.hashicorp.com/terraform/${VERSION}/terraform_${VERSION}_linux_amd64.zip"
echo "$SHA256  $dir/terraform.zip" | sha256sum -c -
unzip -q "$dir/terraform.zip" -d "$dir/bin"
echo "$dir/bin" >> "$GITHUB_PATH"
"$dir/bin/terraform" version
