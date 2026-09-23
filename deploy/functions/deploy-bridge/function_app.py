# function_app.py — AEP deploy bridge (Azure Functions, Python v2 model)
#
# Triggered directly by a GitHub WEBHOOK (no GitHub Actions). On a push to the
# deploy branch, GitHub POSTs here; the function verifies GitHub's native
# X-Hub-Signature-256 HMAC, extracts the commit SHA, and uses the Azure control
# plane (`run-command`) to execute deploy.sh on the VM, which git-checks-out that
# SHA and BUILDS the images on the VM. No inbound network path to the VM is opened.
#
# ⚠️ A raw push webhook has NO test gate — it deploys whatever lands on the deploy
# branch. Protect that branch (require PRs + checks) so only reviewed code reaches it.
#
# Identity & least privilege:
#   * The function runs with a system-assigned managed identity holding a role
#     scoped to ONLY the target VM (run-command + read).
#
# App settings required:
#   SUBSCRIPTION_ID, RESOURCE_GROUP, VM_NAME
#   DEPLOY_HMAC_SECRET   — the GitHub webhook secret (Settings → Webhooks → Secret)
#   DEPLOY_BRANCH        — branch to deploy on (default: release/production)

import hashlib
import hmac
import json
import logging
import os
import re
import time

import azure.functions as func
from azure.identity import DefaultAzureCredential
from azure.mgmt.compute import ComputeManagementClient
from azure.mgmt.compute.models import VirtualMachineRunCommand

# The GitHub HMAC signature (X-Hub-Signature-256) is the authentication, so the
# route is anonymous — the webhook URL needs no function key appended.
app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

_SUBSCRIPTION_ID = os.environ["SUBSCRIPTION_ID"]
_RESOURCE_GROUP = os.environ["RESOURCE_GROUP"]
_VM_NAME = os.environ["VM_NAME"]
_LOCATION = os.environ.get("VM_LOCATION", "eastus")
_WEBHOOK_SECRET = os.environ["DEPLOY_HMAC_SECRET"].encode()
_DEPLOY_BRANCH = os.environ.get("DEPLOY_BRANCH", "release/production")
_DEPLOY_REF = f"refs/heads/{_DEPLOY_BRANCH}"

# Build the management client once at import so warm invocations skip the SDK
# setup. The managed-identity token is fetched lazily on first use and cached.
_compute_client = ComputeManagementClient(DefaultAzureCredential(), _SUBSCRIPTION_ID)

# A commit SHA is hex; validate strictly before it reaches the VM shell.
_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_ZERO_SHA = "0" * 40


def _verify_github_signature(raw_body: bytes, header: str) -> bool:
    """Constant-time check of GitHub's X-Hub-Signature-256 (format: 'sha256=<hex>')."""
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(_WEBHOOK_SECRET, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip())


def _verify_aep_signature(raw_body: bytes, header: str) -> bool:
    """Constant-time check of the Azure DevOps pipeline HMAC (X-AEP-Signature).

    The ADO pipeline computes 'sha256=' + HMAC-SHA256(DEPLOY_HMAC_SECRET, body)
    over the raw JSON body and sends it in the X-AEP-Signature header. This lets
    the pipeline trigger a deploy with no Azure/Entra credential of its own —
    only the shared secret, stored as an ADO secret variable.
    """
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(_WEBHOOK_SECRET, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip())


def _prune_old_run_commands(keep: int = 5) -> None:
    """Delete old deploy-* managed run commands, keeping the newest `keep`.

    Azure caps managed run commands at 25 per VM. The deploy bridge creates one
    per push and they persist as ARM child resources, so without pruning the cap
    is reached and all further deploys fail with BadRequest. We list the existing
    deploy-* commands, sort by their trailing unix timestamp, and delete the
    oldest so a slot is always free. Best-effort: failures here are logged but do
    not block the deploy attempt.
    """
    try:
        existing = list(
            _compute_client.virtual_machine_run_commands.list_by_virtual_machine(
                _RESOURCE_GROUP, _VM_NAME
            )
        )
    except Exception as exc:  # noqa: BLE001
        logging.warning("deploy: could not list run commands for pruning: %s", exc)
        return

    def _ts(name: str) -> int:
        try:
            return int(name.rsplit("-", 1)[1])
        except (IndexError, ValueError):
            return 0

    deploys = sorted(
        (rc.name for rc in existing if rc.name and rc.name.startswith("deploy-")),
        key=_ts,
    )
    # Delete everything except the newest `keep`.
    for name in deploys[:-keep] if keep > 0 else deploys:
        try:
            _compute_client.virtual_machine_run_commands.begin_delete(
                _RESOURCE_GROUP, _VM_NAME, name
            )
            logging.info("deploy: pruned old run command %s", name)
        except Exception as exc:  # noqa: BLE001
            logging.warning("deploy: failed to prune run command %s: %s", name, exc)


@app.route(route="deploy", methods=["POST"])
def deploy(req: func.HttpRequest) -> func.HttpResponse:
    raw = req.get_body()

    # 1. Verify GitHub's webhook signature.
    if not _verify_github_signature(raw, req.headers.get("X-Hub-Signature-256", "")):
        logging.warning("deploy: bad webhook signature")
        return func.HttpResponse("invalid signature", status_code=401)

    event = req.headers.get("X-GitHub-Event", "")

    # 2. Answer GitHub's setup test so the webhook shows green.
    if event == "ping":
        return func.HttpResponse(
            json.dumps({"ok": True, "pong": True, "deploy_branch": _DEPLOY_BRANCH}),
            status_code=200, mimetype="application/json",
        )
    if event != "push":
        return func.HttpResponse(
            json.dumps({"ok": True, "ignored": f"event={event}"}),
            status_code=200, mimetype="application/json",
        )

    # 3. Parse the push payload.
    try:
        payload = json.loads(raw.decode())
        ref = payload["ref"]
        sha = payload["after"]
    except (ValueError, KeyError):
        return func.HttpResponse("malformed push payload", status_code=400)

    # 4. Only deploy the configured branch; ignore others and branch deletions.
    if ref != _DEPLOY_REF:
        return func.HttpResponse(
            json.dumps({"ok": True, "ignored": f"ref={ref}", "deploy_ref": _DEPLOY_REF}),
            status_code=200, mimetype="application/json",
        )
    if payload.get("deleted") or sha == _ZERO_SHA:
        return func.HttpResponse(
            json.dumps({"ok": True, "ignored": "branch deleted"}),
            status_code=200, mimetype="application/json",
        )
    if not _SHA_RE.match(str(sha)):
        return func.HttpResponse("invalid commit sha", status_code=400)

    # 5. Create a PERSISTENT run command on the VM, then ACK. Unlike the legacy
    #    runCommand *action* (begin_run_command), a persistent run command is a
    #    real ARM child resource (Microsoft.Compute/virtualMachines/runCommands).
    #    Once ARM accepts the PUT, the in-guest VM agent executes the script
    #    independently of this function worker — which matters on the Functions
    #    Consumption plan, where the worker is frozen right after the HTTP
    #    response and the action API's execution could be dropped. We issue the
    #    PUT and return without waiting for the script to finish (no .result()).
    #    asyncExecution=True tells the agent not to hold the operation open for
    #    the full multi-minute deploy. A unique name avoids collisions/overwrites.
    return _create_deploy_run_command(ref, sha)


def _create_deploy_run_command(ref: str, sha: str) -> func.HttpResponse:
    """Prune old deploy run commands and submit a new async one for `sha`."""
    rc_name = f"deploy-{int(time.time())}"
    logging.info("deploy: %s push %s -> creating run command %s on VM %s", ref, sha, rc_name, _VM_NAME)

    # Prune old deploy-* run commands BEFORE creating a new one. Managed run
    # commands are persistent ARM child resources with a hard cap of 25 per VM;
    # without pruning, the cap is hit and every subsequent deploy fails with
    # "maximum number of managed Run commands ... exceeded", silently breaking
    # CI/CD. Keep the few most recent for debugging, delete the rest.
    _prune_old_run_commands(keep=5)
    # Self-contained script: fetch + hard-reset the repo to the pushed SHA (so the
    # deploy.sh + compose on disk match the commit), then run the deploy. HOME and
    # the deploy-key SSH are needed because run commands execute with a bare env.
    # Azure Repos requires an RSA key (ed25519 is rejected), so we point at the
    # RSA deploy key. The VM's git core.sshCommand is also set to this key as a
    # fallback for any nested git call.
    deploy_script = (
        "export HOME=/root AZURE_CONFIG_DIR=/root/.azure; "
        "export GIT_SSH_COMMAND='ssh -i /opt/aep-deploy-key-rsa -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new'; "
        "cd /opt/aep && git config --global --add safe.directory /opt/aep && "
        f"git fetch origin --quiet && git reset --hard {sha} && "
        f"bash /opt/aep/deploy/vm/deploy.sh {sha}"
    )
    try:
        _compute_client.virtual_machine_run_commands.begin_create_or_update(
            _RESOURCE_GROUP,
            _VM_NAME,
            rc_name,
            VirtualMachineRunCommand(
                location=_LOCATION,
                async_execution=True,
                source={"script": deploy_script},
                timeout_in_seconds=3600,
            ),
        )
    except Exception as exc:  # noqa: BLE001
        logging.error("deploy: run-command create failed for %s: %s", sha, exc)
        return func.HttpResponse(
            json.dumps({"ok": False, "error": "submit failed", "detail": str(exc), "sha": sha}),
            status_code=500, mimetype="application/json",
        )

    logging.info("deploy: created run command %s for %s", rc_name, sha)
    return func.HttpResponse(
        json.dumps({"ok": True, "accepted": True, "ref": ref, "sha": sha, "runCommand": rc_name}),
        status_code=202,
        mimetype="application/json",
    )


@app.route(route="deploy-ado", methods=["POST"])
def deploy_ado(req: func.HttpRequest) -> func.HttpResponse:
    """Azure DevOps-native deploy trigger.

    The ADO pipeline (after build + test) POSTs a small JSON body
    {"sha": "<commit>", "branch": "<branch>"} authenticated with an HMAC over
    the raw body in the X-AEP-Signature header. This reuses the Function's own
    managed identity to run deploy.sh on the VM, so NO ARM service connection or
    Entra app registration is required on the Azure DevOps side.
    """
    raw = req.get_body()

    if not _verify_aep_signature(raw, req.headers.get("X-AEP-Signature", "")):
        logging.warning("deploy-ado: bad signature")
        return func.HttpResponse("invalid signature", status_code=401)

    try:
        payload = json.loads(raw.decode())
        sha = str(payload["sha"])
        branch = str(payload.get("branch", _DEPLOY_BRANCH))
    except (ValueError, KeyError):
        return func.HttpResponse("malformed payload", status_code=400)

    if branch != _DEPLOY_BRANCH:
        return func.HttpResponse(
            json.dumps({"ok": True, "ignored": f"branch={branch}", "deploy_branch": _DEPLOY_BRANCH}),
            status_code=200, mimetype="application/json",
        )
    if not _SHA_RE.match(sha):
        return func.HttpResponse("invalid commit sha", status_code=400)

    return _create_deploy_run_command(f"refs/heads/{branch}", sha)
