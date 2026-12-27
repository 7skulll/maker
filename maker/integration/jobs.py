"""Durable step receipts. An interrupted external call must be reconciled."""

import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .protocol import Error, digest, encode


class Steps:
    def __init__(self, registry, project_id):
        self.registry = registry
        self.project_id = project_id

    def _path(self, root, key):
        if not re.fullmatch("[a-f0-9]{64}", key):
            raise Error("INVALID_REQUEST", key)
        directory = root / "requests"
        directory.mkdir(exist_ok=True)
        return directory / (key + ".json")

    @staticmethod
    def _save(path, item):
        with NamedTemporaryFile(dir=path.parent, delete=False) as out:
            out.write(encode(item))
        Path(out.name).replace(path)
        return item

    def claim(
        self,
        revision_sha256,
        step,
        input_digest,
        config,
        tool_version,
        *,
        external=False,
        estimate_micros=0,
    ):
        if (
            not step
            or not input_digest
            or not tool_version
            or type(estimate_micros) is not int
            or estimate_micros < 0
        ):
            raise Error("INVALID_REQUEST", step)
        with self.registry.transaction(self.project_id) as root:
            history = self.registry._recover(root)
            revision = next((r for r in history if r[1] == revision_sha256), None)
            if not revision:
                raise Error("UNKNOWN_REVISION", revision_sha256)
            # Same local dependency slice may be reused across revisions.
            key = digest(
                [
                    self.project_id,
                    revision[2].profile_id,
                    step,
                    input_digest,
                    config,
                    tool_version,
                    external,
                ]
            )
            path = self._path(root, key)
            item = (
                json.loads(path.read_bytes())
                if path.exists()
                else dict(
                    request_key=key,
                    publication_key=revision[0],
                    step=step,
                    input_digest=input_digest,
                    config_digest=digest(config),
                    tool_version=tool_version,
                    external=external,
                    estimate_usd_micros=estimate_micros,
                    attempts=[],
                    state="new",
                )
            )
            if item["state"] not in ("new", "retryable"):
                return dict(
                    request_key=key,
                    claimed=False,
                    state=item["state"],
                    output=item.get("output"),
                )
            if revision != history[-1]:
                raise Error("STALE_PARENT", revision_sha256)
            token = uuid4().hex
            item["attempts"].append(
                dict(
                    token=token,
                    revision=revision_sha256,
                    state="running",
                    cost_usd_micros=None,
                )
            )
            item["state"] = "running"
            self._save(path, item)
            return dict(request_key=key, claimed=True, token=token)

    def finish(
        self,
        key,
        token,
        state,
        *,
        output=None,
        cost_micros=None,
        evidence=None,
        input_tokens=0,
        output_tokens=0,
    ):
        with self.registry.transaction(self.project_id) as root:
            path = self._path(root, key)
            item = json.loads(path.read_bytes())
            attempt = item["attempts"][-1]
            if attempt["token"] != token or item["state"] not in ("running", "unknown"):
                raise Error("STALE_ATTEMPT", key)
            if item.get("output"):
                if state != "succeeded" or (output and item["output"] != output):
                    raise Error("OUTPUT_ALREADY_RECORDED", key)
                output = item["output"]
            if state not in ("succeeded", "retryable", "unknown") or (
                state == "succeeded" and not output
            ):
                raise Error("INVALID_RESULT", key)
            if state != "unknown" and (
                type(cost_micros) is not int
                or cost_micros < 0
                or (item["external"] and not evidence)
            ):
                raise Error("RECONCILE_FIRST", key)
            if any(
                type(n) is not int or n < 0 for n in (input_tokens, output_tokens)
            ) or (state == "retryable" and output):
                raise Error("INVALID_RESULT", key)
            if state == "unknown" and cost_micros is not None:
                raise Error("UNSETTLED_COST", key)
            attempt.update(
                state=state,
                evidence=evidence,
                cost_usd_micros=cost_micros,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            item.update(state=state, output=output)
            return self._save(path, item)

    def status(self):
        with self.registry.transaction(self.project_id) as root:
            history = self.registry._recover(root)
            jobs = [
                json.loads(p.read_bytes())
                for p in sorted((root / "requests").glob("*.json"))
            ]
            for job in jobs:
                job["next"] = {
                    "running": "reconcile" if job["external"] else "check worker",
                    "unknown": "reconcile",
                    "retryable": "resume",
                    "succeeded": "reuse",
                }[job["state"]]
            return dict(
                project_id=self.project_id,
                head=history[-1][1] if history else None,
                gaps=[g.model_dump() for g in history[-1][2].gaps] if history else [],
                settled_usd_micros=sum(
                    a["cost_usd_micros"] or 0 for j in jobs for a in j["attempts"]
                ),
                unsettled=sum(
                    a["cost_usd_micros"] is None for j in jobs for a in j["attempts"]
                ),
                jobs=jobs,
            )


def synthesize_once(
    steps,
    revision_sha256,
    client,
    *,
    segment_id,
    text,
    pronunciation,
    context,
    voice_id,
    speed,
    authorization,
):
    """Explicit MiniMax job. Leave paid results unsettled until a provider receipt arrives."""
    from .protocol import sha

    if not authorization or not client.api_key or client.model != "speech-2.8-hd":
        raise Error(
            "TTS_NOT_AUTHORIZED",
            segment_id,
            "user",
            "check approval and MiniMax configuration",
        )
    params = dict(
        voice_id=voice_id,
        speed=speed,
        model=client.model,
        context=context,
        pronunciation=pronunciation,
    )
    claim = steps.claim(
        revision_sha256,
        "tts:" + segment_id,
        digest(text),
        params,
        "minimax/1",
        external=True,
    )
    key = claim["request_key"]
    if not claim["claimed"]:
        if claim["state"] == "succeeded":
            output = claim["output"]
            if sha(Path(output["path"]).read_bytes()) != output["sha256"]:
                raise Error("HASH_MISMATCH", key)
        return claim
    dest = steps.registry.directory(steps.project_id) / "audio" / (key + ".wav")
    try:
        # text is the confirmed spoken rendering. Keep the replacement table separate.
        result = client.synthesize(
            text, dest, voice_id=voice_id, speed=speed, cache_context=key
        )
        output = dict(
            path=str(dest), sha256=sha(dest.read_bytes()), authorization=authorization
        )
    except Exception:
        steps.finish(key, claim["token"], "unknown", evidence=authorization)
        raise
    cached = result["cache_hit"]
    steps.finish(
        key,
        claim["token"],
        "succeeded" if cached else "unknown",
        output=output,
        cost_micros=0 if cached else None,
        evidence="cache" if cached else authorization,
    )
    return dict(**claim, output=output, state="succeeded" if cached else "unknown")
